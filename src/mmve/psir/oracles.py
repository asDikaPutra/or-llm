"""Independent exact-rational domain oracles for PSIR 0.1.0 contracts.

Anti-tautology invariant: oracles evaluate business decisions directly against
PSIR data and business rules using fractions.Fraction — never touching MIR ASTs
or optimization solvers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from itertools import product
from typing import Any, Callable

from mmve.types import parse_rational


class UnconfirmedSpecificationError(ValueError):
    """Raised when attempting oracle evaluation on an unconfirmed PSIR baseline."""


class UnsupportedContractError(KeyError):
    """Raised when a PSIR contract has no registered independent oracle."""


@dataclass(frozen=True)
class OracleEvaluation:
    """Exact oracle result for one business decision under a PSIR contract."""

    feasible: bool
    violations: list[str]
    objective: Fraction | None
    observations: dict[str, Any] = field(default_factory=dict)


OracleFn = Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, bool], Fraction | None, dict[str, Any]]]


def _total_map(values: Any, labels: list[str]) -> dict[str, Fraction]:
    if not isinstance(values, dict) or set(values.keys()) != set(labels):
        raise ValueError(f"Decision map must cover exactly labels {labels!r}")
    return {
        k: (parse_rational(v) if isinstance(v, str) else Fraction(v))
        for k, v in values.items()
    }


def _assignment_grid(rows: Any, workers: list[str], shifts: list[str]) -> dict[tuple[str, str], Fraction]:
    if not isinstance(rows, list):
        raise ValueError("Assignments must be a list of tuple records")
    grid = dict.fromkeys(product(workers, shifts), Fraction(0))
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict) or set(row.keys()) != {"key", "value"}:
            raise ValueError("Assignment record must contain exactly 'key' and 'value'")
        raw_key = row["key"]
        if not isinstance(raw_key, list) or len(raw_key) != 2 or not all(isinstance(x, str) for x in raw_key):
            raise ValueError("Assignment key must be a 2-element list of strings")
        key = (raw_key[0], raw_key[1])
        if key not in grid or key in seen:
            raise ValueError(f"Unknown or repeated assignment tuple: {key!r}")
        raw_val = row["value"]
        grid[key] = parse_rational(raw_val) if isinstance(raw_val, str) else Fraction(raw_val)
        seen.add(key)
    return grid


def _oracle_production(
    data: dict[str, Any],
    decision: dict[str, Any],
) -> tuple[dict[str, bool], Fraction | None, dict[str, Any]]:
    quantities = _total_map(decision["quantity_kg"], data["products"])
    hours_used = dict.fromkeys(data["resources"], Fraction(0))
    for item, amount in quantities.items():
        for resource, hours in data["hours_per_kg"][item].items():
            hours_used[resource] += amount * parse_rational(hours)

    checks = {
        "nonnegative_quantity": all(amount >= 0 for amount in quantities.values()),
        "within_product_limit": all(
            amount <= parse_rational(data["max_output_kg"][item])
            for item, amount in quantities.items()
        ),
        "within_resource_capacity": all(
            used <= parse_rational(data["capacity_hours"][resource])
            for resource, used in hours_used.items()
        ),
    }
    if not all(checks.values()):
        return checks, None, {}
    margin = sum(
        (amount * parse_rational(data["margin_idr_per_kg"][item]) for item, amount in quantities.items()),
        Fraction(0),
    )
    return checks, margin, {}


def _oracle_shift_assignment(
    data: dict[str, Any],
    decision: dict[str, Any],
) -> tuple[dict[str, bool], Fraction | None, dict[str, Any]]:
    workers, shifts = data["workers"], data["shifts"]
    grid = _assignment_grid(decision["assignment_share"], workers, shifts)
    checks = {
        "whole_assignment": all(share in (0, 1) for share in grid.values()),
        "worker_available": all(
            share == 0 or shift in data["available_shifts"][worker]
            for (worker, shift), share in grid.items()
        ),
        "one_worker_per_shift": all(
            sum((grid[worker, shift] for worker in workers), Fraction(0)) == 1
            for shift in shifts
        ),
        "at_most_one_shift": all(
            sum((grid[worker, shift] for shift in shifts), Fraction(0)) <= 1
            for worker in workers
        ),
    }
    if not all(checks.values()):
        return checks, None, {}
    cost = sum(
        (
            parse_rational(data["fee_idr"][worker][shift])
            for (worker, shift), share in grid.items()
            if share == 1
        ),
        Fraction(0),
    )
    return checks, cost, {}


def _oracle_inventory(
    data: dict[str, Any],
    decision: dict[str, Any],
) -> tuple[dict[str, bool], Fraction | None, dict[str, Any]]:
    periods = data["periods"]
    orders = _total_map(decision["order_kg"], periods)
    slots = _total_map(decision["slot_open"], periods)
    checks = {
        "nonnegative_order": all(amount >= 0 for amount in orders.values()),
        "binary_slot": all(status in (0, 1) for status in slots.values()),
        "closed_slot_has_no_order": all(
            slots[p] != 0 or orders[p] == 0 for p in periods
        ),
        "within_order_capacity": all(
            orders[p] <= parse_rational(data["capacity_kg"][p]) for p in periods
        ),
    }
    stock = parse_rational(data["initial_stock_kg"])
    remaining: dict[str, Fraction] = {}
    demand_ok = True
    for p in periods:
        stock = stock + orders[p] - parse_rational(data["demand_kg"][p])
        if stock < 0:
            demand_ok = False
        remaining[p] = stock
    checks["demand_satisfied_on_time"] = demand_ok

    if not all(checks.values()):
        return checks, None, {}

    total_cost = sum(
        (
            parse_rational(data["setup_idr"][p]) * slots[p]
            + parse_rational(data["purchase_idr_per_kg"][p]) * orders[p]
            + parse_rational(data["holding_idr_per_kg"][p]) * remaining[p]
            for p in periods
        ),
        Fraction(0),
    )
    return checks, total_cost, {"stock_end_kg": remaining}


ORACLE_REGISTRY: dict[str, OracleFn] = {
    "production": _oracle_production,
    "shift_assignment": _oracle_shift_assignment,
    "inventory": _oracle_inventory,
}


def register_oracle(contract: str, fn: OracleFn) -> None:
    """Register an independent domain oracle for a PSIR contract."""
    ORACLE_REGISTRY[contract] = fn


def is_psir_confirmed(psir: dict[str, Any]) -> bool:
    """Return True iff PSIR baseline, all assumptions, and all open_questions are confirmed/resolved."""
    baseline = psir.get("baseline", {})
    if baseline.get("status") != "confirmed":
        return False
    if any(a.get("status") != "confirmed" for a in psir.get("assumptions", [])):
        return False
    if any(q.get("status") != "resolved" for q in psir.get("open_questions", [])):
        return False
    return True


def evaluate_psir_decision(psir: dict[str, Any], decision: dict[str, Any]) -> OracleEvaluation:
    """Evaluate a business decision against a confirmed PSIR using its registered or declarative oracle."""
    if not is_psir_confirmed(psir):
        raise UnconfirmedSpecificationError(
            "Specification has unconfirmed baseline, proposed assumption, or open question"
        )
    contract = psir["contract"]
    if contract == "declarative":
        from mmve.psir.declarative import evaluate_declarative_psir_raw

        rule_checks, objective, observations = evaluate_declarative_psir_raw(psir, decision)
    elif contract in ORACLE_REGISTRY:
        rule_checks, objective, observations = ORACLE_REGISTRY[contract](psir["data"], decision)
    else:
        raise UnsupportedContractError(f"Unsupported PSIR contract: {contract!r}")

    violations = [
        req["id"]
        for req in psir["requirements"]
        if not rule_checks.get(req["rule"], False)
    ]
    return OracleEvaluation(
        feasible=(len(violations) == 0),
        violations=violations,
        objective=objective,
        observations=observations,
    )


def compare_objective_preference(
    direction: str,
    left: Fraction,
    right: Fraction,
) -> str:
    """Compare two objective values under direction 'min' or 'max'.

    Returns one of: 'prefer_left', 'prefer_right', 'tie'.
    """
    if left == right:
        return "tie"
    if direction == "min":
        return "prefer_left" if left < right else "prefer_right"
    if direction == "max":
        return "prefer_left" if left > right else "prefer_right"
    raise ValueError(f"Unknown objective direction: {direction!r}")
