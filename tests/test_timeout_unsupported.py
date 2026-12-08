"""Automated regression tests for Tahap 8: SMT Timeout, Resource Limits & Unsupported Theory (T01–T15)."""

from __future__ import annotations

import pytest

from benchmarks.run_timeout_unsupported_test import run_stage8_suite


@pytest.fixture(scope="module")
def stage8_report() -> dict:
    return run_stage8_suite()


def test_stage8_all_15_failsafe_cases_zero_promotion_zero_bypass(stage8_report: dict) -> None:
    s = stage8_report["summary"]
    assert s["total_cases"] == 15
    assert s["passed_cases"] == 15
    assert s["failed_cases"] == 0
    assert s["false_promotions_to_passed"] == 0
    assert s["solver_gate_bypass_count"] == 0
    assert s["all_passed"] is True


def test_stage8_real_z3_rlimit_timeout_recovery_and_encoding_mismatch(stage8_report: dict) -> None:
    by_id = {c["id"]: c for c in stage8_report["cases"]}

    assert by_id["T01"]["actual_gate"] == "INCONCLUSIVE"
    assert by_id["T01"]["blocked_by_gate"] is True
    assert "unknown" in by_id["T01"]["details"]["raw_statuses"].values()

    assert by_id["T02"]["actual_gate"] == "INCONCLUSIVE"
    assert by_id["T02"]["blocked_by_gate"] is True
    assert "timeout" in by_id["T02"]["details"]["raw_statuses"].values()

    # Persistent Z3 subprocess recovers cleanly after exhaustion
    assert by_id["T03"]["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
    assert by_id["T03"]["blocked_by_gate"] is False
    assert by_id["T03"]["details"]["reported_business_objective_exact"] == "2200000"

    # Fault-injected timeout, unknown, error, and bogus SAT (ENCODING_MISMATCH)
    assert all(by_id["T04"]["details"]["subchecks"].values())
    assert by_id["T04"]["blocked_by_gate"] is True


def test_stage8_nonlinear_theories_preconditions_and_behavioral_only_guards(stage8_report: dict) -> None:
    by_id = {c["id"]: c for c in stage8_report["cases"]}

    for cid in ("T05", "T06", "T07", "T15"):
        assert by_id[cid]["actual_gate"] == "FAILED"
        assert by_id[cid]["blocked_by_gate"] is True

    for cid in ("T08", "T09", "T10", "T11", "T12", "T13", "T14"):
        assert by_id[cid]["actual_gate"] == "INCONCLUSIVE"
        assert by_id[cid]["blocked_by_gate"] is True

    assert by_id["T14"]["details"]["strict_evidence"] == "testing_only"
    assert by_id["T14"]["details"]["diag_evidence"] == "testing_only"
