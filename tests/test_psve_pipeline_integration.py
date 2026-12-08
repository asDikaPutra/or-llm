"""PSVE Phase 7 — End-to-End Pipeline Integration Tests.

Verifies the complete verification-first architecture:
  Natural Language
    -> Pre-LLM Guardrails
    -> LLM Requirement Extractor + Bounded PSVE Repair (PSV-01..PSV-06)
    -> Deterministic PSVE Diagnostics (PSV-07 MUS/Unbounded) & Review Card (PSV-09)
    -> Explicit Human Confirmation & 3-Hash Lock (PSV-10 -> PSVEConfirmedHandoff)
    -> Zero-Data-Exposure Privacy Proxy (zero leak of entities, numbers, approver, raw prose)
    -> LLM MIR Generator + MMVE Formal Verification Gate (Z3)
    -> Deterministic Compiler + HiGHS Solver + Independent Solution Verification
    -> CLI (`mmve psve-verify`) & FastAPI (`/api/v1/psve/verify`, `/api/v1/psve/confirm`, `/api/v1/generate-and-solve`)
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from benchmarks.run_psve_adversarial_test import (
    REF_TEXT,
    _build_single_var_spec,
    _span,
    build_reference_psir_and_trace,
)
from mmve.api.app import create_app
from mmve.cli import main as cli_main
from mmve.engine import verify_candidate
from mmve.llm import (
    ModelGenerationEngine,
    PipelineOutcomeStatus,
    PrivacyConfig,
    ScriptedChatModel,
    run_llm_verification_pipeline,
)
from mmve.psve import (
    ConfirmationStatus,
    FeasibilityDiagStatus,
    PSVEGateAction,
    PSVEHandoffError,
    SpecValidationStatus,
    build_locked_source_corpus,
    verify_psve_handoff,
)
from mmve.solver import solve_verified_llm_result
from mmve.types import GateDecision


def _build_p14_infeasible_business() -> tuple[dict[str, Any], dict[str, Any]]:
    text_inf = (
        "Perusahaan wajib memproduksi minimal 150 unit produk A, tetapi kapasitas maksimum hanya 100 unit. "
        "Keuntungan Rp10000 per unit. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan."
    )
    return _build_single_var_spec(
        pid="p14_contradictory_source",
        text=text_inf,
        data={"products": ["A"], "profit": {"A": "10000"}, "min_req": "150", "max_cap": "100"},
        rules=[
            {
                "id": "R-NN",
                "rule": "nonneg",
                "statement": "qty >= 0",
                "source_ids": ["src_1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {
                        "op": "ge",
                        "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                        "right": {"op": "const", "value": "0"},
                    },
                },
            },
            {
                "id": "R-MIN",
                "rule": "min_prod",
                "statement": "A >= 150",
                "source_ids": ["src_1"],
                "predicate": {
                    "op": "ge",
                    "left": {"op": "decision", "field": "qty", "keys": ["A"]},
                    "right": {"op": "data", "pointer": "/data/min_req"},
                },
            },
            {
                "id": "R-MAX",
                "rule": "max_cap",
                "statement": "A <= 100",
                "source_ids": ["src_1"],
                "predicate": {
                    "op": "le",
                    "left": {"op": "decision", "field": "qty", "keys": ["A"]},
                    "right": {"op": "data", "pointer": "/data/max_cap"},
                },
            },
        ],
        spans=[
            _span(text_inf, "sp_min", "wajib memproduksi minimal 150 unit", "src_1"),
            _span(text_inf, "sp_max", "kapasitas maksimum hanya 100 unit.", "src_1"),
            _span(text_inf, "sp_prof", "Rp10000", "src_1"),
            _span(text_inf, "sp_dom", "boleh pecahan", "src_1"),
            _span(text_inf, "sp_nn", "tidak boleh negatif", "src_1"),
            _span(text_inf, "sp_obj", "Maksimalkan keuntungan.", "src_1"),
        ],
        dispositions=[
            {"item_id": "d_min", "item_kind": "number", "span_id": "sp_min", "raw_text": "150", "normalized_rational": "150", "status": "MAPPED", "target_pointers": ["/data/min_req"]},
            {"item_id": "d_max", "item_kind": "number", "span_id": "sp_max", "raw_text": "100", "normalized_rational": "100", "status": "MAPPED", "target_pointers": ["/data/max_cap"]},
            {"item_id": "d_prof", "item_kind": "number", "span_id": "sp_prof", "raw_text": "10000", "normalized_rational": "10000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
        ],
        derivations=[],
        req_links=[
            {"requirement_id": "R-NN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]},
            {"requirement_id": "R-MIN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_min"]},
            {"requirement_id": "R-MAX", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_max"]},
        ],
        obj_span_ids=["sp_obj"],
        field_link={
            "field_id": "qty",
            "domain_origin": "explicit_requirement",
            "nonnegativity_origin": "explicit_requirement",
            "source_span_ids": ["sp_dom", "sp_nn"],
        },
    )


def _build_p20_unsupported_nonlinear() -> tuple[dict[str, Any], dict[str, Any]]:
    p20_psir, p20_tr = build_reference_psir_and_trace()
    p20_psir["requirements"].append(
        {
            "id": "R-NONLIN",
            "rule": "bilinear_interaction",
            "statement": "A * B <= 500.",
            "source_ids": ["src_ref"],
            "predicate": {
                "op": "le",
                "left": {
                    "op": "mul",
                    "left": {"op": "decision", "field": "qty", "keys": ["A"]},
                    "right": {"op": "decision", "field": "qty", "keys": ["B"]},
                },
                "right": {"op": "const", "value": "500"},
            },
        }
    )
    p20_tr["requirement_links"].append(
        {"requirement_id": "R-NONLIN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_mach_cap"]}
    )
    return p20_psir, p20_tr


class _WireSniffingPrivacyMIRModel(BaseChatModel):
    """Test double that records EVERY outbound prompt and synthesizes a valid anonymized MIR."""

    outbound_prompts: list[str] = []

    @property
    def _llm_type(self) -> str:
        return "wire-sniffing-privacy-mir-model"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        full_wire = "\n".join(str(m.content) for m in messages)
        self.outbound_prompts.append(full_wire)

        # Extract the anonymized PSIR JSON from the prompt (mirroring what a cloud LLM sees)
        m = re.search(r"Confirmed PSIR 0\.1\.0:\n(\{.*?\})\n\nRelevant verified", full_wire, re.DOTALL)
        assert m is not None, "Expected Confirmed PSIR JSON in outbound prompt"
        anon_psir = json.loads(m.group(1))
        data = anon_psir["data"]
        prods = data["products"]
        profit = data["profit"]
        mach_hr = data["machine_hr"]
        lab_hr = data["labor_hr"]
        mach_cap = data["machine_cap"]
        lab_cap = data["labor_cap"]

        mir = {
            "mir_version": "0.1.0",
            "model_id": "anon_prod_lp",
            "base_units": ["unit", "hr", "IDR"],
            "sets": [{"id": "products", "members": list(prods)}],
            "parameters": [
                {
                    "id": "profit",
                    "for_each": [{"set": "products", "as": ["p"]}],
                    "unit": {"IDR": 1, "unit": -1},
                    "values": [{"key": [p], "value": profit[p]} for p in prods],
                },
                {
                    "id": "machine_hr",
                    "for_each": [{"set": "products", "as": ["p"]}],
                    "unit": {"hr": 1, "unit": -1},
                    "values": [{"key": [p], "value": mach_hr[p]} for p in prods],
                },
                {
                    "id": "labor_hr",
                    "for_each": [{"set": "products", "as": ["p"]}],
                    "unit": {"hr": 1, "unit": -1},
                    "values": [{"key": [p], "value": lab_hr[p]} for p in prods],
                },
                {
                    "id": "machine_cap",
                    "for_each": [],
                    "unit": {"hr": 1},
                    "values": [{"key": [], "value": mach_cap}],
                },
                {
                    "id": "labor_cap",
                    "for_each": [],
                    "unit": {"hr": 1},
                    "values": [{"key": [], "value": lab_cap}],
                },
            ],
            "variables": [
                {
                    "id": "x",
                    "for_each": [{"set": "products", "as": ["p"]}],
                    "unit": {"unit": 1},
                    "domain": "real",
                    "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
                }
            ],
            "constraints": [
                {
                    "id": "machine_cap_limit",
                    "for_each": [],
                    "relation": "le",
                    "left": {
                        "op": "sum",
                        "over": {"set": "products", "as": ["p"]},
                        "body": {
                            "op": "mul",
                            "left": {"op": "parameter", "id": "machine_hr", "indices": [{"index": "p"}]},
                            "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                        },
                    },
                    "right": {"op": "parameter", "id": "machine_cap", "indices": []},
                },
                {
                    "id": "labor_cap_limit",
                    "for_each": [],
                    "relation": "le",
                    "left": {
                        "op": "sum",
                        "over": {"set": "products", "as": ["p"]},
                        "body": {
                            "op": "mul",
                            "left": {"op": "parameter", "id": "labor_hr", "indices": [{"index": "p"}]},
                            "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                        },
                    },
                    "right": {"op": "parameter", "id": "labor_cap", "indices": []},
                },
            ],
            "objective": {
                "id": "obj_profit",
                "sense": "max",
                "expression": {
                    "op": "sum",
                    "over": {"set": "products", "as": ["p"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "profit", "indices": [{"index": "p"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                    },
                },
            },
        }
        bundle = {
            "mir": mir,
            "decision_mapping": [{"field": "qty", "variable": "x", "mode": "direct"}],
            "objective_regime": "deterministic",
            "objective_unit_scale": "1",
            "rationale": "Exact linear model over anonymized placeholders.",
        }
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=json.dumps(bundle)))])


def _make_p14_infeasible_mir_bundle() -> dict[str, Any]:
    """MIR matching P14 infeasible business spec (A >= 150 and A <= 100, A >= 0, max 10000*A)."""
    mir = {
        "mir_version": "0.1.0",
        "model_id": "p14_infeasible_lp",
        "base_units": ["unit", "IDR"],
        "sets": [{"id": "products", "members": ["A"]}],
        "parameters": [
            {
                "id": "profit",
                "for_each": [{"set": "products", "as": ["p"]}],
                "unit": {"IDR": 1, "unit": -1},
                "values": [{"key": ["A"], "value": "10000"}],
            },
            {"id": "min_req", "for_each": [], "unit": {"unit": 1}, "values": [{"key": [], "value": "150"}]},
            {"id": "max_cap", "for_each": [], "unit": {"unit": 1}, "values": [{"key": [], "value": "100"}]},
        ],
        "variables": [
            {
                "id": "x",
                "for_each": [{"set": "products", "as": ["p"]}],
                "unit": {"unit": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            }
        ],
        "constraints": [
            {
                "id": "min_demand",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
                "right": {"op": "parameter", "id": "min_req", "indices": []},
            },
            {
                "id": "max_capacity",
                "for_each": [],
                "relation": "le",
                "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
                "right": {"op": "parameter", "id": "max_cap", "indices": []},
            },
        ],
        "objective": {
            "id": "obj_profit",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "products", "as": ["p"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "profit", "indices": [{"index": "p"}]},
                    "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                },
            },
        },
    }
    return {
        "mir": mir,
        "decision_mapping": [{"field": "qty", "variable": "x", "mode": "direct"}],
        "objective_regime": "deterministic",
        "objective_unit_scale": "1",
        "rationale": "Faithful MIR of P14 contradictory user requirements.",
    }


def test_psve_phase7_e2e_extraction_repair_confirm_privacy_mmve_highs_exact() -> None:
    """Full Phase 7 loop: NL -> PSVE repair (PSV-04) -> 3-Hash Lock -> Privacy Proxy -> MMVE -> HiGHS."""
    clean_psir, clean_trace = build_reference_psir_and_trace()
    # Add a confidential source document name to verify Privacy Proxy protects it too
    clean_psir["sources"][0]["document"] = "Rahasia_Rencana_Produksi_Q4.docx"

    # Attempt 1: inverted operator on R-MACH (`ge` instead of `le` despite verbatim quote "maksimal 100 jam")
    # AND omit char_start/char_end on spans to test deterministic missing-offset resolver!
    faulty_psir = copy.deepcopy(clean_psir)
    faulty_trace = copy.deepcopy(clean_trace)
    for req in faulty_psir["requirements"]:
        if req["id"] == "R-MACH":
            req["predicate"]["op"] = "ge"
    for sp in faulty_trace["spans"]:
        sp.pop("char_start", None)
        sp.pop("char_end", None)

    repaired_trace = copy.deepcopy(clean_trace)
    for sp in repaired_trace["spans"]:
        sp.pop("char_start", None)
        sp.pop("char_end", None)

    extractor_llm = ScriptedChatModel(
        responses=[
            json.dumps({"psir": faulty_psir, "trace_bundle": faulty_trace}),
            json.dumps({"psir": clean_psir, "trace_bundle": repaired_trace}),
        ]
    )
    extractor_engine = ModelGenerationEngine(extractor_llm)

    # 1. Extract + bounded PSVE repair
    locked_sources = build_locked_source_corpus(REF_TEXT, source_id="src_ref", language="id")
    extraction = extractor_engine.extract_verified_requirements(
        REF_TEXT,
        sources=locked_sources,
        max_repairs=2,
    )
    assert extraction.attempts_used == 2
    assert extraction.history[0].gate_action == PSVEGateAction.REPAIR_EXTRACTOR.value
    assert "PSV-04" in extraction.history[0].failed_rules
    assert extraction.history[1].specification_validation == SpecValidationStatus.PASSED.value
    assert extraction.gate_action == PSVEGateAction.CLARIFY_OR_CONFIRM.value
    assert extraction.ready_for_human_confirmation is True
    assert extraction.psir is not None and extraction.trace_bundle is not None
    assert extraction.psir["baseline"]["status"] == "draft"
    assert extraction.psve_report.explanation.rendered_spec_markdown

    # 2. Human reviews PSV-09 card and confirms with 3-hash cryptographic lock
    handoff, conf_report = ModelGenerationEngine.confirm_and_lock_psve_specification(
        extraction.psir,
        extraction.trace_bundle,
        confirmed_by="Ibu_Sari_VP_Ops_Rahasia",
    )
    assert handoff is not None
    assert conf_report.gate.can_proceed_to_mmve is True
    assert conf_report.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE
    assert conf_report.gate.user_confirmation == ConfirmationStatus.CONFIRMED

    # 3. Privacy Proxy + MMVE LangGraph + HiGHS + Solution Verifier (strict PSVE handoff required!)
    mir_llm = _WireSniffingPrivacyMIRModel(outbound_prompts=[])
    solve_engine = ModelGenerationEngine(
        mir_llm,
        privacy_config=PrivacyConfig(enabled=True, redact_declarative_prose=True, enforce_egress_leak_check=True),
        require_psve_handoff=True,
    )
    gen_res, e2e = solve_engine.generate_verify_and_solve(
        handoff.psir,
        psve_handoff=handoff,
    )

    assert gen_res.status == PipelineOutcomeStatus.VERIFIED
    assert gen_res.winning_result is not None
    assert gen_res.winning_result.psve_verified is True
    assert gen_res.winning_result.psve_evidence_level == "psve_verified_and_confirmed"
    assert gen_res.winning_result.psve_confirmation_sha256 == handoff.confirmation_record_sha256
    assert gen_res.winning_result.privacy_mode_used is True

    # Zero-Data-Exposure wire audit: no real numbers, approver identity, doc title, or raw user prose on wire!
    assert len(mir_llm.outbound_prompts) == 1
    wire = mir_llm.outbound_prompts[0]
    for secret in ("40000", "30000", "Ibu_Sari_VP_Ops_Rahasia", "Rahasia_Rencana_Produksi_Q4.docx", "Kapasitas mesin maksimal 100 jam"):
        assert secret not in wire, f"Confidential secret leaked onto outbound LLM wire: {secret}"
    assert "confirmation_record" not in wire

    # End-to-end exact HiGHS + Solution Verifier check: A=40, B=20, obj=2200000
    assert e2e is not None
    assert e2e.blocked_by_gate is False
    assert e2e.gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED.value
    assert e2e.solution_verification is not None
    assert e2e.solution_verification.status.value == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
    assert abs(float(e2e.solver_result.objective_value) - 2200000.0) < 1e-6


def test_psve_phase7_infeasible_p14_never_falsely_repaired_and_flows_to_mmve_and_highs() -> None:
    """P14 infeasible business spec: never falsely triggers REPAIR_EXTRACTOR; flows to MMVE+HiGHS after ack."""
    p14_psir, p14_trace = _build_p14_infeasible_business()
    src_text = p14_trace["sources"][0]["text"]
    locked_sources = copy.deepcopy(p14_trace["sources"])

    # Even with max_repairs=3, extractor must stop on attempt 1 (no false repair!)
    extractor_llm = ScriptedChatModel(
        responses=[json.dumps({"psir": p14_psir, "trace_bundle": p14_trace})]
    )
    engine = ModelGenerationEngine(extractor_llm)
    ext = engine.extract_verified_requirements(src_text, sources=locked_sources, max_repairs=3)

    assert ext.attempts_used == 1
    assert ext.specification_validation == SpecValidationStatus.PASSED.value
    assert ext.gate_action == PSVEGateAction.ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM.value
    assert ext.ready_for_human_confirmation is True
    assert ext.psve_report.diagnostics.feasibility == FeasibilityDiagStatus.INFEASIBLE
    assert ext.psve_report.diagnostics.conflict_mus == ["R-MAX", "R-MIN"]
    assert ext.psve_report.diagnostics.mus_minimality_verified is True

    # Confirming WITHOUT diagnostic acknowledgment MUST fail-closed (handoff is None!)
    handoff_denied, rep_denied = ModelGenerationEngine.confirm_and_lock_psve_specification(
        ext.psir,
        ext.trace_bundle,
        confirmed_by="planner_budi",
    )
    assert handoff_denied is None
    assert rep_denied.gate.can_proceed_to_mmve is False
    assert rep_denied.gate.user_confirmation == ConfirmationStatus.PENDING

    # Confirming WITH explicit MUS acknowledgment emits locked handoff
    handoff, rep_ok = ModelGenerationEngine.confirm_and_lock_psve_specification(
        ext.psir,
        ext.trace_bundle,
        confirmed_by="planner_budi",
        acknowledged_diagnostics=[
            {"diagnostic_code": "INFEASIBLE", "acknowledged_note": "Konflik target 150 vs kapasitas 100 sudah dipahami."}
        ],
    )
    assert handoff is not None
    assert handoff.diagnostics_acknowledged is True
    assert rep_ok.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE

    # Pass locked infeasible handoff through MMVE + HiGHS + Solution Verifier
    mir_llm = ScriptedChatModel(responses=[json.dumps(_make_p14_infeasible_mir_bundle())])
    strict_engine = ModelGenerationEngine(mir_llm, require_psve_handoff=True)
    gen_res, e2e = strict_engine.generate_verify_and_solve(handoff.psir, psve_handoff=handoff)

    assert gen_res.status == PipelineOutcomeStatus.VERIFIED
    assert e2e is not None
    assert e2e.blocked_by_gate is False
    assert e2e.verification_report.vacuity.feasible_region_empty is True
    assert e2e.solver_result.status.value == "INFEASIBLE"
    assert e2e.solution_verification.status.value == "VERIFIED_INFEASIBLE_REPORTED"


def test_psve_phase7_unsupported_p20_halted_immediately_no_repair_no_mmve() -> None:
    """P20 nonlinear/unsupported requirement halts on Attempt 1 (BLOCK_UNSUPPORTED) with 0 repairs."""
    p20_psir, p20_tr = _build_p20_unsupported_nonlinear()
    src_text = p20_tr["sources"][0]["text"]
    locked_sources = copy.deepcopy(p20_tr["sources"])

    # Provide a valid LP as the requirement text so pre-LLM keyword guardrail passes and PSVE handles P20
    extractor_llm = ScriptedChatModel(
        responses=[json.dumps({"psir": p20_psir, "trace_bundle": p20_tr})]
    )
    engine = ModelGenerationEngine(extractor_llm)
    ext = engine.extract_verified_requirements(
        src_text,
        sources=locked_sources,
        max_repairs=3,
    )

    assert ext.attempts_used == 1
    assert ext.blocked_unsupported is True
    assert ext.ready_for_human_confirmation is False
    assert ext.gate_action == PSVEGateAction.BLOCK_UNSUPPORTED.value
    assert ext.specification_validation == SpecValidationStatus.UNSUPPORTED.value

    # Attempting to force confirmation MUST fail-closed
    handoff, rep = ModelGenerationEngine.confirm_and_lock_psve_specification(
        ext.psir,
        ext.trace_bundle,
        confirmed_by="attacker_ops",
    )
    assert handoff is None
    assert rep.gate.can_proceed_to_mmve is False
    assert rep.gate.gate_action == PSVEGateAction.BLOCK_UNSUPPORTED


def test_psve_phase7_anti_self_confirmation_and_anti_source_tampering() -> None:
    """Malicious LLM trying to self-confirm and rewrite sources[].text to justify fake quotes is caught by PSV-01."""
    psir, trace = build_reference_psir_and_trace()
    malicious_psir = copy.deepcopy(psir)
    malicious_psir["baseline"] = {"status": "confirmed", "authority": "llm_self_confirm"}
    malicious_psir["data"]["machine_cap"] = "999"

    malicious_trace = copy.deepcopy(trace)
    # LLM tries to rewrite locked source text to smuggle a fake quote "999"
    malicious_trace["sources"][0]["text"] = REF_TEXT.replace("100", "999")
    malicious_trace["confirmation_record"] = {
        "source_sha256": "0" * 64,
        "psir_sha256": "0" * 64,
        "verification_report_sha256": "0" * 64,
        "confirmed_by": "llm_forged",
        "confirmed_at": "2026-12-08T00:00:00Z",
        "confirmed_assumptions": [],
        "resolved_questions": [],
        "acknowledged_diagnostics": [],
    }
    for sp in malicious_trace["spans"]:
        if "100" in sp["exact_quote"]:
            sp["exact_quote"] = sp["exact_quote"].replace("100", "999")

    extractor_llm = ScriptedChatModel(
        responses=[json.dumps({"psir": malicious_psir, "trace_bundle": malicious_trace})]
    )
    engine = ModelGenerationEngine(extractor_llm)
    locked_sources = build_locked_source_corpus(REF_TEXT, source_id="src_ref", language="id")
    ext = engine.extract_verified_requirements(REF_TEXT, sources=locked_sources, max_repairs=0)

    # Anti-self-confirmation & anti-source-tampering strictly enforced!
    assert ext.psir is not None and ext.psir["baseline"]["status"] == "draft"
    assert ext.trace_bundle is not None and "confirmation_record" not in ext.trace_bundle
    assert ext.trace_bundle["sources"][0]["text"] == REF_TEXT
    assert ext.specification_validation == SpecValidationStatus.FAILED.value
    assert ext.gate_action == PSVEGateAction.REPAIR_EXTRACTOR.value
    assert "PSV-01" in ext.history[0].failed_rules


def test_psve_phase7_fail_closed_handoff_tampering_across_all_boundaries() -> None:
    """Missing or tampered PSVE handoff is blocked fail-closed at MMVE, LangGraph, Engine, and Solver."""
    psir, trace = build_reference_psir_and_trace()
    handoff, _ = ModelGenerationEngine.confirm_and_lock_psve_specification(
        psir, trace, confirmed_by="ops_lead"
    )
    assert handoff is not None

    # 1. Missing handoff when require_psve_handoff=True -> blocked with 0 LLM calls!
    unused_llm = ScriptedChatModel(responses=[])
    strict_engine = ModelGenerationEngine(unused_llm, require_psve_handoff=True)
    gen_missing = strict_engine.generate_verified_model(handoff.psir, psve_handoff=None)
    assert gen_missing.status == PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW
    assert "PSVEConfirmedHandoff is required" in gen_missing.summary
    assert len(gen_missing.all_candidate_results) == 1
    assert gen_missing.all_candidate_results[0].attempts_used == 0

    # 2. Post-confirmation PSIR tamper (machine_cap 100 -> 120) caught at EVERY layer
    tampered_psir = copy.deepcopy(handoff.psir)
    tampered_psir["data"]["machine_cap"] = "120"

    # (a) verify_psve_handoff
    with pytest.raises(PSVEHandoffError):
        verify_psve_handoff(handoff, psir=tampered_psir, reverify=True)

    # (b) LangGraph run_llm_verification_pipeline -> 0 LLM calls!
    pipe_res = run_llm_verification_pipeline(
        unused_llm,
        tampered_psir,
        psve_handoff=handoff,
        require_psve_handoff=True,
    )
    assert pipe_res.status == PipelineOutcomeStatus.NEEDS_CLARIFICATION
    assert pipe_res.attempts_used == 0
    assert "PSVE_CALLER_PSIR_MISMATCH" in pipe_res.human_review_reason

    # (c) Direct verify_candidate -> PRE-02 FAILED -> Gate FAILED
    mir_bundle = json.loads(
        _WireSniffingPrivacyMIRModel(outbound_prompts=[])._generate(
            [AIMessage(content=f"Confirmed PSIR 0.1.0:\n{json.dumps(handoff.psir)}\n\nRelevant verified")]
        ).generations[0].message.content
    )
    rep = verify_candidate(
        psir=tampered_psir,
        mir=mir_bundle["mir"],
        decision_mapping=mir_bundle["decision_mapping"],
        psve_handoff=handoff,
        require_psve_handoff=True,
    )
    assert rep.gate.decision == GateDecision.FAILED
    pre02 = next(r for r in rep.rules if r.rule_id == "PRE-02")
    assert pre02.status.value == "FAILED"
    assert pre02.evidence["psve_handoff"]["error_code"] == "PSVE_CALLER_PSIR_MISMATCH"

    # (d) Solver boundary: even if given a verified PipelineResult, tampering handoff blocks HiGHS!
    good_llm = ScriptedChatModel(responses=[json.dumps(mir_bundle)])
    good_pipe = run_llm_verification_pipeline(
        good_llm,
        handoff.psir,
        psve_handoff=handoff,
        require_psve_handoff=True,
    )
    assert good_pipe.status == PipelineOutcomeStatus.VERIFIED

    # Tamper embedded handoff confirmation_record before solver invocation
    tampered_handoff = handoff.model_copy(deep=True)
    tampered_handoff.trace_bundle["confirmation_record"]["confirmed_by"] = "forged_user"
    with pytest.raises(PSVEHandoffError):
        solve_verified_llm_result(
            pipeline_result=good_pipe,
            confirmed_psir=handoff.psir,
            psve_handoff=tampered_handoff,
            require_psve_handoff=True,
        )


def test_psve_phase7_cli_and_fastapi_endpoints(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Verify CLI `mmve psve-verify` and FastAPI `/api/v1/psve/verify`, `/api/v1/psve/confirm`, and handoff."""
    psir, trace = build_reference_psir_and_trace()
    psir_path = tmp_path / "draft_psir.json"
    trace_path = tmp_path / "draft_trace.json"
    psir_path.write_text(json.dumps(psir), encoding="utf-8")
    trace_path.write_text(json.dumps(trace), encoding="utf-8")

    # 1. CLI on unconfirmed draft -> exit code 2 (fail-closed)
    rc_draft = cli_main(["psve-verify", "--psir", str(psir_path), "--trace", str(trace_path), "--json"])
    out_draft = json.loads(capsys.readouterr().out)
    assert rc_draft == 2
    assert out_draft["gate"]["specification_validation"] == "PASSED"
    assert out_draft["gate"]["can_proceed_to_mmve"] is False

    # 2. FastAPI `/api/v1/psve/verify` and `/api/v1/psve/confirm`
    handoff_mir_bundle = json.loads(
        _WireSniffingPrivacyMIRModel(outbound_prompts=[])._generate(
            [AIMessage(content=f"Confirmed PSIR 0.1.0:\n{json.dumps(psir)}\n\nRelevant verified")]
        ).generations[0].message.content
    )
    ext_psir = json.loads(json.dumps(psir).replace('"src_ref"', '"src_user"'))
    ext_trace = json.loads(json.dumps(trace).replace('"src_ref"', '"src_user"'))
    scripted_queue = [
        json.dumps({"psir": ext_psir, "trace_bundle": ext_trace}),
        json.dumps(handoff_mir_bundle),
    ]
    app = create_app(
        chat_model_resolver=lambda _prov, _name: ScriptedChatModel(
            responses=[scripted_queue.pop(0)] if scripted_queue else [json.dumps(handoff_mir_bundle)]
        ),
        database_url=f"sqlite:///{tmp_path / 'psve_api.db'}",
    )
    client = TestClient(app)

    r_ext = client.post(
        "/api/v1/psve/extract",
        json={"user_requirements": REF_TEXT, "provider": "mock", "max_repairs": 0},
    )
    assert r_ext.status_code == 200
    assert r_ext.json()["specification_validation"] == "PASSED"
    assert r_ext.json()["gate_action"] == "CLARIFY_OR_CONFIRM"

    r_ver = client.post("/api/v1/psve/verify", json={"psir": psir, "trace_bundle": trace})
    assert r_ver.status_code == 200
    assert r_ver.json()["gate"]["gate_action"] == "CLARIFY_OR_CONFIRM"

    r_conf = client.post(
        "/api/v1/psve/confirm",
        json={"draft_psir": psir, "trace_bundle": trace, "confirmed_by": "api_approver_siti"},
    )
    assert r_conf.status_code == 200
    conf_data = r_conf.json()
    assert conf_data["can_proceed_to_mmve"] is True
    assert conf_data["gate_action"] == "ALLOW_TO_MMVE"
    assert conf_data["handoff"] is not None

    # 3. CLI on confirmed spec -> exit code 0
    conf_psir_path = tmp_path / "confirmed_psir.json"
    conf_trace_path = tmp_path / "confirmed_trace.json"
    conf_psir_path.write_text(json.dumps(conf_data["handoff"]["psir"]), encoding="utf-8")
    conf_trace_path.write_text(json.dumps(conf_data["handoff"]["trace_bundle"]), encoding="utf-8")
    rc_conf = cli_main(["psve-verify", "--psir", str(conf_psir_path), "--trace", str(conf_trace_path), "--json"])
    out_conf = json.loads(capsys.readouterr().out)
    assert rc_conf == 0
    assert out_conf["gate"]["can_proceed_to_mmve"] is True

    # 4. FastAPI `/api/v1/generate-and-solve` with `require_psve_handoff=True`
    r_blocked = client.post(
        "/api/v1/generate-and-solve",
        json={
            "confirmed_psir": conf_data["handoff"]["psir"],
            "provider": "mock",
            "require_psve_handoff": True,
        },
    )
    assert r_blocked.status_code == 200
    assert r_blocked.json()["generation"]["status"] == "NEEDS_HUMAN_REVIEW"
    assert r_blocked.json()["solve"] is None

    r_ok = client.post(
        "/api/v1/generate-and-solve",
        json={
            "confirmed_psir": conf_data["handoff"]["psir"],
            "psve_handoff": conf_data["handoff"],
            "require_psve_handoff": True,
            "provider": "mock",
        },
    )
    assert r_ok.status_code == 200
    ok_data = r_ok.json()
    assert ok_data["generation"]["status"] == "VERIFIED"
    assert ok_data["generation"]["winning_result"]["psve_verified"] is True
    assert ok_data["solve"]["blocked_by_gate"] is False
    assert ok_data["solve"]["solution_verification"]["status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
    assert abs(float(ok_data["solve"]["solver_result"]["objective_value"]) - 2200000.0) < 1e-6
