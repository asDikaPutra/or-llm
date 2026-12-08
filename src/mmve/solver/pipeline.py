"""End-to-end verified optimization pipeline: MMVE Gate -> Compiler -> HiGHS -> Solution Verifier."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any

from mmve.engine import verify_candidate
from mmve.formal.backend import SMTBackend
from mmve.formal.verifier import FormalBudgets
from mmve.llm.schemas import PipelineOutcomeStatus, PipelineResult
from mmve.mir.analyzer import AffineExpr, VarCoord
from mmve.psir.loader import load_psir_file
from mmve.solver.compiler import compile_mir
from mmve.solver.highs_adapter import solve_with_highs
from mmve.solver.schemas import (
    EndToEndSolveResult,
    SolutionTolerances,
    SolverOptions,
)
from mmve.solver.verifier import verify_solution
from mmve.types import GateDecision, GatePolicy, sha256_canonical_json


def verify_and_solve(
    *,
    psir: str | Path | dict[str, Any],
    mir: str | Path | dict[str, Any],
    decision_mapping: list[dict[str, Any]],
    checks: list[dict[str, Any]] | None = None,
    cases: list[dict[str, Any]] | None = None,
    preferences: list[dict[str, Any]] | None = None,
    explicit_candidate_observations: dict[str, dict[str, Any]] | None = None,
    objective_unit_scale: Fraction = Fraction(1),
    objective_regime: str = "deterministic",
    declared_witness: dict[VarCoord, AffineExpr] | None = None,
    profile_id: str | None = None,
    run_behavioral: bool = True,
    run_formal: bool = True,
    property_samples: int = 40,
    policy: GatePolicy = GatePolicy.STRICT_FORMAL,
    backend: SMTBackend | None = None,
    budgets: FormalBudgets | None = None,
    solver_options: SolverOptions | None = None,
    solution_tolerances: SolutionTolerances | None = None,
    psve_handoff: Any | None = None,
    require_psve_handoff: bool = False,
) -> EndToEndSolveResult:
    """Run full MMVE verification gate, then compile, solve with HiGHS, and verify solution.

    Hard gate invariant: compilation and solving are strictly blocked unless
    VerificationReport.gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED.
    """
    report = verify_candidate(
        psir=psir,
        mir=mir,
        decision_mapping=decision_mapping,
        checks=checks,
        cases=cases,
        preferences=preferences,
        explicit_candidate_observations=explicit_candidate_observations,
        objective_unit_scale=objective_unit_scale,
        objective_regime=objective_regime,
        declared_witness=declared_witness,
        profile_id=profile_id,
        run_behavioral=run_behavioral,
        run_formal=run_formal,
        property_samples=property_samples,
        policy=policy,
        backend=backend,
        budgets=budgets,
        psve_handoff=psve_handoff,
        require_psve_handoff=require_psve_handoff,
    )

    if report.gate.decision != GateDecision.PASSED_FORMALLY_VERIFIED:
        return EndToEndSolveResult(
            blocked_by_gate=True,
            gate_decision=report.gate.decision.value,
            verification_report=report,
            message=(
                f"Compilation and solving blocked by MMVE verification gate "
                f"(decision={report.gate.decision.value}, evidence={report.gate.evidence_level})."
            ),
        )

    psir_doc = psir if isinstance(psir, dict) else load_psir_file(psir).psir
    instance, compiled = compile_mir(mir)
    solver_res = solve_with_highs(compiled, options=solver_options)
    sol_report = verify_solution(
        instance=instance,
        compiled=compiled,
        solver_result=solver_res,
        psir=psir_doc,
        decision_mapping=decision_mapping,
        objective_unit_scale=objective_unit_scale,
        objective_regime=objective_regime,
        tolerances=solution_tolerances,
        formal_feasible_region_empty=report.vacuity.feasible_region_empty,
    )

    return EndToEndSolveResult(
        blocked_by_gate=False,
        gate_decision=report.gate.decision.value,
        verification_report=report,
        compiled_summary=compiled.to_summary(),
        solver_result=solver_res,
        solution_verification=sol_report,
        message=f"Model formally verified and solved; solution verification status: {sol_report.status.value}.",
    )


def solve_verified_llm_result(
    *,
    pipeline_result: PipelineResult,
    confirmed_psir: dict[str, Any],
    objective_unit_scale: Fraction = Fraction(1),
    objective_regime: str = "deterministic",
    solver_options: SolverOptions | None = None,
    solution_tolerances: SolutionTolerances | None = None,
    psve_handoff: Any | None = None,
    require_psve_handoff: bool = False,
) -> EndToEndSolveResult:
    """Connect a Phase 8 LangGraph PipelineResult into Phase 9 Compile -> Solve -> Verify.

    Refuses to compile or solve unless:
    1. pipeline_result.status == VERIFIED
    2. pipeline_result.final_report.gate.decision == PASSED_FORMALLY_VERIFIED
    3. confirmed_psir SHA-256 matches pipeline_result.psir_sha256 (anti-tamper guard)
    4. When psve_handoff (or require_psve_handoff=True) is active, PSVE 3-hash anti-tamper
       re-verification succeeds against confirmed_psir before invoking HiGHS.
    """
    if pipeline_result.final_report is None:
        raise ValueError("Cannot solve PipelineResult without a VerificationReport.")

    if (
        pipeline_result.status != PipelineOutcomeStatus.VERIFIED
        or pipeline_result.final_report.gate.decision != GateDecision.PASSED_FORMALLY_VERIFIED
        or pipeline_result.verified_mir is None
        or pipeline_result.verified_mapping is None
    ):
        return EndToEndSolveResult(
            blocked_by_gate=True,
            gate_decision=pipeline_result.final_report.gate.decision.value,
            verification_report=pipeline_result.final_report,
            message=(
                f"Blocked: LLM pipeline status is {pipeline_result.status.value} "
                f"(gate={pipeline_result.final_report.gate.decision.value})."
            ),
        )

    actual_psir_sha = sha256_canonical_json(confirmed_psir)
    if pipeline_result.psir_sha256 and actual_psir_sha != pipeline_result.psir_sha256:
        raise ValueError(
            "PSIR integrity mismatch between Phase 8 PipelineResult and confirmed_psir passed to solver."
        )

    if require_psve_handoff and psve_handoff is None:
        raise ValueError("PSVEConfirmedHandoff is required by policy before compiling or solving.")

    if psve_handoff is not None:
        from mmve.psve.handoff import verify_psve_handoff

        verify_psve_handoff(psve_handoff, psir=confirmed_psir, reverify=True)

    instance, compiled = compile_mir(pipeline_result.verified_mir)
    solver_res = solve_with_highs(compiled, options=solver_options)
    sol_report = verify_solution(
        instance=instance,
        compiled=compiled,
        solver_result=solver_res,
        psir=confirmed_psir,
        decision_mapping=pipeline_result.verified_mapping,
        objective_unit_scale=objective_unit_scale,
        objective_regime=objective_regime,
        tolerances=solution_tolerances,
        formal_feasible_region_empty=pipeline_result.final_report.vacuity.feasible_region_empty,
    )

    return EndToEndSolveResult(
        blocked_by_gate=False,
        gate_decision=pipeline_result.final_report.gate.decision.value,
        verification_report=pipeline_result.final_report,
        compiled_summary=compiled.to_summary(),
        solver_result=solver_res,
        solution_verification=sol_report,
        message=f"Verified LLM MIR compiled & solved; solution verification status: {sol_report.status.value}.",
    )
