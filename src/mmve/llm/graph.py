"""LangGraph StateGraph orchestrating MMVE Verification Gate, Bounded Repair Loop, and Human Review."""

from __future__ import annotations

from fractions import Fraction
import threading
import time
from typing import Any, TypedDict
import uuid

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
    privacy_session_id: str | None
    privacy_warnings: list[str]
    psve_verified: bool
    psve_evidence_level: str | None
    psve_confirmation_sha256: str | None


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
    psve_handoff: Any | None = None,
    require_psve_handoff: bool = False,
):
    """Build and compile the LangGraph StateGraph for MMVE-gated MIR generation & bounded repair.

    When `psve_handoff` (or `require_psve_handoff=True`) is active, `validate_psir_lock`
    performs full cryptographic 3-hash + live PSVE re-verification locally before any LLM call.
    When `privacy_config` is enabled, confidential company entity labels, numeric data, and
    PSVE approver/source metadata are pseudonymized/redacted locally inside a thread-safe
    per-invocation vault before calling the LLM; `trace_bundle` and raw user prose are NEVER
    transmitted to the MIR-generation LLM.
    """
    from mmve.llm.privacy import (
        PrivacyLeakError,
        PrivacyVault,
        anonymize_psir,
        anonymize_repair_feedback,
        audit_rehydrated_bundle,
        rehydrate_decision_mapping,
        rehydrate_mir,
    )
    from mmve.psve.handoff import PSVEHandoffError, verify_psve_handoff
    from mmve.psve.schemas import PSVEGateAction

    # Thread-safe per-invocation local vault registry (never serialized to LLMs; cleaned on finish)
    privacy_lock = threading.Lock()
    privacy_sessions: dict[str, tuple[dict[str, Any], PrivacyVault]] = {}

    def _get_privacy_session(state: MMVEGraphState) -> tuple[dict[str, Any] | None, PrivacyVault | None]:
        sid = state.get("privacy_session_id")
        if not sid:
            return None, None
        with privacy_lock:
            pair = privacy_sessions.get(sid)
        return pair if pair is not None else (None, None)

    def _cleanup_privacy_session(state: MMVEGraphState) -> None:
        sid = state.get("privacy_session_id")
        if sid:
            with privacy_lock:
                privacy_sessions.pop(sid, None)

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

        # PSVE Gate enforcement (LOCAL ONLY — before any LLM invocation!)
        psve_verified = False
        psve_evidence_level: str | None = None
        psve_conf_sha: str | None = None
        extra_secret_terms: list[str] = []

        if require_psve_handoff and psve_handoff is None:
            return {
                "psir_sha256_lock": locked_hash,
                "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                "human_review_reason": "PSVEConfirmedHandoff is required by policy before MIR generation (fail-closed).",
            }

        if psve_handoff is not None:
            try:
                psve_rep = verify_psve_handoff(psve_handoff, psir=psir, reverify=True)
            except PSVEHandoffError as exc:
                if exc.gate_action in (
                    PSVEGateAction.CLARIFY_OR_CONFIRM,
                    PSVEGateAction.ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM,
                    PSVEGateAction.RECONFIRM_REQUIRED,
                ):
                    return {
                        "psir_sha256_lock": locked_hash,
                        "status": PipelineOutcomeStatus.NEEDS_CLARIFICATION,
                        "human_review_reason": f"PSVE handoff blocked ({exc.code}): {exc}",
                    }
                return {
                    "psir_sha256_lock": locked_hash,
                    "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                    "human_review_reason": f"PSVE handoff integrity/gate violation ({exc.code}): {exc}",
                }
            psve_verified = True
            psve_evidence_level = psve_rep.gate.evidence_level
            psve_conf_sha = psve_handoff.confirmation_record_sha256
            if psve_handoff.confirmed_by:
                extra_secret_terms.append(psve_handoff.confirmed_by)
            extra_secret_terms.extend(psve_handoff.source_documents)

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
        session_id: str | None = None
        if privacy_config is not None and privacy_config.enabled:
            anon_psir, vault = anonymize_psir(
                psir,
                privacy_config,
                extra_redacted_terms=extra_secret_terms,
            )
            session_id = uuid.uuid4().hex
            with privacy_lock:
                privacy_sessions[session_id] = (anon_psir, vault)
            summary = vault.summary()

        return {
            "psir_sha256_lock": locked_hash,
            "privacy_summary": summary,
            "privacy_session_id": session_id,
            "privacy_warnings": [],
            "psve_verified": psve_verified,
            "psve_evidence_level": psve_evidence_level,
            "psve_confirmation_sha256": psve_conf_sha,
        }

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
        anon_psir, vault = _get_privacy_session(state)
        outbound_psir = anon_psir if (vault is not None and anon_psir is not None) else state["psir"]
        raw_fb = state.get("repair_feedback")
        outbound_fb = anonymize_repair_feedback(raw_fb, vault) if (vault is not None and raw_fb is not None) else raw_fb
        outbound_prev = state.get("anon_candidate_mir") if vault is not None else state.get("candidate_mir")

        try:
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
        except PrivacyLeakError as exc:
            return {
                "attempt": next_attempt,
                "candidate_mir": None,
                "anon_candidate_mir": None,
                "decision_mapping": None,
                "parse_error": str(exc),
                "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                "human_review_reason": f"Privacy egress barrier triggered (fail-closed): {exc}",
                "last_attempt_tokens": 0,
                "total_tokens_used": int(state.get("total_tokens_used", 0)),
            }

        used = sum(token_counter)
        total_tokens = int(state.get("total_tokens_used", 0)) + used

        if bundle is None:
            return {
                "attempt": next_attempt,
                "candidate_mir": None,
                "anon_candidate_mir": None,
                "decision_mapping": None,
                "parse_error": err,
                "privacy_warnings": [],
                "last_attempt_tokens": used,
                "total_tokens_used": total_tokens,
            }

        if vault is not None:
            real_mir = rehydrate_mir(bundle.mir, vault)
            real_mapping = rehydrate_decision_mapping(bundle.decision_mapping, vault)
            audit = audit_rehydrated_bundle(bundle.mir, real_mir, real_mapping, vault)
            if audit.has_hard_errors:
                return {
                    "attempt": next_attempt,
                    "candidate_mir": None,
                    "anon_candidate_mir": bundle.mir,
                    "decision_mapping": None,
                    "parse_error": (
                        "PRIVACY_UNRESOLVED_PSEUDONYM: LLM emitted unknown/hallucinated entity pseudonym(s) "
                        f"{audit.unresolved_pseudonyms} that do not exist in psir['data']. "
                        f"Valid pseudonyms are: {sorted(vault.pseudonym_to_entity.keys())}."
                    ),
                    "privacy_warnings": audit.suspicious_non_placeholder_constants,
                    "last_attempt_tokens": used,
                    "total_tokens_used": total_tokens,
                }
            privacy_warnings = audit.suspicious_non_placeholder_constants
        else:
            real_mir = bundle.mir
            real_mapping = bundle.decision_mapping
            privacy_warnings = []

        return {
            "attempt": next_attempt,
            "candidate_mir": real_mir,
            "anon_candidate_mir": bundle.mir if vault is not None else None,
            "decision_mapping": real_mapping,
            "objective_regime": bundle.objective_regime,
            "objective_unit_scale": bundle.objective_unit_scale,
            "parse_error": None,
            "privacy_warnings": privacy_warnings,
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

        # Fast-path fail-closed escalation (e.g. PrivacyLeakError in generate_or_repair)
        if state.get("status") == PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW:
            return {}

        # Integrity guard: ensure locked PSIR was never mutated across iterations
        if sha256_canonical_json(state["psir"]) != state["psir_sha256_lock"]:
            return {
                "last_report": None,
                "status": PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                "human_review_reason": "PSIR integrity violation: PSIR hash changed during repair loop.",
            }

        # Handle malformed LLM JSON envelope or unresolved privacy pseudonyms as a repairable FAILED attempt
        if state.get("parse_error") or state.get("candidate_mir") is None or state.get("decision_mapping") is None:
            err_msg = state.get("parse_error") or "Missing candidate_mir or decision_mapping"
            rule_tag = (
                "PRIVACY_UNRESOLVED_PSEUDONYM"
                if err_msg.startswith("PRIVACY_UNRESOLVED_PSEUDONYM")
                else "LLM_SCHEMA"
            )
            fb = RepairFeedback(
                attempt=attempt,
                gate_decision=GateDecision.FAILED,
                failed_rules=[rule_tag],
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
                    failed_rules=[rule_tag],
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
            psve_handoff=psve_handoff,
            require_psve_handoff=require_psve_handoff,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        failed = [r.rule_id for r in report.rules if r.status == RuleStatus.FAILED]
        inconc = [r.rule_id for r in report.rules if r.status == RuleStatus.INCONCLUSIVE]
        fb = build_repair_feedback(report, attempt=attempt) if report.gate.decision == GateDecision.FAILED else None

        # If verification failed and privacy audit saw hardcoded non-placeholder constants (e.g. manual Big-M),
        # attach a clear diagnostic hint so the LLM replaces them with symbolic PSIR parameters on retry.
        privacy_warnings = list(state.get("privacy_warnings", []))
        if fb is not None and privacy_warnings:
            hint_msg = (
                "Privacy-mode diagnostic: detected hardcoded non-placeholder constant(s) "
                f"{privacy_warnings} in MIR. Never compute derived literals or manual Big-M "
                "constants from synthetic placeholder numbers; copy exact PSIR parameter "
                "placeholders into MIR 'parameters' and reference them symbolically."
            )
            fb.static_errors.append(
                {
                    "rule_id": "PRIVACY_DERIVED_CONSTANT",
                    "code": "PRIVACY_DERIVED_CONSTANT",
                    "pointer": "/parameters",
                    "message": hint_msg,
                }
            )
            fb.summary = f"{fb.summary}; {hint_msg}"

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
        _cleanup_privacy_session(state)
        return {"status": PipelineOutcomeStatus.VERIFIED}

    def escalate_human_review(state: MMVEGraphState) -> dict[str, Any]:
        _cleanup_privacy_session(state)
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
    psve_handoff: Any | None = None,
    require_psve_handoff: bool = False,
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
        psve_handoff=psve_handoff,
        require_psve_handoff=require_psve_handoff,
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
        "privacy_session_id": None,
        "privacy_warnings": [],
        "psve_verified": False,
        "psve_evidence_level": None,
        "psve_confirmation_sha256": None,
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
        psve_verified=bool(final_state.get("psve_verified", False)),
        psve_evidence_level=final_state.get("psve_evidence_level"),
        psve_confirmation_sha256=final_state.get("psve_confirmation_sha256"),
        verified_mir=final_state.get("candidate_mir") if verified else None,
        verified_mapping=final_state.get("decision_mapping") if verified else None,
        final_report=final_state.get("last_report"),
        clarification_questions=final_state.get("clarification_questions", []),
        history=final_state.get("history", []),
        human_review_reason=final_state.get("human_review_reason", ""),
    )
