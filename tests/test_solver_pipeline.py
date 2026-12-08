"""Automated tests for Phase 9 deterministic compiler, HiGHS adapter, solution verifier, and E2E pipeline."""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path
from typing import Any

import pytest

from benchmarks.suite import build_phase7_suite
from mmve.llm import (
    PipelineOutcomeStatus,
    ScriptedChatModel,
    confirm_psir,
    run_llm_verification_pipeline,
)
from mmve.solver import (
    MIRCompilationError,
    SolutionTolerances,
    SolutionVerificationStatus,
    SolverOptions,
    SolverResult,
    SolverStatus,
    check_compiled_equivalence_on_assignment,
    check_compiler_determinism,
    compile_mir,
    solve_verified_llm_result,
    solve_with_highs,
    verify_and_solve,
    verify_solution,
)
from mmve.types import GateDecision


REPO_ROOT = Path(__file__).resolve().parents[1]
MIR_VALID = REPO_ROOT / "fixtures" / "mir" / "valid"
MIR_INVALID = REPO_ROOT / "fixtures" / "mir" / "invalid"
SPEC_DIR = REPO_ROOT / "fixtures" / "problem_spec"


def _minimal_mir(
    *,
    variables: list[dict[str, Any]],
    constraints: list[dict[str, Any]],
    objective_sense: str = "min",
    objective_expr: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "mir_version": "0.1.0",
        "model_id": "synthetic_test",
        "base_units": [],
        "sets": [],
        "parameters": [],
        "variables": variables,
        "constraints": constraints,
        "objective": {
            "id": "obj",
            "sense": objective_sense,
            "expression": objective_expr
            or {"op": "literal", "value": "0", "unit": {}},
        },
    }


def test_compiler_rejects_invalid_mir_and_is_deterministic_on_valid_fixtures() -> None:
    with pytest.raises(MIRCompilationError):
        compile_mir(MIR_INVALID / "non_affine_product.json")

    for name in ("production.json", "shift_assignment.json", "inventory.json", "integer_empty_sum.json"):
        instance, compiled = compile_mir(MIR_VALID / name)
        assert check_compiler_determinism(instance)
        assert len(compiled.compiled_sha256) == 64


def test_compiler_handles_constant_contradiction_integer_empty_sum() -> None:
    """integer_empty_sum has 0 == 1 alongside an unbounded free integer -> MUST be INFEASIBLE, not UNBOUNDED."""
    instance, compiled = compile_mir(MIR_VALID / "integer_empty_sum.json")
    assert compiled.has_compile_time_infeasibility
    assert len(compiled.constant_rows) == 1
    assert not compiled.constant_rows[0].satisfied

    res = solve_with_highs(compiled)
    assert res.status == SolverStatus.INFEASIBLE
    assert not res.has_primal_solution

    ver = verify_solution(instance=instance, compiled=compiled, solver_result=res)
    assert ver.status == SolutionVerificationStatus.VERIFIED_INFEASIBLE_REPORTED


def test_compiler_exact_integer_bound_tightening_and_infeasibility() -> None:
    # 3/2 <= x <= 5/2 for integer x  ==>  unique integer x = 2
    mir_feasible = _minimal_mir(
        variables=[
            {
                "id": "x",
                "for_each": [],
                "unit": {},
                "domain": "integer",
                "lower": {"op": "literal", "value": "3/2", "unit": {}},
                "upper": {"op": "literal", "value": "5/2", "unit": {}},
            }
        ],
        constraints=[],
        objective_sense="min",
        objective_expr={
            "op": "add",
            "args": [
                {"op": "variable", "id": "x", "indices": []},
                {"op": "literal", "value": "-7/3", "unit": {}},
            ],
        },
    )
    inst, comp = compile_mir(mir_feasible)
    assert comp.columns[0].lower_exact == Fraction(2)
    assert comp.columns[0].upper_exact == Fraction(2)
    assert comp.quantization_loss_detected  # -7/3 is not exact in binary float

    res = solve_with_highs(comp)
    assert res.status == SolverStatus.OPTIMAL
    assert res.primal_values["x"] == pytest.approx(2.0)
    assert res.objective_value == pytest.approx(2.0 - 7.0 / 3.0)

    ver = verify_solution(instance=inst, compiled=comp, solver_result=res)
    assert ver.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert ver.exact_rational_feasible is True
    assert ver.recomputed_mir_objective_exact == "-1/3"

    # 3/2 <= x <= 7/4 for integer x  ==>  ceil(3/2)=2 > floor(7/4)=1  ==>  compile-time INFEASIBLE
    mir_infeas = _minimal_mir(
        variables=[
            {
                "id": "x",
                "for_each": [],
                "unit": {},
                "domain": "integer",
                "lower": {"op": "literal", "value": "3/2", "unit": {}},
                "upper": {"op": "literal", "value": "7/4", "unit": {}},
            }
        ],
        constraints=[],
    )
    _, comp_inf = compile_mir(mir_infeas)
    assert comp_inf.has_compile_time_infeasibility
    assert solve_with_highs(comp_inf).status == SolverStatus.INFEASIBLE


def test_unbounded_lp_and_zero_variable_model_handled_honestly() -> None:
    mir_unb = _minimal_mir(
        variables=[
            {
                "id": "x",
                "for_each": [],
                "unit": {},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {}},
            }
        ],
        constraints=[],
        objective_sense="max",
        objective_expr={"op": "variable", "id": "x", "indices": []},
    )
    inst_u, comp_u = compile_mir(mir_unb)
    res_u = solve_with_highs(comp_u)
    assert res_u.status == SolverStatus.UNBOUNDED
    ver_u = verify_solution(instance=inst_u, compiled=comp_u, solver_result=res_u)
    assert ver_u.status == SolutionVerificationStatus.UNBOUNDED_REPORTED

    # Zero-variable model via empty set with satisfied constant constraint 0 <= 5 and offset 7
    mir_zero = {
        "mir_version": "0.1.0",
        "model_id": "zero_vars",
        "base_units": [],
        "sets": [{"id": "E", "members": []}],
        "parameters": [],
        "variables": [{"id": "x", "for_each": [{"set": "E", "as": ["i"]}], "unit": {}, "domain": "real"}],
        "constraints": [
            {
                "id": "ok_const",
                "for_each": [],
                "relation": "le",
                "left": {"op": "literal", "value": "0", "unit": {}},
                "right": {"op": "literal", "value": "5", "unit": {}},
            }
        ],
        "objective": {
            "id": "obj",
            "sense": "min",
            "expression": {"op": "literal", "value": "7", "unit": {}},
        },
    }
    inst_z, comp_z = compile_mir(mir_zero)
    res_z = solve_with_highs(comp_z)
    assert res_z.status == SolverStatus.OPTIMAL
    assert res_z.objective_value == pytest.approx(7.0)
    ver_z = verify_solution(instance=inst_z, compiled=comp_z, solver_result=res_z)
    assert ver_z.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert ver_z.recomputed_mir_objective_exact == "7"


def test_differential_compiler_equivalence_and_highs_presolve_parity() -> None:
    suite = build_phase7_suite()
    for case_id in ("base_prod_2x2", "base_shift_3x2", "base_batch_integer", "base_inv_T2", "base_epigraph_abs_dev"):
        case = next(c for c in suite if c.id == case_id)
        inst, comp = compile_mir(case.mir)

        # Differential check on boundary / zero / fractional assignments
        coords = sorted(inst.variables.keys())
        for val in (Fraction(0), Fraction(1), Fraction(1, 2), Fraction(-1), Fraction(3)):
            ok, details = check_compiled_equivalence_on_assignment(
                inst, comp, {c: val for c in coords}
            )
            assert ok, f"{case_id} mismatch at {val}: {details}"

        res_on = solve_with_highs(comp, SolverOptions(presolve="on"))
        res_off = solve_with_highs(comp, SolverOptions(presolve="off"))
        assert res_on.status == SolverStatus.OPTIMAL
        assert res_off.status == SolverStatus.OPTIMAL
        assert res_on.objective_value == pytest.approx(res_off.objective_value, rel=1e-6, abs=1e-6)


def test_solution_verifier_rejects_faulty_solutions_and_never_exaggerates_status() -> None:
    suite = build_phase7_suite()
    inv = next(c for c in suite if c.id == "base_inv_T2")
    inst, comp = compile_mir(inv.mir)
    good = solve_with_highs(comp)
    assert good.status == SolverStatus.OPTIMAL

    # Baseline clean solution passes
    clean_rep = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=good,
        psir=inv.psir,
        decision_mapping=inv.decision_mapping,
    )
    assert clean_rep.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert clean_rep.exact_rational_feasible is True
    assert clean_rep.recomputed_mir_objective_exact == "23000"
    assert clean_rep.recomputed_psir_objective_exact == "23000"

    # Tampered integrality
    bad_int = good.model_copy(deep=True)
    bad_int.primal_values["open_slot[P1]"] = 0.25
    assert (
        verify_solution(instance=inst, compiled=comp, solver_result=bad_int, psir=inv.psir, decision_mapping=inv.decision_mapping).status
        == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
    )

    # Tampered objective
    bad_obj = good.model_copy(deep=True)
    bad_obj.objective_value = 9999.0
    assert (
        verify_solution(instance=inst, compiled=comp, solver_result=bad_obj, psir=inv.psir, decision_mapping=inv.decision_mapping).status
        == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
    )

    # Missing coordinate
    bad_missing = good.model_copy(deep=True)
    bad_missing.primal_values.pop("order_kg[P2]")
    assert (
        verify_solution(instance=inst, compiled=comp, solver_result=bad_missing).status
        == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
    )

    # Suboptimal solver status MUST NOT be upgraded to optimal
    subopt = good.model_copy(deep=True)
    subopt.status = SolverStatus.FEASIBLE_SUBOPTIMAL
    sub_rep = verify_solution(
        instance=inst, compiled=comp, solver_result=subopt, psir=inv.psir, decision_mapping=inv.decision_mapping
    )
    assert sub_rep.status == SolutionVerificationStatus.VERIFIED_FEASIBLE_NOT_OPTIMAL

    # Excessive MIP gap on OPTIMAL claim MUST be downgraded
    big_gap = good.model_copy(deep=True)
    big_gap.mip_rel_gap = 0.05
    gap_rep = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=big_gap,
        psir=inv.psir,
        decision_mapping=inv.decision_mapping,
        tolerances=SolutionTolerances(max_accepted_mip_rel_gap=1e-4),
    )
    assert gap_rep.status == SolutionVerificationStatus.VERIFIED_FEASIBLE_NOT_OPTIMAL

    # UNBOUNDED_OR_INFEASIBLE reported honestly
    ambig = SolverResult(
        solver_name="highs",
        solver_version="test",
        status=SolverStatus.UNBOUNDED_OR_INFEASIBLE,
        raw_status="kUnboundedOrInfeasible",
    )
    assert (
        verify_solution(instance=inst, compiled=comp, solver_result=ambig).status
        == SolutionVerificationStatus.UNBOUNDED_OR_INFEASIBLE_REPORTED
    )


def test_verify_and_solve_enforces_hard_gate_and_verifies_cross_domain() -> None:
    suite = build_phase7_suite()

    # 1. Valid LP with fractional exact optimum (56000/3)
    prod = next(c for c in suite if c.id == "base_prod_2x2")
    e2e_prod = verify_and_solve(
        psir=prod.psir,
        mir=prod.mir,
        decision_mapping=prod.decision_mapping,
        checks=prod.checks,
        cases=prod.cases,
        preferences=prod.preferences,
        profile_id=prod.id,
    )
    assert not e2e_prod.blocked_by_gate
    assert e2e_prod.gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED.value
    assert e2e_prod.solution_verification is not None
    assert e2e_prod.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e_prod.solution_verification.recomputed_mir_objective_exact == "56000/3"
    assert e2e_prod.solution_verification.recomputed_psir_objective_exact == "56000/3"

    # 2. Valid Epigraph (Regime 2)
    epi = next(c for c in suite if c.id == "base_epigraph_abs_dev")
    e2e_epi = verify_and_solve(
        psir=epi.psir,
        mir=epi.mir,
        decision_mapping=epi.decision_mapping,
        checks=epi.checks,
        cases=epi.cases,
        preferences=epi.preferences,
        objective_regime=epi.objective_regime,
        profile_id=epi.id,
    )
    assert not e2e_epi.blocked_by_gate
    assert e2e_epi.solution_verification is not None
    assert e2e_epi.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e_epi.solution_verification.recomputed_psir_objective_exact == "0"

    # 3. Faulted mutant MUST be blocked by gate (compiler & solver never invoked)
    mut = next(c for c in suite if c.category == "fault_injected")
    e2e_mut = verify_and_solve(
        psir=mut.psir,
        mir=mut.mir,
        decision_mapping=mut.decision_mapping,
        checks=mut.checks,
        cases=mut.cases,
        preferences=mut.preferences,
        profile_id=mut.id,
    )
    assert e2e_mut.blocked_by_gate
    assert e2e_mut.gate_decision == GateDecision.FAILED.value
    assert e2e_mut.compiled_summary is None
    assert e2e_mut.solver_result is None
    assert e2e_mut.solution_verification is None

    # 4. Unconfirmed draft PSIR MUST be blocked by gate
    draft = next(c for c in suite if c.id == "ctrl_draft_open_question")
    e2e_draft = verify_and_solve(
        psir=draft.psir,
        mir=draft.mir,
        decision_mapping=draft.decision_mapping,
        checks=draft.checks,
        cases=draft.cases,
        preferences=draft.preferences,
        profile_id=draft.id,
    )
    assert e2e_draft.blocked_by_gate
    assert e2e_draft.gate_decision == GateDecision.INCONCLUSIVE.value
    assert e2e_draft.solver_result is None


def test_phase8_llm_repair_to_phase9_compile_solve_verify_end_to_end() -> None:
    """Full pipeline: Draft LLM fault -> MMVE Gate -> LangGraph Repair -> Verified -> HiGHS -> Independent Verifier."""
    suite = build_phase7_suite()
    prod = next(c for c in suite if c.id == "base_prod_2x2")
    confirmed_psir, psir_sha = confirm_psir(prod.psir, authority="test_owner")

    # Attempt 1: flipped objective sense (min instead of max); Attempt 2: repaired MIR
    bad_mir = copy.deepcopy(prod.mir)
    bad_mir["objective"]["sense"] = "min"

    model = ScriptedChatModel(
        responses=[
            json.dumps({"mir": bad_mir, "decision_mapping": prod.decision_mapping, "rationale": "initial faulty"}),
            json.dumps({"mir": prod.mir, "decision_mapping": prod.decision_mapping, "rationale": "repaired"}),
        ]
    )
    llm_res = run_llm_verification_pipeline(
        model,
        confirmed_psir,
        checks=prod.checks,
        cases=prod.cases,
        preferences=prod.preferences,
        max_repairs=2,
    )
    assert llm_res.status == PipelineOutcomeStatus.VERIFIED
    assert llm_res.attempts_used == 2

    e2e = solve_verified_llm_result(
        pipeline_result=llm_res,
        confirmed_psir=confirmed_psir,
    )
    assert not e2e.blocked_by_gate
    assert e2e.solver_result is not None
    assert e2e.solver_result.status == SolverStatus.OPTIMAL
    assert e2e.solution_verification is not None
    assert e2e.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e.solution_verification.recomputed_psir_objective_exact == "56000/3"

    # Anti-tamper check: mutating confirmed_psir after Phase 8 must raise ValueError
    tampered_psir = copy.deepcopy(confirmed_psir)
    tampered_psir["data"]["capacity_hours"]["machine"] = "999"
    with pytest.raises(ValueError, match="PSIR integrity mismatch"):
        solve_verified_llm_result(pipeline_result=llm_res, confirmed_psir=tampered_psir)
