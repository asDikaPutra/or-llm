"""Formal SMT backend protocol and isolated subprocess Z3 implementation."""

from __future__ import annotations

import atexit
from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import sys
import threading
from typing import Protocol

from mmve.types import parse_rational


@dataclass(frozen=True)
class ResourceLimits:
    """Resource budget for a single SMT obligation query."""

    timeout_ms: int = 15000
    rlimit: int = 0
    memory_mb: int = 2048
    seed: int = 0


@dataclass(frozen=True)
class BackendResult:
    """Normalized tri-state result from any SMT backend."""

    status: str  # "sat" | "unsat" | "unknown" | "timeout" | "error"
    backend: str
    version: str
    logic: str
    smt2_sha256: str
    elapsed_ms: float
    model: dict[str, Fraction] = field(default_factory=dict)
    reason_unknown: str = ""
    smt2_script: str = ""


class SMTBackend(Protocol):
    """Solver-independent interface for executing canonical SMT-LIB 2.x queries."""

    def solve(
        self,
        *,
        logic: str,
        smt2_body: str,
        symbols: list[tuple[str, str]],
        limits: ResourceLimits,
    ) -> BackendResult:
        ...


class Z3SubprocessBackend:
    """Executes SMT-LIB 2.x queries in an isolated Z3 subprocess with hard limits.

    By default reuses one isolated persistent subprocess across queries (creating
    a fresh Z3 Solver per query inside the worker) to avoid ~500ms Python+libz3
    startup overhead on every obligation. On timeout, OOM, or worker crash, the
    subprocess is immediately killed and cleanly respawned on the next query.
    """

    def __init__(
        self,
        python_executable: str | None = None,
        *,
        persistent: bool = True,
    ) -> None:
        self._python = python_executable or sys.executable
        self._src_dir = str(Path(__file__).resolve().parents[2])
        self._persistent = persistent
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        atexit.register(self.close)

    def _build_env(self) -> dict[str, str]:
        env = dict(os.environ)
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{self._src_dir}:{existing_pp}" if existing_pp else self._src_dir
        return env

    def _ensure_worker(self) -> subprocess.Popen[str]:
        if self._proc is None or self._proc.poll() is not None:
            self._proc = subprocess.Popen(
                [self._python, "-m", "mmve.formal._z3_worker", "--persistent"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
                env=self._build_env(),
            )
        return self._proc

    def _close_unlocked(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
        except OSError:
            pass
        if proc.poll() is None:
            proc.kill()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            pass

    def close(self) -> None:
        """Terminate any active isolated Z3 subprocess cleanly."""
        with self._lock:
            self._close_unlocked()

    def _kill_worker(self) -> None:
        self._close_unlocked()

    def __enter__(self) -> "Z3SubprocessBackend":
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _parse_worker_json(
        self,
        raw_line: str,
        *,
        logic: str,
        smt2_hash: str,
        full_smt2: str,
    ) -> BackendResult:
        data = json.loads(raw_line)
        raw_status = data.get("status", "error")
        reason = data.get("reason_unknown", "")
        if raw_status == "unknown" and "timeout" in reason.lower():
            raw_status = "timeout"

        parsed_model: dict[str, Fraction] = {}
        if raw_status == "sat":
            try:
                for k, v in data.get("model", {}).items():
                    parsed_model[k] = parse_rational(v)
            except Exception as exc:
                return BackendResult(
                    status="error",
                    backend=data.get("backend", "z3"),
                    version=data.get("version", "unknown"),
                    logic=logic,
                    smt2_sha256=smt2_hash,
                    elapsed_ms=float(data.get("elapsed_ms", 0.0)),
                    reason_unknown=f"Failed to parse exact rational model: {exc}",
                    smt2_script=full_smt2,
                )

        return BackendResult(
            status=raw_status,
            backend=data.get("backend", "z3"),
            version=data.get("version", "unknown"),
            logic=logic,
            smt2_sha256=smt2_hash,
            elapsed_ms=float(data.get("elapsed_ms", 0.0)),
            model=parsed_model,
            reason_unknown=reason,
            smt2_script=full_smt2,
        )

    def solve(
        self,
        *,
        logic: str,
        smt2_body: str,
        symbols: list[tuple[str, str]],
        limits: ResourceLimits,
    ) -> BackendResult:
        full_smt2 = f"(set-logic {logic})\n{smt2_body}\n(check-sat)\n(get-model)\n"
        smt2_hash = hashlib.sha256(full_smt2.encode("utf-8")).hexdigest()

        payload = {
            "logic": logic,
            "smt2_body": smt2_body,
            "symbols": [[name, sort] for name, sort in symbols],
            "timeout_ms": limits.timeout_ms,
            "rlimit": limits.rlimit,
            "memory_mb": limits.memory_mb,
            "seed": limits.seed,
        }
        wall_timeout_s = max(0.05, (limits.timeout_ms / 1000.0) + 2.0)

        if not self._persistent:
            try:
                proc = subprocess.run(
                    [self._python, "-m", "mmve.formal._z3_worker"],
                    input=json.dumps(payload),
                    text=True,
                    capture_output=True,
                    timeout=wall_timeout_s,
                    env=self._build_env(),
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return BackendResult(
                    status="timeout",
                    backend="z3",
                    version="unknown",
                    logic=logic,
                    smt2_sha256=smt2_hash,
                    elapsed_ms=float(limits.timeout_ms),
                    reason_unknown=f"Subprocess exceeded wall-clock timeout ({wall_timeout_s:.2f}s)",
                    smt2_script=full_smt2,
                )
            if proc.returncode != 0 or not proc.stdout.strip():
                return BackendResult(
                    status="error",
                    backend="z3",
                    version="unknown",
                    logic=logic,
                    smt2_sha256=smt2_hash,
                    elapsed_ms=0.0,
                    reason_unknown=(proc.stderr.strip() or f"Worker exited with code {proc.returncode}"),
                    smt2_script=full_smt2,
                )
            return self._parse_worker_json(
                proc.stdout.strip(), logic=logic, smt2_hash=smt2_hash, full_smt2=full_smt2
            )

        # Persistent isolated subprocess mode (thread-safe, fresh Solver per query inside worker)
        with self._lock:
            proc = self._ensure_worker()
            assert proc.stdin is not None and proc.stdout is not None
            try:
                proc.stdin.write(json.dumps(payload) + "\n")
                proc.stdin.flush()
            except OSError as exc:
                self._kill_worker()
                return BackendResult(
                    status="error",
                    backend="z3",
                    version="unknown",
                    logic=logic,
                    smt2_sha256=smt2_hash,
                    elapsed_ms=0.0,
                    reason_unknown=f"Worker pipe write failed: {exc}",
                    smt2_script=full_smt2,
                )

            ready, _, _ = select.select([proc.stdout], [], [], wall_timeout_s)
            if not ready:
                self._kill_worker()
                return BackendResult(
                    status="timeout",
                    backend="z3",
                    version="unknown",
                    logic=logic,
                    smt2_sha256=smt2_hash,
                    elapsed_ms=float(limits.timeout_ms),
                    reason_unknown=f"Subprocess exceeded wall-clock timeout ({wall_timeout_s:.2f}s)",
                    smt2_script=full_smt2,
                )

            raw_line = proc.stdout.readline().strip()
            if not raw_line:
                stderr_msg = proc.stderr.read().strip() if proc.stderr else ""
                self._kill_worker()
                return BackendResult(
                    status="error",
                    backend="z3",
                    version="unknown",
                    logic=logic,
                    smt2_sha256=smt2_hash,
                    elapsed_ms=0.0,
                    reason_unknown=stderr_msg or "Isolated Z3 worker terminated unexpectedly",
                    smt2_script=full_smt2,
                )

        return self._parse_worker_json(
            raw_line, logic=logic, smt2_hash=smt2_hash, full_smt2=full_smt2
        )


_DEFAULT_BACKEND_LOCK = threading.Lock()
_DEFAULT_Z3_BACKEND: Z3SubprocessBackend | None = None


def get_default_z3_backend() -> Z3SubprocessBackend:
    """Return the shared isolated persistent Z3 subprocess backend."""
    global _DEFAULT_Z3_BACKEND
    with _DEFAULT_BACKEND_LOCK:
        if _DEFAULT_Z3_BACKEND is None:
            _DEFAULT_Z3_BACKEND = Z3SubprocessBackend(persistent=True)
        return _DEFAULT_Z3_BACKEND
