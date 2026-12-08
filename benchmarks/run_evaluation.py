"""Reproducible Phase 7 MMVE benchmark evaluation runner.

Usage:
    python3 benchmarks/run_evaluation.py --output benchmarks/results/phase7_results.json
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import statistics
import sys
import time
from typing import Any

import z3

# Ensure local src/ and repo root are importable when invoked as script
REPO_ROOT = Path(__file__).resolve().parents[1]
for p in (str(REPO_ROOT / "src"), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from benchmarks.suite import BenchmarkCase, build_phase7_suite  # noqa: E402
from mmve import GateDecision, GatePolicy, RuleStatus, verify_candidate  # noqa: E402


PRE_REGISTERED_TARGETS = {
    "false_acceptance_rate_max": 0.0,
    "false_rejection_rate_max": 0.0,
    "mutation_detection_rate_formal_min": 1.0,
    "inconclusive_rate_supported_max": 0.0,
    "inconclusive_rate_controls_min": 1.0,
    "proof_coverage_supported_min": 1.0,
}


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def run_benchmark_evaluation(*, property_samples: int = 40) -> dict[str, Any]:
    """Execute the full Phase 7 benchmark suite and compute disaggregated metrics."""
    suite = build_phase7_suite()
    records: list[dict[str, Any]] = []

    for case in suite:
        # 1. Full MMVE (strict_formal: static + behavioral + formal SMT)
        t0 = time.perf_counter()
        rep_full = verify_candidate(
            psir=case.psir,
            mir=case.mir,
            decision_mapping=case.decision_mapping,
            checks=case.checks,
            cases=case.cases,
            preferences=case.preferences,
            explicit_candidate_observations=case.explicit_candidate_observations,
            objective_unit_scale=case.objective_unit_scale,
            objective_regime=case.objective_regime,
            profile_id=case.id,
            run_behavioral=True,
            run_formal=True,
            property_samples=property_samples,
            policy=GatePolicy.STRICT_FORMAL,
            backend=case.backend_override,
        )
        full_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # 2. Behavioral-only baseline (static + behavioral, NO formal SMT)
        t1 = time.perf_counter()
        rep_beh = verify_candidate(
            psir=case.psir,
            mir=case.mir,
            decision_mapping=case.decision_mapping,
            checks=case.checks,
            cases=case.cases,
            preferences=case.preferences,
            explicit_candidate_observations=case.explicit_candidate_observations,
            objective_unit_scale=case.objective_unit_scale,
            objective_regime=case.objective_regime,
            profile_id=f"{case.id}::beh_only",
            run_behavioral=True,
            run_formal=False,
            property_samples=property_samples,
            policy=GatePolicy.BEHAVIORAL_DIAGNOSTIC,
        )
        beh_ms = round((time.perf_counter() - t1) * 1000.0, 2)

        rmap = rep_full.rule_map()
        failed_rules = [r.rule_id for r in rep_full.rules if r.status == RuleStatus.FAILED]
        inconclusive_rules = [r.rule_id for r in rep_full.rules if r.status == RuleStatus.INCONCLUSIVE]
        beh_failed_rules = [r.rule_id for r in rep_beh.rules if r.status == RuleStatus.FAILED]

        applicable_formal = [
            rmap[rid]
            for rid in ("FRM-01", "FRM-02", "FRM-03", "FRM-04", "FRM-05", "FRM-06")
            if rid in rmap and rmap[rid].status != RuleStatus.NOT_APPLICABLE
        ]
        decided_formal = [
            r for r in applicable_formal if r.status in (RuleStatus.PASSED, RuleStatus.FAILED)
        ]

        records.append(
            {
                "id": case.id,
                "category": case.category,
                "model_class": case.model_class,
                "fault_class": case.fault_class,
                "mutation_operator": case.mutation_operator,
                "description": case.description,
                "expected_gate": case.expected_gate.value,
                "actual_gate": rep_full.gate.decision.value,
                "evidence_level": rep_full.gate.evidence_level,
                "matched_expected": rep_full.gate.decision == case.expected_gate,
                "failed_rules": failed_rules,
                "inconclusive_rules": inconclusive_rules,
                "behavioral_only_detected_fault": len(beh_failed_rules) > 0,
                "behavioral_only_failed_rules": beh_failed_rules,
                "vacuous_empty": rep_full.vacuity.feasible_region_empty,
                "expected_vacuous": case.expected_vacuous,
                "applicable_formal_obligations": len(applicable_formal),
                "decided_formal_obligations": len(decided_formal),
                "full_elapsed_ms": full_ms,
                "behavioral_only_elapsed_ms": beh_ms,
            }
        )

    # Compute summary metrics
    valid_and_eq = [r for r in records if r["category"] in ("valid_baseline", "equivalent_control")]
    valid_only = [r for r in records if r["category"] == "valid_baseline"]
    eq_only = [r for r in records if r["category"] == "equivalent_control"]
    faults = [r for r in records if r["category"] == "fault_injected"]
    controls = [r for r in records if r["category"] == "expected_inconclusive"]
    supported_non_ctrl = valid_and_eq + faults

    false_acceptances = [r for r in faults if r["actual_gate"] == GateDecision.PASSED_FORMALLY_VERIFIED.value]
    false_rejections = [r for r in valid_and_eq if r["actual_gate"] == GateDecision.FAILED.value]
    detected_formal = [r for r in faults if r["actual_gate"] == GateDecision.FAILED.value]
    detected_beh = [r for r in faults if r["behavioral_only_detected_fault"]]
    inconclusive_supported = [r for r in supported_non_ctrl if r["actual_gate"] == GateDecision.INCONCLUSIVE.value]
    inconclusive_controls = [r for r in controls if r["actual_gate"] == GateDecision.INCONCLUSIVE.value]

    # Proof coverage on non-static supported cases
    proof_scope_cases = [r for r in supported_non_ctrl if r["fault_class"] != "static"]
    total_app_obls = sum(r["applicable_formal_obligations"] for r in proof_scope_cases)
    total_dec_obls = sum(r["decided_formal_obligations"] for r in proof_scope_cases)

    # Disaggregated by fault_class
    by_fault: dict[str, dict[str, Any]] = {}
    fault_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in faults:
        fault_groups[r["fault_class"]].append(r)
    for fc, grp in sorted(fault_groups.items()):
        by_fault[fc] = {
            "total": len(grp),
            "detected_formal_or_static": sum(1 for r in grp if r["actual_gate"] == GateDecision.FAILED.value),
            "detected_behavioral_or_static": sum(1 for r in grp if r["behavioral_only_detected_fault"]),
            "false_accepted": sum(1 for r in grp if r["actual_gate"] == GateDecision.PASSED_FORMALLY_VERIFIED.value),
            "inconclusive": sum(1 for r in grp if r["actual_gate"] == GateDecision.INCONCLUSIVE.value),
        }

    # Disaggregated by model_class (with runtime stats)
    by_class: dict[str, dict[str, Any]] = {}
    class_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in supported_non_ctrl:
        class_groups[r["model_class"]].append(r)
    for mc, grp in sorted(class_groups.items()):
        times = [r["full_elapsed_ms"] for r in grp]
        by_class[mc] = {
            "total": len(grp),
            "matched_expected": sum(1 for r in grp if r["matched_expected"]),
            "median_ms": round(statistics.median(times), 2),
            "p95_ms": _percentile(times, 95),
            "max_ms": round(max(times), 2),
        }

    all_times = [r["full_elapsed_ms"] for r in supported_non_ctrl]
    beh_times = [r["behavioral_only_elapsed_ms"] for r in supported_non_ctrl]

    metrics = {
        "total_cases": len(records),
        "counts": {
            "valid_baseline": len(valid_only),
            "equivalent_control": len(eq_only),
            "fault_injected": len(faults),
            "expected_inconclusive": len(controls),
        },
        "false_acceptance_rate": round(len(false_acceptances) / len(faults), 4) if faults else 0.0,
        "false_rejection_rate": round(len(false_rejections) / len(valid_and_eq), 4) if valid_and_eq else 0.0,
        "mutation_detection_rate_full": round(len(detected_formal) / len(faults), 4) if faults else 0.0,
        "mutation_detection_rate_behavioral_only": round(len(detected_beh) / len(faults), 4) if faults else 0.0,
        "inconclusive_rate_supported": round(len(inconclusive_supported) / len(supported_non_ctrl), 4) if supported_non_ctrl else 0.0,
        "inconclusive_rate_controls": round(len(inconclusive_controls) / len(controls), 4) if controls else 0.0,
        "proof_coverage": round(total_dec_obls / total_app_obls, 4) if total_app_obls else 0.0,
        "proof_obligations_decided": total_dec_obls,
        "proof_obligations_applicable": total_app_obls,
        "runtime_full_ms": {
            "median": round(statistics.median(all_times), 2),
            "p95": _percentile(all_times, 95),
            "max": round(max(all_times), 2),
        },
        "runtime_behavioral_only_ms": {
            "median": round(statistics.median(beh_times), 2),
            "p95": _percentile(beh_times, 95),
            "max": round(max(beh_times), 2),
        },
        "by_fault_class": by_fault,
        "by_model_class": by_class,
        "missed_by_behavioral_caught_by_formal": [
            {"id": r["id"], "operator": r["mutation_operator"], "fault_class": r["fault_class"], "failed_rules": r["failed_rules"]}
            for r in faults
            if (r["actual_gate"] == GateDecision.FAILED.value) and (not r["behavioral_only_detected_fault"])
        ],
    }

    targets_met = {
        "FAR": metrics["false_acceptance_rate"] <= PRE_REGISTERED_TARGETS["false_acceptance_rate_max"],
        "FRR": metrics["false_rejection_rate"] <= PRE_REGISTERED_TARGETS["false_rejection_rate_max"],
        "MDR_full": metrics["mutation_detection_rate_full"] >= PRE_REGISTERED_TARGETS["mutation_detection_rate_formal_min"],
        "Inconclusive_supported": metrics["inconclusive_rate_supported"] <= PRE_REGISTERED_TARGETS["inconclusive_rate_supported_max"],
        "Inconclusive_controls": metrics["inconclusive_rate_controls"] >= PRE_REGISTERED_TARGETS["inconclusive_rate_controls_min"],
        "Proof_coverage": metrics["proof_coverage"] >= PRE_REGISTERED_TARGETS["proof_coverage_supported_min"],
    }

    return {
        "evaluation_version": "0.1.0",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "z3": z3.get_version_string(),
            "platform": platform.platform(),
            "property_samples": property_samples,
        },
        "pre_registered_targets": PRE_REGISTERED_TARGETS,
        "targets_met": targets_met,
        "metrics": metrics,
        "records": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 7 MMVE benchmark evaluation suite.")
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "benchmarks" / "results" / "phase7_results.json",
        help="Path to write reproducible JSON evaluation results.",
    )
    parser.add_argument(
        "--property-samples",
        type=int,
        default=40,
        help="Number of seeded property samples per case.",
    )
    args = parser.parse_args()

    result = run_benchmark_evaluation(property_samples=args.property_samples)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    m = result["metrics"]
    print(f"Benchmark completed: {m['total_cases']} cases")
    print(f"  FAR:                      {m['false_acceptance_rate']*100:.1f}%")
    print(f"  FRR:                      {m['false_rejection_rate']*100:.1f}%")
    print(f"  MDR (Full MMVE):          {m['mutation_detection_rate_full']*100:.1f}%")
    print(f"  MDR (Behavioral+Static):  {m['mutation_detection_rate_behavioral_only']*100:.1f}%")
    print(f"  Inconclusive (Supported): {m['inconclusive_rate_supported']*100:.1f}%")
    print(f"  Inconclusive (Controls):  {m['inconclusive_rate_controls']*100:.1f}%")
    print(f"  Proof Coverage:           {m['proof_coverage']*100:.1f}% ({m['proof_obligations_decided']}/{m['proof_obligations_applicable']})")
    print(f"  Runtime Full (ms):        median={m['runtime_full_ms']['median']} p95={m['runtime_full_ms']['p95']} max={m['runtime_full_ms']['max']}")
    print(f"  Missed by behavioral, caught by formal ({len(m['missed_by_behavioral_caught_by_formal'])}):")
    for item in m["missed_by_behavioral_caught_by_formal"]:
        print(f"    - {item['id']} ({item['operator']}, {item['fault_class']}) -> {item['failed_rules']}")
    print(f"  Targets met:              {result['targets_met']}")
    print(f"Results written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
