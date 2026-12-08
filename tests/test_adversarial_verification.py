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

    # M17 (2x obj) and M18 (+100000 obj): preference-equivalent at formal gate,
    # identical optimal decision (40, 20), raw objective mismatch flagged separately by SOL-PSIR-OBJ
    for mid, raw_obj in (("M17", "4400000"), ("M18", "2300000")):
        assert by_id[mid]["actual_gate_decision"] == "PASSED_FORMALLY_VERIFIED"
        assert by_id[mid]["objective_preference_status"] == "PASSED"
        sol = by_id[mid]["solver_summary"]
        assert sol["primal_values"] == {"x[A]": 40.0, "x[B]": 20.0}
        assert sol["recomputed_mir_objective_exact"] == raw_obj
        assert sol["recomputed_psir_objective_exact"] == "2200000"
        assert sol["sol_psir_obj_check"]["passed"] is False

    # M19 infeasible model rejected on completeness AND diagnosed as empty feasible region by DIAG-VAC
    assert by_id["M19"]["completeness_status"] == "FAILED"
    assert by_id["M19"]["vacuity_details"]["feasible_region_empty"] is True
    assert by_id["M19"]["vacuity_details"]["preference_vacuous"] is True
