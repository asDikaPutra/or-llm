"""PSV-10 Confirmation & Integrity Validator and 3-Dimensional Fail-Closed PSVE Gate."""

from __future__ import annotations

from datetime import datetime, timezone
import time
from typing import Any

from mmve.psve.schemas import (
    BoundednessDiagStatus,
    ConfirmationStatus,
    FeasibilityDiagStatus,
    MathematicalDiagnostics,
    PSVEGateAction,
    PSVEGateDecision,
    PSVRuleResult,
    PSVRuleStatus,
    PSVSeverity,
    SpecValidationStatus,
)


_SPEC_VALIDATION_RULES = ("PSV-01", "PSV-02", "PSV-03", "PSV-04", "PSV-05", "PSV-06")


def aggregate_spec_validation(rules: list[PSVRuleResult]) -> SpecValidationStatus:
    """Compute Dimension 1 (Specification Validation) from PSV-01..PSV-06."""
    by_id = {r.rule_id: r for r in rules}
    statuses = [by_id[rid].status for rid in _SPEC_VALIDATION_RULES if rid in by_id]
    if any(s == PSVRuleStatus.UNSUPPORTED for s in statuses):
        return SpecValidationStatus.UNSUPPORTED
    if any(s == PSVRuleStatus.FAILED for s in statuses):
        return SpecValidationStatus.FAILED
    if any(s == PSVRuleStatus.INCONCLUSIVE for s in statuses):
        return SpecValidationStatus.INCONCLUSIVE
    return SpecValidationStatus.PASSED


def run_psv10_confirmation_integrity(
    *,
    trace_bundle: dict[str, Any],
    corpus_sha256: str,
    psir_sha256: str,
    report_sha256: str,
    spec_validation: SpecValidationStatus,
    rules_pre_confirmation: list[PSVRuleResult],
    diagnostics: MathematicalDiagnostics,
    pending_assumptions: list[str],
    unresolved_questions: list[dict[str, Any]],
) -> tuple[PSVRuleResult, ConfirmationStatus]:
    """Validate 3-hash ConfirmationRecord binding, assumption/question coverage, and diagnostic acknowledgements."""
    t0 = time.perf_counter()
    conf = trace_bundle.get("confirmation_record")

    if not isinstance(conf, dict):
        res = PSVRuleResult(
            rule_id="PSV-10",
            module="confirmation_integrity",
            severity=PSVSeverity.BLOCKING,
            status=PSVRuleStatus.INCONCLUSIVE,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            evidence={"confirmation_status": ConfirmationStatus.PENDING.value, "reason": "No ConfirmationRecord present"},
        )
        return res, ConfirmationStatus.PENDING

    # 1. Cryptographic 3-hash binding check (catches P18 post-confirmation tampering!)
    hash_checks = {
        "source_sha256_match": conf.get("source_sha256") == corpus_sha256,
        "psir_sha256_match": conf.get("psir_sha256") == psir_sha256,
        "verification_report_sha256_match": conf.get("verification_report_sha256") == report_sha256,
    }
    if not all(hash_checks.values()):
        res = PSVRuleResult(
            rule_id="PSV-10",
            module="confirmation_integrity",
            severity=PSVSeverity.BLOCKING,
            status=PSVRuleStatus.FAILED,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            evidence={
                "confirmation_status": ConfirmationStatus.INVALIDATED.value,
                "code": "PSV_CONFIRMATION_HASH_MISMATCH",
                "hash_checks": hash_checks,
            },
        )
        return res, ConfirmationStatus.INVALIDATED

    # 2. Check completeness of confirmed_assumptions & resolved_questions (catches P16, P17!)
    confirmed_assumps = set(conf.get("confirmed_assumptions", []))
    missing_assumps = [a for a in pending_assumptions if a not in confirmed_assumps]

    resolved_q_ids = {q.get("id") for q in conf.get("resolved_questions", []) if q.get("answer")}
    missing_questions = [q["id"] for q in unresolved_questions if q.get("id") not in resolved_q_ids]

    # 3. Check mandatory diagnostic acknowledgements (P14 INFEASIBLE, P15 UNBOUNDED)
    acked_diags = {d.get("diagnostic_code") for d in conf.get("acknowledged_diagnostics", [])}
    missing_diag_acks: list[str] = []
    if diagnostics.feasibility == FeasibilityDiagStatus.INFEASIBLE and "INFEASIBLE" not in acked_diags:
        missing_diag_acks.append("INFEASIBLE")
    if diagnostics.boundedness == BoundednessDiagStatus.UNBOUNDED and "UNBOUNDED" not in acked_diags:
        missing_diag_acks.append("UNBOUNDED")

    # 4. Check manual_review_overrides if specification_validation == INCONCLUSIVE
    missing_manual_overrides: list[str] = []
    if spec_validation == SpecValidationStatus.INCONCLUSIVE:
        overrides = conf.get("manual_review_overrides", [])
        accepted_rules = {
            o.get("rule_id")
            for o in overrides
            if o.get("reviewer_decision") == "accepted_after_review" and str(o.get("justification", "")).strip()
        }
        for r in rules_pre_confirmation:
            if r.rule_id in _SPEC_VALIDATION_RULES and r.status == PSVRuleStatus.INCONCLUSIVE:
                if r.rule_id not in accepted_rules:
                    missing_manual_overrides.append(r.rule_id)

    if missing_assumps or missing_questions or missing_diag_acks or missing_manual_overrides:
        res = PSVRuleResult(
            rule_id="PSV-10",
            module="confirmation_integrity",
            severity=PSVSeverity.BLOCKING,
            status=PSVRuleStatus.INCONCLUSIVE,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            evidence={
                "confirmation_status": ConfirmationStatus.PENDING.value,
                "hash_checks": hash_checks,
                "missing_assumptions": missing_assumps,
                "missing_questions": missing_questions,
                "missing_diagnostic_acks": missing_diag_acks,
                "missing_manual_overrides": missing_manual_overrides,
            },
        )
        return res, ConfirmationStatus.PENDING

    res = PSVRuleResult(
        rule_id="PSV-10",
        module="confirmation_integrity",
        severity=PSVSeverity.BLOCKING,
        status=PSVRuleStatus.PASSED,
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
        evidence={
            "confirmation_status": ConfirmationStatus.CONFIRMED.value,
            "hash_checks": hash_checks,
            "confirmed_by": conf.get("confirmed_by"),
            "confirmed_at": conf.get("confirmed_at"),
        },
    )
    return res, ConfirmationStatus.CONFIRMED


def evaluate_psve_gate(
    *,
    spec_validation: SpecValidationStatus,
    diagnostics: MathematicalDiagnostics,
    user_confirmation: ConfirmationStatus,
    rules: list[PSVRuleResult],
) -> PSVEGateDecision:
    """Evaluate the 3-dimensional fail-closed PSVE Gate truth table (docs/psve_gate_specification.md)."""
    failed_rules = [r.rule_id for r in rules if r.rule_id in _SPEC_VALIDATION_RULES and r.status == PSVRuleStatus.FAILED]
    inconc_rules = [r.rule_id for r in rules if r.rule_id in _SPEC_VALIDATION_RULES and r.status == PSVRuleStatus.INCONCLUSIVE]
    unsup_rules = [r.rule_id for r in rules if r.rule_id in _SPEC_VALIDATION_RULES and r.status == PSVRuleStatus.UNSUPPORTED]

    if spec_validation == SpecValidationStatus.UNSUPPORTED:
        return PSVEGateDecision(
            specification_validation=spec_validation,
            mathematical_diagnostics=diagnostics,
            user_confirmation=user_confirmation,
            gate_action=PSVEGateAction.BLOCK_UNSUPPORTED,
            can_proceed_to_mmve=False,
            evidence_level="unsupported_out_of_scope",
            reasons=[f"Specification requires theory outside LP/IP/MILP scope ({', '.join(unsup_rules)})."],
        )

    if spec_validation == SpecValidationStatus.FAILED:
        return PSVEGateDecision(
            specification_validation=spec_validation,
            mathematical_diagnostics=diagnostics,
            user_confirmation=user_confirmation,
            gate_action=PSVEGateAction.REPAIR_EXTRACTOR,
            can_proceed_to_mmve=False,
            evidence_level="rejected",
            reasons=[f"Deterministic specification validation failed: {', '.join(failed_rules)}."],
        )

    if user_confirmation == ConfirmationStatus.INVALIDATED:
        return PSVEGateDecision(
            specification_validation=spec_validation,
            mathematical_diagnostics=diagnostics,
            user_confirmation=user_confirmation,
            gate_action=PSVEGateAction.RECONFIRM_REQUIRED,
            can_proceed_to_mmve=False,
            evidence_level="invalidated_confirmation",
            reasons=["PSIR, source corpus, or verification report changed after confirmation; fresh confirmation required."],
        )

    if spec_validation == SpecValidationStatus.INCONCLUSIVE:
        if user_confirmation == ConfirmationStatus.CONFIRMED:
            return PSVEGateDecision(
                specification_validation=spec_validation,
                mathematical_diagnostics=diagnostics,
                user_confirmation=user_confirmation,
                gate_action=PSVEGateAction.ALLOW_TO_MMVE_WITH_MANUAL_AUDIT,
                can_proceed_to_mmve=True,
                evidence_level="human_reviewed_partial",
                reasons=[f"Inconclusive deterministic rule(s) ({', '.join(inconc_rules)}) explicitly reviewed and confirmed by user."],
            )
        return PSVEGateDecision(
            specification_validation=spec_validation,
            mathematical_diagnostics=diagnostics,
            user_confirmation=user_confirmation,
            gate_action=PSVEGateAction.MANUAL_REVIEW_REQUIRED,
            can_proceed_to_mmve=False,
            evidence_level="inconclusive",
            reasons=[f"Rule(s) inconclusive ({', '.join(inconc_rules)}); never auto-promoted to PASSED."],
        )

    # spec_validation == PASSED
    if user_confirmation == ConfirmationStatus.CONFIRMED:
        reasons = ["All deterministic PSVE checks passed and 3-hash user confirmation is valid."]
        if diagnostics.feasibility == FeasibilityDiagStatus.INFEASIBLE:
            reasons.append(f"Diagnostic INFEASIBLE (MUS={diagnostics.conflict_mus}) acknowledged by user.")
        elif diagnostics.boundedness == BoundednessDiagStatus.UNBOUNDED:
            reasons.append("Diagnostic UNBOUNDED acknowledged by user.")
        return PSVEGateDecision(
            specification_validation=spec_validation,
            mathematical_diagnostics=diagnostics,
            user_confirmation=user_confirmation,
            gate_action=PSVEGateAction.ALLOW_TO_MMVE,
            can_proceed_to_mmve=True,
            evidence_level="psve_verified_and_confirmed",
            reasons=reasons,
        )

    # spec_validation == PASSED and user_confirmation == PENDING
    if (
        diagnostics.feasibility == FeasibilityDiagStatus.INFEASIBLE
        or diagnostics.boundedness == BoundednessDiagStatus.UNBOUNDED
    ):
        return PSVEGateDecision(
            specification_validation=spec_validation,
            mathematical_diagnostics=diagnostics,
            user_confirmation=user_confirmation,
            gate_action=PSVEGateAction.ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM,
            can_proceed_to_mmve=False,
            evidence_level="awaiting_diagnostic_acknowledgement",
            reasons=[
                f"Specification accurately reflects source, but mathematical diagnostics reported "
                f"feasibility={diagnostics.feasibility.value}, boundedness={diagnostics.boundedness.value}; "
                "explicit user acknowledgement required."
            ],
        )

    return PSVEGateDecision(
        specification_validation=spec_validation,
        mathematical_diagnostics=diagnostics,
        user_confirmation=user_confirmation,
        gate_action=PSVEGateAction.CLARIFY_OR_CONFIRM,
        can_proceed_to_mmve=False,
        evidence_level="awaiting_user_confirmation",
        reasons=["Specification passed deterministic checks; pending user confirmation / clarification."],
    )


def build_confirmation_record(
    *,
    corpus_sha256: str,
    psir_sha256: str,
    report_sha256: str,
    confirmed_by: str,
    confirmed_assumptions: list[str] | None = None,
    resolved_questions: list[dict[str, str]] | None = None,
    acknowledged_diagnostics: list[dict[str, str]] | None = None,
    manual_review_overrides: list[dict[str, str]] | None = None,
    confirmed_at: str | None = None,
) -> dict[str, Any]:
    """Construct a schema-valid 3-hash ConfirmationRecord."""
    rec: dict[str, Any] = {
        "source_sha256": corpus_sha256,
        "psir_sha256": psir_sha256,
        "verification_report_sha256": report_sha256,
        "confirmed_by": confirmed_by,
        "confirmed_at": confirmed_at or datetime.now(timezone.utc).isoformat(),
        "confirmed_assumptions": list(confirmed_assumptions or []),
        "resolved_questions": list(resolved_questions or []),
        "acknowledged_diagnostics": list(acknowledged_diagnostics or []),
    }
    if manual_review_overrides:
        rec["manual_review_overrides"] = list(manual_review_overrides)
    return rec
