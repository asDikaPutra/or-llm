"""Thread-safe asynchronous job manager for MMVE FastAPI service.

Executes blocking MMVE formal verification, LangGraph repair loops, and HiGHS solves
on a bounded ThreadPoolExecutor so FastAPI's asyncio event loop stays responsive.
Supports idempotency keys, structured progress events (for SSE/polling), cancellation
of queued jobs, and optional webhook callbacks for external business systems.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
import threading
from typing import Any, Callable
import uuid

import httpx

from mmve.api.schemas import JobEvent, JobKind, JobRecord, JobStatus


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


WebhookSender = Callable[[str, dict[str, Any]], bool]


def _default_webhook_sender(url: str, payload: dict[str, Any]) -> bool:
    try:
        resp = httpx.post(url, json=payload, timeout=5.0)
        return 200 <= resp.status_code < 300
    except Exception:
        return False


ProgressCallback = Callable[[str, str], None]
JobFn = Callable[[ProgressCallback], dict[str, Any]]


class JobManager:
    """In-process bounded async job queue with clean separation for future Redis/Celery swap."""

    def __init__(
        self,
        *,
        max_workers: int = 2,
        webhook_sender: WebhookSender | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="mmve-job")
        self._jobs: dict[str, JobRecord] = {}
        self._futures: dict[str, Future[None]] = {}
        self._idempotency_index: dict[str, str] = {}
        self._webhook_sender: WebhookSender = webhook_sender or _default_webhook_sender
        self._closed = False

    def submit(
        self,
        *,
        kind: JobKind,
        fn: JobFn,
        idempotency_key: str | None = None,
        webhook_url: str | None = None,
    ) -> tuple[JobRecord, bool]:
        """Submit an async job; returns (job_record, deduplicated)."""
        with self._lock:
            if self._closed:
                raise RuntimeError("JobManager is shut down")

            if idempotency_key:
                existing_id = self._idempotency_index.get(f"{kind.value}:{idempotency_key}")
                if existing_id and existing_id in self._jobs:
                    return self._jobs[existing_id].model_copy(deep=True), True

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
            self._jobs[job_id] = record
            if idempotency_key:
                self._idempotency_index[f"{kind.value}:{idempotency_key}"] = job_id

            fut = self._executor.submit(self._run_job, job_id, fn)
            self._futures[job_id] = fut
            return record.model_copy(deep=True), False

    def _emit_event(self, job_id: str, stage: str, message: str) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return
            rec.progress_stage = stage
            rec.events.append(JobEvent(timestamp=_utc_now(), stage=stage, message=message))

    def _run_job(self, job_id: str, fn: JobFn) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None or rec.status == JobStatus.CANCELLED:
                return
            rec.status = JobStatus.RUNNING
            rec.started_at = _utc_now()
            rec.progress_stage = "running"
            rec.events.append(JobEvent(timestamp=rec.started_at, stage="running", message="Worker started job."))

        try:
            result = fn(lambda stage, msg: self._emit_event(job_id, stage, msg))
        except Exception as exc:
            with self._lock:
                rec = self._jobs[job_id]
                rec.status = JobStatus.FAILED
                rec.finished_at = _utc_now()
                rec.progress_stage = "failed"
                rec.error = str(exc)
                rec.events.append(JobEvent(timestamp=rec.finished_at, stage="failed", message=f"Job failed: {exc}"))
                snapshot = rec.model_copy(deep=True)
        else:
            with self._lock:
                rec = self._jobs[job_id]
                rec.status = JobStatus.SUCCEEDED
                rec.finished_at = _utc_now()
                rec.progress_stage = "completed"
                rec.result = result
                rec.events.append(JobEvent(timestamp=rec.finished_at, stage="completed", message="Job completed."))
                snapshot = rec.model_copy(deep=True)

        if snapshot.webhook_url:
            delivered = self._webhook_sender(snapshot.webhook_url, snapshot.model_dump(mode="json"))
            with self._lock:
                if job_id in self._jobs:
                    self._jobs[job_id].webhook_delivered = delivered

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            return rec.model_copy(deep=True) if rec is not None else None

    def list_jobs(self, *, status: JobStatus | None = None, limit: int = 50) -> list[JobRecord]:
        with self._lock:
            items = list(self._jobs.values())
            if status is not None:
                items = [j for j in items if j.status == status]
            items.sort(key=lambda j: j.created_at, reverse=True)
            return [j.model_copy(deep=True) for j in items[:limit]]

    def cancel(self, job_id: str) -> JobRecord | None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return None
            if rec.status != JobStatus.QUEUED:
                return rec.model_copy(deep=True)
            fut = self._futures.get(job_id)
            if fut is not None and fut.cancel():
                now = _utc_now()
                rec.status = JobStatus.CANCELLED
                rec.finished_at = now
                rec.progress_stage = "cancelled"
                rec.events.append(JobEvent(timestamp=now, stage="cancelled", message="Job cancelled before execution."))
            return rec.model_copy(deep=True)

    def wait_for(self, job_id: str, timeout: float = 15.0) -> JobRecord | None:
        """Helper (primarily for tests/CLI) to wait until a submitted job completes."""
        with self._lock:
            fut = self._futures.get(job_id)
        if fut is not None:
            fut.result(timeout=timeout)
        return self.get(job_id)

    def shutdown(self, *, wait: bool = True) -> None:
        with self._lock:
            self._closed = True
        self._executor.shutdown(wait=wait)
