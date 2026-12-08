"""Structured schemas for Phase 9 deterministic compiler, HiGHS solver adapter, and solution verifier."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from fractions import Fraction
from typing import Any

from pydantic import BaseModel, Field

from mmve.mir.analyzer import VarCoord
from mmve.report import VerificationReport
from mmve.types import ModelClass, format_rational


def format_var_coord(coord: VarCoord) -> str:
    """Format a canonical MIR variable coordinate deterministically as a string key."""
    var_id, key = coord
    if not key:
        return var_id
    return f"{var_id}[{','.join(key)}]"


class SolverStatus(StrEnum):
    """Honest, non-exaggerated solver termination status."""

    OPTIMAL = "OPTIMAL"
    FEASIBLE_SUBOPTIMAL = "FEASIBLE_SUBOPTIMAL"
    INFEASIBLE = "INFEASIBLE"
    UNBOUNDED = "UNBOUNDED"
    UNBOUNDED_OR_INFEASIBLE = "UNBOUNDED_OR_INFEASIBLE"
    LIMIT_NO_SOLUTION = "LIMIT_NO_SOLUTION"
    ERROR = "ERROR"
    UNKNOWN = "UNKNOWN"


class SolutionVerificationStatus(StrEnum):
    """Outcome of independent post-solve solution verification."""

    VERIFIED_OPTIMAL_WITHIN_TOLERANCE = "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
    VERIFIED_FEASIBLE_NOT_OPTIMAL = "VERIFIED_FEASIBLE_NOT_OPTIMAL"
    VERIFIED_INFEASIBLE_REPORTED = "VERIFIED_INFEASIBLE_REPORTED"
    UNBOUNDED_REPORTED = "UNBOUNDED_REPORTED"
    UNBOUNDED_OR_INFEASIBLE_REPORTED = "UNBOUNDED_OR_INFEASIBLE_REPORTED"
    REJECTED_SOLUTION_MISMATCH = "REJECTED_SOLUTION_MISMATCH"
    NO_VERIFIABLE_SOLUTION = "NO_VERIFIABLE_SOLUTION"


@dataclass(frozen=True)
class CompiledColumn:
    """One deterministic decision variable column in the compiled optimization model."""

    col_index: int
    coord: VarCoord
    label: str
    mir_domain: str  # "real", "integer", "binary"
    is_integer: bool
    lower_exact: Fraction | None
    upper_exact: Fraction | None
    lower_float: float | None
    upper_float: float | None
    cost_exact: Fraction
    cost_float: float
    infeasible_bounds: bool = False

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "col_index": self.col_index,
            "label": self.label,
            "mir_domain": self.mir_domain,
            "is_integer": self.is_integer,
            "lower_exact": format_rational(self.lower_exact) if self.lower_exact is not None else None,
            "upper_exact": format_rational(self.upper_exact) if self.upper_exact is not None else None,
            "cost_exact": format_rational(self.cost_exact),
            "infeasible_bounds": self.infeasible_bounds,
        }


@dataclass(frozen=True)
class CompiledRow:
    """One non-empty linear constraint row: lower <= sum(coeff_j * x_j) <= upper."""

    row_index: int
    constraint_id: str
    key: tuple[str, ...]
    label: str
    relation: str  # "le", "eq", "ge"
    col_indices: tuple[int, ...]
    coeffs_exact: tuple[Fraction, ...]
    coeffs_float: tuple[float, ...]
    lower_exact: Fraction | None
    upper_exact: Fraction | None
    lower_float: float | None
    upper_float: float | None

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "row_index": self.row_index,
            "label": self.label,
            "relation": self.relation,
            "nnz": len(self.col_indices),
            "lower_exact": format_rational(self.lower_exact) if self.lower_exact is not None else None,
            "upper_exact": format_rational(self.upper_exact) if self.upper_exact is not None else None,
        }


@dataclass(frozen=True)
class CompiledConstantRow:
    """A constraint whose compiled affine expression has zero variable terms (constant <rel> 0)."""

    constraint_id: str
    key: tuple[str, ...]
    label: str
    relation: str
    constant_exact: Fraction
    satisfied: bool

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "relation": self.relation,
            "constant_exact": format_rational(self.constant_exact),
            "satisfied": self.satisfied,
        }


@dataclass(frozen=True)
class CompiledOptimizationModel:
    """Deterministic, solver-agnostic compiled form derived from CanonicalInstance."""

    model_id: str
    mir_version: str
    model_class: ModelClass
    source_mir_sha256: str
    compiled_sha256: str
    objective_id: str
    objective_sense: str  # "min" or "max"
    objective_offset_exact: Fraction
    objective_offset_float: float
    columns: tuple[CompiledColumn, ...]
    rows: tuple[CompiledRow, ...]
    constant_rows: tuple[CompiledConstantRow, ...]
    coord_to_col: dict[VarCoord, int] = field(default_factory=dict)
    compile_time_infeasibility_reasons: tuple[str, ...] = ()
    quantization_loss_detected: bool = False
    max_float_representation_error: float = 0.0

    @property
    def has_compile_time_infeasibility(self) -> bool:
        return len(self.compile_time_infeasibility_reasons) > 0

    def to_summary(self) -> "CompiledModelSummary":
        return CompiledModelSummary(
            model_id=self.model_id,
            mir_version=self.mir_version,
            model_class=self.model_class.value,
            source_mir_sha256=self.source_mir_sha256,
            compiled_sha256=self.compiled_sha256,
            objective_sense=self.objective_sense,
            objective_offset_exact=format_rational(self.objective_offset_exact),
            num_columns=len(self.columns),
            num_integer_columns=sum(1 for c in self.columns if c.is_integer),
            num_rows=len(self.rows),
            num_constant_rows=len(self.constant_rows),
            has_compile_time_infeasibility=self.has_compile_time_infeasibility,
            compile_time_infeasibility_reasons=list(self.compile_time_infeasibility_reasons),
            quantization_loss_detected=self.quantization_loss_detected,
            max_float_representation_error=self.max_float_representation_error,
        )


class CompiledModelSummary(BaseModel):
    """Serializable audit summary of a CompiledOptimizationModel."""

    model_id: str
    mir_version: str
    model_class: str
    source_mir_sha256: str
    compiled_sha256: str
    objective_sense: str
    objective_offset_exact: str
    num_columns: int
    num_integer_columns: int
    num_rows: int
    num_constant_rows: int
    has_compile_time_infeasibility: bool
    compile_time_infeasibility_reasons: list[str] = Field(default_factory=list)
    quantization_loss_detected: bool = False
    max_float_representation_error: float = 0.0


class SolverOptions(BaseModel):
    """Deterministic HiGHS solver options."""

    time_limit_s: float = Field(default=10.0, gt=0.0)
    mip_rel_gap: float = Field(default=1e-6, ge=0.0)
    mip_abs_gap: float = Field(default=1e-6, ge=0.0)
    primal_feasibility_tolerance: float = Field(default=1e-7, gt=0.0)
    dual_feasibility_tolerance: float = Field(default=1e-7, gt=0.0)
    threads: int = Field(default=1, ge=1)
    presolve: str = Field(default="on")  # "on", "off", "choose"
    random_seed: int = Field(default=0, ge=0)
    disambiguate_unbounded_or_infeasible: bool = Field(default=True)


class SolverResult(BaseModel):
    """Structured output returned by the optimization solver adapter."""

    solver_name: str
    solver_version: str
    status: SolverStatus
    raw_status: str
    has_primal_solution: bool = False
    has_dual_solution: bool = False
    primal_values: dict[str, float] = Field(default_factory=dict)
    objective_value: float | None = None
    dual_bound: float | None = None
    mip_rel_gap: float | None = None
    mip_abs_gap: float | None = None
    primal_residual_max: float | None = None
    dual_residual_max: float | None = None
    integrality_violation_max: float | None = None
    simplex_iterations: int = 0
    mip_nodes: int = 0
    runtime_ms: float = 0.0
    options_used: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class SolutionTolerances(BaseModel):
    """Explicit numerical tolerances for independent post-solve solution verification."""

    primal_tol: float = Field(default=1e-6, ge=0.0)
    integrality_tol: float = Field(default=1e-6, ge=0.0)
    objective_tol: float = Field(default=1e-5, ge=0.0)
    relative_objective_tol: float = Field(default=1e-6, ge=0.0)
    max_accepted_mip_rel_gap: float = Field(default=1e-4, ge=0.0)
    rational_max_denominator: int = Field(default=10**9, ge=1)


class SolutionCheckItem(BaseModel):
    """Result of one independent post-solve verification check."""

    check_id: str
    passed: bool
    max_violation: float = 0.0
    exact_zero_violation: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


class SolutionVerificationReport(BaseModel):
    """Independent verification report auditing a solver result against MIR and PSIR."""

    status: SolutionVerificationStatus
    mir_model_id: str
    mir_sha256: str
    compiled_sha256: str
    psir_id: str | None = None
    psir_sha256: str | None = None
    solver_status: SolverStatus
    solver_objective: float | None = None
    recomputed_mir_objective_float: float | None = None
    recomputed_mir_objective_exact: str | None = None
    recomputed_psir_objective_exact: str | None = None
    reported_business_objective_exact: str | None = None
    objective_contract: str | None = None  # "preference_only" | "value_equivalent"
    objective_value_matches_mir: bool | None = None
    objective_unit_scale: str = "1"
    exact_rational_feasible: bool | None = None
    business_decision: dict[str, Any] | None = None
    derived_observations: dict[str, Any] | None = None
    tolerances: SolutionTolerances = Field(default_factory=SolutionTolerances)
    checks: list[SolutionCheckItem] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)
    caveats: list[str] = Field(default_factory=list)


class EndToEndSolveResult(BaseModel):
    """Combined audit record for Phase 6/8 MMVE Gate -> Phase 9 Compile -> Solve -> Verify."""

    blocked_by_gate: bool
    gate_decision: str
    verification_report: VerificationReport
    compiled_summary: CompiledModelSummary | None = None
    solver_result: SolverResult | None = None
    solution_verification: SolutionVerificationReport | None = None
    message: str = ""
