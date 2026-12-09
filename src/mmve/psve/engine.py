"""High-level Problem Specification Verification Engine (PSVE) orchestrating PSV-01..PSV-10 & 3D Gate."""

from __future__ import annotations

import copy
from typing import Any

from mmve.psve.diagnostics import (
    run_psv06_mathematical_consistency,
    run_psv07_mathematical_diagnostics,
    run_psv08_ambiguity_and_assumptions,
    run_psv09_deterministic_explanation,
)
from mmve.psve.gate import (
    aggregate_spec_validation,
    build_confirmation_record,
    evaluate_psve_gate,
    run_psv10_confirmation_integrity,
)
from mmve.psve.grounding import (
    run_psv01_source_integrity,
    run_psv02_requirement_coverage,
    run_psv03_data_grounding,
    run_psv04_semantic_grounding,
    run_psv05_dimensional,
)
from mmve.psve.schemas import (
    MathematicalDiagnostics,
    PSVEReport,
    PSVRuleResult,
    PSVRuleStatus,
    PSVSeverity,
    compute_corpus_sha256,
    compute_report_sha256_for_confirmation,
)
from mmve.types import sha256_canonical_json


def verify_problem_specification(
    *,
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    z3_timeout_ms: int = 5000,
) -> PSVEReport:
    """Run all 10 deterministic PSVE modules (PSV-01..PSV-10) and evaluate the 3-dimensional PSVE Gate."""
    psir_sha = sha256_canonical_json(psir)
    corpus_sha = (
        compute_corpus_sha256(trace_bundle.get("sources", []))
        if isinstance(trace_bundle.get("sources"), list)
        else ""
    )

    # 1. PSV-01: Source Integrity
    r01, sources_by_id, spans_by_id = run_psv01_source_integrity(psir, trace_bundle)
    rules: list[PSVRuleResult] = [r01]

    # 2. PSV-02..PSV-05: Grounding, Coverage, Semantic, Dimensional
    if r01.status == PSVRuleStatus.PASSED or (sources_by_id and spans_by_id):
        r02 = run_psv02_requirement_coverage(psir, trace_bundle, sources_by_id, spans_by_id)
        r03 = run_psv03_data_grounding(psir, trace_bundle, sources_by_id, spans_by_id)
        r04 = run_psv04_semantic_grounding(psir, trace_bundle, sources_by_id, spans_by_id)
        r05 = run_psv05_dimensional(psir, trace_bundle)
    else:
        r02 = PSVRuleResult(rule_id="PSV-02", module="requirement_coverage", severity=PSVSeverity.BLOCKING, status=PSVRuleStatus.NOT_APPLICABLE, evidence={"blocked_by": ["PSV-01"]})
        r03 = PSVRuleResult(rule_id="PSV-03", module="data_grounding", severity=PSVSeverity.BLOCKING, status=PSVRuleStatus.NOT_APPLICABLE, evidence={"blocked_by": ["PSV-01"]})
        r04 = PSVRuleResult(rule_id="PSV-04", module="semantic_grounding", severity=PSVSeverity.BLOCKING, status=PSVRuleStatus.NOT_APPLICABLE, evidence={"blocked_by": ["PSV-01"]})
        r05 = PSVRuleResult(rule_id="PSV-05", module="dimensional", severity=PSVSeverity.BLOCKING, status=PSVRuleStatus.NOT_APPLICABLE, evidence={"blocked_by": ["PSV-01"]})
    rules.extend([r02, r03, r04, r05])

    # 3. PSV-06: Mathematical Consistency & Theory Scope
    r06 = run_psv06_mathematical_consistency(psir, trace_bundle, sources_by_id)
    rules.append(r06)

    # 4. PSV-07: Mathematical Diagnostics (only when PSIR is mathematically well-formed)
    if r06.status == PSVRuleStatus.PASSED:
        r07, diagnostics = run_psv07_mathematical_diagnostics(psir, timeout_ms=z3_timeout_ms)
    else:
        diagnostics = MathematicalDiagnostics()
        r07 = PSVRuleResult(
            rule_id="PSV-07",
            module="mathematical_diagnostics",
            severity=PSVSeverity.DIAGNOSTIC,
            status=PSVRuleStatus.NOT_APPLICABLE,
            evidence={"blocked_by": ["PSV-06"]},
        )
    rules.append(r07)

    # 5. PSV-08: Ambiguity & Assumptions
    r08, pending_assumps, unresolved_qs = run_psv08_ambiguity_and_assumptions(
        psir, trace_bundle, spans_by_id, diagnostics
    )
    rules.append(r08)

    # 6. PSV-09: Deterministic Back-Translation + Concrete Examples
    r09, explanation = run_psv09_deterministic_explanation(
        psir, trace_bundle, spans_by_id, diagnostics
    )
    rules.append(r09)

    # Compute deterministic pre-confirmation report hash
    spec_val = aggregate_spec_validation(rules)
    report_sha = compute_report_sha256_for_confirmation(
        corpus_sha256=corpus_sha,
        psir_sha256=psir_sha,
        rules_pre_confirmation=rules,
        diagnostics=diagnostics,
        pending_assumptions=pending_assumps,
        unresolved_questions=unresolved_qs,
    )

    # 7. PSV-10: Confirmation & 3-Hash Integrity
    r10, conf_status = run_psv10_confirmation_integrity(
        trace_bundle=trace_bundle,
        corpus_sha256=corpus_sha,
        psir_sha256=psir_sha,
        report_sha256=report_sha,
        spec_validation=spec_val,
        rules_pre_confirmation=rules,
        diagnostics=diagnostics,
        pending_assumptions=pending_assumps,
        unresolved_questions=unresolved_qs,
    )
    rules.append(r10)

    # 8. 3-Dimensional Fail-Closed PSVE Gate
    gate = evaluate_psve_gate(
        spec_validation=spec_val,
        diagnostics=diagnostics,
        user_confirmation=conf_status,
        rules=rules,
    )

    return PSVEReport(
        corpus_sha256=corpus_sha,
        psir_sha256=psir_sha,
        report_sha256=report_sha,
        rules=rules,
        diagnostics=diagnostics,
        pending_assumptions=pending_assumps,
        unresolved_questions=unresolved_qs,
        explanation=explanation,
        gate=gate,
    )


def confirm_psve_specification(
    *,
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    confirmed_by: str,
    confirmed_assumptions: list[str] | None = None,
    resolved_questions: list[dict[str, str]] | None = None,
    acknowledged_diagnostics: list[dict[str, str]] | None = None,
    manual_review_overrides: list[dict[str, str]] | None = None,
    z3_timeout_ms: int = 5000,
) -> tuple[dict[str, Any], dict[str, Any], PSVEReport]:
    """Attach a cryptographically bound 3-hash ConfirmationRecord and re-verify via PSVE."""
    psir_copy = copy.deepcopy(psir)
    trace_copy = copy.deepcopy(trace_bundle)

    # Normalize confirmation inputs (strip blank entries; fail-closed PSV-10 still verifies completeness)
    clean_assumptions = [str(a).strip() for a in (confirmed_assumptions or []) if str(a).strip()]
    clean_questions = [
        {"id": str(q["id"]).strip(), "answer": str(q["answer"]).strip()}
        for q in (resolved_questions or [])
        if str(q.get("id", "")).strip() and str(q.get("answer", "")).strip()
    ]
    clean_diagnostics = [
        {
            "diagnostic_code": str(d["diagnostic_code"]).strip(),
            "acknowledged_note": str(d["acknowledged_note"]).strip(),
        }
        for d in (acknowledged_diagnostics or [])
        if str(d.get("diagnostic_code", "")).strip() and str(d.get("acknowledged_note", "")).strip()
    ]
    clean_overrides = [
        {
            "rule_id": str(o["rule_id"]).strip(),
            "item_ref": str(o["item_ref"]).strip(),
            "reviewer_decision": str(o["reviewer_decision"]).strip(),
            "justification": str(o["justification"]).strip(),
        }
        for o in (manual_review_overrides or [])
        if str(o.get("rule_id", "")).strip()
        and str(o.get("item_ref", "")).strip()
        and str(o.get("reviewer_decision", "")).strip()
        and str(o.get("justification", "")).strip()
    ]

    # Mark explicitly confirmed assumptions & resolved questions on PSIR copy before computing final hash
    conf_assump_set = set(clean_assumptions)
    for a in psir_copy.get("assumptions", []):
        if a.get("id") in conf_assump_set:
            a["status"] = "confirmed"
    res_q_map = {q["id"]: q["answer"] for q in clean_questions}
    for q in psir_copy.get("open_questions", []):
        if q.get("id") in res_q_map:
            q["status"] = "resolved"
            q["answer"] = res_q_map[q["id"]]

    # Lock PSIR baseline (confirmation binds exact psir_sha256 after baseline update)
    psir_copy["baseline"] = {"status": "confirmed", "authority": confirmed_by}
    locked_pre_report = verify_problem_specification(
        psir=psir_copy,
        trace_bundle=trace_copy,
        z3_timeout_ms=z3_timeout_ms,
    )

    conf_rec = build_confirmation_record(
        corpus_sha256=locked_pre_report.corpus_sha256,
        psir_sha256=locked_pre_report.psir_sha256,
        report_sha256=locked_pre_report.report_sha256,
        confirmed_by=confirmed_by,
        confirmed_assumptions=clean_assumptions,
        resolved_questions=clean_questions,
        acknowledged_diagnostics=clean_diagnostics,
        manual_review_overrides=clean_overrides or None,
    )
    trace_copy["confirmation_record"] = conf_rec

    final_report = verify_problem_specification(
        psir=psir_copy,
        trace_bundle=trace_copy,
        z3_timeout_ms=z3_timeout_ms,
    )
    return psir_copy, trace_copy, final_report
