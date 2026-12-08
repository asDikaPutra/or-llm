"""LangGraph StateGraph orchestrating MMVE Verification Gate, Bounded Repair Loop, and Human Review."""

from __future__ import annotations

from fractions import Fraction
import time
from typing import Any, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from mmve.engine import verify_candidate
from mmve.formal.backend import SMTBackend
from mmve.formal.verifier import FormalBudgets
from mmve.llm.generator import build_repair_feedback, generate_candidate_bundle
from mmve.llm.schemas import (
    AttemptRecord,
    PipelineOutcomeStatus,
    PipelineResult,
    RepairFeedback,
)
from mmve.psir.loader import validate_psir
from mmve.report import VerificationReport
from mmve.types import (
    GateDecision,
    GatePolicy,
    RuleStatus,
    parse_rational,
    sha256_canonical_json,
)


class MMVEGraphState(TypedDict, total=False):
    """Explicit LangGraph state flowing through extraction check, generation, verification, and repair."""

    psir: dict[str, Any]
    psir_sha256_lock: str
    attempt: int
    max_repairs: int
    candidate_mir: dict[str, Any] | None
    decision_mapping: list[dict[str, Any]] | None
    objective_regime: str
    objective_unit_scale: str
    parse_error: str | None
    last_report: VerificationReport | None
    repair_feedback: RepairFeedback | None
    history: list[AttemptRecord]
    status: PipelineOutcomeStatus
    clarification_questions: list[dict[str, Any]]
    human_review_reason: str
    seen_mir_hashes: list[str]
    total_tokens_used: int
    last_attempt_tokens: int
    anon_candidate_mir: dict[str, Any] | None
    privacy_summary: dict[str, int]


def build_mmve_langgraph(
    chat_model: BaseChatModel,
    *,
    checks: list[dict[str, Any]] | None = None,
    cases: list[dict[str, Any]] | None = None,
    preferences: list[dict[str, Any]] | None = None,
    run_behavioral: bool = True,
    property_samples: int = 40,
    backend: SMTBackend | None = None,
    budgets: FormalBudgets | None = None,
    checkpointer: Any | None = None,
    guardrail_config: Any | None = None,
    privacy_config: Any | None = None,
):
    """Build and compile the LangGraph StateGraph for MMVE-gated MIR generation & bounded repair.

    When `privacy_config` is enabled, confidential company entity labels and numeric data
    are pseudonymized/substituted locally before calling the LLM; the returned MIR is
    deterministically re-hydrated locally before MMVE formal verification runs on real data.
    """
    from mmve.llm.privacy import (
        PrivacyVault,
        anonymize_psir,
        anonymize_repair_feedback,
        rehydrate_mir,
    )

    # Kept strictly local inside closure (never persisted into serialized LLM prompts)
    privacy_box: dict[str, Any] = {"anon_psir": None, "vault": None}

    def validate_psir_lock(state: MMVEGraphState) -> dict[str, Any]:
        psir = state["psir"]
        psir_res = validate_psir(psir)
        current_hash = sha256_canonical_json(psir)
        locked_hash = state.get("psir_sha256_lock") or current_hash

        if current_hash != locked_hash:
            return {
                "psir_sha256_lock": locked_hash,
                "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                "human_review_reason": "PSIR content hash diverged from locked baseline; fresh confirmation required.",
            }

        if psir_res.pre01_status != RuleStatus.PASSED:
            return {
                "psir_sha256_lock": locked_hash,
                "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                "human_review_reason": f"PSIR failed structural validation (PRE-01): {[i.to_dict() for i in psir_res.issues.get('PRE-01', [])]}",
            }

        if psir_res.pre02_status != RuleStatus.PASSED:
            open_qs = [q for q in psir.get("open_questions", []) if q.get("status") != "resolved"]
            unconf_a = [a for a in psir.get("assumptions", []) if a.get("status") != "confirmed"]
            questions = list(open_qs) + [
                {"id": a["id"], "status": "open", "question": f"Confirm assumption: {a.get('statement', '')}"}
                for a in unconf_a
            ]
            return {
                "psir_sha256_lock": locked_hash,
                "status": PipelineOutcomeStatus.NEEDS_CLARIFICATION,
                "clarification_questions": questions,
                "human_review_reason": "PSIR baseline is not confirmed or has open questions/proposed assumptions.",
            }

        if psir_res.pre03_status != RuleStatus.PASSED:
            return {
                "psir_sha256_lock": locked_hash,
                "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                "human_review_reason": f"PSIR contract {psir.get('contract')!r} is not supported by MMVE.",
            }

        summary: dict[str, int] = {}
        if privacy_config is not None and privacy_config.enabled:
            anon_psir, vault = anonymize_psir(psir, privacy_config)
            privacy_box["anon_psir"] = anon_psir
            privacy_box["vault"] = vault
            summary = vault.summary()

        return {"psir_sha256_lock": locked_hash, "privacy_summary": summary}

    def route_after_psir_check(state: MMVEGraphState) -> str:
        if state.get("status") in (
            PipelineOutcomeStatus.NEEDS_CLARIFICATION,
            PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
        ):
            return "stop"
        return "generate"

    def generate_or_repair(state: MMVEGraphState) -> dict[str, Any]:
        next_attempt = int(state.get("attempt", 0)) + 1
        token_counter: list[int] = []
        vault: PrivacyVault | None = privacy_box.get("vault")
        outbound_psir = privacy_box["anon_psir"] if vault is not None else state["psir"]
        raw_fb = state.get("repair_feedback")
        outbound_fb = anonymize_repair_feedback(raw_fb, vault) if (vault is not None and raw_fb is not None) else raw_fb
        outbound_prev = state.get("anon_candidate_mir") if vault is not None else state.get("candidate_mir")

        bundle, err = generate_candidate_bundle(
            chat_model,
            outbound_psir,
            feedback=outbound_fb,
            previous_mir=outbound_prev,
            guardrail_config=guardrail_config,
            token_counter=token_counter,
            privacy_vault=vault,
            enforce_egress_leak_check=(
                privacy_config.enforce_egress_leak_check if privacy_config is not None else True
            ),
        )
        used = sum(token_counter)
        total_tokens = int(state.get("total_tokens_used", 0)) + used

        if bundle is None:
            return {
                "attempt": next_attempt,
                "candidate_mir": None,
                "anon_candidate_mir": None,
                "decision_mapping": None,
                "parse_error": err,
                "last_attempt_tokens": used,
                "total_tokens_used": total_tokens,
            }

        real_mir = rehydrate_mir(bundle.mir, vault) if vault is not None else bundle.mir
        return {
            "attempt": next_attempt,
            "candidate_mir": real_mir,
            "anon_candidate_mir": bundle.mir if vault is not None else None,
            "decision_mapping": bundle.decision_mapping,
            "objective_regime": bundle.objective_regime,
            "objective_unit_scale": bundle.objective_unit_scale,
            "parse_error": None,
            "last_attempt_tokens": used,
            "total_tokens_used": total_tokens,
        }

    def verify_with_mmve(state: MMVEGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        attempt = int(state["attempt"])
        history = list(state.get("history", []))
        seen_hashes = list(state.get("seen_mir_hashes", []))
        attempt_tokens = int(state.get("last_attempt_tokens", 0))
        total_tokens = int(state.get("total_tokens_used", 0))

        # Integrity guard: ensure locked PSIR was never mutated across iterations
        if sha256_canonical_json(state["psir"]) != state["psir_sha256_lock"]:
            return {
                "last_report": None,
                "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                "human_review_reason": "PSIR integrity violation: PSIR hash changed during repair loop.",
            }

        # Handle malformed LLM JSON envelope as a repairable FAILED attempt
        if state.get("parse_error") or state.get("candidate_mir") is None or state.get("decision_mapping") is None:
            err_msg = state.get("parse_error") or "Missing candidate_mir or decision_mapping"
            fb = RepairFeedback(
                attempt=attempt,
                gate_decision=GateDecision.FAILED,
                failed_rules=["LLM_SCHEMA"],
                parse_error=err_msg,
                summary=err_msg,
            )
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            history.append(
                AttemptRecord(
                    attempt=attempt,
                    mir_sha256=None,
                    gate_decision=GateDecision.FAILED,
                    evidence_level="rejected",
                    failed_rules=["LLM_SCHEMA"],
                    parse_error=err_msg,
                    repair_feedback=fb,
                    elapsed_ms=elapsed_ms,
                    tokens_used=attempt_tokens,
                )
            )
            out: dict[str, Any] = {
                "last_report": None,
                "repair_feedback": fb,
                "history": history,
            }
            if (
                guardrail_config is not None
                and guardrail_config.max_total_tokens is not None
                and total_tokens > guardrail_config.max_total_tokens
            ):
                out["status"] = PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW
                out["human_review_reason"] = (
                    f"LLM token budget guardrail exceeded ({total_tokens} > {guardrail_config.max_total_tokens})."
                )
            return out

        try:
            kappa = parse_rational(state.get("objective_unit_scale", "1"))
        except ValueError:
            kappa = Fraction(0)  # Will be cleanly rejected by SEM-01

        report = verify_candidate(
            psir=state["psir"],
            mir=state["candidate_mir"],
            decision_mapping=state["decision_mapping"],
            checks=checks,
            cases=cases,
            preferences=preferences,
            objective_unit_scale=kappa,
            objective_regime=state.get("objective_regime", "deterministic"),
            profile_id=f"{state['psir'].get('problem_id', 'model')}::attempt_{attempt}",
            run_behavioral=run_behavioral,
            run_formal=True,
            property_samples=property_samples,
            policy=GatePolicy.STRICT_FORMAL,
            backend=backend,
            budgets=budgets,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        failed = [r.rule_id for r in report.rules if r.status == RuleStatus.FAILED]
        inconc = [r.rule_id for r in report.rules if r.status == RuleStatus.INCONCLUSIVE]
        fb = build_repair_feedback(report, attempt=attempt) if report.gate.decision == GateDecision.FAILED else None
        mir_hash = report.artifacts.mir.sha256

        history.append(
            AttemptRecord(
                attempt=attempt,
                mir_sha256=mir_hash,
                gate_decision=report.gate.decision,
                evidence_level=report.gate.evidence_level,
                failed_rules=failed,
                inconclusive_rules=inconc,
                repair_feedback=fb,
                elapsed_ms=elapsed_ms,
                tokens_used=attempt_tokens,
            )
        )

        # Guardrail checks after FAILED verification: duplicate-MIR early-stop & token budget cap
        is_duplicate = mir_hash is not None and mir_hash in seen_hashes
        if mir_hash is not None:
            seen_hashes.append(mir_hash)

        update: dict[str, Any] = {
            "last_report": report,
            "repair_feedback": fb,
            "history": history,
            "seen_mir_hashes": seen_hashes,
        }

        if report.gate.decision == GateDecision.FAILED and guardrail_config is not None:
            if guardrail_config.stop_on_duplicate_mir and is_duplicate:
                update["status"] = PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW
                update["human_review_reason"] = (
                    f"Duplicate MIR candidate ({mir_hash[:12]}...) repeated during repair loop "
                    "(early-stopped by guardrail to prevent infinite/stuck retries)."
                )
            elif (
                guardrail_config.max_total_tokens is not None
                and total_tokens > guardrail_config.max_total_tokens
            ):
                update["status"] = PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW
                update["human_review_reason"] = (
                    f"LLM token budget guardrail exceeded ({total_tokens} > {guardrail_config.max_total_tokens})."
                )

        return update

    def route_after_verify(state: MMVEGraphState) -> str:
        if state.get("status") == PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW:
            return "human_review"

        report = state.get("last_report")
        attempt = int(state["attempt"])
        max_repairs = int(state["max_repairs"])

        if report is not None:
            if report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED:
                return "verified"
            if report.gate.decision == GateDecision.INCONCLUSIVE:
                # Strict fail-safe: INCONCLUSIVE never retries blindly or passes
                return "human_review"

        # FAILED (either report FAILED or malformed JSON)
        # Attempt 1 is initial generation; up to max_repairs additional repairs allowed -> total 1 + max_repairs attempts
        if attempt <= max_repairs:
            return "repair"
        return "human_review"

    def prepare_repair(state: MMVEGraphState) -> dict[str, Any]:
        # repair_feedback is already populated by verify_with_mmve; explicit node makes graph auditable
        return {"repair_feedback": state.get("repair_feedback")}

    def finalize_verified(state: MMVEGraphState) -> dict[str, Any]:
        return {"status": PipelineOutcomeStatus.VERIFIED}

    def escalate_human_review(state: MMVEGraphState) -> dict[str, Any]:
        if state.get("human_review_reason"):
            return {"status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW}
        report = state.get("last_report")
        if report is not None and report.gate.decision == GateDecision.INCONCLUSIVE:
            reason = f"MMVE gate returned INCONCLUSIVE: {'; '.join(report.gate.reasons)}"
        else:
            reason = (
                f"Bounded repair loop exhausted ({state['attempt']} attempt(s), "
                f"max_repairs={state['max_repairs']}) without passing MMVE strict_formal gate."
            )
        return {
            "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
            "human_review_reason": reason,
        }

    builder = StateGraph(MMVEGraphState)
    builder.add_node("validate_psir_lock", validate_psir_lock)
    builder.add_node("generate_or_repair", generate_or_repair)
    builder.add_node("verify_with_mmve", verify_with_mmve)
    builder.add_node("prepare_repair", prepare_repair)
    builder.add_node("finalize_verified", finalize_verified)
    builder.add_node("escalate_human_review", escalate_human_review)

    builder.add_edge(START, "validate_psir_lock")
    builder.add_conditional_edges(
        "validate_psir_lock",
        route_after_psir_check,
        {"generate": "generate_or_repair", "stop": END},
    )
    builder.add_edge("generate_or_repair", "verify_with_mmve")
    builder.add_conditional_edges(
        "verify_with_mmve",
        route_after_verify,
        {
            "verified": "finalize_verified",
            "repair": "prepare_repair",
            "human_review": "escalate_human_review",
        },
    )
    builder.add_edge("prepare_repair", "generate_or_repair")
    builder.add_edge("finalize_verified", END)
    builder.add_edge("escalate_human_review", END)

    return builder.compile(checkpointer=checkpointer)


def run_llm_verification_pipeline(
    chat_model: BaseChatModel,
    psir: dict[str, Any],
    *,
    max_repairs: int = 3,
    checks: list[dict[str, Any]] | None = None,
    cases: list[dict[str, Any]] | None = None,
    preferences: list[dict[str, Any]] | None = None,
    run_behavioral: bool = True,
    property_samples: int = 40,
    backend: SMTBackend | None = None,
    budgets: FormalBudgets | None = None,
    thread_id: str | None = None,
    guardrail_config: Any | None = None,
    privacy_config: Any | None = None,
) -> PipelineResult:
    """Execute the LangGraph MMVE verification & bounded repair pipeline end-to-end."""
    checkpointer = MemorySaver() if thread_id else None
    graph = build_mmve_langgraph(
        chat_model,
        checks=checks,
        cases=cases,
        preferences=preferences,
        run_behavioral=run_behavioral,
        property_samples=property_samples,
        backend=backend,
        budgets=budgets,
        checkpointer=checkpointer,
        guardrail_config=guardrail_config,
        privacy_config=privacy_config,
    )
    initial_state: MMVEGraphState = {
        "psir": psir,
        "psir_sha256_lock": sha256_canonical_json(psir),
        "attempt": 0,
        "max_repairs": max_repairs,
        "candidate_mir": None,
        "anon_candidate_mir": None,
        "decision_mapping": None,
        "objective_regime": "deterministic",
        "objective_unit_scale": "1",
        "parse_error": None,
        "last_report": None,
        "repair_feedback": None,
        "history": [],
        "clarification_questions": [],
        "human_review_reason": "",
        "seen_mir_hashes": [],
        "total_tokens_used": 0,
        "last_attempt_tokens": 0,
        "privacy_summary": {},
    }
    config = {"configurable": {"thread_id": thread_id}} if thread_id else None
    final_state: MMVEGraphState = graph.invoke(initial_state, config=config)

    status = final_state["status"]
    verified = status == PipelineOutcomeStatus.VERIFIED
    privacy_used = bool(privacy_config is not None and privacy_config.enabled)
    return PipelineResult(
        status=status,
        psir_sha256=final_state["psir_sha256_lock"],
        psir_revision=psir.get("revision") if isinstance(psir, dict) else None,
        attempts_used=int(final_state.get("attempt", 0)),
        max_repairs=max_repairs,
        total_tokens_used=int(final_state.get("total_tokens_used", 0)),
        privacy_mode_used=privacy_used,
        privacy_summary=final_state.get("privacy_summary", {}),
        verified_mir=final_state.get("candidate_mir") if verified else None,
        verified_mapping=final_state.get("decision_mapping") if verified else None,
        final_report=final_state.get("last_report"),
        clarification_questions=final_state.get("clarification_questions", []),
        history=final_state.get("history", []),
        human_review_reason=final_state.get("human_review_reason", ""),
    )
