"""Automated regression tests for Tahap 5 — Diverse LP, IP, and MILP Benchmarks (D01–D08, 16 Cases).

Verifies real MMVE + Z3 + HiGHS across 8 distinct OR problem families specified purely
via declarative PSIR (`contract="declarative"`, zero custom domain oracles):
- LP: Diet/Blending (fractional rationals), 2D Sparse Transportation Network (forbidden arc)
- Binary IP: 5-Item 0-1 Knapsack, 4x4 Set Covering
- General IP: Machine Investment Counts (QF_LIRA)
- MILP: Capacitated Facility Location (Big-M), Semi-Continuous Minimum Lot Size,
        3-Period Lot-Sizing & Inventory (prev_obs recurrence + PO-OBS)
"""

from __future__ import annotations

import pytest

from benchmarks.run_diverse_benchmarks import run_diverse_benchmarks


@pytest.fixture(scope="module")
def diverse_results() -> dict:
    return run_diverse_benchmarks(save_path=None)


def test_diverse_benchmark_metrics_and_coverage(diverse_results: dict) -> None:
    m = diverse_results["metrics"]
    assert m["domains_tested"] == 8
    assert m["total_cases"] == 16
    assert set(m["model_classes_covered"]) == {"LP", "IP_BINARY", "IP_GENERAL", "MILP"}
    assert m["true_acceptance"] == 8
    assert m["e2e_verified_optimal"] == 8
    assert m["true_rejection"] == 8
    assert m["false_acceptance"] == 0
    assert m["false_rejection"] == 0
    assert m["inconclusive_count"] == 0
    assert m["mutation_score"] == 1.0
    assert m["counterexamples_valid"] == 8
    assert m["solver_gate_bypass_count"] == 0
    assert m["psir_hash_immutable"] is True


def test_all_16_diverse_cases_pass_verdict_and_gate_policy(diverse_results: dict) -> None:
    for case in diverse_results["cases"]:
        assert case["verdict"] == "PASS", f"{case['case_id']} failed: {case}"
        assert case["static_failures"] == []
        if case["expected"] == "ACCEPT":
            assert case["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
            assert case["e2e_solution_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
            assert case["solver_invoked"] is True
        else:
            assert case["actual_gate"] == "FAILED"
            assert case["solver_invoked"] is False
            assert case["counterexample_valid"] is True


def test_exact_verified_optima_and_derived_observations_across_domains(diverse_results: dict) -> None:
    by_id = {c["case_id"]: c for c in diverse_results["cases"]}
    expected_optima = {
        "D01-VALID": "305/11",
        "D02-VALID": "225",
        "D03-VALID": "43",
        "D04-VALID": "85",
        "D05-VALID": "560",
        "D06-VALID": "805",
        "D07-VALID": "1320",
        "D08-VALID": "1192",
    }
    for cid, exp_obj in expected_optima.items():
        assert by_id[cid]["reported_business_objective_exact"] == exp_obj

    # D05 uses QF_LIRA for unbounded general integers
    assert by_id["D05-VALID"]["z3_logic"] == "QF_LIRA"
    # D08 proves derived observation recurrence (FRM-03 / PO-OBS) and triangular_witness projection
    assert by_id["D08-VALID"]["formal_statuses"]["FRM-03"] == "PASSED"
    assert by_id["D08-VALID"]["projection_strategy"] == "triangular_witness"
    assert by_id["D08-VALID"]["derived_observations"] is not None
    assert "stock_end" in by_id["D08-VALID"]["derived_observations"]
