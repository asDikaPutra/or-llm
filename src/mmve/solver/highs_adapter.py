"""Deterministic HiGHS (highspy) solver adapter for CompiledOptimizationModel."""

from __future__ import annotations

import math
import time

import highspy

from mmve.solver.schemas import (
    CompiledOptimizationModel,
    SolverOptions,
    SolverResult,
    SolverStatus,
)


def _finite_or_none(val: float) -> float | None:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def solve_with_highs(
    compiled: CompiledOptimizationModel,
    options: SolverOptions | None = None,
) -> SolverResult:
    """Solve a CompiledOptimizationModel using HiGHS directly with deterministic settings."""
    opts = options or SolverOptions()
    t0 = time.perf_counter()

    h = highspy.Highs()
    solver_version = str(h.version())

    # 1. Exact compile-time infeasibility (e.g., constant contradiction 0 == 1 or reversed integer bounds)
    if compiled.has_compile_time_infeasibility:
        return SolverResult(
            solver_name="highs",
            solver_version=solver_version,
            status=SolverStatus.INFEASIBLE,
            raw_status="compile_time_exact_infeasibility",
            has_primal_solution=False,
            has_dual_solution=False,
            runtime_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            options_used=opts.model_dump(),
            notes=list(compiled.compile_time_infeasibility_reasons),
        )

    # 2. Zero-variable model with all constant rows satisfied
    if len(compiled.columns) == 0:
        return SolverResult(
            solver_name="highs",
            solver_version=solver_version,
            status=SolverStatus.OPTIMAL,
            raw_status="trivial_zero_variable_optimal",
            has_primal_solution=True,
            has_dual_solution=True,
            primal_values={},
            objective_value=compiled.objective_offset_float,
            dual_bound=compiled.objective_offset_float,
            runtime_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            options_used=opts.model_dump(),
            notes=["Model has zero decision variable coordinates; objective equals exact constant offset."],
        )

    # 3. Configure HiGHS deterministically
    h.setOptionValue("output_flag", False)
    h.setOptionValue("threads", int(opts.threads))
    h.setOptionValue("random_seed", int(opts.random_seed))
    h.setOptionValue("time_limit", float(opts.time_limit_s))
    h.setOptionValue("presolve", str(opts.presolve))
    h.setOptionValue("primal_feasibility_tolerance", float(opts.primal_feasibility_tolerance))
    h.setOptionValue("dual_feasibility_tolerance", float(opts.dual_feasibility_tolerance))
    h.setOptionValue("mip_rel_gap", float(opts.mip_rel_gap))
    h.setOptionValue("mip_abs_gap", float(opts.mip_abs_gap))

    inf = highspy.kHighsInf

    # 4. Add columns in exact deterministic compiled order
    has_integer_cols = False
    for col in compiled.columns:
        lb = -inf if col.lower_float is None else float(col.lower_float)
        ub = inf if col.upper_float is None else float(col.upper_float)
        h.addVar(lb, ub)
        h.changeColCost(col.col_index, float(col.cost_float))
        if col.is_integer:
            has_integer_cols = True
            h.changeColIntegrality(col.col_index, highspy.HighsVarType.kInteger)

    # 5. Set objective sense & constant offset
    sense = (
        highspy.ObjSense.kMinimize
        if compiled.objective_sense == "min"
        else highspy.ObjSense.kMaximize
    )
    h.changeObjectiveSense(sense)
    h.changeObjectiveOffset(float(compiled.objective_offset_float))

    # 6. Add linear rows in exact deterministic compiled order
    for row in compiled.rows:
        lb = -inf if row.lower_float is None else float(row.lower_float)
        ub = inf if row.upper_float is None else float(row.upper_float)
        h.addRow(
            lb,
            ub,
            len(row.col_indices),
            list(row.col_indices),
            list(row.coeffs_float),
        )

    # 7. Run HiGHS
    h.run()
    runtime_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    model_status = h.getModelStatus()
    if (
        model_status == highspy.HighsModelStatus.kUnboundedOrInfeasible
        and opts.presolve != "off"
        and opts.disambiguate_unbounded_or_infeasible
    ):
        disambig = solve_with_highs(
            compiled,
            options=opts.model_copy(update={"presolve": "off"}),
        )
        total_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        disambig_note = (
            "HiGHS presolve returned kUnboundedOrInfeasible; automatically re-solved "
            f"with presolve='off' to disambiguate -> {disambig.status.value}."
        )
        return disambig.model_copy(
            update={
                "runtime_ms": total_ms,
                "notes": [disambig_note, *disambig.notes],
            }
        )

    raw_status = str(model_status)
    info = h.getInfo()
    sol = h.getSolution()

    feas_code = int(highspy.SolutionStatus.kSolutionStatusFeasible)
    has_primal = int(info.primal_solution_status) == feas_code and len(sol.col_value) == len(compiled.columns)
    has_dual = int(info.dual_solution_status) == feas_code

    notes: list[str] = []
    if compiled.quantization_loss_detected:
        notes.append(
            f"Compiled model had non-zero IEEE-754 float quantization error "
            f"(max_abs={compiled.max_float_representation_error:.3e}); independent solution verification required."
        )

    # 8. Honest status mapping (never exaggerate optimality)
    ms = highspy.HighsModelStatus
    if model_status == ms.kOptimal:
        status = SolverStatus.OPTIMAL if has_primal else SolverStatus.ERROR
        if not has_primal:
            notes.append("HiGHS reported kOptimal without a feasible primal solution vector.")
    elif model_status == ms.kInfeasible:
        status = SolverStatus.INFEASIBLE
    elif model_status == ms.kUnbounded:
        status = SolverStatus.UNBOUNDED
    elif model_status == ms.kUnboundedOrInfeasible:
        status = SolverStatus.UNBOUNDED_OR_INFEASIBLE
        notes.append(
            "HiGHS presolve reported kUnboundedOrInfeasible; re-run with presolve='off' if distinction is required."
        )
    elif model_status in (
        ms.kTimeLimit,
        ms.kIterationLimit,
        ms.kSolutionLimit,
        ms.kObjectiveBound,
        ms.kObjectiveTarget,
        ms.kInterrupt,
        ms.kHighsInterrupt,
        ms.kMemoryLimit,
    ):
        status = SolverStatus.FEASIBLE_SUBOPTIMAL if has_primal else SolverStatus.LIMIT_NO_SOLUTION
        notes.append(f"Solver terminated at limit/interrupt ({raw_status}); optimality is NOT proven.")
    elif model_status in (ms.kUnknown, ms.kNotset, ms.kModelEmpty):
        status = SolverStatus.UNKNOWN
    else:
        status = SolverStatus.ERROR

    primal_values: dict[str, float] = {}
    objective_value: float | None = None
    dual_bound: float | None = None
    mip_rel_gap: float | None = None
    mip_abs_gap: float | None = None

    if has_primal and status in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE_SUBOPTIMAL):
        for col in compiled.columns:
            primal_values[col.label] = float(sol.col_value[col.col_index])
        objective_value = _finite_or_none(info.objective_function_value)

        if has_integer_cols:
            dual_bound = _finite_or_none(info.mip_dual_bound)
            mip_rel_gap = _finite_or_none(info.mip_gap)
            if objective_value is not None and dual_bound is not None:
                mip_abs_gap = abs(objective_value - dual_bound)
        elif status == SolverStatus.OPTIMAL and has_dual:
            # For LP optimal with feasible dual, strong duality holds within solver tolerances
            dual_bound = objective_value

    primal_res = _finite_or_none(info.max_primal_infeasibility)
    dual_res = _finite_or_none(info.max_dual_infeasibility) if has_dual else None
    int_viol = _finite_or_none(info.max_integrality_violation) if has_integer_cols else 0.0

    return SolverResult(
        solver_name="highs",
        solver_version=solver_version,
        status=status,
        raw_status=raw_status,
        has_primal_solution=has_primal and status in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE_SUBOPTIMAL),
        has_dual_solution=has_dual,
        primal_values=primal_values,
        objective_value=objective_value,
        dual_bound=dual_bound,
        mip_rel_gap=mip_rel_gap,
        mip_abs_gap=mip_abs_gap,
        primal_residual_max=primal_res,
        dual_residual_max=dual_res,
        integrality_violation_max=int_viol,
        simplex_iterations=int(info.simplex_iteration_count),
        mip_nodes=int(info.mip_node_count),
        runtime_ms=runtime_ms,
        options_used=opts.model_dump(),
        notes=notes,
    )
