"""Dimensional and unit exponent algebra for MIR 0.1.0 (DIM-01, DIM-02)."""

from __future__ import annotations

from typing import Mapping


UnitVector = dict[str, int]


def normalize_unit(unit: Mapping[str, int]) -> UnitVector:
    """Return a normalized unit vector with zero exponents removed and sorted keys."""
    return {k: int(v) for k, v in sorted(unit.items()) if int(v) != 0}


def validate_unit_symbols(unit: Mapping[str, int], base_units: set[str]) -> list[str]:
    """Return sorted list of undeclared unit symbols used in a unit vector."""
    return sorted(sym for sym in unit if sym not in base_units)


def units_equal(left: Mapping[str, int], right: Mapping[str, int]) -> bool:
    """Return True iff two unit vectors represent the exact same dimension."""
    return normalize_unit(left) == normalize_unit(right)


def mul_units(left: Mapping[str, int], right: Mapping[str, int]) -> UnitVector:
    """Multiply two dimensional quantities by summing their unit exponents."""
    combined: dict[str, int] = dict(left)
    for sym, exp in right.items():
        combined[sym] = combined.get(sym, 0) + exp
    return normalize_unit(combined)


def div_units(left: Mapping[str, int], right: Mapping[str, int]) -> UnitVector:
    """Divide two dimensional quantities by subtracting the denominator's exponents."""
    combined: dict[str, int] = dict(left)
    for sym, exp in right.items():
        combined[sym] = combined.get(sym, 0) - exp
    return normalize_unit(combined)


def format_unit(unit: Mapping[str, int]) -> str:
    """Human-readable representation of a unit vector."""
    norm = normalize_unit(unit)
    if not norm:
        return "1"
    return " * ".join(f"{k}^{v}" if v != 1 else k for k, v in norm.items())
