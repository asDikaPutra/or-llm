"""Exact rational evaluator for CanonicalInstance (independent of SMT backend)."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Mapping

from mmve.mir.analyzer import AffineExpr, CanonicalInstance, VarCoord
from mmve.types import format_rational, parse_rational


@dataclass(frozen=True)
class CandidateEvaluation:
    """Exact evaluation result of a candidate MIR instance on a concrete assignment."""

    feasible: bool
    objective: Fraction | None
    violations: list[str] = field(default_factory=list)
    assignment: dict[VarCoord, Fraction] = field(default_factory=dict)


def eval_affine(expr: AffineExpr, assignment: Mapping[VarCoord, Fraction]) -> Fraction:
    """Evaluate an exact rational affine expression on a full variable assignment."""
    total = expr.constant
    for coord, coeff in expr.coeffs:
        if coord not in assignment:
            raise KeyError(f"Missing variable assignment for coordinate {coord!r}")
        total += coeff * assignment[coord]
    return total


def evaluate_canonical(
    instance: CanonicalInstance,
    assignment: Mapping[VarCoord, Fraction],
) -> CandidateEvaluation:
    """Evaluate domain, explicit bounds, all affine constraints, and objective exactly."""
    missing = [coord for coord in instance.variables if coord not in assignment]
    if missing:
        raise ValueError(f"Incomplete candidate assignment; missing coordinates: {missing}")

    violations: list[str] = []

    for coord, var in instance.variables.items():
        val = assignment[coord]
        if var.domain == "binary":
            if val not in (Fraction(0), Fraction(1)):
                violations.append(f"domain:{var.id}{list(var.key)}={format_rational(val)} not in {{0,1}}")
        elif var.domain == "integer":
            if val.denominator != 1:
                violations.append(f"domain:{var.id}{list(var.key)}={format_rational(val)} not in Z")
        if var.lower is not None and val < var.lower:
            violations.append(
                f"lower:{var.id}{list(var.key)}={format_rational(val)} < {format_rational(var.lower)}"
            )
        if var.upper is not None and val > var.upper:
            violations.append(
                f"upper:{var.id}{list(var.key)}={format_rational(val)} > {format_rational(var.upper)}"
            )

    for con in instance.constraints:
        lhs = eval_affine(con.expr, assignment)
        ok = (
            lhs <= 0
            if con.relation == "le"
            else (lhs == 0 if con.relation == "eq" else lhs >= 0)
        )
        if not ok:
            violations.append(
                f"constraint:{con.id}{list(con.key)} ({format_rational(lhs)} !{con.relation} 0)"
            )

    feasible = len(violations) == 0
    obj_val = eval_affine(instance.objective.expr, assignment) if feasible else None
    return CandidateEvaluation(
        feasible=feasible,
        objective=obj_val,
        violations=violations,
        assignment=dict(assignment),
    )


def map_business_decision_to_mir(
    instance: CanonicalInstance,
    psir: dict[str, Any],
    decision_mapping: list[dict[str, Any]],
    decision: dict[str, Any],
    *,
    observations: dict[str, Any] | None = None,
    aux_values: Mapping[VarCoord, Fraction] | None = None,
) -> tuple[dict[VarCoord, Fraction] | None, list[str]]:
    """Map a PSIR business decision (+ optional observations/aux) into MIR coordinates.

    Returns (assignment, unrepresentable_violations). If a business decision places
    a nonzero value outside candidate support under `zero_outside_support`, returns
    (None, [reason]) because no MIR coordinate can represent that decision.
    """
    fields_by_id = {f["id"]: f for f in psir["decision_space"]}
    obs_by_id = {o["id"]: o for o in psir.get("observations", [])}
    assignment: dict[VarCoord, Fraction] = {}
    violations: list[str] = []

    for entry in decision_mapping:
        mode = entry["mode"]
        if mode == "auxiliary":
            var_id = entry["variable"]
            for coord in instance.variables:
                if coord[0] == var_id:
                    if aux_values and coord in aux_values:
                        assignment[coord] = aux_values[coord]
            continue

        if mode == "affine":
            from mmve.mir.mapping import expand_affine_mapping_entry

            cmaps, ref_vars, _ = expand_affine_mapping_entry(entry, psir, instance)
            field_id = entry["field"]
            fdef = fields_by_id[field_id]
            raw_val = decision[field_id]
            target_by_key: dict[tuple[str, ...], Fraction] = {}
            if fdef["shape"] == "total_map":
                for label, sval in raw_val.items():
                    target_by_key[(label,)] = parse_rational(sval) if isinstance(sval, str) else Fraction(sval)
            elif fdef["shape"] == "sparse_tuple":
                for cmap in cmaps:
                    target_by_key[cmap.key] = Fraction(0)
                for row in raw_val:
                    target_by_key[tuple(row["key"])] = (
                        parse_rational(row["value"]) if isinstance(row["value"], str) else Fraction(row["value"])
                    )

            if aux_values:
                for coord in instance.variables:
                    if coord[0] in ref_vars and coord in aux_values:
                        assignment[coord] = aux_values[coord]
                for cmap in cmaps:
                    if all(c in assignment for c, _ in cmap.terms):
                        reconstructed = cmap.offset + sum(
                            (coeff * assignment[c] for c, coeff in cmap.terms), Fraction(0)
                        )
                        expected = target_by_key.get(cmap.key, Fraction(0))
                        if reconstructed != expected:
                            violations.append(
                                f"affine_mapping_mismatch:{field_id}{list(cmap.key)} "
                                f"reconstructed={format_rational(reconstructed)} != expected={format_rational(expected)}"
                            )
            else:
                # Invertible 1-to-1 coordinate affine maps can be inverted directly for behavioral tests
                coord_usage: dict[VarCoord, int] = {}
                for cmap in cmaps:
                    for c, _ in cmap.terms:
                        coord_usage[c] = coord_usage.get(c, 0) + 1
                for cmap in cmaps:
                    if len(cmap.terms) == 1:
                        coord, coeff = cmap.terms[0]
                        if coeff != 0 and coord_usage.get(coord, 0) == 1:
                            expected = target_by_key.get(cmap.key, Fraction(0))
                            assignment[coord] = (expected - cmap.offset) / coeff
            continue

        field_id = entry["field"]
        var_id = entry["variable"]
        var_coords = [c for c in instance.variables if c[0] == var_id]
        support_keys = {c[1] for c in var_coords}

        if mode in ("direct", "zero_outside_support"):
            fdef = fields_by_id[field_id]
            raw_val = decision[field_id]
            if fdef["shape"] == "total_map":
                if not isinstance(raw_val, dict):
                    raise ValueError(f"Expected dict for total_map field {field_id!r}")
                for label, sval in raw_val.items():
                    key = (label,)
                    frac = parse_rational(sval) if isinstance(sval, str) else Fraction(sval)
                    if key in support_keys:
                        assignment[(var_id, key)] = frac
                    elif mode == "zero_outside_support":
                        if frac != 0:
                            violations.append(
                                f"outside_support:{var_id}{list(key)}={format_rational(frac)}"
                            )
                    else:
                        violations.append(f"missing_mir_coord:{var_id}{list(key)}")
            elif fdef["shape"] == "sparse_tuple":
                if not isinstance(raw_val, list):
                    raise ValueError(f"Expected list for sparse_tuple field {field_id!r}")
                for k in support_keys:
                    assignment[(var_id, k)] = Fraction(0)
                for row in raw_val:
                    key = tuple(row["key"])
                    frac = parse_rational(row["value"]) if isinstance(row["value"], str) else Fraction(row["value"])
                    if key in support_keys:
                        assignment[(var_id, key)] = frac
                    elif mode == "zero_outside_support":
                        if frac != 0:
                            violations.append(
                                f"outside_support:{var_id}{list(key)}={format_rational(frac)}"
                            )
                    else:
                        violations.append(f"missing_mir_coord:{var_id}{list(key)}")
            else:
                raise ValueError(f"Unsupported PSIR field shape: {fdef['shape']!r}")

        elif mode == "derived_observation":
            if field_id not in obs_by_id:
                raise ValueError(f"Unknown derived observation {field_id!r}")
            if observations and field_id in observations:
                obs_raw = observations[field_id]
                if isinstance(obs_raw, dict):
                    for label, sval in obs_raw.items():
                        key = (label,)
                        if key in support_keys:
                            assignment[(var_id, key)] = (
                                parse_rational(sval) if isinstance(sval, str) else Fraction(sval)
                            )
            if aux_values:
                for coord in var_coords:
                    if coord in aux_values and coord not in assignment:
                        assignment[coord] = aux_values[coord]

    if violations:
        return None, violations
    return assignment, []
