"""Automated regression tests for PSVE Phase 5 (src/mmve/psve) and Phase 6 Adversarial Suite (P01–P20)."""

from __future__ import annotations

import copy

import pytest

from benchmarks.run_psve_adversarial_test import (
    build_reference_psir_and_trace,
    run_psve_adversarial_suite,
)
from mmve.psve import (
    BoundednessDiagStatus,
    ConfirmationStatus,
    FeasibilityDiagStatus,
    PSVEGateAction,
    PSVRuleStatus,
    SpecValidationStatus,
    confirm_psve_specification,
    verify_problem_specification,
)


@pytest.fixture(scope="module")
def psve_p01_p20_report() -> dict:
    return run_psve_adversarial_suite()


def test_psve_phase6_all_20_adversarial_cases_pass(psve_p01_p20_report: dict) -> None:
    s = psve_p01_p20_report["summary"]
    assert s["total_cases"] == 20
    assert s["passed_cases"] == 20
    assert s["failed_cases"] == 0
    assert s["false_acceptances"] == 0
    assert s["false_rejections"] == 0
    assert s["gate_bypass_count"] == 0
    assert s["all_passed"] is True


def test_psve_mus_deletion_minimization_strips_redundant_rules() -> None:
    """PSV-07 deletion-based minimization must strip redundant rules from raw UNSAT core."""
    psir, tr = build_reference_psir_and_trace()
    # Add contradictory pair A >= 150 and A <= 100 plus redundant A <= 500
    psir["data"]["min_a"] = "150"
    psir["data"]["max_a"] = "100"
    psir["data"]["red_a"] = "500"
    psir["requirements"].extend(
        [
            {"id": "R-MIN-A", "rule": "min_a", "statement": "A >= 150", "source_ids": ["src_ref"], "predicate": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/min_a"}}},
            {"id": "R-MAX-A", "rule": "max_a", "statement": "A <= 100", "source_ids": ["src_ref"], "predicate": {"op": "le", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/max_a"}}},
            {"id": "R-RED-A", "rule": "red_a", "statement": "A <= 500", "source_ids": ["src_ref"], "predicate": {"op": "le", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/red_a"}}},
        ]
    )
    rep = verify_problem_specification(psir=psir, trace_bundle=tr)
    assert rep.diagnostics.feasibility == FeasibilityDiagStatus.INFEASIBLE
    assert rep.diagnostics.boundedness == BoundednessDiagStatus.NOT_APPLICABLE
    assert rep.diagnostics.mus_minimality_verified is True
    assert "R-RED-A" not in rep.diagnostics.conflict_mus
    assert "R-MIN-A" in rep.diagnostics.conflict_mus
    # MUS has exact size 2 (either R-MIN-A + R-MAX-A or R-MIN-A + R-MACH/R-LAB)
    assert len(rep.diagnostics.conflict_mus) == 2


def test_psve_implied_finite_bounds_no_false_ambiguity() -> None:
    """Missing explicit upper bounds must NOT trigger false ambiguity when capacity constraints imply finite bounds."""
    psir, tr = build_reference_psir_and_trace()
    rep = verify_problem_specification(psir=psir, trace_bundle=tr)
    assert rep.gate.specification_validation == SpecValidationStatus.PASSED
    assert rep.unresolved_questions == []
    assert rep.diagnostics.implied_finite_bounds["qty[A]"]["upper_finite"] is True
    assert rep.diagnostics.implied_finite_bounds["qty[B]"]["upper_finite"] is True


def test_psve_complex_negation_yields_honest_inconclusive_and_manual_audit_flow() -> None:
    """Double negation outside deterministic grammar MUST return INCONCLUSIVE, never forced PASSED."""
    from benchmarks.run_psve_adversarial_test import _make_source, _span, _build_single_var_spec

    text = "Produk A memberi keuntungan Rp10000 per unit. Produksi tidak boleh tidak kurang dari 10 unit, kapasitas maksimal 100 unit. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan."
    psir, tr = _build_single_var_spec(
        pid="test_double_neg",
        text=text,
        data={"products": ["A"], "profit": {"A": "10000"}, "min_u": "10", "cap": "100"},
        rules=[
            {"id": "R-NN", "rule": "nn", "statement": "qty >= 0", "source_ids": ["src_1"], "predicate": {"op": "forall", "for_each": [{"var": "p", "in": "/data/products"}], "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}}}},
            {"id": "R-DBL", "rule": "dbl", "statement": "A >= 10", "source_ids": ["src_1"], "predicate": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/min_u"}}},
            {"id": "R-CAP", "rule": "cap", "statement": "A <= 100", "source_ids": ["src_1"], "predicate": {"op": "le", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/cap"}}},
        ],
        spans=[
            _span(text, "sp_prof", "Rp10000", "src_1"),
            _span(text, "sp_dbl", "tidak boleh tidak kurang dari 10 unit", "src_1"),
            _span(text, "sp_cap", "kapasitas maksimal 100 unit.", "src_1"),
            _span(text, "sp_dom", "boleh pecahan", "src_1"),
            _span(text, "sp_nn", "tidak boleh negatif", "src_1"),
            _span(text, "sp_obj", "Maksimalkan keuntungan.", "src_1"),
        ],
        dispositions=[
            {"item_id": "d_prof", "item_kind": "number", "span_id": "sp_prof", "raw_text": "10000", "normalized_rational": "10000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
            {"item_id": "d_min", "item_kind": "number", "span_id": "sp_dbl", "raw_text": "10", "normalized_rational": "10", "status": "MAPPED", "target_pointers": ["/data/min_u"]},
            {"item_id": "d_cap", "item_kind": "number", "span_id": "sp_cap", "raw_text": "100", "normalized_rational": "100", "status": "MAPPED", "target_pointers": ["/data/cap"]},
        ],
        derivations=[],
        req_links=[
            {"requirement_id": "R-NN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]},
            {"requirement_id": "R-DBL", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_dbl"]},
            {"requirement_id": "R-CAP", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_cap"]},
        ],
        obj_span_ids=["sp_obj"],
        field_link={"field_id": "qty", "domain_origin": "explicit_requirement", "nonnegativity_origin": "explicit_requirement", "source_span_ids": ["sp_dom", "sp_nn"]},
    )

    rep = verify_problem_specification(psir=psir, trace_bundle=tr)
    by_id = {r.rule_id: r for r in rep.rules}
    assert by_id["PSV-04"].status == PSVRuleStatus.INCONCLUSIVE
    assert rep.gate.specification_validation == SpecValidationStatus.INCONCLUSIVE
    assert rep.gate.gate_action == PSVEGateAction.MANUAL_REVIEW_REQUIRED
    assert rep.gate.can_proceed_to_mmve is False

    # With explicit manual_review_overrides, user can approve with full audit trail
    _, _, rep_rev = confirm_psve_specification(
        psir=psir,
        trace_bundle=tr,
        confirmed_by="domain_expert",
        manual_review_overrides=[
            {
                "rule_id": "PSV-04",
                "item_ref": "R-DBL",
                "reviewer_decision": "accepted_after_review",
                "justification": "Confirmed Indonesian phrasing intends A >= 10.",
            }
        ],
    )
    assert rep_rev.gate.user_confirmation == ConfirmationStatus.CONFIRMED
    assert rep_rev.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE_WITH_MANUAL_AUDIT
    assert rep_rev.gate.evidence_level == "human_reviewed_partial"
    assert rep_rev.gate.can_proceed_to_mmve is True


def test_psve_deterministic_back_translation_reproducible() -> None:
    """PSV-09 explanation card must be 100% deterministic without LLM calls."""
    psir, tr = build_reference_psir_and_trace()
    r1 = verify_problem_specification(psir=copy.deepcopy(psir), trace_bundle=copy.deepcopy(tr))
    r2 = verify_problem_specification(psir=copy.deepcopy(psir), trace_bundle=copy.deepcopy(tr))
    assert r1.explanation is not None and r2.explanation is not None
    assert r1.explanation.explanation_sha256 == r2.explanation.explanation_sha256
    assert r1.report_sha256 == r2.report_sha256
    assert "R-MACH" in r1.explanation.rendered_spec_markdown
    assert any(ex["kind"] == "feasible_example" for ex in r1.explanation.concrete_examples)
