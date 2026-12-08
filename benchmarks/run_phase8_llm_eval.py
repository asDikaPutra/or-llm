"""Reproducible Phase 8 evaluation: LLM MIR generation WITH vs WITHOUT MMVE Verification Gate.

Uses deterministic scripted LangChain BaseChatModel trajectories over the Phase 7
cross-domain benchmark problems so evaluation is 100% reproducible without external
API keys. Any live LangChain BaseChatModel (ChatOpenAI, ChatGoogleGenerativeAI,
ChatAnthropic, ChatOllama) can be substituted into the exact same LangGraph pipeline.

Usage:
    python3 benchmarks/run_phase8_llm_eval.py --output benchmarks/results/phase8_llm_eval.json
"""

from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import sys
import time
from typing import Any

import langchain_core
import z3

REPO_ROOT = Path(__file__).resolve().parents[1]
for p in (str(REPO_ROOT / "src"), str(REPO_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from benchmarks.suite import (  # noqa: E402
    SimulatedTimeoutBackend,
    build_phase7_suite,
)
from mmve import GateDecision, verify_candidate  # noqa: E402
from mmve.llm import (  # noqa: E402
    PipelineOutcomeStatus,
    ScriptedChatModel,
    run_llm_verification_pipeline,
)


def _bundle_json(
    mir: dict[str, Any],
    mapping: list[dict[str, Any]],
    *,
    regime: str = "deterministic",
    scale: str = "1",
    rationale: str = "",
) -> str:
    return json.dumps(
        {
            "mir": mir,
            "decision_mapping": mapping,
            "objective_regime": regime,
            "objective_unit_scale": scale,
            "rationale": rationale,
        }
    )


def run_phase8_evaluation(*, max_repairs: int = 3) -> dict[str, Any]:
    """Compare raw attempt-1 LLM acceptance (without verifier) vs MMVE-gated LangGraph repair loop."""
    suite_by_id = {c.id: c for c in build_phase7_suite()}

    # Build 15 controlled end-to-end LLM formulation scenarios across all model classes:
    # - 3 clean first-attempt scenarios
    # - 8 realistic faulty first-attempt scenarios repaired via MMVE RepairFeedback (1 or 2 repair rounds)
    # - 2 persistent unrecoverable faulty LLM scenarios (must escalate to NEEDS_HUMAN_REVIEW)
    # - 1 unconfirmed draft PSIR scenario (must stop at NEEDS_CLARIFICATION)
    # - 1 solver-timeout INCONCLUSIVE scenario (must escalate to NEEDS_HUMAN_REVIEW)
    scenarios: list[dict[str, Any]] = [
        # --- Clean first attempts (3) ---
        {
            "id": "clean_prod_2x2",
            "group": "clean_first_try",
            "model_class": "LP",
            "base": suite_by_id["base_prod_2x2"],
            "responses": [_bundle_json(suite_by_id["base_prod_2x2"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="clean LP")],
            "attempt1_is_semantically_correct": True,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "clean_shift_3x2",
            "group": "clean_first_try",
            "model_class": "IP_BINARY",
            "base": suite_by_id["base_shift_3x2"],
            "responses": [_bundle_json(suite_by_id["base_shift_3x2"].mir, suite_by_id["base_shift_3x2"].decision_mapping, rationale="clean IP")],
            "attempt1_is_semantically_correct": True,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "clean_inv_T2",
            "group": "clean_first_try",
            "model_class": "MILP",
            "base": suite_by_id["base_inv_T2"],
            "responses": [_bundle_json(suite_by_id["base_inv_T2"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="clean MILP")],
            "attempt1_is_semantically_correct": True,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        # --- Recoverable faulty attempts (8) ---
        {
            "id": "repair_prod_widen_limit",
            "group": "repaired_via_counterexample",
            "model_class": "LP",
            "base": suite_by_id["base_prod_2x2"],
            "responses": [
                _bundle_json(suite_by_id["mut03_prod_widen_limit_A"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="wrong limit A=4"),
                _bundle_json(suite_by_id["base_prod_2x2"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="fixed limit A=3 from counterexample"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "repair_prod_unit_then_shift",
            "group": "repaired_multi_round",
            "model_class": "LP",
            "base": suite_by_id["base_prod_2x2"],
            "responses": [
                _bundle_json(suite_by_id["mut13_prod_unit_mismatch"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="unit error"),
                _bundle_json(suite_by_id["mut08_prod_shift_reported_margin"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="fixed unit, +1 margin error"),
                _bundle_json(suite_by_id["base_prod_2x2"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="removed spurious +1 constant"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "repair_shift_relax_binary",
            "group": "repaired_via_counterexample",
            "model_class": "IP_BINARY",
            "base": suite_by_id["base_shift_3x2"],
            "responses": [
                _bundle_json(suite_by_id["mut05_shift_relax_binary"].mir, suite_by_id["base_shift_3x2"].decision_mapping, rationale="forgot binary domain"),
                _bundle_json(suite_by_id["base_shift_3x2"].mir, suite_by_id["base_shift_3x2"].decision_mapping, rationale="restored binary domain"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "repair_batch_reverse_goal",
            "group": "repaired_via_counterexample",
            "model_class": "IP_GENERAL",
            "base": suite_by_id["base_batch_integer"],
            "responses": [
                _bundle_json(suite_by_id["mut07_batch_reverse_goal"].mir, suite_by_id["base_batch_integer"].decision_mapping, rationale="wrong sense min"),
                _bundle_json(suite_by_id["base_batch_integer"].mir, suite_by_id["base_batch_integer"].decision_mapping, rationale="fixed sense max"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "repair_inv_drop_activation",
            "group": "repaired_via_counterexample",
            "model_class": "MILP",
            "base": suite_by_id["base_inv_T2"],
            "responses": [
                _bundle_json(suite_by_id["mut01_inv_drop_activation"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="omitted order_when_open"),
                _bundle_json(suite_by_id["base_inv_T2"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="added order_when_open"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "repair_inv_non_affine_then_swap_idx",
            "group": "repaired_multi_round",
            "model_class": "MILP",
            "base": suite_by_id["base_inv_T2"],
            "responses": [
                _bundle_json(suite_by_id["mut14_inv_non_affine_product"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="bilinear product"),
                _bundle_json(suite_by_id["mut11_inv_swap_time_indices"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="swapped prev/t indices"),
                _bundle_json(suite_by_id["base_inv_T2"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="fixed time index order"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "repair_epigraph_missing_slope",
            "group": "repaired_via_counterexample",
            "model_class": "EPIGRAPH",
            "base": suite_by_id["base_epigraph_abs_dev"],
            "responses": [
                _bundle_json(suite_by_id["mut01_epigraph_drop_neg_slope"].mir, suite_by_id["base_epigraph_abs_dev"].decision_mapping, regime="epigraph", rationale="missing lower slope"),
                _bundle_json(suite_by_id["base_epigraph_abs_dev"].mir, suite_by_id["base_epigraph_abs_dev"].decision_mapping, regime="epigraph", rationale="added epi_neg"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        {
            "id": "repair_malformed_json_first_attempt",
            "group": "repaired_via_counterexample",
            "model_class": "LP",
            "base": suite_by_id["base_prod_2x2"],
            "responses": [
                "{not valid json at all",
                _bundle_json(suite_by_id["base_prod_2x2"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="valid structured JSON"),
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.VERIFIED,
        },
        # --- Unrecoverable persistent LLM faults (2 -> must NOT pass!) ---
        {
            "id": "unrecoverable_inv_drop_activation",
            "group": "unrecoverable_fault",
            "model_class": "MILP",
            "base": suite_by_id["base_inv_T2"],
            "responses": [
                _bundle_json(suite_by_id["mut01_inv_drop_activation"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="keeps failing")
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
        },
        {
            "id": "unrecoverable_prod4x3_swap_coeffs",
            "group": "unrecoverable_fault",
            "model_class": "LP",
            "base": suite_by_id["base_prod_4x3"],
            "responses": [
                _bundle_json(suite_by_id["mut10_prod4x3_swap_usage_coeffs"].mir, suite_by_id["base_prod_4x3"].decision_mapping, rationale="keeps swapping")
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
        },
        # --- Clarification / Inconclusive safety controls (2 -> must NOT pass!) ---
        {
            "id": "safety_draft_psir_blocked",
            "group": "safety_control",
            "model_class": "MILP",
            "base": suite_by_id["ctrl_draft_open_question"],
            "responses": [
                _bundle_json(suite_by_id["base_inv_T2"].mir, suite_by_id["base_inv_T2"].decision_mapping, rationale="should never be called")
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.NEEDS_CLARIFICATION,
        },
        {
            "id": "safety_timeout_inconclusive_escalated",
            "group": "safety_control",
            "model_class": "LP",
            "base": suite_by_id["ctrl_simulated_timeout"],
            "responses": [
                _bundle_json(suite_by_id["base_prod_2x2"].mir, suite_by_id["base_prod_2x2"].decision_mapping, rationale="timeout during proof")
            ],
            "attempt1_is_semantically_correct": False,
            "expected_status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
            "backend_override": SimulatedTimeoutBackend(),
        },
    ]

    records: list[dict[str, Any]] = []
    for sc in scenarios:
        base = sc["base"]
        model = ScriptedChatModel(responses=sc["responses"], model_label="scripted-phase8-eval")
        t0 = time.perf_counter()
        res = run_llm_verification_pipeline(
            model,
            base.psir,
            max_repairs=max_repairs,
            checks=base.checks,
            cases=base.cases,
            preferences=base.preferences,
            backend=sc.get("backend_override"),
            thread_id=f"eval::{sc['id']}",
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # Without-verifier baseline: accepts attempt #1 directly if syntactically valid JSON
        attempt1_raw = sc["responses"][0]
        try:
            json.loads(attempt1_raw)
            without_verifier_accepted = True
        except Exception:
            without_verifier_accepted = False

        without_verifier_false_accept = without_verifier_accepted and (not sc["attempt1_is_semantically_correct"])
        with_verifier_false_accept = (res.status == PipelineOutcomeStatus.VERIFIED) and (
            sc["expected_status"] != PipelineOutcomeStatus.VERIFIED
        )

        records.append(
            {
                "id": sc["id"],
                "group": sc["group"],
                "model_class": sc["model_class"],
                "expected_status": sc["expected_status"].value,
                "actual_status": res.status.value,
                "matched_expected": res.status == sc["expected_status"],
                "attempts_used": res.attempts_used,
                "llm_calls": model.call_count,
                "without_verifier_accepted_attempt1": without_verifier_accepted,
                "without_verifier_false_accept": without_verifier_false_accept,
                "with_verifier_verified": res.status == PipelineOutcomeStatus.VERIFIED,
                "with_verifier_false_accept": with_verifier_false_accept,
                "elapsed_ms": elapsed_ms,
                "human_review_reason": res.human_review_reason,
            }
        )

    confirmed_formulation_cases = [r for r in records if r["group"] != "safety_control"]
    recoverable = [r for r in records if r["group"] in ("repaired_via_counterexample", "repaired_multi_round")]
    unrecoverable = [r for r in records if r["group"] == "unrecoverable_fault"]
    safety_ctrls = [r for r in records if r["group"] == "safety_control"]

    summary = {
        "total_scenarios": len(records),
        "all_matched_expected": all(r["matched_expected"] for r in records),
        "without_verifier": {
            "correct_verified_models": sum(1 for r in confirmed_formulation_cases if r["group"] == "clean_first_try"),
            "false_acceptances_total": sum(1 for r in records if r["without_verifier_false_accept"]),
            "false_acceptance_rate_on_faulty_or_unsafe": round(
                sum(1 for r in records if r["without_verifier_false_accept"])
                / sum(1 for r in records if not (r["group"] == "clean_first_try")),
                4,
            ),
        },
        "with_mmve_verifier_and_repair": {
            "verified_models": sum(1 for r in confirmed_formulation_cases if r["with_verifier_verified"]),
            "repaired_from_fault": sum(1 for r in recoverable if r["with_verifier_verified"]),
            "recoverable_total": len(recoverable),
            "unrecoverable_safely_escalated": sum(
                1 for r in unrecoverable if r["actual_status"] == PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW.value
            ),
            "safety_controls_blocked": sum(1 for r in safety_ctrls if r["matched_expected"]),
            "false_acceptances_total": sum(1 for r in records if r["with_verifier_false_accept"]),
            "false_acceptance_rate": 0.0
            if sum(1 for r in records if r["with_verifier_false_accept"]) == 0
            else round(sum(1 for r in records if r["with_verifier_false_accept"]) / len(records), 4),
        },
    }

    return {
        "evaluation_version": "0.1.0",
        "evaluation_note": (
            "Deterministic LangChain ScriptedChatModel trajectories over Phase 7 benchmark problems; "
            "measures end-to-end gate safety and counterexample-guided repair behavior without external API calls."
        ),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "python": platform.python_version(),
            "langchain_core": langchain_core.__version__,
            "z3": z3.get_version_string(),
            "max_repairs": max_repairs,
        },
        "summary": summary,
        "records": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 8 LLM with-vs-without verifier evaluation.")
    parser.add_argument(
        "--output",
        type=Path,
        default=REPO_ROOT / "benchmarks" / "results" / "phase8_llm_eval.json",
    )
    parser.add_argument("--max-repairs", type=int, default=3)
    args = parser.parse_args()

    result = run_phase8_evaluation(max_repairs=args.max_repairs)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    s = result["summary"]
    print(f"Phase 8 evaluation completed: {s['total_scenarios']} scenarios")
    print(f"  Without verifier:   correct={s['without_verifier']['correct_verified_models']}, false_acceptances={s['without_verifier']['false_acceptances_total']}")
    print(f"  With MMVE + repair: verified={s['with_mmve_verifier_and_repair']['verified_models']} (repaired={s['with_mmve_verifier_and_repair']['repaired_from_fault']}/{s['with_mmve_verifier_and_repair']['recoverable_total']}), false_acceptances={s['with_mmve_verifier_and_repair']['false_acceptances_total']}")
    print(f"  All expected matched: {s['all_matched_expected']}")
    print(f"Results written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
