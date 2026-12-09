"""Cryptographically bound PSVE -> MMVE handoff contracts and deterministic repair feedback.

Zero LLM dependency: enforces the Phase 4 fail-closed PSVE Gate invariants across
MMVE verification (`verify_candidate`), LangGraph orchestration, and solver execution.
"""

from __future__ import annotations

import copy
import hashlib
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from mmve.psve.engine import verify_problem_specification
from mmve.psve.schemas import (
    ConfirmationStatus,
    PSVEGateAction,
    PSVEReport,
    PSVRuleStatus,
    SpecValidationStatus,
)
from mmve.types import sha256_canonical_json


class PSVEHandoffError(ValueError):
    """Raised when a PSVE -> MMVE handoff violates fail-closed integrity or gate policy."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "PSVE_HANDOFF_INVALID",
        gate_action: PSVEGateAction | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.gate_action = gate_action


class PSVEConfirmedHandoff(BaseModel):
    """Immutable, 3-hash bound handoff artifact from PSVE to MMVE & Solver."""

    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any]
    trace_bundle: dict[str, Any]
    psve_report: PSVEReport
    corpus_sha256: str
    psir_sha256: str
    verification_report_sha256: str
    confirmation_record_sha256: str
    evidence_level: str
    gate_action: PSVEGateAction
    diagnostics_acknowledged: bool = False
    confirmed_by: str = ""
    source_documents: list[str] = Field(default_factory=list)


def build_locked_source_corpus(
    user_requirements: str,
    *,
    source_id: str = "src_user",
    kind: str = "user_prompt",
    language: str = "id",
) -> list[dict[str, Any]]:
    """Build an immutable canonical SourceCorpus entry matching schemas/psve/0.1.0.schema.json."""
    content_hash = hashlib.sha256(user_requirements.encode("utf-8")).hexdigest()
    return [
        {
            "source_id": source_id,
            "kind": kind,
            "language": language,
            "text": user_requirements,
            "source_sha256": content_hash,
        }
    ]


def build_psve_handoff(
    *,
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    z3_timeout_ms: int = 5000,
) -> PSVEConfirmedHandoff:
    """Re-verify (PSIR, trace_bundle) via PSVE and emit a locked handoff ONLY if Gate allows."""
    psir_copy = copy.deepcopy(psir)
    trace_copy = copy.deepcopy(trace_bundle)

    report = verify_problem_specification(
        psir=psir_copy,
        trace_bundle=trace_copy,
        z3_timeout_ms=z3_timeout_ms,
    )

    if not report.gate.can_proceed_to_mmve or report.gate.user_confirmation != ConfirmationStatus.CONFIRMED:
        raise PSVEHandoffError(
            f"PSVE Gate denied handoff to MMVE: action={report.gate.gate_action.value}, "
            f"spec={report.gate.specification_validation.value}, "
            f"confirm={report.gate.user_confirmation.value}, "
            f"reasons={report.gate.reasons}",
            code=f"PSVE_GATE_{report.gate.gate_action.value}",
            gate_action=report.gate.gate_action,
        )

    conf_rec = trace_copy.get("confirmation_record")
    if not isinstance(conf_rec, dict):
        raise PSVEHandoffError(
            "Missing confirmation_record in trace_bundle despite CONFIRMED gate state.",
            code="PSVE_MISSING_CONFIRMATION_RECORD",
            gate_action=report.gate.gate_action,
        )

    conf_sha = sha256_canonical_json(conf_rec)
    acked = bool(conf_rec.get("acknowledged_diagnostics"))
    source_docs = [
        str(s.get("document", ""))
        for s in psir_copy.get("sources", [])
        if isinstance(s, dict) and s.get("document") and str(s.get("document")) not in ("user_input", "user_requirements")
    ]

    return PSVEConfirmedHandoff(
        psir=psir_copy,
        trace_bundle=trace_copy,
        psve_report=report,
        corpus_sha256=report.corpus_sha256,
        psir_sha256=report.psir_sha256,
        verification_report_sha256=report.report_sha256,
        confirmation_record_sha256=conf_sha,
        evidence_level=report.gate.evidence_level,
        gate_action=report.gate.gate_action,
        diagnostics_acknowledged=acked,
        confirmed_by=str(conf_rec.get("confirmed_by", "")),
        source_documents=source_docs,
    )


def verify_psve_handoff(
    handoff: PSVEConfirmedHandoff,
    *,
    psir: dict[str, Any] | None = None,
    reverify: bool = True,
    z3_timeout_ms: int = 5000,
) -> PSVEReport:
    """Anti-tamper verification of a PSVEConfirmedHandoff before MMVE or Solver execution.

    Enforces Phase 4 Gate Invariant #4:
    - Verifies `sha256_canonical_json(psir) == handoff.psir_sha256 == confirmation_record.psir_sha256`
    - Verifies `confirmation_record_sha256`, `source_sha256`, and `verification_report_sha256`
    - When `reverify=True`, re-runs deterministic `verify_problem_specification` and checks
      `can_proceed_to_mmve == True` and `user_confirmation == CONFIRMED`.
    """
    embedded_psir_sha = sha256_canonical_json(handoff.psir)
    if embedded_psir_sha != handoff.psir_sha256:
        raise PSVEHandoffError(
            "PSVE handoff integrity violation: embedded PSIR hash diverged from handoff.psir_sha256.",
            code="PSVE_PSIR_TAMPERED",
            gate_action=PSVEGateAction.RECONFIRM_REQUIRED,
        )

    if psir is not None:
        caller_psir_sha = sha256_canonical_json(psir)
        if caller_psir_sha != handoff.psir_sha256:
            raise PSVEHandoffError(
                "PSVE handoff integrity violation: caller PSIR hash does not match confirmed handoff psir_sha256.",
                code="PSVE_CALLER_PSIR_MISMATCH",
                gate_action=PSVEGateAction.RECONFIRM_REQUIRED,
            )

    conf_rec = handoff.trace_bundle.get("confirmation_record")
    if not isinstance(conf_rec, dict):
        raise PSVEHandoffError(
            "PSVE handoff integrity violation: confirmation_record missing from trace_bundle.",
            code="PSVE_MISSING_CONFIRMATION_RECORD",
            gate_action=PSVEGateAction.RECONFIRM_REQUIRED,
        )

    if sha256_canonical_json(conf_rec) != handoff.confirmation_record_sha256:
        raise PSVEHandoffError(
            "PSVE handoff integrity violation: confirmation_record was modified after handoff creation.",
            code="PSVE_CONFIRMATION_RECORD_TAMPERED",
            gate_action=PSVEGateAction.RECONFIRM_REQUIRED,
        )

    if (
        conf_rec.get("psir_sha256") != handoff.psir_sha256
        or conf_rec.get("source_sha256") != handoff.corpus_sha256
        or conf_rec.get("verification_report_sha256") != handoff.verification_report_sha256
    ):
        raise PSVEHandoffError(
            "PSVE handoff integrity violation: 3-hash bindings inside confirmation_record do not match handoff.",
            code="PSVE_THREE_HASH_MISMATCH",
            gate_action=PSVEGateAction.RECONFIRM_REQUIRED,
        )

    if not reverify:
        if not handoff.psve_report.gate.can_proceed_to_mmve:
            raise PSVEHandoffError(
                f"PSVE handoff gate does not permit MMVE entry ({handoff.psve_report.gate.gate_action.value}).",
                code=f"PSVE_GATE_{handoff.psve_report.gate.gate_action.value}",
                gate_action=handoff.psve_report.gate.gate_action,
            )
        return handoff.psve_report

    fresh_report = verify_problem_specification(
        psir=handoff.psir,
        trace_bundle=handoff.trace_bundle,
        z3_timeout_ms=z3_timeout_ms,
    )
    if (
        not fresh_report.gate.can_proceed_to_mmve
        or fresh_report.gate.user_confirmation != ConfirmationStatus.CONFIRMED
        or fresh_report.psir_sha256 != handoff.psir_sha256
        or fresh_report.corpus_sha256 != handoff.corpus_sha256
        or fresh_report.report_sha256 != handoff.verification_report_sha256
    ):
        raise PSVEHandoffError(
            f"PSVE live re-verification failed before MMVE/Solver handoff: "
            f"action={fresh_report.gate.gate_action.value}, "
            f"spec={fresh_report.gate.specification_validation.value}, "
            f"confirm={fresh_report.gate.user_confirmation.value}, "
            f"reasons={fresh_report.gate.reasons}",
            code=f"PSVE_REVERIFY_{fresh_report.gate.gate_action.value}",
            gate_action=fresh_report.gate.gate_action,
        )

    return fresh_report


def build_psve_repair_feedback(
    report: PSVEReport,
    *,
    attempt: int = 1,
) -> dict[str, Any] | None:
    """Distill structured deterministic feedback ONLY when gate_action == REPAIR_EXTRACTOR.

    Crucially returns None for:
    - BLOCK_UNSUPPORTED (out-of-scope math must never trigger repair)
    - ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM (INFEASIBLE/UNBOUNDED with PASSED spec is NOT an extraction bug!)
    - CLARIFY_OR_CONFIRM / MANUAL_REVIEW_REQUIRED / ALLOW_TO_MMVE
    """
    if (
        report.gate.gate_action != PSVEGateAction.REPAIR_EXTRACTOR
        or report.gate.specification_validation != SpecValidationStatus.FAILED
    ):
        return None

    failed_rules: list[dict[str, Any]] = []
    for r in report.rules:
        if r.rule_id in {"PSV-01", "PSV-02", "PSV-03", "PSV-04", "PSV-05", "PSV-06"} and r.status == PSVRuleStatus.FAILED:
            ev = r.evidence if isinstance(r.evidence, dict) else {}
            issues: list[Any] = list(ev.get("issues") or ev.get("errors") or [])
            if r.rule_id == "PSV-02" and not issues:
                for u in ev.get("unmapped_numbers") or []:
                    issues.append({"code": "PSV_UNMAPPED_NUMBER", "raw_text": u.get("raw_text"), "reason": u.get("reason")})
                for c in ev.get("omitted_quantitative_clauses") or []:
                    issues.append({"code": "PSV_OMITTED_CLAUSE", "text": c.get("text")})
                for p in ev.get("dead_data_pointers") or []:
                    issues.append({"code": "PSV_DEAD_DATA", "pointer": p})
                for eid in ev.get("explicit_unmapped_ids") or []:
                    issues.append({"code": "PSV_EXPLICIT_UNMAPPED", "item_id": eid})
            failed_rules.append(
                {
                    "rule_id": r.rule_id,
                    "module": r.module,
                    "issues": issues,
                    "evidence": ev,
                }
            )

    summary_parts = [
        f"{item['rule_id']} ({item['module']}): {len(item['issues'])} issue(s)"
        for item in failed_rules
    ]
    return {
        "attempt": attempt,
        "gate_action": report.gate.gate_action.value,
        "failed_rule_ids": [item["rule_id"] for item in failed_rules],
        "failed_rules": failed_rules,
        "summary": "; ".join(summary_parts) if summary_parts else "PSVE specification validation failed.",
    }
