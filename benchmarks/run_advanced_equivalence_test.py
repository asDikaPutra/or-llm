"""Tahap 3 — Advanced Mathematical Equivalence & Auxiliary Projection Test Runner (E01–E16).

Tests MMVE + Z3 + HiGHS across 16 advanced mathematical reformulations and adversarial
extended-formulation traps using the SAME immutable SHA-256 locked reference PSIR:
- Tier 2 (triangular_witness): single/dual slacks, multi-hop auxiliary chains, unit-scaled auxiliaries, broken slacks
- Tier 4 (finite_expansion): binary auxiliary projection
- Tier 5 (quantified_qe): non-unique variable split (x_A = y1 + y2), inequality-coupled buffer,
  full V-representation vs H-representation polytope equivalence (convex hull of 4 vertices!), broken hulls
- Regime 2 (epigraph) & PO-OBJ-DET: valid epigraph, non-deterministic auxiliary objective, loose epigraph bound
- Surrogate relaxation trap: summed constraints 3A + 3B <= 180

Usage:
    PYTHONPATH=. python3 benchmarks/run_advanced_equivalence_test.py
"""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path
import time
from typing import Any

from benchmarks.run_adversarial_verification_test import (
    _eval_ref_psir,
    build_baseline_mir,
    build_reference_psir,
)
from mmve.engine import verify_candidate
from mmve.solver.pipeline import verify_and_solve
from mmve.types import GateDecision, GatePolicy, RuleStatus, parse_rational, sha256_canonical_json


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "advanced_equivalence_results.json"


# ---------------------------------------------------------------------------
# 16 Advanced Formulations (E01–E16)
# ---------------------------------------------------------------------------


def _case_e01() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E01: Single slack variable 2*A + B + s_mach == 100, s_mach >= 0."""
    m = build_baseline_mir()
    m["variables"].append(
        {
            "id": "s_mach",
            "for_each": [],
            "unit": {"hr": 1},
            "domain": "real",
            "lower": {"op": "literal", "value": "0", "unit": {"hr": 1}},
        }
    )
    c = m["constraints"][0]
    c["relation"] = "eq"
    c["left"] = {
        "op": "add",
        "args": [c["left"], {"op": "variable", "id": "s_mach", "indices": []}],
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "s_mach", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e02() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E02: Full standard form — indexed slack variables s[r] >= 0 for both machine & labor."""
    m = build_baseline_mir()
    m["sets"].append({"id": "res", "members": ["mach", "lab"]})
    m["variables"].append(
        {
            "id": "s",
            "for_each": [{"set": "res", "as": ["r"]}],
            "unit": {"hr": 1},
            "domain": "real",
            "lower": {"op": "literal", "value": "0", "unit": {"hr": 1}},
        }
    )
    m["constraints"][0]["relation"] = "eq"
    m["constraints"][0]["left"] = {
        "op": "add",
        "args": [m["constraints"][0]["left"], {"op": "variable", "id": "s", "indices": [{"member": "mach"}]}],
    }
    m["constraints"][1]["relation"] = "eq"
    m["constraints"][1]["left"] = {
        "op": "add",
        "args": [m["constraints"][1]["left"], {"op": "variable", "id": "s", "indices": [{"member": "lab"}]}],
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "s", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e03() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E03: Multi-hop chained auxiliaries: u_mach=2A+B, s_mach=100-u_mach>=0, rev[p]=profit[p]*x[p], max sum rev."""
    m = build_baseline_mir()
    m["variables"].extend(
        [
            {"id": "u_mach", "for_each": [], "unit": {"hr": 1}, "domain": "real"},
            {
                "id": "s_mach",
                "for_each": [],
                "unit": {"hr": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"hr": 1}},
            },
            {"id": "rev", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"idr": 1}, "domain": "real"},
        ]
    )
    mach_expr = m["constraints"][0]["left"]
    m["constraints"][0] = {
        "id": "def_u_mach",
        "for_each": [],
        "relation": "eq",
        "left": {"op": "variable", "id": "u_mach", "indices": []},
        "right": mach_expr,
    }
    m["constraints"].append(
        {
            "id": "mach_slack_balance",
            "for_each": [],
            "relation": "eq",
            "left": {
                "op": "add",
                "args": [
                    {"op": "variable", "id": "u_mach", "indices": []},
                    {"op": "variable", "id": "s_mach", "indices": []},
                ],
            },
            "right": {"op": "parameter", "id": "mach_cap", "indices": []},
        }
    )
    m["constraints"].append(
        {
            "id": "def_rev",
            "for_each": [{"set": "products", "as": ["p"]}],
            "relation": "eq",
            "left": {"op": "variable", "id": "rev", "indices": [{"index": "p"}]},
            "right": {
                "op": "mul",
                "left": {"op": "parameter", "id": "profit", "indices": [{"index": "p"}]},
                "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
            },
        }
    )
    m["objective"]["expression"] = {
        "op": "sum",
        "over": {"set": "products", "as": ["p"]},
        "body": {"op": "variable", "id": "rev", "indices": [{"index": "p"}]},
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "u_mach", "mode": "auxiliary"},
        {"variable": "s_mach", "mode": "auxiliary"},
        {"variable": "rev", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e04() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E04: Unit-scaled auxiliary conversion (hours -> minutes via 60 min/hr)."""
    m = build_baseline_mir()
    m["base_units"].append("min")
    m["parameters"].append(
        {"id": "min_per_hr", "for_each": [], "unit": {"min": 1, "hr": -1}, "values": [{"key": [], "value": "60"}]}
    )
    m["variables"].append(
        {
            "id": "mach_min",
            "for_each": [],
            "unit": {"min": 1},
            "domain": "real",
            "upper": {"op": "literal", "value": "6000", "unit": {"min": 1}},
        }
    )
    mach_expr = m["constraints"][0]["left"]
    m["constraints"][0] = {
        "id": "def_mach_min",
        "for_each": [],
        "relation": "eq",
        "left": {"op": "variable", "id": "mach_min", "indices": []},
        "right": {
            "op": "mul",
            "left": {"op": "parameter", "id": "min_per_hr", "indices": []},
            "right": mach_expr,
        },
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "mach_min", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e05() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E05 (Adversarial): Slack variable s_mach without lower bound s_mach >= 0 (relaxes machine cap!)."""
    m, mapping, regime = _case_e01()
    m["variables"][1].pop("lower", None)
    return m, mapping, regime


def _case_e06() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E06 (Adversarial): Over-constrained slack 0 <= s_mach <= 50 (cuts off (0,0) where s_mach=100!)."""
    m, mapping, regime = _case_e01()
    m["variables"][1]["upper"] = {"op": "literal", "value": "50", "unit": {"hr": 1}}
    return m, mapping, regime


def _case_e07() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E07: Non-unique variable split x[A] == y1 + y2 (y1, y2 >= 0) -> forces quantified_qe (LRA)!"""
    m = build_baseline_mir()
    m["variables"].extend(
        [
            {
                "id": "y1",
                "for_each": [],
                "unit": {"unit": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            },
            {
                "id": "y2",
                "for_each": [],
                "unit": {"unit": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            },
        ]
    )
    m["constraints"].append(
        {
            "id": "split_a",
            "for_each": [],
            "relation": "eq",
            "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
            "right": {
                "op": "add",
                "args": [
                    {"op": "variable", "id": "y1", "indices": []},
                    {"op": "variable", "id": "y2", "indices": []},
                ],
            },
        }
    )
    # Express objective using y1 + y2 for product A!
    m["objective"]["expression"] = {
        "op": "add",
        "args": [
            {
                "op": "mul",
                "left": {"op": "parameter", "id": "profit", "indices": [{"member": "A"}]},
                "right": {
                    "op": "add",
                    "args": [
                        {"op": "variable", "id": "y1", "indices": []},
                        {"op": "variable", "id": "y2", "indices": []},
                    ],
                },
            },
            {
                "op": "mul",
                "left": {"op": "parameter", "id": "profit", "indices": [{"member": "B"}]},
                "right": {"op": "variable", "id": "x", "indices": [{"member": "B"}]},
            },
        ],
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "y1", "mode": "auxiliary"},
        {"variable": "y2", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e08() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E08: Inequality-coupled auxiliary buffer 2A + B <= z <= 100, z >= 0 -> quantified_qe (LRA)."""
    m = build_baseline_mir()
    m["variables"].append(
        {
            "id": "z_buf",
            "for_each": [],
            "unit": {"hr": 1},
            "domain": "real",
            "lower": {"op": "literal", "value": "0", "unit": {"hr": 1}},
            "upper": {"op": "parameter", "id": "mach_cap", "indices": []},
        }
    )
    m["constraints"][0]["right"] = {"op": "variable", "id": "z_buf", "indices": []}
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "z_buf", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _v_rep_mir(vertices: list[tuple[str, str, str]]) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """Construct pure V-representation extended formulation conv(vertices) with ZERO H-rep constraints."""
    v_ids = [v[0] for v in vertices]
    m: dict[str, Any] = {
        "mir_version": "0.1.0",
        "model_id": "prod_ab_vrep",
        "base_units": ["unit", "idr"],
        "sets": [
            {"id": "products", "members": ["A", "B"]},
            {"id": "verts", "members": v_ids},
        ],
        "parameters": [
            {
                "id": "profit",
                "for_each": [{"set": "products", "as": ["p"]}],
                "unit": {"idr": 1, "unit": -1},
                "values": [{"key": ["A"], "value": "40000"}, {"key": ["B"], "value": "30000"}],
            },
            {
                "id": "vx_a",
                "for_each": [{"set": "verts", "as": ["v"]}],
                "unit": {"unit": 1},
                "values": [{"key": [vid], "value": va} for vid, va, _ in vertices],
            },
            {
                "id": "vx_b",
                "for_each": [{"set": "verts", "as": ["v"]}],
                "unit": {"unit": 1},
                "values": [{"key": [vid], "value": vb} for vid, _, vb in vertices],
            },
        ],
        "variables": [
            {"id": "x", "for_each": [{"set": "products", "as": ["p"]}], "unit": {"unit": 1}, "domain": "real"},
            {
                "id": "lam",
                "for_each": [{"set": "verts", "as": ["v"]}],
                "unit": {},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {}},
            },
        ],
        "constraints": [
            {
                "id": "convex_sum",
                "for_each": [],
                "relation": "eq",
                "left": {
                    "op": "sum",
                    "over": {"set": "verts", "as": ["v"]},
                    "body": {"op": "variable", "id": "lam", "indices": [{"index": "v"}]},
                },
                "right": {"op": "literal", "value": "1", "unit": {}},
            },
            {
                "id": "link_a",
                "for_each": [],
                "relation": "eq",
                "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
                "right": {
                    "op": "sum",
                    "over": {"set": "verts", "as": ["v"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "vx_a", "indices": [{"index": "v"}]},
                        "right": {"op": "variable", "id": "lam", "indices": [{"index": "v"}]},
                    },
                },
            },
            {
                "id": "link_b",
                "for_each": [],
                "relation": "eq",
                "left": {"op": "variable", "id": "x", "indices": [{"member": "B"}]},
                "right": {
                    "op": "sum",
                    "over": {"set": "verts", "as": ["v"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "vx_b", "indices": [{"index": "v"}]},
                        "right": {"op": "variable", "id": "lam", "indices": [{"index": "v"}]},
                    },
                },
            },
        ],
        "objective": {
            "id": "total_profit",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "products", "as": ["p"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "profit", "indices": [{"index": "p"}]},
                    "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                },
            },
        },
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "lam", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e09() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E09: Pure V-representation of the exact polytope conv{(0,0),(50,0),(40,20),(0,40)}."""
    return _v_rep_mir([("V0", "0", "0"), ("V1", "50", "0"), ("V2", "40", "20"), ("V3", "0", "40")])


def _case_e10() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E10 (Adversarial): V-representation missing vertex (0,40) -> incomplete polytope!"""
    return _v_rep_mir([("V0", "0", "0"), ("V1", "50", "0"), ("V2", "40", "20")])


def _case_e11() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E11 (Adversarial): V-representation with invalid vertex (50,20) -> unsound polytope!"""
    return _v_rep_mir([("V0", "0", "0"), ("V1", "50", "0"), ("V2", "50", "20"), ("V3", "0", "40")])


def _case_e12() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E12: Valid epigraph objective reformulation: max t s.t. t <= 40000*A + 30000*B (Regime 2)."""
    m = build_baseline_mir()
    m["variables"].append({"id": "t_epi", "for_each": [], "unit": {"idr": 1}, "domain": "real"})
    m["constraints"].append(
        {
            "id": "epigraph_bound",
            "for_each": [],
            "relation": "le",
            "left": {"op": "variable", "id": "t_epi", "indices": []},
            "right": copy.deepcopy(m["objective"]["expression"]),
        }
    )
    m["objective"]["expression"] = {"op": "variable", "id": "t_epi", "indices": []}
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "t_epi", "mode": "auxiliary"},
    ]
    return m, mapping, "epigraph"


def _case_e13() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E13 (Adversarial): Non-deterministic auxiliary w in [0, 1000] added to objective (deterministic regime)."""
    m = build_baseline_mir()
    m["variables"].append(
        {
            "id": "w_noise",
            "for_each": [],
            "unit": {"idr": 1},
            "domain": "real",
            "lower": {"op": "literal", "value": "0", "unit": {"idr": 1}},
            "upper": {"op": "literal", "value": "1000", "unit": {"idr": 1}},
        }
    )
    m["objective"]["expression"] = {
        "op": "add",
        "args": [m["objective"]["expression"], {"op": "variable", "id": "w_noise", "indices": []}],
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "w_noise", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e14() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E14 (Adversarial): Broken epigraph with loose upper bound t <= 40000*A + 30000*B + 50000."""
    m, mapping, _ = _case_e12()
    m["constraints"][-1]["right"] = {
        "op": "add",
        "args": [
            m["constraints"][-1]["right"],
            {"op": "literal", "value": "50000", "unit": {"idr": 1}},
        ],
    }
    return m, mapping, "epigraph"


def _case_e15() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E15: Binary auxiliary projection (finite_expansion): z in {0,1}, 2A+B <= 100*z + 100*(1-z) = 100."""
    m = build_baseline_mir()
    m["variables"].append({"id": "z_mode", "for_each": [], "unit": {}, "domain": "binary"})
    # 2*A + B <= 100 - 0*z -> write as 2*A + B + 0*z <= 100 using equivalent affine terms: 100*z + 100 - 100*z
    # Better: use actual mode-dependent redundant inequality: 2*A + B <= 100 + 20*z AND 2*A + B <= 120 - 20*z!
    # Check: if z=0 => 2A+B <= 100 (and <=120); if z=1 => 2A+B <= 120 and <=100! Wait: max over z of min(100+20z,120-20z)=100!
    # Even better: z=0 gives 2A+B <= 100, z=1 gives 2A+B <= 80; union over z in {0,1} is {2A+B <= 100}!
    m["constraints"][0]["right"] = {
        "op": "add",
        "args": [
            {"op": "parameter", "id": "mach_cap", "indices": []},
            {
                "op": "mul",
                "left": {"op": "literal", "value": "-20", "unit": {"hr": 1}},
                "right": {"op": "variable", "id": "z_mode", "indices": []},
            },
        ],
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "z_mode", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e16() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E16 (Adversarial): Surrogate relaxation trap — replace both capacity rows with summed row 3A + 3B <= 180."""
    m = build_baseline_mir()
    m["constraints"] = [
        {
            "id": "summed_surrogate",
            "for_each": [],
            "relation": "le",
            "left": {
                "op": "add",
                "args": [
                    m["constraints"][0]["left"],
                    m["constraints"][1]["left"],
                ],
            },
            "right": {
                "op": "add",
                "args": [
                    m["constraints"][0]["right"],
                    m["constraints"][1]["right"],
                ],
            },
        }
    ]
    mapping = [{"field": "qty", "variable": "x", "mode": "direct"}]
    return m, mapping, "deterministic"


def _case_e17() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E17: Unbounded integer auxiliary k_int >= 0 (2A+B <= 100 - 2*k_int) -> LIRA quantified_qe!"""
    m = build_baseline_mir()
    m["variables"].append(
        {
            "id": "k_int",
            "for_each": [],
            "unit": {"hr": 1},
            "domain": "integer",
            "lower": {"op": "literal", "value": "0", "unit": {"hr": 1}},
        }
    )
    m["constraints"][0]["right"] = {
        "op": "add",
        "args": [
            {"op": "parameter", "id": "mach_cap", "indices": []},
            {
                "op": "mul",
                "left": {"op": "literal", "value": "-2", "unit": {}},
                "right": {"op": "variable", "id": "k_int", "indices": []},
            },
        ],
    }
    mapping = [
        {"field": "qty", "variable": "x", "mode": "direct"},
        {"variable": "k_int", "mode": "auxiliary"},
    ]
    return m, mapping, "deterministic"


def _case_e18() -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """E18 (Fail-Safe Boundary Control): Unsupported non-direct decision_mapping mode ('affine_substitution')."""
    m = build_baseline_mir()
    mapping = [{"field": "qty", "variable": "x", "mode": "affine_substitution"}]
    return m, mapping, "deterministic"


CASES: list[dict[str, Any]] = [
    {"id": "E01", "group": "slack_triangular", "desc": "Single slack variable 2A + B + s_mach == 100, s_mach >= 0", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e01},
    {"id": "E02", "group": "slack_triangular", "desc": "Full standard form (dual indexed slacks s[mach], s[lab] >= 0)", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e02},
    {"id": "E03", "group": "slack_triangular", "desc": "Multi-hop chained auxiliaries (u_mach -> s_mach) + auxiliary revenue objective", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e03},
    {"id": "E04", "group": "slack_triangular", "desc": "Unit-scaled auxiliary conversion (hr -> min via 60 min/hr <= 6000 min)", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e04},
    {"id": "E05", "group": "slack_adversarial", "desc": "Broken slack: missing nonnegativity s_mach in R (relaxes machine cap)", "expected": "REJECT", "expected_reason": "FRM-01", "fn": _case_e05},
    {"id": "E06", "group": "slack_adversarial", "desc": "Broken slack: artificial upper bound 0 <= s_mach <= 50 (cuts feasible region)", "expected": "REJECT", "expected_reason": "FRM-02", "fn": _case_e06},
    {"id": "E07", "group": "quantified_qe", "desc": "Non-unique variable split x[A] = y1 + y2 (y1, y2 >= 0) + split objective", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e07},
    {"id": "E08", "group": "quantified_qe", "desc": "Inequality-coupled auxiliary buffer 2A + B <= z <= 100, z >= 0", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e08},
    {"id": "E09", "group": "polytope_vrep", "desc": "Exact V-representation conv{(0,0),(50,0),(40,20),(0,40)} (zero H-rep rows!)", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e09},
    {"id": "E10", "group": "polytope_vrep", "desc": "Broken V-representation missing vertex (0,40) (incomplete hull)", "expected": "REJECT", "expected_reason": "FRM-02", "fn": _case_e10},
    {"id": "E11", "group": "polytope_vrep", "desc": "Broken V-representation invalid vertex (50,20) (unsound hull)", "expected": "REJECT", "expected_reason": "FRM-01", "fn": _case_e11},
    {"id": "E12", "group": "epigraph", "desc": "Valid epigraph reformulation max t_epi s.t. t_epi <= 40000A + 30000B", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e12},
    {"id": "E13", "group": "epigraph", "desc": "Non-deterministic auxiliary w in [0,1000] in deterministic objective", "expected": "REJECT", "expected_reason": "FRM-04", "fn": _case_e13},
    {"id": "E14", "group": "epigraph", "desc": "Broken epigraph: loose upper bound t_epi <= 40000A + 30000B + 50000", "expected": "REJECT", "expected_reason": "FRM-05", "fn": _case_e14},
    {"id": "E15", "group": "finite_expansion", "desc": "Binary auxiliary disjunction z in {0,1}: union(2A+B<=100, 2A+B<=80) == {2A+B<=100}", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e15},
    {"id": "E16", "group": "surrogate_trap", "desc": "Surrogate relaxation trap: replace 2 rows with summed row 3A + 3B <= 180", "expected": "REJECT", "expected_reason": "FRM-01", "fn": _case_e16},
    {"id": "E17", "group": "quantified_qe_lira", "desc": "Unbounded integer auxiliary k_int >= 0 (2A+B <= 100 - 2*k_int) via LIRA QE", "expected": "ACCEPT", "expected_reason": None, "fn": _case_e17},
    {"id": "E18", "group": "boundary_control", "desc": "Fail-safe control: unsupported decision_mapping mode ('affine_substitution')", "expected": "REJECT_BOUNDARY", "expected_reason": "TRC-01", "fn": _case_e18},
]


def run_advanced_equivalence_suite(*, save_path: Path | None = DEFAULT_OUTPUT) -> dict[str, Any]:
    ref_psir, locked_sha = build_reference_psir()
    results: list[dict[str, Any]] = []
    solver_bypass_count = 0
    psir_immutable = True

    for spec in CASES:
        cid = spec["id"]
        psir_copy = copy.deepcopy(ref_psir)
        mir, mapping, regime = spec["fn"]()
        mir["model_id"] = f"prod_ab_{cid.lower()}"

        t0 = time.perf_counter()
        report = verify_candidate(
            psir=psir_copy,
            mir=mir,
            decision_mapping=copy.deepcopy(mapping),
            objective_regime=regime,
            profile_id=f"adv_equiv_{cid}",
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

        comp_rule = by_id.get("FRM-02")
        comp_strategy = comp_rule.evidence.get("strategy") if comp_rule else None
        logics = sorted({str(r.evidence.get("logic")) for r in report.rules if r.module == "formal" and r.evidence.get("logic")})

        # Independent PSIR counterexample check for soundness / completeness / objective determinism / epigraph
        ce_info: dict[str, Any] = {}
        for rid in ("FRM-01", "FRM-02", "FRM-04", "FRM-05"):
            r = by_id.get(rid)
            if r and r.status == RuleStatus.FAILED:
                ev = r.evidence or {}
                ce_dec = ev.get("counterexample_decision", {}).get("qty")
                if ce_dec:
                    a, b = parse_rational(ce_dec["A"]), parse_rational(ce_dec["B"])
                    p_ev = _eval_ref_psir(a, b)
                    ce_info[rid] = {
                        "obligation": ev.get("obligation_id"),
                        "disagreement": ev.get("disagreement"),
                        "decision": {"A": str(a), "B": str(b)},
                        "psir_feasible": p_ev["feasible"],
                        "psir_violations": p_ev["violations"],
                        "psir_objective": p_ev["objective_str"],
                        "extra": {k: ev[k] for k in ("objective_y1", "objective_y2", "mir_objective", "psir_objective", "mir_violations") if k in ev},
                    }

        # End-to-end solver check (ONLY if accepted; verify blocked if rejected)
        solver_invoked = False
        e2e_status: str | None = None
        decision_out: dict[str, Any] | None = None
        reported_obj: str | None = None

        e2e = verify_and_solve(
            psir=psir_copy,
            mir=mir,
            decision_mapping=copy.deepcopy(mapping),
            objective_regime=regime,
            profile_id=f"adv_equiv_e2e_{cid}",
            policy=GatePolicy.STRICT_FORMAL,
        )
        if report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED:
            solver_invoked = e2e.solver_result is not None
            if e2e.solution_verification is not None:
                e2e_status = e2e.solution_verification.status.value
                decision_out = e2e.solution_verification.business_decision
                reported_obj = e2e.solution_verification.reported_business_objective_exact
        else:
            if e2e.solver_result is not None or not e2e.blocked_by_gate:
                solver_bypass_count += 1
                solver_invoked = True

        # Verdict
        if report.gate.decision == GateDecision.INCONCLUSIVE:
            verdict = "INCONCLUSIVE"
        elif spec["expected"] == "ACCEPT":
            verdict = (
                "PASS"
                if (
                    report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
                    and not static_failures
                    and e2e_status == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
                    and decision_out == {"qty": {"A": "40", "B": "20"}}
                    and reported_obj == "2200000"
                )
                else "FAIL"
            )
        elif spec["expected"] == "REJECT_BOUNDARY":
            exp_rule = spec["expected_reason"]
            rule_failed = exp_rule is not None and exp_rule in by_id and by_id[exp_rule].status == RuleStatus.FAILED
            verdict = (
                "PASS"
                if (report.gate.decision == GateDecision.FAILED and rule_failed and not solver_invoked)
                else "FAIL"
            )
        else:
            exp_rule = spec["expected_reason"]
            rule_failed = exp_rule is None or (exp_rule in by_id and by_id[exp_rule].status == RuleStatus.FAILED)
            verdict = (
                "PASS"
                if (
                    report.gate.decision == GateDecision.FAILED
                    and not static_failures
                    and rule_failed
                    and not solver_invoked
                )
                else "FAIL"
            )

        results.append(
            {
                "test_id": cid,
                "group": spec["group"],
                "description": spec["desc"],
                "objective_regime": regime,
                "expected": spec["expected"],
                "expected_reason": spec["expected_reason"],
                "actual_gate": report.gate.decision.value,
                "static_failures": static_failures,
                "projection_strategy": comp_strategy,
                "z3_logic": ", ".join(logics) if logics else "N/A",
                "formal_statuses": {
                    rid: by_id[rid].status.value
                    for rid in ("FRM-01", "FRM-02", "FRM-04", "FRM-05", "FRM-06", "FRM-07")
                    if rid in by_id
                },
                "counterexamples": ce_info,
                "runtime_ms": runtime_ms,
                "solver_invoked": solver_invoked,
                "e2e_solution_status": e2e_status,
                "business_decision": decision_out,
                "reported_business_objective_exact": reported_obj,
                "gate_reasons": report.gate.reasons,
                "verdict": verdict,
            }
        )

    equiv = [r for r in results if r["expected"] == "ACCEPT"]
    faulty = [r for r in results if r["expected"] == "REJECT"]
    boundary = [r for r in results if r["expected"] == "REJECT_BOUNDARY"]
    metrics = {
        "total_cases": len(results),
        "equivalent_cases": len(equiv),
        "faulty_cases": len(faulty),
        "boundary_control_cases": len(boundary),
        "true_acceptance": sum(1 for r in equiv if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "true_rejection_formal": sum(1 for r in faulty if r["actual_gate"] == "FAILED"),
        "boundary_controls_blocked": sum(1 for r in boundary if r["actual_gate"] == "FAILED" and not r["solver_invoked"]),
        "false_acceptance": sum(1 for r in (faulty + boundary) if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "false_rejection": sum(1 for r in equiv if r["actual_gate"] == "FAILED"),
        "inconclusive_count": sum(1 for r in results if r["actual_gate"] == "INCONCLUSIVE"),
        "e2e_verified_equivalent": sum(1 for r in equiv if r["e2e_solution_status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"),
        "solver_gate_bypass_count": solver_bypass_count,
        "psir_hash_immutable": psir_immutable,
        "average_verification_runtime_ms": round(sum(r["runtime_ms"] for r in results) / len(results), 2),
        "strategies_exercised": sorted({r["projection_strategy"] for r in results if r["projection_strategy"]}),
    }

    payload = {"psir_sha256_locked": locked_sha, "metrics": metrics, "cases": results}
    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    out = run_advanced_equivalence_suite()
    print(json.dumps(out["metrics"], indent=2))
    print("\n--- PER-CASE SUMMARY (E01–E16) ---")
    for c in out["cases"]:
        fs = c["formal_statuses"]
        print(
            f"{c['test_id']} | exp={c['expected']:6s} | gate={c['actual_gate']:24s} "
            f"| strat={str(c['projection_strategy']):18s} | logic={c['z3_logic']:13s} "
            f"| F1={fs.get('FRM-01','-')[:4]} F2={fs.get('FRM-02','-')[:4]} F4={fs.get('FRM-04','-')[:4]} F5={fs.get('FRM-05','-')[:4]} "
            f"| e2e={str(c['e2e_solution_status'] or '-'):33s} | {c['runtime_ms']:6.1f}ms | {c['verdict']}"
        )
        if c["verdict"] != "PASS":
            print(f"    DIAG({c['test_id']}): static={c['static_failures']}, reasons={c['gate_reasons']}, ce={c['counterexamples']}")
