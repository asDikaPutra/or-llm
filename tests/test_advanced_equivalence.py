"""Automated regression tests for Tahap 3 — Advanced Mathematical Equivalence & Auxiliary Projection (E01–E18).

Exercises real MMVE + Z3 + HiGHS (no mocks, no LLM judge, no auto-repair) across:
- Tier 2 (triangular_witness): single/dual slacks, multi-hop chains, unit conversion, broken slacks
- Tier 4 (finite_expansion): binary auxiliary disjunction
- Tier 5 (quantified_qe in LRA & LIRA): non-unique variable split, inequality-coupled buffer,
  pure V-representation vs H-representation polytope equivalence, unbounded integer auxiliary QE
- Regime 2 (epigraph) & PO-OBJ-DET: valid epigraph, non-deterministic auxiliary objective, loose bound
- Surrogate relaxation trap & unsupported decision_mapping fail-safe boundary control.
"""

from __future__ import annotations

import pytest

from benchmarks.run_advanced_equivalence_test import run_advanced_equivalence_suite


@pytest.fixture(scope="module")
def advanced_equiv_results() -> dict:
    return run_advanced_equivalence_suite(save_path=None)


def test_advanced_equivalence_metrics_and_strategies(advanced_equiv_results: dict) -> None:
    m = advanced_equiv_results["metrics"]
    assert m["psir_hash_immutable"] is True
    assert m["total_cases"] == 18
    assert m["equivalent_cases"] == 10
    assert m["faulty_cases"] == 7
    assert m["boundary_control_cases"] == 1
    assert m["true_acceptance"] == 10
    assert m["e2e_verified_equivalent"] == 10
    assert m["true_rejection_formal"] == 7
    assert m["boundary_controls_blocked"] == 1
    assert m["false_acceptance"] == 0
    assert m["false_rejection"] == 0
    assert m["inconclusive_count"] == 0
    assert m["solver_gate_bypass_count"] == 0
    assert set(m["strategies_exercised"]) == {
        "direct_qf",
        "triangular_witness",
        "finite_expansion",
        "quantified_qe",
    }


def test_all_18_cases_pass_verdict_and_gate_isolation(advanced_equiv_results: dict) -> None:
    for case in advanced_equiv_results["cases"]:
        assert case["verdict"] == "PASS", f"{case['test_id']} failed: {case}"
        if case["expected"] == "ACCEPT":
            assert case["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
            assert case["e2e_solution_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
            assert case["business_decision"] == {"qty": {"A": "40", "B": "20"}}
            assert case["reported_business_objective_exact"] == "2200000"
        else:
            assert case["actual_gate"] == "FAILED"
            assert case["solver_invoked"] is False


def test_polytope_vrep_epigraph_and_lira_qe_highlights(advanced_equiv_results: dict) -> None:
    by_id = {c["test_id"]: c for c in advanced_equiv_results["cases"]}

    # E09: Pure V-representation convex hull proved equivalent via LRA quantified_qe
    assert by_id["E09"]["projection_strategy"] == "quantified_qe"
    assert "LRA" in by_id["E09"]["z3_logic"]
    assert by_id["E09"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"

    # E10 / E11: Broken V-representation hulls rejected formally with valid Z3 witnesses
    assert by_id["E10"]["formal_statuses"]["FRM-02"] == "FAILED"
    assert by_id["E11"]["formal_statuses"]["FRM-01"] == "FAILED"

    # E12 / E13 / E14: Epigraph valid vs non-deterministic auxiliary vs loose epigraph bound
    assert by_id["E12"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
    assert by_id["E13"]["formal_statuses"]["FRM-04"] == "FAILED"
    assert by_id["E14"]["formal_statuses"]["FRM-05"] == "FAILED"

    # E17: Unbounded integer auxiliary proved via LIRA quantified_qe
    assert by_id["E17"]["projection_strategy"] == "quantified_qe"
    assert "LIRA" in by_id["E17"]["z3_logic"]

    # E18: Unsupported non-direct decision_mapping fails safely at TRC-01 (never passes)
    assert by_id["E18"]["actual_gate"] == "FAILED"
    assert "TRC-01" in by_id["E18"]["static_failures"]
