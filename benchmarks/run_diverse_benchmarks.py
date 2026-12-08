"""Tahap 5 — Diverse LP, IP, and MILP Benchmark Suite (D01–D08: 8 Domains x Valid + Adversarial = 16 Cases).

Tests MMVE + Z3 + HiGHS across 8 genuinely distinct Operations Research problem classes,
ALL specified purely via declarative PSIR (`contract="declarative"`, zero custom oracles):
  D01: Diet / Blending LP (fractional rational data, QF_LRA)
  D02: 2D Sparse Transportation Network LP (sparse_tuple + forbidden arc, QF_LRA)
  D03: 0-1 Knapsack Binary IP (5 items, QF_LIRA)
  D04: Set Covering Binary IP (4 locations x 4 zones, QF_LIRA)
  D05: General Integer Machine Investment IP (integer counts, QF_LIRA)
  D06: Capacitated Facility Location MILP (fixed-charge Big-M linking, QF_LIRA)
  D07: Semi-Continuous Minimum-Lot-Size Production MILP (two-sided implies, QF_LIRA)
  D08: 3-Period Lot-Sizing & Inventory MILP (prev_obs recurrence + PO-OBS, QF_LIRA)

Usage:
    PYTHONPATH=. python3 benchmarks/run_diverse_benchmarks.py
"""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path
import time
from typing import Any

from mmve.engine import verify_candidate
from mmve.llm.extractor import confirm_psir
from mmve.psir.loader import validate_psir
from mmve.psir.oracles import evaluate_psir_decision
from mmve.solver.pipeline import verify_and_solve
from mmve.types import GateDecision, GatePolicy, RuleStatus, sha256_canonical_json


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "diverse_benchmarks_results.json"


def _base_psir(
    pid: str,
    desc: str,
    data: dict[str, Any],
    decision_space: list[dict[str, Any]],
    requirements: list[dict[str, Any]],
    objective: dict[str, Any],
    observations: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], str]:
    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": pid,
        "revision": 1,
        "contract": "declarative",
        "scope": {"instance_id": f"{pid}_v1", "mode": "fixed_instance", "description": desc, "exclusions": []},
        "baseline": {"status": "draft"},
        "sources": [{"id": "bench_spec", "kind": "benchmark", "document": "tahap5_diverse_benchmarks"}],
        "assumptions": [
            {"id": "A-1", "statement": "Deterministic fixed-instance benchmark.", "status": "confirmed", "source_ids": ["bench_spec"]}
        ],
        "open_questions": [],
        "data": data,
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "bench_spec", "transformation": "direct"}
            for k in data
        ],
        "decision_space": decision_space,
        "observations": observations or [],
        "requirements": requirements,
        "objective": objective,
    }
    confirmed, sha = confirm_psir(draft, authority="tahap5_benchmark_lock")
    val = validate_psir(confirmed)
    assert val.pre01_status == RuleStatus.PASSED, f"{pid} PRE-01: {val.issues}"
    assert val.pre02_status == RuleStatus.PASSED, f"{pid} PRE-02: {val.issues}"
    assert val.pre03_status == RuleStatus.PASSED, f"{pid} PRE-03: {val.issues}"
    return confirmed, sha


# ---------------------------------------------------------------------------
# D01: Diet / Blending LP (Fractional Rationals)
# ---------------------------------------------------------------------------


def _build_d01() -> dict[str, Any]:
    psir, sha = _base_psir(
        pid="d01_diet_blending_lp",
        desc="Minimum-cost diet/blending LP with fractional rational nutrient densities.",
        data={
            "foods": ["Oats", "Soy", "Corn"],
            "cost": {"Oats": "5/2", "Soy": "7/2", "Corn": "2"},
            "protein": {"Oats": "3/2", "Soy": "4", "Corn": "1"},
            "calories": {"Oats": "100", "Soy": "150", "Corn": "120"},
            "min_protein": "20",
            "min_calories": "1500",
        },
        decision_space=[{"id": "servings", "shape": "total_map", "value_type": "real", "unit": "kg", "axes": ["/data/foods"]}],
        requirements=[
            {
                "id": "R-NONNEG",
                "rule": "nonneg",
                "statement": "Nonnegative servings.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "f", "in": "/data/foods"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "servings", "keys": [{"var": "f"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "R-PROT",
                "rule": "min_protein",
                "statement": "Total protein >= 20.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "ge",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "f", "in": "/data/foods"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/protein", "keys": [{"var": "f"}]},
                            "right": {"op": "decision", "field": "servings", "keys": [{"var": "f"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/min_protein"},
                },
            },
            {
                "id": "R-CAL",
                "rule": "min_calories",
                "statement": "Total calories >= 1500.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "ge",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "f", "in": "/data/foods"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/calories", "keys": [{"var": "f"}]},
                            "right": {"op": "decision", "field": "servings", "keys": [{"var": "f"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/min_calories"},
                },
            },
        ],
        objective={
            "id": "OBJ-COST",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize total food cost.",
            "source_ids": ["bench_spec"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "f", "in": "/data/foods"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/cost", "keys": [{"var": "f"}]},
                    "right": {"op": "decision", "field": "servings", "keys": [{"var": "f"}]},
                },
            },
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d01_diet_valid",
        "base_units": ["kg", "g", "kcal", "usd"],
        "sets": [{"id": "foods", "members": ["Oats", "Soy", "Corn"]}],
        "parameters": [
            {"id": "c", "for_each": [{"set": "foods", "as": ["f"]}], "unit": {"usd": 1, "kg": -1}, "values": [{"key": ["Oats"], "value": "5/2"}, {"key": ["Soy"], "value": "7/2"}, {"key": ["Corn"], "value": "2"}]},
            {"id": "p", "for_each": [{"set": "foods", "as": ["f"]}], "unit": {"g": 1, "kg": -1}, "values": [{"key": ["Oats"], "value": "3/2"}, {"key": ["Soy"], "value": "4"}, {"key": ["Corn"], "value": "1"}]},
            {"id": "k", "for_each": [{"set": "foods", "as": ["f"]}], "unit": {"kcal": 1, "kg": -1}, "values": [{"key": ["Oats"], "value": "100"}, {"key": ["Soy"], "value": "150"}, {"key": ["Corn"], "value": "120"}]},
            {"id": "Pmin", "for_each": [], "unit": {"g": 1}, "values": [{"key": [], "value": "20"}]},
            {"id": "Kmin", "for_each": [], "unit": {"kcal": 1}, "values": [{"key": [], "value": "1500"}]},
        ],
        "variables": [{"id": "x", "for_each": [{"set": "foods", "as": ["f"]}], "unit": {"kg": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"kg": 1}}}],
        "constraints": [
            {
                "id": "prot_req",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "sum", "over": {"set": "foods", "as": ["f"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "p", "indices": [{"index": "f"}]}, "right": {"op": "variable", "id": "x", "indices": [{"index": "f"}]}}},
                "right": {"op": "parameter", "id": "Pmin", "indices": []},
            },
            {
                "id": "cal_req",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "sum", "over": {"set": "foods", "as": ["f"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "k", "indices": [{"index": "f"}]}, "right": {"op": "variable", "id": "x", "indices": [{"index": "f"}]}}},
                "right": {"op": "parameter", "id": "Kmin", "indices": []},
            },
        ],
        "objective": {
            "id": "cost_obj",
            "sense": "min",
            "expression": {"op": "sum", "over": {"set": "foods", "as": ["f"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "c", "indices": [{"index": "f"}]}, "right": {"op": "variable", "id": "x", "indices": [{"index": "f"}]}}},
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d01_diet_mut"
    mut["constraints"] = [c for c in mut["constraints"] if c["id"] != "cal_req"]
    mapping = [{"field": "servings", "variable": "x", "mode": "direct"}]
    return {
        "domain_id": "D01",
        "name": "Diet / Blending LP (Fractional)",
        "model_class": "LP",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "Drop minimum calorie constraint",
        "expected_mut_rule": "FRM-01",
        "mapping": mapping,
    }


# ---------------------------------------------------------------------------
# D02: 2D Sparse Transportation Network LP (with forbidden arc)
# ---------------------------------------------------------------------------


def _build_d02() -> dict[str, Any]:
    psir, sha = _base_psir(
        pid="d02_sparse_transport_lp",
        desc="2D transportation network LP with forbidden route (F2, W1).",
        data={
            "factories": ["F1", "F2"],
            "warehouses": ["W1", "W2", "W3"],
            "allowed_routes": {"F1": ["W1", "W2", "W3"], "F2": ["W2", "W3"]},
            "supply": {"F1": "30", "F2": "25"},
            "demand": {"W1": "15", "W2": "20", "W3": "15"},
            "cost": {
                "F1": {"W1": "4", "W2": "6", "W3": "9"},
                "F2": {"W1": "1", "W2": "3", "W3": "5"},
            },
        },
        decision_space=[{"id": "ship", "shape": "sparse_tuple", "value_type": "real", "unit": "ton", "axes": ["/data/factories", "/data/warehouses"]}],
        requirements=[
            {
                "id": "R-NONNEG",
                "rule": "nonneg",
                "statement": "Nonnegative shipments.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "f", "in": "/data/factories"}, {"var": "w", "in": "/data/warehouses"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "R-FORBID",
                "rule": "allowed_routes_only",
                "statement": "Zero shipment on disallowed routes.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "f", "in": "/data/factories"}, {"var": "w", "in": "/data/warehouses"}],
                    "body": {
                        "op": "implies",
                        "if": {"op": "not", "arg": {"op": "in_allowed", "table": "/data/allowed_routes", "key_vars": ["f", "w"]}},
                        "then": {"op": "eq", "left": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]}, "right": {"op": "const", "value": "0"}},
                    },
                },
            },
            {
                "id": "R-SUP",
                "rule": "supply_cap",
                "statement": "Factory outflow <= supply.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "f", "in": "/data/factories"}],
                    "body": {
                        "op": "le",
                        "left": {"op": "sum", "for_each": [{"var": "w", "in": "/data/warehouses"}], "body": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]}},
                        "right": {"op": "data", "pointer": "/data/supply", "keys": [{"var": "f"}]},
                    },
                },
            },
            {
                "id": "R-DEM",
                "rule": "demand_met",
                "statement": "Warehouse inflow >= demand.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "w", "in": "/data/warehouses"}],
                    "body": {
                        "op": "ge",
                        "left": {"op": "sum", "for_each": [{"var": "f", "in": "/data/factories"}], "body": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]}},
                        "right": {"op": "data", "pointer": "/data/demand", "keys": [{"var": "w"}]},
                    },
                },
            },
        ],
        objective={
            "id": "OBJ-SHIP",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize shipping cost.",
            "source_ids": ["bench_spec"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "f", "in": "/data/factories"}, {"var": "w", "in": "/data/warehouses"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/cost", "keys": [{"var": "f"}, {"var": "w"}]},
                    "right": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]},
                },
            },
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d02_transport_valid",
        "base_units": ["ton", "usd"],
        "sets": [
            {"id": "factories", "members": ["F1", "F2"]},
            {"id": "warehouses", "members": ["W1", "W2", "W3"]},
            {"id": "routes", "axes": ["factories", "warehouses"], "members": [["F1", "W1"], ["F1", "W2"], ["F1", "W3"], ["F2", "W2"], ["F2", "W3"]]},
        ],
        "parameters": [
            {"id": "sup", "for_each": [{"set": "factories", "as": ["f"]}], "unit": {"ton": 1}, "values": [{"key": ["F1"], "value": "30"}, {"key": ["F2"], "value": "25"}]},
            {"id": "dem", "for_each": [{"set": "warehouses", "as": ["w"]}], "unit": {"ton": 1}, "values": [{"key": ["W1"], "value": "15"}, {"key": ["W2"], "value": "20"}, {"key": ["W3"], "value": "15"}]},
            {
                "id": "cost",
                "for_each": [{"set": "routes", "as": ["f", "w"]}],
                "unit": {"usd": 1, "ton": -1},
                "values": [
                    {"key": ["F1", "W1"], "value": "4"},
                    {"key": ["F1", "W2"], "value": "6"},
                    {"key": ["F1", "W3"], "value": "9"},
                    {"key": ["F2", "W2"], "value": "3"},
                    {"key": ["F2", "W3"], "value": "5"},
                ],
            },
        ],
        "variables": [{"id": "flow", "for_each": [{"set": "routes", "as": ["f", "w"]}], "unit": {"ton": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"ton": 1}}}],
        "constraints": [
            {
                "id": "cap_sup",
                "for_each": [{"set": "factories", "as": ["ff"]}],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "routes", "as": ["f", "w"]}, "where": [{"left": {"index": "f"}, "right": {"index": "ff"}}], "body": {"op": "variable", "id": "flow", "indices": [{"index": "f"}, {"index": "w"}]}},
                "right": {"op": "parameter", "id": "sup", "indices": [{"index": "ff"}]},
            },
            {
                "id": "req_dem",
                "for_each": [{"set": "warehouses", "as": ["ww"]}],
                "relation": "ge",
                "left": {"op": "sum", "over": {"set": "routes", "as": ["f", "w"]}, "where": [{"left": {"index": "w"}, "right": {"index": "ww"}}], "body": {"op": "variable", "id": "flow", "indices": [{"index": "f"}, {"index": "w"}]}},
                "right": {"op": "parameter", "id": "dem", "indices": [{"index": "ww"}]},
            },
        ],
        "objective": {
            "id": "tot_cost",
            "sense": "min",
            "expression": {"op": "sum", "over": {"set": "routes", "as": ["f", "w"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "cost", "indices": [{"index": "f"}, {"index": "w"}]}, "right": {"op": "variable", "id": "flow", "indices": [{"index": "f"}, {"index": "w"}]}}},
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d02_transport_mut"
    mut["sets"][2]["members"].append(["F2", "W1"])
    mut["parameters"][2]["values"].append({"key": ["F2", "W1"], "value": "1"})
    mapping = [{"field": "ship", "variable": "flow", "mode": "zero_outside_support"}]
    return {
        "domain_id": "D02",
        "name": "2D Sparse Transportation Network LP",
        "model_class": "LP",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "Allow forbidden cheap route (F2, W1) in support set",
        "expected_mut_rule": "FRM-01",
        "mapping": mapping,
    }


# ---------------------------------------------------------------------------
# D03: 0-1 Knapsack Binary IP (5 items)
# ---------------------------------------------------------------------------


def _build_d03() -> dict[str, Any]:
    items = ["I1", "I2", "I3", "I4", "I5"]
    w = {"I1": "4", "I2": "5", "I3": "7", "I4": "3", "I5": "6"}
    v = {"I1": "12", "I2": "16", "I3": "21", "I4": "10", "I5": "17"}
    psir, sha = _base_psir(
        pid="d03_knapsack_5_ip",
        desc="5-item 0-1 Knapsack binary IP with weight limit 14 kg.",
        data={"items": items, "weight": w, "value": v, "cap": "14"},
        decision_space=[{"id": "take", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/items"]}],
        requirements=[
            {
                "id": "R-BIN",
                "rule": "binary",
                "statement": "Each item 0 or 1.",
                "source_ids": ["bench_spec"],
                "predicate": {"op": "forall", "for_each": [{"var": "i", "in": "/data/items"}], "body": {"op": "is_binary", "arg": {"op": "decision", "field": "take", "keys": [{"var": "i"}]}}},
            },
            {
                "id": "R-CAP",
                "rule": "weight_cap",
                "statement": "Total weight <= 14.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "le",
                    "left": {"op": "sum", "for_each": [{"var": "i", "in": "/data/items"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/weight", "keys": [{"var": "i"}]}, "right": {"op": "decision", "field": "take", "keys": [{"var": "i"}]}}},
                    "right": {"op": "data", "pointer": "/data/cap"},
                },
            },
        ],
        objective={
            "id": "OBJ-VAL",
            "direction": "max",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Maximize total value.",
            "source_ids": ["bench_spec"],
            "expression": {"op": "sum", "for_each": [{"var": "i", "in": "/data/items"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/value", "keys": [{"var": "i"}]}, "right": {"op": "decision", "field": "take", "keys": [{"var": "i"}]}}},
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d03_knapsack_valid",
        "base_units": ["kg", "usd"],
        "sets": [{"id": "items", "members": items}],
        "parameters": [
            {"id": "w", "for_each": [{"set": "items", "as": ["i"]}], "unit": {"kg": 1}, "values": [{"key": [k], "value": w[k]} for k in items]},
            {"id": "v", "for_each": [{"set": "items", "as": ["i"]}], "unit": {"usd": 1}, "values": [{"key": [k], "value": v[k]} for k in items]},
            {"id": "W", "for_each": [], "unit": {"kg": 1}, "values": [{"key": [], "value": "14"}]},
        ],
        "variables": [{"id": "x", "for_each": [{"set": "items", "as": ["i"]}], "unit": {}, "domain": "binary"}],
        "constraints": [
            {
                "id": "wt_cap",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "items", "as": ["i"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "w", "indices": [{"index": "i"}]}, "right": {"op": "variable", "id": "x", "indices": [{"index": "i"}]}}},
                "right": {"op": "parameter", "id": "W", "indices": []},
            }
        ],
        "objective": {
            "id": "tot_v",
            "sense": "max",
            "expression": {"op": "sum", "over": {"set": "items", "as": ["i"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "v", "indices": [{"index": "i"}]}, "right": {"op": "variable", "id": "x", "indices": [{"index": "i"}]}}},
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d03_knapsack_mut"
    mut["variables"][0]["domain"] = "real"
    mut["variables"][0]["lower"] = {"op": "literal", "value": "0", "unit": {}}
    mut["variables"][0]["upper"] = {"op": "literal", "value": "1", "unit": {}}
    mapping = [{"field": "take", "variable": "x", "mode": "direct"}]
    return {
        "domain_id": "D03",
        "name": "0-1 Knapsack Binary IP (5 Items)",
        "model_class": "IP_BINARY",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "LP relaxation: change binary domain to continuous [0, 1]",
        "expected_mut_rule": "FRM-01",
        "mapping": mapping,
    }


# ---------------------------------------------------------------------------
# D04: Set Covering Binary IP (4 Locations x 4 Zones)
# ---------------------------------------------------------------------------


def _build_d04() -> dict[str, Any]:
    locs = ["L1", "L2", "L3", "L4"]
    zones = ["Z1", "Z2", "Z3", "Z4"]
    cost = {"L1": "50", "L2": "40", "L3": "60", "L4": "35"}
    # cover[z][l] = 1 if location l covers zone z
    cover = {
        "Z1": {"L1": "1", "L2": "1", "L3": "0", "L4": "0"},
        "Z2": {"L1": "1", "L2": "0", "L3": "1", "L4": "0"},
        "Z3": {"L1": "0", "L2": "1", "L3": "1", "L4": "1"},
        "Z4": {"L1": "0", "L2": "0", "L3": "1", "L4": "1"},
    }
    psir, sha = _base_psir(
        pid="d04_set_covering_ip",
        desc="Minimum-cost set covering IP for 4 zones across 4 candidate station locations.",
        data={"locs": locs, "zones": zones, "cost": cost, "cover": cover},
        decision_space=[{"id": "build", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/locs"]}],
        requirements=[
            {
                "id": "R-BIN",
                "rule": "binary",
                "statement": "Each location built 0 or 1.",
                "source_ids": ["bench_spec"],
                "predicate": {"op": "forall", "for_each": [{"var": "l", "in": "/data/locs"}], "body": {"op": "is_binary", "arg": {"op": "decision", "field": "build", "keys": [{"var": "l"}]}}},
            },
            {
                "id": "R-COVER",
                "rule": "cover_all_zones",
                "statement": "Every zone covered by at least 1 station.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "z", "in": "/data/zones"}],
                    "body": {
                        "op": "ge",
                        "left": {"op": "sum", "for_each": [{"var": "l", "in": "/data/locs"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/cover", "keys": [{"var": "z"}, {"var": "l"}]}, "right": {"op": "decision", "field": "build", "keys": [{"var": "l"}]}}},
                        "right": {"op": "const", "value": "1"},
                    },
                },
            },
        ],
        objective={
            "id": "OBJ-COST",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize total build cost.",
            "source_ids": ["bench_spec"],
            "expression": {"op": "sum", "for_each": [{"var": "l", "in": "/data/locs"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/cost", "keys": [{"var": "l"}]}, "right": {"op": "decision", "field": "build", "keys": [{"var": "l"}]}}},
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d04_setcover_valid",
        "base_units": ["usd"],
        "sets": [{"id": "locs", "members": locs}, {"id": "zones", "members": zones}],
        "parameters": [
            {"id": "c", "for_each": [{"set": "locs", "as": ["l"]}], "unit": {"usd": 1}, "values": [{"key": [l], "value": cost[l]} for l in locs]},
            {"id": "a", "for_each": [{"set": "zones", "as": ["z"]}, {"set": "locs", "as": ["l"]}], "unit": {}, "values": [{"key": [z, l], "value": cover[z][l]} for z in zones for l in locs]},
        ],
        "variables": [{"id": "y", "for_each": [{"set": "locs", "as": ["l"]}], "unit": {}, "domain": "binary"}],
        "constraints": [
            {
                "id": "cover_zone",
                "for_each": [{"set": "zones", "as": ["z"]}],
                "relation": "ge",
                "left": {"op": "sum", "over": {"set": "locs", "as": ["l"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "a", "indices": [{"index": "z"}, {"index": "l"}]}, "right": {"op": "variable", "id": "y", "indices": [{"index": "l"}]}}},
                "right": {"op": "literal", "value": "1", "unit": {}},
            }
        ],
        "objective": {
            "id": "tot_c",
            "sense": "min",
            "expression": {"op": "sum", "over": {"set": "locs", "as": ["l"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "c", "indices": [{"index": "l"}]}, "right": {"op": "variable", "id": "y", "indices": [{"index": "l"}]}}},
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d04_setcover_mut"
    mut["constraints"][0]["relation"] = "eq"  # Set partitioning instead of set covering!
    mapping = [{"field": "build", "variable": "y", "mode": "direct"}]
    return {
        "domain_id": "D04",
        "name": "Set Covering Binary IP (4x4)",
        "model_class": "IP_BINARY",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "Strengthen coverage >= 1 to exact partitioning == 1",
        "expected_mut_rule": "FRM-02",
        "mapping": mapping,
    }


# ---------------------------------------------------------------------------
# D05: General Integer Machine Investment IP
# ---------------------------------------------------------------------------


def _build_d05() -> dict[str, Any]:
    types = ["M1", "M2", "M3"]
    cost = {"M1": "100", "M2": "160", "M3": "240"}
    out = {"M1": "4", "M2": "7", "M3": "11"}
    area = {"M1": "5", "M2": "8", "M3": "12"}
    psir, sha = _base_psir(
        pid="d05_machine_count_ip",
        desc="General integer IP selecting machine counts to meet output >= 25 within floor area <= 40 m2.",
        data={"types": types, "cost": cost, "output": out, "area": area, "min_output": "25", "max_area": "40"},
        decision_space=[{"id": "count", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/types"]}],
        requirements=[
            {
                "id": "R-INT-NN",
                "rule": "nonneg_int",
                "statement": "Machine counts are nonnegative integers.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "m", "in": "/data/types"}],
                    "body": {
                        "op": "and",
                        "args": [
                            {"op": "is_int", "arg": {"op": "decision", "field": "count", "keys": [{"var": "m"}]}},
                            {"op": "ge", "left": {"op": "decision", "field": "count", "keys": [{"var": "m"}]}, "right": {"op": "const", "value": "0"}},
                        ],
                    },
                },
            },
            {
                "id": "R-OUT",
                "rule": "min_output",
                "statement": "Total output >= 25.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "ge",
                    "left": {"op": "sum", "for_each": [{"var": "m", "in": "/data/types"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/output", "keys": [{"var": "m"}]}, "right": {"op": "decision", "field": "count", "keys": [{"var": "m"}]}}},
                    "right": {"op": "data", "pointer": "/data/min_output"},
                },
            },
            {
                "id": "R-AREA",
                "rule": "max_area",
                "statement": "Total area <= 40.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "le",
                    "left": {"op": "sum", "for_each": [{"var": "m", "in": "/data/types"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/area", "keys": [{"var": "m"}]}, "right": {"op": "decision", "field": "count", "keys": [{"var": "m"}]}}},
                    "right": {"op": "data", "pointer": "/data/max_area"},
                },
            },
        ],
        objective={
            "id": "OBJ-CAPEX",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize investment cost.",
            "source_ids": ["bench_spec"],
            "expression": {"op": "sum", "for_each": [{"var": "m", "in": "/data/types"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/cost", "keys": [{"var": "m"}]}, "right": {"op": "decision", "field": "count", "keys": [{"var": "m"}]}}},
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d05_machine_valid",
        "base_units": ["unit", "m2", "usd"],
        "sets": [{"id": "types", "members": types}],
        "parameters": [
            {"id": "c", "for_each": [{"set": "types", "as": ["m"]}], "unit": {"usd": 1}, "values": [{"key": [t], "value": cost[t]} for t in types]},
            {"id": "o", "for_each": [{"set": "types", "as": ["m"]}], "unit": {"unit": 1}, "values": [{"key": [t], "value": out[t]} for t in types]},
            {"id": "a", "for_each": [{"set": "types", "as": ["m"]}], "unit": {"m2": 1}, "values": [{"key": [t], "value": area[t]} for t in types]},
            {"id": "Omin", "for_each": [], "unit": {"unit": 1}, "values": [{"key": [], "value": "25"}]},
            {"id": "Amax", "for_each": [], "unit": {"m2": 1}, "values": [{"key": [], "value": "40"}]},
        ],
        "variables": [{"id": "n", "for_each": [{"set": "types", "as": ["m"]}], "unit": {}, "domain": "integer", "lower": {"op": "literal", "value": "0", "unit": {}}}],
        "constraints": [
            {
                "id": "out_req",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "sum", "over": {"set": "types", "as": ["m"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "o", "indices": [{"index": "m"}]}, "right": {"op": "variable", "id": "n", "indices": [{"index": "m"}]}}},
                "right": {"op": "parameter", "id": "Omin", "indices": []},
            },
            {
                "id": "area_lim",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "types", "as": ["m"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "a", "indices": [{"index": "m"}]}, "right": {"op": "variable", "id": "n", "indices": [{"index": "m"}]}}},
                "right": {"op": "parameter", "id": "Amax", "indices": []},
            },
        ],
        "objective": {
            "id": "capex",
            "sense": "min",
            "expression": {"op": "sum", "over": {"set": "types", "as": ["m"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "c", "indices": [{"index": "m"}]}, "right": {"op": "variable", "id": "n", "indices": [{"index": "m"}]}}},
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d05_machine_mut"
    mut["parameters"][3]["values"][0]["value"] = "28"  # tighter target 28 instead of 25
    mapping = [{"field": "count", "variable": "n", "mode": "direct"}]
    return {
        "domain_id": "D05",
        "name": "General Integer Machine Count IP",
        "model_class": "IP_GENERAL",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "Tighten minimum output target from 25 to 28",
        "expected_mut_rule": "FRM-02",
        "mapping": mapping,
    }


# ---------------------------------------------------------------------------
# D06: Capacitated Facility Location MILP (Fixed-Charge Big-M Linking)
# ---------------------------------------------------------------------------


def _build_d06() -> dict[str, Any]:
    whs = ["W1", "W2"]
    custs = ["C1", "C2", "C3"]
    fixed = {"W1": "500", "W2": "400"}
    cap = {"W1": "60", "W2": "50"}
    dem = {"C1": "20", "C2": "25", "C3": "15"}
    ship_c = {
        "W1": {"C1": "4", "C2": "6", "C3": "5"},
        "W2": {"C1": "7", "C2": "3", "C3": "4"},
    }
    psir, sha = _base_psir(
        pid="d06_facility_location_milp",
        desc="Capacitated facility location MILP with binary warehouse opening and continuous shipments.",
        data={"whs": whs, "custs": custs, "fixed": fixed, "cap": cap, "dem": dem, "ship_cost": ship_c},
        decision_space=[
            {"id": "open_w", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/whs"]},
            {"id": "ship", "shape": "sparse_tuple", "value_type": "real", "unit": "ton", "axes": ["/data/whs", "/data/custs"]},
        ],
        requirements=[
            {
                "id": "R-OPEN-BIN",
                "rule": "binary_open",
                "statement": "open_w is binary.",
                "source_ids": ["bench_spec"],
                "predicate": {"op": "forall", "for_each": [{"var": "w", "in": "/data/whs"}], "body": {"op": "is_binary", "arg": {"op": "decision", "field": "open_w", "keys": [{"var": "w"}]}}},
            },
            {
                "id": "R-SHIP-NN",
                "rule": "nonneg_ship",
                "statement": "Shipments >= 0.",
                "source_ids": ["bench_spec"],
                "predicate": {"op": "forall", "for_each": [{"var": "w", "in": "/data/whs"}, {"var": "c", "in": "/data/custs"}], "body": {"op": "ge", "left": {"op": "decision", "field": "ship", "keys": [{"var": "w"}, {"var": "c"}]}, "right": {"op": "const", "value": "0"}}},
            },
            {
                "id": "R-LINK-CLOSED",
                "rule": "closed_no_ship",
                "statement": "If warehouse closed, total shipment == 0.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "w", "in": "/data/whs"}],
                    "body": {
                        "op": "implies",
                        "if": {"op": "eq", "left": {"op": "decision", "field": "open_w", "keys": [{"var": "w"}]}, "right": {"op": "const", "value": "0"}},
                        "then": {"op": "eq", "left": {"op": "sum", "for_each": [{"var": "c", "in": "/data/custs"}], "body": {"op": "decision", "field": "ship", "keys": [{"var": "w"}, {"var": "c"}]}}, "right": {"op": "const", "value": "0"}},
                    },
                },
            },
            {
                "id": "R-CAP",
                "rule": "wh_capacity",
                "statement": "Total shipment from warehouse <= capacity.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "w", "in": "/data/whs"}],
                    "body": {"op": "le", "left": {"op": "sum", "for_each": [{"var": "c", "in": "/data/custs"}], "body": {"op": "decision", "field": "ship", "keys": [{"var": "w"}, {"var": "c"}]}}, "right": {"op": "data", "pointer": "/data/cap", "keys": [{"var": "w"}]}},
                },
            },
            {
                "id": "R-DEM",
                "rule": "meet_demand",
                "statement": "Customer demand met exactly.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "c", "in": "/data/custs"}],
                    "body": {"op": "eq", "left": {"op": "sum", "for_each": [{"var": "w", "in": "/data/whs"}], "body": {"op": "decision", "field": "ship", "keys": [{"var": "w"}, {"var": "c"}]}}, "right": {"op": "data", "pointer": "/data/dem", "keys": [{"var": "c"}]}},
                },
            },
        ],
        objective={
            "id": "OBJ-TOT",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize fixed opening + shipping cost.",
            "source_ids": ["bench_spec"],
            "expression": {
                "op": "add",
                "args": [
                    {"op": "sum", "for_each": [{"var": "w", "in": "/data/whs"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/fixed", "keys": [{"var": "w"}]}, "right": {"op": "decision", "field": "open_w", "keys": [{"var": "w"}]}}},
                    {"op": "sum", "for_each": [{"var": "w", "in": "/data/whs"}, {"var": "c", "in": "/data/custs"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/ship_cost", "keys": [{"var": "w"}, {"var": "c"}]}, "right": {"op": "decision", "field": "ship", "keys": [{"var": "w"}, {"var": "c"}]}}},
                ],
            },
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d06_cflp_valid",
        "base_units": ["ton", "usd"],
        "sets": [{"id": "whs", "members": whs}, {"id": "custs", "members": custs}],
        "parameters": [
            {"id": "F", "for_each": [{"set": "whs", "as": ["w"]}], "unit": {"usd": 1}, "values": [{"key": [w], "value": fixed[w]} for w in whs]},
            {"id": "Cap", "for_each": [{"set": "whs", "as": ["w"]}], "unit": {"ton": 1}, "values": [{"key": [w], "value": cap[w]} for w in whs]},
            {"id": "D", "for_each": [{"set": "custs", "as": ["c"]}], "unit": {"ton": 1}, "values": [{"key": [c], "value": dem[c]} for c in custs]},
            {"id": "sc", "for_each": [{"set": "whs", "as": ["w"]}, {"set": "custs", "as": ["c"]}], "unit": {"usd": 1, "ton": -1}, "values": [{"key": [w, c], "value": ship_c[w][c]} for w in whs for c in custs]},
        ],
        "variables": [
            {"id": "y", "for_each": [{"set": "whs", "as": ["w"]}], "unit": {}, "domain": "binary"},
            {"id": "x", "for_each": [{"set": "whs", "as": ["w"]}, {"set": "custs", "as": ["c"]}], "unit": {"ton": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"ton": 1}}},
        ],
        "constraints": [
            {
                "id": "bigm_cap",
                "for_each": [{"set": "whs", "as": ["w"]}],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "custs", "as": ["c"]}, "body": {"op": "variable", "id": "x", "indices": [{"index": "w"}, {"index": "c"}]}},
                "right": {"op": "mul", "left": {"op": "parameter", "id": "Cap", "indices": [{"index": "w"}]}, "right": {"op": "variable", "id": "y", "indices": [{"index": "w"}]}},
            },
            {
                "id": "dem_eq",
                "for_each": [{"set": "custs", "as": ["c"]}],
                "relation": "eq",
                "left": {"op": "sum", "over": {"set": "whs", "as": ["w"]}, "body": {"op": "variable", "id": "x", "indices": [{"index": "w"}, {"index": "c"}]}},
                "right": {"op": "parameter", "id": "D", "indices": [{"index": "c"}]},
            },
        ],
        "objective": {
            "id": "tot_cost",
            "sense": "min",
            "expression": {
                "op": "add",
                "args": [
                    {"op": "sum", "over": {"set": "whs", "as": ["w"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "F", "indices": [{"index": "w"}]}, "right": {"op": "variable", "id": "y", "indices": [{"index": "w"}]}}},
                    {"op": "sum", "over": {"set": "whs", "as": ["w"]}, "body": {"op": "sum", "over": {"set": "custs", "as": ["c"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "sc", "indices": [{"index": "w"}, {"index": "c"}]}, "right": {"op": "variable", "id": "x", "indices": [{"index": "w"}, {"index": "c"}]}}}},
                ],
            },
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d06_cflp_mut"
    # Classic Big-M too small bug: 1/2 * Cap[w] * y[w]
    mut["constraints"][0]["right"] = {
        "op": "mul",
        "left": {"op": "literal", "value": "1/2", "unit": {}},
        "right": mut["constraints"][0]["right"],
    }
    mapping = [
        {"field": "open_w", "variable": "y", "mode": "direct"},
        {"field": "ship", "variable": "x", "mode": "direct"},
    ]
    return {
        "domain_id": "D06",
        "name": "Capacitated Facility Location MILP (Big-M)",
        "model_class": "MILP",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "Big-M too small: scale linking capacity by 1/2 (cuts valid plans)",
        "expected_mut_rule": "FRM-02",
        "mapping": mapping,
    }


# ---------------------------------------------------------------------------
# D07: Semi-Continuous Minimum-Lot-Size Production MILP
# ---------------------------------------------------------------------------


def _build_d07() -> dict[str, Any]:
    lines = ["L1", "L2"]
    min_lot = {"L1": "10", "L2": "15"}
    max_cap = {"L1": "40", "L2": "50"}
    profit = {"L1": "30", "L2": "25"}
    setup = {"L1": "200", "L2": "180"}
    psir, sha = _base_psir(
        pid="d07_min_lot_semicontinuous_milp",
        desc="Semi-continuous MILP: if line runs, min_lot <= prod <= max_cap; else prod == 0; budget sum prod <= 60.",
        data={"lines": lines, "min_lot": min_lot, "max_cap": max_cap, "profit": profit, "setup": setup, "total_cap": "60"},
        decision_space=[
            {"id": "run", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/lines"]},
            {"id": "prod", "shape": "total_map", "value_type": "real", "unit": "unit", "axes": ["/data/lines"]},
        ],
        requirements=[
            {"id": "R-BIN", "rule": "binary_run", "statement": "run is binary.", "source_ids": ["bench_spec"], "predicate": {"op": "forall", "for_each": [{"var": "l", "in": "/data/lines"}], "body": {"op": "is_binary", "arg": {"op": "decision", "field": "run", "keys": [{"var": "l"}]}}}},
            {
                "id": "R-OFF",
                "rule": "off_zero",
                "statement": "If run==0 then prod==0.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "l", "in": "/data/lines"}],
                    "body": {"op": "implies", "if": {"op": "eq", "left": {"op": "decision", "field": "run", "keys": [{"var": "l"}]}, "right": {"op": "const", "value": "0"}}, "then": {"op": "eq", "left": {"op": "decision", "field": "prod", "keys": [{"var": "l"}]}, "right": {"op": "const", "value": "0"}}},
                },
            },
            {
                "id": "R-ON",
                "rule": "on_bounds",
                "statement": "If run==1 then min_lot <= prod <= max_cap.",
                "source_ids": ["bench_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "l", "in": "/data/lines"}],
                    "body": {
                        "op": "implies",
                        "if": {"op": "eq", "left": {"op": "decision", "field": "run", "keys": [{"var": "l"}]}, "right": {"op": "const", "value": "1"}},
                        "then": {
                            "op": "and",
                            "args": [
                                {"op": "ge", "left": {"op": "decision", "field": "prod", "keys": [{"var": "l"}]}, "right": {"op": "data", "pointer": "/data/min_lot", "keys": [{"var": "l"}]}},
                                {"op": "le", "left": {"op": "decision", "field": "prod", "keys": [{"var": "l"}]}, "right": {"op": "data", "pointer": "/data/max_cap", "keys": [{"var": "l"}]}},
                            ],
                        },
                    },
                },
            },
            {
                "id": "R-TOT",
                "rule": "total_cap",
                "statement": "Total prod <= 60.",
                "source_ids": ["bench_spec"],
                "predicate": {"op": "le", "left": {"op": "sum", "for_each": [{"var": "l", "in": "/data/lines"}], "body": {"op": "decision", "field": "prod", "keys": [{"var": "l"}]}}, "right": {"op": "data", "pointer": "/data/total_cap"}},
            },
        ],
        objective={
            "id": "OBJ-NET",
            "direction": "max",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Maximize profit minus setup cost.",
            "source_ids": ["bench_spec"],
            "expression": {
                "op": "sub",
                "left": {"op": "sum", "for_each": [{"var": "l", "in": "/data/lines"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/profit", "keys": [{"var": "l"}]}, "right": {"op": "decision", "field": "prod", "keys": [{"var": "l"}]}}},
                "right": {"op": "sum", "for_each": [{"var": "l", "in": "/data/lines"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/setup", "keys": [{"var": "l"}]}, "right": {"op": "decision", "field": "run", "keys": [{"var": "l"}]}}},
            },
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d07_semicont_valid",
        "base_units": ["unit", "usd"],
        "sets": [{"id": "lines", "members": lines}],
        "parameters": [
            {"id": "Lmin", "for_each": [{"set": "lines", "as": ["l"]}], "unit": {"unit": 1}, "values": [{"key": [k], "value": min_lot[k]} for k in lines]},
            {"id": "Umax", "for_each": [{"set": "lines", "as": ["l"]}], "unit": {"unit": 1}, "values": [{"key": [k], "value": max_cap[k]} for k in lines]},
            {"id": "p", "for_each": [{"set": "lines", "as": ["l"]}], "unit": {"usd": 1, "unit": -1}, "values": [{"key": [k], "value": profit[k]} for k in lines]},
            {"id": "F", "for_each": [{"set": "lines", "as": ["l"]}], "unit": {"usd": 1}, "values": [{"key": [k], "value": setup[k]} for k in lines]},
            {"id": "Tcap", "for_each": [], "unit": {"unit": 1}, "values": [{"key": [], "value": "60"}]},
        ],
        "variables": [
            {"id": "z", "for_each": [{"set": "lines", "as": ["l"]}], "unit": {}, "domain": "binary"},
            {"id": "q", "for_each": [{"set": "lines", "as": ["l"]}], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
        ],
        "constraints": [
            {
                "id": "min_lot_link",
                "for_each": [{"set": "lines", "as": ["l"]}],
                "relation": "ge",
                "left": {"op": "variable", "id": "q", "indices": [{"index": "l"}]},
                "right": {"op": "mul", "left": {"op": "parameter", "id": "Lmin", "indices": [{"index": "l"}]}, "right": {"op": "variable", "id": "z", "indices": [{"index": "l"}]}},
            },
            {
                "id": "max_cap_link",
                "for_each": [{"set": "lines", "as": ["l"]}],
                "relation": "le",
                "left": {"op": "variable", "id": "q", "indices": [{"index": "l"}]},
                "right": {"op": "mul", "left": {"op": "parameter", "id": "Umax", "indices": [{"index": "l"}]}, "right": {"op": "variable", "id": "z", "indices": [{"index": "l"}]}},
            },
            {
                "id": "tot_cap",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "lines", "as": ["l"]}, "body": {"op": "variable", "id": "q", "indices": [{"index": "l"}]}},
                "right": {"op": "parameter", "id": "Tcap", "indices": []},
            },
        ],
        "objective": {
            "id": "net_prof",
            "sense": "max",
            "expression": {
                "op": "add",
                "args": [
                    {"op": "sum", "over": {"set": "lines", "as": ["l"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "p", "indices": [{"index": "l"}]}, "right": {"op": "variable", "id": "q", "indices": [{"index": "l"}]}}},
                    {"op": "neg", "arg": {"op": "sum", "over": {"set": "lines", "as": ["l"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "F", "indices": [{"index": "l"}]}, "right": {"op": "variable", "id": "z", "indices": [{"index": "l"}]}}}},
                ],
            },
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d07_semicont_mut"
    mut["constraints"] = [c for c in mut["constraints"] if c["id"] != "min_lot_link"]
    mapping = [
        {"field": "run", "variable": "z", "mode": "direct"},
        {"field": "prod", "variable": "q", "mode": "direct"},
    ]
    return {
        "domain_id": "D07",
        "name": "Semi-Continuous Minimum-Lot-Size MILP",
        "model_class": "MILP",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "Omit minimum-lot lower linking constraint q[l] >= Lmin[l] * z[l]",
        "expected_mut_rule": "FRM-01",
        "mapping": mapping,
    }


# ---------------------------------------------------------------------------
# D08: 3-Period Lot-Sizing & Inventory MILP (prev_obs Recurrence + PO-OBS)
# ---------------------------------------------------------------------------


def _build_d08() -> dict[str, Any]:
    periods = ["T1", "T2", "T3"]
    dem = {"T1": "5", "T2": "8", "T3": "6"}
    cap = {"T1": "12", "T2": "12", "T3": "12"}
    setup = {"T1": "400", "T2": "450", "T3": "400"}
    buy = {"T1": "20", "T2": "25", "T3": "22"}
    hold = {"T1": "5", "T2": "5", "T3": "5"}
    psir, sha = _base_psir(
        pid="d08_3period_lotsizing_milp",
        desc="3-period lot-sizing MILP with prev_obs inventory recurrence and derived observation verification.",
        data={"periods": periods, "init_stock": "2", "demand": dem, "cap": cap, "setup": setup, "buy": buy, "hold": hold},
        decision_space=[
            {"id": "order", "shape": "total_map", "value_type": "real", "unit": "kg", "axes": ["/data/periods"]},
            {"id": "open", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/periods"]},
        ],
        observations=[
            {
                "id": "stock_end",
                "value_type": "real",
                "unit": "kg",
                "axes": ["/data/periods"],
                "definition": {
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "initial": {"op": "data", "pointer": "/data/init_stock"},
                    "recurrence": {
                        "op": "sub",
                        "left": {"op": "add", "args": [{"op": "prev_obs", "id": "stock_end"}, {"op": "decision", "field": "order", "keys": [{"var": "t"}]}]},
                        "right": {"op": "data", "pointer": "/data/demand", "keys": [{"var": "t"}]},
                    },
                },
            }
        ],
        requirements=[
            {"id": "R-ORD-NN", "rule": "nonneg_order", "statement": "order >= 0.", "source_ids": ["bench_spec"], "predicate": {"op": "forall", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "ge", "left": {"op": "decision", "field": "order", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}}}},
            {"id": "R-OPEN-BIN", "rule": "binary_open", "statement": "open is binary.", "source_ids": ["bench_spec"], "predicate": {"op": "forall", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "is_binary", "arg": {"op": "decision", "field": "open", "keys": [{"var": "t"}]}}}},
            {"id": "R-CLOSED", "rule": "closed_no_order", "statement": "If open==0 then order==0.", "source_ids": ["bench_spec"], "predicate": {"op": "forall", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "implies", "if": {"op": "eq", "left": {"op": "decision", "field": "open", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}}, "then": {"op": "eq", "left": {"op": "decision", "field": "order", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}}}}},
            {"id": "R-CAP", "rule": "order_cap", "statement": "order <= cap.", "source_ids": ["bench_spec"], "predicate": {"op": "forall", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "le", "left": {"op": "decision", "field": "order", "keys": [{"var": "t"}]}, "right": {"op": "data", "pointer": "/data/cap", "keys": [{"var": "t"}]}}}},
            {"id": "R-STK-NN", "rule": "nonneg_stock", "statement": "stock_end >= 0.", "source_ids": ["bench_spec"], "predicate": {"op": "forall", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "ge", "left": {"op": "obs", "id": "stock_end", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}}}},
        ],
        objective={
            "id": "OBJ-LOT",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize setup + purchase + holding cost.",
            "source_ids": ["bench_spec"],
            "expression": {
                "op": "add",
                "args": [
                    {"op": "sum", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/setup", "keys": [{"var": "t"}]}, "right": {"op": "decision", "field": "open", "keys": [{"var": "t"}]}}},
                    {"op": "sum", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/buy", "keys": [{"var": "t"}]}, "right": {"op": "decision", "field": "order", "keys": [{"var": "t"}]}}},
                    {"op": "sum", "for_each": [{"var": "t", "in": "/data/periods"}], "body": {"op": "mul", "left": {"op": "data", "pointer": "/data/hold", "keys": [{"var": "t"}]}, "right": {"op": "obs", "id": "stock_end", "keys": [{"var": "t"}]}}},
                ],
            },
        },
    )
    mir = {
        "mir_version": "0.1.0",
        "model_id": "d08_lotsizing_valid",
        "base_units": ["kg", "usd"],
        "sets": [{"id": "periods", "members": periods}],
        "parameters": [
            {"id": "s0", "for_each": [], "unit": {"kg": 1}, "values": [{"key": [], "value": "2"}]},
            {"id": "d", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "values": [{"key": [p], "value": dem[p]} for p in periods]},
            {"id": "cap", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "values": [{"key": [p], "value": cap[p]} for p in periods]},
            {"id": "F", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"usd": 1}, "values": [{"key": [p], "value": setup[p]} for p in periods]},
            {"id": "c", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"usd": 1, "kg": -1}, "values": [{"key": [p], "value": buy[p]} for p in periods]},
            {"id": "h", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"usd": 1, "kg": -1}, "values": [{"key": [p], "value": hold[p]} for p in periods]},
        ],
        "variables": [
            {"id": "ord", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"kg": 1}}},
            {"id": "opn", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {}, "domain": "binary"},
            {"id": "stk", "for_each": [{"set": "periods", "as": ["t"]}], "unit": {"kg": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"kg": 1}}},
        ],
        "constraints": [
            {
                "id": "cap_link",
                "for_each": [{"set": "periods", "as": ["t"]}],
                "relation": "le",
                "left": {"op": "variable", "id": "ord", "indices": [{"index": "t"}]},
                "right": {"op": "mul", "left": {"op": "parameter", "id": "cap", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "opn", "indices": [{"index": "t"}]}},
            },
            {
                "id": "bal_t1",
                "for_each": [],
                "relation": "eq",
                "left": {"op": "variable", "id": "stk", "indices": [{"member": "T1"}]},
                "right": {"op": "add", "args": [{"op": "parameter", "id": "s0", "indices": []}, {"op": "variable", "id": "ord", "indices": [{"member": "T1"}]}, {"op": "neg", "arg": {"op": "parameter", "id": "d", "indices": [{"member": "T1"}]}}]},
            },
            {
                "id": "bal_t2",
                "for_each": [],
                "relation": "eq",
                "left": {"op": "variable", "id": "stk", "indices": [{"member": "T2"}]},
                "right": {"op": "add", "args": [{"op": "variable", "id": "stk", "indices": [{"member": "T1"}]}, {"op": "variable", "id": "ord", "indices": [{"member": "T2"}]}, {"op": "neg", "arg": {"op": "parameter", "id": "d", "indices": [{"member": "T2"}]}}]},
            },
            {
                "id": "bal_t3",
                "for_each": [],
                "relation": "eq",
                "left": {"op": "variable", "id": "stk", "indices": [{"member": "T3"}]},
                "right": {"op": "add", "args": [{"op": "variable", "id": "stk", "indices": [{"member": "T2"}]}, {"op": "variable", "id": "ord", "indices": [{"member": "T3"}]}, {"op": "neg", "arg": {"op": "parameter", "id": "d", "indices": [{"member": "T3"}]}}]},
            },
        ],
        "objective": {
            "id": "tot_cost",
            "sense": "min",
            "expression": {
                "op": "add",
                "args": [
                    {"op": "sum", "over": {"set": "periods", "as": ["t"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "F", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "opn", "indices": [{"index": "t"}]}}},
                    {"op": "sum", "over": {"set": "periods", "as": ["t"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "c", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "ord", "indices": [{"index": "t"}]}}},
                    {"op": "sum", "over": {"set": "periods", "as": ["t"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "h", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "stk", "indices": [{"index": "t"}]}}},
                ],
            },
        },
    }
    mut = copy.deepcopy(mir)
    mut["model_id"] = "d08_lotsizing_mut"
    # Flip holding cost sign to negative in objective!
    mut["objective"]["expression"]["args"][2] = {"op": "neg", "arg": mut["objective"]["expression"]["args"][2]}
    mapping = [
        {"field": "order", "variable": "ord", "mode": "direct"},
        {"field": "open", "variable": "opn", "mode": "direct"},
        {"field": "stock_end", "variable": "stk", "mode": "derived_observation"},
    ]
    return {
        "domain_id": "D08",
        "name": "3-Period Lot-Sizing & Inventory MILP (prev_obs)",
        "model_class": "MILP",
        "psir": psir,
        "psir_sha256": sha,
        "valid_mir": mir,
        "mut_mir": mut,
        "mut_desc": "Flip holding cost sign (+h*stk -> -h*stk) in objective",
        "expected_mut_rule": "FRM-05",
        "mapping": mapping,
    }


BUILDERS = [_build_d01, _build_d02, _build_d03, _build_d04, _build_d05, _build_d06, _build_d07, _build_d08]


def run_diverse_benchmarks(*, save_path: Path | None = DEFAULT_OUTPUT) -> dict[str, Any]:
    cases_out: list[dict[str, Any]] = []
    solver_bypass = 0
    psir_immutable = True

    for builder in BUILDERS:
        dom = builder()
        psir = dom["psir"]
        sha = dom["psir_sha256"]
        mapping = dom["mapping"]

        for variant, mir, expected, exp_rule, desc in [
            ("VALID", dom["valid_mir"], "ACCEPT", None, f"{dom['name']} — Valid baseline"),
            ("MUT", dom["mut_mir"], "REJECT", dom["expected_mut_rule"], f"{dom['name']} — {dom['mut_desc']}"),
        ]:
            cid = f"{dom['domain_id']}-{variant}"
            psir_copy = copy.deepcopy(psir)
            mir_copy = copy.deepcopy(mir)

            t0 = time.perf_counter()
            report = verify_candidate(
                psir=psir_copy,
                mir=mir_copy,
                decision_mapping=copy.deepcopy(mapping),
                profile_id=f"diverse_{cid}",
                run_behavioral=True,
                run_formal=True,
                policy=GatePolicy.STRICT_FORMAL,
            )
            runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            if sha256_canonical_json(psir_copy) != sha or report.artifacts.psir.sha256 != sha:
                psir_immutable = False

            by_id = {r.rule_id: r for r in report.rules}
            static_failures = [
                r.rule_id
                for r in report.rules
                if r.module in ("precondition", "structural", "mathematical", "dimensional", "traceability", "semantic")
                and r.status == RuleStatus.FAILED
            ]
            logics = sorted({str(r.evidence.get("logic")) for r in report.rules if r.module == "formal" and r.evidence.get("logic")})
            comp_strat = by_id["FRM-02"].evidence.get("strategy") if "FRM-02" in by_id else None

            e2e = verify_and_solve(
                psir=psir_copy,
                mir=mir_copy,
                decision_mapping=copy.deepcopy(mapping),
                profile_id=f"diverse_e2e_{cid}",
                policy=GatePolicy.STRICT_FORMAL,
            )

            solver_invoked = e2e.solver_result is not None
            if report.gate.decision != GateDecision.PASSED_FORMALLY_VERIFIED and (solver_invoked or not e2e.blocked_by_gate):
                solver_bypass += 1

            # Verify counterexamples via PSIR oracle for rejected cases
            ce_valid: bool | None = None
            ce_summary: dict[str, Any] = {}
            if expected == "REJECT":
                r_exp = by_id.get(exp_rule)
                if r_exp and r_exp.status == RuleStatus.FAILED:
                    ev = r_exp.evidence or {}
                    ce_summary = {
                        "rule_id": exp_rule,
                        "obligation": ev.get("obligation_id"),
                        "disagreement": ev.get("disagreement"),
                        "revalidated": ev.get("revalidated"),
                    }
                    if "counterexample_decision" in ev:
                        p_eval = evaluate_psir_decision(psir_copy, ev["counterexample_decision"])
                        ce_summary["counterexample_decision"] = ev["counterexample_decision"]
                        ce_summary["psir_feasible"] = p_eval.feasible
                        ce_summary["psir_violations"] = p_eval.violations
                        ce_valid = (not p_eval.feasible) if exp_rule == "FRM-01" else p_eval.feasible
                    elif "left_decision" in ev and "right_decision" in ev:
                        p1 = evaluate_psir_decision(psir_copy, ev["left_decision"])
                        p2 = evaluate_psir_decision(psir_copy, ev["right_decision"])
                        ce_summary["left_decision"] = ev["left_decision"]
                        ce_summary["right_decision"] = ev["right_decision"]
                        ce_summary["psir_preference"] = ev.get("psir_preference")
                        ce_summary["mir_preference"] = ev.get("mir_preference")
                        ce_valid = p1.feasible and p2.feasible and (ev.get("psir_preference") != ev.get("mir_preference"))

            sv = e2e.solution_verification
            e2e_status = sv.status.value if sv else None
            if report.gate.decision == GateDecision.INCONCLUSIVE:
                verdict = "INCONCLUSIVE"
            elif expected == "ACCEPT":
                verdict = (
                    "PASS"
                    if (
                        report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
                        and not static_failures
                        and e2e_status == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
                        and sv is not None
                        and sv.exact_rational_feasible is True
                    )
                    else "FAIL"
                )
            else:
                verdict = (
                    "PASS"
                    if (
                        report.gate.decision == GateDecision.FAILED
                        and not static_failures
                        and exp_rule in by_id
                        and by_id[exp_rule].status == RuleStatus.FAILED
                        and ce_valid is True
                        and not solver_invoked
                    )
                    else "FAIL"
                )

            cases_out.append(
                {
                    "case_id": cid,
                    "domain_id": dom["domain_id"],
                    "model_class": dom["model_class"],
                    "description": desc,
                    "psir_sha256": sha,
                    "expected": expected,
                    "expected_mut_rule": exp_rule,
                    "actual_gate": report.gate.decision.value,
                    "static_failures": static_failures,
                    "projection_strategy": comp_strat,
                    "z3_logic": ", ".join(logics) if logics else "N/A",
                    "formal_statuses": {
                        rid: by_id[rid].status.value
                        for rid in ("FRM-01", "FRM-02", "FRM-03", "FRM-04", "FRM-05", "FRM-06", "FRM-07")
                        if rid in by_id
                    },
                    "counterexample": ce_summary,
                    "counterexample_valid": ce_valid,
                    "runtime_ms": runtime_ms,
                    "solver_invoked": solver_invoked,
                    "solver_runtime_ms": e2e.solver_result.runtime_ms if e2e.solver_result else None,
                    "e2e_solution_status": e2e_status,
                    "reported_business_objective_exact": sv.reported_business_objective_exact if sv else None,
                    "business_decision": sv.business_decision if sv else None,
                    "derived_observations": sv.derived_observations if sv else None,
                    "verdict": verdict,
                }
            )

    valids = [c for c in cases_out if c["expected"] == "ACCEPT"]
    muts = [c for c in cases_out if c["expected"] == "REJECT"]
    metrics = {
        "domains_tested": len(BUILDERS),
        "total_cases": len(cases_out),
        "model_classes_covered": sorted({c["model_class"] for c in cases_out}),
        "true_acceptance": sum(1 for c in valids if c["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "e2e_verified_optimal": sum(1 for c in valids if c["e2e_solution_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"),
        "true_rejection": sum(1 for c in muts if c["actual_gate"] == "FAILED"),
        "false_acceptance": sum(1 for c in muts if c["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "false_rejection": sum(1 for c in valids if c["actual_gate"] == "FAILED"),
        "inconclusive_count": sum(1 for c in cases_out if c["actual_gate"] == "INCONCLUSIVE"),
        "mutation_score": round(sum(1 for c in muts if c["actual_gate"] == "FAILED") / len(muts), 4),
        "counterexamples_valid": sum(1 for c in muts if c["counterexample_valid"] is True),
        "solver_gate_bypass_count": solver_bypass,
        "psir_hash_immutable": psir_immutable,
        "average_verification_runtime_ms": round(sum(c["runtime_ms"] for c in cases_out) / len(cases_out), 2),
    }

    payload = {"metrics": metrics, "cases": cases_out}
    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    res = run_diverse_benchmarks()
    print(json.dumps(res["metrics"], indent=2))
    print("\n--- PER-CASE SUMMARY (D01–D08) ---")
    for c in res["cases"]:
        obj = c["reported_business_objective_exact"] or "-"
        print(
            f"{c['case_id']:9s} | {c['model_class']:10s} | exp={c['expected']:6s} | gate={c['actual_gate']:24s} "
            f"| logic={c['z3_logic']:8s} | strat={str(c['projection_strategy']):18s} | obj={obj:10s} "
            f"| ce={str(c['counterexample_valid']):4s} | {c['runtime_ms']:6.1f}ms | {c['verdict']}"
        )
        if c["verdict"] != "PASS":
            print(f"    DETAIL({c['case_id']}): static={c['static_failures']}, formal={c['formal_statuses']}, ce={c['counterexample']}")
