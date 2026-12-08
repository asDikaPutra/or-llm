"""Phase 9 deterministic compiler, HiGHS solver adapter, and independent solution verifier."""

from mmve.solver.compiler import (
    CompiledEvaluation,
    MIRCompilationError,
    check_compiled_equivalence_on_assignment,
    check_compiler_determinism,
    compile_canonical_instance,
    compile_mir,
    evaluate_compiled_exact,
)
from mmve.solver.highs_adapter import solve_with_highs
from mmve.solver.pipeline import solve_verified_llm_result, verify_and_solve
from mmve.solver.schemas import (
    CompiledColumn,
    CompiledConstantRow,
    CompiledModelSummary,
    CompiledOptimizationModel,
    CompiledRow,
    EndToEndSolveResult,
    SolutionCheckItem,
    SolutionTolerances,
    SolutionVerificationReport,
    SolutionVerificationStatus,
    SolverOptions,
    SolverResult,
    SolverStatus,
    format_var_coord,
)
from mmve.solver.verifier import map_mir_solution_to_business_decision, verify_solution

__all__ = [
    "CompiledColumn",
    "CompiledConstantRow",
    "CompiledEvaluation",
    "CompiledModelSummary",
    "CompiledOptimizationModel",
    "CompiledRow",
    "EndToEndSolveResult",
    "MIRCompilationError",
    "SolutionCheckItem",
    "SolutionTolerances",
    "SolutionVerificationReport",
    "SolutionVerificationStatus",
    "SolverOptions",
    "SolverResult",
    "SolverStatus",
    "check_compiled_equivalence_on_assignment",
    "check_compiler_determinism",
    "compile_canonical_instance",
    "compile_mir",
    "evaluate_compiled_exact",
    "format_var_coord",
    "map_mir_solution_to_business_decision",
    "solve_verified_llm_result",
    "solve_with_highs",
    "verify_and_solve",
    "verify_solution",
]
