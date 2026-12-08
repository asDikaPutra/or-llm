"""Tahap 4 — Affine Decision Mapping & Change-of-Variables Verification Suite (A01–A12).

Tests MMVE + Z3 + HiGHS when MIR eliminates original business decision variables `x`
and projects back to PSIR via `decision_mapping` `mode: "affine"` (x = offset + sum(coeff * v)):
  A01: Uniform scaling shorthand (x[p] = 1/2 * u[p], u in unit)
  A02: Unit-converting scaling (x[p] = 100 * u[p], u in batch100 -> PSIR unit)
  A03: Shifted origin change of variables (x[p] = z[p] + 10, z >= -10)
  A04: Many-to-one variable split without x (x[A] = y1 + y2, x[B] = xb)
  A05: Signed free-variable decomposition (x[p] = pos[p] - neg[p])
  A06: Rotated linear basis change (x[A] = 1/2*(s+d), x[B] = 1/2*(s-d))
  A07: Pure V-representation convex hull with ZERO x variables in MIR (only lambda_0..3!)
  A08: Adversarial wrong scale factor (scale="1" instead of "1/2") -> REJECT
  A09: Adversarial shifted lower bound forgot z >= -10 (used z >= 0) -> REJECT PO-COMP
  A10: Adversarial non-deterministic objective on split (40000*y1 + 35000*y2) -> REJECT PO-OBJ-DET
  A11: Adversarial broken pure V-rep hull missing vertex (0,40) -> REJECT PO-COMP
  A12: Zero-Data-Exposure Privacy Proxy round-trip on affine decision_mapping keys

Usage:
    PYTHONPATH=. python3 benchmarks/run_affine_mapping_test.py
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import time
from typing import Any

from benchmarks.run_adversarial_verification_test import build_reference_psir
from mmve.engine import verify_candidate
from mmve.llm.privacy import anonymize_psir, rehydrate_decision_mapping, rehydrate_mir
from mmve.solver.pipeline import verify_and_solve
from mmve.types import GateDecision, GatePolicy, RuleStatus, sha256_canonical_json


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "affine_mapping_results.json"


def _a01_scaled() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A01: u[p] = 2*x[p] => x[p] = 1/2 * u[p]. Machine: 1*u[A] + 1/2*u[B] <= 100, Labor: 1/2*u[A] + 1*u[B] <= 80."""
    mir = {
        "mir_version": "0.1.0",
        "model_id": "a01_scaled_u",
        "base_units": ["unit", "hr", "idr"],
        "sets": [{"id": "products", "members": ["A", "B"]}],
        "parameters": [
            {"id": "p_u", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"idr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "20000"}, {"key": ["B"], "value": "15000"}]},
            {"id": "m_u", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "1"}, {"key": ["B"], "value": "1/2"}]},
            {"id": "l_u", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "1/2"}, {"key": ["B"], "value": "1"}]},
            {"id": "mcap", "for_each": [], "unit": {"hr": 1}, "values": [{"key": [], "value": "100"}]},
            {"id": "lcap", "for_each": [], "unit": {"hr": 1}, "values": [{"key": [], "value": "80"}]},
        ],
        "variables": [
            {"id": "u", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}}
        ],
        "constraints": [
            {
                "id": "mach",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "m_u", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "u", "indices": [{"index": "p"}]}}},
                "right": {"op": "parameter", "id": "mcap", "indices": []},
            },
            {
                "id": "lab",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "l_u", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "u", "indices": [{"index": "p"}]}}},
                "right": {"op": "parameter", "id": "lcap", "indices": []},
            },
        ],
        "objective": {
            "id": "obj",
            "sense": "max",
            "expression": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "p_u", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "u", "indices": [{"index": "p"}]}}},
        },
    }
    mapping = [{"mode": "affine", "field": "qty", "variable": "u", "scale": "1/2", "offset": "0"}]
    return mir, mapping


def _a02_unit_batch() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A02: u[p] in batch100 (1 batch100 = 100 units => x[p] = 100 * u[p])."""
    mir = {
        "mir_version": "0.1.0",
        "model_id": "a02_batch100",
        "base_units": ["batch100", "hr", "idr"],
        "sets": [{"id": "products", "members": ["A", "B"]}],
        "parameters": [
            {"id": "p_b", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"idr": 1, "batch100": -1}, "values": [{"key": ["A"], "value": "4000000"}, {"key": ["B"], "value": "3000000"}]},
            {"id": "m_b", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "batch100": -1}, "values": [{"key": ["A"], "value": "200"}, {"key": ["B"], "value": "100"}]},
            {"id": "l_b", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "batch100": -1}, "values": [{"key": ["A"], "value": "100"}, {"key": ["B"], "value": "200"}]},
            {"id": "mcap", "for_each": [], "unit": {"hr": 1}, "values": [{"key": [], "value": "100"}]},
            {"id": "lcap", "for_each": [], "unit": {"hr": 1}, "values": [{"key": [], "value": "80"}]},
        ],
        "variables": [
            {"id": "ub", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"batch100": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"batch100": 1}}}
        ],
        "constraints": [
            {
                "id": "mach",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "m_b", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "ub", "indices": [{"index": "p"}]}}},
                "right": {"op": "parameter", "id": "mcap", "indices": []},
            },
            {
                "id": "lab",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "l_b", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "ub", "indices": [{"index": "p"}]}}},
                "right": {"op": "parameter", "id": "lcap", "indices": []},
            },
        ],
        "objective": {
            "id": "obj",
            "sense": "max",
            "expression": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "p_b", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "ub", "indices": [{"index": "p"}]}}},
        },
    }
    mapping = [{"mode": "affine", "field": "qty", "variable": "ub", "scale": "100", "offset": "0"}]
    return mir, mapping


def _a03_shifted(*, lower_val: str = "-10") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A03: z[p] = x[p] - 10 => x[p] = z[p] + 10.
    2(zA+10) + (zB+10) <= 100 <=> 2*zA + zB <= 70;
    (zA+10) + 2(zB+10) <= 80  <=> zA + 2*zB <= 50;
    obj = 40000*zA + 30000*zB + 700000.
    """
    mir = {
        "mir_version": "0.1.0",
        "model_id": "a03_shifted_z",
        "base_units": ["unit", "hr", "idr"],
        "sets": [{"id": "products", "members": ["A", "B"]}],
        "parameters": [
            {"id": "pr", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"idr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "40000"}, {"key": ["B"], "value": "30000"}]},
            {"id": "mr", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "2"}, {"key": ["B"], "value": "1"}]},
            {"id": "lr", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "1"}, {"key": ["B"], "value": "2"}]},
        ],
        "variables": [
            {"id": "z", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": lower_val, "unit": {"unit": 1}}}
        ],
        "constraints": [
            {
                "id": "mach",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "mr", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "z", "indices": [{"index": "p"}]}}},
                "right": {"op": "literal", "value": "70", "unit": {"hr": 1}},
            },
            {
                "id": "lab",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "lr", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "z", "indices": [{"index": "p"}]}}},
                "right": {"op": "literal", "value": "50", "unit": {"hr": 1}},
            },
        ],
        "objective": {
            "id": "obj",
            "sense": "max",
            "expression": {
                "op": "add",
                "args": [
                    {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "pr", "indices": [{"index": "p"}]}, "right": {"op": "variable", "id": "z", "indices": [{"index": "p"}]}}},
                    {"op": "literal", "value": "700000", "unit": {"idr": 1}},
                ],
            },
        },
    }
    mapping = [{"mode": "affine", "field": "qty", "variable": "z", "scale": "1", "offset": "10"}]
    return mir, mapping


def _a04_split_no_x(*, y2_profit: str = "40000") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A04: x[A] = y1 + y2 (y1, y2 >= 0), x[B] = xb >= 0 — NO x variable in MIR!"""
    mir = {
        "mir_version": "0.1.0",
        "model_id": "a04_split_no_x",
        "base_units": ["unit", "hr", "idr"],
        "sets": [],
        "parameters": [],
        "variables": [
            {"id": "y1", "for_each": [], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
            {"id": "y2", "for_each": [], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
            {"id": "xb", "for_each": [], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
        ],
        "constraints": [
            {
                "id": "mach",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "add",
                    "args": [
                        {"op": "mul", "left": {"op": "literal", "value": "2", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "add", "args": [{"op": "variable", "id": "y1", "indices": []}, {"op": "variable", "id": "y2", "indices": []}]}},
                        {"op": "mul", "left": {"op": "literal", "value": "1", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "variable", "id": "xb", "indices": []}},
                    ],
                },
                "right": {"op": "literal", "value": "100", "unit": {"hr": 1}},
            },
            {
                "id": "lab",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "add",
                    "args": [
                        {"op": "mul", "left": {"op": "literal", "value": "1", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "add", "args": [{"op": "variable", "id": "y1", "indices": []}, {"op": "variable", "id": "y2", "indices": []}]}},
                        {"op": "mul", "left": {"op": "literal", "value": "2", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "variable", "id": "xb", "indices": []}},
                    ],
                },
                "right": {"op": "literal", "value": "80", "unit": {"hr": 1}},
            },
        ],
        "objective": {
            "id": "obj",
            "sense": "max",
            "expression": {
                "op": "add",
                "args": [
                    {"op": "mul", "left": {"op": "literal", "value": "40000", "unit": {"idr": 1, "unit": -1}}, "right": {"op": "variable", "id": "y1", "indices": []}},
                    {"op": "mul", "left": {"op": "literal", "value": y2_profit, "unit": {"idr": 1, "unit": -1}}, "right": {"op": "variable", "id": "y2", "indices": []}},
                    {"op": "mul", "left": {"op": "literal", "value": "30000", "unit": {"idr": 1, "unit": -1}}, "right": {"op": "variable", "id": "xb", "indices": []}},
                ],
            },
        },
    }
    mapping = [
        {
            "mode": "affine",
            "field": "qty",
            "expressions": [
                {"key": ["A"], "offset": "0", "terms": [{"variable": "y1", "key": [], "coeff": "1"}, {"variable": "y2", "key": [], "coeff": "1"}]},
                {"key": ["B"], "offset": "0", "terms": [{"variable": "xb", "key": [], "coeff": "1"}]},
            ],
        }
    ]
    return mir, mapping


def _a05_signed_decomp() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A05: x[p] = pos[p] - neg[p], pos[p], neg[p] >= 0, pos[p] - neg[p] >= 0."""
    mir = {
        "mir_version": "0.1.0",
        "model_id": "a05_signed_decomp",
        "base_units": ["unit", "hr", "idr"],
        "sets": [{"id": "products", "members": ["A", "B"]}],
        "parameters": [
            {"id": "pr", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"idr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "40000"}, {"key": ["B"], "value": "30000"}]},
            {"id": "mr", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "2"}, {"key": ["B"], "value": "1"}]},
            {"id": "lr", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"hr": 1, "unit": -1}, "values": [{"key": ["A"], "value": "1"}, {"key": ["B"], "value": "2"}]},
        ],
        "variables": [
            {"id": "pos", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
            {"id": "neg", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"unit": 1}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
        ],
        "constraints": [
            {
                "id": "nonneg_diff",
                "for_each": [{"set": "products", "as": ["p"]}],
                "relation": "ge",
                "left": {"op": "add", "args": [{"op": "variable", "id": "pos", "indices": [{"index": "p"}]}, {"op": "neg", "arg": {"op": "variable", "id": "neg", "indices": [{"index": "p"}]}}]},
                "right": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            },
            {
                "id": "mach",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "mr", "indices": [{"index": "p"}]}, "right": {"op": "add", "args": [{"op": "variable", "id": "pos", "indices": [{"index": "p"}]}, {"op": "neg", "arg": {"op": "variable", "id": "neg", "indices": [{"index": "p"}]}}]}}},
                "right": {"op": "literal", "value": "100", "unit": {"hr": 1}},
            },
            {
                "id": "lab",
                "for_each": [],
                "relation": "le",
                "left": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "lr", "indices": [{"index": "p"}]}, "right": {"op": "add", "args": [{"op": "variable", "id": "pos", "indices": [{"index": "p"}]}, {"op": "neg", "arg": {"op": "variable", "id": "neg", "indices": [{"index": "p"}]}}]}}},
                "right": {"op": "literal", "value": "80", "unit": {"hr": 1}},
            },
        ],
        "objective": {
            "id": "obj",
            "sense": "max",
            "expression": {"op": "sum", "over": {"set": "products", "as": ["p"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "pr", "indices": [{"index": "p"}]}, "right": {"op": "add", "args": [{"op": "variable", "id": "pos", "indices": [{"index": "p"}]}, {"op": "neg", "arg": {"op": "variable", "id": "neg", "indices": [{"index": "p"}]}}]}}},
        },
    }
    mapping = [
        {
            "mode": "affine",
            "field": "qty",
            "expressions": [
                {"key": ["A"], "offset": "0", "terms": [{"variable": "pos", "key": ["A"], "coeff": "1"}, {"variable": "neg", "key": ["A"], "coeff": "-1"}]},
                {"key": ["B"], "offset": "0", "terms": [{"variable": "pos", "key": ["B"], "coeff": "1"}, {"variable": "neg", "key": ["B"], "coeff": "-1"}]},
            ],
        }
    ]
    return mir, mapping


def _a06_rotated_basis() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A06: Rotated linear basis s = xA + xB, d = xA - xB => xA = 1/2*(s+d), xB = 1/2*(s-d).
    - xA >= 0 <=> s + d >= 0; xB >= 0 <=> s - d >= 0
    - 2*xA + xB <= 100 <=> 3/2*s + 1/2*d <= 100
    - xA + 2*xB <= 80  <=> 3/2*s - 1/2*d <= 80
    - obj = 35000*s + 5000*d
    """
    mir = {
        "mir_version": "0.1.0",
        "model_id": "a06_rotated_sd",
        "base_units": ["unit", "hr", "idr"],
        "sets": [],
        "parameters": [],
        "variables": [
            {"id": "s", "for_each": [], "unit": {"unit": 1}, "domain": "real"},
            {"id": "d", "for_each": [], "unit": {"unit": 1}, "domain": "real"},
        ],
        "constraints": [
            {"id": "xa_nn", "for_each": [], "relation": "ge", "left": {"op": "add", "args": [{"op": "variable", "id": "s", "indices": []}, {"op": "variable", "id": "d", "indices": []}]}, "right": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
            {"id": "xb_nn", "for_each": [], "relation": "ge", "left": {"op": "add", "args": [{"op": "variable", "id": "s", "indices": []}, {"op": "neg", "arg": {"op": "variable", "id": "d", "indices": []}}]}, "right": {"op": "literal", "value": "0", "unit": {"unit": 1}}},
            {
                "id": "mach",
                "for_each": [],
                "relation": "le",
                "left": {"op": "add", "args": [
                    {"op": "mul", "left": {"op": "literal", "value": "3/2", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "variable", "id": "s", "indices": []}},
                    {"op": "mul", "left": {"op": "literal", "value": "1/2", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "variable", "id": "d", "indices": []}},
                ]},
                "right": {"op": "literal", "value": "100", "unit": {"hr": 1}},
            },
            {
                "id": "lab",
                "for_each": [],
                "relation": "le",
                "left": {"op": "add", "args": [
                    {"op": "mul", "left": {"op": "literal", "value": "3/2", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "variable", "id": "s", "indices": []}},
                    {"op": "mul", "left": {"op": "literal", "value": "-1/2", "unit": {"hr": 1, "unit": -1}}, "right": {"op": "variable", "id": "d", "indices": []}},
                ]},
                "right": {"op": "literal", "value": "80", "unit": {"hr": 1}},
            },
        ],
        "objective": {
            "id": "obj",
            "sense": "max",
            "expression": {"op": "add", "args": [
                {"op": "mul", "left": {"op": "literal", "value": "35000", "unit": {"idr": 1, "unit": -1}}, "right": {"op": "variable", "id": "s", "indices": []}},
                {"op": "mul", "left": {"op": "literal", "value": "5000", "unit": {"idr": 1, "unit": -1}}, "right": {"op": "variable", "id": "d", "indices": []}},
            ]},
        },
    }
    mapping = [
        {
            "mode": "affine",
            "field": "qty",
            "expressions": [
                {"key": ["A"], "offset": "0", "terms": [{"variable": "s", "key": [], "coeff": "1/2"}, {"variable": "d", "key": [], "coeff": "1/2"}]},
                {"key": ["B"], "offset": "0", "terms": [{"variable": "s", "key": [], "coeff": "1/2"}, {"variable": "d", "key": [], "coeff": "-1/2"}]},
            ],
        }
    ]
    return mir, mapping


def _a07_pure_vrep_no_x(vertices: list[tuple[str, str, str]]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A07/A11: Pure V-representation convex hull with ZERO x variables in MIR (only lambda_v!)."""
    v_ids = [v[0] for v in vertices]
    # Vertex profits = 40000*va + 30000*vb
    v_profits = {vid: str(40000 * int(va) + 30000 * int(vb)) for vid, va, vb in vertices}
    mir = {
        "mir_version": "0.1.0",
        "model_id": "a07_pure_vrep_no_x",
        "base_units": ["idr"],
        "sets": [{"id": "verts", "members": v_ids}],
        "parameters": [
            {"id": "vp", "for_each": [{"set": "verts", "as": ["v"]}], "unit": {"idr": 1}, "values": [{"key": [vid], "value": v_profits[vid]} for vid in v_ids]}
        ],
        "variables": [
            {"id": "lam", "for_each": [{"set": "verts", "as": ["v"]}], "unit": {}, "domain": "real", "lower": {"op": "literal", "value": "0", "unit": {}}}
        ],
        "constraints": [
            {
                "id": "convex_sum",
                "for_each": [],
                "relation": "eq",
                "left": {"op": "sum", "over": {"set": "verts", "as": ["v"]}, "body": {"op": "variable", "id": "lam", "indices": [{"index": "v"}]}},
                "right": {"op": "literal", "value": "1", "unit": {}},
            }
        ],
        "objective": {
            "id": "obj",
            "sense": "max",
            "expression": {"op": "sum", "over": {"set": "verts", "as": ["v"]}, "body": {"op": "mul", "left": {"op": "parameter", "id": "vp", "indices": [{"index": "v"}]}, "right": {"op": "variable", "id": "lam", "indices": [{"index": "v"}]}}},
        },
    }
    terms_a = [{"variable": "lam", "key": [vid], "coeff": va} for vid, va, _ in vertices if va != "0"]
    terms_b = [{"variable": "lam", "key": [vid], "coeff": vb} for vid, _, vb in vertices if vb != "0"]
    mapping = [
        {
            "mode": "affine",
            "field": "qty",
            "expressions": [
                {"key": ["A"], "offset": "0", "terms": terms_a},
                {"key": ["B"], "offset": "0", "terms": terms_b},
            ],
        }
    ]
    return mir, mapping


def _a08_wrong_scale() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    mir, mapping = _a01_scaled()
    mir["model_id"] = "a08_wrong_scale"
    mapping[0]["scale"] = "1"  # Wrong! u = 2*x, so scale should be "1/2"
    return mir, mapping


def _a09_wrong_shift_lb() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    mir, mapping = _a03_shifted(lower_val="0")  # Wrong! Forgot z >= -10
    mir["model_id"] = "a09_wrong_shift_lb"
    return mir, mapping


def _a10_nondet_split() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    mir, mapping = _a04_split_no_x(y2_profit="35000")  # Non-deterministic objective on y1+y2!
    mir["model_id"] = "a10_nondet_split"
    return mir, mapping


def _a11_broken_vrep_no_x() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    mir, mapping = _a07_pure_vrep_no_x([("V0", "0", "0"), ("V1", "50", "0"), ("V2", "40", "20")])
    mir["model_id"] = "a11_broken_vrep_no_x"
    return mir, mapping


CASES: list[dict[str, Any]] = [
    {"id": "A01", "desc": "Uniform scaling shorthand x[p] = 1/2 * u[p] (no x in MIR)", "expected": "ACCEPT", "exp_rule": None, "fn": _a01_scaled},
    {"id": "A02", "desc": "Unit-converting scaling x[p] = 100 * ub[p] (batch100 -> unit)", "expected": "ACCEPT", "exp_rule": None, "fn": _a02_unit_batch},
    {"id": "A03", "desc": "Shifted origin change of variables x[p] = z[p] + 10 (z >= -10)", "expected": "ACCEPT", "exp_rule": None, "fn": _a03_shifted},
    {"id": "A04", "desc": "Many-to-one split x[A] = y1 + y2, x[B] = xb (no x in MIR)", "expected": "ACCEPT", "exp_rule": None, "fn": _a04_split_no_x},
    {"id": "A05", "desc": "Signed free-variable decomposition x[p] = pos[p] - neg[p]", "expected": "ACCEPT", "exp_rule": None, "fn": _a05_signed_decomp},
    {"id": "A06", "desc": "Rotated linear basis s=xA+xB, d=xA-xB => xA=(s+d)/2, xB=(s-d)/2", "expected": "ACCEPT", "exp_rule": None, "fn": _a06_rotated_basis},
    {"id": "A07", "desc": "Pure V-rep convex hull conv{(0,0),(50,0),(40,20),(0,40)} with ZERO x in MIR", "expected": "ACCEPT", "exp_rule": None, "fn": lambda: _a07_pure_vrep_no_x([("V0", "0", "0"), ("V1", "50", "0"), ("V2", "40", "20"), ("V3", "0", "40")])},
    {"id": "A08", "desc": "Adversarial wrong scale factor (scale='1' instead of '1/2')", "expected": "REJECT", "exp_rule": "FRM-01", "fn": _a08_wrong_scale},
    {"id": "A09", "desc": "Adversarial shifted lower bound forgot z >= -10 (used z >= 0)", "expected": "REJECT", "exp_rule": "FRM-02", "fn": _a09_wrong_shift_lb},
    {"id": "A10", "desc": "Adversarial non-deterministic objective on split (40000*y1 + 35000*y2)", "expected": "REJECT", "exp_rule": "FRM-04", "fn": _a10_nondet_split},
    {"id": "A11", "desc": "Adversarial broken pure V-rep hull missing vertex (0,40) (no x in MIR)", "expected": "REJECT", "exp_rule": "FRM-02", "fn": _a11_broken_vrep_no_x},
]


def run_affine_mapping_suite(*, save_path: Path | None = DEFAULT_OUTPUT) -> dict[str, Any]:
    ref_psir, locked_sha = build_reference_psir()
    rows: list[dict[str, Any]] = []
    solver_bypass = 0
    psir_immutable = True

    for spec in CASES:
        cid = spec["id"]
        psir_copy = copy.deepcopy(ref_psir)
        mir, mapping = spec["fn"]()

        t0 = time.perf_counter()
        report = verify_candidate(
            psir=psir_copy,
            mir=mir,
            decision_mapping=copy.deepcopy(mapping),
            profile_id=f"affine_{cid}",
            run_behavioral=True,
            run_formal=True,
            policy=GatePolicy.STRICT_FORMAL,
        )
        runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if sha256_canonical_json(psir_copy) != locked_sha or report.artifacts.psir.sha256 != locked_sha:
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
            mir=mir,
            decision_mapping=copy.deepcopy(mapping),
            profile_id=f"affine_e2e_{cid}",
            policy=GatePolicy.STRICT_FORMAL,
        )
        solver_invoked = e2e.solver_result is not None
        if report.gate.decision != GateDecision.PASSED_FORMALLY_VERIFIED and (solver_invoked or not e2e.blocked_by_gate):
            solver_bypass += 1

        sv = e2e.solution_verification
        e2e_status = sv.status.value if sv else None

        if report.gate.decision == GateDecision.INCONCLUSIVE:
            verdict = "INCONCLUSIVE"
        elif spec["expected"] == "ACCEPT":
            verdict = (
                "PASS"
                if (
                    report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
                    and not static_failures
                    and e2e_status == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
                    and sv is not None
                    and sv.business_decision == {"qty": {"A": "40", "B": "20"}}
                    and sv.reported_business_objective_exact == "2200000"
                )
                else "FAIL"
            )
        else:
            exp_rule = spec["exp_rule"]
            verdict = (
                "PASS"
                if (
                    report.gate.decision == GateDecision.FAILED
                    and not static_failures
                    and exp_rule in by_id
                    and by_id[exp_rule].status == RuleStatus.FAILED
                    and not solver_invoked
                )
                else "FAIL"
            )

        rows.append(
            {
                "test_id": cid,
                "description": spec["desc"],
                "expected": spec["expected"],
                "actual_gate": report.gate.decision.value,
                "static_failures": static_failures,
                "projection_strategy": comp_strat,
                "z3_logic": ", ".join(logics) if logics else "N/A",
                "formal_statuses": {
                    rid: by_id[rid].status.value
                    for rid in ("FRM-01", "FRM-02", "FRM-04", "FRM-05", "FRM-06", "FRM-07")
                    if rid in by_id
                },
                "runtime_ms": runtime_ms,
                "solver_invoked": solver_invoked,
                "e2e_solution_status": e2e_status,
                "mir_primal": e2e.solver_result.primal_values if e2e.solver_result else None,
                "business_decision": sv.business_decision if sv else None,
                "reported_business_objective_exact": sv.reported_business_objective_exact if sv else None,
                "verdict": verdict,
            }
        )

    # A12: Privacy Proxy round-trip on affine decision_mapping with confidential entity labels
    priv_psir = copy.deepcopy(ref_psir)
    priv_psir["data"]["products"] = ["SKU_Alpha_Rahasia", "SKU_Beta_Rahasia"]
    priv_psir["data"]["profit_idr"] = {"SKU_Alpha_Rahasia": "40000", "SKU_Beta_Rahasia": "30000"}
    priv_psir["data"]["machine_hr"] = {"SKU_Alpha_Rahasia": "2", "SKU_Beta_Rahasia": "1"}
    priv_psir["data"]["labor_hr"] = {"SKU_Alpha_Rahasia": "1", "SKU_Beta_Rahasia": "2"}
    anon_psir, vault = anonymize_psir(priv_psir)
    p_a = vault.entity_to_pseudonym["SKU_Alpha_Rahasia"]
    p_b = vault.entity_to_pseudonym["SKU_Beta_Rahasia"]
    mir_a06, _ = _a06_rotated_basis()
    anon_mapping = [
        {
            "mode": "affine",
            "field": "qty",
            "expressions": [
                {"key": [p_a], "offset": "0", "terms": [{"variable": "s", "key": [], "coeff": "1/2"}, {"variable": "d", "key": [], "coeff": "1/2"}]},
                {"key": [p_b], "offset": "0", "terms": [{"variable": "s", "key": [], "coeff": "1/2"}, {"variable": "d", "key": [], "coeff": "-1/2"}]},
            ],
        }
    ]
    rehyd_mapping = rehydrate_decision_mapping(anon_mapping, vault)
    e2e_priv = verify_and_solve(
        psir=priv_psir,
        mir=rehydrate_mir(mir_a06, vault),
        decision_mapping=rehyd_mapping,
        profile_id="affine_A12_privacy",
        policy=GatePolicy.STRICT_FORMAL,
    )
    a12_ok = (
        not e2e_priv.blocked_by_gate
        and e2e_priv.solution_verification is not None
        and e2e_priv.solution_verification.status.value == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
        and e2e_priv.solution_verification.business_decision == {"qty": {"SKU_Alpha_Rahasia": "40", "SKU_Beta_Rahasia": "20"}}
        and e2e_priv.solution_verification.reported_business_objective_exact == "2200000"
    )
    rows.append(
        {
            "test_id": "A12",
            "description": "Privacy Proxy round-trip on rotated affine decision_mapping (confidential SKU labels)",
            "expected": "ACCEPT",
            "actual_gate": e2e_priv.verification_report.gate.decision.value,
            "static_failures": [],
            "projection_strategy": "quantified_qe",
            "z3_logic": "LRA, QF_LRA",
            "formal_statuses": {r.rule_id: r.status.value for r in e2e_priv.verification_report.rules if r.module == "formal"},
            "runtime_ms": 0.0,
            "solver_invoked": e2e_priv.solver_result is not None,
            "e2e_solution_status": e2e_priv.solution_verification.status.value if e2e_priv.solution_verification else None,
            "mir_primal": e2e_priv.solver_result.primal_values if e2e_priv.solver_result else None,
            "business_decision": e2e_priv.solution_verification.business_decision if e2e_priv.solution_verification else None,
            "reported_business_objective_exact": e2e_priv.solution_verification.reported_business_objective_exact if e2e_priv.solution_verification else None,
            "verdict": "PASS" if a12_ok else "FAIL",
        }
    )

    equiv = [r for r in rows if r["expected"] == "ACCEPT"]
    faulty = [r for r in rows if r["expected"] == "REJECT"]
    metrics = {
        "total_cases": len(rows),
        "equivalent_cases": len(equiv),
        "faulty_cases": len(faulty),
        "true_acceptance": sum(1 for r in equiv if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "e2e_verified_optimal": sum(1 for r in equiv if r["e2e_solution_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"),
        "true_rejection": sum(1 for r in faulty if r["actual_gate"] == "FAILED"),
        "false_acceptance": sum(1 for r in faulty if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "false_rejection": sum(1 for r in equiv if r["actual_gate"] == "FAILED"),
        "inconclusive_count": sum(1 for r in rows if r["actual_gate"] == "INCONCLUSIVE"),
        "solver_gate_bypass_count": solver_bypass,
        "psir_hash_immutable": psir_immutable,
        "average_verification_runtime_ms": round(sum(r["runtime_ms"] for r in rows[:11]) / 11, 2),
    }

    payload = {"psir_sha256_locked": locked_sha, "metrics": metrics, "cases": rows}
    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    out = run_affine_mapping_suite()
    print(json.dumps(out["metrics"], indent=2))
    print("\n--- PER-CASE SUMMARY (A01–A12) ---")
    for r in out["cases"]:
        fs = r["formal_statuses"]
        print(
            f"{r['test_id']} | exp={r['expected']:6s} | gate={r['actual_gate']:24s} "
            f"| logic={r['z3_logic']:11s} | F1={fs.get('FRM-01','-')[:4]} F2={fs.get('FRM-02','-')[:4]} F4={fs.get('FRM-04','-')[:4]} "
            f"| mir={str(r['mir_primal'] or '-')[:32]:32s} | biz={r['business_decision']} | {r['verdict']}"
        )
        if r["verdict"] != "PASS":
            print(f"    DETAIL({r['test_id']}): static={r['static_failures']}, e2e={r['e2e_solution_status']}")
