"""Independent post-solve solution verifier for Phase 9.

Audits solver output directly against:
1. Exact MIR CanonicalInstance (domain/integrality, bounds, constraints, objective)
   using exact Fraction residual arithmetic on the solver's returned primal vector
   plus rationalized exact-feasibility reconstruction via evaluate_canonical().
2. Optimality gap honesty (never exaggerating suboptimal / limit solutions as optimal).
3. Independent PSIR business-rule oracle (evaluate_psir_decision), objective
   alignment (both deterministic and epigraph regimes), and derived observations.
"""

from __future__ import annotations

from fractions import Fraction
import math
from typing import Any, Mapping

from mmve.mir.analyzer import CanonicalInstance, VarCoord
from mmve.mir.evaluator import eval_affine, evaluate_canonical
from mmve.psir.oracles import (
    UnconfirmedSpecificationError,
    UnsupportedContractError,
    evaluate_psir_decision,
)
from mmve.solver.schemas import (
    CompiledOptimizationModel,
    SolutionCheckItem,
    SolutionTolerances,
    SolutionVerificationReport,
    SolutionVerificationStatus,
    SolverResult,
    SolverStatus,
    format_var_coord,
)
from mmve.types import format_rational, sha256_canonical_json


def _resolve_json_pointer(doc: dict[str, Any], pointer: str) -> Any:
    """Resolve a simple JSON pointer (e.g., '/data/products') against a dict."""
    parts = [p for p in pointer.split("/") if p]
    cur: Any = doc
    for part in parts:
        cur = cur[part]
    return cur


def map_mir_solution_to_business_decision(
    instance: CanonicalInstance,
    psir: dict[str, Any],
    decision_mapping: list[dict[str, Any]],
    mir_assignment: Mapping[VarCoord, Fraction],
) -> tuple[dict[str, Any], dict[str, dict[str, Fraction]], list[str]]:
    """Reverse-map a MIR variable assignment into PSIR business decision + candidate observations.

    Returns (business_decision, candidate_observations_by_field, mapping_errors).
    """
    fields_by_id = {f["id"]: f for f in psir.get("decision_space", [])}
    obs_by_id = {o["id"]: o for o in psir.get("observations", [])}

    decision: dict[str, Any] = {}
    candidate_obs: dict[str, dict[str, Fraction]] = {}
    errors: list[str] = []

    for entry in decision_mapping:
        mode = entry["mode"]
        if mode == "auxiliary":
            continue

        if mode == "affine":
            from mmve.mir.mapping import expand_affine_mapping_entry

            field_id = entry["field"]
            if field_id not in fields_by_id:
                errors.append(f"Unknown PSIR decision field {field_id!r} in decision_mapping")
                continue
            fdef = fields_by_id[field_id]
            shape = fdef["shape"]
            cmaps, _, aff_issues = expand_affine_mapping_entry(entry, psir, instance)
            if aff_issues:
                errors.extend(i.message for i in aff_issues)
                continue

            evaluated: dict[tuple[str, ...], Fraction] = {}
            for cmap in cmaps:
                acc = cmap.offset
                missing = False
                for coord, coeff in cmap.terms:
                    if coord not in mir_assignment:
                        errors.append(f"Missing MIR coordinate {coord[0]}{list(coord[1])} for affine field {field_id!r}")
                        missing = True
                        break
                    acc += coeff * mir_assignment[coord]
                if not missing:
                    evaluated[cmap.key] = acc

            if shape == "total_map":
                decision[field_id] = {k[0]: format_rational(v) for k, v in sorted(evaluated.items())}
            elif shape == "sparse_tuple":
                decision[field_id] = [
                    {"key": list(k), "value": format_rational(v)} for k, v in sorted(evaluated.items())
                ]
            else:
                errors.append(f"Unsupported PSIR field shape {shape!r} for affine field {field_id!r}")
            continue

        field_id = entry["field"]
        var_id = entry["variable"]
        var_coords = sorted(c for c in instance.variables if c[0] == var_id)
        by_key = {c[1]: mir_assignment[c] for c in var_coords if c in mir_assignment}

        if mode in ("direct", "zero_outside_support"):
            if field_id not in fields_by_id:
                errors.append(f"Unknown PSIR decision field {field_id!r} in decision_mapping")
                continue
            fdef = fields_by_id[field_id]
            shape = fdef["shape"]

            if shape == "total_map":
                axes = fdef.get("axes", [])
                if len(axes) != 1:
                    errors.append(f"Expected 1 axis for total_map field {field_id!r}, got {axes!r}")
                    continue
                axis_labels = _resolve_json_pointer(psir, axes[0])
                mapped: dict[str, str] = {}
                for lbl in axis_labels:
                    key = (lbl,)
                    if key in by_key:
                        mapped[lbl] = format_rational(by_key[key])
                    elif mode == "zero_outside_support":
                        mapped[lbl] = "0"
                    else:
                        errors.append(f"Missing MIR coordinate {var_id}[{lbl}] for direct field {field_id!r}")
                decision[field_id] = mapped

            elif shape == "sparse_tuple":
                rows: list[dict[str, Any]] = []
                for key, val in sorted(by_key.items()):
                    rows.append({"key": list(key), "value": format_rational(val)})
                decision[field_id] = rows

            else:
                errors.append(f"Unsupported PSIR field shape {shape!r} for field {field_id!r}")

        elif mode == "derived_observation":
            if field_id not in obs_by_id:
                errors.append(f"Unknown PSIR observation {field_id!r} in decision_mapping")
                continue
            obs_map: dict[str, Fraction] = {}
            for key, val in sorted(by_key.items()):
                obs_key = key[0] if len(key) == 1 else ",".join(key)
                obs_map[obs_key] = val
            candidate_obs[field_id] = obs_map

    return decision, candidate_obs, errors


def _build_snapped_assignment(
    instance: CanonicalInstance,
    float_assignment: Mapping[VarCoord, float],
    tolerances: SolutionTolerances,
) -> dict[VarCoord, Fraction]:
    """Reconstruct a clean exact Fraction assignment from float primal values."""
    snapped: dict[VarCoord, Fraction] = {}
    for coord, var in instance.variables.items():
        val = float_assignment[coord]
        if var.domain in ("binary", "integer"):
            nearest = round(val)
            if abs(val - nearest) <= tolerances.integrality_tol:
                snapped[coord] = Fraction(nearest)
            else:
                snapped[coord] = Fraction.from_float(val)
        else:
            snapped[coord] = Fraction(val).limit_denominator(tolerances.rational_max_denominator)
    return snapped


def verify_solution(
    *,
    instance: CanonicalInstance,
    compiled: CompiledOptimizationModel,
    solver_result: SolverResult,
    psir: dict[str, Any] | None = None,
    decision_mapping: list[dict[str, Any]] | None = None,
    objective_unit_scale: Fraction = Fraction(1),
    objective_regime: str = "deterministic",
    tolerances: SolutionTolerances | None = None,
    formal_feasible_region_empty: bool | None = None,
) -> SolutionVerificationReport:
    """Independently verify a solver result against exact MIR and (optionally) PSIR oracle."""
    tol = tolerances or SolutionTolerances()
    psir_id = psir.get("problem_id") if psir else None
    psir_sha = sha256_canonical_json(psir) if psir is not None else None

    caveats: list[str] = [
        "Solution verification applies to the fixed instance only and distinguishes "
        "floating-point solver tolerances from exact rational semantics."
    ]
    if compiled.quantization_loss_detected:
        caveats.append(
            f"MIR-to-float compilation incurred IEEE-754 quantization error "
            f"(max_abs={compiled.max_float_representation_error:.3e})."
        )

    # --- Handle non-primal termination statuses honestly ---
    if solver_result.status == SolverStatus.INFEASIBLE:
        if formal_feasible_region_empty is False:
            return SolutionVerificationReport(
                status=SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH,
                mir_model_id=instance.model_id,
                mir_sha256=compiled.source_mir_sha256,
                compiled_sha256=compiled.compiled_sha256,
                psir_id=psir_id,
                psir_sha256=psir_sha,
                solver_status=solver_result.status,
                tolerances=tol,
                violations=["solver_infeasible_contradicts_formal_nonempty_proof"],
                caveats=caveats
                + [
                    "Solver reported INFEASIBLE, contradicting Z3 exact formal proof that "
                    "the feasible region is non-empty (DIAG-NONEMPTY = SAT)."
                ],
            )
        if compiled.has_compile_time_infeasibility:
            caveats.append(
                "Infeasibility was established exactly in rational arithmetic at compile time: "
                + "; ".join(compiled.compile_time_infeasibility_reasons)
            )
        elif formal_feasible_region_empty is True:
            caveats.append(
                "Infeasibility is independently confirmed in exact arithmetic by Z3 formal "
                "verification (DIAG-NONEMPTY = UNSAT)."
            )
        else:
            caveats.append(
                "Solver reported INFEASIBLE; this reflects solver infeasibility status on the compiled "
                "floating-point model, not an independent Farkas certificate."
            )
        return SolutionVerificationReport(
            status=SolutionVerificationStatus.VERIFIED_INFEASIBLE_REPORTED,
            mir_model_id=instance.model_id,
            mir_sha256=compiled.source_mir_sha256,
            compiled_sha256=compiled.compiled_sha256,
            psir_id=psir_id,
            psir_sha256=psir_sha,
            solver_status=solver_result.status,
            tolerances=tol,
            caveats=caveats,
        )

    if solver_result.status == SolverStatus.UNBOUNDED:
        if formal_feasible_region_empty is True:
            return SolutionVerificationReport(
                status=SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH,
                mir_model_id=instance.model_id,
                mir_sha256=compiled.source_mir_sha256,
                compiled_sha256=compiled.compiled_sha256,
                psir_id=psir_id,
                psir_sha256=psir_sha,
                solver_status=solver_result.status,
                tolerances=tol,
                violations=["solver_unbounded_contradicts_formal_empty_proof"],
                caveats=caveats
                + [
                    "Solver reported UNBOUNDED, contradicting Z3 exact formal proof that "
                    "the feasible region is empty (DIAG-NONEMPTY = UNSAT)."
                ],
            )
        if formal_feasible_region_empty is False:
            caveats.append(
                "Non-empty feasible region was independently confirmed by Z3 (DIAG-NONEMPTY = SAT); "
                "solver established unbounded objective with no finite optimal solution."
            )
        else:
            caveats.append("Solver reported UNBOUNDED; no finite optimal solution exists.")
        return SolutionVerificationReport(
            status=SolutionVerificationStatus.UNBOUNDED_REPORTED,
            mir_model_id=instance.model_id,
            mir_sha256=compiled.source_mir_sha256,
            compiled_sha256=compiled.compiled_sha256,
            psir_id=psir_id,
            psir_sha256=psir_sha,
            solver_status=solver_result.status,
            tolerances=tol,
            caveats=caveats,
        )

    if solver_result.status == SolverStatus.UNBOUNDED_OR_INFEASIBLE:
        caveats.append(
            "Solver reported UNBOUNDED_OR_INFEASIBLE without distinguishing the two; "
            "status is reported honestly without guessing."
        )
        return SolutionVerificationReport(
            status=SolutionVerificationStatus.UNBOUNDED_OR_INFEASIBLE_REPORTED,
            mir_model_id=instance.model_id,
            mir_sha256=compiled.source_mir_sha256,
            compiled_sha256=compiled.compiled_sha256,
            psir_id=psir_id,
            psir_sha256=psir_sha,
            solver_status=solver_result.status,
            tolerances=tol,
            caveats=caveats,
        )

    if not solver_result.has_primal_solution or solver_result.status not in (
        SolverStatus.OPTIMAL,
        SolverStatus.FEASIBLE_SUBOPTIMAL,
    ):
        caveats.append(f"Solver terminated with status {solver_result.status.value} and no verifiable primal solution.")
        return SolutionVerificationReport(
            status=SolutionVerificationStatus.NO_VERIFIABLE_SOLUTION,
            mir_model_id=instance.model_id,
            mir_sha256=compiled.source_mir_sha256,
            compiled_sha256=compiled.compiled_sha256,
            psir_id=psir_id,
            psir_sha256=psir_sha,
            solver_status=solver_result.status,
            tolerances=tol,
            caveats=caveats,
        )

    # --- Primal solution present: run independent checks ---
    checks: list[SolutionCheckItem] = []
    violations: list[str] = []

    # 0. Extract and validate coordinate completeness & finiteness
    float_assignment: dict[VarCoord, float] = {}
    missing_coords: list[str] = []
    non_finite_coords: list[str] = []
    for coord in sorted(instance.variables.keys()):
        lbl = format_var_coord(coord)
        if lbl not in solver_result.primal_values:
            missing_coords.append(lbl)
            continue
        val = float(solver_result.primal_values[lbl])
        if not math.isfinite(val):
            non_finite_coords.append(lbl)
            continue
        float_assignment[coord] = val

    if missing_coords or non_finite_coords:
        if missing_coords:
            violations.append(f"missing_primal_coordinates:{missing_coords}")
        if non_finite_coords:
            violations.append(f"non_finite_primal_coordinates:{non_finite_coords}")
        checks.append(
            SolutionCheckItem(
                check_id="SOL-DOM",
                passed=False,
                max_violation=float("inf"),
                exact_zero_violation=False,
                details={"missing": missing_coords, "non_finite": non_finite_coords},
            )
        )
        return SolutionVerificationReport(
            status=SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH,
            mir_model_id=instance.model_id,
            mir_sha256=compiled.source_mir_sha256,
            compiled_sha256=compiled.compiled_sha256,
            psir_id=psir_id,
            psir_sha256=psir_sha,
            solver_status=solver_result.status,
            solver_objective=solver_result.objective_value,
            tolerances=tol,
            checks=checks,
            violations=violations,
            caveats=caveats,
        )

    raw_exact: dict[VarCoord, Fraction] = {
        coord: Fraction.from_float(val) for coord, val in float_assignment.items()
    }

    # 1. SOL-DOM: Domain & Integrality check directly on CanonicalInstance
    dom_max_viol = 0.0
    dom_viols: list[str] = []
    for coord, var in instance.variables.items():
        val = float_assignment[coord]
        lbl = format_var_coord(coord)
        if var.domain == "binary":
            dist = min(abs(val - 0.0), abs(val - 1.0))
            dom_max_viol = max(dom_max_viol, dist)
            if dist > tol.integrality_tol:
                dom_viols.append(f"binary_violation:{lbl}={val} (dist={dist:.3e} > {tol.integrality_tol:.3e})")
        elif var.domain == "integer":
            dist = abs(val - round(val))
            dom_max_viol = max(dom_max_viol, dist)
            if dist > tol.integrality_tol:
                dom_viols.append(f"integer_violation:{lbl}={val} (dist={dist:.3e} > {tol.integrality_tol:.3e})")
    violations.extend(dom_viols)
    checks.append(
        SolutionCheckItem(
            check_id="SOL-DOM",
            passed=(len(dom_viols) == 0),
            max_violation=dom_max_viol,
            exact_zero_violation=(dom_max_viol == 0.0),
            details={"violations": dom_viols},
        )
    )

    # 2. SOL-BND: Explicit variable bounds directly on CanonicalInstance (using exact Fraction diff)
    bnd_max_viol = 0.0
    bnd_viols: list[str] = []
    for coord, var in instance.variables.items():
        rval = raw_exact[coord]
        lbl = format_var_coord(coord)
        if var.lower is not None and rval < var.lower:
            v = float(var.lower - rval)
            bnd_max_viol = max(bnd_max_viol, v)
            if v > tol.primal_tol:
                bnd_viols.append(f"lower_bound:{lbl}={float(rval)} < {format_rational(var.lower)} (viol={v:.3e})")
        if var.upper is not None and rval > var.upper:
            v = float(rval - var.upper)
            bnd_max_viol = max(bnd_max_viol, v)
            if v > tol.primal_tol:
                bnd_viols.append(f"upper_bound:{lbl}={float(rval)} > {format_rational(var.upper)} (viol={v:.3e})")
    violations.extend(bnd_viols)
    checks.append(
        SolutionCheckItem(
            check_id="SOL-BND",
            passed=(len(bnd_viols) == 0),
            max_violation=bnd_max_viol,
            exact_zero_violation=(bnd_max_viol == 0.0),
            details={"violations": bnd_viols},
        )
    )

    # 3. SOL-CON: All MIR constraints directly on CanonicalInstance (exact Fraction residual)
    con_max_viol = 0.0
    con_viols: list[str] = []
    for con in instance.constraints:
        lhs = eval_affine(con.expr, raw_exact)
        if con.relation == "le":
            viol_frac = max(Fraction(0), lhs)
        elif con.relation == "ge":
            viol_frac = max(Fraction(0), -lhs)
        else:
            viol_frac = abs(lhs)
        viol_f = float(viol_frac)
        con_max_viol = max(con_max_viol, viol_f)
        if viol_f > tol.primal_tol:
            lbl = f"{con.id}[{','.join(con.key)}]" if con.key else con.id
            con_viols.append(
                f"constraint:{lbl} (lhs={float(lhs):.6g} !{con.relation} 0, viol={viol_f:.3e})"
            )
    violations.extend(con_viols)
    checks.append(
        SolutionCheckItem(
            check_id="SOL-CON",
            passed=(len(con_viols) == 0),
            max_violation=con_max_viol,
            exact_zero_violation=(con_max_viol == 0.0),
            details={"checked_constraints": len(instance.constraints), "violations": con_viols},
        )
    )

    # 4. SOL-OBJ: Recompute MIR objective independently and compare against solver_result.objective_value
    recomputed_raw = eval_affine(instance.objective.expr, raw_exact)
    recomputed_float = float(recomputed_raw)
    obj_viols: list[str] = []
    obj_diff = 0.0
    if solver_result.objective_value is None or not math.isfinite(solver_result.objective_value):
        obj_viols.append("missing_or_nonfinite_solver_objective")
        obj_diff = float("inf")
    else:
        obj_diff = abs(recomputed_float - solver_result.objective_value)
        allowed = max(tol.objective_tol, tol.relative_objective_tol * max(1.0, abs(recomputed_float)))
        if obj_diff > allowed:
            obj_viols.append(
                f"objective_mismatch: solver={solver_result.objective_value:.12g} vs "
                f"recomputed={recomputed_float:.12g} (diff={obj_diff:.3e} > {allowed:.3e})"
            )
    violations.extend(obj_viols)
    checks.append(
        SolutionCheckItem(
            check_id="SOL-OBJ",
            passed=(len(obj_viols) == 0),
            max_violation=obj_diff if math.isfinite(obj_diff) else 0.0,
            exact_zero_violation=(obj_diff == 0.0),
            details={
                "solver_objective": solver_result.objective_value,
                "recomputed_objective": recomputed_float,
                "violations": obj_viols,
            },
        )
    )

    # 5. SOL-GAP: Verify optimality claim is not exaggerated when MIP gap exceeds threshold
    gap_exceeds_accepted = False
    if solver_result.status == SolverStatus.OPTIMAL and solver_result.mip_rel_gap is not None:
        gap_ok = solver_result.mip_rel_gap <= tol.max_accepted_mip_rel_gap
        if not gap_ok:
            gap_exceeds_accepted = True
            caveats.append(
                f"Solver reported OPTIMAL but MIP relative gap ({solver_result.mip_rel_gap:.3e}) exceeds "
                f"accepted threshold ({tol.max_accepted_mip_rel_gap:.3e}); downgraded from optimal."
            )
        checks.append(
            SolutionCheckItem(
                check_id="SOL-GAP",
                passed=gap_ok,
                max_violation=max(0.0, solver_result.mip_rel_gap - tol.max_accepted_mip_rel_gap),
                exact_zero_violation=(solver_result.mip_rel_gap == 0.0),
                details={
                    "mip_rel_gap": solver_result.mip_rel_gap,
                    "mip_abs_gap": solver_result.mip_abs_gap,
                    "dual_bound": solver_result.dual_bound,
                    "max_accepted_mip_rel_gap": tol.max_accepted_mip_rel_gap,
                },
            )
        )

    # 6. Exact rational reconstruction & evaluate_canonical check
    snapped = _build_snapped_assignment(instance, float_assignment, tol)
    snapped_eval = evaluate_canonical(instance, snapped)
    if snapped_eval.feasible:
        best_exact_assignment = snapped
        exact_rational_feasible = True
        recomputed_mir_obj_exact = format_rational(snapped_eval.objective) if snapped_eval.objective is not None else None
    else:
        raw_eval = evaluate_canonical(instance, raw_exact)
        if raw_eval.feasible:
            best_exact_assignment = raw_exact
            exact_rational_feasible = True
            recomputed_mir_obj_exact = format_rational(raw_eval.objective) if raw_eval.objective is not None else None
        else:
            best_exact_assignment = snapped
            exact_rational_feasible = False
            recomputed_mir_obj_exact = None
            caveats.append(
                "Primal vector satisfies MIR within numerical tolerances, but reconstructed rational vector "
                "does not have exact zero residual."
            )

    # 7. Independent PSIR business-rule, objective & observation verification (when PSIR provided)
    business_decision: dict[str, Any] | None = None
    derived_observations: dict[str, Any] | None = None
    recomputed_psir_obj_exact: str | None = None
    reported_business_obj_exact: str | None = None
    objective_contract: str | None = None
    value_matches_mir: bool | None = None

    if psir is not None and decision_mapping is not None:
        business_decision, cand_obs, map_errors = map_mir_solution_to_business_decision(
            instance, psir, decision_mapping, best_exact_assignment
        )
        checks.append(
            SolutionCheckItem(
                check_id="SOL-PSIR-MAP",
                passed=(len(map_errors) == 0),
                max_violation=float(len(map_errors)),
                exact_zero_violation=(len(map_errors) == 0),
                details={"errors": map_errors},
            )
        )
        violations.extend(map_errors)

        if not map_errors:
            try:
                oracle_eval = evaluate_psir_decision(psir, business_decision)
            except (UnconfirmedSpecificationError, UnsupportedContractError, ValueError) as exc:
                err_msg = f"psir_oracle_error:{exc}"
                violations.append(err_msg)
                checks.append(
                    SolutionCheckItem(
                        check_id="SOL-PSIR-RULES",
                        passed=False,
                        max_violation=1.0,
                        exact_zero_violation=False,
                        details={"error": str(exc)},
                    )
                )
            else:
                # SOL-PSIR-RULES
                psir_rule_ok = oracle_eval.feasible
                if not psir_rule_ok:
                    violations.append(f"psir_rule_violations:{oracle_eval.violations}")
                checks.append(
                    SolutionCheckItem(
                        check_id="SOL-PSIR-RULES",
                        passed=psir_rule_ok,
                        max_violation=float(len(oracle_eval.violations)),
                        exact_zero_violation=psir_rule_ok,
                        details={"violated_requirements": oracle_eval.violations},
                    )
                )

                # SOL-PSIR-OBJ: Align strictly with PSIR objective contract
                # - "value_equivalent": require_reported_value=True (or epigraph) -> enforce kappa * J_MIR == J_PSIR
                # - "preference_only":  require_reported_value=False -> accept preference-equivalent MIR while
                #   authoritatively reporting business objective recomputed from PSIR exact oracle.
                if oracle_eval.feasible and oracle_eval.objective is not None:
                    recomputed_psir_obj_exact = format_rational(oracle_eval.objective)
                    reported_business_obj_exact = recomputed_psir_obj_exact
                    require_val = bool(psir.get("objective", {}).get("require_reported_value", False))
                    enforce_value_eq = require_val or (objective_regime == "epigraph")
                    objective_contract = "value_equivalent" if enforce_value_eq else "preference_only"

                    # Consistent across formal/behavioral/solver: kappa * J_MIR == J_PSIR
                    kappa_f = float(objective_unit_scale)
                    scaled_mir_f = kappa_f * recomputed_float
                    psir_f = float(oracle_eval.objective)
                    allowed_obj = max(
                        tol.objective_tol,
                        tol.relative_objective_tol * max(1.0, abs(psir_f)),
                    )

                    if objective_regime == "epigraph":
                        # Under epigraph: at feasible point, min requires kappa*mir_obj >= psir_obj
                        # (max: kappa*mir_obj <= psir_obj); at optimal point, they must agree within tolerance.
                        if solver_result.status == SolverStatus.OPTIMAL and not gap_exceeds_accepted:
                            psir_obj_diff = abs(scaled_mir_f - psir_f)
                            value_matches_mir = psir_obj_diff <= allowed_obj
                        else:
                            if instance.objective.sense == "min":
                                psir_obj_diff = max(0.0, psir_f - scaled_mir_f)
                            else:
                                psir_obj_diff = max(0.0, scaled_mir_f - psir_f)
                            value_matches_mir = psir_obj_diff <= allowed_obj
                    else:
                        psir_obj_diff = abs(scaled_mir_f - psir_f)
                        value_matches_mir = psir_obj_diff <= allowed_obj

                    exact_value_match = (
                        exact_rational_feasible
                        and snapped_eval is not None
                        and (objective_unit_scale * snapped_eval.objective == oracle_eval.objective)
                    )

                    if enforce_value_eq:
                        psir_obj_ok = value_matches_mir
                        if not psir_obj_ok:
                            violations.append(
                                f"psir_objective_mismatch: kappa*mir={scaled_mir_f:.12g} vs "
                                f"psir={psir_f:.12g} (kappa={format_rational(objective_unit_scale)}, "
                                f"diff={psir_obj_diff:.3e})"
                            )
                    else:
                        # Preference-only contract: MIR was formally proved preference-equivalent (PO-OBJ-PREF);
                        # do NOT reject on raw objective transform (e.g. a*f(x)+b), and report authoritative PSIR value.
                        psir_obj_ok = True
                        if not value_matches_mir:
                            raw_mir_disp = recomputed_mir_obj_exact if recomputed_mir_obj_exact is not None else f"{recomputed_float:.12g}"
                            caveats.append(
                                f"Objective contract is 'preference_only': MIR optimized a preference-equivalent "
                                f"raw objective ({raw_mir_disp} vs PSIR "
                                f"{recomputed_psir_obj_exact}); authoritative business objective is reported from PSIR "
                                f"({reported_business_obj_exact})."
                            )

                    checks.append(
                        SolutionCheckItem(
                            check_id="SOL-PSIR-OBJ",
                            passed=psir_obj_ok,
                            max_violation=psir_obj_diff if enforce_value_eq else 0.0,
                            exact_zero_violation=exact_value_match if enforce_value_eq else True,
                            details={
                                "contract": objective_contract,
                                "regime": objective_regime,
                                "psir_objective_exact": recomputed_psir_obj_exact,
                                "reported_business_objective_exact": reported_business_obj_exact,
                                "unit_scale": format_rational(objective_unit_scale),
                                "scaled_mir_objective_float": scaled_mir_f,
                                "psir_objective_float": psir_f,
                                "mir_objective_float": recomputed_float,
                                "raw_value_diff": psir_obj_diff,
                                "objective_value_matches_mir": value_matches_mir,
                            },
                        )
                    )

                # SOL-PSIR-OBS: Derived observations (e.g. stock_end_kg in inventory)
                if oracle_eval.feasible and oracle_eval.observations:
                    derived_observations = {
                        obs_id: (
                            {k: format_rational(v) for k, v in obs_val.items()}
                            if isinstance(obs_val, dict)
                            else format_rational(obs_val)
                        )
                        for obs_id, obs_val in oracle_eval.observations.items()
                    }
                    obs_max_viol = 0.0
                    obs_viols: list[str] = []
                    for obs_id, expected_map in oracle_eval.observations.items():
                        if obs_id in cand_obs and isinstance(expected_map, dict):
                            for k, exp_val in expected_map.items():
                                if k not in cand_obs[obs_id]:
                                    obs_viols.append(f"missing_observation_coord:{obs_id}[{k}]")
                                    continue
                                diff = float(abs(cand_obs[obs_id][k] - exp_val))
                                obs_max_viol = max(obs_max_viol, diff)
                                if diff > tol.primal_tol:
                                    obs_viols.append(
                                        f"observation_mismatch:{obs_id}[{k}] "
                                        f"mir={format_rational(cand_obs[obs_id][k])} vs "
                                        f"oracle={format_rational(exp_val)}"
                                    )
                    violations.extend(obs_viols)
                    checks.append(
                        SolutionCheckItem(
                            check_id="SOL-PSIR-OBS",
                            passed=(len(obs_viols) == 0),
                            max_violation=obs_max_viol,
                            exact_zero_violation=(obs_max_viol == 0.0),
                            details={"violations": obs_viols},
                        )
                    )

    # --- Final honest status decision ---
    primal_checks_ok = all(c.passed for c in checks if c.check_id != "SOL-GAP")
    if not primal_checks_ok or violations:
        final_status = SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
    elif solver_result.status == SolverStatus.OPTIMAL and not gap_exceeds_accepted:
        final_status = SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    else:
        final_status = SolutionVerificationStatus.VERIFIED_FEASIBLE_NOT_OPTIMAL
        if solver_result.status == SolverStatus.FEASIBLE_SUBOPTIMAL:
            caveats.append(
                "Primal solution independently verified feasible, but solver did not prove optimality."
            )

    return SolutionVerificationReport(
        status=final_status,
        mir_model_id=instance.model_id,
        mir_sha256=compiled.source_mir_sha256,
        compiled_sha256=compiled.compiled_sha256,
        psir_id=psir_id,
        psir_sha256=psir_sha,
        solver_status=solver_result.status,
        solver_objective=solver_result.objective_value,
        recomputed_mir_objective_float=recomputed_float,
        recomputed_mir_objective_exact=recomputed_mir_obj_exact,
        recomputed_psir_objective_exact=recomputed_psir_obj_exact,
        reported_business_objective_exact=reported_business_obj_exact,
        objective_contract=objective_contract,
        objective_value_matches_mir=value_matches_mir,
        objective_unit_scale=format_rational(objective_unit_scale),
        exact_rational_feasible=exact_rational_feasible,
        business_decision=business_decision,
        derived_observations=derived_observations,
        tolerances=tol,
        checks=checks,
        violations=violations,
        caveats=caveats,
    )
