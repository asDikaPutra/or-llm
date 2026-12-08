"""Phase 10 tests: Declarative PSIR Rule Engine (zero custom Python oracle) & ModelGenerationEngine."""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from typing import Any

import pytest

from mmve.engine import verify_candidate
from mmve.llm import (
    ModelGenerationEngine,
    PipelineOutcomeStatus,
    ScriptedChatModel,
    select_relevant_patterns,
)
from mmve.psir.declarative import (
    evaluate_declarative_psir_raw,
    validate_declarative_psir,
)
from mmve.psir.loader import validate_psir
from mmve.psir.oracles import evaluate_psir_decision
from mmve.solver import SolutionVerificationStatus, SolverStatus, verify_and_solve
from mmve.types import GateDecision, RuleStatus


# ---------------------------------------------------------------------------
# Brand-new Domain 1: 0-1 Knapsack (IP, ZERO custom Python oracle/SMT code!)
# ---------------------------------------------------------------------------


def _knapsack_declarative_psir() -> dict[str, Any]:
    return {
        "problem_spec_version": "0.1.0",
        "problem_id": "knapsack_01",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": "knapsack_3items",
            "mode": "fixed_instance",
            "description": "Pemilihan 3 item biner dengan batas berat 5 kg.",
            "exclusions": ["Item dapat dipecah"],
        },
        "baseline": {"status": "confirmed", "authority": "domain_owner"},
        "sources": [{"id": "src1", "kind": "synthetic", "document": "test"}],
        "assumptions": [{"id": "K-A1", "statement": "Setiap item dipilih 0 atau 1 kali.", "status": "confirmed", "source_ids": ["src1"]}],
        "open_questions": [],
        "data": {
            "items": ["I1", "I2", "I3"],
            "weight_kg": {"I1": "2", "I2": "3", "I3": "4"},
            "value_idr": {"I1": "40", "I2": "50", "I3": "70"},
            "max_weight_kg": "5",
        },
        "data_provenance": [
            {"pointer": "/data/items", "source_id": "src1", "transformation": "direct"},
            {"pointer": "/data/weight_kg", "source_id": "src1", "transformation": "direct"},
            {"pointer": "/data/value_idr", "source_id": "src1", "transformation": "direct"},
            {"pointer": "/data/max_weight_kg", "source_id": "src1", "transformation": "direct"},
        ],
        "decision_space": [
            {"id": "pick", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/items"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "K-BIN",
                "rule": "binary_pick",
                "statement": "Setiap item dipilih 0 atau 1.",
                "source_ids": ["src1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "i", "in": "/data/items"}],
                    "body": {"op": "is_binary", "arg": {"op": "decision", "field": "pick", "keys": [{"var": "i"}]}},
                },
            },
            {
                "id": "K-WEIGHT",
                "rule": "weight_limit",
                "statement": "Total berat item terpilih tidak melebihi kapasitas 5 kg.",
                "source_ids": ["src1"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "i", "in": "/data/items"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/weight_kg", "keys": [{"var": "i"}]},
                            "right": {"op": "decision", "field": "pick", "keys": [{"var": "i"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/max_weight_kg"},
                },
            },
        ],
        "objective": {
            "id": "K-VALUE",
            "direction": "max",
            "unit": "idr",
            "statement": "Maksimalkan total nilai item terpilih.",
            "source_ids": ["src1"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "i", "in": "/data/items"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/value_idr", "keys": [{"var": "i"}]},
                    "right": {"op": "decision", "field": "pick", "keys": [{"var": "i"}]},
                },
            },
        },
    }


def _knapsack_mir() -> dict[str, Any]:
    return {
        "mir_version": "0.1.0",
        "model_id": "knapsack_01_mir",
        "base_units": ["kg", "idr"],
        "sets": [{"id": "items", "members": ["I1", "I2", "I3"]}],
        "parameters": [
            {
                "id": "w",
                "for_each": [{"set": "items", "as": ["i"]}],
                "unit": {"kg": 1},
                "values": [
                    {"key": ["I1"], "value": "2"},
                    {"key": ["I2"], "value": "3"},
                    {"key": ["I3"], "value": "4"},
                ],
            },
            {
                "id": "v",
                "for_each": [{"set": "items", "as": ["i"]}],
                "unit": {"idr": 1},
                "values": [
                    {"key": ["I1"], "value": "40"},
                    {"key": ["I2"], "value": "50"},
                    {"key": ["I3"], "value": "70"},
                ],
            },
            {
                "id": "W",
                "for_each": [],
                "unit": {"kg": 1},
                "values": [{"key": [], "value": "5"}],
            },
        ],
        "variables": [
            {"id": "x", "for_each": [{"set": "items", "as": ["i"]}], "unit": {}, "domain": "binary"}
        ],
        "constraints": [
            {
                "id": "cap",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "items", "as": ["i"]},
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
            "id": "total_val",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "items", "as": ["i"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "v", "indices": [{"index": "i"}]},
                    "right": {"op": "variable", "id": "x", "indices": [{"index": "i"}]},
                },
            },
        },
    }


# ---------------------------------------------------------------------------
# Brand-new Domain 2: 2D Transportation Network (LP, ZERO custom oracle code!)
# ---------------------------------------------------------------------------


def _transportation_declarative_psir() -> dict[str, Any]:
    return {
        "problem_spec_version": "0.1.0",
        "problem_id": "transportation_2x2",
        "revision": 1,
        "contract": "declarative",
        "scope": {"instance_id": "trans_2x2", "mode": "fixed_instance", "description": "Pengiriman dari 2 gudang ke 2 toko.", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "ops_lead"},
        "sources": [{"id": "s1", "kind": "synthetic", "document": "test"}],
        "assumptions": [{"id": "T-A1", "statement": "Pengiriman kontinu non-negatif.", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {
            "warehouses": ["W1", "W2"],
            "stores": ["S1", "S2"],
            "supply_kg": {"W1": "10", "W2": "15"},
            "demand_kg": {"S1": "12", "S2": "8"},
            "cost_idr_per_kg": {
                "W1": {"S1": "4", "S2": "6"},
                "W2": {"S1": "5", "S2": "3"},
            },
        },
        "data_provenance": [
            {"pointer": "/data/warehouses", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/stores", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/supply_kg", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/demand_kg", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/cost_idr_per_kg", "source_id": "s1", "transformation": "direct"},
        ],
        "decision_space": [
            {"id": "ship_kg", "shape": "sparse_tuple", "value_type": "real", "unit": "kg", "axes": ["/data/warehouses", "/data/stores"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "T-NONNEG",
                "rule": "nonneg_ship",
                "statement": "Pengiriman non-negatif.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "w", "in": "/data/warehouses"}, {"var": "s", "in": "/data/stores"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "ship_kg", "keys": [{"var": "w"}, {"var": "s"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "T-SUPPLY",
                "rule": "supply_cap",
                "statement": "Total keluar gudang tidak melebihi pasokan.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "w", "in": "/data/warehouses"}],
                    "body": {
                        "op": "le",
                        "left": {
                            "op": "sum",
                            "for_each": [{"var": "s", "in": "/data/stores"}],
                            "body": {"op": "decision", "field": "ship_kg", "keys": [{"var": "w"}, {"var": "s"}]},
                        },
                        "right": {"op": "data", "pointer": "/data/supply_kg", "keys": [{"var": "w"}]},
                    },
                },
            },
            {
                "id": "T-DEMAND",
                "rule": "demand_cover",
                "statement": "Total masuk toko memenuhi permintaan.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "s", "in": "/data/stores"}],
                    "body": {
                        "op": "ge",
                        "left": {
                            "op": "sum",
                            "for_each": [{"var": "w", "in": "/data/warehouses"}],
                            "body": {"op": "decision", "field": "ship_kg", "keys": [{"var": "w"}, {"var": "s"}]},
                        },
                        "right": {"op": "data", "pointer": "/data/demand_kg", "keys": [{"var": "s"}]},
                    },
                },
            },
        ],
        "objective": {
            "id": "T-COST",
            "direction": "min",
            "unit": "idr",
            "statement": "Minimalkan total biaya pengiriman.",
            "source_ids": ["s1"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "w", "in": "/data/warehouses"}, {"var": "s", "in": "/data/stores"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/cost_idr_per_kg", "keys": [{"var": "w"}, {"var": "s"}]},
                    "right": {"op": "decision", "field": "ship_kg", "keys": [{"var": "w"}, {"var": "s"}]},
                },
            },
        },
    }


def _transportation_mir() -> dict[str, Any]:
    return {
        "mir_version": "0.1.0",
        "model_id": "transportation_2x2_mir",
        "base_units": ["kg", "idr"],
        "sets": [
            {"id": "W", "members": ["W1", "W2"]},
            {"id": "S", "members": ["S1", "S2"]},
        ],
        "parameters": [
            {
                "id": "sup",
                "for_each": [{"set": "W", "as": ["w"]}],
                "unit": {"kg": 1},
                "values": [{"key": ["W1"], "value": "10"}, {"key": ["W2"], "value": "15"}],
            },
            {
                "id": "dem",
                "for_each": [{"set": "S", "as": ["s"]}],
                "unit": {"kg": 1},
                "values": [{"key": ["S1"], "value": "12"}, {"key": ["S2"], "value": "8"}],
            },
            {
                "id": "c",
                "for_each": [{"set": "W", "as": ["w"]}, {"set": "S", "as": ["s"]}],
                "unit": {"idr": 1, "kg": -1},
                "values": [
                    {"key": ["W1", "S1"], "value": "4"},
                    {"key": ["W1", "S2"], "value": "6"},
                    {"key": ["W2", "S1"], "value": "5"},
                    {"key": ["W2", "S2"], "value": "3"},
                ],
            },
        ],
        "variables": [
            {
                "id": "f",
                "for_each": [{"set": "W", "as": ["w"]}, {"set": "S", "as": ["s"]}],
                "unit": {"kg": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"kg": 1}},
            }
        ],
        "constraints": [
            {
                "id": "supply_lim",
                "for_each": [{"set": "W", "as": ["w"]}],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "S", "as": ["s"]},
                    "body": {"op": "variable", "id": "f", "indices": [{"index": "w"}, {"index": "s"}]},
                },
                "right": {"op": "parameter", "id": "sup", "indices": [{"index": "w"}]},
            },
            {
                "id": "demand_req",
                "for_each": [{"set": "S", "as": ["s"]}],
                "relation": "ge",
                "left": {
                    "op": "sum",
                    "over": {"set": "W", "as": ["w"]},
                    "body": {"op": "variable", "id": "f", "indices": [{"index": "w"}, {"index": "s"}]},
                },
                "right": {"op": "parameter", "id": "dem", "indices": [{"index": "s"}]},
            },
        ],
        "objective": {
            "id": "ship_cost",
            "sense": "min",
            "expression": {
                "op": "sum",
                "over": {"set": "W", "as": ["w"]},
                "body": {
                    "op": "sum",
                    "over": {"set": "S", "as": ["s"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "c", "indices": [{"index": "w"}, {"index": "s"}]},
                        "right": {"op": "variable", "id": "f", "indices": [{"index": "w"}, {"index": "s"}]},
                    },
                },
            },
        },
    }


# ---------------------------------------------------------------------------
# Brand-new Domain 3: Declarative Inventory MILP (implies + prev_obs recurrence)
# ---------------------------------------------------------------------------


def _declarative_inventory_psir() -> dict[str, Any]:
    return {
        "problem_spec_version": "0.1.0",
        "problem_id": "decl_inventory",
        "revision": 1,
        "contract": "declarative",
        "scope": {"instance_id": "decl_inv_T2", "mode": "fixed_instance", "description": "Persediaan 2 periode deklaratif.", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "ops_lead"},
        "sources": [{"id": "s1", "kind": "synthetic", "document": "test"}],
        "assumptions": [{"id": "A1", "statement": "Stok dibawa ke periode berikutnya.", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {
            "periods": ["P1", "P2"],
            "initial_stock_kg": "1",
            "demand_kg": {"P1": "3", "P2": "4"},
            "capacity_kg": {"P1": "5", "P2": "4"},
            "setup_idr": {"P1": "5000", "P2": "6000"},
            "purchase_idr_per_kg": {"P1": "2000", "P2": "2000"},
            "holding_idr_per_kg": {"P1": "1000", "P2": "1000"},
        },
        "data_provenance": [
            {"pointer": "/data/periods", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/initial_stock_kg", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/demand_kg", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/capacity_kg", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/setup_idr", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/purchase_idr_per_kg", "source_id": "s1", "transformation": "direct"},
            {"pointer": "/data/holding_idr_per_kg", "source_id": "s1", "transformation": "direct"},
        ],
        "decision_space": [
            {"id": "order_kg", "shape": "total_map", "value_type": "real", "unit": "kg", "axes": ["/data/periods"]},
            {"id": "slot_open", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/periods"]},
        ],
        "observations": [
            {
                "id": "stock_end_kg",
                "shape": "total_map",
                "value_type": "real",
                "unit": "kg",
                "axes": ["/data/periods"],
                "definition": {
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "initial": {"op": "data", "pointer": "/data/initial_stock_kg"},
                    "recurrence": {
                        "op": "sub",
                        "left": {
                            "op": "add",
                            "args": [
                                {"op": "prev_obs"},
                                {"op": "decision", "field": "order_kg", "keys": [{"var": "t"}]},
                            ],
                        },
                        "right": {"op": "data", "pointer": "/data/demand_kg", "keys": [{"var": "t"}]},
                    },
                },
            }
        ],
        "requirements": [
            {
                "id": "INV-NONNEG",
                "rule": "nonneg_order",
                "statement": "Pesanan >= 0.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "order_kg", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "INV-SLOT",
                "rule": "binary_slot",
                "statement": "Slot biner 0/1.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {"op": "is_binary", "arg": {"op": "decision", "field": "slot_open", "keys": [{"var": "t"}]}},
                },
            },
            {
                "id": "INV-CLOSED",
                "rule": "closed_no_order",
                "statement": "Jika slot tertutup, pesanan harus 0.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {
                        "op": "implies",
                        "if": {"op": "eq", "left": {"op": "decision", "field": "slot_open", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}},
                        "then": {"op": "eq", "left": {"op": "decision", "field": "order_kg", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}},
                    },
                },
            },
            {
                "id": "INV-CAP",
                "rule": "within_cap",
                "statement": "Pesanan <= kapasitas.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {
                        "op": "le",
                        "left": {"op": "decision", "field": "order_kg", "keys": [{"var": "t"}]},
                        "right": {"op": "data", "pointer": "/data/capacity_kg", "keys": [{"var": "t"}]},
                    },
                },
            },
            {
                "id": "INV-DEMAND",
                "rule": "stock_nonneg",
                "statement": "Stok akhir >= 0.",
                "source_ids": ["s1"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "t", "in": "/data/periods"}],
                    "body": {"op": "ge", "left": {"op": "obs", "id": "stock_end_kg", "keys": [{"var": "t"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
        ],
        "objective": {
            "id": "INV-COST",
            "direction": "min",
            "unit": "idr",
            "statement": "Minimalkan biaya total.",
            "source_ids": ["s1"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "t", "in": "/data/periods"}],
                "body": {
                    "op": "add",
                    "args": [
                        {"op": "mul", "left": {"op": "data", "pointer": "/data/setup_idr", "keys": [{"var": "t"}]}, "right": {"op": "decision", "field": "slot_open", "keys": [{"var": "t"}]}},
                        {"op": "mul", "left": {"op": "data", "pointer": "/data/purchase_idr_per_kg", "keys": [{"var": "t"}]}, "right": {"op": "decision", "field": "order_kg", "keys": [{"var": "t"}]}},
                        {"op": "mul", "left": {"op": "data", "pointer": "/data/holding_idr_per_kg", "keys": [{"var": "t"}]}, "right": {"op": "obs", "id": "stock_end_kg", "keys": [{"var": "t"}]}},
                    ],
                },
            },
        },
    }


def test_declarative_knapsack_zero_custom_oracle_full_verify_and_solve() -> None:
    psir = _knapsack_declarative_psir()
    mir = _knapsack_mir()
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    # Valid MIR passes formal verification + solves to exact optimum 90 (I1+I2: weight 2+3=5, value 40+50=90)
    e2e = verify_and_solve(psir=psir, mir=mir, decision_mapping=mapping)
    assert not e2e.blocked_by_gate
    assert e2e.gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED.value
    assert e2e.solver_result is not None and e2e.solver_result.status == SolverStatus.OPTIMAL
    assert e2e.solution_verification is not None
    assert e2e.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e.solution_verification.recomputed_psir_objective_exact == "90"
    assert e2e.solution_verification.business_decision == {"pick": {"I1": "1", "I2": "1", "I3": "0"}}

    # Faulty MIR (relax binary -> real) is caught formally and blocked before solver
    bad_mir = copy.deepcopy(mir)
    bad_mir["variables"][0]["domain"] = "real"
    bad_mir["variables"][0]["lower"] = {"op": "literal", "value": "0", "unit": {}}
    bad_mir["variables"][0]["upper"] = {"op": "literal", "value": "1", "unit": {}}
    e2e_bad = verify_and_solve(psir=psir, mir=bad_mir, decision_mapping=mapping)
    assert e2e_bad.blocked_by_gate
    assert e2e_bad.gate_decision == GateDecision.FAILED.value
    assert e2e_bad.solver_result is None


def test_declarative_transportation_2d_sparse_tuple_verify_and_solve() -> None:
    psir = _transportation_declarative_psir()
    mir = _transportation_mir()
    mapping = [{"field": "ship_kg", "variable": "f", "mode": "direct"}]

    # Optimum: W1->S1: 10 (cost 40), W2->S1: 2 (cost 10), W2->S2: 8 (cost 24) => total exact cost = 74
    e2e = verify_and_solve(psir=psir, mir=mir, decision_mapping=mapping)
    assert not e2e.blocked_by_gate
    assert e2e.gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED.value
    assert e2e.solution_verification is not None
    assert e2e.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e.solution_verification.recomputed_mir_objective_exact == "74"
    assert e2e.solution_verification.recomputed_psir_objective_exact == "74"

    # Mutate demand >= to <= -> formal soundness violation detected!
    bad_mir = copy.deepcopy(mir)
    bad_mir["constraints"][1]["relation"] = "le"
    rep = verify_candidate(psir=psir, mir=bad_mir, decision_mapping=mapping)
    assert rep.gate.decision == GateDecision.FAILED


def test_declarative_inventory_recurrence_matches_fixture_mir_and_observations() -> None:
    from pathlib import Path

    psir = _declarative_inventory_psir()
    mir_path = Path(__file__).resolve().parents[1] / "fixtures" / "mir" / "valid" / "inventory.json"
    mir = json.loads(mir_path.read_text(encoding="utf-8"))
    mapping = [
        {"field": "order_kg", "variable": "order_kg", "mode": "direct"},
        {"field": "slot_open", "variable": "open_slot", "mode": "direct"},
        {"field": "stock_end_kg", "variable": "stock_kg", "mode": "derived_observation"},
    ]

    # Exact oracle check
    ev = evaluate_psir_decision(psir, {"order_kg": {"P1": "2", "P2": "4"}, "slot_open": {"P1": "1", "P2": "1"}})
    assert ev.feasible is True
    assert ev.objective == Fraction(23000)
    assert ev.observations == {"stock_end_kg": {"P1": Fraction(0), "P2": Fraction(0)}}

    # Full formal verification + HiGHS + independent solution verification
    e2e = verify_and_solve(psir=psir, mir=mir, decision_mapping=mapping)
    assert not e2e.blocked_by_gate
    assert e2e.gate_decision == GateDecision.PASSED_FORMALLY_VERIFIED.value
    assert e2e.solution_verification is not None
    assert e2e.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e.solution_verification.recomputed_psir_objective_exact == "23000"
    assert e2e.solution_verification.derived_observations == {"stock_end_kg": {"P1": "0", "P2": "0"}}


def test_declarative_nonlinear_spec_rejected_failsafe_as_inconclusive() -> None:
    psir = _knapsack_declarative_psir()
    # Inject illegal decision * decision product in objective
    psir["objective"]["expression"] = {
        "op": "mul",
        "left": {"op": "decision", "field": "pick", "keys": ["I1"]},
        "right": {"op": "decision", "field": "pick", "keys": ["I2"]},
    }
    issues = validate_declarative_psir(psir)
    assert any(i.code == "DECL_NONLINEAR" for i in issues)

    res = validate_psir(psir)
    assert res.pre03_status == RuleStatus.INCONCLUSIVE

    rep = verify_candidate(
        psir=psir,
        mir=_knapsack_mir(),
        decision_mapping=[{"field": "pick", "variable": "x", "mode": "direct"}],
    )
    assert rep.gate.decision == GateDecision.INCONCLUSIVE


def test_model_generation_engine_clarification_patterns_and_multicandidate_solve() -> None:
    # Build draft knapsack PSIR with an open question and proposed assumption
    draft = _knapsack_declarative_psir()
    draft["baseline"] = {"status": "draft"}
    draft["assumptions"][0]["status"] = "proposed"
    draft["open_questions"] = [{"id": "Q1", "question": "Apakah item boleh dipecah?", "status": "open"}]

    mir_good = _knapsack_mir()
    mir_bad = copy.deepcopy(mir_good)
    mir_bad["objective"]["sense"] = "min"
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    # Candidate 1 fails initial + 1 repair (max_repairs=1 -> 2 attempts); Candidate 2 succeeds on attempt 1!
    model = ScriptedChatModel(
        responses=[
            json.dumps(draft),  # extract_requirements
            json.dumps({"mir": mir_bad, "decision_mapping": mapping, "rationale": "cand1 attempt1"}),
            json.dumps({"mir": mir_bad, "decision_mapping": mapping, "rationale": "cand1 attempt2"}),
            json.dumps({"mir": mir_good, "decision_mapping": mapping, "rationale": "cand2 attempt1"}),
        ]
    )
    engine = ModelGenerationEngine(model)

    # Step 1: Extract draft PSIR (forced to draft)
    proposal = engine.extract_requirements("Pilih 3 item dengan kapasitas 5 kg untuk maksimalkan nilai.")
    clar = engine.inspect_clarifications(proposal.psir)
    assert not clar.ready_to_confirm
    assert len(clar.open_questions) == 1
    assert len(clar.unconfirmed_assumptions) == 1

    # Step 2: Resolve clarifications & confirm baseline
    confirmed_psir, psir_sha = engine.apply_clarifications_and_confirm(
        proposal.psir,
        authority="product_owner",
        question_resolutions={"Q1": "Tidak boleh dipecah, harus 0/1."},
        confirm_assumption_ids=["K-A1"],
    )
    assert len(psir_sha) == 64
    assert engine.inspect_clarifications(confirmed_psir).ready_to_confirm

    # Pattern selector picks IP-KNAPSACK-SELECTION automatically
    patterns = [p.pattern_id for p in select_relevant_patterns(confirmed_psir)]
    assert "IP-KNAPSACK-SELECTION" in patterns

    # Step 3 & 4: Multi-candidate generation + MMVE gate + HiGHS + independent solution verification
    gen_res, e2e = engine.generate_verify_and_solve(
        confirmed_psir,
        max_repairs=1,
        num_candidates=2,
    )
    assert gen_res.status == PipelineOutcomeStatus.VERIFIED
    assert gen_res.selected_candidate_index == 1
    assert gen_res.candidates_tried == 2
    assert e2e is not None and not e2e.blocked_by_gate
    assert e2e.solution_verification is not None
    assert e2e.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e.solution_verification.recomputed_psir_objective_exact == "90"
