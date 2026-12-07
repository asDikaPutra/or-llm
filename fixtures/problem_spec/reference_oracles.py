"""Exact reference evaluations for the Phase 3 fixtures."""

from fractions import Fraction
from itertools import product
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent
RATIONAL = re.compile(r"(0|-?[1-9][0-9]*)(/[1-9][0-9]*)?")


class UnconfirmedSpecification(ValueError):
    """A draft has no confirmed interpretation for verification."""


def rational(value):
    if not isinstance(value, str) or not RATIONAL.fullmatch(value):
        raise ValueError(f"Expected an exact rational string, got {value!r}")
    return Fraction(value)


def total_map(values, labels):
    if not isinstance(values, dict) or values.keys() != set(labels):
        raise ValueError("Decision map must cover exactly the declared labels")
    return {key: rational(value) for key, value in values.items()}


def assignment_grid(rows, workers, shifts):
    if not isinstance(rows, list):
        raise ValueError("Assignments must be a list of tuple records")
    grid = dict.fromkeys(product(workers, shifts), Fraction(0))
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {"key", "value"}:
            raise ValueError("Assignment records must contain key and value")
        if not isinstance(row["key"], list) or not all(isinstance(label, str) for label in row["key"]):
            raise ValueError("Assignment keys must be lists of labels")
        key = tuple(row["key"])
        if key not in grid or key in seen:
            raise ValueError(f"Unknown or repeated assignment: {key!r}")
        grid[key] = rational(row["value"])
        seen.add(key)
    return grid


def production(data, decision):
    quantities = total_map(decision["quantity_kg"], data["products"])
    hours_used = dict.fromkeys(data["resources"], Fraction(0))
    for item, amount in quantities.items():
        for resource, hours in data["hours_per_kg"][item].items():
            hours_used[resource] += amount * rational(hours)
    checks = {
        "nonnegative_quantity": all(amount >= 0 for amount in quantities.values()),
        "within_product_limit": all(
            amount <= rational(data["max_output_kg"][item])
            for item, amount in quantities.items()
        ),
        "within_resource_capacity": all(
            used <= rational(data["capacity_hours"][resource])
            for resource, used in hours_used.items()
        ),
    }
    if not all(checks.values()):
        return checks, None, {}

    margin = sum(
        amount * rational(data["margin_idr_per_kg"][item])
        for item, amount in quantities.items()
    )
    return checks, margin, {}


def shift_assignment(data, decision):
    workers, shifts = data["workers"], data["shifts"]
    grid = assignment_grid(decision["assignment_share"], workers, shifts)
    checks = {
        "whole_assignment": all(share in (0, 1) for share in grid.values()),
        "worker_available": all(
            share == 0 or shift in data["available_shifts"][worker]
            for (worker, shift), share in grid.items()
        ),
        "one_worker_per_shift": all(
            sum(grid[worker, shift] for worker in workers) == 1 for shift in shifts
        ),
        "at_most_one_shift": all(
            sum(grid[worker, shift] for shift in shifts) <= 1 for worker in workers
        ),
    }
    if not all(checks.values()):
        return checks, None, {}

    cost = sum(
        rational(data["fee_idr"][worker][shift])
        for (worker, shift), share in grid.items()
        if share == 1
    )
    return checks, cost, {}


def inventory(data, decision):
    periods = data["periods"]
    orders = total_map(decision["order_kg"], periods)
    slots = total_map(decision["slot_open"], periods)
    checks = {
        "nonnegative_order": all(amount >= 0 for amount in orders.values()),
        "binary_slot": all(status in (0, 1) for status in slots.values()),
        "closed_slot_has_no_order": all(
            slots[period] != 0 or orders[period] == 0 for period in periods
        ),
        "within_order_capacity": all(
            orders[period] <= rational(data["capacity_kg"][period])
            for period in periods
        ),
    }

    stock = rational(data["initial_stock_kg"])
    remaining = {}
    for period in periods:
        available = stock + orders[period]
        demand = rational(data["demand_kg"][period])
        if available < demand:
            break
        stock = available - demand
        remaining[period] = stock

    checks["demand_satisfied_on_time"] = len(remaining) == len(periods)
    if not all(checks.values()):
        return checks, None, {}

    cost = Fraction(0)
    for period in periods:
        if slots[period] == 1:
            cost += rational(data["setup_idr"][period])
        cost += orders[period] * rational(data["purchase_idr_per_kg"][period])
        cost += remaining[period] * rational(data["holding_idr_per_kg"][period])
    return checks, cost, {"stock_end_kg": remaining}


CONTRACTS = {
    "production": (production, "total_margin", {"quantity_kg"}),
    "shift_assignment": (shift_assignment, "total_shift_fee", {"assignment_share"}),
    "inventory": (inventory, "total_inventory_cost", {"order_kg", "slot_open"}),
}


def evaluate(specification, decision):
    if specification["problem_spec_version"] != "0.1.0" or specification["scope"]["mode"] != "fixed_instance":
        raise ValueError("Unsupported problem specification version or scope")
    if (
        specification["baseline"]["status"] != "confirmed"
        or any(item["status"] != "confirmed" for item in specification["assumptions"])
        or any(item["status"] == "open" for item in specification["open_questions"])
    ):
        raise UnconfirmedSpecification(specification["problem_id"])

    contract = specification["contract"]
    if contract not in CONTRACTS:
        raise ValueError(f"Unsupported reference contract: {contract!r}")
    oracle, metric, fields = CONTRACTS[contract]
    if not isinstance(decision, dict) or decision.keys() != fields:
        raise ValueError(f"Expected decision fields {sorted(fields)}")
    if specification["objective"]["metric"] != metric:
        raise ValueError(f"Expected objective metric {metric!r} for contract {contract!r}")

    checks, objective, observations = oracle(specification["data"], decision)
    requirement_ids = {item["rule"]: item["id"] for item in specification["requirements"]}
    if (
        requirement_ids.keys() != checks.keys()
        or len(requirement_ids) != len(specification["requirements"])
        or len(set(requirement_ids.values())) != len(requirement_ids)
    ):
        raise ValueError("Requirement IDs must uniquely identify all oracle checks")
    violations = sorted(requirement_ids[rule] for rule, passed in checks.items() if not passed)
    return {
        "feasible": not violations,
        "violations": violations,
        "objective": str(objective) if objective is not None else None,
        "observations": {
            name: {key: str(value) for key, value in values.items()}
            for name, values in observations.items()
        },
    }


def preference(direction, left, right):
    if not left["feasible"] or not right["feasible"]:
        raise ValueError("Objective comparisons require two feasible decisions")
    if direction not in {"min", "max"}:
        raise ValueError(f"Unknown objective direction: {direction!r}")
    a, b = rational(left["objective"]), rational(right["objective"])
    if a == b:
        return "tie"
    return "prefer_left" if (a > b) == (direction == "max") else "prefer_right"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_examples():
    suite = read_json(ROOT / "verification.json")
    assert suite["verification_spec_version"] == "0.1.0"
    cases = comparisons = 0
    for profile in suite["profiles"]:
        reference = profile["problem"]
        specification = read_json(ROOT / reference["file"])
        assert (reference["problem_id"], reference["revision"], reference["instance_id"]) == (
            specification["problem_id"], specification["revision"], specification["scope"]["instance_id"]
        ), profile["id"]
        assert profile["oracle"] == {
            "id": f'{specification["contract"]}_reference', "version": "0.1.0"
        }, profile["id"]
        outputs = {}
        for case in profile["cases"]:
            actual = evaluate(specification, case["decision"])
            expected = case["expected"]
            assert actual == {**expected, "violations": sorted(expected["violations"])}, (case["id"], actual)
            assert case["id"] not in outputs, case["id"]
            outputs[case["id"]] = actual
            cases += 1
        for pair in profile["preferences"]:
            actual = preference(
                specification["objective"]["direction"], outputs[pair["left"]], outputs[pair["right"]]
            )
            assert actual == pair["expected"], (pair["id"], actual)
            comparisons += 1

    draft = read_json(ROOT / "inventory.json")
    draft["open_questions"] = [{
        "id": "INV-Q1",
        "status": "open",
        "question": "Apakah pesanan tersedia pada periode yang sama atau periode berikutnya?",
    }]
    try:
        evaluate(draft, {"order_kg": {"P1": "2", "P2": "4"}, "slot_open": {"P1": "1", "P2": "1"}})
    except UnconfirmedSpecification:
        pass
    else:
        raise AssertionError("Open clarification must block the reference result")

    print(f"Oracle checks passed for {cases} decisions, {comparisons} preferences, and the open clarification.")


if __name__ == "__main__":
    check_examples()
