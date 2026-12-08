"""Automated regression tests for Tahap 12: Scalability & Performance Benchmark Suite (S01–S12)."""

from __future__ import annotations

import pytest

from benchmarks.run_scalability_benchmark import run_stage12_suite


@pytest.fixture(scope="module")
def stage12_report() -> dict:
    return run_stage12_suite()


def test_stage12_all_14_scaling_cases_pass(stage12_report: dict) -> None:
    s = stage12_report["summary"]
    assert s["total_cases"] == 14
    assert s["passed_cases"] == 14
    assert s["failed_cases"] == 0
    assert s["max_vars_verified"] >= 100
    assert s["max_constraints_verified"] >= 48
    assert s["all_passed"] is True


def test_stage12_formal_latency_bounds_and_mutation_detection(stage12_report: dict) -> None:
    by_id = {c["id"]: c for c in stage12_report["cases"]}

    # 100-var x 25-cons dense LP verifies formally in well under 2 seconds
    assert by_id["S04"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
    assert by_id["S04"]["timing_ms"]["formal_total_ms"] < 2000.0
    assert by_id["S04"]["solution_verification_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"

    # Single-entry mutation in 2,500 nonzeros caught formally pre-solver
    assert by_id["S04-MUT"]["actual_gate"] == "FAILED"
    assert by_id["S04-MUT"]["solver_invoked"] is False
    assert by_id["S04-MUT"]["timing_ms"]["formal_total_ms"] < 2000.0

    # 50-binary Knapsack IP (100 bin vars in PO-OBJ-PREF) verifies formally under 2 seconds
    assert by_id["S07"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
    assert by_id["S07"]["timing_ms"]["formal_total_ms"] < 2000.0

    # 24-period 72-var MILP with prev_obs recurrence uses triangular_witness and verifies under 2 seconds
    assert by_id["S10"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
    assert by_id["S10"]["comp_strategy"] == "triangular_witness"
    assert by_id["S10"]["timing_ms"]["formal_total_ms"] < 2000.0

    # 8x10 = 80-arc 2D sparse_tuple Transport LP verifies formally under 2 seconds
    assert by_id["S12"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
    assert by_id["S12"]["num_vars"] == 80
    assert by_id["S12"]["timing_ms"]["formal_total_ms"] < 2000.0


def test_stage12_witness_vs_qe_strategy_verified(stage12_report: dict) -> None:
    by_id = {c["id"]: c for c in stage12_report["cases"]}
    assert by_id["S11-WIT"]["comp_strategy"] == "triangular_witness"
    assert by_id["S11-QE"]["comp_strategy"] == "quantified_qe"
    assert by_id["S11-WIT"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
    assert by_id["S11-QE"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
