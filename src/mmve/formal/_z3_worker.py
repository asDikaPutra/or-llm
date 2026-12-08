"""Isolated Z3 worker process invoked by mmve.formal.backend.

Reads a JSON payload from stdin:
  {
    "logic": "QF_LIRA",
    "smt2_body": "...",
    "symbols": [["x_A", "Real"], ...],
    "timeout_ms": 15000,
    "rlimit": 0,
    "memory_mb": 2048,
    "seed": 0
  }
Writes a JSON response to stdout:
  {
    "status": "sat" | "unsat" | "unknown" | "error",
    "backend": "z3",
    "version": "...",
    "elapsed_ms": ...,
    "model": {"x_A": "5/2", ...},
    "reason_unknown": "..."
  }
"""

from __future__ import annotations

import json
import resource
import sys
import time
from typing import Any

import z3


def _apply_memory_limit(memory_mb: int | None) -> None:
    if memory_mb is None or memory_mb <= 0:
        return
    limit_bytes = memory_mb * 1024 * 1024
    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        if hard == resource.RLIM_INFINITY or limit_bytes <= hard:
            resource.setrlimit(resource.RLIMIT_AS, (limit_bytes, hard))
    except (ValueError, OSError):
        # Best-effort OS memory cap; do not fail if host forbids lowering RLIMIT_AS
        pass


def _extract_exact_value(val: z3.ExprRef) -> str:
    if z3.is_rational_value(val):
        frac = val.as_fraction()
        return str(frac.numerator) if frac.denominator == 1 else f"{frac.numerator}/{frac.denominator}"
    if z3.is_int_value(val):
        return str(val.as_long())
    if z3.is_bool(val):
        if z3.is_true(val):
            return "true"
        if z3.is_false(val):
            return "false"
    raise ValueError(f"Non-exact or unsupported Z3 model value: {val!r}")


def main() -> int:
    start = time.perf_counter()
    try:
        payload: dict[str, Any] = json.loads(sys.stdin.read())
    except Exception as exc:
        print(json.dumps({"status": "error", "backend": "z3", "version": z3.get_version_string(), "reason_unknown": f"Invalid worker payload: {exc}"}))
        return 0

    _apply_memory_limit(payload.get("memory_mb"))

    logic = payload.get("logic", "QF_LIRA")
    smt2_body = payload["smt2_body"]
    symbols = payload.get("symbols", [])
    timeout_ms = int(payload.get("timeout_ms", 15000))
    rlimit = int(payload.get("rlimit", 0))
    seed = int(payload.get("seed", 0))

    try:
        z3.set_param("parallel.enable", False)
        solver = z3.SolverFor(logic)
        solver.set("timeout", timeout_ms)
        solver.set("random_seed", seed)
        if rlimit > 0:
            solver.set("rlimit", rlimit)
        solver.from_string(smt2_body)
        result = solver.check()
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 3)

        if result == z3.unsat:
            out = {
                "status": "unsat",
                "backend": "z3",
                "version": z3.get_version_string(),
                "elapsed_ms": elapsed_ms,
                "model": {},
                "reason_unknown": "",
            }
        elif result == z3.sat:
            model = solver.model()
            extracted: dict[str, str] = {}
            for name, sort_name in symbols:
                const = z3.Real(name) if sort_name == "Real" else z3.Int(name)
                evaluated = model.eval(const, model_completion=True)
                extracted[name] = _extract_exact_value(evaluated)
            out = {
                "status": "sat",
                "backend": "z3",
                "version": z3.get_version_string(),
                "elapsed_ms": elapsed_ms,
                "model": extracted,
                "reason_unknown": "",
            }
        else:
            out = {
                "status": "unknown",
                "backend": "z3",
                "version": z3.get_version_string(),
                "elapsed_ms": elapsed_ms,
                "model": {},
                "reason_unknown": solver.reason_unknown() or "unknown",
            }
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start) * 1000.0, 3)
        out = {
            "status": "error",
            "backend": "z3",
            "version": z3.get_version_string(),
            "elapsed_ms": elapsed_ms,
            "model": {},
            "reason_unknown": str(exc),
        }

    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
