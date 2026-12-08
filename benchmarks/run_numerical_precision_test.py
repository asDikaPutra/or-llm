"""Tahap 7 — Numerical Precision, Conditioning & Tolerance Benchmark Suite (N01–N14).

Audits the exact boundary between:
  (1) Exact rational arithmetic (MIR Fraction + PSIR oracle + Z3 QF_LRA/QF_LIRA)
  (2) IEEE-754 double-precision compilation & HiGHS solver + Solution Verifier tolerances

Cases:
  N01: Repeating non-terminating binary fractions (1/3, 1/7, 2/11) — quantization audit + exact snap (130/11)
  N02: Sub-tolerance 1e-9 RHS mutation — Z3 catches what float tolerances miss (FRM-01 FAILED)
  N03: Sub-tolerance 1e-10 profit mutation — Z3 catches preference & value drift (FRM-05/06 FAILED)
  N04: Prime-denominator scaling (1/7, 1/13, 3/13 under preference_only) — authoritative PSIR 2200000
  N05: 10-order dynamic range (1e-5 to 1e5 coeffs, xA=1e9, xB=9/10, exact Obj=1090000)
  N06: Near-parallel ill-conditioned 2x2 LP (kappa ~ 4e5, exact vertex (50, 50), Obj=400001/2000)
  N07: Large integer objective (1e12 scale, xA=1000000, exact Obj=1000003000000)
  N08: Micro-scale LP (1e-5 optimal coords: A=1/25000, B=1/50000, exact Obj=11/50000)
  N09: Equivalent oversized Big-M (M=1e8) MILP with tight upper bound — verified optimal (Obj=800)
  N10: Classic Big-M integrality trickling exploit (y=5e-8, M=1e9, x=50) — Solution Verifier REJECTS!
  N11: Tolerance threshold fault-injection (primal_tol, integrality_tol, objective_tol) — all REJECTED!
  N12: Non-finite (NaN / Inf) solver output fault-injection — safely REJECTED without crash!
  N13: Prime denominator > 10^9 (1000000007*x <= 1) — tests quantization & rational-snap boundary
  N14: Exact Z3 Optimize() differential cross-check against HiGHS on N01, N05, N06, N08

Usage:
    PYTHONPATH=. python3 benchmarks/run_numerical_precision_test.py
"""

from __future__ import annotations

import copy
from fractions import Fraction
import json
import math
from pathlib import Path
from typing import Any

import z3

from mmve.llm.extractor import confirm_psir
from mmve.psir.loader import validate_psir
from mmve.solver.compiler import compile_mir
from mmve.solver.pipeline import verify_and_solve
from mmve.solver.schemas import (
    SolutionTolerances,
    SolutionVerificationStatus,
    SolverOptions,
    SolverResult,
    SolverStatus,
)
from mmve.solver.verifier import verify_solution
from mmve.types import GatePolicy, RuleStatus, format_rational, sha256_canonical_json


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "numerical_precision_results.json"


# ---------------------------------------------------------------------------
# Helpers for MIR 0.1.0 & Declarative PSIR 0.1.0
# ---------------------------------------------------------------------------


def _m_lit(val: str, unit: dict[str, int]) -> dict[str, Any]:
    return {"op": "literal", "value": val, "unit": unit}


def _m_var(vid: str, idx: str) -> dict[str, Any]:
    return {"op": "variable", "id": vid, "indices": [{"member": idx}]}


def _m_var_idx(vid: str, var_name: str) -> dict[str, Any]:
    return {"op": "variable", "id": vid, "indices": [{"index": var_name}]}


def _m_param_idx(pid: str, var_name: str) -> dict[str, Any]:
    return {"op": "parameter", "id": pid, "indices": [{"index": var_name}]}


def _m_mul(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": "mul", "left": left, "right": right}


def _m_add(*args: dict[str, Any]) -> dict[str, Any]:
    return {"op": "add", "args": list(args)}


def _p_dec(field: str, key: str) -> dict[str, Any]:
    return {"op": "decision", "field": field, "keys": [key]}


def _p_dec_v(field: str, var_name: str) -> dict[str, Any]:
    return {"op": "decision", "field": field, "keys": [{"var": var_name}]}


def _p_const(val: str) -> dict[str, Any]:
    return {"op": "const", "value": val}


def _p_add(*args: dict[str, Any]) -> dict[str, Any]:
    return {"op": "add", "args": list(args)}


def _p_mul(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": "mul", "left": left, "right": right}


def _make_psir(
    *,
    problem_id: str,
    desc: str,
    products: list[str],
    value_type: str,
    direction: str,
    profit: dict[str, str],
    extra_requirements: list[dict[str, Any]],
    require_reported_value: bool = True,
    extra_data: dict[str, Any] | None = None,
    extra_decision_space: list[dict[str, Any]] | None = None,
    objective_expr: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {"products": products, "profit": profit}
    if extra_data:
        data.update(extra_data)

    decision_space = [
        {
            "id": "qty",
            "shape": "total_map",
            "value_type": value_type,
            "unit": "unit",
            "axes": ["/data/products"],
        }
    ] + (extra_decision_space or [])

    reqs: list[dict[str, Any]] = []
    if value_type == "integer":
        reqs.append(
            {
                "id": "R-INT",
                "rule": "integrality",
                "statement": "qty[p] must be integer.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {"op": "is_int", "arg": _p_dec_v("qty", "p")},
                },
            }
        )
    reqs.append(
        {
            "id": "R-NONNEG",
            "rule": "nonneg",
            "statement": "qty[p] >= 0.",
            "source_ids": ["stage7_spec"],
            "predicate": {
                "op": "forall",
                "for_each": [{"var": "p", "in": "/data/products"}],
                "body": {"op": "ge", "left": _p_dec_v("qty", "p"), "right": _p_const("0")},
            },
        }
    )
    reqs.extend(extra_requirements)

    obj_expr = objective_expr or {
        "op": "sum",
        "for_each": [{"var": "p", "in": "/data/products"}],
        "body": _p_mul(
            {"op": "data", "pointer": "/data/profit", "keys": [{"var": "p"}]},
            _p_dec_v("qty", "p"),
        ),
    }

    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": problem_id,
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": f"{problem_id}_v1",
            "mode": "fixed_instance",
            "description": desc,
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "stage7_spec", "kind": "benchmark", "document": "tahap7_numerical_precision"}],
        "assumptions": [
            {
                "id": "A-1",
                "statement": "Deterministic fixed-instance Stage 7 numerical benchmark.",
                "status": "confirmed",
                "source_ids": ["stage7_spec"],
            }
        ],
        "open_questions": [],
        "data": data,
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "stage7_spec", "transformation": "direct"}
            for k in data
        ],
        "decision_space": decision_space,
        "observations": [],
        "requirements": reqs,
        "objective": {
            "id": "OBJ-MAIN",
            "direction": direction,
            "unit": "IDR",
            "require_reported_value": require_reported_value,
            "statement": f"{direction} total value.",
            "source_ids": ["stage7_spec"],
            "expression": obj_expr,
        },
    }
    confirmed, _ = confirm_psir(draft, authority="tahap7_benchmark_lock")
    val = validate_psir(confirmed)
    assert val.pre01_status == RuleStatus.PASSED, f"{problem_id} PRE-01: {val.issues}"
    assert val.pre02_status == RuleStatus.PASSED, f"{problem_id} PRE-02: {val.issues}"
    assert val.pre03_status == RuleStatus.PASSED, f"{problem_id} PRE-03: {val.issues}"
    return confirmed


def _make_mir(
    *,
    model_id: str,
    products: list[str],
    domain: str,
    sense: str,
    profit: dict[str, str],
    constraints: list[dict[str, Any]],
    upper: str | None = None,
    extra_sets: list[dict[str, Any]] | None = None,
    extra_vars: list[dict[str, Any]] | None = None,
    objective_expr: dict[str, Any] | None = None,
) -> dict[str, Any]:
    x_var: dict[str, Any] = {
        "id": "x",
        "for_each": [{"set": "P", "as": ["p"]}],
        "unit": {"unit": 1},
        "domain": domain,
        "lower": _m_lit("0", {"unit": 1}),
    }
    if upper is not None:
        x_var["upper"] = _m_lit(upper, {"unit": 1})

    obj = objective_expr or {
        "op": "sum",
        "over": {"set": "P", "as": ["p"]},
        "body": _m_mul(_m_param_idx("profit", "p"), _m_var_idx("x", "p")),
    }
    return {
        "mir_version": "0.1.0",
        "model_id": model_id,
        "base_units": ["unit", "IDR"],
        "sets": [{"id": "P", "members": products}] + (extra_sets or []),
        "parameters": [
            {
                "id": "profit",
                "for_each": [{"set": "P", "as": ["p"]}],
                "unit": {"IDR": 1, "unit": -1},
                "values": [{"key": [k], "value": v} for k, v in profit.items()],
            }
        ],
        "variables": [x_var] + (extra_vars or []),
        "constraints": constraints,
        "objective": {
            "id": "obj_main",
            "sense": sense,
            "expression": obj,
        },
    }


def _direct_map(extra: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    return [{"field": "qty", "variable": "x", "mode": "direct"}] + (extra or [])


def _std_prod_psir(problem_id: str, *, require_reported_value: bool = True) -> dict[str, Any]:
    return _make_psir(
        problem_id=problem_id,
        desc="Standard 2-product LP (optimal A=40, B=20, Obj=2200000).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "40000", "B": "30000"},
        require_reported_value=require_reported_value,
        extra_requirements=[
            {
                "id": "R-MACH",
                "rule": "machine_cap",
                "statement": "2*A + B <= 100.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_mul(_p_const("2"), _p_dec("qty", "A")), _p_dec("qty", "B")),
                    "right": _p_const("100"),
                },
            },
            {
                "id": "R-LAB",
                "rule": "labor_cap",
                "statement": "A + 2*B <= 80.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_mul(_p_const("2"), _p_dec("qty", "B"))),
                    "right": _p_const("80"),
                },
            },
        ],
    )


def _std_prod_mir(
    model_id: str,
    *,
    mach_rhs: str = "100",
    profit: dict[str, str] | None = None,
) -> dict[str, Any]:
    return _make_mir(
        model_id=model_id,
        products=["A", "B"],
        domain="real",
        sense="max",
        profit=profit or {"A": "40000", "B": "30000"},
        constraints=[
            {
                "id": "c_mach",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_mul(_m_lit("2", {}), _m_var("x", "A")), _m_var("x", "B")),
                "right": _m_lit(mach_rhs, {"unit": 1}),
            },
            {
                "id": "c_lab",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_var("x", "A"), _m_mul(_m_lit("2", {}), _m_var("x", "B"))),
                "right": _m_lit("80", {"unit": 1}),
            },
        ],
    )


def _bigm_milp_spec(
    problem_id: str,
    model_id: str,
    *,
    big_m: str,
    max_x: str = "100",
    fixed_cost: str = "200",
    unit_profit: str = "10",
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    psir = _make_psir(
        problem_id=problem_id,
        desc=f"Fixed-charge production MILP (x <= {max_x}, y=0 => x=0, max {unit_profit}*x - {fixed_cost}*y).",
        products=["A"],
        value_type="real",
        direction="max",
        profit={"A": unit_profit},
        extra_data={"lines": ["L1"]},
        extra_decision_space=[
            {
                "id": "open",
                "shape": "total_map",
                "value_type": "binary",
                "unit": "1",
                "axes": ["/data/lines"],
            }
        ],
        extra_requirements=[
            {
                "id": "R-BIN",
                "rule": "open_binary",
                "statement": "open[L1] in {0, 1}.",
                "source_ids": ["stage7_spec"],
                "predicate": {"op": "is_binary", "arg": _p_dec("open", "L1")},
            },
            {
                "id": "R-CAP",
                "rule": "max_cap",
                "statement": f"qty[A] <= {max_x}.",
                "source_ids": ["stage7_spec"],
                "predicate": {"op": "le", "left": _p_dec("qty", "A"), "right": _p_const(max_x)},
            },
            {
                "id": "R-LINK",
                "rule": "activation",
                "statement": "open[L1] == 0 => qty[A] == 0.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "implies",
                    "if": {"op": "eq", "left": _p_dec("open", "L1"), "right": _p_const("0")},
                    "then": {"op": "eq", "left": _p_dec("qty", "A"), "right": _p_const("0")},
                },
            },
        ],
        objective_expr=_p_add(
            _p_mul(_p_const(unit_profit), _p_dec("qty", "A")),
            _p_mul(_p_const(f"-{fixed_cost}"), _p_dec("open", "L1")),
        ),
    )
    mir = _make_mir(
        model_id=model_id,
        products=["A"],
        domain="real",
        sense="max",
        profit={"A": unit_profit},
        upper=max_x,
        extra_sets=[{"id": "L", "members": ["L1"]}],
        extra_vars=[
            {
                "id": "y",
                "for_each": [{"set": "L", "as": ["l"]}],
                "unit": {},
                "domain": "binary",
            }
        ],
        constraints=[
            {
                "id": "c_bigm",
                "for_each": [],
                "relation": "le",
                "left": _m_var("x", "A"),
                "right": _m_mul(_m_lit(big_m, {"unit": 1}), _m_var("y", "L1")),
            }
        ],
        objective_expr=_m_add(
            _m_mul(_m_lit(unit_profit, {"IDR": 1, "unit": -1}), _m_var("x", "A")),
            _m_mul(_m_lit(f"-{fixed_cost}", {"IDR": 1}), _m_var("y", "L1")),
        ),
    )
    mapping = _direct_map([{"field": "open", "variable": "y", "mode": "direct"}])
    return psir, mir, mapping


# ---------------------------------------------------------------------------
# Build N01..N09, N13 (pipeline cases)
# ---------------------------------------------------------------------------


def build_stage7_pipeline_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    # N01: Repeating non-terminating binary fractions (1/3, 1/7, 10/11)
    n01_psir = _make_psir(
        problem_id="n01_repeating_rationals",
        desc="LP with non-terminating binary fractions (1/3, 1/7, 10/11); exact optimum (21/11, 21/11), Obj=130/11.",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "10/3", "B": "20/7"},
        extra_requirements=[
            {
                "id": "R-C1",
                "rule": "c1",
                "statement": "(1/3)*A + (1/7)*B <= 10/11.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_mul(_p_const("1/3"), _p_dec("qty", "A")), _p_mul(_p_const("1/7"), _p_dec("qty", "B"))),
                    "right": _p_const("10/11"),
                },
            },
            {
                "id": "R-C2",
                "rule": "c2",
                "statement": "(1/7)*A + (1/3)*B <= 10/11.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_mul(_p_const("1/7"), _p_dec("qty", "A")), _p_mul(_p_const("1/3"), _p_dec("qty", "B"))),
                    "right": _p_const("10/11"),
                },
            },
        ],
    )
    n01_mir = _make_mir(
        model_id="m_n01",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "10/3", "B": "20/7"},
        constraints=[
            {
                "id": "c1",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_mul(_m_lit("1/3", {}), _m_var("x", "A")), _m_mul(_m_lit("1/7", {}), _m_var("x", "B"))),
                "right": _m_lit("10/11", {"unit": 1}),
            },
            {
                "id": "c2",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_mul(_m_lit("1/7", {}), _m_var("x", "A")), _m_mul(_m_lit("1/3", {}), _m_var("x", "B"))),
                "right": _m_lit("10/11", {"unit": 1}),
            },
        ],
    )
    cases.append(
        {
            "id": "N01",
            "category": "repeating_binary_rationals",
            "description": "Repeating binary fractions (1/3, 1/7, 10/11): quantization audit + exact rational snap (130/11)",
            "psir": n01_psir,
            "mir": n01_mir,
            "mapping": _direct_map(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": True,
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "130/11",
            "expect_exact_rational_feasible": True,
            "z3_crosscheck": True,
        }
    )

    # N02: Sub-tolerance 1e-9 RHS mutation (100 -> 100 + 1e-9) — Z3 catches!
    cases.append(
        {
            "id": "N02",
            "category": "sub_tolerance_rhs_drift",
            "description": "Adversarial: 1e-9 RHS drift (100 -> 100 + 10^-9) below float tol -> Z3 FRM-01 catches!",
            "psir": _std_prod_psir("n02_psir"),
            "mir": _std_prod_mir("m_n02", mach_rhs="100000000001/1000000000"),
            "mapping": _direct_map(),
            "expected_gate": "FAILED",
            "expected_failed_rules": ["FRM-01"],
        }
    )

    # N03: Sub-tolerance 1e-10 profit drift — Z3 FRM-05 & FRM-06 catch!
    cases.append(
        {
            "id": "N03",
            "category": "sub_tolerance_objective_drift",
            "description": "Adversarial: 1e-10 profit drift (40000 -> 40000 + 10^-10) -> Z3 FRM-05 & FRM-06 catch!",
            "psir": _std_prod_psir("n03_psir"),
            "mir": _std_prod_mir("m_n03", profit={"A": "400000000000001/10000000000", "B": "30000"}),
            "mapping": _direct_map(),
            "expected_gate": "FAILED",
            "expected_failed_rules": ["FRM-05", "FRM-06"],
        }
    )

    # N04: Prime-denominator scaling (1/7, 1/13, obj * 3/13 under preference_only)
    n04_mir = _make_mir(
        model_id="m_n04",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "120000/13", "B": "90000/13"},
        constraints=[
            {
                "id": "c_mach_7",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_mul(_m_lit("2/7", {}), _m_var("x", "A")), _m_mul(_m_lit("1/7", {}), _m_var("x", "B"))),
                "right": _m_lit("100/7", {"unit": 1}),
            },
            {
                "id": "c_lab_13",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_mul(_m_lit("1/13", {}), _m_var("x", "A")), _m_mul(_m_lit("2/13", {}), _m_var("x", "B"))),
                "right": _m_lit("80/13", {"unit": 1}),
            },
        ],
    )
    cases.append(
        {
            "id": "N04",
            "category": "prime_denominator_scaling_preference_only",
            "description": "Prime-denominator scaling (1/7, 1/13, obj*3/13 under preference_only) -> reports exact PSIR 2200000",
            "psir": _std_prod_psir("n04_psir", require_reported_value=False),
            "mir": n04_mir,
            "mapping": _direct_map(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": True,
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "2200000",
            "expect_exact_rational_feasible": True,
        }
    )

    # N05: 10-order dynamic range (1e-5 to 1e5 coeffs, xA=1e9, xB=9/10, exact Obj=1090000)
    n05_psir = _make_psir(
        problem_id="n05_dynamic_range_1e10",
        desc="10-order dynamic range LP (1e-5*A + 1e5*B <= 1e5, A <= 1e9, B <= 1, max 1e-3*A + 1e5*B).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "1/1000", "B": "100000"},
        extra_requirements=[
            {
                "id": "R-MIX",
                "rule": "mixed_scale",
                "statement": "1e-5*A + 1e5*B <= 1e5.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_mul(_p_const("1/100000"), _p_dec("qty", "A")), _p_mul(_p_const("100000"), _p_dec("qty", "B"))),
                    "right": _p_const("100000"),
                },
            },
            {
                "id": "R-UB-A",
                "rule": "ub_a",
                "statement": "A <= 10^9.",
                "source_ids": ["stage7_spec"],
                "predicate": {"op": "le", "left": _p_dec("qty", "A"), "right": _p_const("1000000000")},
            },
            {
                "id": "R-UB-B",
                "rule": "ub_b",
                "statement": "B <= 1.",
                "source_ids": ["stage7_spec"],
                "predicate": {"op": "le", "left": _p_dec("qty", "B"), "right": _p_const("1")},
            },
        ],
    )
    n05_mir = _make_mir(
        model_id="m_n05",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "1/1000", "B": "100000"},
        constraints=[
            {
                "id": "c_mix",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_mul(_m_lit("1/100000", {}), _m_var("x", "A")), _m_mul(_m_lit("100000", {}), _m_var("x", "B"))),
                "right": _m_lit("100000", {"unit": 1}),
            },
            {
                "id": "c_uba",
                "for_each": [],
                "relation": "le",
                "left": _m_var("x", "A"),
                "right": _m_lit("1000000000", {"unit": 1}),
            },
            {
                "id": "c_ubb",
                "for_each": [],
                "relation": "le",
                "left": _m_var("x", "B"),
                "right": _m_lit("1", {"unit": 1}),
            },
        ],
    )
    cases.append(
        {
            "id": "N05",
            "category": "dynamic_range_10_orders",
            "description": "10-order dynamic range (1e-5..1e5 coeffs, xA=1e9, xB=9/10) -> exact Obj=1090000",
            "psir": n05_psir,
            "mir": n05_mir,
            "mapping": _direct_map(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": True,
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "1090000",
            "expect_exact_rational_feasible": True,
            "z3_crosscheck": True,
        }
    )

    # N06: Near-parallel ill-conditioned 2x2 LP (kappa ~ 4e5, unique vertex (50, 50), Obj = 400001/2000)
    n06_psir = _make_psir(
        problem_id="n06_ill_conditioned_parallel",
        desc="Near-parallel ill-conditioned 2x2 LP (A+B <= 100, A+1.00001*B <= 100.0005, vertex (50,50)).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "2", "B": "200001/100000"},
        extra_requirements=[
            {
                "id": "R-P1",
                "rule": "p1",
                "statement": "A + B <= 100.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_dec("qty", "B")),
                    "right": _p_const("100"),
                },
            },
            {
                "id": "R-P2",
                "rule": "p2",
                "statement": "A + (100001/100000)*B <= 200001/2000.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_mul(_p_const("100001/100000"), _p_dec("qty", "B"))),
                    "right": _p_const("200001/2000"),
                },
            },
        ],
    )
    n06_mir = _make_mir(
        model_id="m_n06",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "2", "B": "200001/100000"},
        constraints=[
            {
                "id": "c_p1",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_var("x", "A"), _m_var("x", "B")),
                "right": _m_lit("100", {"unit": 1}),
            },
            {
                "id": "c_p2",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_var("x", "A"), _m_mul(_m_lit("100001/100000", {}), _m_var("x", "B"))),
                "right": _m_lit("200001/2000", {"unit": 1}),
            },
        ],
    )
    cases.append(
        {
            "id": "N06",
            "category": "ill_conditioned_near_parallel",
            "description": "Ill-conditioned near-parallel 2x2 LP (kappa~4e5, vertex (50,50)) -> exact Obj=400001/2000",
            "psir": n06_psir,
            "mir": n06_mir,
            "mapping": _direct_map(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": True,
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "400001/2000",
            "expect_exact_rational_feasible": True,
            "z3_crosscheck": True,
        }
    )

    # N07: Huge integer objective (10^12 scale, xA=1000000, exact Obj=1000003000000)
    n07_psir = _make_psir(
        problem_id="n07_large_integer_1e12",
        desc="Large integer IP (A+B <= 10^6, max 1000003*A + 999999*B -> Obj=1000003000000).",
        products=["A", "B"],
        value_type="integer",
        direction="max",
        profit={"A": "1000003", "B": "999999"},
        extra_requirements=[
            {
                "id": "R-CAP",
                "rule": "cap",
                "statement": "A + B <= 1000000.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_dec("qty", "B")),
                    "right": _p_const("1000000"),
                },
            }
        ],
    )
    n07_mir = _make_mir(
        model_id="m_n07",
        products=["A", "B"],
        domain="integer",
        sense="max",
        profit={"A": "1000003", "B": "999999"},
        constraints=[
            {
                "id": "c_cap",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_var("x", "A"), _m_var("x", "B")),
                "right": _m_lit("1000000", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "N07",
            "category": "large_integer_1e12",
            "description": "Large integer IP (10^12 objective scale, exact tie-break 1000003 vs 999999) -> Obj=1000003000000",
            "psir": n07_psir,
            "mir": n07_mir,
            "mapping": _direct_map(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": False,
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "1000003000000",
            "expect_exact_rational_feasible": True,
        }
    )

    # N08: Micro-scale LP (A=1/25000, B=1/50000, Obj=11/50000)
    n08_psir = _make_psir(
        problem_id="n08_micro_scale_lp",
        desc="Micro-scale LP (2A+B <= 1/10000, A+2B <= 1/12500, max 4A+3B -> Obj=11/50000).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "4", "B": "3"},
        extra_requirements=[
            {
                "id": "R-M1",
                "rule": "m1",
                "statement": "2*A + B <= 1/10000.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_mul(_p_const("2"), _p_dec("qty", "A")), _p_dec("qty", "B")),
                    "right": _p_const("1/10000"),
                },
            },
            {
                "id": "R-M2",
                "rule": "m2",
                "statement": "A + 2*B <= 1/12500.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_mul(_p_const("2"), _p_dec("qty", "B"))),
                    "right": _p_const("1/12500"),
                },
            },
        ],
    )
    n08_mir = _make_mir(
        model_id="m_n08",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "4", "B": "3"},
        constraints=[
            {
                "id": "c_m1",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_mul(_m_lit("2", {}), _m_var("x", "A")), _m_var("x", "B")),
                "right": _m_lit("1/10000", {"unit": 1}),
            },
            {
                "id": "c_m2",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_var("x", "A"), _m_mul(_m_lit("2", {}), _m_var("x", "B"))),
                "right": _m_lit("1/12500", {"unit": 1}),
            },
        ],
    )
    cases.append(
        {
            "id": "N08",
            "category": "micro_scale_1e_5",
            "description": "Micro-scale LP (optimal A=1/25000, B=1/50000) -> exact Obj=11/50000",
            "psir": n08_psir,
            "mir": n08_mir,
            "mapping": _direct_map(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": True,
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "11/50000",
            "expect_exact_rational_feasible": True,
            "z3_crosscheck": True,
        }
    )

    # N09: Oversized Big-M (M = 10^8) with explicit tight bound x <= 100
    n09_psir, n09_mir, n09_map = _bigm_milp_spec(
        "n09_oversized_bigm",
        "m_n09",
        big_m="100000000",
        max_x="100",
        fixed_cost="200",
        unit_profit="10",
    )
    cases.append(
        {
            "id": "N09",
            "category": "oversized_bigm_equivalent",
            "description": "Oversized Big-M (M=1e8) with explicit x <= 100 -> formally equivalent & verified optimal (Obj=800)",
            "psir": n09_psir,
            "mir": n09_mir,
            "mapping": n09_map,
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": False,
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "800",
            "expect_exact_rational_feasible": True,
        }
    )

    # N13: Prime denominator > 10^9 (1000000007 * xA <= 1, max 1000000007 * xA -> exact Obj = 1)
    n13_psir = _make_psir(
        problem_id="n13_prime_denom_gt_1e9",
        desc="Prime denominator > 10^9 (1000000007*xA <= 1, max 1000000007*xA -> exact xA=1/1000000007, Obj=1).",
        products=["A"],
        value_type="real",
        direction="max",
        profit={"A": "1000000007"},
        extra_requirements=[
            {
                "id": "R-PRIME",
                "rule": "prime_cap",
                "statement": "1000000007*A <= 1.",
                "source_ids": ["stage7_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_mul(_p_const("1000000007"), _p_dec("qty", "A")),
                    "right": _p_const("1"),
                },
            }
        ],
    )
    n13_mir = _make_mir(
        model_id="m_n13",
        products=["A"],
        domain="real",
        sense="max",
        profit={"A": "1000000007"},
        constraints=[
            {
                "id": "c_prime",
                "for_each": [],
                "relation": "le",
                "left": _m_mul(_m_lit("1000000007", {}), _m_var("x", "A")),
                "right": _m_lit("1", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "N13",
            "category": "prime_denominator_gt_1e9",
            "description": "Prime denominator > 10^9 (1000000007*xA <= 1): tests rational_max_denominator snap boundary",
            "psir": n13_psir,
            "mir": n13_mir,
            "mapping": _direct_map(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expect_quantization_loss": False,
            # Observed honestly at runtime — let's inspect whether exact snap or tolerance boundary triggers!
            "probe_boundary": True,
        }
    )

    return cases


# ---------------------------------------------------------------------------
# Audit Cases N10, N11, N12, N14
# ---------------------------------------------------------------------------


def _run_n10_bigm_trickling_audit() -> dict[str, Any]:
    """N10: Classic Big-M integrality trickling exploit (y=5e-8 < integrality_tol, M=1e9, x=50)."""
    psir, mir, mapping = _bigm_milp_spec(
        "n10_bigm_trickling",
        "m_n10",
        big_m="1000000000",
        max_x="50",
        fixed_cost="1000",
        unit_profit="10",
    )
    inst, comp = compile_mir(mir)
    # Numerically tricked solver: y=5e-8 passes integrality_tol (1e-6), M*y = 50 >= x=50,
    # solver claims OPTIMAL with fake profit 10*50 - 1000*5e-8 = 499.99995 (true optimal is 0 at x=0, y=0)!
    tricked = SolverResult(
        solver_name="highs",
        solver_version="fault_injection",
        status=SolverStatus.OPTIMAL,
        raw_status="kOptimal",
        has_primal_solution=True,
        primal_values={"x[A]": 50.0, "y[L1]": 5e-8},
        objective_value=500.0 - 1000.0 * 5e-8,
        mip_rel_gap=0.0,
    )
    rep = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=tricked,
        psir=psir,
        decision_mapping=mapping,
    )
    by_chk = {c.check_id: c for c in rep.checks}
    # Raw float checks (SOL-DOM, SOL-BND, SOL-CON) pass within float tol,
    # YET exact integer snapping exposes R-LINK violation -> SOL-PSIR-RULES FAILS -> REJECTED!
    ok = (
        rep.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
        and by_chk["SOL-DOM"].passed is True
        and by_chk["SOL-CON"].passed is True
        and by_chk["SOL-PSIR-RULES"].passed is False
        and rep.exact_rational_feasible is False
    )
    return {
        "id": "N10",
        "category": "bigm_integrality_trickling_exploit",
        "description": "Audit: Big-M trickling (y=5e-8, M=1e9, x=50) passes float tol but exact snap REJECTS!",
        "expected_gate": "AUDIT_REJECTED_MISMATCH",
        "actual_gate": rep.status.value,
        "checks": {
            "float_sol_dom_passed": by_chk["SOL-DOM"].passed,
            "float_sol_con_passed": by_chk["SOL-CON"].passed,
            "exact_rational_feasible": rep.exact_rational_feasible,
            "sol_psir_rules_caught_violation": not by_chk["SOL-PSIR-RULES"].passed,
            "final_status_rejected": rep.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH,
        },
        "violations": list(rep.violations),
        "verdict": "PASS" if ok else "FAIL",
    }


def _run_n11_tolerance_threshold_audit() -> dict[str, Any]:
    """N11: Exact threshold fault-injection on primal_tol, integrality_tol, and objective_tol."""
    psir, mir, mapping = _bigm_milp_spec(
        "n11_tol_audit", "m_n11", big_m="100", max_x="100", fixed_cost="200", unit_profit="10"
    )
    inst, comp = compile_mir(mir)
    tol = SolutionTolerances(primal_tol=1e-6, integrality_tol=1e-6, objective_tol=1e-5, relative_objective_tol=1e-6)

    # (a) Primal bound violation 2e-6 > 1e-6
    r_primal = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=SolverResult(
            solver_name="highs",
            solver_version="audit",
            status=SolverStatus.OPTIMAL,
            raw_status="kOptimal",
            has_primal_solution=True,
            primal_values={"x[A]": 100.0 + 2e-6, "y[L1]": 1.0},
            objective_value=800.0 + 2e-5,
            mip_rel_gap=0.0,
        ),
        psir=psir,
        decision_mapping=mapping,
        tolerances=tol,
    )
    chk_primal = (
        r_primal.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
        and not next(c for c in r_primal.checks if c.check_id == "SOL-BND").passed
    )

    # (b) Integrality violation 2e-5 > 1e-6
    r_int = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=SolverResult(
            solver_name="highs",
            solver_version="audit",
            status=SolverStatus.OPTIMAL,
            raw_status="kOptimal",
            has_primal_solution=True,
            primal_values={"x[A]": 50.0, "y[L1]": 1.0 - 2e-5},
            objective_value=300.0 + 200.0 * 2e-5,
            mip_rel_gap=0.0,
        ),
        psir=psir,
        decision_mapping=mapping,
        tolerances=tol,
    )
    chk_int = (
        r_int.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
        and not next(c for c in r_int.checks if c.check_id == "SOL-DOM").passed
    )

    # (c) Objective mismatch 0.05 > max(1e-5, 1e-6 * 800)
    r_obj = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=SolverResult(
            solver_name="highs",
            solver_version="audit",
            status=SolverStatus.OPTIMAL,
            raw_status="kOptimal",
            has_primal_solution=True,
            primal_values={"x[A]": 100.0, "y[L1]": 1.0},
            objective_value=800.05,
            mip_rel_gap=0.0,
        ),
        psir=psir,
        decision_mapping=mapping,
        tolerances=tol,
    )
    chk_obj = (
        r_obj.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
        and not next(c for c in r_obj.checks if c.check_id == "SOL-OBJ").passed
    )

    ok = chk_primal and chk_int and chk_obj
    return {
        "id": "N11",
        "category": "tolerance_threshold_audit",
        "description": "Audit: primal_tol (2e-6), integrality_tol (2e-5), objective_tol (0.05) violations all REJECTED",
        "expected_gate": "AUDIT_PASS",
        "actual_gate": "AUDIT_PASS" if ok else "AUDIT_FAIL",
        "checks": {
            "primal_tol_violation_rejected": chk_primal,
            "integrality_tol_violation_rejected": chk_int,
            "objective_tol_violation_rejected": chk_obj,
        },
        "verdict": "PASS" if ok else "FAIL",
    }


def _run_n12_nonfinite_audit() -> dict[str, Any]:
    """N12: Non-finite NaN primal & Inf objective fault-injection safely rejected."""
    psir = _std_prod_psir("n12_psir")
    mir = _std_prod_mir("m_n12")
    inst, comp = compile_mir(mir)

    r_nan = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=SolverResult(
            solver_name="highs",
            solver_version="audit",
            status=SolverStatus.OPTIMAL,
            raw_status="kOptimal",
            has_primal_solution=True,
            primal_values={"x[A]": float("nan"), "x[B]": 20.0},
            objective_value=2200000.0,
        ),
        psir=psir,
        decision_mapping=_direct_map(),
    )
    chk_nan = r_nan.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH

    r_inf = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=SolverResult(
            solver_name="highs",
            solver_version="audit",
            status=SolverStatus.OPTIMAL,
            raw_status="kOptimal",
            has_primal_solution=True,
            primal_values={"x[A]": 40.0, "x[B]": 20.0},
            objective_value=float("inf"),
        ),
        psir=psir,
        decision_mapping=_direct_map(),
    )
    chk_inf = r_inf.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH

    ok = chk_nan and chk_inf
    return {
        "id": "N12",
        "category": "nonfinite_solver_output_guard",
        "description": "Audit: NaN primal coordinate & Inf solver objective safely REJECTED without crash",
        "expected_gate": "AUDIT_PASS",
        "actual_gate": "AUDIT_PASS" if ok else "AUDIT_FAIL",
        "checks": {
            "nan_primal_rejected": chk_nan,
            "inf_objective_rejected": chk_inf,
        },
        "verdict": "PASS" if ok else "FAIL",
    }


def _z3_exact_optimize_objective(mir: dict[str, Any]) -> Fraction:
    """Independently compute the exact rational optimal objective of a MIR LP/IP using Z3 Optimize()."""
    inst, _ = compile_mir(mir)
    opt = z3.Optimize()
    z3_vars: dict[tuple[str, tuple[str, ...]], Any] = {}
    for coord, v in sorted(inst.variables.items()):
        name = f"{coord[0]}_{'_'.join(coord[1])}"
        zv = z3.Int(name) if v.domain in ("integer", "binary") else z3.Real(name)
        z3_vars[coord] = zv
        if v.domain == "binary":
            opt.add(zv >= 0, zv <= 1)
        if v.lower is not None:
            opt.add(zv >= z3.Q(v.lower.numerator, v.lower.denominator))
        if v.upper is not None:
            opt.add(zv <= z3.Q(v.upper.numerator, v.upper.denominator))

    def _affine_to_z3(expr: Any) -> Any:
        acc: Any = z3.Q(expr.constant.numerator, expr.constant.denominator)
        for coord, coeff in expr.coeff_map().items():
            acc = acc + z3.Q(coeff.numerator, coeff.denominator) * z3_vars[coord]
        return acc

    for con in inst.constraints:
        lhs = _affine_to_z3(con.expr)
        if con.relation == "le":
            opt.add(lhs <= 0)
        elif con.relation == "ge":
            opt.add(lhs >= 0)
        else:
            opt.add(lhs == 0)

    obj_expr = _affine_to_z3(inst.objective.expr)
    h = opt.maximize(obj_expr) if inst.objective.sense == "max" else opt.minimize(obj_expr)
    assert opt.check() == z3.sat, f"Z3 Optimize failed on {inst.model_id}"
    val = opt.upper(h) if inst.objective.sense == "max" else opt.lower(h)
    return Fraction(val.as_long()) if z3.is_int_value(val) else val.as_fraction()


def run_stage7_suite() -> dict[str, Any]:
    pipeline_cases = build_stage7_pipeline_cases()
    results: list[dict[str, Any]] = []
    z3_check_targets: list[tuple[str, dict[str, Any], str | None]] = []
    solver_bypass_count = 0
    total_runtime_ms = 0.0

    for c in pipeline_cases:
        psir_before = sha256_canonical_json(c["psir"])
        e2e = verify_and_solve(
            psir=copy.deepcopy(c["psir"]),
            mir=copy.deepcopy(c["mir"]),
            decision_mapping=copy.deepcopy(c["mapping"]),
            run_behavioral=True,
            run_formal=True,
            policy=GatePolicy.STRICT_FORMAL,
        )
        psir_after = sha256_canonical_json(c["psir"])
        assert psir_before == psir_after, f"PSIR mutated in {c['id']}"

        rep = e2e.verification_report
        by_id = {r.rule_id: r for r in rep.rules}
        actual_gate = rep.gate.decision.value
        case_runtime_ms = round(sum(r.elapsed_ms for r in rep.rules), 3)
        total_runtime_ms += case_runtime_ms

        solver_invoked = not e2e.blocked_by_gate
        if actual_gate != "PASSED_FORMALLY_VERIFIED" and solver_invoked:
            solver_bypass_count += 1

        ok = actual_gate == c["expected_gate"]

        quant_loss = (
            e2e.compiled_summary.quantization_loss_detected if e2e.compiled_summary else None
        )
        max_quant_err = (
            e2e.compiled_summary.max_float_representation_error if e2e.compiled_summary else None
        )
        sol_ver_status = (
            e2e.solution_verification.status.value if e2e.solution_verification else None
        )
        exact_obj = (
            e2e.solution_verification.reported_business_objective_exact
            if e2e.solution_verification
            else None
        )
        exact_rat_feas = (
            e2e.solution_verification.exact_rational_feasible
            if e2e.solution_verification
            else None
        )

        if c["expected_gate"] == "PASSED_FORMALLY_VERIFIED":
            ok = ok and solver_invoked and (e2e.solution_verification is not None)
            if "expect_quantization_loss" in c:
                ok = ok and (quant_loss == c["expect_quantization_loss"])
            if c.get("probe_boundary"):
                # N13 two-part strict assertion:
                # (1) Default rational_max_denominator=10^9 failsafe-rejects 1/1000000000 rounding overshoot
                ok = (
                    ok
                    and sol_ver_status == "REJECTED_SOLUTION_MISMATCH"
                    and exact_rat_feas is False
                    and "psir_rule_violations:['R-PRIME']" in (e2e.solution_verification.violations if e2e.solution_verification else [])
                )
                # (2) Raising rational_max_denominator=10^10 reconstructs exact 1/1000000007 -> VERIFIED_OPTIMAL
                e2e_10 = verify_and_solve(
                    psir=copy.deepcopy(c["psir"]),
                    mir=copy.deepcopy(c["mir"]),
                    decision_mapping=copy.deepcopy(c["mapping"]),
                    run_behavioral=True,
                    run_formal=True,
                    policy=GatePolicy.STRICT_FORMAL,
                    solution_tolerances=SolutionTolerances(rational_max_denominator=10**10),
                )
                sv10 = e2e_10.solution_verification
                raised_ok = (
                    sv10 is not None
                    and sv10.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
                    and sv10.exact_rational_feasible is True
                    and sv10.reported_business_objective_exact == "1"
                    and sv10.business_decision == {"qty": {"A": "1/1000000007"}}
                )
                ok = ok and raised_ok
            else:
                ok = ok and (sol_ver_status == c["expected_sol_ver_status"])
                ok = ok and (exact_obj == c["expected_exact_objective"])
                ok = ok and (exact_rat_feas == c["expect_exact_rational_feasible"])
            if c.get("z3_crosscheck"):
                z3_check_targets.append((c["id"], c["mir"], exact_obj))
        else:
            ok = ok and (not solver_invoked)
            for rid in c.get("expected_failed_rules", []):
                rule = by_id.get(rid)
                ok = ok and (rule is not None and rule.status == RuleStatus.FAILED)
                ok = ok and bool(rule.evidence.get("revalidated") is True)

        results.append(
            {
                "id": c["id"],
                "category": c["category"],
                "description": c["description"],
                "psir_sha256": psir_before,
                "expected_gate": c["expected_gate"],
                "actual_gate": actual_gate,
                "frm_01_sound": by_id["FRM-01"].status.value,
                "frm_02_comp": by_id["FRM-02"].status.value,
                "frm_05_pref": by_id["FRM-05"].status.value,
                "frm_06_val": by_id["FRM-06"].status.value,
                "solver_invoked": solver_invoked,
                "quantization_loss_detected": quant_loss,
                "max_float_representation_error": max_quant_err,
                "solver_status": e2e.solver_result.status.value if e2e.solver_result else None,
                "solver_objective": e2e.solver_result.objective_value if e2e.solver_result else None,
                "solution_verification_status": sol_ver_status,
                "exact_rational_feasible": exact_rat_feas,
                "reported_business_objective_exact": exact_obj,
                "business_decision": (
                    e2e.solution_verification.business_decision if e2e.solution_verification else None
                ),
                "violations": (
                    list(e2e.solution_verification.violations) if e2e.solution_verification else []
                ),
                "caveats": (
                    list(e2e.solution_verification.caveats) if e2e.solution_verification else []
                ),
                "formal_runtime_ms": case_runtime_ms,
                **(
                    {
                        "raised_max_denom_1e10": {
                            "solution_verification_status": sv10.status.value if sv10 else None,
                            "exact_rational_feasible": sv10.exact_rational_feasible if sv10 else None,
                            "business_decision": sv10.business_decision if sv10 else None,
                            "reported_business_objective_exact": sv10.reported_business_objective_exact if sv10 else None,
                        }
                    }
                    if c.get("probe_boundary")
                    else {}
                ),
                "verdict": "PASS" if ok else "FAIL",
            }
        )

    # Audit cases N10, N11, N12
    results.append(_run_n10_bigm_trickling_audit())
    results.append(_run_n11_tolerance_threshold_audit())
    results.append(_run_n12_nonfinite_audit())

    # N14: Exact Z3 Optimize() differential cross-check against HiGHS exact reconstructed objectives
    z3_pairs: dict[str, Any] = {}
    all_z3_match = True
    for cid, mir_doc, highs_exact_obj in z3_check_targets:
        z3_opt = _z3_exact_optimize_objective(mir_doc)
        z3_str = format_rational(z3_opt)
        matched = highs_exact_obj == z3_str
        all_z3_match = all_z3_match and matched
        z3_pairs[cid] = {
            "z3_exact_objective": z3_str,
            "highs_verified_exact_objective": highs_exact_obj,
            "exact_match": matched,
        }
    results.append(
        {
            "id": "N14",
            "category": "z3_optimize_exact_differential_crosscheck",
            "description": "Exact Z3 Optimize() differential cross-check vs HiGHS + Solution Verifier on N01, N05, N06, N08",
            "expected_gate": "AUDIT_PASS",
            "actual_gate": "AUDIT_PASS" if all_z3_match else "AUDIT_FAIL",
            "pairs": z3_pairs,
            "verdict": "PASS" if all_z3_match else "FAIL",
        }
    )

    # Sort by numeric ID N01..N14
    results.sort(key=lambda r: int(r["id"][1:]))

    formal_cases = [r for r in results if r["id"] not in ("N10", "N11", "N12", "N14")]
    adv_cases = [r for r in formal_cases if r["expected_gate"] == "FAILED"]
    equiv_cases = [r for r in formal_cases if r["expected_gate"] == "PASSED_FORMALLY_VERIFIED"]
    passed_count = sum(1 for r in results if r["verdict"] == "PASS")

    summary = {
        "total_cases": len(results),
        "passed_cases": passed_count,
        "failed_cases": len(results) - passed_count,
        "equivalent_verified_count": sum(1 for r in equiv_cases if r["verdict"] == "PASS"),
        "equivalent_total": len(equiv_cases),
        "adversarial_rejected_count": sum(1 for r in adv_cases if r["verdict"] == "PASS"),
        "adversarial_total": len(adv_cases),
        "audit_cases_passed": sum(
            1 for r in results if r["id"] in ("N10", "N11", "N12", "N14") and r["verdict"] == "PASS"
        ),
        "audit_cases_total": 4,
        "false_acceptances": sum(1 for r in adv_cases if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"),
        "false_rejections": sum(1 for r in equiv_cases if r["actual_gate"] != "PASSED_FORMALLY_VERIFIED"),
        "inconclusive_count": sum(1 for r in formal_cases if r["actual_gate"] == "INCONCLUSIVE"),
        "solver_gate_bypass_count": solver_bypass_count,
        "average_formal_runtime_ms": round(total_runtime_ms / len(formal_cases), 3),
        "all_passed": passed_count == len(results),
    }
    return {"summary": summary, "cases": results}


def main() -> None:
    report = run_stage7_suite()
    DEFAULT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    s = report["summary"]
    print(f"Stage 7 Numerical Precision & Tolerance Suite: {s['passed_cases']}/{s['total_cases']} PASS")
    print(
        f"  Equivalent: {s['equivalent_verified_count']}/{s['equivalent_total']} | "
        f"Adversarial: {s['adversarial_rejected_count']}/{s['adversarial_total']} | "
        f"Audits: {s['audit_cases_passed']}/{s['audit_cases_total']} | "
        f"FAR={s['false_acceptances']} FRR={s['false_rejections']} Bypass={s['solver_gate_bypass_count']} | "
        f"Avg formal runtime={s['average_formal_runtime_ms']} ms"
    )
    for r in report["cases"]:
        print(
            f"  {r['id']} [{r['verdict']}] gate={r['actual_gate']} "
            f"quant={r.get('quantization_loss_detected')} "
            f"exact_feas={r.get('exact_rational_feasible')} "
            f"sol_ver={r.get('solution_verification_status')} "
            f"obj={r.get('reported_business_objective_exact')}"
        )


if __name__ == "__main__":
    main()
