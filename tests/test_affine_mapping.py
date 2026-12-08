"""Automated regression tests for Tahap 4 — Affine Decision Mapping & Change-of-Variables (A01–A12).

Tests `decision_mapping` `mode: "affine"` across real MMVE + Z3 + HiGHS + Privacy Proxy:
- Uniform scaling shorthand (`x[p] = 1/2 * u[p]`) and unit-converting scaling (`batch100 -> unit`)
- Shifted origin (`x[p] = z[p] + 10`)
- Many-to-one variable splitting (`x[A] = y1 + y2`), signed decomposition (`x[p] = pos[p] - neg[p]`),
  rotated linear basis (`s = xA+xB, d = xA-xB`), and pure V-rep convex hull with ZERO `x` in MIR!
- Adversarial rejections: wrong scale (`FRM-01`), unshifted lower bound (`FRM-02`),
  non-deterministic split objective (`FRM-04 / PO-OBJ-DET`), broken V-rep hull (`FRM-02`)
- Privacy Proxy round-trip on confidential entity keys inside affine `expressions`.
"""

from __future__ import annotations

import pytest

from benchmarks.run_affine_mapping_test import run_affine_mapping_suite


@pytest.fixture(scope="module")
def affine_results() -> dict:
    return run_affine_mapping_suite(save_path=None)


def test_affine_mapping_metrics_and_immutability(affine_results: dict) -> None:
    m = affine_results["metrics"]
    assert m["psir_hash_immutable"] is True
    assert m["total_cases"] == 12
    assert m["equivalent_cases"] == 8
    assert m["faulty_cases"] == 4
    assert m["true_acceptance"] == 8
    assert m["e2e_verified_optimal"] == 8
    assert m["true_rejection"] == 4
    assert m["false_acceptance"] == 0
    assert m["false_rejection"] == 0
    assert m["inconclusive_count"] == 0
    assert m["solver_gate_bypass_count"] == 0


def test_all_12_affine_cases_pass_verdict(affine_results: dict) -> None:
    for row in affine_results["cases"]:
        assert row["verdict"] == "PASS", f"{row['test_id']} failed: {row}"
        assert row["static_failures"] == []
        if row["expected"] == "ACCEPT":
            assert row["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
            assert row["e2e_solution_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
            assert row["reported_business_objective_exact"] == "2200000"
        else:
            assert row["actual_gate"] == "FAILED"
            assert row["solver_invoked"] is False


def test_key_affine_projections_and_adversarial_catches(affine_results: dict) -> None:
    by_id = {r["test_id"]: r for r in affine_results["cases"]}

    # A06 rotated basis (s=60, d=20) -> reconstructed business decision (40, 20)
    assert by_id["A06"]["mir_primal"] == {"d": 20.0, "s": 60.0}
    assert by_id["A06"]["business_decision"] == {"qty": {"A": "40", "B": "20"}}

    # A07 pure V-rep convex hull without x in MIR -> lam[V2]=1 -> business decision (40, 20)
    assert by_id["A07"]["mir_primal"]["lam[V2]"] == 1.0
    assert by_id["A07"]["business_decision"] == {"qty": {"A": "40", "B": "20"}}

    # A10 non-deterministic objective on split caught by FRM-04 (PO-OBJ-DET)
    assert by_id["A10"]["formal_statuses"]["FRM-04"] == "FAILED"

    # A12 privacy proxy round-trip restores confidential SKU names
    assert by_id["A12"]["business_decision"] == {"qty": {"SKU_Alpha_Rahasia": "40", "SKU_Beta_Rahasia": "20"}}
