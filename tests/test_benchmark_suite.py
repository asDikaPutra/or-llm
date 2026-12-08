"""Regression tests for the Phase 7 benchmark suite structure and reproducible results artifact."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.suite import build_phase7_suite


REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_PATH = REPO_ROOT / "benchmarks" / "results" / "phase7_results.json"


def test_benchmark_suite_covers_all_14_mutation_operators_and_separates_equivalents() -> None:
    suite = build_phase7_suite()
    categories = {c.category for c in suite}
    assert categories == {"valid_baseline", "equivalent_control", "fault_injected", "expected_inconclusive"}

    model_classes = {c.model_class for c in suite if c.category == "valid_baseline"}
    assert model_classes == {"LP", "IP_BINARY", "IP_GENERAL", "MILP", "EPIGRAPH"}

    mut_ops = {c.mutation_operator for c in suite if c.category == "fault_injected"}
    expected_ops = {f"MUT-{i:02d}" for i in range(1, 15)}
    assert expected_ops.issubset(mut_ops), f"Missing mutation operators: {sorted(expected_ops - mut_ops)}"

    # Ensure equivalent controls are completely disjoint from fault_injected
    eq_ids = {c.id for c in suite if c.category == "equivalent_control"}
    fault_ids = {c.id for c in suite if c.category == "fault_injected"}
    assert len(eq_ids) >= 6
    assert eq_ids.isdisjoint(fault_ids)


def test_recorded_phase7_results_meet_all_pre_registered_targets() -> None:
    assert RESULTS_PATH.exists(), "Run `python3 benchmarks/run_evaluation.py` to generate results"
    data = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))
    assert all(data["targets_met"].values()), f"Some targets failed: {data['targets_met']}"
    m = data["metrics"]
    assert m["false_acceptance_rate"] == 0.0
    assert m["false_rejection_rate"] == 0.0
    assert m["mutation_detection_rate_full"] == 1.0
    assert m["inconclusive_rate_supported"] == 0.0
    assert m["inconclusive_rate_controls"] == 1.0
    assert m["proof_coverage"] == 1.0
    # Confirm formal verification detects faults missed by behavioral-only testing
    assert m["mutation_detection_rate_full"] > m["mutation_detection_rate_behavioral_only"]
