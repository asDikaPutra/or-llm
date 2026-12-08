"""Persistent, tenant-isolated asynchronous JobManager backed by SQLAlchemy (PostgreSQL/SQLite).

Executes blocking MMVE formal verification, LangGraph repair loops, and HiGHS solves
on a bounded ThreadPoolExecutor while persisting every state transition and event to
`DatabaseStore`. Supports tenant-scoped idempotency keys, cancellation of queued jobs,
SSRF-validated outbound webhooks, HMAC-SHA256 webhook signing, and exponential backoff retry.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
import json
import threading
import time
from typing import Any, Callable
import uuid

import httpx

from mmve.api.persistence import DatabaseStore
from mmve.api.schemas import JobEvent, JobKind, JobRecord, JobStatus
from mmve.api.security import SSRFViolationError, sign_webhook_payload, validate_webhook_url


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


WebhookSender = Callable[[str, dict[str, Any]], bool]
ProgressCallback = Callable[[str, str], None]
JobFn = Callable[[ProgressCallback], dict[str, Any]]


def build_secure_webhook_sender(
    *,
    signing_secret: str | None = None,
    allow_private_ips: bool = False,
    allowed_hosts: list[str] | None = None,
    max_retries: int = 3,
    timeout_s: float = 5.0,
) -> WebhookSender:
    """Create an SSRF-checked, HMAC-signed webhook sender with bounded exponential backoff."""

    def _send(url: str, payload: dict[str, Any]) -> bool:
        try:
            safe_url = validate_webhook_url(
                url,
                allow_private_ips=allow_private_ips,
                allowed_hosts=allowed_hosts,
                resolve_dns=not allow_private_ips,
            )
        except SSRFViolationError:
            return False

        body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
        headers = {"Content-Type": "application/json", "User-Agent": "MMVE-Webhook/1.0"}
        if signing_secret:
            headers["X-MMVE-Signature"] = sign_webhook_payload(body, signing_secret)

        for attempt in range(max_retries):
            try:
                resp = httpx.post(safe_url, content=body, headers=headers, timeout=timeout_s, follow_redirects=False)
                if 200 <= resp.status_code < 300:
                    return True
            except Exception:
                pass
            if attempt + 1 < max_retries:
                time.sleep(0.25 * (2**attempt))
        return False

    return _send


class JobManager:
    """Persistent bounded async job manager backed by DatabaseStore (PostgreSQL/SQLite)."""

    def __init__(
        self,
        *,
        store: DatabaseStore | None = None,
        max_workers: int = 2,
        webhook_sender: WebhookSender | None = None,
        webhook_signing_secret: str | None = None,
        webhook_allow_private_ips: bool = False,
        webhook_allowed_hosts: list[str] | None = None,
    ) -> None:
        self.store = store or DatabaseStore()
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="mmve-job")
        self._futures: dict[str, Future[None]] = {}
        self._webhook_sender: WebhookSender = webhook_sender or build_secure_webhook_sender(
            signing_secret=webhook_signing_secret,
            allow_private_ips=webhook_allow_private_ips,
            allowed_hosts=webhook_allowed_hosts,
        )
        self._closed = False

    def submit(
        self,
        *,
        kind: JobKind,
        fn: JobFn,
        tenant_id: str = "default",
        created_by: str = "anonymous",
        idempotency_key: str | None = None,
        webhook_url: str | None = None,
    ) -> tuple[JobRecord, bool]:
        """Submit a persistent async job; returns (job_record, deduplicated)."""
        with self._lock:
            if self._closed:
                raise RuntimeError("JobManager is shut down")

            if idempotency_key:
                existing = self.store.find_job_by_idempotency(
                    tenant_id=tenant_id,
                    kind=kind,
                    idempotency_key=idempotency_key,
                )
                if existing is not None:
                    return existing, True

            job_id = uuid.uuid4().hex
            now = _utc_now()
            record = JobRecord(
                job_id=job_id,
                kind=kind,
                status=JobStatus.QUEUED,
                progress_stage="queued",
                created_at=now,
                idempotency_key=idempotency_key,
                webhook_url=webhook_url,
                events=[JobEvent(timestamp=now, stage="queued", message=f"Job {kind.value} queued.")],
            )
            saved = self.store.create_job(record, tenant_id=tenant_id, created_by=created_by)
            fut = self._executor.submit(self._run_job, job_id, fn)
            self._futures[job_id] = fut
            return saved, False

    def _emit_event(self, job_id: str, stage: str, message: str) -> None:
        with self._lock:
            rec = self.store.get_job(job_id)
            if rec is None:
                return
            rec.progress_stage = stage
            rec.events.append(JobEvent(timestamp=_utc_now(), stage=stage, message=message))
            self.store.update_job(rec)

    def _run_job(self, job_id: str, fn: JobFn) -> None:
        with self._lock:
            rec = self.store.get_job(job_id)
            if rec is None or rec.status == JobStatus.CANCELLED:
                return
            rec.status = JobStatus.RUNNING
            rec.started_at = _utc_now()
            rec.progress_stage = "running"
            rec.events.append(JobEvent(timestamp=rec.started_at, stage="running", message="Worker started job."))
            self.store.update_job(rec)

        try:
            result = fn(lambda stage, msg: self._emit_event(job_id, stage, msg))
        except Exception as exc:
            with self._lock:
                rec = self.store.get_job(job_id)
                if rec is None:
                    return
                rec.status = JobStatus.FAILED
                rec.finished_at = _utc_now()
                rec.progress_stage = "failed"
                rec.error = str(exc)
                rec.events.append(JobEvent(timestamp=rec.finished_at, stage="failed", message=f"Job failed: {exc}"))
                snapshot = self.store.update_job(rec) or rec
        else:
            with self._lock:
                rec = self.store.get_job(job_id)
                if rec is None:
                    return
                rec.status = JobStatus.SUCCEEDED
                rec.finished_at = _utc_now()
                rec.progress_stage = "completed"
                rec.result = result
                rec.events.append(JobEvent(timestamp=rec.finished_at, stage="completed", message="Job completed."))
                snapshot = self.store.update_job(rec) or rec

        if snapshot.webhook_url:
            delivered = self._webhook_sender(snapshot.webhook_url, snapshot.model_dump(mode="json"))
            with self._lock:
                rec = self.store.get_job(job_id)
                if rec is not None:
                    rec.webhook_delivered = delivered
                    self.store.update_job(rec)

    def get(self, job_id: str, *, tenant_id: str | None = None) -> JobRecord | None:
        return self.store.get_job(job_id, tenant_id=tenant_id)

    def list_jobs(
        self,
        *,
        tenant_id: str | None = None,
        status: JobStatus | None = None,
        limit: int = 50,
    ) -> list[JobRecord]:
        return self.store.list_jobs(tenant_id=tenant_id, status=status, limit=limit)

    def cancel(self, job_id: str, *, tenant_id: str | None = None) -> JobRecord | None:
        with self._lock:
            rec = self.store.get_job(job_id, tenant_id=tenant_id)
            if rec is None:
                return None
            if rec.status != JobStatus.QUEUED:
                return rec
            fut = self._futures.get(job_id)
            if fut is not None and fut.cancel():
                now = _utc_now()
                rec.status = JobStatus.CANCELLED
                rec.finished_at = now
                rec.progress_stage = "cancelled"
                rec.events.append(JobEvent(timestamp=now, stage="cancelled", message="Job cancelled before execution."))
                return self.store.update_job(rec) or rec
            return rec

    def wait_for(self, job_id: str, timeout: float = 15.0) -> JobRecord | None:
        with self._lock:
            fut = self._futures.get(job_id)
        if fut is not None:
            fut.result(timeout=timeout)
        return self.get(job_id)

    def shutdown(self, *, wait: bool = True) -> None:
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=wait)
