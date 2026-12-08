"""Cross-domain benchmark suite for MMVE Phase 7 evaluation.

Covers:
- LP (production 2x2, production 4x3 scaled)
- IP binary (shift_assignment 3x2, shift_assignment 4x3)
- IP general integer (batch_integer with unbounded/bounded Z variables via is_int)
- MILP (inventory T=2, open_slot_zero_order T=2, inventory T=4, inventory T=8)
- Vacuous / Infeasible spec (inventory infeasible matching MIR)
- Regime 2 Epigraph (abs_dev min |x - 2| with quantified LRA)
- Equivalent-mutant controls (6 confirmed equivalent controls)
- Non-equivalent fault-injected mutants covering all 14 operators MUT-01..MUT-14
- Expected-inconclusive controls (draft PSIR, unsupported contract, unsupported MIR version, timeout, encoding mismatch)
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from fractions import Fraction
import json
from pathlib import Path
from typing import Any

from mmve import (
    BackendResult,
    GateDecision,
    apply_json_patch,
    register_oracle,
    register_psir_smt_encoder,
)
from mmve.formal.smt_encoder import (
    EncodedPSIR,
    smt_add,
    smt_and,
    smt_mul_const,
    smt_rational,
    smt_sym_name,
)
from mmve.types import parse_rational


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = REPO_ROOT / "fixtures" / "problem_spec"
MIR_DIR = REPO_ROOT / "fixtures" / "mir"
VERIFICATION_SPEC = json.loads((SPEC_DIR / "verification.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# Extra domain contracts for Phase 7 cross-domain & general-integer coverage
# ---------------------------------------------------------------------------


def _oracle_batch_integer(data: dict[str, Any], decision: dict[str, Any]):
    items = data["items"]
    counts = {
        k: (parse_rational(v) if isinstance(v, str) else Fraction(v))
        for k, v in decision["batches"].items()
    }
    if set(counts.keys()) != set(items):
        raise ValueError("Missing batch keys")
    total_weight = sum(
        (counts[i] * parse_rational(data["weight_kg"][i]) for i in items),
        Fraction(0),
    )
    checks = {
        "integer_batches": all(v.denominator == 1 for v in counts.values()),
        "nonnegative_batches": all(v >= 0 for v in counts.values()),
        "within_weight_limit": total_weight <= parse_rational(data["max_weight_kg"]),
    }
    if not all(checks.values()):
        return checks, None, {}
    value = sum(
        (counts[i] * parse_rational(data["value_idr"][i]) for i in items),
        Fraction(0),
    )
    return checks, value, {}


def _smt_batch_integer(psir: dict[str, Any], prefix: str) -> EncodedPSIR:
    data = psir["data"]
    items = data["items"]
    syms = {("batches", (i,)): smt_sym_name(f"{prefix}x", "batches", (i,)) for i in items}
    clauses: list[str] = []
    weight_terms: list[str] = []
    obj_terms: list[str] = []
    for i in items:
        v = syms[("batches", (i,))]
        clauses.append(f"(is_int {v})")
        clauses.append(f"(>= {v} 0.0)")
        weight_terms.append(smt_mul_const(parse_rational(data["weight_kg"][i]), v))
        obj_terms.append(smt_mul_const(parse_rational(data["value_idr"][i]), v))
    clauses.append(f"(<= {smt_add(weight_terms)} {smt_rational(parse_rational(data['max_weight_kg']))})")
    return EncodedPSIR(
        decision_symbols=syms,
        feasibility_formula=smt_and(clauses),
        objective_term=smt_add(obj_terms),
        observation_terms={},
        uses_int_theory=True,
    )


def _oracle_abs_dev(data: dict[str, Any], decision: dict[str, Any]):
    x = parse_rational(decision["x"]["v"])
    lo, hi = parse_rational(data["lo"]), parse_rational(data["hi"])
    target = parse_rational(data["target"])
    checks = {"in_bounds": lo <= x <= hi}
    if not checks["in_bounds"]:
        return checks, None, {}
    return checks, abs(x - target), {}


def _smt_abs_dev(psir: dict[str, Any], prefix: str) -> EncodedPSIR:
    data = psir["data"]
    x = smt_sym_name(f"{prefix}x", "x", ("v",))
    lo = smt_rational(parse_rational(data["lo"]))
    hi = smt_rational(parse_rational(data["hi"]))
    tgt = smt_rational(parse_rational(data["target"]))
    diff = f"(- {x} {tgt})"
    obj = f"(ite (>= {diff} 0.0) {diff} (- {diff}))"
    return EncodedPSIR(
        decision_symbols={("x", ("v",)): x},
        feasibility_formula=smt_and([f"(>= {x} {lo})", f"(<= {x} {hi})"]),
        objective_term=obj,
        uses_int_theory=False,
    )


def register_benchmark_contracts() -> None:
    """Register additional Phase 7 benchmark contracts (idempotent)."""
    register_oracle("batch_integer", _oracle_batch_integer)
    register_psir_smt_encoder("batch_integer", _smt_batch_integer)
    register_oracle("abs_dev_epigraph", _oracle_abs_dev)
    register_psir_smt_encoder("abs_dev_epigraph", _smt_abs_dev)


# ---------------------------------------------------------------------------
# Controlled stub backends for expected-inconclusive & encoding-mismatch tests
# ---------------------------------------------------------------------------


class SimulatedTimeoutBackend:
    def solve(self, *, logic, smt2_body, symbols, limits) -> BackendResult:
        return BackendResult(
            status="timeout",
            backend="sim_timeout",
            version="0.0",
            logic=logic,
            smt2_sha256="0" * 64,
            elapsed_ms=float(limits.timeout_ms),
            reason_unknown="simulated timeout",
        )


class SimulatedEncodingMismatchBackend:
    def solve(self, *, logic, smt2_body, symbols, limits) -> BackendResult:
        # Returns feasible (5/2, 5/2) for production -> re-validation catches bogus SAT!
        return BackendResult(
            status="sat",
            backend="sim_encoding_mismatch",
            version="0.0",
            logic=logic,
            smt2_sha256="1" * 64,
            elapsed_ms=0.5,
            model={name: Fraction(5, 2) for name, _ in symbols},
        )


# ---------------------------------------------------------------------------
# Benchmark Case Specification
# ---------------------------------------------------------------------------


@dataclass
class BenchmarkCase:
    id: str
    category: str  # "valid_baseline" | "equivalent_control" | "fault_injected" | "expected_inconclusive"
    model_class: str  # "LP" | "IP_BINARY" | "IP_GENERAL" | "MILP" | "EPIGRAPH"
    fault_class: str  # "none" | "soundness" | "completeness" | "objective_order" | "objective_value" | "derived_observation" | "static" | "inconclusive_control"
    mutation_operator: str  # "NONE" | "EQ-*" | "MUT-01".."MUT-14" | "CTRL-*"
    expected_gate: GateDecision
    psir: dict[str, Any]
    mir: dict[str, Any]
    decision_mapping: list[dict[str, Any]]
    checks: list[dict[str, Any]] | None = None
    cases: list[dict[str, Any]] = field(default_factory=list)
    preferences: list[dict[str, Any]] = field(default_factory=list)
    explicit_candidate_observations: dict[str, dict[str, Any]] | None = None
    objective_unit_scale: Fraction = Fraction(1)
    objective_regime: str = "deterministic"
    backend_override: Any = None
    expected_vacuous: bool = False
    description: str = ""


# ---------------------------------------------------------------------------
# Builders for scaled / extra baseline instances
# ---------------------------------------------------------------------------


def _build_scaled_production_4x3() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    products = ["A", "B", "C", "D"]
    resources = ["machine", "labor", "energy"]
    cap = {"machine": "20", "labor": "18", "energy": "24"}
    usage = {
        "A": {"machine": "2", "labor": "1", "energy": "3"},
        "B": {"machine": "1", "labor": "2", "energy": "2"},
        "C": {"machine": "3", "labor": "2", "energy": "1"},
        "D": {"machine": "2", "labor": "3", "energy": "2"},
    }
    limits = {"A": "6", "B": "5", "C": "4", "D": "5"}
    margins = {"A": "4000", "B": "3000", "C": "5000", "D": "4500"}

    psir = {
        "problem_spec_version": "0.1.0",
        "problem_id": "production_4x3",
        "revision": 1,
        "contract": "production",
        "scope": {"instance_id": "production_4x3_p7", "mode": "fixed_instance", "description": "4 products x 3 resources LP", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "benchmark_author"},
        "sources": [{"id": "s1", "kind": "synthetic_benchmark"}],
        "assumptions": [{"id": "P43-A1", "statement": "Continuous divisible quantities", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {
            "products": products,
            "resources": resources,
            "capacity_hours": cap,
            "hours_per_kg": usage,
            "max_output_kg": limits,
            "margin_idr_per_kg": margins,
        },
        "data_provenance": [{"pointer": "/data/products", "source_id": "s1", "transformation": "direct"}],
        "decision_space": [{"id": "quantity_kg", "shape": "total_map", "value_type": "real", "unit": "kg", "axes": ["/data/products"]}],
        "observations": [],
        "requirements": [
            {"id": "PROD-NONNEG", "rule": "nonnegative_quantity", "statement": ">= 0", "source_ids": ["s1"]},
            {"id": "PROD-LIMIT", "rule": "within_product_limit", "statement": "<= limit", "source_ids": ["s1"]},
            {"id": "PROD-CAPACITY", "rule": "within_resource_capacity", "statement": "<= capacity", "source_ids": ["s1"]},
        ],
        "objective": {
            "id": "PROD-MARGIN",
            "metric": "total_margin",
            "direction": "max",
            "unit": "idr",
            "require_reported_value": True,
            "statement": "Maximize margin",
            "source_ids": ["s1"],
        },
    }
    mir = {
        "mir_version": "0.1.0",
        "model_id": "production_4x3",
        "base_units": ["kg", "hour", "idr"],
        "sets": [
            {"id": "products", "members": products},
            {"id": "resources", "members": resources},
        ],
        "parameters": [
            {
                "id": "usage",
                "for_each": [{"set": "resources", "as": ["r"]}, {"set": "products", "as": ["i"]}],
                "unit": {"hour": 1, "kg": -1},
                "values": [{"key": [r, p], "value": usage[p][r]} for r in resources for p in products],
            },
            {
                "id": "capacity",
                "for_each": [{"set": "resources", "as": ["r"]}],
                "unit": {"hour": 1},
                "values": [{"key": [r], "value": cap[r]} for r in resources],
            },
            {
                "id": "limit",
                "for_each": [{"set": "products", "as": ["i"]}],
                "unit": {"kg": 1},
                "values": [{"key": [p], "value": limits[p]} for p in products],
            },
            {
                "id": "margin",
                "for_each": [{"set": "products", "as": ["i"]}],
                "unit": {"idr": 1, "kg": -1},
                "values": [{"key": [p], "value": margins[p]} for p in products],
            },
        ],
        "variables": [
            {
                "id": "production_kg",
                "for_each": [{"set": "products", "as": ["i"]}],
                "unit": {"kg": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"kg": 1}},
                "upper": {"op": "parameter", "id": "limit", "indices": [{"index": "i"}]},
            }
        ],
        "constraints": [
            {
                "id": "capacity_limit",
                "for_each": [{"set": "resources", "as": ["r"]}],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "products", "as": ["i"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "usage", "indices": [{"index": "r"}, {"index": "i"}]},
                        "right": {"op": "variable", "id": "production_kg", "indices": [{"index": "i"}]},
                    },
                },
                "right": {"op": "parameter", "id": "capacity", "indices": [{"index": "r"}]},
            }
        ],
        "objective": {
            "id": "objective",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "products", "as": ["i"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "margin", "indices": [{"index": "i"}]},
                    "right": {"op": "variable", "id": "production_kg", "indices": [{"index": "i"}]},
                },
            },
        },
    }
    mapping = [{"field": "quantity_kg", "variable": "production_kg", "mode": "direct"}]
    cases = [
        {"id": "feas_1", "decision": {"quantity_kg": {"A": "2", "B": "2", "C": "2", "D": "1"}}},
        {"id": "feas_2", "decision": {"quantity_kg": {"A": "1", "B": "1", "C": "3", "D": "2"}}},
        {"id": "over_limit", "decision": {"quantity_kg": {"A": "7", "B": "0", "C": "0", "D": "0"}}},
    ]
    prefs = [{"id": "pref_4x3", "left": "feas_2", "right": "feas_1"}]
    return psir, mir, mapping, cases, prefs


def _build_scaled_shift_4x3() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    workers = ["W1", "W2", "W3", "W4"]
    shifts = ["S1", "S2", "S3"]
    avail = {
        "W1": ["S1", "S2"],
        "W2": ["S1", "S3"],
        "W3": ["S2", "S3"],
        "W4": ["S1", "S2", "S3"],
    }
    fees = {
        "W1": {"S1": "2000", "S2": "3000"},
        "W2": {"S1": "2500", "S3": "1500"},
        "W3": {"S2": "1800", "S3": "2200"},
        "W4": {"S1": "3500", "S2": "2600", "S3": "2800"},
    }
    eligible = [[w, s] for w in workers for s in avail[w]]

    psir = {
        "problem_spec_version": "0.1.0",
        "problem_id": "shift_4x3",
        "revision": 1,
        "contract": "shift_assignment",
        "scope": {"instance_id": "shift_4x3_p7", "mode": "fixed_instance", "description": "4 workers x 3 shifts IP", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "benchmark_author"},
        "sources": [{"id": "s1", "kind": "synthetic_benchmark"}],
        "assumptions": [{"id": "S43-A1", "statement": "Integral assignments", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {"workers": workers, "shifts": shifts, "available_shifts": avail, "fee_idr": fees},
        "data_provenance": [{"pointer": "/data/workers", "source_id": "s1", "transformation": "direct"}],
        "decision_space": [{"id": "assignment_share", "shape": "sparse_tuple", "value_type": "real", "unit": "one", "axes": ["/data/workers", "/data/shifts"]}],
        "observations": [],
        "requirements": [
            {"id": "SHIFT-INTEGRAL", "rule": "whole_assignment", "statement": "0/1", "source_ids": ["s1"]},
            {"id": "SHIFT-AVAILABLE", "rule": "worker_available", "statement": "available only", "source_ids": ["s1"]},
            {"id": "SHIFT-COVER", "rule": "one_worker_per_shift", "statement": "exact cover", "source_ids": ["s1"]},
            {"id": "SHIFT-ONE", "rule": "at_most_one_shift", "statement": "<= 1 shift", "source_ids": ["s1"]},
        ],
        "objective": {
            "id": "SHIFT-COST",
            "metric": "total_shift_fee",
            "direction": "min",
            "unit": "idr",
            "require_reported_value": True,
            "statement": "Minimize shift cost",
            "source_ids": ["s1"],
        },
    }
    mir = {
        "mir_version": "0.1.0",
        "model_id": "shift_4x3",
        "base_units": ["idr"],
        "sets": [
            {"id": "workers", "members": workers},
            {"id": "shifts", "members": shifts},
            {"id": "eligible", "axes": ["workers", "shifts"], "members": eligible},
        ],
        "parameters": [
            {
                "id": "shift_cost",
                "for_each": [{"set": "eligible", "as": ["w", "s"]}],
                "unit": {"idr": 1},
                "values": [{"key": [w, s], "value": fees[w][s]} for w, s in eligible],
            }
        ],
        "variables": [{"id": "assign", "for_each": [{"set": "eligible", "as": ["w", "s"]}], "unit": {}, "domain": "binary"}],
        "constraints": [
            {
                "id": "cover_shift",
                "for_each": [{"set": "shifts", "as": ["req_s"]}],
                "relation": "eq",
                "left": {
                    "op": "sum",
                    "over": {"set": "eligible", "as": ["w", "s"]},
                    "where": [{"left": {"index": "s"}, "right": {"index": "req_s"}}],
                    "body": {"op": "variable", "id": "assign", "indices": [{"index": "w"}, {"index": "s"}]},
                },
                "right": {"op": "literal", "value": "1", "unit": {}},
            },
            {
                "id": "one_shift_per_worker",
                "for_each": [{"set": "workers", "as": ["req_w"]}],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "eligible", "as": ["w", "s"]},
                    "where": [{"left": {"index": "w"}, "right": {"index": "req_w"}}],
                    "body": {"op": "variable", "id": "assign", "indices": [{"index": "w"}, {"index": "s"}]},
                },
                "right": {"op": "literal", "value": "1", "unit": {}},
            },
        ],
        "objective": {
            "id": "objective",
            "sense": "min",
            "expression": {
                "op": "sum",
                "over": {"set": "eligible", "as": ["w", "s"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "shift_cost", "indices": [{"index": "w"}, {"index": "s"}]},
                    "right": {"op": "variable", "id": "assign", "indices": [{"index": "w"}, {"index": "s"}]},
                },
            },
        },
    }
    mapping = [{"field": "assignment_share", "variable": "assign", "mode": "zero_outside_support"}]
    cases = [
        {
            "id": "feas_4x3",
            "decision": {
                "assignment_share": [
                    {"key": ["W1", "S1"], "value": "1"},
                    {"key": ["W3", "S2"], "value": "1"},
                    {"key": ["W2", "S3"], "value": "1"},
                ]
            },
        }
    ]
    return psir, mir, mapping, cases


def _build_inventory_horizon(horizon: int) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    periods = [f"P{t}" for t in range(1, horizon + 1)]
    precedence = [[periods[i - 1], periods[i]] for i in range(1, horizon)]
    demand = {p: str(3 + (idx % 2)) for idx, p in enumerate(periods)}
    cap = {p: "6" for p in periods}
    setup = {p: str(5000 + 500 * (idx % 2)) for idx, p in enumerate(periods)}
    purchase = {p: "2000" for p in periods}
    holding = {p: "1000" for p in periods}

    psir = {
        "problem_spec_version": "0.1.0",
        "problem_id": f"inventory_T{horizon}",
        "revision": 1,
        "contract": "inventory",
        "scope": {"instance_id": f"inventory_T{horizon}_p7", "mode": "fixed_instance", "description": f"MILP horizon T={horizon}", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "benchmark_author"},
        "sources": [{"id": "s1", "kind": "synthetic_benchmark"}],
        "assumptions": [{"id": "INV-A1", "statement": "Same-period receipt & stock carry", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {
            "periods": periods,
            "initial_stock_kg": "2",
            "demand_kg": demand,
            "capacity_kg": cap,
            "setup_idr": setup,
            "purchase_idr_per_kg": purchase,
            "holding_idr_per_kg": holding,
        },
        "data_provenance": [{"pointer": "/data/periods", "source_id": "s1", "transformation": "chronological"}],
        "decision_space": [
            {"id": "order_kg", "shape": "total_map", "value_type": "real", "unit": "kg", "axes": ["/data/periods"]},
            {"id": "slot_open", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/periods"]},
        ],
        "observations": [
            {"id": "stock_end_kg", "value_type": "real", "unit": "kg", "axes": ["/data/periods"], "rule": "remaining_stock"}
        ],
        "requirements": [
            {"id": "INV-NONNEG", "rule": "nonnegative_order", "statement": ">= 0", "source_ids": ["s1"]},
            {"id": "INV-SLOT", "rule": "binary_slot", "statement": "0/1", "source_ids": ["s1"]},
            {"id": "INV-CLOSED", "rule": "closed_slot_has_no_order", "statement": "closed => 0", "source_ids": ["s1"]},
            {"id": "INV-CAPACITY", "rule": "within_order_capacity", "statement": "<= cap", "source_ids": ["s1"]},
            {"id": "INV-DEMAND", "rule": "demand_satisfied_on_time", "statement": "stock >= 0", "source_ids": ["s1"]},
        ],
        "objective": {
            "id": "INV-COST",
            "metric": "total_inventory_cost",
            "direction": "min",
            "unit": "idr",
            "require_reported_value": True,
            "statement": "Minimize total inventory cost",
            "source_ids": ["s1"],
        },
    }
    mir = {
        "mir_version": "0.1.0",
        "model_id": f"inventory_T{horizon}",
        "base_units": ["kg", "idr"],
        "sets": [
            {"id": "periods", "members": periods},
            {"id": "precedence", "axes": ["periods", "periods"], "members": precedence},
        ],
        "parameters": [
            {"id": "initial_stock", "for_each": [], "unit": {"kg": 1}, "values": [{"key": [], "value": "2"}]},
            {"id": "demand", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "values": [{"key": [p], "value": demand[p]} for p in periods]},
            {"id": "order_capacity", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "values": [{"key": [p], "value": cap[p]} for p in periods]},
            {"id": "setup_cost", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"idr": 1}, "values": [{"key": [p], "value": setup[p]} for p in periods]},
            {"id": "purchase_cost", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"idr": 1, "kg": -1}, "values": [{"key": [p], "value": purchase[p]} for p in periods]},
            {"id": "holding_cost", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"idr": 1, "kg": -1}, "values": [{"key": [p], "value": holding[p]} for p in periods]},
        ],
        "variables": [
            {"id": "order_kg", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"kg": 1}}},
            {"id": "stock_kg", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"kg": 1}}},
            {"id": "open_slot", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {}, "domain": "binary"},
        ],
        "constraints": [
            {
                "id": "initial_balance",
                "for_each": [],
                "relation": "eq",
                "left": {
                    "op": "add",
                    "args": [
                        {"op": "parameter", "id": "initial_stock", "indices": []},
                        {"op": "variable", "id": "order_kg", "indices": [{"member": "P1"}]},
                        {"op": "neg", "arg": {"op": "parameter", "id": "demand", "indices": [{"member": "P1"}]}},
                    ],
                },
                "right": {"op": "variable", "id": "stock_kg", "indices": [{"member": "P1"}]},
            },
            {
                "id": "subsequent_balance",
                "for_each": [{"set": "precedence", "as": ["prev", "t"]}],
                "relation": "eq",
                "left": {
                    "op": "add",
                    "args": [
                        {"op": "variable", "id": "stock_kg", "indices": [{"index": "prev"}]},
                        {"op": "variable", "id": "order_kg", "indices": [{"index": "t"}]},
                        {"op": "neg", "arg": {"op": "parameter", "id": "demand", "indices": [{"index": "t"}]}},
                    ],
                },
                "right": {"op": "variable", "id": "stock_kg", "indices": [{"index": "t"}]},
            },
            {
                "id": "order_when_open",
                "for_each": [{"set": "periods", "as": ["t"]}],
                "relation": "le",
                "left": {"op": "variable", "id": "order_kg", "indices": [{"index": "t"}]},
                "right": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "order_capacity", "indices": [{"index": "t"}]},
                    "right": {"op": "variable", "id": "open_slot", "indices": [{"index": "t"}]},
                },
            },
        ],
        "objective": {
            "id": "objective",
            "sense": "min",
            "expression": {
                "op": "sum",
                "over": {"set": "periods", "as": ["t"]},
                "body": {
                    "op": "add",
                    "args": [
                        {"op": "mul", "left": {"op": "parameter", "id": "purchase_cost", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "order_kg", "indices": [{"index": "t"}]}},
                        {"op": "mul", "left": {"op": "parameter", "id": "setup_cost", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "open_slot", "indices": [{"index": "t"}]}},
                        {"op": "mul", "left": {"op": "parameter", "id": "holding_cost", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "stock_kg", "indices": [{"index": "t"}]}},
                    ],
                },
            },
        },
    }
    mapping = [
        {"field": "order_kg", "variable": "order_kg", "mode": "direct"},
        {"field": "slot_open", "variable": "open_slot", "mode": "direct"},
        {"field": "stock_end_kg", "variable": "stock_kg", "mode": "derived_observation"},
    ]
    cases = [
        {
            "id": f"feas_T{horizon}",
            "decision": {
                "order_kg": {p: demand[p] for p in periods},
                "slot_open": {p: "1" for p in periods},
            },
        }
    ]
    return psir, mir, mapping, cases


def _build_batch_integer() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    items = ["X", "Y", "Z"]
    weights = {"X": "3", "Y": "4", "Z": "5"}
    values = {"X": "7000", "Y": "9000", "Z": "11000"}
    psir = {
        "problem_spec_version": "0.1.0",
        "problem_id": "batch_integer",
        "revision": 1,
        "contract": "batch_integer",
        "scope": {"instance_id": "batch_integer_p7", "mode": "fixed_instance", "description": "General integer knapsack-like batch selection", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "benchmark_author"},
        "sources": [{"id": "s1", "kind": "synthetic_benchmark"}],
        "assumptions": [{"id": "BI-A1", "statement": "Whole integer batches", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {"items": items, "weight_kg": weights, "value_idr": values, "max_weight_kg": "15"},
        "data_provenance": [{"pointer": "/data/items", "source_id": "s1", "transformation": "direct"}],
        "decision_space": [{"id": "batches", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/items"]}],
        "observations": [],
        "requirements": [
            {"id": "BI-INT", "rule": "integer_batches", "statement": "integer", "source_ids": ["s1"]},
            {"id": "BI-NONNEG", "rule": "nonnegative_batches", "statement": ">= 0", "source_ids": ["s1"]},
            {"id": "BI-WEIGHT", "rule": "within_weight_limit", "statement": "<= 15 kg", "source_ids": ["s1"]},
        ],
        "objective": {
            "id": "BI-VAL",
            "metric": "total_value",
            "direction": "max",
            "unit": "idr",
            "require_reported_value": True,
            "statement": "Maximize total batch value",
            "source_ids": ["s1"],
        },
    }
    mir = {
        "mir_version": "0.1.0",
        "model_id": "batch_integer",
        "base_units": ["kg", "idr"],
        "sets": [{"id": "items", "members": items}],
        "parameters": [
            {"id": "weight", "for_each": [{"set": "items", "as": ["i"]}], "unit": {"kg": 1}, "values": [{"key": [i], "value": weights[i]} for i in items]},
            {"id": "val", "for_each": [{"set": "items", "as": ["i"]}], "unit": {"idr": 1}, "values": [{"key": [i], "value": values[i]} for i in items]},
            {"id": "max_w", "for_each": [], "unit": {"kg": 1}, "values": [{"key": [], "value": "15"}]},
        ],
        "variables": [
            {
                "id": "n_batches",
                "for_each": [{"set": "items", "as": ["i"]}],
                "unit": {},
                "domain": "integer",
                "lower": {"op": "literal", "value": "0", "unit": {}},
            }
        ],
        "constraints": [
            {
                "id": "weight_cap",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "items", "as": ["i"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "weight", "indices": [{"index": "i"}]},
                        "right": {"op": "variable", "id": "n_batches", "indices": [{"index": "i"}]},
                    },
                },
                "right": {"op": "parameter", "id": "max_w", "indices": []},
            }
        ],
        "objective": {
            "id": "objective",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "items", "as": ["i"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "val", "indices": [{"index": "i"}]},
                    "right": {"op": "variable", "id": "n_batches", "indices": [{"index": "i"}]},
                },
            },
        },
    }
    mapping = [{"field": "batches", "variable": "n_batches", "mode": "direct"}]
    cases = [
        {"id": "feas_int", "decision": {"batches": {"X": "1", "Y": "1", "Z": "1"}}},
        {"id": "frac_batch", "decision": {"batches": {"X": "1/2", "Y": "0", "Z": "0"}}},
        {"id": "over_weight", "decision": {"batches": {"X": "2", "Y": "2", "Z": "1"}}},
    ]
    return psir, mir, mapping, cases


def _build_epigraph_abs_dev() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    psir = {
        "problem_spec_version": "0.1.0",
        "problem_id": "abs_dev",
        "revision": 1,
        "contract": "abs_dev_epigraph",
        "scope": {"instance_id": "abs_dev_p7", "mode": "fixed_instance", "description": "min |x - 2| epigraph", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "benchmark_author"},
        "sources": [{"id": "s1", "kind": "synthetic_benchmark"}],
        "assumptions": [{"id": "AD-A1", "statement": "Continuous x in [0,5]", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {"axes_v": ["v"], "lo": "0", "hi": "5", "target": "2"},
        "data_provenance": [{"pointer": "/data/target", "source_id": "s1", "transformation": "direct"}],
        "decision_space": [{"id": "x", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/axes_v"]}],
        "observations": [],
        "requirements": [{"id": "R-BOUNDS", "rule": "in_bounds", "statement": "0 <= x <= 5", "source_ids": ["s1"]}],
        "objective": {
            "id": "OBJ-ABS",
            "metric": "abs_dev",
            "direction": "min",
            "unit": "one",
            "require_reported_value": True,
            "statement": "Minimize |x - 2|",
            "source_ids": ["s1"],
        },
    }
    mir = {
        "mir_version": "0.1.0",
        "model_id": "abs_dev_epigraph",
        "base_units": [],
        "sets": [{"id": "items", "members": ["v"]}],
        "parameters": [],
        "variables": [
            {
                "id": "x",
                "for_each": [{"set": "items", "as": ["i"]}],
                "unit": {},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {}},
                "upper": {"op": "literal", "value": "5", "unit": {}},
            },
            {"id": "t", "for_each": [], "unit": {}, "domain": "real"},
        ],
        "constraints": [
            {
                "id": "epi_pos",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "variable", "id": "t", "indices": []},
                "right": {"op": "add", "args": [{"op": "variable", "id": "x", "indices": [{"member": "v"}]}, {"op": "literal", "value": "-2", "unit": {}}]},
            },
            {
                "id": "epi_neg",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "variable", "id": "t", "indices": []},
                "right": {"op": "add", "args": [{"op": "literal", "value": "2", "unit": {}}, {"op": "neg", "arg": {"op": "variable", "id": "x", "indices": [{"member": "v"}]}}]},
            },
        ],
        "objective": {"id": "objective", "sense": "min", "expression": {"op": "variable", "id": "t", "indices": []}},
    }
    mapping = [{"field": "x", "variable": "x", "mode": "direct"}, {"variable": "t", "mode": "auxiliary"}]
    return psir, mir, mapping


# ---------------------------------------------------------------------------
# Assemble full Phase 7 benchmark suite
# ---------------------------------------------------------------------------


def build_phase7_suite() -> list[BenchmarkCase]:
    """Build the complete, deterministic Phase 7 benchmark suite."""
    register_benchmark_contracts()

    # Load Phase 3 base profiles & documents
    prof_by_id = {p["id"]: p for p in VERIFICATION_SPEC["profiles"]}
    prod_psir = json.loads((SPEC_DIR / "production.json").read_text(encoding="utf-8"))
    prod_mir = json.loads((MIR_DIR / "valid" / "production.json").read_text(encoding="utf-8"))
    shift_psir = json.loads((SPEC_DIR / "shift_assignment.json").read_text(encoding="utf-8"))
    shift_mir = json.loads((MIR_DIR / "valid" / "shift_assignment.json").read_text(encoding="utf-8"))
    inv_psir = json.loads((SPEC_DIR / "inventory.json").read_text(encoding="utf-8"))
    inv_mir = json.loads((MIR_DIR / "valid" / "inventory.json").read_text(encoding="utf-8"))

    p43_psir, p43_mir, p43_map, p43_cases, p43_prefs = _build_scaled_production_4x3()
    s43_psir, s43_mir, s43_map, s43_cases = _build_scaled_shift_4x3()
    inv4_psir, inv4_mir, inv4_map, inv4_cases = _build_inventory_horizon(4)
    inv8_psir, inv8_mir, inv8_map, inv8_cases = _build_inventory_horizon(8)
    bi_psir, bi_mir, bi_map, bi_cases = _build_batch_integer()
    epi_psir, epi_mir, epi_map = _build_epigraph_abs_dev()

    suite: list[BenchmarkCase] = []

    # =========================================================================
    # 1. VALID BASELINES (10 instances across LP, IP_BINARY, IP_GENERAL, MILP, EPIGRAPH, INFEASIBLE)
    # =========================================================================
    suite.append(
        BenchmarkCase(
            id="base_prod_2x2",
            category="valid_baseline",
            model_class="LP",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=prod_psir,
            mir=prod_mir,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            checks=prof_by_id["production_fixed"]["checks"],
            cases=prof_by_id["production_fixed"]["cases"],
            preferences=prof_by_id["production_fixed"]["preferences"],
            description="Phase 1-3 baseline production LP (2 products x 2 resources)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_prod_4x3",
            category="valid_baseline",
            model_class="LP",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=p43_psir,
            mir=p43_mir,
            decision_mapping=p43_map,
            cases=p43_cases,
            preferences=p43_prefs,
            description="Scaled production LP (4 products x 3 resources)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_shift_3x2",
            category="valid_baseline",
            model_class="IP_BINARY",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=shift_psir,
            mir=shift_mir,
            decision_mapping=prof_by_id["shift_assignment_fixed"]["decision_mapping"],
            checks=prof_by_id["shift_assignment_fixed"]["checks"],
            cases=prof_by_id["shift_assignment_fixed"]["cases"],
            preferences=prof_by_id["shift_assignment_fixed"]["preferences"],
            description="Phase 1-3 baseline binary shift assignment IP (3x2)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_shift_4x3",
            category="valid_baseline",
            model_class="IP_BINARY",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=s43_psir,
            mir=s43_mir,
            decision_mapping=s43_map,
            cases=s43_cases,
            description="Scaled binary shift assignment IP (4x3)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_batch_integer",
            category="valid_baseline",
            model_class="IP_GENERAL",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=bi_psir,
            mir=bi_mir,
            decision_mapping=bi_map,
            cases=bi_cases,
            description="General integer batch selection IP (uses QF_LIRA is_int)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_inv_T2",
            category="valid_baseline",
            model_class="MILP",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=inv_psir,
            mir=inv_mir,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            checks=prof_by_id["inventory_fixed"]["checks"],
            cases=prof_by_id["inventory_fixed"]["cases"],
            preferences=prof_by_id["inventory_fixed"]["preferences"],
            description="Phase 1-3 baseline inventory MILP (T=2)",
        )
    )
    # Open slot with zero order (closing traceability.md gap)
    inv_zero_psir = copy.deepcopy(inv_psir)
    inv_zero_mir = copy.deepcopy(inv_mir)
    inv_zero_psir["data"]["initial_stock_kg"] = "4"
    inv_zero_mir["parameters"][0]["values"][0]["value"] = "4"
    suite.append(
        BenchmarkCase(
            id="base_inv_T2_open_slot_zero_order",
            category="valid_baseline",
            model_class="MILP",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=inv_zero_psir,
            mir=inv_zero_mir,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            cases=[{"id": "open_zero", "decision": {"order_kg": {"P1": "0", "P2": "3"}, "slot_open": {"P1": "1", "P2": "1"}}}],
            description="Inventory MILP with feasible open-slot zero-order plan (s0=4)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_inv_T4",
            category="valid_baseline",
            model_class="MILP",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=inv4_psir,
            mir=inv4_mir,
            decision_mapping=inv4_map,
            cases=inv4_cases,
            description="Scaled inventory MILP (T=4)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_inv_T8",
            category="valid_baseline",
            model_class="MILP",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=inv8_psir,
            mir=inv8_mir,
            decision_mapping=inv8_map,
            cases=inv8_cases,
            description="Scaled inventory MILP (T=8)",
        )
    )
    # Valid matching infeasible instance (tests vacuity warning without false rejection)
    inv_infeas_psir = copy.deepcopy(inv_psir)
    inv_infeas_mir = copy.deepcopy(inv_mir)
    inv_infeas_psir["data"]["demand_kg"]["P1"] = "10"
    inv_infeas_mir["parameters"][1]["values"][0]["value"] = "10"
    suite.append(
        BenchmarkCase(
            id="base_inv_T2_infeasible_vacuous",
            category="valid_baseline",
            model_class="MILP",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=inv_infeas_psir,
            mir=inv_infeas_mir,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            expected_vacuous=True,
            description="Infeasible spec with matching infeasible MIR (must warn vacuity, no false rejection)",
        )
    )
    suite.append(
        BenchmarkCase(
            id="base_epigraph_abs_dev",
            category="valid_baseline",
            model_class="EPIGRAPH",
            fault_class="none",
            mutation_operator="NONE",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=epi_psir,
            mir=epi_mir,
            decision_mapping=epi_map,
            objective_regime="epigraph",
            description="Regime 2 epigraph formulation (min |x - 2| using quantified LRA)",
        )
    )

    # =========================================================================
    # 2. EQUIVALENT-MUTANT CONTROLS (6 confirmed equivalent controls — must NOT be rejected!)
    # =========================================================================
    # EQ-1: MR-1 Permutation of constraints & set members on inventory
    eq_perm = copy.deepcopy(inv_mir)
    eq_perm["constraints"] = list(reversed(eq_perm["constraints"]))
    for s in eq_perm["sets"]:
        s["members"] = list(reversed(s["members"]))
    suite.append(
        BenchmarkCase(
            id="eq_MR1_inv_permutation",
            category="equivalent_control",
            model_class="MILP",
            fault_class="none",
            mutation_operator="EQ-MR1",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=inv_psir,
            mir=eq_perm,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            cases=prof_by_id["inventory_fixed"]["cases"],
            description="Equivalent control: permuted constraints & set members (MR-1)",
        )
    )
    # EQ-2: MR-2 Positive objective scaling with matching kappa=1000
    eq_scale_mir = copy.deepcopy(prod_mir)
    eq_scale_mir["base_units"].append("k_idr")
    eq_scale_mir["parameters"][3]["unit"] = {"k_idr": 1, "kg": -1}
    eq_scale_mir["parameters"][3]["values"] = [{"key": ["A"], "value": "4"}, {"key": ["B"], "value": "3"}]
    suite.append(
        BenchmarkCase(
            id="eq_MR2_prod_unit_rescale_kappa",
            category="equivalent_control",
            model_class="LP",
            fault_class="none",
            mutation_operator="EQ-MR2",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=prod_psir,
            mir=eq_scale_mir,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            preferences=prof_by_id["production_fixed"]["preferences"],
            objective_unit_scale=Fraction(1000),
            description="Equivalent control: objective rescaled to k_idr with kappa=1000 (MR-2/MR-6)",
        )
    )
    # EQ-3: MR-3 Additive objective constant when require_reported_value=False
    eq_shift_psir = copy.deepcopy(prod_psir)
    eq_shift_psir["objective"]["require_reported_value"] = False
    eq_shift_mir = apply_json_patch(prod_mir, prof_by_id["production_fixed"]["mutations"][2]["edit"])
    suite.append(
        BenchmarkCase(
            id="eq_MR3_prod_constant_no_value_req",
            category="equivalent_control",
            model_class="LP",
            fault_class="none",
            mutation_operator="EQ-MR3",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=eq_shift_psir,
            mir=eq_shift_mir,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            preferences=prof_by_id["production_fixed"]["preferences"],
            description="Equivalent control: +1 objective shift when require_reported_value=False (MR-3)",
        )
    )
    # EQ-4: MR-4 Relation flip with negated operands on production
    eq_flip = copy.deepcopy(prod_mir)
    eq_flip["constraints"][0]["relation"] = "ge"
    eq_flip["constraints"][0]["left"] = {"op": "neg", "arg": eq_flip["constraints"][0]["left"]}
    eq_flip["constraints"][0]["right"] = {"op": "neg", "arg": eq_flip["constraints"][0]["right"]}
    suite.append(
        BenchmarkCase(
            id="eq_MR4_prod_negated_flip",
            category="equivalent_control",
            model_class="LP",
            fault_class="none",
            mutation_operator="EQ-MR4",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=prod_psir,
            mir=eq_flip,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            description="Equivalent control: L <= R rewritten as -L >= -R (MR-4)",
        )
    )
    # EQ-5: MR-5 Redundant implied constraint x_A + x_B <= 7
    eq_red = copy.deepcopy(prod_mir)
    eq_red["constraints"].append(
        {
            "id": "redundant_sum",
            "for_each": [],
            "relation": "le",
            "left": {
                "op": "add",
                "args": [
                    {"op": "variable", "id": "production_kg", "indices": [{"member": "A"}]},
                    {"op": "variable", "id": "production_kg", "indices": [{"member": "B"}]},
                ],
            },
            "right": {"op": "literal", "value": "7", "unit": {"kg": 1}},
        }
    )
    suite.append(
        BenchmarkCase(
            id="eq_MR5_prod_redundant_ineq",
            category="equivalent_control",
            model_class="LP",
            fault_class="none",
            mutation_operator="EQ-MR5",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=prod_psir,
            mir=eq_red,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            description="Equivalent control: redundant implied inequality x_A + x_B <= 7 (MR-5)",
        )
    )
    # EQ-6: Redundant implied upper bound on batch_integer (n_batches[i] <= 5 implied by 3*x+4*y+5*z <= 15)
    eq_bi_bound = copy.deepcopy(bi_mir)
    eq_bi_bound["variables"][0]["upper"] = {"op": "literal", "value": "5", "unit": {}}
    suite.append(
        BenchmarkCase(
            id="eq_MR5_batch_redundant_upper",
            category="equivalent_control",
            model_class="IP_GENERAL",
            fault_class="none",
            mutation_operator="EQ-MR5",
            expected_gate=GateDecision.PASSED_FORMALLY_VERIFIED,
            psir=bi_psir,
            mir=eq_bi_bound,
            decision_mapping=bi_map,
            cases=bi_cases,
            description="Equivalent control: redundant upper bound n_batches <= 5 on general IP",
        )
    )

    # =========================================================================
    # 3. FAULT-INJECTED NON-EQUIVALENT MUTANTS (covering ALL 14 operators MUT-01..MUT-14!)
    # =========================================================================
    # MUT-01 (Constraint drop): drop_activation & drop_second_balance & epigraph missing lower slope
    suite.append(
        BenchmarkCase(
            id="mut01_inv_drop_activation",
            category="fault_injected",
            model_class="MILP",
            fault_class="soundness",
            mutation_operator="MUT-01",
            expected_gate=GateDecision.FAILED,
            psir=inv_psir,
            mir=apply_json_patch(inv_mir, prof_by_id["inventory_fixed"]["mutations"][0]["edit"]),
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            cases=prof_by_id["inventory_fixed"]["cases"],
            explicit_candidate_observations={"closed_slot": {"stock_end_kg": {"P1": "0", "P2": "0"}}},
            description="MUT-01: Drop activation constraint order_when_open",
        )
    )
    suite.append(
        BenchmarkCase(
            id="mut01_inv_drop_second_balance",
            category="fault_injected",
            model_class="MILP",
            fault_class="derived_observation",
            mutation_operator="MUT-01",
            expected_gate=GateDecision.FAILED,
            psir=inv_psir,
            mir=apply_json_patch(inv_mir, prof_by_id["inventory_fixed"]["mutations"][2]["edit"]),
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            cases=prof_by_id["inventory_fixed"]["cases"],
            explicit_candidate_observations={"no_carry": {"stock_end_kg": {"P1": "0", "P2": "1"}}},
            description="MUT-01: Drop subsequent_balance (breaks soundness, observation, determinism, value)",
        )
    )
    epi_broken = copy.deepcopy(epi_mir)
    epi_broken["constraints"].pop(1)
    suite.append(
        BenchmarkCase(
            id="mut01_epigraph_drop_neg_slope",
            category="fault_injected",
            model_class="EPIGRAPH",
            fault_class="objective_value",
            mutation_operator="MUT-01",
            expected_gate=GateDecision.FAILED,
            psir=epi_psir,
            mir=epi_broken,
            decision_mapping=epi_map,
            objective_regime="epigraph",
            description="MUT-01: Drop negative slope t >= 2 - x on epigraph model",
        )
    )

    # MUT-02 (Relation flip): shift cover eq -> ge; prod capacity le -> ge; batch weight le -> eq
    mut02_shift = copy.deepcopy(shift_mir)
    mut02_shift["constraints"][0]["relation"] = "ge"
    suite.append(
        BenchmarkCase(
            id="mut02_shift_cover_eq_to_ge",
            category="fault_injected",
            model_class="IP_BINARY",
            fault_class="soundness",
            mutation_operator="MUT-02",
            expected_gate=GateDecision.FAILED,
            psir=shift_psir,
            mir=mut02_shift,
            decision_mapping=prof_by_id["shift_assignment_fixed"]["decision_mapping"],
            cases=prof_by_id["shift_assignment_fixed"]["cases"],
            description="MUT-02: Relax cover_shift eq -> ge (accepts 2 workers on morning shift)",
        )
    )
    mut02_prod = copy.deepcopy(prod_mir)
    mut02_prod["constraints"][0]["relation"] = "ge"
    suite.append(
        BenchmarkCase(
            id="mut02_prod_capacity_le_to_ge",
            category="fault_injected",
            model_class="LP",
            fault_class="soundness",
            mutation_operator="MUT-02",
            expected_gate=GateDecision.FAILED,
            psir=prod_psir,
            mir=mut02_prod,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            description="MUT-02: Flip capacity_limit le -> ge",
        )
    )
    mut02_bi = copy.deepcopy(bi_mir)
    mut02_bi["constraints"][0]["relation"] = "eq"
    suite.append(
        BenchmarkCase(
            id="mut02_batch_weight_le_to_eq",
            category="fault_injected",
            model_class="IP_GENERAL",
            fault_class="completeness",
            mutation_operator="MUT-02",
            expected_gate=GateDecision.FAILED,
            psir=bi_psir,
            mir=mut02_bi,
            decision_mapping=bi_map,
            cases=bi_cases,
            description="MUT-02: Tighten batch weight_cap le -> eq (rejects feasible (1,1,1) weight 12)",
        )
    )

    # MUT-03 (Bound widen/drop): widen_limit_A & drop nonnegativity on batch_integer
    suite.append(
        BenchmarkCase(
            id="mut03_prod_widen_limit_A",
            category="fault_injected",
            model_class="LP",
            fault_class="soundness",
            mutation_operator="MUT-03",
            expected_gate=GateDecision.FAILED,
            psir=prod_psir,
            mir=apply_json_patch(prod_mir, prof_by_id["production_fixed"]["mutations"][0]["edit"]),
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            description="MUT-03: Widen product A limit 3 -> 4 (same optimal solution, unsound!)",
        )
    )
    mut03_bi = copy.deepcopy(bi_mir)
    del mut03_bi["variables"][0]["lower"]
    suite.append(
        BenchmarkCase(
            id="mut03_batch_drop_nonneg",
            category="fault_injected",
            model_class="IP_GENERAL",
            fault_class="soundness",
            mutation_operator="MUT-03",
            expected_gate=GateDecision.FAILED,
            psir=bi_psir,
            mir=mut03_bi,
            decision_mapping=bi_map,
            cases=bi_cases,
            description="MUT-03: Drop lower=0 on general integer variable (accepts negative batches)",
        )
    )

    # MUT-04 (Bound tighten): tighten_limit_A & tighten inventory T4 capacity
    suite.append(
        BenchmarkCase(
            id="mut04_prod_tighten_limit_A",
            category="fault_injected",
            model_class="LP",
            fault_class="completeness",
            mutation_operator="MUT-04",
            expected_gate=GateDecision.FAILED,
            psir=prod_psir,
            mir=apply_json_patch(prod_mir, prof_by_id["production_fixed"]["mutations"][1]["edit"]),
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            description="MUT-04: Tighten product A limit 3 -> 2 (incomplete)",
        )
    )
    mut04_inv4 = copy.deepcopy(inv4_mir)
    mut04_inv4["variables"][0]["upper"] = {"op": "literal", "value": "5", "unit": {"kg": 1}}
    suite.append(
        BenchmarkCase(
            id="mut04_inv4_tighten_order_upper",
            category="fault_injected",
            model_class="MILP",
            fault_class="completeness",
            mutation_operator="MUT-04",
            expected_gate=GateDecision.FAILED,
            psir=inv4_psir,
            mir=mut04_inv4,
            decision_mapping=inv4_map,
            cases=inv4_cases,
            description="MUT-04: Add spurious order_kg <= 5 when capacity is 6 (slips past feas_T4 case!)",
        )
    )

    # MUT-05 (Domain relaxation): relax_binary_assign & relax batch_integer -> real
    suite.append(
        BenchmarkCase(
            id="mut05_shift_relax_binary",
            category="fault_injected",
            model_class="IP_BINARY",
            fault_class="soundness",
            mutation_operator="MUT-05",
            expected_gate=GateDecision.FAILED,
            psir=shift_psir,
            mir=apply_json_patch(shift_mir, prof_by_id["shift_assignment_fixed"]["mutations"][0]["edit"]),
            decision_mapping=prof_by_id["shift_assignment_fixed"]["decision_mapping"],
            cases=prof_by_id["shift_assignment_fixed"]["cases"],
            description="MUT-05: Relax binary assign -> real [0,1] (same TU optimum, unsound!)",
        )
    )
    mut05_bi = copy.deepcopy(bi_mir)
    mut05_bi["variables"][0]["domain"] = "real"
    suite.append(
        BenchmarkCase(
            id="mut05_batch_relax_integer_to_real",
            category="fault_injected",
            model_class="IP_GENERAL",
            fault_class="soundness",
            mutation_operator="MUT-05",
            expected_gate=GateDecision.FAILED,
            psir=bi_psir,
            mir=mut05_bi,
            decision_mapping=bi_map,
            cases=bi_cases,
            description="MUT-05: Relax integer batches -> real (accepts fractional 1/2 batch)",
        )
    )

    # MUT-06 (Domain over-restriction): production_kg real -> integer
    mut06_prod = copy.deepcopy(prod_mir)
    mut06_prod["variables"][0]["domain"] = "integer"
    suite.append(
        BenchmarkCase(
            id="mut06_prod_real_to_integer",
            category="fault_injected",
            model_class="LP",
            fault_class="completeness",
            mutation_operator="MUT-06",
            expected_gate=GateDecision.FAILED,
            psir=prod_psir,
            mir=mut06_prod,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            description="MUT-06: Over-restrict continuous production_kg to integer (rejects (5/2, 5/2))",
        )
    )

    # MUT-07 (Objective sense flip): reverse_goal on inventory & batch_integer max -> min
    suite.append(
        BenchmarkCase(
            id="mut07_inv_reverse_goal",
            category="fault_injected",
            model_class="MILP",
            fault_class="objective_order",
            mutation_operator="MUT-07",
            expected_gate=GateDecision.FAILED,
            psir=inv_psir,
            mir=apply_json_patch(inv_mir, prof_by_id["inventory_fixed"]["mutations"][1]["edit"]),
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            cases=prof_by_id["inventory_fixed"]["cases"],
            preferences=prof_by_id["inventory_fixed"]["preferences"],
            description="MUT-07: Reverse inventory objective min -> max",
        )
    )
    mut07_bi = copy.deepcopy(bi_mir)
    mut07_bi["objective"]["sense"] = "min"
    suite.append(
        BenchmarkCase(
            id="mut07_batch_reverse_goal",
            category="fault_injected",
            model_class="IP_GENERAL",
            fault_class="objective_order",
            mutation_operator="MUT-07",
            expected_gate=GateDecision.FAILED,
            psir=bi_psir,
            mir=mut07_bi,
            decision_mapping=bi_map,
            cases=bi_cases,
            description="MUT-07: Reverse batch_integer max -> min (no explicit preference pair in cases!)",
        )
    )

    # MUT-08 (Objective constant shift): shift_reported_margin (+1 Rp)
    suite.append(
        BenchmarkCase(
            id="mut08_prod_shift_reported_margin",
            category="fault_injected",
            model_class="LP",
            fault_class="objective_value",
            mutation_operator="MUT-08",
            expected_gate=GateDecision.FAILED,
            psir=prod_psir,
            mir=apply_json_patch(prod_mir, prof_by_id["production_fixed"]["mutations"][2]["edit"]),
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            preferences=prof_by_id["production_fixed"]["preferences"],
            description="MUT-08: Shift reported margin by +1 IDR (preference preserved, value fails)",
        )
    )

    # MUT-09 (Objective term drop): drop holding_cost term from inventory objective
    mut09_inv = copy.deepcopy(inv_mir)
    mut09_inv["objective"]["expression"]["body"]["args"].pop(2)
    suite.append(
        BenchmarkCase(
            id="mut09_inv_drop_holding_cost",
            category="fault_injected",
            model_class="MILP",
            fault_class="objective_order",
            mutation_operator="MUT-09",
            expected_gate=GateDecision.FAILED,
            psir=inv_psir,
            mir=mut09_inv,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            cases=prof_by_id["inventory_fixed"]["cases"],
            preferences=prof_by_id["inventory_fixed"]["preferences"],
            description="MUT-09: Drop holding_cost * stock_kg term from inventory objective",
        )
    )

    # MUT-10 (Coefficient perturbation): swap machine/labor usage of product A on production_4x3
    mut10_p43 = copy.deepcopy(p43_mir)
    for rec in mut10_p43["parameters"][0]["values"]:
        if rec["key"] == ["machine", "A"]:
            rec["value"] = "1"
        elif rec["key"] == ["labor", "A"]:
            rec["value"] = "2"
    suite.append(
        BenchmarkCase(
            id="mut10_prod4x3_swap_usage_coeffs",
            category="fault_injected",
            model_class="LP",
            fault_class="soundness",
            mutation_operator="MUT-10",
            expected_gate=GateDecision.FAILED,
            psir=p43_psir,
            mir=mut10_p43,
            decision_mapping=p43_map,
            cases=p43_cases,
            preferences=p43_prefs,
            description="MUT-10: Swap machine/labor coefficients for product A (slips past feas_1/feas_2!)",
        )
    )

    # MUT-11 (Index / filter swap): swap (prev, t) indices on subsequent_balance in inventory
    mut11_inv = copy.deepcopy(inv_mir)
    mut11_inv["constraints"][1]["left"]["args"][0]["indices"] = [{"index": "t"}]
    mut11_inv["constraints"][1]["right"]["indices"] = [{"index": "prev"}]
    suite.append(
        BenchmarkCase(
            id="mut11_inv_swap_time_indices",
            category="fault_injected",
            model_class="MILP",
            fault_class="soundness",
            mutation_operator="MUT-11",
            expected_gate=GateDecision.FAILED,
            psir=inv_psir,
            mir=mut11_inv,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            cases=prof_by_id["inventory_fixed"]["cases"],
            description="MUT-11: Swap prev and t indices in subsequent_balance (type-valid, semantically wrong)",
        )
    )

    # MUT-12 (Support narrowing / widening): narrow eligible on shift_4x3 by removing ["W4","S3"]
    mut12_s43 = copy.deepcopy(s43_mir)
    mut12_s43["sets"][2]["members"] = [m for m in mut12_s43["sets"][2]["members"] if m != ["W4", "S3"]]
    mut12_s43["parameters"][0]["values"] = [r for r in mut12_s43["parameters"][0]["values"] if r["key"] != ["W4", "S3"]]
    suite.append(
        BenchmarkCase(
            id="mut12_shift4x3_narrow_support",
            category="fault_injected",
            model_class="IP_BINARY",
            fault_class="completeness",
            mutation_operator="MUT-12",
            expected_gate=GateDecision.FAILED,
            psir=s43_psir,
            mir=mut12_s43,
            decision_mapping=s43_map,
            cases=s43_cases,
            description="MUT-12: Remove valid pair (W4, S3) from eligible support (slips past feas_4x3 case!)",
        )
    )

    # MUT-13 (Unit / dimensional fault): mismatch unit on production capacity parameter
    mut13_prod = copy.deepcopy(prod_mir)
    mut13_prod["parameters"][1]["unit"] = {"kg": 1}
    suite.append(
        BenchmarkCase(
            id="mut13_prod_unit_mismatch",
            category="fault_injected",
            model_class="LP",
            fault_class="static",
            mutation_operator="MUT-13",
            expected_gate=GateDecision.FAILED,
            psir=prod_psir,
            mir=mut13_prod,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            description="MUT-13: Change capacity unit hour -> kg (caught by DIM-02 MIR_UNIT_MISMATCH)",
        )
    )

    # MUT-14 (Linearity / static structural fault): multiply two decision vars in inventory objective
    mut14_inv = copy.deepcopy(inv_mir)
    mut14_inv["objective"]["expression"]["body"]["args"][0] = {
        "op": "mul",
        "left": {"op": "variable", "id": "order_kg", "indices": [{"index": "t"}]},
        "right": {"op": "variable", "id": "open_slot", "indices": [{"index": "t"}]},
    }
    suite.append(
        BenchmarkCase(
            id="mut14_inv_non_affine_product",
            category="fault_injected",
            model_class="MILP",
            fault_class="static",
            mutation_operator="MUT-14",
            expected_gate=GateDecision.FAILED,
            psir=inv_psir,
            mir=mut14_inv,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            description="MUT-14: Bilinear order_kg * open_slot product (caught by MATH-07 MIR_NON_AFFINE)",
        )
    )

    # =========================================================================
    # 4. EXPECTED-INCONCLUSIVE CONTROLS (5 fail-safe safety controls)
    # =========================================================================
    ctrl_draft = copy.deepcopy(inv_psir)
    ctrl_draft["baseline"] = {"status": "draft"}
    ctrl_draft["open_questions"] = [{"id": "INV-Q1", "status": "open", "question": "Timing of order receipt?"}]
    suite.append(
        BenchmarkCase(
            id="ctrl_draft_open_question",
            category="expected_inconclusive",
            model_class="MILP",
            fault_class="inconclusive_control",
            mutation_operator="CTRL-DRAFT",
            expected_gate=GateDecision.INCONCLUSIVE,
            psir=ctrl_draft,
            mir=inv_mir,
            decision_mapping=prof_by_id["inventory_fixed"]["decision_mapping"],
            description="Control: draft PSIR with open question -> must be INCONCLUSIVE",
        )
    )

    ctrl_unsup_contract = copy.deepcopy(prod_psir)
    ctrl_unsup_contract["contract"] = "vrp_time_windows_unregistered"
    suite.append(
        BenchmarkCase(
            id="ctrl_unsupported_contract",
            category="expected_inconclusive",
            model_class="LP",
            fault_class="inconclusive_control",
            mutation_operator="CTRL-UNSUP-CONTRACT",
            expected_gate=GateDecision.INCONCLUSIVE,
            psir=ctrl_unsup_contract,
            mir=prod_mir,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            description="Control: unsupported PSIR contract -> must be INCONCLUSIVE",
        )
    )

    ctrl_unsup_mir = copy.deepcopy(prod_mir)
    ctrl_unsup_mir["mir_version"] = "0.2.0"
    suite.append(
        BenchmarkCase(
            id="ctrl_unsupported_mir_version",
            category="expected_inconclusive",
            model_class="LP",
            fault_class="inconclusive_control",
            mutation_operator="CTRL-UNSUP-MIR",
            expected_gate=GateDecision.INCONCLUSIVE,
            psir=prod_psir,
            mir=ctrl_unsup_mir,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            description="Control: unsupported mir_version 0.2.0 -> must be INCONCLUSIVE",
        )
    )

    suite.append(
        BenchmarkCase(
            id="ctrl_simulated_timeout",
            category="expected_inconclusive",
            model_class="LP",
            fault_class="inconclusive_control",
            mutation_operator="CTRL-TIMEOUT",
            expected_gate=GateDecision.INCONCLUSIVE,
            psir=prod_psir,
            mir=prod_mir,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            cases=prof_by_id["production_fixed"]["cases"],
            preferences=prof_by_id["production_fixed"]["preferences"],
            backend_override=SimulatedTimeoutBackend(),
            description="Control: solver timeout with passing behavioral tests -> must be INCONCLUSIVE",
        )
    )

    suite.append(
        BenchmarkCase(
            id="ctrl_encoding_mismatch",
            category="expected_inconclusive",
            model_class="LP",
            fault_class="inconclusive_control",
            mutation_operator="CTRL-ENC-MISMATCH",
            expected_gate=GateDecision.INCONCLUSIVE,
            psir=prod_psir,
            mir=prod_mir,
            decision_mapping=prof_by_id["production_fixed"]["decision_mapping"],
            backend_override=SimulatedEncodingMismatchBackend(),
            description="Control: bogus SAT witness caught by exact re-validation -> ENCODING_MISMATCH INCONCLUSIVE",
        )
    )

    return suite
