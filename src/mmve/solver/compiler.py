"""Deterministic compiler from CanonicalInstance (MIR 0.1.0) to CompiledOptimizationModel.

Preserves exact rational semantics alongside deterministic IEEE-754 projections
and explicit quantization-loss auditing. Never executes arbitrary code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
import math
from pathlib import Path
from typing import Any, Mapping

from mmve.engine import verify_mir_only
from mmve.mir.analyzer import CanonicalInstance, VarCoord
from mmve.mir.evaluator import evaluate_canonical
from mmve.solver.schemas import (
    CompiledColumn,
    CompiledConstantRow,
    CompiledOptimizationModel,
    CompiledRow,
    format_var_coord,
)
from mmve.types import format_rational, sha256_canonical_json


class MIRCompilationError(ValueError):
    """Raised when an invalid MIR document is passed to the compiler."""


def _ceil_fraction(q: Fraction) -> Fraction:
    return Fraction(math.ceil(q))


def _floor_fraction(q: Fraction) -> Fraction:
    return Fraction(math.floor(q))


def _to_float_audited(q: Fraction) -> tuple[float, float]:
    """Convert exact Fraction to IEEE-754 float and return (float_val, exact_abs_error)."""
    fval = float(q)
    if not math.isfinite(fval):
        raise MIRCompilationError(f"Exact rational {format_rational(q)} overflows IEEE-754 float")
    err = float(abs(Fraction.from_float(fval) - q))
    return fval, err


def _format_constraint_label(con_id: str, key: tuple[str, ...]) -> str:
    if not key:
        return con_id
    return f"{con_id}[{','.join(key)}]"


def _eval_constant_relation(constant: Fraction, relation: str) -> bool:
    if relation == "le":
        return constant <= 0
    if relation == "ge":
        return constant >= 0
    if relation == "eq":
        return constant == 0
    raise MIRCompilationError(f"Unsupported constraint relation: {relation!r}")


def compile_canonical_instance(
    instance: CanonicalInstance,
    *,
    source_mir_sha256: str = "",
) -> CompiledOptimizationModel:
    """Deterministically compile a validated CanonicalInstance into a CompiledOptimizationModel."""
    sorted_coords = sorted(instance.variables.keys())
    coord_to_col: dict[VarCoord, int] = {coord: idx for idx, coord in enumerate(sorted_coords)}
    obj_coeffs = instance.objective.expr.coeff_map()

    max_err = 0.0
    infeas_reasons: list[str] = []

    def _track(q: Fraction) -> float:
        nonlocal max_err
        fval, err = _to_float_audited(q)
        if err > max_err:
            max_err = err
        return fval

    # 1. Compile columns in deterministic coordinate order
    columns: list[CompiledColumn] = []
    for idx, coord in enumerate(sorted_coords):
        var = instance.variables[coord]
        label = format_var_coord(coord)
        is_integer = var.domain in ("integer", "binary")

        eff_lb = var.lower
        eff_ub = var.upper

        if var.domain == "binary":
            eff_lb = Fraction(0) if eff_lb is None else max(Fraction(0), eff_lb)
            eff_ub = Fraction(1) if eff_ub is None else min(Fraction(1), eff_ub)

        if is_integer:
            if eff_lb is not None:
                eff_lb = _ceil_fraction(eff_lb)
            if eff_ub is not None:
                eff_ub = _floor_fraction(eff_ub)

        infeasible_bounds = (
            eff_lb is not None and eff_ub is not None and eff_lb > eff_ub
        )
        if infeasible_bounds:
            infeas_reasons.append(
                f"infeasible_column_bounds:{label} (lb={format_rational(eff_lb)} > ub={format_rational(eff_ub)})"
            )

        cost_exact = obj_coeffs.get(coord, Fraction(0))
        lb_float = _track(eff_lb) if eff_lb is not None else None
        ub_float = _track(eff_ub) if eff_ub is not None else None
        cost_float = _track(cost_exact)

        columns.append(
            CompiledColumn(
                col_index=idx,
                coord=coord,
                label=label,
                mir_domain=var.domain,
                is_integer=is_integer,
                lower_exact=eff_lb,
                upper_exact=eff_ub,
                lower_float=lb_float,
                upper_float=ub_float,
                cost_exact=cost_exact,
                cost_float=cost_float,
                infeasible_bounds=infeasible_bounds,
            )
        )

    # 2. Compile objective offset
    obj_offset_exact = instance.objective.expr.constant
    obj_offset_float = _track(obj_offset_exact)

    # 3. Compile constraints (preserving constant-only rows explicitly)
    rows: list[CompiledRow] = []
    constant_rows: list[CompiledConstantRow] = []

    for con in instance.constraints:
        label = _format_constraint_label(con.id, con.key)
        if con.expr.is_constant():
            satisfied = _eval_constant_relation(con.expr.constant, con.relation)
            constant_rows.append(
                CompiledConstantRow(
                    constraint_id=con.id,
                    key=con.key,
                    label=label,
                    relation=con.relation,
                    constant_exact=con.expr.constant,
                    satisfied=satisfied,
                )
            )
            if not satisfied:
                infeas_reasons.append(
                    f"infeasible_constant_constraint:{label} "
                    f"({format_rational(con.expr.constant)} !{con.relation} 0)"
                )
            continue

        # Sort non-zero terms by deterministic column index
        terms = sorted(
            ((coord_to_col[coord], coeff) for coord, coeff in con.expr.coeffs),
            key=lambda pair: pair[0],
        )
        col_indices = tuple(col_idx for col_idx, _ in terms)
        coeffs_exact = tuple(coeff for _, coeff in terms)
        coeffs_float = tuple(_track(coeff) for _, coeff in terms)

        # con.expr = constant + sum(c_j * x_j) <rel> 0  ==>  sum(c_j * x_j) <rel> -constant
        rhs_exact = -con.expr.constant
        if con.relation == "le":
            row_lb_exact, row_ub_exact = None, rhs_exact
        elif con.relation == "ge":
            row_lb_exact, row_ub_exact = rhs_exact, None
        elif con.relation == "eq":
            row_lb_exact, row_ub_exact = rhs_exact, rhs_exact
        else:
            raise MIRCompilationError(f"Unsupported constraint relation: {con.relation!r}")

        row_lb_float = _track(row_lb_exact) if row_lb_exact is not None else None
        row_ub_float = _track(row_ub_exact) if row_ub_exact is not None else None

        rows.append(
            CompiledRow(
                row_index=len(rows),
                constraint_id=con.id,
                key=con.key,
                label=label,
                relation=con.relation,
                col_indices=col_indices,
                coeffs_exact=coeffs_exact,
                coeffs_float=coeffs_float,
                lower_exact=row_lb_exact,
                upper_exact=row_ub_exact,
                lower_float=row_lb_float,
                upper_float=row_ub_float,
            )
        )

    # 4. Deterministic canonical fingerprint of the compiled artifact
    fingerprint_payload = {
        "model_id": instance.model_id,
        "mir_version": instance.mir_version,
        "model_class": instance.model_class.value,
        "objective": {
            "id": instance.objective.id,
            "sense": instance.objective.sense,
            "offset": format_rational(obj_offset_exact),
        },
        "columns": [c.to_summary_dict() for c in columns],
        "rows": [
            {
                "row_index": r.row_index,
                "label": r.label,
                "relation": r.relation,
                "terms": [[idx, format_rational(c)] for idx, c in zip(r.col_indices, r.coeffs_exact)],
                "lower": format_rational(r.lower_exact) if r.lower_exact is not None else None,
                "upper": format_rational(r.upper_exact) if r.upper_exact is not None else None,
            }
            for r in rows
        ],
        "constant_rows": [cr.to_summary_dict() for cr in constant_rows],
    }
    compiled_sha256 = sha256_canonical_json(fingerprint_payload)

    return CompiledOptimizationModel(
        model_id=instance.model_id,
        mir_version=instance.mir_version,
        model_class=instance.model_class,
        source_mir_sha256=source_mir_sha256,
        compiled_sha256=compiled_sha256,
        objective_id=instance.objective.id,
        objective_sense=instance.objective.sense,
        objective_offset_exact=obj_offset_exact,
        objective_offset_float=obj_offset_float,
        columns=tuple(columns),
        rows=tuple(rows),
        constant_rows=tuple(constant_rows),
        coord_to_col=coord_to_col,
        compile_time_infeasibility_reasons=tuple(infeas_reasons),
        quantization_loss_detected=(max_err > 0.0),
        max_float_representation_error=max_err,
    )


def compile_mir(
    mir: str | Path | dict[str, Any],
    *,
    is_raw_json: bool = False,
) -> tuple[CanonicalInstance, CompiledOptimizationModel]:
    """Validate MIR statically (STR/MATH/DIM) and compile deterministically.

    Raises MIRCompilationError if MIR fails static validation.
    """
    parse_res, analysis_res, _ = verify_mir_only(mir, is_raw_json=is_raw_json)
    if not parse_res.parse_ok or not parse_res.schema_ok:
        msgs = "; ".join(f"{i.code}: {i.message}" for i in parse_res.issues)
        raise MIRCompilationError(f"MIR failed structural validation: {msgs}")
    if analysis_res is None or not analysis_res.valid or analysis_res.instance is None:
        msgs = "; ".join(f"{i.code}: {i.message}" for i in (analysis_res.issues if analysis_res else []))
        raise MIRCompilationError(f"MIR failed static semantic/dimensional validation: {msgs}")

    source_sha = parse_res.sha256 or (sha256_canonical_json(parse_res.data) if parse_res.data is not None else "")
    compiled = compile_canonical_instance(analysis_res.instance, source_mir_sha256=source_sha)
    return analysis_res.instance, compiled


@dataclass(frozen=True)
class CompiledEvaluation:
    """Exact rational evaluation directly on a CompiledOptimizationModel."""

    feasible: bool
    objective: Fraction | None
    violations: list[str] = field(default_factory=list)


def evaluate_compiled_exact(
    compiled: CompiledOptimizationModel,
    assignment: Mapping[VarCoord, Fraction],
) -> CompiledEvaluation:
    """Evaluate a CompiledOptimizationModel exactly on a concrete rational assignment.

    Used for differential testing of semantics preservation against evaluate_canonical().
    """
    violations: list[str] = []
    col_vals: list[Fraction] = []

    for col in compiled.columns:
        if col.coord not in assignment:
            raise ValueError(f"Missing assignment for compiled column {col.label}")
        val = assignment[col.coord]
        col_vals.append(val)

        if col.is_integer and val.denominator != 1:
            violations.append(f"integrality:{col.label}={format_rational(val)}")
        if col.lower_exact is not None and val < col.lower_exact:
            violations.append(f"col_lower:{col.label}={format_rational(val)} < {format_rational(col.lower_exact)}")
        if col.upper_exact is not None and val > col.upper_exact:
            violations.append(f"col_upper:{col.label}={format_rational(val)} > {format_rational(col.upper_exact)}")

    for crow in compiled.constant_rows:
        if not crow.satisfied:
            violations.append(f"const_row:{crow.label}")

    for row in compiled.rows:
        activity = sum(
            (coeff * col_vals[col_idx] for col_idx, coeff in zip(row.col_indices, row.coeffs_exact)),
            Fraction(0),
        )
        if row.lower_exact is not None and activity < row.lower_exact:
            violations.append(f"row_lower:{row.label} ({format_rational(activity)} < {format_rational(row.lower_exact)})")
        if row.upper_exact is not None and activity > row.upper_exact:
            violations.append(f"row_upper:{row.label} ({format_rational(activity)} > {format_rational(row.upper_exact)})")

    feasible = len(violations) == 0
    if not feasible:
        return CompiledEvaluation(feasible=False, objective=None, violations=violations)

    obj = compiled.objective_offset_exact + sum(
        (col.cost_exact * val for col, val in zip(compiled.columns, col_vals)),
        Fraction(0),
    )
    return CompiledEvaluation(feasible=True, objective=obj, violations=[])


def check_compiled_equivalence_on_assignment(
    instance: CanonicalInstance,
    compiled: CompiledOptimizationModel,
    assignment: Mapping[VarCoord, Fraction],
) -> tuple[bool, dict[str, Any]]:
    """Differential check: exact MIR CanonicalInstance vs exact CompiledOptimizationModel."""
    mir_eval = evaluate_canonical(instance, assignment)
    comp_eval = evaluate_compiled_exact(compiled, assignment)
    equiv = (mir_eval.feasible == comp_eval.feasible) and (mir_eval.objective == comp_eval.objective)
    return equiv, {
        "mir_feasible": mir_eval.feasible,
        "compiled_feasible": comp_eval.feasible,
        "mir_objective": format_rational(mir_eval.objective) if mir_eval.objective is not None else None,
        "compiled_objective": format_rational(comp_eval.objective) if comp_eval.objective is not None else None,
        "mir_violations": mir_eval.violations,
        "compiled_violations": comp_eval.violations,
    }


def check_compiler_determinism(instance: CanonicalInstance) -> bool:
    """Verify that compiling the same CanonicalInstance twice yields identical fingerprints."""
    c1 = compile_canonical_instance(instance)
    c2 = compile_canonical_instance(instance)
    return c1.compiled_sha256 == c2.compiled_sha256
