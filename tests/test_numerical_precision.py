"""Automated regression tests for Tahap 7: Numerical Precision, Conditioning & Tolerance (N01–N14)."""

from __future__ import annotations

from benchmarks.run_numerical_precision_test import run_stage7_suite


def test_stage7_summary_metrics_and_zero_bypass() -> None:
    report = run_stage7_suite()
    s = report["summary"]
    assert s["total_cases"] == 14
    assert s["passed_cases"] == 14
    assert s["failed_cases"] == 0
    assert s["equivalent_verified_count"] == 8
    assert s["adversarial_rejected_count"] == 2
    assert s["audit_cases_passed"] == 4
    assert s["false_acceptances"] == 0
    assert s["false_rejections"] == 0
    assert s["inconclusive_count"] == 0
    assert s["solver_gate_bypass_count"] == 0
    assert s["all_passed"] is True


def test_stage7_exact_rationals_conditioning_and_sub_tolerance_detection() -> None:
    report = run_stage7_suite()
    by_id = {c["id"]: c for c in report["cases"]}

    # Repeating binary fractions & prime scaling: quantization audited + exact rational snap
    assert by_id["N01"]["quantization_loss_detected"] is True
    assert by_id["N01"]["reported_business_objective_exact"] == "130/11"
    assert by_id["N04"]["quantization_loss_detected"] is True
    assert by_id["N04"]["reported_business_objective_exact"] == "2200000"

    # Sub-tolerance adversarial mutations (1e-9 RHS, 1e-10 profit) caught by Z3 pre-solver
    assert by_id["N02"]["frm_01_sound"] == "FAILED"
    assert by_id["N02"]["solver_invoked"] is False
    assert by_id["N03"]["frm_05_pref"] == "FAILED"
    assert by_id["N03"]["frm_06_val"] == "FAILED"
    assert by_id["N03"]["solver_invoked"] is False

    # Extreme scales & ill-conditioning exact rational reconstruction
    assert by_id["N05"]["reported_business_objective_exact"] == "1090000"
    assert by_id["N06"]["reported_business_objective_exact"] == "400001/2000"
    assert by_id["N07"]["reported_business_objective_exact"] == "1000003000000"
    assert by_id["N08"]["reported_business_objective_exact"] == "11/50000"
    assert by_id["N09"]["reported_business_objective_exact"] == "800"


def test_stage7_bigm_trickling_tolerances_prime_boundary_and_z3_crosscheck() -> None:
    report = run_stage7_suite()
    by_id = {c["id"]: c for c in report["cases"]}

    # Big-M trickling exploit passes float checks yet rejected by exact snapping
    assert by_id["N10"]["verdict"] == "PASS"
    assert by_id["N10"]["checks"]["float_sol_dom_passed"] is True
    assert by_id["N10"]["checks"]["float_sol_con_passed"] is True
    assert by_id["N10"]["checks"]["sol_psir_rules_caught_violation"] is True
    assert by_id["N10"]["checks"]["final_status_rejected"] is True

    # Tolerance threshold & non-finite audits
    assert by_id["N11"]["verdict"] == "PASS"
    assert all(by_id["N11"]["checks"].values())
    assert by_id["N12"]["verdict"] == "PASS"
    assert all(by_id["N12"]["checks"].values())

    # Prime denominator > 10^9: fail-safe rejected at 10^9, exact 1/1000000007 at 10^10
    assert by_id["N13"]["solution_verification_status"] == "REJECTED_SOLUTION_MISMATCH"
    assert by_id["N13"]["exact_rational_feasible"] is False
    raised = by_id["N13"]["raised_max_denom_1e10"]
    assert raised["solution_verification_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
    assert raised["exact_rational_feasible"] is True
    assert raised["business_decision"] == {"qty": {"A": "1/1000000007"}}
    assert raised["reported_business_objective_exact"] == "1"

    # Z3 Optimize() exact differential cross-check on N01, N05, N06, N08
    assert by_id["N14"]["verdict"] == "PASS"
    assert all(p["exact_match"] for p in by_id["N14"]["pairs"].values())
