"""Formal SMT backend protocol and isolated subprocess Z3 implementation."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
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
    """Executes SMT-LIB 2.x queries in an isolated Z3 subprocess with hard limits."""

    def __init__(self, python_executable: str | None = None) -> None:
        self._python = python_executable or sys.executable
        self._src_dir = str(Path(__file__).resolve().parents[2])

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

        env = dict(os.environ)
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{self._src_dir}:{existing_pp}" if existing_pp else self._src_dir

        # Wall-clock safeguard slightly above internal Z3 timeout
        wall_timeout_s = max(0.05, (limits.timeout_ms / 1000.0) + 2.0)

        try:
            proc = subprocess.run(
                [self._python, "-m", "mmve.formal._z3_worker"],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                timeout=wall_timeout_s,
                env=env,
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

        data = json.loads(proc.stdout.strip())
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
