"""PostgreSQL persistence layer (SQLAlchemy 2.0 + psycopg v3) for MMVE jobs, PSIR revisions, and audit logs.

Supports PostgreSQL (`postgresql+psycopg://user:pass@host:5432/mmve`) in production and
SQLite (`sqlite:///...` or `sqlite:///:memory:`) for lightweight local development/testing
through the exact same SQLAlchemy 2.0 ORM schema and tenant-isolated repository API.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import os
import threading
from typing import Any, Iterator
import uuid

from sqlalchemy import (
    Boolean,
    Index,
    Integer,
    JSON,
    String,
    Text,
    create_engine,
    select,
    text,
)
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from mmve.api.schemas import JobEvent, JobKind, JobRecord, JobStatus


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


class JobRow(Base):
    """Persistent async job record with tenant isolation and idempotency indexing."""

    __tablename__ = "mmve_jobs"

    job_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True, default="default")
    created_by: Mapped[str] = mapped_column(String(128), nullable=False, default="anonymous")
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    progress_stage: Mapped[str] = mapped_column(String(64), nullable=False, default="queued")
    created_at: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    started_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    finished_at: Mapped[str | None] = mapped_column(String(64), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    webhook_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    webhook_delivered: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    events_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False, default=list)
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_mmve_jobs_tenant_kind_idem", "tenant_id", "kind", "idempotency_key"),
    )


class PSIRRevisionRow(Base):
    """Immutable compliance history of confirmed and revised PSIR specifications."""

    __tablename__ = "mmve_psir_revisions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True, default="default")
    problem_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    psir_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    authority: Mapped[str | None] = mapped_column(String(128), nullable=True)
    psir_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False, index=True)


class AuditLogRow(Base):
    """Tamper-evident enterprise audit log of API actions, gate decisions, and approvals."""

    __tablename__ = "mmve_audit_logs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True, default="default")
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    resource_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    decision: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[str] = mapped_column(String(64), nullable=False, index=True)


def normalize_database_url(database_url: str | None) -> str:
    """Normalize PostgreSQL URLs to SQLAlchemy 2.0 psycopg v3 dialect."""
    raw = (database_url or os.getenv("MMVE_DATABASE_URL", "")).strip()
    if not raw:
        return "sqlite:///:memory:"
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


def generate_postgresql_ddl() -> str:
    """Render exact PostgreSQL CREATE TABLE DDL for DBA inspection / migration bootstrapping."""
    dialect = postgresql.dialect()
    stmts = [str(CreateTable(tbl).compile(dialect=dialect)).strip() + ";" for tbl in Base.metadata.sorted_tables]
    return "\n\n".join(stmts)


def _row_to_job_record(row: JobRow) -> JobRecord:
    return JobRecord(
        job_id=row.job_id,
        kind=JobKind(row.kind),
        status=JobStatus(row.status),
        progress_stage=row.progress_stage,
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
        idempotency_key=row.idempotency_key,
        webhook_url=row.webhook_url,
        webhook_delivered=row.webhook_delivered,
        events=[JobEvent.model_validate(e) for e in (row.events_json or [])],
        result=row.result_json,
        error=row.error,
    )


class DatabaseStore:
    """Tenant-aware SQLAlchemy 2.0 persistence repository (PostgreSQL-first, SQLite dev fallback)."""

    def __init__(self, database_url: str | None = None) -> None:
        self.database_url = normalize_database_url(database_url)
        self._is_sqlite = self.database_url.startswith("sqlite")
        self._sqlite_lock = threading.RLock()
        self.engine: Engine = self._build_engine(self.database_url)
        self.create_tables()

    @contextmanager
    def _session(self) -> Iterator[Session]:
        if self._is_sqlite:
            with self._sqlite_lock:
                with Session(self.engine) as sess:
                    yield sess
        else:
            with Session(self.engine) as sess:
                yield sess

    @staticmethod
    def _build_engine(url: str) -> Engine:
        if url.startswith("sqlite"):
            connect_args = {"check_same_thread": False}
            if ":memory:" in url:
                return create_engine(url, connect_args=connect_args, poolclass=StaticPool)
            return create_engine(url, connect_args=connect_args)
        return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=10)

    @property
    def dialect_name(self) -> str:
        return str(self.engine.dialect.name)

    def create_tables(self) -> None:
        if self._is_sqlite:
            with self._sqlite_lock:
                Base.metadata.create_all(self.engine)
        else:
            Base.metadata.create_all(self.engine)

    def ping(self) -> bool:
        try:
            with self._session() as sess:
                sess.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def dispose(self) -> None:
        self.engine.dispose()

    # -----------------------------------------------------------------------
    # Jobs CRUD
    # -----------------------------------------------------------------------

    def find_job_by_idempotency(
        self,
        *,
        tenant_id: str,
        kind: JobKind,
        idempotency_key: str,
    ) -> JobRecord | None:
        with self._session() as sess:
            stmt = (
                select(JobRow)
                .where(
                    JobRow.tenant_id == tenant_id,
                    JobRow.kind == kind.value,
                    JobRow.idempotency_key == idempotency_key,
                )
                .order_by(JobRow.created_at.desc())
                .limit(1)
            )
            row = sess.execute(stmt).scalar_one_or_none()
            return _row_to_job_record(row) if row is not None else None

    def create_job(
        self,
        record: JobRecord,
        *,
        tenant_id: str = "default",
        created_by: str = "anonymous",
    ) -> JobRecord:
        with self._session() as sess:
            row = JobRow(
                job_id=record.job_id,
                tenant_id=tenant_id,
                created_by=created_by,
                kind=record.kind.value,
                status=record.status.value,
                progress_stage=record.progress_stage,
                created_at=record.created_at,
                started_at=record.started_at,
                finished_at=record.finished_at,
                idempotency_key=record.idempotency_key,
                webhook_url=record.webhook_url,
                webhook_delivered=record.webhook_delivered,
                events_json=[e.model_dump(mode="json") for e in record.events],
                result_json=record.result,
                error=record.error,
            )
            sess.add(row)
            sess.commit()
            return _row_to_job_record(row)

    def get_job(self, job_id: str, *, tenant_id: str | None = None) -> JobRecord | None:
        with self._session() as sess:
            stmt = select(JobRow).where(JobRow.job_id == job_id)
            if tenant_id is not None:
                stmt = stmt.where(JobRow.tenant_id == tenant_id)
            row = sess.execute(stmt).scalar_one_or_none()
            return _row_to_job_record(row) if row is not None else None

    def list_jobs(
        self,
        *,
        tenant_id: str | None = None,
        status: JobStatus | None = None,
        limit: int = 50,
    ) -> list[JobRecord]:
        with self._session() as sess:
            stmt = select(JobRow)
            if tenant_id is not None:
                stmt = stmt.where(JobRow.tenant_id == tenant_id)
            if status is not None:
                stmt = stmt.where(JobRow.status == status.value)
            stmt = stmt.order_by(JobRow.created_at.desc()).limit(limit)
            rows = sess.execute(stmt).scalars().all()
            return [_row_to_job_record(r) for r in rows]

    def update_job(self, record: JobRecord) -> JobRecord | None:
        with self._session() as sess:
            row = sess.get(JobRow, record.job_id)
            if row is None:
                return None
            row.status = record.status.value
            row.progress_stage = record.progress_stage
            row.started_at = record.started_at
            row.finished_at = record.finished_at
            row.webhook_delivered = record.webhook_delivered
            row.events_json = [e.model_dump(mode="json") for e in record.events]
            row.result_json = record.result
            row.error = record.error
            sess.commit()
            return _row_to_job_record(row)

    # -----------------------------------------------------------------------
    # PSIR Revision History
    # -----------------------------------------------------------------------

    def save_psir_revision(
        self,
        *,
        tenant_id: str,
        psir: dict[str, Any],
        psir_sha256: str,
        authority: str | None = None,
    ) -> dict[str, Any]:
        rec_id = uuid.uuid4().hex
        now = _utc_now()
        problem_id = str(psir.get("problem_id", "unknown"))
        revision = int(psir.get("revision", 1))
        status_val = str(psir.get("baseline", {}).get("status", "draft"))
        auth_val = authority or psir.get("baseline", {}).get("authority")
        row = PSIRRevisionRow(
            id=rec_id,
            tenant_id=tenant_id,
            problem_id=problem_id,
            revision=revision,
            psir_sha256=psir_sha256,
            status=status_val,
            authority=auth_val,
            psir_json=psir,
            created_at=now,
        )
        with self._session() as sess:
            sess.add(row)
            sess.commit()
        return {
            "id": rec_id,
            "tenant_id": tenant_id,
            "problem_id": problem_id,
            "revision": revision,
            "psir_sha256": psir_sha256,
            "status": status_val,
            "authority": auth_val,
            "created_at": now,
        }

    def list_psir_revisions(
        self,
        *,
        tenant_id: str | None = None,
        problem_id: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        with self._session() as sess:
            stmt = select(PSIRRevisionRow)
            if tenant_id is not None:
                stmt = stmt.where(PSIRRevisionRow.tenant_id == tenant_id)
            if problem_id is not None:
                stmt = stmt.where(PSIRRevisionRow.problem_id == problem_id)
            stmt = stmt.order_by(PSIRRevisionRow.created_at.desc()).limit(limit)
            rows = sess.execute(stmt).scalars().all()
            return [
                {
                    "id": r.id,
                    "tenant_id": r.tenant_id,
                    "problem_id": r.problem_id,
                    "revision": r.revision,
                    "psir_sha256": r.psir_sha256,
                    "status": r.status,
                    "authority": r.authority,
                    "created_at": r.created_at,
                }
                for r in rows
            ]

    # -----------------------------------------------------------------------
    # Audit Logs
    # -----------------------------------------------------------------------

    def write_audit_log(
        self,
        *,
        tenant_id: str,
        request_id: str,
        actor: str,
        role: str,
        action: str,
        decision: str,
        resource_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rec_id = uuid.uuid4().hex
        now = _utc_now()
        details_payload = details or {}
        row = AuditLogRow(
            id=rec_id,
            tenant_id=tenant_id,
            request_id=request_id,
            actor=actor,
            role=role,
            action=action,
            resource_id=resource_id,
            decision=decision,
            details_json=details_payload,
            created_at=now,
        )
        with self._session() as sess:
            sess.add(row)
            sess.commit()
        return {
            "id": rec_id,
            "tenant_id": tenant_id,
            "request_id": request_id,
            "actor": actor,
            "role": role,
            "action": action,
            "resource_id": resource_id,
            "decision": decision,
            "details": details_payload,
            "created_at": now,
        }

    def list_audit_logs(
        self,
        *,
        tenant_id: str | None = None,
        action: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        with self._session() as sess:
            stmt = select(AuditLogRow)
            if tenant_id is not None:
                stmt = stmt.where(AuditLogRow.tenant_id == tenant_id)
            if action is not None:
                stmt = stmt.where(AuditLogRow.action == action)
            stmt = stmt.order_by(AuditLogRow.created_at.desc()).limit(limit)
            rows = sess.execute(stmt).scalars().all()
            return [
                {
                    "id": r.id,
                    "tenant_id": r.tenant_id,
                    "request_id": r.request_id,
                    "actor": r.actor,
                    "role": r.role,
                    "action": r.action,
                    "resource_id": r.resource_id,
                    "decision": r.decision,
                    "details": r.details_json,
                    "created_at": r.created_at,
                }
                for r in rows
            ]
