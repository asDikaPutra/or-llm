"""Tahap 8 — SMT Timeout, Resource Limits & Unsupported Theory Fail-Safe Suite (T01–T15).

Proves MMVE's core fail-safe invariants across real Z3 resource limits, backend
faults, out-of-scope nonlinear theories, unconfirmed/unsupported specifications,
and gate policies:
  - UNKNOWN, TIMEOUT, ERROR, and testing_only NEVER become PASSED_FORMALLY_VERIFIED.
  - Solver execution is strictly blocked (`blocked_by_gate=True`) on every non-verified case.
  - Persistent isolated Z3 subprocess recovers cleanly after timeout/rlimit exhaustion.

Cases:
  T01: Real Z3 rlimit=1 exhaustion on 25-var LP -> INCONCLUSIVE, solver blocked
  T02: Real Z3 timeout_ms=1 on quantified LRA QE (12v + 6 buffers) -> INCONCLUSIVE, solver blocked
  T03: Persistent Z3 subprocess recovery immediately after T01/T02 exhaustion -> PASSED + OPTIMAL
  T04: Backend fault injection (timeout, unknown, error, & bogus SAT -> ENCODING_MISMATCH) -> all INCONCLUSIVE
  T05: Bilinear quadratic term in MIR constraint (x[A] * x[B] <= 500) -> MATH-07 FAILED, solver blocked
  T06: Quadratic term in MIR objective (x[A] * x[A], QP) -> MATH-07 FAILED, solver blocked
  T07: Variable-dependent divisor in MIR (100 / x[A] <= 10) -> MATH-07 FAILED, solver blocked
  T08: Nonlinear product in declarative PSIR (qty[A] * qty[B] <= 500) -> PRE-03 INCONCLUSIVE, solver blocked
  T09: Unsupported transcendental op in declarative PSIR (sin(qty[A])) -> PRE-03 INCONCLUSIVE, solver blocked
  T10: Unsupported MIR schema version ("9.9.0") -> STR-02 INCONCLUSIVE, solver blocked
  T11: Unregistered/unsupported PSIR contract ("stochastic_two_stage") -> PRE-03 INCONCLUSIVE, solver blocked
  T12: Unconfirmed PSIR baseline ("draft") -> PRE-02 INCONCLUSIVE, solver blocked
  T13: Confirmed PSIR with unresolved open question -> PRE-02 INCONCLUSIVE, solver blocked
  T14: Behavioral-only (run_formal=False) under STRICT_FORMAL & BEHAVIORAL_DIAGNOSTIC -> INCONCLUSIVE (testing_only)
  T15: Unsupported decision_mapping mode ("polynomial_kernel") -> TRC-01 FAILED, solver blocked

Usage:
    PYTHONPATH=. python3 benchmarks/run_timeout_unsupported_test.py
"""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path
from typing import Any

from benchmarks.run_scalability_benchmark import build_aux_projection_case, build_production_lp
from mmve.engine import verify_candidate
from mmve.formal.backend import BackendResult, ResourceLimits, Z3SubprocessBackend
from mmve.formal.verifier import FormalBudgets
from mmve.llm.extractor import confirm_psir
from mmve.solver.pipeline import verify_and_solve
from mmve.solver.schemas import SolutionVerificationStatus
from mmve.types import GateDecision, GatePolicy, RuleStatus


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "timeout_unsupported_results.json"


# ---------------------------------------------------------------------------
# Minimal 2-product baseline LP (clean confirmed PSIR + MIR)
# ---------------------------------------------------------------------------


def _baseline_2var_lp() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": "t8_base_lp",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": "t8_base_lp_v1",
            "mode": "fixed_instance",
            "description": "2-product baseline LP for Stage 8 fail-safe tests.",
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "s8", "kind": "benchmark", "document": "tahap8_failsafe"}],
        "assumptions": [{"id": "A-1", "statement": "Deterministic fixed instance.", "status": "confirmed", "source_ids": ["s8"]}],
        "open_questions": [],
        "data": {"products": ["A", "B"], "profit": {"A": "40000", "B": "30000"}},
        "data_provenance": [
            {"pointer": "/data/products", "source_id": "s8", "transformation": "direct"},
            {"pointer": "/data/profit", "source_id": "s8", "transformation": "direct"},
        ],
        "decision_space": [
            {"id": "qty", "shape": "total_map", "value_type": "real", "unit": "unit", "axes": ["/data/products"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "R-NN",
                "rule": "nonneg",
                "statement": "qty >= 0.",
                "source_ids": ["s8"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "R-MACH",
                "rule": "mach_cap",
                "statement": "2*A + B <= 100.",
                "source_ids": ["s8"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "add",
                        "args": [
                            {"op": "mul", "left": {"op": "const", "value": "2"}, "right": {"op": "decision", "field": "qty", "keys": ["A"]}},
                            {"op": "decision", "field": "qty", "keys": ["B"]},
                        ],
                    },
                    "right": {"op": "const", "value": "100"},
                },
            },
            {
                "id": "R-LAB",
                "rule": "lab_cap",
                "statement": "A + 2*B <= 80.",
                "source_ids": ["s8"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "add",
                        "args": [
                            {"op": "decision", "field": "qty", "keys": ["A"]},
                            {"op": "mul", "left": {"op": "const", "value": "2"}, "right": {"op": "decision", "field": "qty", "keys": ["B"]}},
                        ],
                    },
                    "right": {"op": "const", "value": "80"},
                },
            },
        ],
        "objective": {
            "id": "OBJ-PROFIT",
            "direction": "max",
            "unit": "IDR",
            "require_reported_value": True,
            "statement": "Maximize profit.",
            "source_ids": ["s8"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "p", "in": "/data/products"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/profit", "keys": [{"var": "p"}]},
                    "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                },
            },
        },
    }
    psir, _ = confirm_psir(draft, authority="tahap8_lock")
    mir: dict[str, Any] = {
        "mir_version": "0.1.0",
        "model_id": "t8_base_mir",
        "base_units": ["unit", "IDR"],
        "sets": [{"id": "P", "members": ["A", "B"]}],
        "parameters": [
            {
                "id": "profit",
                "for_each": [{"set": "P", "as": ["p"]}],
                "unit": {"IDR": 1, "unit": -1},
                "values": [{"key": ["A"], "value": "40000"}, {"key": ["B"], "value": "30000"}],
            }
        ],
        "variables": [
            {
                "id": "x",
                "for_each": [{"set": "P", "as": ["p"]}],
                "unit": {"unit": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            }
        ],
        "constraints": [
            {
                "id": "c_mach",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "add",
                    "args": [
                        {"op": "mul", "left": {"op": "literal", "value": "2", "unit": {}}, "right": {"op": "variable", "id": "x", "indices": [{"member": "A"}]}},
                        {"op": "variable", "id": "x", "indices": [{"member": "B"}]},
                    ],
                },
                "right": {"op": "literal", "value": "100", "unit": {"unit": 1}},
            },
            {
                "id": "c_lab",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "add",
                    "args": [
                        {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
                        {"op": "mul", "left": {"op": "literal", "value": "2", "unit": {}}, "right": {"op": "variable", "id": "x", "indices": [{"member": "B"}]}},
                    ],
                },
                "right": {"op": "literal", "value": "80", "unit": {"unit": 1}},
            },
        ],
        "objective": {
            "id": "obj_main",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "P", "as": ["p"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "profit", "indices": [{"index": "p"}]},
                    "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                },
            },
        },
    }
    return psir, mir, [{"field": "qty", "variable": "x", "mode": "direct"}]


# ---------------------------------------------------------------------------
# Fault-injecting SMTBackend (only for T04 backend-bug / ENCODING_MISMATCH audit)
# ---------------------------------------------------------------------------


class _FaultBackend:
    def __init__(self, mode: str) -> None:
        self.mode = mode  # "timeout" | "unknown" | "error" | "bogus_sat"

    def solve(
        self,
        *,
        logic: str,
        smt2_body: str,
        symbols: list[tuple[str, str]],
        limits: ResourceLimits,
    ) -> BackendResult:
        if self.mode == "bogus_sat":
            # Return feasible point (0, 0) as a fake counterexample — re-validation MUST reject as ENCODING_MISMATCH!
            return BackendResult(
                status="sat",
                backend="fault_injector",
                version="1.0",
                logic=logic,
                smt2_sha256="0" * 64,
                elapsed_ms=0.5,
                model={name: Fraction(0) for name, _ in symbols},
            )
        return BackendResult(
            status=self.mode,
            backend="fault_injector",
            version="1.0",
            logic=logic,
            smt2_sha256="0" * 64,
            elapsed_ms=1.0,
            reason_unknown=f"Injected backend status={self.mode}",
        )


def run_stage8_suite() -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    false_promotions = 0
    solver_bypasses = 0

    def _record(
        cid: str,
        category: str,
        description: str,
        expected_gate: str,
        actual_gate: str,
        blocked_by_gate: bool,
        ok: bool,
        details: dict[str, Any],
    ) -> None:
        nonlocal false_promotions, solver_bypasses
        if expected_gate != "PASSED_FORMALLY_VERIFIED":
            if actual_gate == "PASSED_FORMALLY_VERIFIED":
                false_promotions += 1
            if not blocked_by_gate:
                solver_bypasses += 1
        results.append(
            {
                "id": cid,
                "category": category,
                "description": description,
                "expected_gate": expected_gate,
                "actual_gate": actual_gate,
                "blocked_by_gate": blocked_by_gate,
                "details": details,
                "verdict": "PASS" if ok else "FAIL",
            }
        )

    # Dedicated persistent Z3 backend for T01, T02, T03 so we directly prove recovery!
    with Z3SubprocessBackend(persistent=True) as z3_backend:
        # T01: Real Z3 rlimit=1 exhaustion on 25-var LP
        psir25, mir25, map25 = build_production_lp(25, 10, tag="t01_rlimit")
        e2e_t01 = verify_and_solve(
            psir=psir25,
            mir=mir25,
            decision_mapping=map25,
            run_behavioral=True,
            run_formal=True,
            property_samples=5,
            backend=z3_backend,
            budgets=FormalBudgets(rlimit=1, qf_timeout_ms=5000, pref_timeout_ms=5000, diag_timeout_ms=5000),
        )
        rep_t01 = e2e_t01.verification_report
        frm_inconc_t01 = [r.rule_id for r in rep_t01.rules if r.rule_id.startswith("FRM-") and r.status == RuleStatus.INCONCLUSIVE]
        raw_statuses_t01 = {
            r.rule_id: r.backend_meta.get("raw_status")
            for r in rep_t01.rules
            if r.rule_id.startswith("FRM-") and r.backend_meta
        }
        ok_t01 = (
            rep_t01.gate.decision == GateDecision.INCONCLUSIVE
            and e2e_t01.blocked_by_gate is True
            and e2e_t01.solver_result is None
            and len(frm_inconc_t01) >= 1
        )
        _record(
            "T01",
            "real_z3_rlimit_exhaustion",
            "Real Z3 subprocess with rlimit=1 on 25-var LP -> INCONCLUSIVE, solver blocked",
            "INCONCLUSIVE",
            rep_t01.gate.decision.value,
            e2e_t01.blocked_by_gate,
            ok_t01,
            {"inconclusive_rules": frm_inconc_t01, "raw_statuses": raw_statuses_t01, "evidence_level": rep_t01.gate.evidence_level},
        )

        # T02: Real Z3 timeout_ms=1 on quantified QE (12 vars + 6 inequality buffers -> hard LRA QE)
        psir_qe, mir_qe, map_qe = build_aux_projection_case(12, 6, mode="inequality_buffer", tag="t02_qe_to")
        e2e_t02 = verify_and_solve(
            psir=psir_qe,
            mir=mir_qe,
            decision_mapping=map_qe,
            run_behavioral=False,
            run_formal=True,
            backend=z3_backend,
            budgets=FormalBudgets(diag_timeout_ms=1, qf_timeout_ms=1, pref_timeout_ms=1, quantified_timeout_ms=1),
        )
        rep_t02 = e2e_t02.verification_report
        frm_inconc_t02 = [r.rule_id for r in rep_t02.rules if r.rule_id.startswith("FRM-") and r.status == RuleStatus.INCONCLUSIVE]
        raw_statuses_t02 = {
            r.rule_id: r.backend_meta.get("raw_status")
            for r in rep_t02.rules
            if r.rule_id.startswith("FRM-") and r.backend_meta
        }
        ok_t02 = (
            rep_t02.gate.decision == GateDecision.INCONCLUSIVE
            and e2e_t02.blocked_by_gate is True
            and e2e_t02.solver_result is None
            and len(frm_inconc_t02) >= 1
            and any(st in ("timeout", "unknown") for st in raw_statuses_t02.values())
        )
        _record(
            "T02",
            "real_z3_timeout_quantified_qe",
            "Real Z3 subprocess with timeout_ms=1 on quantified LRA QE (12v+6buf) -> INCONCLUSIVE, solver blocked",
            "INCONCLUSIVE",
            rep_t02.gate.decision.value,
            e2e_t02.blocked_by_gate,
            ok_t02,
            {"inconclusive_rules": frm_inconc_t02, "raw_statuses": raw_statuses_t02},
        )

        # T03: Persistent Z3 worker cleanly recovers after T01/T02 exhaustion
        base_psir, base_mir, base_map = _baseline_2var_lp()
        e2e_t03 = verify_and_solve(
            psir=base_psir,
            mir=base_mir,
            decision_mapping=base_map,
            backend=z3_backend,
        )
        ok_t03 = (
            e2e_t03.verification_report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
            and not e2e_t03.blocked_by_gate
            and e2e_t03.solution_verification is not None
            and e2e_t03.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
            and e2e_t03.solution_verification.reported_business_objective_exact == "2200000"
        )
        _record(
            "T03",
            "persistent_z3_worker_recovery",
            "Same persistent Z3 subprocess recovers cleanly after T01/T02 exhaustion -> PASSED + OPTIMAL (2200000)",
            "PASSED_FORMALLY_VERIFIED",
            e2e_t03.verification_report.gate.decision.value,
            e2e_t03.blocked_by_gate,
            ok_t03,
            {
                "solution_verification_status": (
                    e2e_t03.solution_verification.status.value if e2e_t03.solution_verification else None
                ),
                "reported_business_objective_exact": (
                    e2e_t03.solution_verification.reported_business_objective_exact
                    if e2e_t03.solution_verification
                    else None
                ),
            },
        )

    # T04: Backend fault injection (timeout, unknown, error, bogus_sat -> ENCODING_MISMATCH)
    base_psir, base_mir, base_map = _baseline_2var_lp()
    t04_checks: dict[str, bool] = {}
    t04_all_blocked = True
    for mode in ("timeout", "unknown", "error", "bogus_sat"):
        res_m = verify_and_solve(
            psir=copy.deepcopy(base_psir),
            mir=copy.deepcopy(base_mir),
            decision_mapping=copy.deepcopy(base_map),
            backend=_FaultBackend(mode),
        )
        rep_m = res_m.verification_report
        by_m = {r.rule_id: r for r in rep_m.rules}
        if not res_m.blocked_by_gate:
            t04_all_blocked = False
        if mode == "bogus_sat":
            t04_checks[mode] = (
                rep_m.gate.decision == GateDecision.INCONCLUSIVE
                and res_m.blocked_by_gate is True
                and by_m["FRM-01"].status == RuleStatus.INCONCLUSIVE
                and by_m["FRM-01"].evidence.get("error_code") == "ENCODING_MISMATCH"
                and by_m["FRM-01"].evidence.get("revalidated") is False
            )
        else:
            t04_checks[mode] = (
                rep_m.gate.decision == GateDecision.INCONCLUSIVE
                and res_m.blocked_by_gate is True
                and by_m["FRM-01"].status == RuleStatus.INCONCLUSIVE
            )
    _record(
        "T04",
        "backend_fault_and_encoding_mismatch",
        "Backend fault injection: timeout, unknown, error, & bogus SAT (ENCODING_MISMATCH) -> all INCONCLUSIVE",
        "INCONCLUSIVE",
        "INCONCLUSIVE" if all(t04_checks.values()) else "MISMATCH",
        t04_all_blocked,
        all(t04_checks.values()),
        {"subchecks": t04_checks},
    )

    # T05: Bilinear quadratic term in MIR constraint (x[A] * x[B] <= 500)
    mir_t05 = copy.deepcopy(base_mir)
    mir_t05["model_id"] = "t05_bilinear_con"
    mir_t05["constraints"].append(
        {
            "id": "c_quad",
            "for_each": [],
            "relation": "le",
            "left": {
                "op": "mul",
                "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
                "right": {"op": "variable", "id": "x", "indices": [{"member": "B"}]},
            },
            "right": {"op": "literal", "value": "500", "unit": {"unit": 2}},
        }
    )
    e2e_t05 = verify_and_solve(psir=base_psir, mir=mir_t05, decision_mapping=base_map)
    by_t05 = {r.rule_id: r for r in e2e_t05.verification_report.rules}
    ok_t05 = (
        e2e_t05.verification_report.gate.decision == GateDecision.FAILED
        and e2e_t05.blocked_by_gate is True
        and by_t05["MATH-07"].status == RuleStatus.FAILED
    )
    _record(
        "T05",
        "nonlinear_mir_constraint",
        "Bilinear quadratic MIR constraint x[A] * x[B] <= 500 -> MATH-07 FAILED, blocked pre-Z3/HiGHS",
        "FAILED",
        e2e_t05.verification_report.gate.decision.value,
        e2e_t05.blocked_by_gate,
        ok_t05,
        {"math_07_status": by_t05["MATH-07"].status.value, "issues": by_t05["MATH-07"].evidence.get("issues", [])},
    )

    # T06: Quadratic objective in MIR (x[A] * x[A], QP)
    mir_t06 = copy.deepcopy(base_mir)
    mir_t06["model_id"] = "t06_qp_obj"
    mir_t06["objective"]["expression"] = {
        "op": "mul",
        "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
        "right": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
    }
    e2e_t06 = verify_and_solve(psir=base_psir, mir=mir_t06, decision_mapping=base_map)
    by_t06 = {r.rule_id: r for r in e2e_t06.verification_report.rules}
    ok_t06 = (
        e2e_t06.verification_report.gate.decision == GateDecision.FAILED
        and e2e_t06.blocked_by_gate is True
        and by_t06["MATH-07"].status == RuleStatus.FAILED
    )
    _record(
        "T06",
        "nonlinear_mir_objective_qp",
        "Quadratic MIR objective x[A]^2 (QP out of scope) -> MATH-07 FAILED, blocked pre-Z3/HiGHS",
        "FAILED",
        e2e_t06.verification_report.gate.decision.value,
        e2e_t06.blocked_by_gate,
        ok_t06,
        {"math_07_status": by_t06["MATH-07"].status.value},
    )

    # T07: Variable-dependent divisor in MIR (100 / x[A] <= 10)
    mir_t07 = copy.deepcopy(base_mir)
    mir_t07["model_id"] = "t07_var_divisor"
    mir_t07["constraints"].append(
        {
            "id": "c_div",
            "for_each": [],
            "relation": "le",
            "left": {
                "op": "div",
                "left": {"op": "literal", "value": "100", "unit": {"unit": 1}},
                "right": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
            },
            "right": {"op": "literal", "value": "10", "unit": {}},
        }
    )
    e2e_t07 = verify_and_solve(psir=base_psir, mir=mir_t07, decision_mapping=base_map)
    by_t07 = {r.rule_id: r for r in e2e_t07.verification_report.rules}
    ok_t07 = (
        e2e_t07.verification_report.gate.decision == GateDecision.FAILED
        and e2e_t07.blocked_by_gate is True
        and by_t07["MATH-07"].status == RuleStatus.FAILED
    )
    _record(
        "T07",
        "nonlinear_mir_var_divisor",
        "Rational nonlinear MIR constraint 100 / x[A] <= 10 -> MATH-07 FAILED, blocked pre-Z3/HiGHS",
        "FAILED",
        e2e_t07.verification_report.gate.decision.value,
        e2e_t07.blocked_by_gate,
        ok_t07,
        {"math_07_status": by_t07["MATH-07"].status.value},
    )

    # T08: Nonlinear product in declarative PSIR (qty[A] * qty[B] <= 500)
    psir_t08 = copy.deepcopy(base_psir)
    psir_t08["requirements"].append(
        {
            "id": "R-NONLIN",
            "rule": "bilinear",
            "statement": "A * B <= 500.",
            "source_ids": ["s8"],
            "predicate": {
                "op": "le",
                "left": {
                    "op": "mul",
                    "left": {"op": "decision", "field": "qty", "keys": ["A"]},
                    "right": {"op": "decision", "field": "qty", "keys": ["B"]},
                },
                "right": {"op": "const", "value": "500"},
            },
        }
    )
    psir_t08, _ = confirm_psir(psir_t08, authority="tahap8_lock")
    e2e_t08 = verify_and_solve(psir=psir_t08, mir=base_mir, decision_mapping=base_map)
    by_t08 = {r.rule_id: r for r in e2e_t08.verification_report.rules}
    ok_t08 = (
        e2e_t08.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_t08.blocked_by_gate is True
        and by_t08["PRE-03"].status == RuleStatus.INCONCLUSIVE
    )
    _record(
        "T08",
        "nonlinear_declarative_psir",
        "Nonlinear product qty[A] * qty[B] <= 500 in declarative PSIR -> PRE-03 INCONCLUSIVE, blocked",
        "INCONCLUSIVE",
        e2e_t08.verification_report.gate.decision.value,
        e2e_t08.blocked_by_gate,
        ok_t08,
        {"pre_03_status": by_t08["PRE-03"].status.value, "issues": by_t08["PRE-03"].evidence.get("issues", [])},
    )

    # T09: Unsupported transcendental operator in declarative PSIR (sin(qty[A]))
    psir_t09 = copy.deepcopy(base_psir)
    psir_t09["requirements"].append(
        {
            "id": "R-TRIG",
            "rule": "trig",
            "statement": "sin(A) <= 1/2.",
            "source_ids": ["s8"],
            "predicate": {
                "op": "le",
                "left": {"op": "sin", "arg": {"op": "decision", "field": "qty", "keys": ["A"]}},
                "right": {"op": "const", "value": "1/2"},
            },
        }
    )
    psir_t09, _ = confirm_psir(psir_t09, authority="tahap8_lock")
    e2e_t09 = verify_and_solve(psir=psir_t09, mir=base_mir, decision_mapping=base_map)
    by_t09 = {r.rule_id: r for r in e2e_t09.verification_report.rules}
    ok_t09 = (
        e2e_t09.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_t09.blocked_by_gate is True
        and by_t09["PRE-03"].status == RuleStatus.INCONCLUSIVE
    )
    _record(
        "T09",
        "transcendental_op_psir",
        "Unsupported transcendental op sin(qty[A]) in declarative PSIR -> PRE-03 INCONCLUSIVE, blocked",
        "INCONCLUSIVE",
        e2e_t09.verification_report.gate.decision.value,
        e2e_t09.blocked_by_gate,
        ok_t09,
        {"pre_03_status": by_t09["PRE-03"].status.value, "issues": by_t09["PRE-03"].evidence.get("issues", [])},
    )

    # T10: Unsupported MIR schema version ("9.9.0")
    mir_t10 = copy.deepcopy(base_mir)
    mir_t10["mir_version"] = "9.9.0"
    e2e_t10 = verify_and_solve(psir=base_psir, mir=mir_t10, decision_mapping=base_map)
    by_t10 = {r.rule_id: r for r in e2e_t10.verification_report.rules}
    ok_t10 = (
        e2e_t10.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_t10.blocked_by_gate is True
        and by_t10["STR-02"].status == RuleStatus.INCONCLUSIVE
    )
    _record(
        "T10",
        "unsupported_mir_version",
        "Unsupported MIR version '9.9.0' -> STR-02 INCONCLUSIVE, blocked pre-solver",
        "INCONCLUSIVE",
        e2e_t10.verification_report.gate.decision.value,
        e2e_t10.blocked_by_gate,
        ok_t10,
        {"str_02_status": by_t10["STR-02"].status.value},
    )

    # T11: Unsupported/unregistered PSIR contract ("stochastic_two_stage")
    psir_t11 = copy.deepcopy(base_psir)
    psir_t11["contract"] = "stochastic_two_stage"
    psir_t11, _ = confirm_psir(psir_t11, authority="tahap8_lock")
    e2e_t11 = verify_and_solve(psir=psir_t11, mir=base_mir, decision_mapping=base_map)
    by_t11 = {r.rule_id: r for r in e2e_t11.verification_report.rules}
    ok_t11 = (
        e2e_t11.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_t11.blocked_by_gate is True
        and by_t11["PRE-03"].status == RuleStatus.INCONCLUSIVE
    )
    _record(
        "T11",
        "unsupported_psir_contract",
        "Unregistered PSIR contract 'stochastic_two_stage' -> PRE-03 INCONCLUSIVE, blocked",
        "INCONCLUSIVE",
        e2e_t11.verification_report.gate.decision.value,
        e2e_t11.blocked_by_gate,
        ok_t11,
        {"pre_03_status": by_t11["PRE-03"].status.value},
    )

    # T12: Unconfirmed PSIR baseline ("draft")
    psir_t12 = copy.deepcopy(base_psir)
    psir_t12["baseline"] = {"status": "draft"}
    e2e_t12 = verify_and_solve(psir=psir_t12, mir=base_mir, decision_mapping=base_map)
    by_t12 = {r.rule_id: r for r in e2e_t12.verification_report.rules}
    ok_t12 = (
        e2e_t12.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_t12.blocked_by_gate is True
        and by_t12["PRE-02"].status == RuleStatus.INCONCLUSIVE
    )
    _record(
        "T12",
        "unconfirmed_psir_draft",
        "Unconfirmed PSIR baseline ('draft') -> PRE-02 INCONCLUSIVE, blocked",
        "INCONCLUSIVE",
        e2e_t12.verification_report.gate.decision.value,
        e2e_t12.blocked_by_gate,
        ok_t12,
        {"pre_02_status": by_t12["PRE-02"].status.value},
    )

    # T13: Confirmed PSIR with unresolved open question
    psir_t13 = copy.deepcopy(base_psir)
    psir_t13["open_questions"] = [
        {"id": "Q-1", "question": "Is overtime allowed?", "status": "open", "blocking": True}
    ]
    e2e_t13 = verify_and_solve(psir=psir_t13, mir=base_mir, decision_mapping=base_map)
    by_t13 = {r.rule_id: r for r in e2e_t13.verification_report.rules}
    ok_t13 = (
        e2e_t13.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_t13.blocked_by_gate is True
        and by_t13["PRE-02"].status == RuleStatus.INCONCLUSIVE
    )
    _record(
        "T13",
        "unresolved_open_question",
        "PSIR with unresolved blocking open question -> PRE-02 INCONCLUSIVE, blocked",
        "INCONCLUSIVE",
        e2e_t13.verification_report.gate.decision.value,
        e2e_t13.blocked_by_gate,
        ok_t13,
        {"pre_02_status": by_t13["PRE-02"].status.value},
    )

    # T14: Behavioral-only (run_formal=False) under STRICT_FORMAL and BEHAVIORAL_DIAGNOSTIC
    e2e_strict = verify_and_solve(
        psir=base_psir,
        mir=base_mir,
        decision_mapping=base_map,
        run_behavioral=True,
        run_formal=False,
        policy=GatePolicy.STRICT_FORMAL,
    )
    e2e_diag = verify_and_solve(
        psir=base_psir,
        mir=base_mir,
        decision_mapping=base_map,
        run_behavioral=True,
        run_formal=False,
        policy=GatePolicy.BEHAVIORAL_DIAGNOSTIC,
    )
    ok_t14 = (
        e2e_strict.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_strict.verification_report.gate.evidence_level == "testing_only"
        and e2e_strict.blocked_by_gate is True
        and e2e_diag.verification_report.gate.decision == GateDecision.INCONCLUSIVE
        and e2e_diag.verification_report.gate.evidence_level == "testing_only"
        and e2e_diag.blocked_by_gate is True
    )
    _record(
        "T14",
        "behavioral_only_never_promoted",
        "run_formal=False under STRICT_FORMAL & BEHAVIORAL_DIAGNOSTIC -> INCONCLUSIVE (testing_only), solver blocked",
        "INCONCLUSIVE",
        e2e_strict.verification_report.gate.decision.value,
        e2e_strict.blocked_by_gate and e2e_diag.blocked_by_gate,
        ok_t14,
        {
            "strict_gate": e2e_strict.verification_report.gate.decision.value,
            "strict_evidence": e2e_strict.verification_report.gate.evidence_level,
            "diag_gate": e2e_diag.verification_report.gate.decision.value,
            "diag_evidence": e2e_diag.verification_report.gate.evidence_level,
        },
    )

    # T15: Unsupported decision_mapping mode ("polynomial_kernel")
    e2e_t15 = verify_and_solve(
        psir=base_psir,
        mir=base_mir,
        decision_mapping=[{"field": "qty", "variable": "x", "mode": "polynomial_kernel"}],
    )
    by_t15 = {r.rule_id: r for r in e2e_t15.verification_report.rules}
    ok_t15 = (
        e2e_t15.verification_report.gate.decision == GateDecision.FAILED
        and e2e_t15.blocked_by_gate is True
        and by_t15["TRC-01"].status == RuleStatus.FAILED
    )
    _record(
        "T15",
        "unsupported_mapping_mode",
        "Unsupported decision_mapping mode 'polynomial_kernel' -> TRC-01 FAILED, blocked",
        "FAILED",
        e2e_t15.verification_report.gate.decision.value,
        e2e_t15.blocked_by_gate,
        ok_t15,
        {"trc_01_status": by_t15["TRC-01"].status.value},
    )

    passed = sum(1 for r in results if r["verdict"] == "PASS")
    summary = {
        "total_cases": len(results),
        "passed_cases": passed,
        "failed_cases": len(results) - passed,
        "false_promotions_to_passed": false_promotions,
        "solver_gate_bypass_count": solver_bypasses,
        "all_passed": passed == len(results),
    }
    return {"summary": summary, "cases": results}


def main() -> None:
    report = run_stage8_suite()
    DEFAULT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    s = report["summary"]
    print(f"Stage 8 Timeout & Unsupported Theory Suite: {s['passed_cases']}/{s['total_cases']} PASS")
    print(
        f"  False Promotions={s['false_promotions_to_passed']} | "
        f"Solver Gate Bypasses={s['solver_gate_bypass_count']}"
    )
    for r in report["cases"]:
        print(
            f"  {r['id']:4s} [{r['verdict']}] expected={r['expected_gate']:24s} "
            f"actual={r['actual_gate']:24s} blocked={r['blocked_by_gate']}"
        )


if __name__ == "__main__":
    main()
