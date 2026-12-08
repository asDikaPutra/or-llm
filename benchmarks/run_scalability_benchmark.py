"""Tahap 12 — Scalability, Latency Profiling & Bottleneck Analysis Suite (S01–S12).

Profiles end-to-end MMVE + Z3 + HiGHS + Independent Solution Verifier performance
across 5 scaling dimensions using 100% declarative PSIR specs (`contract="declarative"`):

  Family A (Continuous Production LP, QF_LRA):
    - S01: N=10 vars, M=5 constraints (50 nnz)
    - S02: N=25 vars, M=10 constraints (250 nnz)
    - S03: N=50 vars, M=20 constraints (1,000 nnz)
    - S04: N=100 vars, M=25 constraints (2,500 nnz)
    - S04-MUT: Single coefficient perturbation among 2,500 nonzeros (counterexample search latency)

  Family B (Binary 0-1 Knapsack IP, QF_LIRA):
    - S05: N=10 binary vars
    - S06: N=25 binary vars
    - S07: N=50 binary vars (2N=100 binary vars inside PO-OBJ-PREF!)

  Family C (Multi-Period Lot-Sizing MILP w/ prev_obs + triangular_witness, QF_LIRA):
    - S08: T=6 periods (18 vars: 6 real + 6 bin + 6 stock obs)
    - S09: T=12 periods (36 vars: 1-year monthly planning horizon)
    - S10: T=24 periods (72 vars: 2-year monthly planning horizon)

  Family D (Auxiliary Projection Strategy Comparison: triangular_witness vs quantified_qe):
    - S11-WIT: N=12 LP + 6 equality slacks (triangular_witness, QF_LRA)
    - S11-QE:  N=6 LP + 4 inequality buffer aux vars (quantified_qe, LRA)

  Family E (2D Transportation Network LP, sparse_tuple):
    - S12: 8x10 = 80 arcs, 18 supply/demand constraints (QF_LRA)

Usage:
    PYTHONPATH=. python3 benchmarks/run_scalability_benchmark.py
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import time
from typing import Any

from mmve.engine import verify_candidate
from mmve.formal.verifier import FormalBudgets
from mmve.llm.extractor import confirm_psir
from mmve.psir.loader import validate_psir
from mmve.solver.compiler import compile_mir
from mmve.solver.highs_adapter import solve_with_highs
from mmve.solver.schemas import SolutionVerificationStatus
from mmve.solver.verifier import verify_solution
from mmve.types import GateDecision, GatePolicy, RuleStatus, sha256_canonical_json


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "scalability_results.json"


# ---------------------------------------------------------------------------
# Family A: Continuous Production LP Generator (N products x M resources)
# ---------------------------------------------------------------------------


def build_production_lp(
    n_vars: int,
    m_cons: int,
    *,
    tag: str,
    mutate_one_coeff: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    products = [f"P{i:03d}" for i in range(n_vars)]
    resources = [f"R{j:02d}" for j in range(m_cons)]
    profit = {p: str(20 + ((i * 7 + 3) % 31)) for i, p in enumerate(products)}
    usage: dict[str, dict[str, str]] = {}
    cap: dict[str, str] = {}
    for j, r in enumerate(resources):
        row = {}
        row_sum = 0
        for i, p in enumerate(products):
            a_ji = 1 + ((i * 3 + j * 5 + 1) % 7)
            row[p] = str(a_ji)
            row_sum += a_ji
        usage[r] = row
        cap[r] = str(row_sum * 2)  # generous feasible interior

    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": f"scale_lp_{tag}",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": f"scale_lp_{tag}_v1",
            "mode": "fixed_instance",
            "description": f"Scalability LP: {n_vars} vars x {m_cons} dense constraints.",
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "s12", "kind": "benchmark", "document": "tahap12_scalability"}],
        "assumptions": [{"id": "A-1", "statement": "Deterministic fixed instance.", "status": "confirmed", "source_ids": ["s12"]}],
        "open_questions": [],
        "data": {"products": products, "resources": resources, "profit": profit, "usage": usage, "cap": cap},
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "s12", "transformation": "direct"}
            for k in ("products", "resources", "profit", "usage", "cap")
        ],
        "decision_space": [
            {"id": "qty", "shape": "total_map", "value_type": "real", "unit": "unit", "axes": ["/data/products"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "R-NONNEG",
                "rule": "nonneg",
                "statement": "qty[p] >= 0.",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "R-CAP",
                "rule": "resource_cap",
                "statement": "sum_p usage[r,p]*qty[p] <= cap[r].",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "r", "in": "/data/resources"}],
                    "body": {
                        "op": "le",
                        "left": {
                            "op": "sum",
                            "for_each": [{"var": "p", "in": "/data/products"}],
                            "body": {
                                "op": "mul",
                                "left": {"op": "data", "pointer": "/data/usage", "keys": [{"var": "r"}, {"var": "p"}]},
                                "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                            },
                        },
                        "right": {"op": "data", "pointer": "/data/cap", "keys": [{"var": "r"}]},
                    },
                },
            },
        ],
        "objective": {
            "id": "OBJ-PROFIT",
            "direction": "max",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Maximize total profit.",
            "source_ids": ["s12"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "p", "in": "/data/products"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/profit", "keys": [{"var": "p"}]},
                    "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                },
            },
        },
    }
    psir, _ = confirm_psir(draft, authority="tahap12_lock")

    mir_usage_vals = []
    for j, r in enumerate(resources):
        for i, p in enumerate(products):
            val = usage[r][p]
            if mutate_one_coeff and j == m_cons - 1 and i == n_vars - 1:
                val = str(int(val) + 1)  # subtle 1-entry mutation among N*M nonzeros!
            mir_usage_vals.append({"key": [r, p], "value": val})

    mir = {
        "mir_version": "0.1.0",
        "model_id": f"mir_lp_{tag}",
        "base_units": ["unit", "hr", "usd"],
        "sets": [
            {"id": "P", "members": products},
            {"id": "R", "members": resources},
        ],
        "parameters": [
            {
                "id": "profit",
                "for_each": [{"set": "P", "as": ["p"]}],
                "unit": {"usd": 1, "unit": -1},
                "values": [{"key": [p], "value": profit[p]} for p in products],
            },
            {
                "id": "usage",
                "for_each": [{"set": "R", "as": ["r"]}, {"set": "P", "as": ["p"]}],
                "unit": {"hr": 1, "unit": -1},
                "values": mir_usage_vals,
            },
            {
                "id": "cap",
                "for_each": [{"set": "R", "as": ["r"]}],
                "unit": {"hr": 1},
                "values": [{"key": [r], "value": cap[r]} for r in resources],
            },
        ],
        "variables": [
            {
                "id": "x",
                "for_each": [{"set": "P", "as": ["p"]}],
                "unit": {"unit": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            }
        ],
        "constraints": [
            {
                "id": "res_cap",
                "for_each": [{"set": "R", "as": ["r"]}],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "P", "as": ["p"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "usage", "indices": [{"index": "r"}, {"index": "p"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                    },
                },
                "right": {"op": "parameter", "id": "cap", "indices": [{"index": "r"}]},
            }
        ],
        "objective": {
            "id": "obj_profit",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "P", "as": ["p"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "profit", "indices": [{"index": "p"}]},
                    "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                },
            },
        },
    }
    return psir, mir, [{"field": "qty", "variable": "x", "mode": "direct"}]


# ---------------------------------------------------------------------------
# Family B: Binary 0-1 Knapsack IP Generator (N binary items)
# ---------------------------------------------------------------------------


def build_knapsack_ip(n_items: int, *, tag: str) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    items = [f"I{i:03d}" for i in range(n_items)]
    weight = {it: str(2 + ((i * 5 + 1) % 13)) for i, it in enumerate(items)}
    value = {it: str(10 + ((i * 11 + 7) % 29)) for i, it in enumerate(items)}
    cap = str(sum(int(w) for w in weight.values()) // 2)

    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": f"scale_knap_{tag}",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": f"scale_knap_{tag}_v1",
            "mode": "fixed_instance",
            "description": f"Scalability 0-1 Knapsack IP: {n_items} binary items.",
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "s12", "kind": "benchmark", "document": "tahap12_scalability"}],
        "assumptions": [{"id": "A-1", "statement": "Deterministic fixed instance.", "status": "confirmed", "source_ids": ["s12"]}],
        "open_questions": [],
        "data": {"items": items, "weight": weight, "value": value, "cap": cap},
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "s12", "transformation": "direct"}
            for k in ("items", "weight", "value", "cap")
        ],
        "decision_space": [
            {"id": "take", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/items"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "R-BIN",
                "rule": "binary",
                "statement": "Each item 0 or 1.",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "i", "in": "/data/items"}],
                    "body": {"op": "is_binary", "arg": {"op": "decision", "field": "take", "keys": [{"var": "i"}]}},
                },
            },
            {
                "id": "R-CAP",
                "rule": "weight_cap",
                "statement": "Total weight <= cap.",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "i", "in": "/data/items"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/weight", "keys": [{"var": "i"}]},
                            "right": {"op": "decision", "field": "take", "keys": [{"var": "i"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/cap"},
                },
            },
        ],
        "objective": {
            "id": "OBJ-VAL",
            "direction": "max",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Maximize total value.",
            "source_ids": ["s12"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "i", "in": "/data/items"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/value", "keys": [{"var": "i"}]},
                    "right": {"op": "decision", "field": "take", "keys": [{"var": "i"}]},
                },
            },
        },
    }
    psir, _ = confirm_psir(draft, authority="tahap12_lock")

    mir = {
        "mir_version": "0.1.0",
        "model_id": f"mir_knap_{tag}",
        "base_units": ["kg", "usd"],
        "sets": [{"id": "I", "members": items}],
        "parameters": [
            {"id": "w", "for_each": [{"set": "I", "as": ["i"]}], "unit": {"kg": 1}, "values": [{"key": [it], "value": weight[it]} for it in items]},
            {"id": "v", "for_each": [{"set": "I", "as": ["i"]}], "unit": {"usd": 1}, "values": [{"key": [it], "value": value[it]} for it in items]},
            {"id": "W", "for_each": [], "unit": {"kg": 1}, "values": [{"key": [], "value": cap}]},
        ],
        "variables": [{"id": "x", "for_each": [{"set": "I", "as": ["i"]}], "unit": {}, "domain": "binary"}],
        "constraints": [
            {
                "id": "wt_cap",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "I", "as": ["i"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "w", "indices": [{"index": "i"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "i"}]},
                    },
                },
                "right": {"op": "parameter", "id": "W", "indices": []},
            }
        ],
        "objective": {
            "id": "obj_val",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "I", "as": ["i"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "v", "indices": [{"index": "i"}]},
                    "right": {"op": "variable", "id": "x", "indices": [{"index": "i"}]},
                },
            },
        },
    }
    return psir, mir, [{"field": "take", "variable": "x", "mode": "direct"}]


# ---------------------------------------------------------------------------
# Family C: Multi-Period Lot-Sizing MILP (T periods, 3T vars, prev_obs + triangular_witness)
# ---------------------------------------------------------------------------


def build_lotsizing_milp(t_periods: int, *, tag: str) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    periods = [f"T{t:02d}" for t in range(1, t_periods + 1)]
    demand = {p: str(10 + ((t * 7) % 15)) for t, p in enumerate(periods)}
    cap = {p: str(45) for p in periods}
    setup = {p: str(80 + ((t * 13) % 40)) for t, p in enumerate(periods)}
    var_cost = {p: str(4 + (t % 4)) for t, p in enumerate(periods)}
    hold_cost = {p: str(2) for p in periods}
    init_stock = "5"

    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": f"scale_lotsizing_{tag}",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": f"scale_lotsizing_{tag}_v1",
            "mode": "fixed_instance",
            "description": f"Scalability {t_periods}-period lot-sizing MILP ({3 * t_periods} vars).",
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "s12", "kind": "benchmark", "document": "tahap12_scalability"}],
        "assumptions": [{"id": "A-1", "statement": "Deterministic fixed instance.", "status": "confirmed", "source_ids": ["s12"]}],
        "open_questions": [],
        "data": {
            "periods": periods,
            "demand": demand,
            "cap": cap,
            "setup": setup,
            "var_cost": var_cost,
            "hold_cost": hold_cost,
            "init_stock": init_stock,
        },
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "s12", "transformation": "direct"}
            for k in ("periods", "demand", "cap", "setup", "var_cost", "hold_cost", "init_stock")
        ],
        "decision_space": [
            {"id": "order", "shape": "total_map", "value_type": "real", "unit": "unit", "axes": ["/data/periods"]},
            {"id": "open", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/periods"]},
        ],
        "observations": [
            {
                "id": "stock",
                "value_type": "real",
                "unit": "unit",
                "axes": ["/data/periods"],
                "definition": {
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "initial": {"op": "data", "pointer": "/data/init_stock"},
                    "recurrence": {
                        "op": "sub",
                        "left": {
                            "op": "add",
                            "args": [
                                {"op": "prev_obs", "id": "stock"},
                                {"op": "decision", "field": "order", "keys": [{"var": "t"}]},
                            ],
                        },
                        "right": {"op": "data", "pointer": "/data/demand", "keys": [{"var": "t"}]},
                    },
                },
            }
        ],
        "requirements": [
            {
                "id": "R-ORD-NN",
                "rule": "order_nonneg",
                "statement": "order[t] >= 0.",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "order", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "R-OPEN-BIN",
                "rule": "open_binary",
                "statement": "open[t] in {0,1}.",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {"op": "is_binary", "arg": {"op": "decision", "field": "open", "keys": [{"var": "t"}]}},
                },
            },
            {
                "id": "R-CAP",
                "rule": "order_cap",
                "statement": "order[t] <= cap[t]*open[t].",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {
                        "op": "le",
                        "left": {"op": "decision", "field": "order", "keys": [{"var": "t"}]},
                        "right": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/cap", "keys": [{"var": "t"}]},
                            "right": {"op": "decision", "field": "open", "keys": [{"var": "t"}]},
                        },
                    },
                },
            },
            {
                "id": "R-STK-NN",
                "rule": "stock_nonneg",
                "statement": "stock[t] >= 0.",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {"op": "ge", "left": {"op": "obs", "id": "stock", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
        ],
        "objective": {
            "id": "OBJ-COST",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize setup + production + holding cost.",
            "source_ids": ["s12"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "t", "in": "/data/periods"}],
                "body": {
                    "op": "add",
                    "args": [
                        {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/setup", "keys": [{"var": "t"}]},
                            "right": {"op": "decision", "field": "open", "keys": [{"var": "t"}]},
                        },
                        {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/var_cost", "keys": [{"var": "t"}]},
                            "right": {"op": "decision", "field": "order", "keys": [{"var": "t"}]},
                        },
                        {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/hold_cost", "keys": [{"var": "t"}]},
                            "right": {"op": "obs", "id": "stock", "keys": [{"var": "t"}]},
                        },
                    ],
                },
            },
        },
    }
    psir, _ = confirm_psir(draft, authority="tahap12_lock")

    # Build period balance constraints explicitly in MIR
    bal_cons = []
    for idx, p in enumerate(periods):
        prev_expr = (
            {"op": "literal", "value": init_stock, "unit": {"unit": 1}}
            if idx == 0
            else {"op": "variable", "id": "s", "indices": [{"member": periods[idx - 1]}]}
        )
        bal_cons.append(
            {
                "id": f"bal_{p}",
                "for_each": [],
                "relation": "eq",
                "left": {"op": "variable", "id": "s", "indices": [{"member": p}]},
                "right": {
                    "op": "add",
                    "args": [
                        prev_expr,
                        {"op": "variable", "id": "q", "indices": [{"member": p}]},
                        {"op": "neg", "arg": {"op": "parameter", "id": "d", "indices": [{"member": p}]}},
                    ],
                },
            }
        )

    mir = {
        "mir_version": "0.1.0",
        "model_id": f"mir_lotsizing_{tag}",
        "base_units": ["unit", "usd"],
        "sets": [{"id": "T", "members": periods}],
        "parameters": [
            {"id": "d", "for_each": [{"set": "T", "as": ["t"]}], "unit": {"unit": 1}, "values": [{"key": [p], "value": demand[p]} for p in periods]},
            {"id": "C", "for_each": [{"set": "T", "as": ["t"]}], "unit": {"unit": 1}, "values": [{"key": [p], "value": cap[p]} for p in periods]},
            {"id": "F", "for_each": [{"set": "T", "as": ["t"]}], "unit": {"usd": 1}, "values": [{"key": [p], "value": setup[p]} for p in periods]},
            {"id": "c", "for_each": [{"set": "T", "as": ["t"]}], "unit": {"usd": 1, "unit": -1}, "values": [{"key": [p], "value": var_cost[p]} for p in periods]},
            {"id": "h", "for_each": [{"set": "T", "as": ["t"]}], "unit": {"usd": 1, "unit": -1}, "values": [{"key": [p], "value": hold_cost[p]} for p in periods]},
        ],
        "variables": [
            {"id": "q", "for_each": [{"set": "T", "as": ["t"]}], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
            {"id": "y", "for_each": [{"set": "T", "as": ["t"]}], "unit": {}, "domain": "binary"},
            {"id": "s", "for_each": [{"set": "T", "as": ["t"]}], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
        ],
        "constraints": [
            {
                "id": "cap_link",
                "for_each": [{"set": "T", "as": ["t"]}],
                "relation": "le",
                "left": {"op": "variable", "id": "q", "indices": [{"index": "t"}]},
                "right": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "C", "indices": [{"index": "t"}]},
                    "right": {"op": "variable", "id": "y", "indices": [{"index": "t"}]},
                },
            }
        ]
        + bal_cons,
        "objective": {
            "id": "obj_cost",
            "sense": "min",
            "expression": {
                "op": "sum",
                "over": {"set": "T", "as": ["t"]},
                "body": {
                    "op": "add",
                    "args": [
                        {"op": "mul", "left": {"op": "parameter", "id": "F", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "y", "indices": [{"index": "t"}]}},
                        {"op": "mul", "left": {"op": "parameter", "id": "c", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "q", "indices": [{"index": "t"}]}},
                        {"op": "mul", "left": {"op": "parameter", "id": "h", "indices": [{"index": "t"}]}, "right": {"op": "variable", "id": "s", "indices": [{"index": "t"}]}},
                    ],
                },
            },
        },
    }
    mapping = [
        {"field": "order", "variable": "q", "mode": "direct"},
        {"field": "open", "variable": "y", "mode": "direct"},
        {"field": "stock", "variable": "s", "mode": "derived_observation"},
    ]
    return psir, mir, mapping


# ---------------------------------------------------------------------------
# Family D: Auxiliary Projection Comparison (triangular_witness vs quantified_qe)
# ---------------------------------------------------------------------------


def build_aux_projection_case(
    n_vars: int,
    m_cons: int,
    *,
    mode: str,  # "equality_slack" (triangular_witness) | "inequality_buffer" (quantified_qe)
    tag: str,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    psir, mir, mapping = build_production_lp(n_vars, m_cons, tag=tag)
    mir["variables"].append(
        {
            "id": "slk",
            "for_each": [{"set": "R", "as": ["r"]}],
            "unit": {"hr": 1},
            "domain": "real",
            "lower": {"op": "literal", "value": "0", "unit": {"hr": 1}},
        }
    )
    if mode == "equality_slack":
        # sum usage*x + slk[r] == cap[r], slk[r] >= 0  -> triangular_witness (QF_LRA)!
        mir["constraints"] = [
            {
                "id": "res_cap_eq",
                "for_each": [{"set": "R", "as": ["r"]}],
                "relation": "eq",
                "left": {
                    "op": "add",
                    "args": [
                        {
                            "op": "sum",
                            "over": {"set": "P", "as": ["p"]},
                            "body": {
                                "op": "mul",
                                "left": {"op": "parameter", "id": "usage", "indices": [{"index": "r"}, {"index": "p"}]},
                                "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                            },
                        },
                        {"op": "variable", "id": "slk", "indices": [{"index": "r"}]},
                    ],
                },
                "right": {"op": "parameter", "id": "cap", "indices": [{"index": "r"}]},
            }
        ]
    else:
        # sum usage*x <= slk[r] <= cap[r] -> non-unique aux buffer -> quantified_qe (LRA)!
        mir["constraints"] = [
            {
                "id": "res_use_le_buf",
                "for_each": [{"set": "R", "as": ["r"]}],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "P", "as": ["p"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "usage", "indices": [{"index": "r"}, {"index": "p"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                    },
                },
                "right": {"op": "variable", "id": "slk", "indices": [{"index": "r"}]},
            },
            {
                "id": "res_buf_le_cap",
                "for_each": [{"set": "R", "as": ["r"]}],
                "relation": "le",
                "left": {"op": "variable", "id": "slk", "indices": [{"index": "r"}]},
                "right": {"op": "parameter", "id": "cap", "indices": [{"index": "r"}]},
            },
        ]
    mapping.append({"variable": "slk", "mode": "auxiliary"})
    return psir, mir, mapping


# ---------------------------------------------------------------------------
# Family E: 2D Transportation Network LP (S x D arcs, sparse_tuple)
# ---------------------------------------------------------------------------


def build_transport_lp(n_sup: int, n_dem: int, *, tag: str) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    factories = [f"F{i:02d}" for i in range(n_sup)]
    warehouses = [f"W{j:02d}" for j in range(n_dem)]
    arcs = [[f, w] for f in factories for w in warehouses]
    cost = {f: {w: str(3 + ((i * 5 + j * 3) % 11)) for j, w in enumerate(warehouses)} for i, f in enumerate(factories)}
    demand = {w: str(10 + ((j * 3) % 7)) for j, w in enumerate(warehouses)}
    total_dem = sum(int(v) for v in demand.values())
    per_sup = (total_dem // n_sup) + 20
    supply = {f: str(per_sup) for f in factories}

    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": f"scale_transport_{tag}",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": f"scale_transport_{tag}_v1",
            "mode": "fixed_instance",
            "description": f"Scalability {n_sup}x{n_dem} ({n_sup * n_dem} arcs) transportation LP.",
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "s12", "kind": "benchmark", "document": "tahap12_scalability"}],
        "assumptions": [{"id": "A-1", "statement": "Deterministic fixed instance.", "status": "confirmed", "source_ids": ["s12"]}],
        "open_questions": [],
        "data": {"factories": factories, "warehouses": warehouses, "arcs": arcs, "cost": cost, "supply": supply, "demand": demand},
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "s12", "transformation": "direct"}
            for k in ("factories", "warehouses", "arcs", "cost", "supply", "demand")
        ],
        "decision_space": [
            {"id": "ship", "shape": "sparse_tuple", "value_type": "real", "unit": "unit", "axes": ["/data/factories", "/data/warehouses"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "R-NN",
                "rule": "nonneg",
                "statement": "ship[f,w] >= 0.",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "f", "in": "/data/factories"}, {"var": "w", "in": "/data/warehouses"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "R-SUP",
                "rule": "supply_cap",
                "statement": "sum_w ship[f,w] <= supply[f].",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "f", "in": "/data/factories"}],
                    "body": {
                        "op": "le",
                        "left": {
                            "op": "sum",
                            "for_each": [{"var": "w", "in": "/data/warehouses"}],
                            "body": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]},
                        },
                        "right": {"op": "data", "pointer": "/data/supply", "keys": [{"var": "f"}]},
                    },
                },
            },
            {
                "id": "R-DEM",
                "rule": "demand_meet",
                "statement": "sum_f ship[f,w] >= demand[w].",
                "source_ids": ["s12"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "w", "in": "/data/warehouses"}],
                    "body": {
                        "op": "ge",
                        "left": {
                            "op": "sum",
                            "for_each": [{"var": "f", "in": "/data/factories"}],
                            "body": {"op": "decision", "field": "ship", "keys": [{"var": "f"}, {"var": "w"}]},
                        },
                        "right": {"op": "data", "pointer": "/data/demand", "keys": [{"var": "w"}]},
                    },
                },
            },
        ],
        "objective": {
            "id": "OBJ-SHIP",
            "direction": "min",
            "unit": "usd",
            "require_reported_value": True,
            "statement": "Minimize shipping cost.",
            "source_ids": ["s12"],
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
    }
    psir, _ = confirm_psir(draft, authority="tahap12_lock")

    mir = {
        "mir_version": "0.1.0",
        "model_id": f"mir_transport_{tag}",
        "base_units": ["unit", "usd"],
        "sets": [
            {"id": "F", "members": factories},
            {"id": "W", "members": warehouses},
        ],
        "parameters": [
            {
                "id": "c",
                "for_each": [{"set": "F", "as": ["f"]}, {"set": "W", "as": ["w"]}],
                "unit": {"usd": 1, "unit": -1},
                "values": [{"key": [f, w], "value": cost[f][w]} for f in factories for w in warehouses],
            },
            {"id": "S", "for_each": [{"set": "F", "as": ["f"]}], "unit": {"unit": 1}, "values": [{"key": [f], "value": supply[f]} for f in factories]},
            {"id": "D", "for_each": [{"set": "W", "as": ["w"]}], "unit": {"unit": 1}, "values": [{"key": [w], "value": demand[w]} for w in warehouses]},
        ],
        "variables": [
            {
                "id": "x",
                "for_each": [{"set": "F", "as": ["f"]}, {"set": "W", "as": ["w"]}],
                "unit": {"unit": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            }
        ],
        "constraints": [
            {
                "id": "sup_cap",
                "for_each": [{"set": "F", "as": ["f"]}],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "W", "as": ["w"]}, "body": {"op": "variable", "id": "x", "indices": [{"index": "f"}, {"index": "w"}]}},
                "right": {"op": "parameter", "id": "S", "indices": [{"index": "f"}]},
            },
            {
                "id": "dem_req",
                "for_each": [{"set": "W", "as": ["w"]}],
                "relation": "ge",
                "left": {"op": "sum", "over": {"set": "F", "as": ["f"]}, "body": {"op": "variable", "id": "x", "indices": [{"index": "f"}, {"index": "w"}]}},
                "right": {"op": "parameter", "id": "D", "indices": [{"index": "w"}]},
            },
        ],
        "objective": {
            "id": "obj_ship",
            "sense": "min",
            "expression": {
                "op": "sum",
                "over": {"set": "F", "as": ["f"]},
                "body": {
                    "op": "sum",
                    "over": {"set": "W", "as": ["w"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "c", "indices": [{"index": "f"}, {"index": "w"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "f"}, {"index": "w"}]},
                    },
                },
            },
        },
    }
    return psir, mir, [{"field": "ship", "variable": "x", "mode": "direct"}]


# ---------------------------------------------------------------------------
# Profiler Runner
# ---------------------------------------------------------------------------


def _profile_case(
    cid: str,
    family: str,
    description: str,
    psir: dict[str, Any],
    mir: dict[str, Any],
    mapping: list[dict[str, Any]],
    *,
    expected_gate: str = "PASSED_FORMALLY_VERIFIED",
    expected_comp_strategy: str | None = None,
    property_samples: int = 20,
) -> dict[str, Any]:
    budgets = FormalBudgets(
        diag_timeout_ms=5000,
        qf_timeout_ms=15000,
        pref_timeout_ms=15000,
        quantified_timeout_ms=15000,
    )

    t0 = time.perf_counter()
    rep = verify_candidate(
        psir=psir,
        mir=mir,
        decision_mapping=mapping,
        run_behavioral=True,
        run_formal=True,
        property_samples=property_samples,
        policy=GatePolicy.STRICT_FORMAL,
        budgets=budgets,
    )
    verify_wall_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    by_id = {r.rule_id: r for r in rep.rules}
    actual_gate = rep.gate.decision.value
    math08_ev = by_id["MATH-08"].evidence
    n_vars = math08_ev.get("variable_coordinates", 0)
    n_cons = math08_ev.get("constraint_rows", 0)
    model_class = math08_ev.get("model_class", "?")

    frm_times = {
        rid: round(by_id[rid].elapsed_ms, 3)
        for rid in ("FRM-01", "FRM-02", "FRM-03", "FRM-04", "FRM-05", "FRM-06", "FRM-07")
        if rid in by_id
    }
    formal_sum_ms = round(sum(frm_times.values()), 3)
    pre_formal_ms = round(max(0.0, verify_wall_ms - formal_sum_ms), 3)
    comp_strategy = by_id["FRM-02"].evidence.get("strategy")
    logic = by_id["FRM-02"].evidence.get("logic") or by_id["FRM-01"].evidence.get("logic")

    compile_ms = 0.0
    highs_ms = 0.0
    sol_ver_ms = 0.0
    solver_status = None
    sol_ver_status = None
    exact_obj = None
    solver_invoked = False

    if actual_gate == GateDecision.PASSED_FORMALLY_VERIFIED.value:
        solver_invoked = True
        tc0 = time.perf_counter()
        inst, compiled = compile_mir(mir)
        compile_ms = round((time.perf_counter() - tc0) * 1000.0, 3)

        ts0 = time.perf_counter()
        sres = solve_with_highs(compiled)
        highs_ms = round((time.perf_counter() - ts0) * 1000.0, 3)

        tv0 = time.perf_counter()
        sver = verify_solution(
            instance=inst,
            compiled=compiled,
            solver_result=sres,
            psir=psir,
            decision_mapping=mapping,
            formal_feasible_region_empty=rep.vacuity.feasible_region_empty,
        )
        sol_ver_ms = round((time.perf_counter() - tv0) * 1000.0, 3)

        solver_status = sres.status.value
        sol_ver_status = sver.status.value
        exact_obj = sver.reported_business_objective_exact

    total_e2e_ms = round(verify_wall_ms + compile_ms + highs_ms + sol_ver_ms, 3)

    ok = actual_gate == expected_gate
    if expected_comp_strategy is not None:
        ok = ok and (comp_strategy == expected_comp_strategy)
    if expected_gate == "PASSED_FORMALLY_VERIFIED":
        ok = ok and (sol_ver_status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE.value)
    else:
        ok = ok and (not solver_invoked)

    return {
        "id": cid,
        "family": family,
        "description": description,
        "model_class": model_class,
        "num_vars": n_vars,
        "num_constraints": n_cons,
        "logic": logic,
        "comp_strategy": comp_strategy,
        "expected_gate": expected_gate,
        "actual_gate": actual_gate,
        "solver_invoked": solver_invoked,
        "solver_status": solver_status,
        "solution_verification_status": sol_ver_status,
        "reported_business_objective_exact": exact_obj,
        "timing_ms": {
            "pre_formal_static_and_beh_ms": pre_formal_ms,
            "frm_01_sound_ms": frm_times.get("FRM-01", 0.0),
            "frm_02_comp_ms": frm_times.get("FRM-02", 0.0),
            "frm_03_obs_ms": frm_times.get("FRM-03", 0.0),
            "frm_04_det_ms": frm_times.get("FRM-04", 0.0),
            "frm_05_pref_ms": frm_times.get("FRM-05", 0.0),
            "frm_06_val_ms": frm_times.get("FRM-06", 0.0),
            "frm_07_vac_ms": frm_times.get("FRM-07", 0.0),
            "formal_total_ms": formal_sum_ms,
            "compile_ms": compile_ms,
            "highs_ms": highs_ms,
            "sol_ver_ms": sol_ver_ms,
            "total_e2e_ms": total_e2e_ms,
        },
        "verdict": "PASS" if ok else "FAIL",
    }


def run_stage12_suite() -> dict[str, Any]:
    specs: list[tuple[str, str, str, tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]], str, str | None]] = [
        ("S01", "A_prod_lp", "Dense LP: 10 vars x 5 cons (50 nnz)", build_production_lp(10, 5, tag="s01"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
        ("S02", "A_prod_lp", "Dense LP: 25 vars x 10 cons (250 nnz)", build_production_lp(25, 10, tag="s02"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
        ("S03", "A_prod_lp", "Dense LP: 50 vars x 20 cons (1,000 nnz)", build_production_lp(50, 20, tag="s03"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
        ("S04", "A_prod_lp", "Dense LP: 100 vars x 25 cons (2,500 nnz)", build_production_lp(100, 25, tag="s04"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
        ("S04-MUT", "A_prod_lp", "Adversarial LP: 100 vars x 25 cons w/ 1 mutated coeff in 2,500 nnz", build_production_lp(100, 25, tag="s04_mut", mutate_one_coeff=True), "FAILED", "direct_qf"),
        ("S05", "B_knapsack_ip", "0-1 Knapsack IP: 10 binary vars", build_knapsack_ip(10, tag="s05"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
        ("S06", "B_knapsack_ip", "0-1 Knapsack IP: 25 binary vars", build_knapsack_ip(25, tag="s06"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
        ("S07", "B_knapsack_ip", "0-1 Knapsack IP: 50 binary vars (100 bin vars in PO-OBJ-PREF)", build_knapsack_ip(50, tag="s07"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
        ("S08", "C_lotsizing_milp", "Lot-Sizing MILP: T=6 periods (18 vars, prev_obs + triangular_witness)", build_lotsizing_milp(6, tag="s08"), "PASSED_FORMALLY_VERIFIED", "triangular_witness"),
        ("S09", "C_lotsizing_milp", "Lot-Sizing MILP: T=12 periods (36 vars, 1-year horizon)", build_lotsizing_milp(12, tag="s09"), "PASSED_FORMALLY_VERIFIED", "triangular_witness"),
        ("S10", "C_lotsizing_milp", "Lot-Sizing MILP: T=24 periods (72 vars, 2-year horizon)", build_lotsizing_milp(24, tag="s10"), "PASSED_FORMALLY_VERIFIED", "triangular_witness"),
        ("S11-WIT", "D_aux_projection", "Aux Projection: 12 LP vars + 6 eq slacks (triangular_witness, QF_LRA)", build_aux_projection_case(12, 6, mode="equality_slack", tag="s11_wit"), "PASSED_FORMALLY_VERIFIED", "triangular_witness"),
        ("S11-QE", "D_aux_projection", "Aux Projection: 6 LP vars + 4 ineq buffers (quantified_qe, LRA)", build_aux_projection_case(6, 4, mode="inequality_buffer", tag="s11_qe"), "PASSED_FORMALLY_VERIFIED", "quantified_qe"),
        ("S12", "E_transport_lp", "2D Transport LP: 8x10 = 80 arcs, 18 constraints (sparse_tuple)", build_transport_lp(8, 10, tag="s12"), "PASSED_FORMALLY_VERIFIED", "direct_qf"),
    ]

    results = []
    for cid, fam, desc, (psir, mir, mapping), exp_gate, exp_strat in specs:
        res = _profile_case(
            cid,
            fam,
            desc,
            psir,
            mir,
            mapping,
            expected_gate=exp_gate,
            expected_comp_strategy=exp_strat,
        )
        results.append(res)

    passed = sum(1 for r in results if r["verdict"] == "PASS")
    by_id = {r["id"]: r for r in results}
    wit_comp = by_id["S11-WIT"]["timing_ms"]["frm_02_comp_ms"]
    qe_comp = by_id["S11-QE"]["timing_ms"]["frm_02_comp_ms"]

    summary = {
        "total_cases": len(results),
        "passed_cases": passed,
        "failed_cases": len(results) - passed,
        "max_vars_verified": max(r["num_vars"] for r in results if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "max_constraints_verified": max(r["num_constraints"] for r in results if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "s04_100var_lp_total_e2e_ms": by_id["S04"]["timing_ms"]["total_e2e_ms"],
        "s04_mut_counterexample_formal_ms": by_id["S04-MUT"]["timing_ms"]["formal_total_ms"],
        "s07_50bin_knapsack_total_e2e_ms": by_id["S07"]["timing_ms"]["total_e2e_ms"],
        "s10_24period_72var_milp_total_e2e_ms": by_id["S10"]["timing_ms"]["total_e2e_ms"],
        "s12_80arc_transport_total_e2e_ms": by_id["S12"]["timing_ms"]["total_e2e_ms"],
        "s11_wit_vs_qe_comp_ms": {
            "triangular_witness_12x6_ms": wit_comp,
            "quantified_qe_6x4_ms": qe_comp,
            "qe_to_witness_ratio": round(qe_comp / max(wit_comp, 0.001), 2),
        },
        "all_passed": passed == len(results),
    }
    return {"summary": summary, "cases": results}


def main() -> None:
    report = run_stage12_suite()
    DEFAULT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    s = report["summary"]
    print(f"Stage 12 Scalability & Performance Suite: {s['passed_cases']}/{s['total_cases']} PASS")
    print(
        f"  Max verified: {s['max_vars_verified']} vars, {s['max_constraints_verified']} cons | "
        f"100-var LP E2E={s['s04_100var_lp_total_e2e_ms']} ms | "
        f"50-bin IP E2E={s['s07_50bin_knapsack_total_e2e_ms']} ms | "
        f"24-per MILP E2E={s['s10_24period_72var_milp_total_e2e_ms']} ms | "
        f"80-arc Transport E2E={s['s12_80arc_transport_total_e2e_ms']} ms"
    )
    print(f"  Aux strategy PO-COMP: witness(12x6)={s['s11_wit_vs_qe_comp_ms']['triangular_witness_12x6_ms']} ms vs QE(6x4)={s['s11_wit_vs_qe_comp_ms']['quantified_qe_6x4_ms']} ms")
    for r in report["cases"]:
        tm = r["timing_ms"]
        print(
            f"  {r['id']:8s} [{r['verdict']}] {r['model_class']:4s} {r['num_vars']:3d}v/{r['num_constraints']:2d}c "
            f"gate={r['actual_gate']:24s} strat={str(r['comp_strategy']):18s} "
            f"pre={tm['pre_formal_static_and_beh_ms']:6.1f}ms formal={tm['formal_total_ms']:6.1f}ms "
            f"(pref={tm['frm_05_pref_ms']:5.1f}ms comp={tm['frm_02_comp_ms']:5.1f}ms) "
            f"highs={tm['highs_ms']:5.1f}ms total={tm['total_e2e_ms']:7.1f}ms"
        )


if __name__ == "__main__":
    main()
