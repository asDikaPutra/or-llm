"""Phase 10 General-Purpose Model Generation Engine built on LangChain, LangGraph, MMVE & HiGHS.

Orchestrates:
1. Natural-language -> Draft Declarative PSIR extraction (always forced to status='draft').
2. Interactive clarification inspection & user confirmation (SHA-256 baseline lock).
3. Pattern-guided multi-candidate MIR generation + bounded LangGraph repair loop.
4. Hard-gated post-verification compilation, HiGHS solving, and independent solution verification.
"""

from __future__ import annotations

import copy
from fractions import Fraction
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel, ConfigDict, Field

from mmve.formal.backend import SMTBackend
from mmve.formal.verifier import FormalBudgets
from mmve.llm.extractor import (
    brainstorm_optimization_problem,
    confirm_psir,
    extract_draft_psir,
)
from mmve.llm.graph import run_llm_verification_pipeline
from mmve.llm.guardrails import GuardrailAudit, GuardrailConfig
from mmve.llm.patterns import select_relevant_patterns
from mmve.llm.privacy import PrivacyConfig
from mmve.llm.schemas import (
    BrainstormProposal,
    DraftPSIRProposal,
    PipelineOutcomeStatus,
    PipelineResult,
)
from mmve.solver.schemas import EndToEndSolveResult, SolutionTolerances, SolverOptions


class ClarificationReport(BaseModel):
    """Structured summary of pending user clarifications before a PSIR can be locked."""

    model_config = ConfigDict(extra="forbid")

    ready_to_confirm: bool
    baseline_status: str
    open_questions: list[dict[str, Any]] = Field(default_factory=list)
    unconfirmed_assumptions: list[dict[str, Any]] = Field(default_factory=list)


class MultiCandidateGenerationResult(BaseModel):
    """Auditable outcome of multi-candidate verified model generation."""

    model_config = ConfigDict(extra="forbid")

    status: PipelineOutcomeStatus
    selected_candidate_index: int | None = None
    candidates_tried: int
    selected_patterns: list[str] = Field(default_factory=list)
    winning_result: PipelineResult | None = None
    all_candidate_results: list[PipelineResult] = Field(default_factory=list)
    summary: str = ""


class ModelGenerationEngine:
    """Verification-first Model Generation Engine over any LangChain BaseChatModel."""

    def __init__(
        self,
        chat_model: BaseChatModel,
        *,
        backend: SMTBackend | None = None,
        budgets: FormalBudgets | None = None,
        guardrail_config: GuardrailConfig | None = None,
        privacy_config: PrivacyConfig | None = None,
    ) -> None:
        self.chat_model = chat_model
        self.backend = backend
        self.budgets = budgets
        self.guardrail_config = guardrail_config
        self.privacy_config = privacy_config

    def brainstorm_problem(self, user_input: str) -> tuple[BrainstormProposal, GuardrailAudit]:
        """Brainstorm and frame an OR/business optimization problem (rejects off-topic/secrets/injection)."""
        return brainstorm_optimization_problem(
            self.chat_model,
            user_input,
            guardrail_config=self.guardrail_config,
        )

    def extract_requirements(
        self,
        user_requirements: str,
        *,
        contract_hint: str = "declarative",
    ) -> DraftPSIRProposal:
        """Extract natural-language requirements into a DRAFT PSIR (always status='draft')."""
        return extract_draft_psir(
            self.chat_model,
            user_requirements,
            contract_hint=contract_hint,
            guardrail_config=self.guardrail_config,
        )

    @staticmethod
    def inspect_clarifications(psir: dict[str, Any]) -> ClarificationReport:
        """Inspect unresolved open_questions and unconfirmed assumptions on a PSIR."""
        open_q = [q for q in psir.get("open_questions", []) if q.get("status") != "resolved"]
        unconf_a = [a for a in psir.get("assumptions", []) if a.get("status") != "confirmed"]
        baseline_status = str(psir.get("baseline", {}).get("status", "draft"))
        return ClarificationReport(
            ready_to_confirm=(len(open_q) == 0 and len(unconf_a) == 0),
            baseline_status=baseline_status,
            open_questions=open_q,
            unconfirmed_assumptions=unconf_a,
        )

    @staticmethod
    def apply_clarifications_and_confirm(
        draft_psir: dict[str, Any],
        *,
        authority: str,
        question_resolutions: dict[str, str] | None = None,
        confirm_assumption_ids: list[str] | None = None,
    ) -> tuple[dict[str, Any], str]:
        """Apply explicit user answers/confirmations and lock the PSIR baseline with SHA-256."""
        updated = copy.deepcopy(draft_psir)
        resolutions = question_resolutions or {}
        for q in updated.get("open_questions", []):
            qid = q.get("id")
            if qid in resolutions:
                q["status"] = "resolved"
                q["resolution"] = resolutions[qid]

        confirm_set = set(confirm_assumption_ids or [])
        for a in updated.get("assumptions", []):
            if a.get("id") in confirm_set:
                a["status"] = "confirmed"

        return confirm_psir(updated, authority=authority)

    def generate_verified_model(
        self,
        confirmed_psir: dict[str, Any],
        *,
        max_repairs: int = 3,
        num_candidates: int = 1,
        checks: list[dict[str, Any]] | None = None,
        cases: list[dict[str, Any]] | None = None,
        preferences: list[dict[str, Any]] | None = None,
        run_behavioral: bool = True,
        property_samples: int = 40,
    ) -> MultiCandidateGenerationResult:
        """Run pattern-guided multi-candidate MIR generation + bounded LangGraph repair.

        Returns immediately on the first candidate that passes MMVE strict_formal gate
        (`PASSED_FORMALLY_VERIFIED`). Never promotes FAILED or INCONCLUSIVE candidates.
        """
        if num_candidates < 1:
            raise ValueError("num_candidates must be >= 1")

        selected_patterns = [p.pattern_id for p in select_relevant_patterns(confirmed_psir)]
        all_results: list[PipelineResult] = []

        for idx in range(num_candidates):
            res = run_llm_verification_pipeline(
                self.chat_model,
                confirmed_psir,
                max_repairs=max_repairs,
                checks=checks,
                cases=cases,
                preferences=preferences,
                run_behavioral=run_behavioral,
                property_samples=property_samples,
                backend=self.backend,
                budgets=self.budgets,
                guardrail_config=self.guardrail_config,
                privacy_config=self.privacy_config,
            )
            all_results.append(res)

            if res.status == PipelineOutcomeStatus.VERIFIED:
                return MultiCandidateGenerationResult(
                    status=PipelineOutcomeStatus.VERIFIED,
                    selected_candidate_index=idx,
                    candidates_tried=idx + 1,
                    selected_patterns=selected_patterns,
                    winning_result=res,
                    all_candidate_results=all_results,
                    summary=f"Candidate #{idx + 1} passed MMVE strict_formal gate after {res.attempts_used} attempt(s).",
                )

            # If PSIR itself needs clarification or privacy egress barrier fired, do not waste additional candidates
            if res.status == PipelineOutcomeStatus.NEEDS_CLARIFICATION:
                return MultiCandidateGenerationResult(
                    status=PipelineOutcomeStatus.NEEDS_CLARIFICATION,
                    selected_candidate_index=None,
                    candidates_tried=idx + 1,
                    selected_patterns=selected_patterns,
                    winning_result=None,
                    all_candidate_results=all_results,
                    summary="Blocked: PSIR requires user clarification/confirmation before generation.",
                )
            if (
                res.status == PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW
                and "Privacy egress barrier" in res.human_review_reason
            ):
                return MultiCandidateGenerationResult(
                    status=PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
                    selected_candidate_index=None,
                    candidates_tried=idx + 1,
                    selected_patterns=selected_patterns,
                    winning_result=None,
                    all_candidate_results=all_results,
                    summary=f"Blocked fail-closed: {res.human_review_reason}",
                )

        return MultiCandidateGenerationResult(
            status=PipelineOutcomeStatus.NEEDS_HUMAN_REVIEW,
            selected_candidate_index=None,
            candidates_tried=len(all_results),
            selected_patterns=selected_patterns,
            winning_result=None,
            all_candidate_results=all_results,
            summary=(
                f"None of {len(all_results)} candidate trajectory(ies) passed MMVE strict_formal gate; "
                "escalated to human review."
            ),
        )

    def generate_verify_and_solve(
        self,
        confirmed_psir: dict[str, Any],
        *,
        max_repairs: int = 3,
        num_candidates: int = 1,
        checks: list[dict[str, Any]] | None = None,
        cases: list[dict[str, Any]] | None = None,
        preferences: list[dict[str, Any]] | None = None,
        objective_unit_scale: Fraction = Fraction(1),
        objective_regime: str = "deterministic",
        solver_options: SolverOptions | None = None,
        solution_tolerances: SolutionTolerances | None = None,
    ) -> tuple[MultiCandidateGenerationResult, EndToEndSolveResult | None]:
        """Full pipeline: Pattern-guided multi-candidate generation -> MMVE Gate -> HiGHS -> Solution Verifier."""
        from mmve.solver.pipeline import solve_verified_llm_result

        gen_res = self.generate_verified_model(
            confirmed_psir,
            max_repairs=max_repairs,
            num_candidates=num_candidates,
            checks=checks,
            cases=cases,
            preferences=preferences,
        )
        if gen_res.winning_result is None:
            last = gen_res.all_candidate_results[-1] if gen_res.all_candidate_results else None
            if last is not None and last.final_report is not None:
                blocked = solve_verified_llm_result(
                    pipeline_result=last,
                    confirmed_psir=confirmed_psir,
                    objective_unit_scale=objective_unit_scale,
                    objective_regime=objective_regime,
                    solver_options=solver_options,
                    solution_tolerances=solution_tolerances,
                )
                return gen_res, blocked
            return gen_res, None

        e2e = solve_verified_llm_result(
            pipeline_result=gen_res.winning_result,
            confirmed_psir=confirmed_psir,
            objective_unit_scale=objective_unit_scale,
            objective_regime=objective_regime,
            solver_options=solver_options,
            solution_tolerances=solution_tolerances,
        )
        return gen_res, e2e
