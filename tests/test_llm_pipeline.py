"""Automated offline tests for Phase 8 LangChain + LangGraph LLM orchestration and safety invariants."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from benchmarks.suite import SimulatedTimeoutBackend
from mmve import GateDecision, apply_json_patch
from mmve.llm import (
    PipelineOutcomeStatus,
    ScriptedChatModel,
    confirm_psir,
    extract_draft_psir,
    revise_psir_requirement,
    run_llm_verification_pipeline,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = REPO_ROOT / "fixtures" / "problem_spec"
MIR_DIR = REPO_ROOT / "fixtures" / "mir" / "valid"
VERIFICATION_SPEC = json.loads((SPEC_DIR / "verification.json").read_text(encoding="utf-8"))
PROF_BY_ID = {p["id"]: p for p in VERIFICATION_SPEC["profiles"]}


def _bundle(mir: dict, mapping: list[dict], rationale: str = "") -> str:
    return json.dumps({"mir": mir, "decision_mapping": mapping, "rationale": rationale})


def test_extract_draft_psir_forces_draft_baseline_even_if_llm_claims_confirmed() -> None:
    inv_psir = json.loads((SPEC_DIR / "inventory.json").read_text(encoding="utf-8"))
    # Simulate an LLM trying to self-confirm the baseline and leaving an open question
    llm_payload = copy.deepcopy(inv_psir)
    llm_payload["baseline"] = {"status": "confirmed", "authority": "llm_self"}
    llm_payload["open_questions"] = [
        {"id": "INV-Q1", "status": "open", "question": "Does order arrive in the same period?"}
    ]
    model = ScriptedChatModel(responses=[f"```json\n{json.dumps(llm_payload)}\n```"])

    proposal = extract_draft_psir(model, "Inventory 2 periods...", contract_hint="inventory")
    assert proposal.psir["baseline"] == {"status": "draft"}
    assert len(proposal.open_questions) == 1
    assert proposal.open_questions[0]["id"] == "INV-Q1"


def test_confirm_and_revise_psir_enforce_reconfirmation_on_requirement_change() -> None:
    inv_psir = json.loads((SPEC_DIR / "inventory.json").read_text(encoding="utf-8"))
    draft = copy.deepcopy(inv_psir)
    draft["baseline"] = {"status": "draft"}
    draft["assumptions"][0]["status"] = "proposed"
    draft["open_questions"] = [{"id": "INV-Q1", "status": "open", "question": "Same-period receipt?"}]

    # Cannot confirm while open question or proposed assumption remains
    with pytest.raises(ValueError):
        confirm_psir(draft, authority="user")

    confirmed, lock_hash = confirm_psir(
        draft,
        authority="user",
        question_answers={"INV-Q1": "Yes, same period"},
        confirm_assumptions=["INV-A1"],
    )
    assert confirmed["baseline"] == {"status": "confirmed", "authority": "user"}
    assert len(lock_hash) == 64

    # Revising any requirement increments revision and resets baseline back to draft!
    revised = revise_psir_requirement(
        confirmed,
        requirement_id="INV-CAPACITY",
        new_statement="Capacity tightened to 3 kg in P2",
        data_updates={"capacity_kg": {"P1": "5", "P2": "3"}},
    )
    assert revised["revision"] == confirmed["revision"] + 1
    assert revised["baseline"] == {"status": "draft"}

    # Pipeline MUST block revised draft until user re-confirms
    dummy_model = ScriptedChatModel(responses=[])
    res = run_llm_verification_pipeline(dummy_model, revised)
    assert res.status == PipelineOutcomeStatus.NEEDS_CLARIFICATION
    assert res.attempts_used == 0
    assert dummy_model.call_count == 0
    assert res.verified_mir is None


def test_langgraph_bounded_repair_loop_repairs_inventory_drop_activation_and_reverifies() -> None:
    inv_psir = json.loads((SPEC_DIR / "inventory.json").read_text(encoding="utf-8"))
    inv_mir = json.loads((MIR_DIR / "inventory.json").read_text(encoding="utf-8"))
    prof = PROF_BY_ID["inventory_fixed"]
    buggy_mir = apply_json_patch(inv_mir, prof["mutations"][0]["edit"])  # drop_activation

    captured_prompts: list[str] = []

    def _responder(messages, idx: int) -> str:
        captured_prompts.append(messages[-1].content)
        if idx == 0:
            return _bundle(buggy_mir, prof["decision_mapping"], rationale="initial attempt missing activation")
        return _bundle(inv_mir, prof["decision_mapping"], rationale="repaired after counterexample")

    model = ScriptedChatModel(responder=_responder)
    result = run_llm_verification_pipeline(
        model,
        inv_psir,
        max_repairs=3,
        checks=prof["checks"],
        cases=prof["cases"],
        preferences=prof["preferences"],
        thread_id="test-repair-inv",
    )

    assert result.status == PipelineOutcomeStatus.VERIFIED
    assert result.attempts_used == 2
    assert len(result.history) == 2
    assert result.history[0].gate_decision == GateDecision.FAILED
    assert "FRM-01" in result.history[0].failed_rules
    assert result.history[0].repair_feedback is not None
    assert result.history[0].repair_feedback.formal_counterexamples[0]["psir_violations"] == ["INV-CLOSED"]
    # Confirm repair prompt actually received the exact counterexample feedback
    assert "INV-CLOSED" in captured_prompts[1]
    assert result.history[1].gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED
    assert result.final_report is not None
    assert result.final_report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
    assert result.verified_mir is not None


def test_exhausted_repair_loop_escalates_to_human_review_never_passes() -> None:
    prod_psir = json.loads((SPEC_DIR / "production.json").read_text(encoding="utf-8"))
    prod_mir = json.loads((MIR_DIR / "production.json").read_text(encoding="utf-8"))
    prof = PROF_BY_ID["production_fixed"]
    buggy_mir = apply_json_patch(prod_mir, prof["mutations"][0]["edit"])  # widen_limit_A

    model = ScriptedChatModel(responses=[_bundle(buggy_mir, prof["decision_mapping"])])
    result = run_llm_verification_pipeline(model, prod_psir, max_repairs=2, checks=prof["checks"])

    assert result.status == PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW
    assert result.attempts_used == 3  # 1 initial + 2 repairs
    assert result.verified_mir is None
    assert result.final_report is not None
    assert result.final_report.gate.decision == GateDecision.FAILED
    assert "exhausted" in result.human_review_reason.lower()


def test_inconclusive_gate_escalates_immediately_without_blind_retries() -> None:
    prod_psir = json.loads((SPEC_DIR / "production.json").read_text(encoding="utf-8"))
    prod_mir = json.loads((MIR_DIR / "production.json").read_text(encoding="utf-8"))
    prof = PROF_BY_ID["production_fixed"]

    model = ScriptedChatModel(responses=[_bundle(prod_mir, prof["decision_mapping"])])
    result = run_llm_verification_pipeline(
        model,
        prod_psir,
        max_repairs=3,
        checks=prof["checks"],
        cases=prof["cases"],
        backend=SimulatedTimeoutBackend(),
    )

    assert result.status == PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW
    assert result.attempts_used == 1  # Stopped immediately on INCONCLUSIVE!
    assert result.verified_mir is None
    assert result.final_report is not None
    assert result.final_report.gate.decision == GateDecision.INCONCLUSIVE


def test_malformed_json_from_llm_recovers_in_repair_loop() -> None:
    prod_psir = json.loads((SPEC_DIR / "production.json").read_text(encoding="utf-8"))
    prod_mir = json.loads((MIR_DIR / "production.json").read_text(encoding="utf-8"))
    prof = PROF_BY_ID["production_fixed"]

    model = ScriptedChatModel(
        responses=[
            '{"mir": {"a": 1, "a": 2}, "decision_mapping": []}',  # duplicate JSON key -> strict rejection!
            _bundle(prod_mir, prof["decision_mapping"]),
        ]
    )
    result = run_llm_verification_pipeline(model, prod_psir, max_repairs=2)

    assert result.status == PipelineOutcomeStatus.VERIFIED
    assert result.attempts_used == 2
    assert result.history[0].parse_error is not None
    assert "Duplicate JSON object key" in result.history[0].parse_error
    assert result.history[1].gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED
