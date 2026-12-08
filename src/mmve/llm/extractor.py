"""Requirement extraction, explicit user confirmation, and PSIR revision locking."""

from __future__ import annotations

import copy
import re
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from mmve.llm.guardrails import (
    GuardrailAudit,
    GuardrailConfig,
    audit_psir_numeric_grounding,
    check_output_size_guardrail,
    enforce_input_guardrails,
)
from mmve.llm.prompts import BRAINSTORM_PROMPT, EXTRACTION_PROMPT
from mmve.llm.schemas import BrainstormProposal, DraftPSIRProposal
from mmve.psir.loader import validate_psir
from mmve.types import RuleStatus, loads_strict_json, sha256_canonical_json


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def extract_json_text(raw: str) -> str:
    """Strip an optional markdown ```json ... ``` fence from LLM text output."""
    match = _FENCE_RE.match(raw)
    return match.group(1) if match else raw.strip()


def message_content_to_str(content: Any) -> str:
    """Normalize LangChain AIMessage.content (str or list of content parts) to plain text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content)


def extract_draft_psir(
    chat_model: BaseChatModel,
    user_requirements: str,
    *,
    contract_hint: str | None = None,
    guardrail_config: GuardrailConfig | None = None,
) -> DraftPSIRProposal:
    """Invoke a LangChain BaseChatModel to extract a DRAFT PSIR 0.1.0 from user requirements.

    Guardrails enforced:
    1. Pre-LLM input guardrails: rejects off-topic (non-OR, non-brainstorming), leaked secrets,
       prompt injection, oversized inputs, and out-of-scope mathematical classes; redacts PII.
    2. Output byte-size guardrail before strict JSON parsing.
    3. Anti-self-confirmation: baseline.status is ALWAYS forced to 'draft'.
    4. Numeric grounding audit: flags numbers in psir.data absent from user_requirements.
    """
    cfg = guardrail_config or GuardrailConfig()
    audit = enforce_input_guardrails(user_requirements, config=cfg)

    chain = EXTRACTION_PROMPT | chat_model
    response = chain.invoke(
        {
            "contract_hint": contract_hint or "declarative",
            "user_requirements": audit.sanitized_text,
        }
    )
    raw_content = message_content_to_str(response.content)
    check_output_size_guardrail(raw_content, config=cfg)
    raw_text = extract_json_text(raw_content)
    parsed = loads_strict_json(raw_text)
    if not isinstance(parsed, dict):
        raise ValueError("Extracted PSIR must be a JSON object")

    # Enforce draft baseline invariant: LLM cannot self-confirm
    psir = copy.deepcopy(parsed)
    psir["baseline"] = {"status": "draft"}

    ungrounded = (
        audit_psir_numeric_grounding(audit.sanitized_text, psir)
        if cfg.check_numeric_grounding
        else []
    )
    if ungrounded and cfg.flag_ungrounded_as_open_questions:
        psir.setdefault("open_questions", []).extend(ungrounded)

    open_qs = [q for q in psir.get("open_questions", []) if q.get("status") != "resolved"]
    unconfirmed_assumptions = [a for a in psir.get("assumptions", []) if a.get("status") != "confirmed"]

    return DraftPSIRProposal(
        psir=psir,
        open_questions=open_qs,
        unconfirmed_assumptions=unconfirmed_assumptions,
        ungrounded_numbers=ungrounded,
        guardrail_warnings=list(audit.warnings),
        detected_intent=audit.intent.value,
    )


def brainstorm_optimization_problem(
    chat_model: BaseChatModel,
    user_input: str,
    *,
    guardrail_config: GuardrailConfig | None = None,
) -> tuple[BrainstormProposal, GuardrailAudit]:
    """Structured problem brainstorming for OR / business-operations problems.

    Still enforces all input guardrails: off-topic non-OR requests, leaked secrets,
    and prompt injections are rejected before calling the LLM.
    """
    cfg = guardrail_config or GuardrailConfig()
    audit = enforce_input_guardrails(user_input, config=cfg)

    chain = BRAINSTORM_PROMPT | chat_model
    response = chain.invoke({"user_input": audit.sanitized_text})
    raw_content = message_content_to_str(response.content)
    check_output_size_guardrail(raw_content, config=cfg)
    raw_text = extract_json_text(raw_content)
    parsed = loads_strict_json(raw_text)
    proposal = BrainstormProposal.model_validate(parsed)
    return proposal, audit


def confirm_psir(
    psir: dict[str, Any],
    *,
    authority: str,
    question_answers: dict[str, str] | None = None,
    confirm_assumptions: list[str] | None = None,
    decision_source_id: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Apply explicit human answers/confirmations to a draft PSIR and lock its SHA-256.

    Raises ValueError if PSIR fails structural validation (PRE-01) or still has
    unresolved open_questions or unconfirmed assumptions.
    """
    updated = copy.deepcopy(psir)
    answers = question_answers or {}
    confirmed_ids = set(confirm_assumptions or [])

    for q in updated.get("open_questions", []):
        qid = q.get("id")
        if qid in answers:
            q["status"] = "resolved"
            q["answer"] = answers[qid]
            if decision_source_id:
                q["decision_source_id"] = decision_source_id

    for a in updated.get("assumptions", []):
        if a.get("id") in confirmed_ids:
            a["status"] = "confirmed"

    remaining_open = [q["id"] for q in updated.get("open_questions", []) if q.get("status") != "resolved"]
    remaining_assumptions = [a["id"] for a in updated.get("assumptions", []) if a.get("status") != "confirmed"]
    if remaining_open or remaining_assumptions:
        raise ValueError(
            f"Cannot confirm PSIR while unresolved items remain: "
            f"open_questions={remaining_open}, unconfirmed_assumptions={remaining_assumptions}"
        )

    updated["baseline"] = {"status": "confirmed", "authority": authority}
    res = validate_psir(updated)
    if res.pre01_status != RuleStatus.PASSED:
        raise ValueError(f"Confirmed PSIR failed PRE-01 validation: {[i.to_dict() for i in res.issues.get('PRE-01', [])]}")

    return updated, sha256_canonical_json(updated)


def revise_psir_requirement(
    psir: dict[str, Any],
    *,
    requirement_id: str,
    new_statement: str,
    data_updates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Revise a requirement or data in PSIR, incrementing revision and resetting baseline to 'draft'.

    Enforces acceptance-gate rule: requirement changes ALWAYS require fresh human confirmation.
    """
    revised = copy.deepcopy(psir)
    found = False
    for req in revised.get("requirements", []):
        if req.get("id") == requirement_id:
            req["statement"] = new_statement
            found = True
            break
    if not found:
        raise KeyError(f"Requirement {requirement_id!r} not found in PSIR")

    if data_updates:
        revised.setdefault("data", {}).update(copy.deepcopy(data_updates))

    revised["revision"] = int(revised.get("revision", 1)) + 1
    revised["baseline"] = {"status": "draft"}
    return revised
