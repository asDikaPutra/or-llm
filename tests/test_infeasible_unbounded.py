"""Automated regression tests for Tahap 6: Infeasible, Vacuous, Singleton & Unbounded Problems (IU01–IU16)."""

from __future__ import annotations

from benchmarks.run_infeasible_unbounded_test import run_stage6_suite


def test_stage6_summary_metrics_zero_false_accept_and_zero_bypass() -> None:
    report = run_stage6_suite()
    s = report["summary"]
    assert s["total_cases"] == 16
    assert s["passed_cases"] == 16
    assert s["failed_cases"] == 0
    assert s["equivalent_verified_count"] == 10
    assert s["adversarial_rejected_count"] == 5
    assert s["false_acceptances"] == 0
    assert s["false_rejections"] == 0
    assert s["inconclusive_count"] == 0
    assert s["solver_gate_bypass_count"] == 0
    assert s["all_passed"] is True


def test_stage6_vacuity_and_infeasibility_invariants() -> None:
    report = run_stage6_suite()
    by_id = {c["id"]: c for c in report["cases"]}

    # Mutually infeasible LP, integrality-gap IP, compile-time exact IP, and infeasible IP w/ unbounded LP
    for cid in ("IU01", "IU02", "IU03", "IU06", "IU15"):
        c = by_id[cid]
        assert c["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
        assert c["feasible_region_empty"] is True
        assert c["preference_vacuous"] is True
        assert any("VACUITY_WARNING" in w for w in c["vacuity_warnings"])
        assert c["solver_status"] == "INFEASIBLE"
        assert c["solution_verification_status"] == "VERIFIED_INFEASIBLE_REPORTED"

    assert by_id["IU03"]["compile_time_infeasibility"] is True
    assert by_id["IU03"]["solver_raw_status"] == "compile_time_exact_infeasibility"

    # Asymmetric infeasibility traps rejected formally pre-solver
    assert by_id["IU04"]["actual_gate"] == "FAILED"
    assert by_id["IU04"]["frm_02_comp"] == "FAILED"
    assert by_id["IU04"]["solver_invoked"] is False

    assert by_id["IU05"]["actual_gate"] == "FAILED"
    assert by_id["IU05"]["frm_01_sound"] == "FAILED"
    assert by_id["IU05"]["solver_invoked"] is False

    # Singleton feasible region: nonempty but preference-vacuous; FRM-06 still catches value shift
    assert by_id["IU07"]["feasible_region_empty"] is False
    assert by_id["IU07"]["preference_vacuous"] is True
    assert by_id["IU07"]["reported_business_objective_exact"] == "2200000"

    assert by_id["IU08"]["actual_gate"] == "FAILED"
    assert by_id["IU08"]["frm_05_pref"] == "PASSED"
    assert by_id["IU08"]["frm_06_val"] == "FAILED"
    assert by_id["IU08"]["solver_invoked"] is False


def test_stage6_unboundedness_presolve_disambiguation_and_contradiction_guards() -> None:
    report = run_stage6_suite()
    by_id = {c["id"]: c for c in report["cases"]}

    for cid in ("IU09", "IU10", "IU11"):
        c = by_id[cid]
        assert c["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
        assert c["feasible_region_empty"] is False
        assert c["preference_vacuous"] is False
        assert c["solver_status"] == "UNBOUNDED"
        assert c["solution_verification_status"] == "UNBOUNDED_REPORTED"

    # Auto-disambiguation of HiGHS presolve kUnboundedOrInfeasible on IP and MILP
    assert any("presolve='off'" in n for n in by_id["IU10"]["solver_notes"])
    assert any("presolve='off'" in n for n in by_id["IU11"]["solver_notes"])

    # Unbounded polyhedron with finite bounded optimum
    assert by_id["IU12"]["solver_status"] == "OPTIMAL"
    assert by_id["IU12"]["solution_verification_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
    assert by_id["IU12"]["reported_business_objective_exact"] == "1800000"

    # Adversarial unboundedness bugs rejected pre-solver
    assert by_id["IU13"]["frm_01_sound"] == "FAILED"
    assert by_id["IU13"]["solver_invoked"] is False
    assert by_id["IU14"]["frm_02_comp"] == "FAILED"
    assert by_id["IU14"]["solver_invoked"] is False

    # Contradiction guards & raw presolve honesty audit
    assert by_id["IU16"]["verdict"] == "PASS"
    assert all(by_id["IU16"]["checks"].values())
