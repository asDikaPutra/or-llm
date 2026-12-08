"""Phase 9 evaluation: Compiler differential testing, HiGHS vs Z3 exact cross-check, and end-to-end solution verification.

Runs reproducible verification across all valid Phase 3/7 models covering LP, IP binary,
IP general integer, MILP, infeasible specs, epigraph (Regime 2), constant-row edge cases,
plus fault-injected solution audits and gate-blocked controls.
"""

from __future__ import annotations

from fractions import Fraction
import json
from pathlib import Path
import random
import time
from typing import Any

import z3

from benchmarks.suite import build_phase7_suite
from mmve.mir.analyzer import CanonicalInstance, VarCoord
from mmve.solver import (
    SolutionTolerances,
    SolutionVerificationStatus,
    SolverOptions,
    SolverStatus,
    check_compiled_equivalence_on_assignment,
    check_compiler_determinism,
    compile_mir,
    format_var_coord,
    solve_with_highs,
    verify_and_solve,
    verify_solution,
)
from mmve.types import GateDecision, format_rational


REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = REPO_ROOT / "benchmarks" / "results" / "phase9_solver_eval.json"


def _z3_rational(q: Fraction) -> Any:
    if q.denominator == 1:
        return z3.RealVal(q.numerator)
    return z3.RealVal(f"{q.numerator}/{q.denominator}")


def _z3_independent_solve(instance: CanonicalInstance, timeout_ms: int = 5000) -> dict[str, Any]:
    """Independent exact-rational Z3 Optimize() cross-check directly from CanonicalInstance.

    Bypasses CompiledOptimizationModel and HiGHS completely to serve as an
    independent mathematical oracle for differential testing.
    """
    opt = z3.Optimize()
    opt.set("timeout", timeout_ms)

    z3_vars: dict[VarCoord, Any] = {}
    for coord in sorted(instance.variables.keys()):
        var = instance.variables[coord]
        name = format_var_coord(coord)
        if var.domain in ("integer", "binary"):
            v = z3.Int(name)
            if var.domain == "binary":
                opt.add(v >= 0, v <= 1)
        else:
            v = z3.Real(name)
        if var.lower is not None:
            opt.add(v >= _z3_rational(var.lower))
        if var.upper is not None:
            opt.add(v <= _z3_rational(var.upper))
        z3_vars[coord] = v

    for con in instance.constraints:
        expr = _z3_rational(con.expr.constant)
        for coord, coeff in con.expr.coeffs:
            expr = expr + _z3_rational(coeff) * z3_vars[coord]
        if con.relation == "le":
            opt.add(expr <= 0)
        elif con.relation == "ge":
            opt.add(expr >= 0)
        else:
            opt.add(expr == 0)

    obj_expr = _z3_rational(instance.objective.expr.constant)
    for coord, coeff in instance.objective.expr.coeffs:
        obj_expr = obj_expr + _z3_rational(coeff) * z3_vars[coord]

    handle = opt.minimize(obj_expr) if instance.objective.sense == "min" else opt.maximize(obj_expr)
    res = opt.check()
    if res == z3.unsat:
        return {"status": "INFEASIBLE", "objective_exact": None}
    if res != z3.sat:
        return {"status": "UNKNOWN", "objective_exact": None}

    val = opt.lower(handle) if instance.objective.sense == "min" else opt.upper(handle)
    val_str = str(val)
    if "oo" in val_str or "epsilon" in val_str:
        return {"status": "UNBOUNDED", "objective_exact": None}

    # Evaluate exact rational objective from Z3 model
    model = opt.model()
    exact_obj = instance.objective.expr.constant
    for coord, coeff in instance.objective.expr.coeffs:
        mv = model.eval(z3_vars[coord], model_completion=True)
        if z3.is_int_value(mv):
            q = Fraction(mv.as_long())
        elif z3.is_rational_value(mv):
            q = Fraction(mv.numerator_as_long(), mv.denominator_as_long())
        else:
            return {"status": "UNKNOWN", "objective_exact": None}
        exact_obj += coeff * q

    return {"status": "OPTIMAL", "objective_exact": format_rational(exact_obj)}


def _sample_assignments(instance: CanonicalInstance, n_samples: int = 50, seed: int = 2026) -> list[dict[VarCoord, Fraction]]:
    """Generate deterministic boundary, integer, fractional, and out-of-bounds test assignments."""
    rng = random.Random(seed)
    samples: list[dict[VarCoord, Fraction]] = []
    coords = sorted(instance.variables.keys())

    # 1. All-zero, all-one, lower-bound, upper-bound corner assignments
    samples.append({c: Fraction(0) for c in coords})
    samples.append({c: Fraction(1) for c in coords})
    samples.append({
        c: (instance.variables[c].lower if instance.variables[c].lower is not None else Fraction(-1))
        for c in coords
    })
    samples.append({
        c: (instance.variables[c].upper if instance.variables[c].upper is not None else Fraction(5))
        for c in coords
    })

    # 2. Mixed rational / integer / negative random assignments
    pool = [Fraction(-2), Fraction(-1, 2), Fraction(0), Fraction(1, 3), Fraction(1, 2), Fraction(1), Fraction(3, 2), Fraction(2), Fraction(4)]
    for _ in range(max(0, n_samples - len(samples))):
        asgn: dict[VarCoord, Fraction] = {}
        for c in coords:
            var = instance.variables[c]
            if var.domain == "binary":
                asgn[c] = rng.choice([Fraction(0), Fraction(1), Fraction(1, 2), Fraction(2)])
            elif var.domain == "integer":
                asgn[c] = rng.choice([Fraction(-1), Fraction(0), Fraction(1), Fraction(2), Fraction(3), Fraction(1, 2)])
            else:
                asgn[c] = rng.choice(pool)
        samples.append(asgn)
    return samples


def run_phase9_evaluation() -> dict[str, Any]:
    suite = build_phase7_suite()
    valid_cases = [c for c in suite if c.category == "valid_baseline"]
    # Add representative faulted & inconclusive gate-blocked controls
    blocked_controls = [
        next(c for c in suite if c.category == "fault_injected"),
        next(c for c in suite if c.id == "ctrl_draft_open_question"),
    ]

    # --- Part A & B: Compiler Differential Testing + HiGHS presolve on/off + Z3 exact cross-check ---
    differential_results: list[dict[str, Any]] = []
    total_assignments_checked = 0
    total_assignment_mismatches = 0
    presolve_agreements = 0
    z3_checked = 0
    z3_agreements = 0

    # Also include fixtures/mir/valid/integer_empty_sum.json (compile-time exact constant contradiction)
    extra_mir_paths = [REPO_ROOT / "fixtures" / "mir" / "valid" / "integer_empty_sum.json"]

    for case in valid_cases:
        instance, compiled = compile_mir(case.mir)
        deterministic = check_compiler_determinism(instance)
        assignments = _sample_assignments(instance, n_samples=50)
        mismatches = 0
        for asgn in assignments:
            ok, _ = check_compiled_equivalence_on_assignment(instance, compiled, asgn)
            total_assignments_checked += 1
            if not ok:
                mismatches += 1
                total_assignment_mismatches += 1

        res_on = solve_with_highs(compiled, SolverOptions(presolve="on"))
        res_off = solve_with_highs(compiled, SolverOptions(presolve="off"))
        presolve_match = (res_on.status == res_off.status) and (
            (res_on.objective_value is None and res_off.objective_value is None)
            or (
                res_on.objective_value is not None
                and res_off.objective_value is not None
                and abs(res_on.objective_value - res_off.objective_value) <= 1e-6
            )
        )
        if presolve_match:
            presolve_agreements += 1

        # Independent exact Z3 cross-check
        z3_res = _z3_independent_solve(instance, timeout_ms=5000)
        z3_match: bool | None = None
        if z3_res["status"] != "UNKNOWN":
            z3_checked += 1
            if z3_res["status"] == res_on.status.value:
                if z3_res["objective_exact"] is None:
                    z3_match = True
                elif res_on.objective_value is not None:
                    z3_match = abs(float(Fraction(z3_res["objective_exact"])) - res_on.objective_value) <= 1e-6
                else:
                    z3_match = False
            else:
                z3_match = False
            if z3_match:
                z3_agreements += 1

        differential_results.append(
            {
                "case_id": case.id,
                "model_class": compiled.model_class.value,
                "num_cols": len(compiled.columns),
                "num_rows": len(compiled.rows),
                "compiler_deterministic": deterministic,
                "assignments_checked": len(assignments),
                "assignment_mismatches": mismatches,
                "highs_presolve_on_status": res_on.status.value,
                "highs_presolve_on_obj": res_on.objective_value,
                "highs_presolve_on_ms": res_on.runtime_ms,
                "highs_presolve_off_status": res_off.status.value,
                "highs_presolve_off_obj": res_off.objective_value,
                "presolve_differential_match": presolve_match,
                "z3_exact_status": z3_res["status"],
                "z3_exact_obj": z3_res["objective_exact"],
                "z3_differential_match": z3_match,
            }
        )

    for mir_path in extra_mir_paths:
        instance, compiled = compile_mir(mir_path)
        deterministic = check_compiler_determinism(instance)
        assignments = _sample_assignments(instance, n_samples=25)
        mismatches = 0
        for asgn in assignments:
            ok, _ = check_compiled_equivalence_on_assignment(instance, compiled, asgn)
            total_assignments_checked += 1
            if not ok:
                mismatches += 1
                total_assignment_mismatches += 1
        res_on = solve_with_highs(compiled, SolverOptions(presolve="on"))
        res_off = solve_with_highs(compiled, SolverOptions(presolve="off"))
        presolve_match = res_on.status == res_off.status
        if presolve_match:
            presolve_agreements += 1
        z3_res = _z3_independent_solve(instance, timeout_ms=5000)
        z3_checked += 1
        z3_match = z3_res["status"] == res_on.status.value
        if z3_match:
            z3_agreements += 1
        differential_results.append(
            {
                "case_id": f"fixture_{mir_path.stem}",
                "model_class": compiled.model_class.value,
                "num_cols": len(compiled.columns),
                "num_rows": len(compiled.rows),
                "compiler_deterministic": deterministic,
                "assignments_checked": len(assignments),
                "assignment_mismatches": mismatches,
                "highs_presolve_on_status": res_on.status.value,
                "highs_presolve_on_obj": res_on.objective_value,
                "highs_presolve_on_ms": res_on.runtime_ms,
                "highs_presolve_off_status": res_off.status.value,
                "highs_presolve_off_obj": res_off.objective_value,
                "presolve_differential_match": presolve_match,
                "z3_exact_status": z3_res["status"],
                "z3_exact_obj": z3_res["objective_exact"],
                "z3_differential_match": z3_match,
            }
        )

    # --- Part C: Full End-to-End MMVE Gate -> Compiler -> HiGHS -> Independent Solution Verifier ---
    e2e_results: list[dict[str, Any]] = []
    for case in valid_cases:
        t0 = time.perf_counter()
        e2e = verify_and_solve(
            psir=case.psir,
            mir=case.mir,
            decision_mapping=case.decision_mapping,
            checks=case.checks,
            cases=case.cases,
            preferences=case.preferences,
            explicit_candidate_observations=case.explicit_candidate_observations,
            objective_unit_scale=case.objective_unit_scale,
            objective_regime=case.objective_regime,
            profile_id=case.id,
        )
        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        sol_ver = e2e.solution_verification
        e2e_results.append(
            {
                "case_id": case.id,
                "blocked_by_gate": e2e.blocked_by_gate,
                "gate_decision": e2e.gate_decision,
                "solver_status": e2e.solver_result.status.value if e2e.solver_result else None,
                "solution_verification_status": sol_ver.status.value if sol_ver else None,
                "exact_rational_feasible": sol_ver.exact_rational_feasible if sol_ver else None,
                "recomputed_mir_obj_exact": sol_ver.recomputed_mir_objective_exact if sol_ver else None,
                "recomputed_psir_obj_exact": sol_ver.recomputed_psir_objective_exact if sol_ver else None,
                "violations": sol_ver.violations if sol_ver else [],
                "total_e2e_ms": total_ms,
            }
        )

    gate_control_results: list[dict[str, Any]] = []
    for ctrl in blocked_controls:
        e2e = verify_and_solve(
            psir=ctrl.psir,
            mir=ctrl.mir,
            decision_mapping=ctrl.decision_mapping,
            checks=ctrl.checks,
            cases=ctrl.cases,
            preferences=ctrl.preferences,
            explicit_candidate_observations=ctrl.explicit_candidate_observations,
            profile_id=ctrl.id,
        )
        gate_control_results.append(
            {
                "case_id": ctrl.id,
                "blocked_by_gate": e2e.blocked_by_gate,
                "gate_decision": e2e.gate_decision,
                "solver_invoked": e2e.solver_result is not None,
            }
        )

    # --- Part D: Independent Solution Verifier Fault-Injection Audit ---
    inv_case = next(c for c in valid_cases if c.id == "base_inv_T2")
    inv_inst, inv_comp = compile_mir(inv_case.mir)
    inv_base_sol = solve_with_highs(inv_comp)

    fault_audits: list[dict[str, Any]] = []

    def _audit(name: str, tampered_sol: Any, expected_status: SolutionVerificationStatus) -> None:
        rep = verify_solution(
            instance=inv_inst,
            compiled=inv_comp,
            solver_result=tampered_sol,
            psir=inv_case.psir,
            decision_mapping=inv_case.decision_mapping,
        )
        fault_audits.append(
            {
                "fault": name,
                "expected_status": expected_status.value,
                "actual_status": rep.status.value,
                "detected_as_expected": rep.status == expected_status,
                "violations": rep.violations,
            }
        )

    # 1. Integrality violation on binary slot
    s1 = inv_base_sol.model_copy(deep=True)
    s1.primal_values["open_slot[P1]"] = 0.5
    _audit("integrality_violation", s1, SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH)

    # 2. Negative bound violation
    s2 = inv_base_sol.model_copy(deep=True)
    s2.primal_values["order_kg[P1]"] = -0.5
    _audit("bound_violation", s2, SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH)

    # 3. Constraint violation (order exceeds capacity)
    s3 = inv_base_sol.model_copy(deep=True)
    s3.primal_values["order_kg[P1]"] = 9.0
    _audit("constraint_violation", s3, SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH)

    # 4. Tampered solver objective value
    s4 = inv_base_sol.model_copy(deep=True)
    s4.objective_value = (s4.objective_value or 0.0) - 500.0
    _audit("tampered_objective", s4, SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH)

    # 5. Derived observation mismatch (stock_kg tampered)
    s5 = inv_base_sol.model_copy(deep=True)
    s5.primal_values["stock_kg[P2]"] = s5.primal_values["stock_kg[P2]"] + 2.0
    _audit("derived_observation_mismatch", s5, SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH)

    # 6. Dishonest OPTIMAL with huge MIP gap (must NOT be accepted as optimal)
    s6 = inv_base_sol.model_copy(deep=True)
    s6.mip_rel_gap = 0.25
    _audit("exaggerated_optimal_with_large_gap", s6, SolutionVerificationStatus.VERIFIED_FEASIBLE_NOT_OPTIMAL)

    # 7. Suboptimal status with feasible primal (must remain VERIFIED_FEASIBLE_NOT_OPTIMAL)
    s7 = inv_base_sol.model_copy(deep=True)
    s7.status = SolverStatus.FEASIBLE_SUBOPTIMAL
    _audit("suboptimal_time_limit_solution", s7, SolutionVerificationStatus.VERIFIED_FEASIBLE_NOT_OPTIMAL)

    n_diff_models = len(differential_results)
    e2e_ok = all(
        (not r["blocked_by_gate"])
        and r["gate_decision"] == GateDecision.PASSED_FORMALLY_VERIFIED.value
        and r["solution_verification_status"]
        in (
            SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE.value,
            SolutionVerificationStatus.VERIFIED_INFEASIBLE_REPORTED.value,
        )
        and len(r["violations"]) == 0
        for r in e2e_results
    )
    controls_ok = all(r["blocked_by_gate"] and not r["solver_invoked"] for r in gate_control_results)
    faults_ok = all(r["detected_as_expected"] for r in fault_audits)

    report = {
        "phase": "Phase 9 - Compiler, Solver & Independent Solution Verification",
        "solver_backend": "highspy (HiGHS)",
        "summary": {
            "models_differentially_tested": n_diff_models,
            "all_compilations_deterministic": all(r["compiler_deterministic"] for r in differential_results),
            "compiler_assignments_checked": total_assignments_checked,
            "compiler_assignment_mismatches": total_assignment_mismatches,
            "presolve_on_vs_off_agreements": f"{presolve_agreements}/{n_diff_models}",
            "z3_exact_cross_check_agreements": f"{z3_agreements}/{z3_checked}",
            "e2e_verified_models_passed": f"{sum(1 for r in e2e_results if not r['violations'] and not r['blocked_by_gate'])}/{len(e2e_results)}",
            "gate_blocked_controls_enforced": f"{sum(1 for r in gate_control_results if r['blocked_by_gate'] and not r['solver_invoked'])}/{len(gate_control_results)}",
            "solution_verifier_fault_audits_passed": f"{sum(1 for r in fault_audits if r['detected_as_expected'])}/{len(fault_audits)}",
            "all_phase9_gates_passed": (
                total_assignment_mismatches == 0
                and presolve_agreements == n_diff_models
                and z3_agreements == z3_checked
                and e2e_ok
                and controls_ok
                and faults_ok
            ),
        },
        "differential_testing": differential_results,
        "end_to_end_verified_solve": e2e_results,
        "gate_blocked_controls": gate_control_results,
        "solution_verifier_fault_audits": fault_audits,
    }

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    out = run_phase9_evaluation()
    print(json.dumps(out["summary"], indent=2))
