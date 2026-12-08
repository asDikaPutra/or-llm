"""Structured MIR generator and deterministic MMVE RepairFeedback builder."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import ValidationError

from mmve.llm.extractor import extract_json_text, message_content_to_str
from mmve.llm.prompts import GENERATION_PROMPT, REPAIR_PROMPT
from mmve.llm.schemas import CandidateBundle, RepairFeedback
from mmve.report import VerificationReport
from mmve.types import DuplicateKeyError, RuleStatus, StrictJSONError, loads_strict_json


def build_repair_feedback(
    report: VerificationReport,
    *,
    attempt: int,
) -> RepairFeedback:
    """Deterministically distill a FAILED VerificationReport into structured RepairFeedback."""
    failed_rules: list[str] = []
    static_errors: list[dict[str, Any]] = []
    formal_counterexamples: list[dict[str, Any]] = []
    behavioral_failures: list[dict[str, Any]] = []
    summary_parts: list[str] = []

    for r in report.rules:
        if r.status != RuleStatus.FAILED:
            continue
        failed_rules.append(r.rule_id)

        if r.module in ("precondition", "structural", "mathematical", "dimensional", "traceability", "semantic"):
            for issue in r.evidence.get("issues", []):
                static_errors.append(
                    {
                        "rule_id": r.rule_id,
                        "code": issue.get("code"),
                        "pointer": issue.get("pointer", r.location),
                        "message": issue.get("message"),
                    }
                )
            if r.evidence.get("issues"):
                first = r.evidence["issues"][0]
                summary_parts.append(f"{r.rule_id} ({first.get('code')} at {first.get('pointer', '')}): {first.get('message')}")
        elif r.module == "formal":
            ce = {
                "rule_id": r.rule_id,
                "obligation_id": r.evidence.get("obligation_id"),
                "disagreement": r.evidence.get("disagreement"),
            }
            for key in (
                "counterexample_decision",
                "counterexample_aux",
                "psir_violations",
                "mir_violations",
                "observation_mismatches",
                "left_decision",
                "right_decision",
                "psir_preference",
                "mir_preference",
                "psir_objective",
                "mir_objective",
                "psir_objectives",
                "mir_objectives",
                "objective_y1",
                "objective_y2",
            ):
                if key in r.evidence:
                    ce[key] = r.evidence[key]
            formal_counterexamples.append(ce)
            summary_parts.append(
                f"{r.rule_id} ({ce.get('obligation_id')}): {ce.get('disagreement')}"
            )
        elif r.module == "behavioral":
            for fail in r.evidence.get("failures", [])[:3]:
                behavioral_failures.append({"rule_id": r.rule_id, "detail": fail})

    return RepairFeedback(
        attempt=attempt,
        gate_decision=report.gate.decision,
        failed_rules=failed_rules,
        static_errors=static_errors,
        formal_counterexamples=formal_counterexamples,
        behavioral_failures=behavioral_failures,
        summary="; ".join(summary_parts) if summary_parts else f"Failed rules: {', '.join(failed_rules)}",
    )


def generate_candidate_bundle(
    chat_model: BaseChatModel,
    psir: dict[str, Any],
    *,
    feedback: RepairFeedback | None = None,
    previous_mir: dict[str, Any] | None = None,
    strategy_hint: str = "",
    guardrail_config: Any | None = None,
    token_counter: list[int] | None = None,
    privacy_vault: Any | None = None,
    enforce_egress_leak_check: bool = True,
) -> tuple[CandidateBundle | None, str | None]:
    """Invoke a LangChain BaseChatModel to generate or repair a structured MIR CandidateBundle.

    Automatically injects relevant verified MIR 0.1.0 modeling patterns on initial generation,
    enforces privacy egress leak checks (when privacy_vault is provided), enforces output
    byte-size guardrails, records token usage, and validates strictly against CandidateBundle.
    Never executes arbitrary code emitted by the LLM.
    """
    from mmve.llm.guardrails import (
        GuardrailViolationError,
        check_output_size_guardrail,
        extract_token_usage,
    )
    from mmve.llm.patterns import format_patterns_for_prompt, select_relevant_patterns
    from mmve.llm.privacy import PRIVACY_MODE_GUIDANCE, assert_no_secret_leak

    psir_json = json.dumps(psir, indent=2, sort_keys=True)
    if feedback is None:
        patterns = select_relevant_patterns(psir)
        pattern_text = format_patterns_for_prompt(patterns)
        base_hint = strategy_hint or "Standard direct/tight formulation."
        effective_hint = (
            f"{base_hint}\n\n{PRIVACY_MODE_GUIDANCE}" if privacy_vault is not None else base_hint
        )
        if privacy_vault is not None and enforce_egress_leak_check:
            assert_no_secret_leak(f"{psir_json}\n{effective_hint}", privacy_vault)
        chain = GENERATION_PROMPT | chat_model
        response = chain.invoke(
            {
                "psir_json": psir_json,
                "pattern_guidance": pattern_text,
                "strategy_hint": effective_hint,
            }
        )
    else:
        prev_json = json.dumps(previous_mir or {}, indent=2, sort_keys=True)
        fb_json = feedback.model_dump_json(indent=2)
        privacy_note = PRIVACY_MODE_GUIDANCE if privacy_vault is not None else "None."
        if privacy_vault is not None and enforce_egress_leak_check:
            assert_no_secret_leak(f"{psir_json}\n{prev_json}\n{fb_json}\n{privacy_note}", privacy_vault)
        chain = REPAIR_PROMPT | chat_model
        response = chain.invoke(
            {
                "psir_json": psir_json,
                "previous_mir_json": prev_json,
                "attempt": feedback.attempt,
                "feedback_json": fb_json,
                "privacy_guidance": privacy_note,
            }
        )

    if token_counter is not None:
        token_counter.append(extract_token_usage(response))

    raw_content = message_content_to_str(response.content)
    try:
        check_output_size_guardrail(raw_content, config=guardrail_config)
    except GuardrailViolationError as exc:
        return None, str(exc)

    raw_text = extract_json_text(raw_content)
    try:
        parsed = loads_strict_json(raw_text)
    except (DuplicateKeyError, StrictJSONError) as exc:
        return None, f"Strict JSON parse error from LLM output: {exc}"

    try:
        bundle = CandidateBundle.model_validate(parsed)
    except ValidationError as exc:
        return None, f"LLM output failed CandidateBundle schema validation: {exc.errors()}"

    return bundle, None
