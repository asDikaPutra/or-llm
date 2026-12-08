"""Automated regression test suite for Adversarial Mathematical Model Verification (M01–M20).

Verifies against the real MMVE + Z3 + HiGHS engine (no mocks, no LLM judge, no auto-repair)
that:
- Reference PSIR SHA-256 remains strictly immutable across all 20 independent runs.
- All 20 mutations pass MIR schema & dimensional checks and reach formal verification.
- Zero faulty models pass the Strict Formal Verification Gate (FAR = 0.0%).
- All 7 equivalent models pass the gate (FRR = 0.0%), with M17/M18 raw-value differences
  explicitly distinguished from objective preference equivalence.
- Zero rejected models invoke the optimization solver (solver_gate_bypass_count == 0).
- 100% of Z3 counterexamples (14/14) are independently re-validated in exact rational arithmetic.
"""

from __future__ import annotations

import pytest

from benchmarks.run_adversarial_verification_test import run_adversarial_suite


@pytest.fixture(scope="module")
def adversarial_results() -> dict:
    return run_adversarial_suite(save_path=None)


def test_adversarial_acceptance_criteria_and_metrics(adversarial_results: dict) -> None:
    m = adversarial_results["metrics"]
    assert m["psir_hash_immutable"] is True
    assert m["total_cases"] == 20
    assert m["equivalent_cases"] == 7
    assert m["faulty_cases"] == 13
    assert m["true_acceptance"] == 7
    assert m["true_rejection"] == 13
    assert m["false_acceptance"] == 0
    assert m["false_rejection"] == 0
    assert m["inconclusive_count"] == 0
    assert m["false_acceptance_rate"] == 0.0
    assert m["false_rejection_rate"] == 0.0
    assert m["inconclusive_rate"] == 0.0
    assert m["mutation_score"] == 1.0
    assert m["counterexamples_checked"] == 14
    assert m["counterexamples_valid"] == 14
    assert m["counterexample_validity_rate"] == 1.0
    assert m["solver_gate_bypass_count"] == 0


def test_all_20_mutations_reach_formal_stage_and_pass_verdict(adversarial_results: dict) -> None:
    locked_sha = adversarial_results["psir_sha256_locked"]
    for case in adversarial_results["cases"]:
        assert case["psir_sha256"] == locked_sha
        assert case["mir_schema_status"] == "PASSED"
        assert case["static_failures"] == [], f"{case['test_id']} stopped at static stage: {case['static_failures']}"
        assert case["verdict"] == "PASS", f"{case['test_id']} failed verdict: {case}"
        if case["expected_decision"] == "REJECT":
            assert case["actual_gate_decision"] == "FAILED"
            assert case["solver_invoked"] is False
            assert case["counterexample_validation"]["all_valid"] is True
        else:
            assert case["actual_gate_decision"] == "PASSED_FORMALLY_VERIFIED"
            assert case["solver_invoked"] is True


def test_specific_contract_nuances_m05_m06_m17_m18_m19(adversarial_results: dict) -> None:
    by_id = {c["test_id"]: c for c in adversarial_results["cases"]}

    # M01 baseline exact solution
    m01_sol = by_id["M01"]["solver_summary"]
    assert m01_sol["primal_values"] == {"x[A]": 40.0, "x[B]": 20.0}
    assert m01_sol["recomputed_psir_objective_exact"] == "2200000"
    assert m01_sol["solution_verification_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"

    # M05 fails BOTH soundness and completeness with 2 independently valid counterexamples
    assert by_id["M05"]["soundness_status"] == "FAILED"
    assert by_id["M05"]["completeness_status"] == "FAILED"
    assert set(by_id["M05"]["counterexample_validation"]["details"].keys()) == {"PO-SOUND", "PO-COMP"}

    # M06 integer restriction uses QF_LIRA and finds fractional witness
    assert by_id["M06"]["z3_logic"] == "QF_LIRA"
    assert by_id["M06"]["completeness_status"] == "FAILED"

    # M17 (2x obj) and M18 (+100000 obj) under preference_only contract (require_reported_value=False):
    # - Formal gate proves PO-OBJ-PREF (PASSED_FORMALLY_VERIFIED)
    # - HiGHS solves to identical optimal decision (40, 20)
    # - Solution verifier PASSES end-to-end (VERIFIED_OPTIMAL_WITHIN_TOLERANCE) while authoritatively
    #   reporting PSIR business profit "2200000" and transparently marking objective_value_matches_mir=False.
    for mid, raw_obj in (("M17", "4400000"), ("M18", "2300000")):
        assert by_id[mid]["actual_gate_decision"] == "PASSED_FORMALLY_VERIFIED"
        assert by_id[mid]["objective_preference_status"] == "PASSED"
        sol = by_id[mid]["solver_summary"]
        assert sol["primal_values"] == {"x[A]": 40.0, "x[B]": 20.0}
        assert sol["recomputed_mir_objective_exact"] == raw_obj
        assert sol["recomputed_psir_objective_exact"] == "2200000"
        assert sol["reported_business_objective_exact"] == "2200000"
        assert sol["objective_contract"] == "preference_only"
        assert sol["objective_value_matches_mir"] is False
        assert sol["solution_verification_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
        assert sol["sol_psir_obj_check"]["passed"] is True

    # M19 infeasible model rejected on completeness AND diagnosed as empty feasible region by DIAG-VAC
    assert by_id["M19"]["completeness_status"] == "FAILED"
    assert by_id["M19"]["vacuity_details"]["feasible_region_empty"] is True
    assert by_id["M19"]["vacuity_details"]["preference_vacuous"] is True


def test_value_equivalent_contract_blocks_m17_m18_before_solver_and_accepts_scaled_m17() -> None:
    """When PSIR requires objective value equivalence (require_reported_value=True):
    - M17 (kappa=1) and M18 (+100000) MUST be rejected by FRM-06 (PO-OBJ-VAL) BEFORE solver runs.
    - M17 with explicit unit scale kappa=1/2 (1/2 * 2*f == f) MUST pass BOTH Formal Gate and Solution Verifier.
    """
    import copy
    from fractions import Fraction

    from benchmarks.run_adversarial_verification_test import (
        DECISION_MAPPING,
        _m17,
        _m18,
        build_baseline_mir,
        build_reference_psir,
    )
    from mmve.llm.extractor import confirm_psir
    from mmve.solver.pipeline import verify_and_solve
    from mmve.types import GateDecision, GatePolicy, RuleStatus

    ref_psir, _ = build_reference_psir()
    val_psir = copy.deepcopy(ref_psir)
    val_psir["baseline"] = {"status": "draft"}
    val_psir["objective"]["require_reported_value"] = True
    val_psir, _ = confirm_psir(val_psir, authority="value_equivalent_contract_test")

    # 1. M17 with kappa=1 -> rejected BEFORE solver by FRM-06 (PO-OBJ-VAL), while FRM-05 (PO-OBJ-PREF) still PASSED
    m17_mir = build_baseline_mir()
    _m17(m17_mir)
    res_m17 = verify_and_solve(
        psir=val_psir,
        mir=m17_mir,
        decision_mapping=copy.deepcopy(DECISION_MAPPING),
        objective_unit_scale=Fraction(1),
        policy=GatePolicy.STRICT_FORMAL,
    )
    assert res_m17.blocked_by_gate is True
    assert res_m17.solver_result is None
    rules_m17 = {r.rule_id: r for r in res_m17.verification_report.rules}
    assert rules_m17["FRM-05"].status == RuleStatus.PASSED
    assert rules_m17["FRM-06"].status == RuleStatus.FAILED

    # 2. M18 (+100000) -> rejected BEFORE solver by FRM-06 (PO-OBJ-VAL), while FRM-05 (PO-OBJ-PREF) still PASSED
    m18_mir = build_baseline_mir()
    _m18(m18_mir)
    res_m18 = verify_and_solve(
        psir=val_psir,
        mir=m18_mir,
        decision_mapping=copy.deepcopy(DECISION_MAPPING),
        objective_unit_scale=Fraction(1),
        policy=GatePolicy.STRICT_FORMAL,
    )
    assert res_m18.blocked_by_gate is True
    assert res_m18.solver_result is None
    rules_m18 = {r.rule_id: r for r in res_m18.verification_report.rules}
    assert rules_m18["FRM-05"].status == RuleStatus.PASSED
    assert rules_m18["FRM-06"].status == RuleStatus.FAILED

    # 3. M17 with explicit unit scale kappa=1/2 -> PASSES BOTH Formal Gate (PO-OBJ-VAL) AND Solution Verifier!
    res_m17_scaled = verify_and_solve(
        psir=val_psir,
        mir=m17_mir,
        decision_mapping=copy.deepcopy(DECISION_MAPPING),
        objective_unit_scale=Fraction(1, 2),
        policy=GatePolicy.STRICT_FORMAL,
    )
    assert res_m17_scaled.blocked_by_gate is False
    assert res_m17_scaled.verification_report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
    rules_scaled = {r.rule_id: r for r in res_m17_scaled.verification_report.rules}
    assert rules_scaled["FRM-05"].status == RuleStatus.PASSED
    assert rules_scaled["FRM-06"].status == RuleStatus.PASSED
    sv = res_m17_scaled.solution_verification
    assert sv is not None
    assert sv.status.value == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
    assert sv.objective_contract == "value_equivalent"
    assert sv.objective_value_matches_mir is True
    assert sv.objective_unit_scale == "1/2"
    assert sv.recomputed_mir_objective_exact == "4400000"
    assert sv.reported_business_objective_exact == "2200000"
    assert sv.business_decision == {"qty": {"A": "40", "B": "20"}}

