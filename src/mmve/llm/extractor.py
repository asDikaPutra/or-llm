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
from mmve.llm.prompts import (
    BRAINSTORM_PROMPT,
    EXTRACTION_PROMPT,
    PSVE_EXTRACTION_PROMPT,
    PSVE_EXTRACTION_REPAIR_PROMPT,
)
from mmve.llm.schemas import (
    BrainstormProposal,
    DraftPSIRProposal,
    PSVEDraftExtractionResult,
    PSVEExtractionAttemptRecord,
)
from mmve.psir.loader import validate_psir
from mmve.psve.engine import verify_problem_specification
from mmve.psve.handoff import build_locked_source_corpus, build_psve_repair_feedback
from mmve.psve.schemas import (
    PSVEGateAction,
    PSVRuleStatus,
    SpecValidationStatus,
    compute_corpus_sha256,
)
from mmve.types import (
    DuplicateKeyError,
    RuleStatus,
    StrictJSONError,
    loads_strict_json,
    sha256_canonical_json,
)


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


def _extract_response_tokens(response: Any) -> int:
    usage = getattr(response, "usage_metadata", None)
    if isinstance(usage, dict):
        if "total_tokens" in usage and isinstance(usage["total_tokens"], int):
            return usage["total_tokens"]
        return int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
    meta = getattr(response, "response_metadata", None)
    if isinstance(meta, dict):
        tok = meta.get("token_usage") or meta.get("usage")
        if isinstance(tok, dict):
            return int(tok.get("total_tokens", 0))
    return 0


def _resolve_missing_span_offsets(
    trace_bundle: dict[str, Any],
    locked_sources: list[dict[str, Any]],
) -> None:
    """Fill char_start/char_end ONLY when omitted/None and exact_quote appears verbatim in source.

    Security invariant:
    - Never alters explicit integer offsets supplied by the LLM (so tampered offsets fail PSV-01).
    - Never alters exact_quote; if exact_quote is not a verbatim substring of the locked source,
      leaves offsets missing/invalid so PSV-01 immediately rejects fabricated quotes.
    """
    src_by_id = {
        str(s["source_id"]): str(s.get("text", ""))
        for s in locked_sources
        if isinstance(s, dict) and "source_id" in s
    }
    spans = trace_bundle.get("spans")
    if not isinstance(spans, list):
        return
    for sp in spans:
        if not isinstance(sp, dict):
            continue
        if sp.get("char_start") is not None and sp.get("char_end") is not None:
            continue
        sid = str(sp.get("source_id", ""))
        quote = sp.get("exact_quote")
        if sid in src_by_id and isinstance(quote, str) and quote:
            idx = src_by_id[sid].find(quote)
            if idx >= 0:
                sp["char_start"] = idx
                sp["char_end"] = idx + len(quote)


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


def extract_psve_verified_draft(
    chat_model: BaseChatModel,
    user_requirements: str,
    *,
    sources: list[dict[str, Any]] | None = None,
    contract_hint: str = "declarative",
    language: str = "id",
    max_repairs: int = 2,
    guardrail_config: GuardrailConfig | None = None,
    z3_timeout_ms: int = 5000,
) -> PSVEDraftExtractionResult:
    """Extract NL requirements into a DRAFT PSIR + Traceability Bundle verified by PSVE.

    Enforces:
    1. Pre-LLM input guardrails (0 tokens spent on off-topic, secrets, prompt injection, out-of-scope math).
    2. Immutable locked SourceCorpus (LLM can never alter sources[].content or sha256 to fake quotes).
    3. Strict anti-self-confirmation (baseline forced to 'draft', confirmation_record always stripped).
    4. Bounded PSVE repair loop: retries ONLY when gate_action == REPAIR_EXTRACTOR (PSV-01..06 FAILED)
       or JSON parse error; NEVER falsely repairs valid INFEASIBLE/UNBOUNDED specs (P14/P15) and
       immediately halts on BLOCK_UNSUPPORTED (P20).
    """
    import json
    import time

    cfg = guardrail_config or GuardrailConfig()
    audit = enforce_input_guardrails(user_requirements, config=cfg)

    locked_sources = (
        copy.deepcopy(sources)
        if sources is not None
        else build_locked_source_corpus(audit.sanitized_text, language=language)
    )
    corpus_sha = compute_corpus_sha256(locked_sources)
    locked_sources_json = json.dumps(locked_sources, ensure_ascii=False, indent=2)

    history: list[PSVEExtractionAttemptRecord] = []
    seen_bundle_hashes: set[str] = set()
    total_tokens = 0
    last_psir: dict[str, Any] | None = None
    last_trace: dict[str, Any] | None = None
    last_report: Any | None = None
    last_feedback: dict[str, Any] | None = None

    total_attempts = 1 + max(0, max_repairs)

    for attempt in range(1, total_attempts + 1):
        t0 = time.perf_counter()
        if attempt == 1 or last_feedback is None or last_psir is None or last_trace is None:
            chain = PSVE_EXTRACTION_PROMPT | chat_model
            response = chain.invoke(
                {
                    "contract_hint": contract_hint,
                    "locked_sources_json": locked_sources_json,
                    "user_requirements": audit.sanitized_text,
                }
            )
        else:
            chain = PSVE_EXTRACTION_REPAIR_PROMPT | chat_model
            response = chain.invoke(
                {
                    "locked_sources_json": locked_sources_json,
                    "previous_psir_json": json.dumps(last_psir, ensure_ascii=False, indent=2),
                    "previous_trace_json": json.dumps(last_trace, ensure_ascii=False, indent=2),
                    "attempt": attempt - 1,
                    "feedback_json": json.dumps(last_feedback, ensure_ascii=False, indent=2),
                }
            )

        used_tokens = _extract_response_tokens(response)
        total_tokens += used_tokens
        raw_content = message_content_to_str(response.content)

        parse_error: str | None = None
        psir_cand: dict[str, Any] | None = None
        trace_cand: dict[str, Any] | None = None
        try:
            check_output_size_guardrail(raw_content, config=cfg)
            raw_text = extract_json_text(raw_content)
            parsed = loads_strict_json(raw_text)
            if not isinstance(parsed, dict) or not isinstance(parsed.get("psir"), dict) or not isinstance(parsed.get("trace_bundle"), dict):
                raise ValueError("PSVE extraction output must be a JSON object with 'psir' and 'trace_bundle' dict keys.")
            psir_cand = copy.deepcopy(parsed["psir"])
            trace_cand = copy.deepcopy(parsed["trace_bundle"])
        except (StrictJSONError, DuplicateKeyError, ValueError) as exc:
            parse_error = str(exc)

        if parse_error is not None or psir_cand is None or trace_cand is None:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            fb = {
                "attempt": attempt,
                "gate_action": PSVEGateAction.REPAIR_EXTRACTOR.value,
                "failed_rule_ids": ["PSVE_ENVELOPE_SCHEMA"],
                "failed_rules": [{"rule_id": "PSVE_ENVELOPE_SCHEMA", "issues": [{"message": parse_error}]}],
                "summary": parse_error or "Invalid JSON envelope.",
            }
            history.append(
                PSVEExtractionAttemptRecord(
                    attempt=attempt,
                    specification_validation=SpecValidationStatus.FAILED.value,
                    gate_action=PSVEGateAction.REPAIR_EXTRACTOR.value,
                    failed_rules=["PSVE_ENVELOPE_SCHEMA"],
                    parse_error=parse_error,
                    repair_feedback=fb,
                    elapsed_ms=elapsed_ms,
                    tokens_used=used_tokens,
                )
            )
            last_feedback = fb
            if cfg.max_total_tokens is not None and total_tokens > cfg.max_total_tokens:
                break
            continue

        # Hard security invariants before PSVE verification:
        # 1. Anti-self-confirmation: LLM can NEVER confirm its own draft or emit confirmation_record
        psir_cand["baseline"] = {"status": "draft"}
        trace_cand.pop("confirmation_record", None)
        # 2. Anti-source-tampering: always bind locked authentic SourceCorpus verbatim
        trace_cand["sources"] = copy.deepcopy(locked_sources)
        trace_cand.setdefault("psve_trace_version", "0.1.0")
        # 3. Fill omitted span offsets ONLY when exact_quote appears verbatim in locked source
        _resolve_missing_span_offsets(trace_cand, locked_sources)

        report = verify_problem_specification(
            psir=psir_cand,
            trace_bundle=trace_cand,
            z3_timeout_ms=z3_timeout_ms,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        failed_ids = [
            r.rule_id
            for r in report.rules
            if r.status in (PSVRuleStatus.FAILED, PSVRuleStatus.UNSUPPORTED)
        ]
        fb = build_psve_repair_feedback(report, attempt=attempt)
        bundle_hash = sha256_canonical_json({"psir": psir_cand, "trace_bundle": trace_cand})

        history.append(
            PSVEExtractionAttemptRecord(
                attempt=attempt,
                psir_sha256=report.psir_sha256,
                specification_validation=report.gate.specification_validation.value,
                gate_action=report.gate.gate_action.value,
                failed_rules=failed_ids,
                repair_feedback=fb,
                elapsed_ms=elapsed_ms,
                tokens_used=used_tokens,
            )
        )

        last_psir = psir_cand
        last_trace = trace_cand
        last_report = report
        last_feedback = fb

        gate_action = report.gate.gate_action

        # Stop immediately when spec is ready for human confirmation / clarification / diagnostic ack / manual audit,
        # OR when BLOCK_UNSUPPORTED (never retry out-of-scope math!)
        if gate_action != PSVEGateAction.REPAIR_EXTRACTOR:
            break

        # Duplicate-draft early stop to prevent stuck retries
        if cfg.stop_on_duplicate_mir and bundle_hash in seen_bundle_hashes:
            break
        seen_bundle_hashes.add(bundle_hash)

        if cfg.max_total_tokens is not None and total_tokens > cfg.max_total_tokens:
            break

    final_action = (
        last_report.gate.gate_action.value
        if last_report is not None
        else PSVEGateAction.REPAIR_EXTRACTOR.value
    )
    final_spec_val = (
        last_report.gate.specification_validation.value
        if last_report is not None
        else SpecValidationStatus.FAILED.value
    )
    ready_for_human = final_action in (
        PSVEGateAction.CLARIFY_OR_CONFIRM.value,
        PSVEGateAction.ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM.value,
        PSVEGateAction.MANUAL_REVIEW_REQUIRED.value,
    )
    blocked_unsupported = final_action == PSVEGateAction.BLOCK_UNSUPPORTED.value

    if blocked_unsupported:
        summary = "Blocked fail-closed by PSVE: user requirement is outside supported deterministic LP/IP/MILP scope."
    elif ready_for_human:
        summary = (
            f"Draft PSIR + Traceability verified by PSVE after {len(history)} attempt(s); "
            f"awaiting human review/confirmation ({final_action})."
        )
    else:
        summary = (
            f"PSVE extraction failed after {len(history)} attempt(s) "
            f"(spec_validation={final_spec_val}, gate_action={final_action})."
        )

    return PSVEDraftExtractionResult(
        psir=last_psir,
        trace_bundle=last_trace,
        psve_report=last_report,
        source_corpus_sha256=corpus_sha,
        gate_action=final_action,
        specification_validation=final_spec_val,
        attempts_used=len(history),
        max_repairs=max_repairs,
        total_tokens_used=total_tokens,
        history=history,
        guardrail_warnings=list(audit.warnings),
        detected_intent=audit.intent.value,
        ready_for_human_confirmation=ready_for_human,
        blocked_unsupported=blocked_unsupported,
        summary=summary,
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
