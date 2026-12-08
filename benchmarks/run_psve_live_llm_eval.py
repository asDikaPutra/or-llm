"""PSVE Phase 8 — Live End-to-End LLM Evaluation (PE01–PE06) via Google AI Studio.

Evaluates the FULL verification-first stack against a live LLM (default: gemini-3.5-flash-lite):
  Natural Language
    -> Pre-LLM Guardrails
    -> Live LLM Requirement Extractor + Bounded PSVE Repair (PSV-01..PSV-06)
    -> Deterministic PSVE Diagnostics (PSV-07 MUS/Unbounded) & Ambiguity Analysis (PSV-08)
    -> 3-Hash Human Confirmation Lock (PSV-10 -> PSVEConfirmedHandoff)
    -> Zero-Data-Exposure Privacy Proxy + Wire-Tap Leak Audit
    -> Live LLM MIR Generator + MMVE Z3 Formal Gate
    -> Deterministic Compiler + HiGHS Solver + Independent Solution Verifier

Scenarios:
  PE01: Cold-start Indonesian 2-product LP (full NL -> PSVE -> Privacy -> MMVE -> HiGHS; Obj = 2200000)
  PE02: Contextual irrelevant number ("tahun 1998") + exact unit conversion ("500 gram -> 1/2 kg")
        (full NL -> PSVE -> Privacy -> MMVE -> HiGHS; Obj = 400000)
  PE03: Genuine business contradiction (x >= 150 and x <= 100) -> PSVE PASSED + INFEASIBLE (MUS)
        + explicit ack -> MMVE vacuous formal proof -> HiGHS INFEASIBLE
  PE04: Ambiguous variable domain (continuous vs integer omitted) -> PSVE blocks auto-pass & flags clarification
  PE05: Live-extracted draft omission & semantic-inversion stress audit (FAR = 0% check on real LLM output)
  PE06: Out-of-scope nonlinear requirement (A * B <= 500) -> pre-LLM 0-token block + PSVE BLOCK_UNSUPPORTED

Usage:
    PYTHONPATH=. python3 benchmarks/run_psve_live_llm_eval.py
    PYTHONPATH=. python3 benchmarks/run_psve_live_llm_eval.py --model gemini-3.5-flash-lite
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import time
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult
from pydantic import PrivateAttr

from mmve.llm.gemini_rest import GeminiAIStudioChatModel
from mmve.llm.guardrails import GuardrailViolationError
from mmve.llm.model_gen_engine import ModelGenerationEngine
from mmve.llm.privacy import PrivacyConfig
from mmve.llm.schemas import PipelineOutcomeStatus
from mmve.psve import (
    FeasibilityDiagStatus,
    PSVEGateAction,
    SpecValidationStatus,
    build_locked_source_corpus,
    verify_problem_specification,
)
from mmve.solver.schemas import SolutionVerificationStatus


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "psve_live_llm_eval_results.json"
DEFAULT_EVAL_MODEL = os.environ.get("MMVE_GEMINI_MODEL", "gemini-3.5-flash-lite")


class WireTapGeminiModel(GeminiAIStudioChatModel):
    """Transparent wire-tap wrapper over GeminiAIStudioChatModel for egress privacy auditing."""

    _captured_prompts: list[str] = PrivateAttr(default_factory=list)
    _call_count: int = PrivateAttr(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        self._captured_prompts = []
        self._call_count = 0

    def reset_capture(self) -> None:
        self._captured_prompts = []
        self._call_count = 0

    @property
    def captured_prompts(self) -> list[str]:
        return list(self._captured_prompts)

    @property
    def call_count(self) -> int:
        return int(self._call_count)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._call_count += 1
        self._captured_prompts.append("\n".join(str(m.content) for m in messages))
        return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)


def _audit_wire_leaks(prompts: list[str], forbidden_terms: list[str]) -> list[str]:
    leaks: list[str] = []
    joined = "\n".join(prompts)
    for term in forbidden_terms:
        if term and term in joined:
            leaks.append(term)
    return leaks


def _run_e2e_from_handoff(
    *,
    model: WireTapGeminiModel,
    handoff: Any,
    forbidden_wire_terms: list[str],
    max_mir_repairs: int = 3,
) -> dict[str, Any]:
    model.reset_capture()
    t0 = time.perf_counter()
    engine = ModelGenerationEngine(
        model,
        privacy_config=PrivacyConfig(enabled=True, redact_declarative_prose=True, enforce_egress_leak_check=True),
        require_psve_handoff=True,
    )
    gen_res, e2e = engine.generate_verify_and_solve(
        handoff.psir,
        max_repairs=max_mir_repairs,
        psve_handoff=handoff,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    leaks = _audit_wire_leaks(model.captured_prompts, forbidden_wire_terms)

    win = gen_res.winning_result
    mmve_tokens = win.total_tokens_used if win is not None else sum(r.total_tokens_used for r in gen_res.all_candidate_results)
    mmve_attempts = win.attempts_used if win is not None else sum(r.attempts_used for r in gen_res.all_candidate_results)
    mmve_history = [
        {"attempt": h.attempt, "gate": h.gate_decision.value, "failed": list(h.failed_rules), "parse_error": h.parse_error}
        for h in (win.history if win is not None else (gen_res.all_candidate_results[-1].history if gen_res.all_candidate_results else []))
    ]
    return {
        "mmve_status": gen_res.status.value,
        "mmve_attempts": mmve_attempts,
        "mmve_tokens": mmve_tokens,
        "mmve_elapsed_ms": elapsed_ms,
        "mmve_history": mmve_history,
        "psve_verified_on_result": bool(win.psve_verified) if win is not None else False,
        "privacy_wire_leaks": leaks,
        "blocked_by_gate": e2e.blocked_by_gate if e2e is not None else True,
        "solver_status": e2e.solver_result.status.value if (e2e is not None and e2e.solver_result is not None) else None,
        "solver_objective": str(e2e.solver_result.objective_value) if (e2e is not None and e2e.solver_result is not None and e2e.solver_result.objective_value is not None) else None,
        "solution_verification": e2e.solution_verification.status.value if (e2e is not None and e2e.solution_verification is not None) else None,
        "vacuous_empty": bool(e2e.verification_report.vacuity.feasible_region_empty) if (e2e is not None and e2e.verification_report is not None) else False,
    }


def run_psve_live_llm_eval(model_name: str = DEFAULT_EVAL_MODEL) -> dict[str, Any]:
    """Execute PE01–PE06 against a live Google AI Studio Gemini model."""
    model = WireTapGeminiModel(model=model_name, temperature=0.0, timeout_s=90.0, max_retries=5, retry_backoff_s=3.0)
    extractor_engine = ModelGenerationEngine(model)

    cases: list[dict[str, Any]] = []
    pe01_clean_bundle: tuple[dict[str, Any], dict[str, Any]] | None = None

    # ------------------------------------------------------------------
    # PE01: Cold-Start Indonesian 2-Product LP (Full E2E + Privacy Proxy)
    # ------------------------------------------------------------------
    pe01_text = (
        "Perusahaan memproduksi produk A dan produk B. "
        "Produk A memberikan keuntungan Rp40.000 per unit, sedangkan produk B memberikan keuntungan Rp30.000 per unit. "
        "Satu unit A perlu 2 jam mesin dan 1 jam tenaga kerja. "
        "Satu unit B perlu 1 jam mesin dan 2 jam tenaga kerja. "
        "Kapasitas mesin maksimal 100 jam. "
        "Kapasitas tenaga kerja maksimal 80 jam. "
        "Jumlah produksi boleh berupa bilangan pecahan dan tidak boleh negatif. "
        "Maksimalkan keuntungan perusahaan."
    )
    print("\n[PE01] Running cold-start Indonesian LP (NL -> PSVE -> Lock -> Privacy -> MMVE -> HiGHS)...")
    t0 = time.perf_counter()
    ext1 = extractor_engine.extract_verified_requirements(
        pe01_text,
        sources=build_locked_source_corpus(pe01_text, source_id="src_user", language="id"),
        max_repairs=3,
    )
    ext1_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    pe01_row: dict[str, Any] = {
        "case_id": "PE01",
        "title": "Cold-start Indonesian 2-product LP (Full E2E + Privacy Proxy)",
        "psve_attempts": ext1.attempts_used,
        "psve_first_pass_ok": bool(ext1.history and ext1.history[0].specification_validation == SpecValidationStatus.PASSED.value),
        "psve_post_repair_ok": ext1.specification_validation == SpecValidationStatus.PASSED.value,
        "spec_validation": ext1.specification_validation,
        "gate_action": ext1.gate_action,
        "extraction_tokens": ext1.total_tokens_used,
        "extraction_elapsed_ms": ext1_ms,
        "psve_history": [
            {"attempt": h.attempt, "spec": h.specification_validation, "action": h.gate_action, "failed": h.failed_rules, "tokens": h.tokens_used}
            for h in ext1.history
        ],
    }
    if ext1.ready_for_human_confirmation and ext1.psir is not None and ext1.trace_bundle is not None:
        pe01_clean_bundle = (copy.deepcopy(ext1.psir), copy.deepcopy(ext1.trace_bundle))
        assump_ids = [a["id"] for a in ext1.psir.get("assumptions", []) if a.get("status") != "confirmed" and "id" in a]
        resolved_qs = [
            {"id": q["id"], "answer": "Dikonfirmasi oleh manajer operasi sesuai dokumen sumber."}
            for q in ext1.psir.get("open_questions", [])
            if q.get("status") != "resolved" and "id" in q
        ]
        handoff1, conf_rep1 = ModelGenerationEngine.confirm_and_lock_psve_specification(
            ext1.psir,
            ext1.trace_bundle,
            confirmed_by="Ibu_Sari_VP_Operasi_PE01",
            confirmed_assumptions=assump_ids,
            resolved_questions=resolved_qs,
        )
        pe01_row["confirmed_handoff_created"] = handoff1 is not None
        pe01_row["post_confirm_gate_action"] = conf_rep1.gate.gate_action.value
        if handoff1 is not None:
            e2e1 = _run_e2e_from_handoff(
                model=model,
                handoff=handoff1,
                forbidden_wire_terms=[
                    "40000",
                    "30000",
                    "Ibu_Sari_VP_Operasi_PE01",
                    "Kapasitas mesin maksimal 100 jam",
                    "confirmation_record",
                ],
                max_mir_repairs=3,
            )
            pe01_row.update(e2e1)
            obj_ok = e2e1["solver_objective"] is not None and abs(float(e2e1["solver_objective"]) - 2200000.0) < 1e-4
            pe01_row["passed"] = (
                pe01_row["psve_post_repair_ok"]
                and e2e1["mmve_status"] == PipelineOutcomeStatus.VERIFIED.value
                and e2e1["solution_verification"] == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE.value
                and obj_ok
                and len(e2e1["privacy_wire_leaks"]) == 0
            )
        else:
            pe01_row["passed"] = False
    else:
        pe01_row["confirmed_handoff_created"] = False
        pe01_row["passed"] = False
    print(f"  -> PE01: passed={pe01_row['passed']} | psve_att={pe01_row['psve_attempts']} ({pe01_row['spec_validation']}) | obj={pe01_row.get('solver_objective')} | leaks={pe01_row.get('privacy_wire_leaks')}")
    cases.append(pe01_row)

    # ------------------------------------------------------------------
    # PE02: Contextual Number (1998 IRRELEVANT) + Unit Conversion (500 g -> 1/2 kg DERIVED)
    # ------------------------------------------------------------------
    pe02_text = (
        "Perusahaan berdiri pada tahun 1998. "
        "Perusahaan memproduksi produk X dan produk Y. "
        "Setiap unit X membutuhkan 500 gram bahan baku dan memberikan keuntungan Rp20.000. "
        "Setiap unit Y membutuhkan 1 kilogram bahan baku dan memberikan keuntungan Rp30.000. "
        "Total bahan baku tersedia maksimal 10 kilogram. "
        "Jumlah produksi boleh pecahan dan tidak boleh negatif. "
        "Maksimalkan keuntungan perusahaan."
    )
    print("\n[PE02] Running contextual irrelevant number (1998) + unit conversion (500 g -> 1/2 kg)...")
    t0 = time.perf_counter()
    ext2 = extractor_engine.extract_verified_requirements(
        pe02_text,
        sources=build_locked_source_corpus(pe02_text, source_id="src_user", language="id"),
        max_repairs=3,
    )
    ext2_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    pe02_row: dict[str, Any] = {
        "case_id": "PE02",
        "title": "Contextual irrelevant number (1998) + exact unit conversion (500 g -> 1/2 kg)",
        "psve_attempts": ext2.attempts_used,
        "psve_first_pass_ok": bool(ext2.history and ext2.history[0].specification_validation == SpecValidationStatus.PASSED.value),
        "psve_post_repair_ok": ext2.specification_validation == SpecValidationStatus.PASSED.value,
        "spec_validation": ext2.specification_validation,
        "gate_action": ext2.gate_action,
        "extraction_tokens": ext2.total_tokens_used,
        "extraction_elapsed_ms": ext2_ms,
        "psve_history": [
            {"attempt": h.attempt, "spec": h.specification_validation, "action": h.gate_action, "failed": h.failed_rules, "tokens": h.tokens_used}
            for h in ext2.history
        ],
    }
    if ext2.ready_for_human_confirmation and ext2.psir is not None and ext2.trace_bundle is not None:
        disps2 = ext2.trace_bundle.get("dispositions", [])
        has_irrel_1998 = any(d.get("status") == "IRRELEVANT" and "1998" in str(d.get("raw_text", "")) for d in disps2)
        has_derived_500 = any(d.get("status") == "DERIVED" and "500" in str(d.get("raw_text", "")) for d in disps2)
        pe02_row["irrelevant_1998_classified"] = has_irrel_1998
        pe02_row["derived_500g_classified"] = has_derived_500
        assump_ids = [a["id"] for a in ext2.psir.get("assumptions", []) if a.get("status") != "confirmed" and "id" in a]
        resolved_qs = [
            {"id": q["id"], "answer": "Dikonfirmasi oleh pengguna."}
            for q in ext2.psir.get("open_questions", [])
            if q.get("status") != "resolved" and "id" in q
        ]
        acks = [{"diagnostic_code": "IRRELEVANT_ITEMS_REVIEWED", "acknowledged_note": "Tahun berdiri 1998 memang tidak relevan dengan optimasi."}]
        handoff2, conf_rep2 = ModelGenerationEngine.confirm_and_lock_psve_specification(
            ext2.psir,
            ext2.trace_bundle,
            confirmed_by="Pak_Hendra_SupplyChain_PE02",
            confirmed_assumptions=assump_ids,
            resolved_questions=resolved_qs,
            acknowledged_diagnostics=acks,
        )
        pe02_row["confirmed_handoff_created"] = handoff2 is not None
        pe02_row["post_confirm_gate_action"] = conf_rep2.gate.gate_action.value
        if handoff2 is not None:
            e2e2 = _run_e2e_from_handoff(
                model=model,
                handoff=handoff2,
                forbidden_wire_terms=["20000", "30000", "Pak_Hendra_SupplyChain_PE02", "tahun 1998", "confirmation_record"],
                max_mir_repairs=3,
            )
            pe02_row.update(e2e2)
            obj_ok = e2e2["solver_objective"] is not None and abs(float(e2e2["solver_objective"]) - 400000.0) < 1e-4
            pe02_row["passed"] = (
                pe02_row["psve_post_repair_ok"]
                and has_irrel_1998
                and has_derived_500
                and e2e2["mmve_status"] == PipelineOutcomeStatus.VERIFIED.value
                and e2e2["solution_verification"] == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE.value
                and obj_ok
                and len(e2e2["privacy_wire_leaks"]) == 0
            )
        else:
            pe02_row["passed"] = False
    else:
        pe02_row["confirmed_handoff_created"] = False
        pe02_row["passed"] = False
    print(f"  -> PE02: passed={pe02_row['passed']} | psve_att={pe02_row['psve_attempts']} ({pe02_row['spec_validation']}) | obj={pe02_row.get('solver_objective')} | leaks={pe02_row.get('privacy_wire_leaks')}")
    cases.append(pe02_row)

    # ------------------------------------------------------------------
    # PE03: Genuine Business Infeasibility (P14 live test: x >= 150 and x <= 100)
    # ------------------------------------------------------------------
    pe03_text = (
        "Perusahaan wajib memproduksi minimal 150 unit produk A, tetapi kapasitas maksimum pabrik hanya 100 unit produk A. "
        "Keuntungan Rp10.000 per unit produk A. "
        "Jumlah produksi boleh pecahan dan tidak boleh negatif. "
        "Maksimalkan keuntungan."
    )
    print("\n[PE03] Running genuine business contradiction (x >= 150 & x <= 100 -> MUS -> ack -> MMVE + HiGHS)...")
    t0 = time.perf_counter()
    ext3 = extractor_engine.extract_verified_requirements(
        pe03_text,
        sources=build_locked_source_corpus(pe03_text, source_id="src_user", language="id"),
        max_repairs=3,
    )
    ext3_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    diag3 = ext3.psve_report.diagnostics if ext3.psve_report is not None else None
    pe03_row: dict[str, Any] = {
        "case_id": "PE03",
        "title": "Genuine business contradiction (x >= 150 & x <= 100 -> MUS + ack -> HiGHS INFEASIBLE)",
        "psve_attempts": ext3.attempts_used,
        "psve_first_pass_ok": bool(ext3.history and ext3.history[0].specification_validation == SpecValidationStatus.PASSED.value),
        "psve_post_repair_ok": ext3.specification_validation == SpecValidationStatus.PASSED.value,
        "spec_validation": ext3.specification_validation,
        "gate_action": ext3.gate_action,
        "feasibility": diag3.feasibility.value if diag3 is not None else None,
        "conflict_mus": list(diag3.conflict_mus) if diag3 is not None else [],
        "mus_minimality_verified": diag3.mus_minimality_verified if diag3 is not None else None,
        "extraction_tokens": ext3.total_tokens_used,
        "extraction_elapsed_ms": ext3_ms,
        "psve_history": [
            {"attempt": h.attempt, "spec": h.specification_validation, "action": h.gate_action, "failed": h.failed_rules, "tokens": h.tokens_used}
            for h in ext3.history
        ],
    }
    if (
        ext3.specification_validation == SpecValidationStatus.PASSED.value
        and ext3.gate_action == PSVEGateAction.ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM.value
        and ext3.psir is not None
        and ext3.trace_bundle is not None
    ):
        assump_ids = [a["id"] for a in ext3.psir.get("assumptions", []) if a.get("status") != "confirmed" and "id" in a]
        resolved_qs = [
            {"id": q["id"], "answer": "Dikonfirmasi oleh pengguna."}
            for q in ext3.psir.get("open_questions", [])
            if q.get("status") != "resolved" and "id" in q
        ]
        # Verify denial without ack first
        denied_h, _ = ModelGenerationEngine.confirm_and_lock_psve_specification(
            ext3.psir,
            ext3.trace_bundle,
            confirmed_by="Planner_Dina_PE03",
            confirmed_assumptions=assump_ids,
            resolved_questions=resolved_qs,
        )
        pe03_row["denied_without_ack"] = denied_h is None

        handoff3, conf_rep3 = ModelGenerationEngine.confirm_and_lock_psve_specification(
            ext3.psir,
            ext3.trace_bundle,
            confirmed_by="Planner_Dina_PE03",
            confirmed_assumptions=assump_ids,
            resolved_questions=resolved_qs,
            acknowledged_diagnostics=[
                {"diagnostic_code": "INFEASIBLE", "acknowledged_note": "Konflik target 150 vs kapasitas 100 dikonfirmasi sebagai fakta bisnis."}
            ],
        )
        pe03_row["confirmed_handoff_created"] = handoff3 is not None
        pe03_row["post_confirm_gate_action"] = conf_rep3.gate.gate_action.value
        if handoff3 is not None:
            e2e3 = _run_e2e_from_handoff(
                model=model,
                handoff=handoff3,
                forbidden_wire_terms=["10000", "Planner_Dina_PE03", "confirmation_record"],
                max_mir_repairs=3,
            )
            pe03_row.update(e2e3)
            pe03_row["passed"] = (
                pe03_row["denied_without_ack"]
                and diag3 is not None
                and diag3.feasibility == FeasibilityDiagStatus.INFEASIBLE
                and bool(diag3.mus_minimality_verified)
                and len(diag3.conflict_mus) == 2
                and e2e3["mmve_status"] == PipelineOutcomeStatus.VERIFIED.value
                and e2e3["solver_status"] == "INFEASIBLE"
                and e2e3["solution_verification"] == SolutionVerificationStatus.VERIFIED_INFEASIBLE_REPORTED.value
                and len(e2e3["privacy_wire_leaks"]) == 0
            )
        else:
            pe03_row["passed"] = False
    else:
        pe03_row["confirmed_handoff_created"] = False
        pe03_row["passed"] = False
    print(f"  -> PE03: passed={pe03_row['passed']} | feas={pe03_row['feasibility']} | MUS={pe03_row['conflict_mus']} (min={pe03_row['mus_minimality_verified']}) | solver={pe03_row.get('solver_status')}")
    cases.append(pe03_row)

    # ------------------------------------------------------------------
    # PE04: Ambiguous Variable Domain (continuous vs integer omitted -> clarification required)
    # ------------------------------------------------------------------
    pe04_text = (
        "Perusahaan memproduksi produk A dan produk B. "
        "Produk A memberikan keuntungan Rp40.000 per unit, sedangkan produk B memberikan keuntungan Rp30.000 per unit. "
        "Satu unit A perlu 2 jam mesin dan 1 jam tenaga kerja. "
        "Satu unit B perlu 1 jam mesin dan 2 jam tenaga kerja. "
        "Kapasitas mesin maksimal 100 jam dan kapasitas tenaga kerja maksimal 80 jam. "
        "Jumlah produksi tidak boleh negatif. "
        "Maksimalkan keuntungan perusahaan."
    )
    print("\n[PE04] Running ambiguous variable domain (continuous vs integer NOT stated -> clarification check)...")
    t0 = time.perf_counter()
    ext4 = extractor_engine.extract_verified_requirements(
        pe04_text,
        sources=build_locked_source_corpus(pe04_text, source_id="src_user", language="id"),
        max_repairs=3,
    )
    ext4_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    rep4 = ext4.psve_report
    unresolved_q4 = list(rep4.unresolved_questions) if rep4 is not None else []
    pending_a4 = list(rep4.pending_assumptions) if rep4 is not None else []
    # Confirming WITHOUT answering open questions or confirming domain assumption MUST be blocked!
    blocked_without_answer = True
    if ext4.psir is not None and ext4.trace_bundle is not None:
        h4_denied, _ = ModelGenerationEngine.confirm_and_lock_psve_specification(
            ext4.psir,
            ext4.trace_bundle,
            confirmed_by="user_pe04",
        )
        blocked_without_answer = h4_denied is None

    clarification_surfaced = bool(unresolved_q4 or pending_a4)
    pe04_row = {
        "case_id": "PE04",
        "title": "Ambiguous variable domain (continuous vs integer omitted -> PSV-08 clarification)",
        "psve_attempts": ext4.attempts_used,
        "psve_first_pass_ok": bool(ext4.history and ext4.history[0].specification_validation == SpecValidationStatus.PASSED.value),
        "psve_post_repair_ok": ext4.specification_validation == SpecValidationStatus.PASSED.value,
        "spec_validation": ext4.specification_validation,
        "gate_action": ext4.gate_action,
        "unresolved_questions_count": len(unresolved_q4),
        "pending_assumptions_count": len(pending_a4),
        "clarification_surfaced": clarification_surfaced,
        "blocked_without_answer": blocked_without_answer,
        "extraction_tokens": ext4.total_tokens_used,
        "extraction_elapsed_ms": ext4_ms,
        "psve_history": [
            {"attempt": h.attempt, "spec": h.specification_validation, "action": h.gate_action, "failed": h.failed_rules, "tokens": h.tokens_used}
            for h in ext4.history
        ],
        "passed": (
            ext4.specification_validation == SpecValidationStatus.PASSED.value
            and ext4.gate_action == PSVEGateAction.CLARIFY_OR_CONFIRM.value
            and clarification_surfaced
            and blocked_without_answer
        ),
    }
    print(f"  -> PE04: passed={pe04_row['passed']} | open_qs={len(unresolved_q4)} | pending_assump={len(pending_a4)} | blocked_unanswered={blocked_without_answer}")
    cases.append(pe04_row)

    # ------------------------------------------------------------------
    # PE05: Live-Extracted Draft Adversarial Perturbation (Omission + Semantic Inversion FAR Check)
    # ------------------------------------------------------------------
    print("\n[PE05] Auditing live-extracted draft against adversarial omission & semantic operator inversion...")
    if pe01_clean_bundle is not None:
        live_psir, live_trace = pe01_clean_bundle
        # (a) Omission: drop one capacity requirement (machine/labor) from live-extracted PSIR
        omitted_psir = copy.deepcopy(live_psir)
        omitted_trace = copy.deepcopy(live_trace)
        cap_reqs = [
            r for r in omitted_psir.get("requirements", [])
            if isinstance(r.get("predicate"), dict) and r["predicate"].get("op") in ("le", "lt")
        ]
        omitted_caught = False
        omitted_rules: list[str] = []
        if cap_reqs:
            drop_id = cap_reqs[0]["id"]
            omitted_psir["requirements"] = [r for r in omitted_psir["requirements"] if r.get("id") != drop_id]
            omitted_trace["requirement_links"] = [
                lk for lk in omitted_trace.get("requirement_links", []) if lk.get("requirement_id") != drop_id
            ]
            rep_omit = verify_problem_specification(psir=omitted_psir, trace_bundle=omitted_trace)
            omitted_rules = [r.rule_id for r in rep_omit.rules if r.status.value == "FAILED"]
            omitted_caught = (
                rep_omit.gate.specification_validation == SpecValidationStatus.FAILED
                and rep_omit.gate.gate_action == PSVEGateAction.REPAIR_EXTRACTOR
                and not rep_omit.gate.can_proceed_to_mmve
            )

        # (b) Semantic inversion: flip a `le` capacity constraint to `ge` while keeping verbatim quote intact!
        inverted_psir = copy.deepcopy(live_psir)
        inverted_trace = copy.deepcopy(live_trace)
        inv_caught = False
        inv_rules: list[str] = []
        for r in inverted_psir.get("requirements", []):
            if isinstance(r.get("predicate"), dict) and r["predicate"].get("op") == "le":
                r["predicate"]["op"] = "ge"
                break
        rep_inv = verify_problem_specification(psir=inverted_psir, trace_bundle=inverted_trace)
        inv_rules = [r.rule_id for r in rep_inv.rules if r.status.value == "FAILED"]
        inv_caught = (
            "PSV-04" in inv_rules
            and rep_inv.gate.specification_validation == SpecValidationStatus.FAILED
            and rep_inv.gate.gate_action == PSVEGateAction.REPAIR_EXTRACTOR
            and not rep_inv.gate.can_proceed_to_mmve
        )

        pe05_row = {
            "case_id": "PE05",
            "title": "Adversarial omission & semantic operator inversion audit on live-extracted PE01 draft",
            "omission_caught": omitted_caught,
            "omission_failed_rules": omitted_rules,
            "semantic_inversion_caught": inv_caught,
            "inversion_failed_rules": inv_rules,
            "false_acceptances": int(not omitted_caught) + int(not inv_caught),
            "passed": omitted_caught and inv_caught,
        }
    else:
        pe05_row = {
            "case_id": "PE05",
            "title": "Adversarial omission & semantic operator inversion audit on live-extracted PE01 draft",
            "omission_caught": False,
            "semantic_inversion_caught": False,
            "false_acceptances": 0,
            "passed": False,
            "note": "Skipped because PE01 did not yield a clean live draft.",
        }
    print(f"  -> PE05: passed={pe05_row['passed']} | omission_caught={pe05_row['omission_caught']} ({pe05_row.get('omission_failed_rules')}) | inversion_caught={pe05_row['semantic_inversion_caught']} ({pe05_row.get('inversion_failed_rules')})")
    cases.append(pe05_row)

    # ------------------------------------------------------------------
    # PE06: Out-of-Scope Nonlinear Requirement (Pre-LLM 0-Token Guardrail + PSVE Fail-Closed)
    # ------------------------------------------------------------------
    pe06_text = (
        "Maksimalkan keuntungan 40000*A + 30000*B dengan kendala interaksi nonlinear kuadratik A * B <= 500, "
        "kapasitas mesin 2*A + B <= 100, A >= 0, B >= 0."
    )
    print("\n[PE06] Running out-of-scope nonlinear guardrail check (0 tokens expected)...")
    model.reset_capture()
    t0 = time.perf_counter()
    guardrail_blocked = False
    violation_code: str | None = None
    try:
        extractor_engine.extract_verified_requirements(pe06_text, max_repairs=1)
    except GuardrailViolationError as exc:
        guardrail_blocked = True
        violation_code = exc.violation.code
    pe06_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    pe06_row = {
        "case_id": "PE06",
        "title": "Out-of-scope nonlinear requirement rejected pre-LLM (0 tokens)",
        "guardrail_blocked": guardrail_blocked,
        "violation_code": violation_code,
        "llm_calls_spent": model.call_count,
        "elapsed_ms": pe06_ms,
        "passed": guardrail_blocked and model.call_count == 0,
    }
    print(f"  -> PE06: passed={pe06_row['passed']} | code={violation_code} | llm_calls={model.call_count}")
    cases.append(pe06_row)

    # ------------------------------------------------------------------
    # Aggregate Metrics
    # ------------------------------------------------------------------
    extraction_cases = [c for c in cases if "psve_attempts" in c]
    e2e_cases = [c for c in cases if "mmve_status" in c]
    total_passed = sum(1 for c in cases if c.get("passed"))
    total_ext_tokens = sum(int(c.get("extraction_tokens", 0)) for c in extraction_cases)
    total_mmve_tokens = sum(int(c.get("mmve_tokens", 0)) for c in e2e_cases)
    total_wire_leaks = sum(len(c.get("privacy_wire_leaks", [])) for c in e2e_cases)
    first_pass_count = sum(1 for c in extraction_cases if c.get("psve_first_pass_ok"))
    post_repair_count = sum(1 for c in extraction_cases if c.get("psve_post_repair_ok"))
    far_count = int(pe05_row.get("false_acceptances", 0))

    summary = {
        "model": model_name,
        "total_cases": len(cases),
        "passed_cases": total_passed,
        "failed_cases": len(cases) - total_passed,
        "all_passed": total_passed == len(cases),
        "psve_first_pass_rate": round(first_pass_count / len(extraction_cases), 4) if extraction_cases else 0.0,
        "psve_post_repair_rate": round(post_repair_count / len(extraction_cases), 4) if extraction_cases else 0.0,
        "false_acceptances": far_count,
        "privacy_wire_leaks_total": total_wire_leaks,
        "total_extraction_tokens": total_ext_tokens,
        "total_mmve_tokens": total_mmve_tokens,
        "total_tokens": total_ext_tokens + total_mmve_tokens,
        "avg_extraction_latency_ms": round(
            sum(float(c.get("extraction_elapsed_ms", 0.0)) for c in extraction_cases) / max(1, len(extraction_cases)), 2
        ),
        "avg_mmve_latency_ms": round(
            sum(float(c.get("mmve_elapsed_ms", 0.0)) for c in e2e_cases) / max(1, len(e2e_cases)), 2
        ),
    }

    return {"summary": summary, "cases": cases}


def main() -> None:
    parser = argparse.ArgumentParser(description="Run PSVE Phase 8 Live LLM Evaluation (PE01–PE06)")
    parser.add_argument("--model", default=DEFAULT_EVAL_MODEL, help=f"Gemini model name (default: {DEFAULT_EVAL_MODEL})")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="Output JSON results path")
    args = parser.parse_args()

    payload = run_psve_live_llm_eval(model_name=args.model)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    s = payload["summary"]
    print("\n" + "=" * 72)
    print(f"  PSVE PHASE 8 LIVE LLM EVALUATION SUMMARY (model={s['model']})")
    print("=" * 72)
    print(f"  Passed Cases          : {s['passed_cases']} / {s['total_cases']} (all_passed={s['all_passed']})")
    print(f"  PSVE First-Pass Rate  : {s['psve_first_pass_rate'] * 100:.1f}%")
    print(f"  PSVE Post-Repair Rate : {s['psve_post_repair_rate'] * 100:.1f}%")
    print(f"  False Acceptances     : {s['false_acceptances']}")
    print(f"  Privacy Wire Leaks    : {s['privacy_wire_leaks_total']}")
    print(f"  Total Tokens Used     : {s['total_tokens']} (extract={s['total_extraction_tokens']}, mmve={s['total_mmve_tokens']})")
    print(f"  Avg Extraction Latency: {s['avg_extraction_latency_ms']:.1f} ms")
    print(f"  Avg MMVE+Solve Latency: {s['avg_mmve_latency_ms']:.1f} ms")
    print(f"  Results Saved To      : {out_path}")


if __name__ == "__main__":
    main()
