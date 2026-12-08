"""Auxiliary variable classification and quantifier-free witness extraction.

Implements the 5-tier reduction hierarchy from docs/formal_verification_protocol.md §1.2:
1. direct_qf (Y = empty)
2. triangular_witness (automatic acyclic affine equality chain y = g(x))
3. declared_witness (explicit witness expressions supplied in verification profile)
4. finite_expansion (small discrete domain |D_Y| <= limit)
5. quantified_qe (fallback to quantified LRA/LIA/LIRA)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Mapping

from mmve.mir.analyzer import AffineExpr, CanonicalInstance, VarCoord


@dataclass(frozen=True)
class WitnessPlan:
    """Result of auxiliary variable analysis for PO-COMP / epigraph attainability."""

    strategy: str  # direct_qf | triangular_witness | declared_witness | finite_expansion | quantified_qe
    primary_coords: tuple[VarCoord, ...]
    aux_coords: tuple[VarCoord, ...]
    witness_exprs: dict[VarCoord, AffineExpr] = field(default_factory=dict)
    finite_domains: dict[VarCoord, tuple[Fraction, ...]] = field(default_factory=dict)
    total_finite_combinations: int = 0


def _substitute_affine(expr: AffineExpr, substitutions: Mapping[VarCoord, AffineExpr]) -> AffineExpr:
    """Substitute known affine expressions for coordinates inside expr."""
    acc = AffineExpr(constant=expr.constant)
    for coord, coeff in expr.coeffs:
        if coord in substitutions:
            acc = acc + substitutions[coord].scale(coeff)
        else:
            acc = acc + AffineExpr.from_parts(Fraction(0), {coord: coeff})
    return acc


def extract_triangular_witness(
    instance: CanonicalInstance,
    primary_coords: set[VarCoord],
    aux_coords: set[VarCoord],
) -> dict[VarCoord, AffineExpr] | None:
    """Attempt acyclic triangular affine equality elimination for all auxiliary coordinates.

    Returns {aux_coord: affine_expr_in_primary_coords} if every auxiliary coordinate
    is uniquely solved via equality constraints, else None.
    """
    if not aux_coords:
        return {}

    eq_constraints = [c for c in instance.constraints if c.relation == "eq"]
    resolved: dict[VarCoord, AffineExpr] = {}
    remaining = set(aux_coords)

    progressed = True
    while remaining and progressed:
        progressed = False
        for con in eq_constraints:
            cmap = con.expr.coeff_map()
            unresolved_in_row = [coord for coord in cmap if coord in remaining]
            if len(unresolved_in_row) != 1:
                continue
            target = unresolved_in_row[0]
            coeff_target = cmap[target]
            if coeff_target == 0:
                continue

            # Solve coeff_target * target + rest == 0  =>  target = -rest / coeff_target
            rest_coeffs = {k: v for k, v in cmap.items() if k != target}
            rest_expr = AffineExpr.from_parts(con.expr.constant, rest_coeffs)
            solved_raw = (-rest_expr).scale(Fraction(1, 1) / coeff_target)
            solved = _substitute_affine(solved_raw, resolved)

            # Confirm solved expression depends only on primary_coords
            if any(c not in primary_coords for c, _ in solved.coeffs):
                continue

            resolved[target] = solved
            remaining.remove(target)
            progressed = True
            break

    if remaining:
        return None
    return resolved


def plan_auxiliary_reduction(
    instance: CanonicalInstance,
    primary_coords: set[VarCoord],
    aux_coords: set[VarCoord],
    *,
    declared_witness: dict[VarCoord, AffineExpr] | None = None,
    finite_expansion_limit: int = 64,
) -> WitnessPlan:
    """Select the highest-priority valid auxiliary reduction strategy."""
    p_sorted = tuple(sorted(primary_coords))
    a_sorted = tuple(sorted(aux_coords))

    # Tier 1: No auxiliary variables
    if not aux_coords:
        return WitnessPlan(strategy="direct_qf", primary_coords=p_sorted, aux_coords=())

    # Tier 2: Automatic triangular equality elimination
    tri = extract_triangular_witness(instance, primary_coords, aux_coords)
    if tri is not None:
        return WitnessPlan(
            strategy="triangular_witness",
            primary_coords=p_sorted,
            aux_coords=a_sorted,
            witness_exprs=tri,
        )

    # Tier 3: Explicitly declared affine witness
    if declared_witness is not None and set(declared_witness.keys()) == aux_coords:
        return WitnessPlan(
            strategy="declared_witness",
            primary_coords=p_sorted,
            aux_coords=a_sorted,
            witness_exprs=dict(declared_witness),
        )

    # Tier 4: Small finite discrete domain expansion
    finite_domains: dict[VarCoord, tuple[Fraction, ...]] = {}
    total_combos = 1
    can_expand = True
    for coord in a_sorted:
        var = instance.variables[coord]
        if var.domain == "binary":
            vals = [Fraction(0), Fraction(1)]
            if var.lower is not None:
                vals = [v for v in vals if v >= var.lower]
            if var.upper is not None:
                vals = [v for v in vals if v <= var.upper]
            finite_domains[coord] = tuple(vals)
            total_combos *= max(len(vals), 1)
        elif var.domain == "integer" and var.lower is not None and var.upper is not None:
            # Compute exact integer range [ceil(lower), floor(upper)]
            low_int = int(-(-var.lower.numerator // var.lower.denominator))
            high_int = int(var.upper.numerator // var.upper.denominator)
            count = max(0, high_int - low_int + 1)
            if count > finite_expansion_limit or total_combos * max(count, 1) > finite_expansion_limit:
                can_expand = False
                break
            finite_domains[coord] = tuple(Fraction(k) for k in range(low_int, high_int + 1))
            total_combos *= max(count, 1)
        else:
            can_expand = False
            break
        if total_combos > finite_expansion_limit:
            can_expand = False
            break

    if can_expand and total_combos <= finite_expansion_limit:
        return WitnessPlan(
            strategy="finite_expansion",
            primary_coords=p_sorted,
            aux_coords=a_sorted,
            finite_domains=finite_domains,
            total_finite_combinations=total_combos,
        )

    # Tier 5: Quantified LRA/LIA/LIRA fallback
    return WitnessPlan(strategy="quantified_qe", primary_coords=p_sorted, aux_coords=a_sorted)
