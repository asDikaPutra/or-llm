"""Tahap 6 — Infeasible, Vacuous, Singleton & Unbounded Problems Benchmark Suite (IU01–IU16).

Tests the complete MMVE + Z3 + HiGHS + Solution Verifier stack on pathological
feasibility and boundedness regimes using 100% declarative PSIR specs (`contract="declarative"`):
- IU01..IU03: Mutually infeasible LP, integrality-gap IP, and compile-time rational infeasible IP
- IU04..IU05: Asymmetric infeasibility (PSIR feasible/MIR infeasible & PSIR infeasible/MIR feasible)
- IU06:       Vacuous objective trap on infeasible problem (mandatory VACUITY_WARNING)
- IU07..IU08: Singleton feasible region (|F| = 1) preference vacuity & PO-OBJ-VAL detection
- IU09..IU11: Genuinely unbounded LP, IP, and MILP (including HiGHS presolve disambiguation)
- IU12:       Unbounded feasible polyhedron with finite bounded optimum
- IU13..IU14: Adversarial unboundedness bugs (PSIR bounded/MIR unbounded & PSIR unbounded/MIR capped)
- IU15:       Infeasible IP with unbounded LP relaxation
- IU16:       Solution Verifier contradiction guards (Solver vs Z3 DIAG-NONEMPTY) & raw presolve honesty

Usage:
    PYTHONPATH=. python3 benchmarks/run_infeasible_unbounded_test.py
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from mmve.llm.extractor import confirm_psir
from mmve.psir.loader import validate_psir
from mmve.solver.compiler import compile_mir
from mmve.solver.pipeline import verify_and_solve
from mmve.solver.schemas import (
    SolutionVerificationStatus,
    SolverOptions,
    SolverResult,
    SolverStatus,
)
from mmve.solver.verifier import verify_solution
from mmve.types import GatePolicy, RuleStatus, sha256_canonical_json


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "infeasible_unbounded_results.json"


# ---------------------------------------------------------------------------
# Exact MIR 0.1.0 & Declarative PSIR 0.1.0 AST helpers
# ---------------------------------------------------------------------------


def _m_lit(val: str, unit: dict[str, int]) -> dict[str, Any]:
    return {"op": "literal", "value": val, "unit": unit}


def _m_var(vid: str, idx: str) -> dict[str, Any]:
    return {"op": "variable", "id": vid, "indices": [{"member": idx}]}


def _m_var_idx(vid: str, var_name: str) -> dict[str, Any]:
    return {"op": "variable", "id": vid, "indices": [{"index": var_name}]}


def _m_param_idx(pid: str, var_name: str) -> dict[str, Any]:
    return {"op": "parameter", "id": pid, "indices": [{"index": var_name}]}


def _m_param_lit(pid: str, key: str) -> dict[str, Any]:
    return {"op": "parameter", "id": pid, "indices": [{"member": key}]}


def _m_mul(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": "mul", "left": left, "right": right}


def _m_add(*args: dict[str, Any]) -> dict[str, Any]:
    return {"op": "add", "args": list(args)}


def _m_sub(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": "add", "args": [left, {"op": "neg", "arg": right}]}


def _p_dec(field: str, key: str) -> dict[str, Any]:
    return {"op": "decision", "field": field, "keys": [key]}


def _p_dec_v(field: str, var_name: str) -> dict[str, Any]:
    return {"op": "decision", "field": field, "keys": [{"var": var_name}]}


def _p_const(val: str) -> dict[str, Any]:
    return {"op": "const", "value": val}


def _p_add(*args: dict[str, Any]) -> dict[str, Any]:
    return {"op": "add", "args": list(args)}


def _p_sub(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": "sub", "left": left, "right": right}


def _p_mul(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {"op": "mul", "left": left, "right": right}


def _make_base_psir(
    *,
    problem_id: str,
    desc: str,
    products: list[str],
    value_type: str,
    direction: str,
    profit: dict[str, str],
    extra_requirements: list[dict[str, Any]],
    require_reported_value: bool = True,
    lower_bound: str | None = "0",
    upper_bound: str | None = None,
    extra_data: dict[str, Any] | None = None,
    extra_decision_space: list[dict[str, Any]] | None = None,
    objective_expr: dict[str, Any] | None = None,
) -> dict[str, Any]:
    data: dict[str, Any] = {"products": products, "profit": profit}
    if extra_data:
        data.update(extra_data)

    decision_space: list[dict[str, Any]] = [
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
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {"op": "is_int", "arg": _p_dec_v("qty", "p")},
                },
            }
        )
    elif value_type == "binary":
        reqs.append(
            {
                "id": "R-BIN",
                "rule": "binary",
                "statement": "qty[p] must be binary.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {"op": "is_binary", "arg": _p_dec_v("qty", "p")},
                },
            }
        )
    if lower_bound is not None:
        reqs.append(
            {
                "id": "R-LB",
                "rule": "lower_bound",
                "statement": f"qty[p] >= {lower_bound}.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {
                        "op": "ge",
                        "left": _p_dec_v("qty", "p"),
                        "right": _p_const(lower_bound),
                    },
                },
            }
        )
    if upper_bound is not None:
        reqs.append(
            {
                "id": "R-UB",
                "rule": "upper_bound",
                "statement": f"qty[p] <= {upper_bound}.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {
                        "op": "le",
                        "left": _p_dec_v("qty", "p"),
                        "right": _p_const(upper_bound),
                    },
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
        "sources": [{"id": "stage6_spec", "kind": "benchmark", "document": "tahap6_infeasible_unbounded"}],
        "assumptions": [
            {
                "id": "A-1",
                "statement": "Deterministic fixed-instance Stage 6 benchmark.",
                "status": "confirmed",
                "source_ids": ["stage6_spec"],
            }
        ],
        "open_questions": [],
        "data": data,
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "stage6_spec", "transformation": "direct"}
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
            "source_ids": ["stage6_spec"],
            "expression": obj_expr,
        },
    }
    confirmed, _ = confirm_psir(draft, authority="tahap6_benchmark_lock")
    val = validate_psir(confirmed)
    assert val.pre01_status == RuleStatus.PASSED, f"{problem_id} PRE-01: {val.issues}"
    assert val.pre02_status == RuleStatus.PASSED, f"{problem_id} PRE-02: {val.issues}"
    assert val.pre03_status == RuleStatus.PASSED, f"{problem_id} PRE-03: {val.issues}"
    return confirmed


def _make_base_mir(
    *,
    model_id: str,
    products: list[str],
    domain: str,
    sense: str,
    profit: dict[str, str],
    constraints: list[dict[str, Any]],
    lower: str | None = "0",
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
    }
    if lower is not None:
        x_var["lower"] = _m_lit(lower, {"unit": 1})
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


def _direct_mapping(extra: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    return [{"field": "qty", "variable": "x", "mode": "direct"}] + (extra or [])


# ---------------------------------------------------------------------------
# Reusable Problem Family Builders
# ---------------------------------------------------------------------------


def _prod_std_psir(problem_id: str = "iu_prod_std") -> dict[str, Any]:
    return _make_base_psir(
        problem_id=problem_id,
        desc="Standard bounded feasible 2-product LP (A=40, B=20, Obj=2200000).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "40000", "B": "30000"},
        extra_requirements=[
            {
                "id": "R-MACH",
                "rule": "machine_cap",
                "statement": "2*A + B <= 100.",
                "source_ids": ["stage6_spec"],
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
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_mul(_p_const("2"), _p_dec("qty", "B"))),
                    "right": _p_const("80"),
                },
            },
        ],
    )


def _prod_std_constraints() -> list[dict[str, Any]]:
    return [
        {
            "id": "c_mach",
            "for_each": [],
            "relation": "le",
            "left": _m_add(_m_mul(_m_lit("2", {}), _m_var("x", "A")), _m_var("x", "B")),
            "right": _m_lit("100", {"unit": 1}),
        },
        {
            "id": "c_lab",
            "for_each": [],
            "relation": "le",
            "left": _m_add(_m_var("x", "A"), _m_mul(_m_lit("2", {}), _m_var("x", "B"))),
            "right": _m_lit("80", {"unit": 1}),
        },
    ]


def _infeas_lp_psir(problem_id: str = "iu_infeas_lp") -> dict[str, Any]:
    return _make_base_psir(
        problem_id=problem_id,
        desc="Contradictory capacity/demand infeasible LP (A+B >= 100 and A+B <= 50).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "40000", "B": "30000"},
        extra_requirements=[
            {
                "id": "R-MIN",
                "rule": "min_total",
                "statement": "A + B >= 100.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "ge",
                    "left": _p_add(_p_dec("qty", "A"), _p_dec("qty", "B")),
                    "right": _p_const("100"),
                },
            },
            {
                "id": "R-MAX",
                "rule": "max_total",
                "statement": "A + B <= 50.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_dec("qty", "B")),
                    "right": _p_const("50"),
                },
            },
        ],
    )


def _infeas_lp_mir(model_id: str = "m_infeas_lp", sense: str = "max") -> dict[str, Any]:
    return _make_base_mir(
        model_id=model_id,
        products=["A", "B"],
        domain="real",
        sense=sense,
        profit={"A": "40000", "B": "30000"},
        constraints=[
            {
                "id": "c_min",
                "for_each": [],
                "relation": "ge",
                "left": _m_add(_m_var("x", "A"), _m_var("x", "B")),
                "right": _m_lit("100", {"unit": 1}),
            },
            {
                "id": "c_max",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_var("x", "A"), _m_var("x", "B")),
                "right": _m_lit("50", {"unit": 1}),
            },
        ],
    )


def _unbounded_lp_psir(problem_id: str = "iu_unb_lp") -> dict[str, Any]:
    return _make_base_psir(
        problem_id=problem_id,
        desc="Genuinely unbounded LP (x_A - x_B <= 10, x >= 0, max profit).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "40000", "B": "30000"},
        extra_requirements=[
            {
                "id": "R-DIFF",
                "rule": "diff_cap",
                "statement": "A - B <= 10.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_sub(_p_dec("qty", "A"), _p_dec("qty", "B")),
                    "right": _p_const("10"),
                },
            }
        ],
    )


def _unbounded_lp_mir(
    model_id: str = "m_unb_lp",
    extra_constraints: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cons = [
        {
            "id": "c_diff",
            "for_each": [],
            "relation": "le",
            "left": _m_sub(_m_var("x", "A"), _m_var("x", "B")),
            "right": _m_lit("10", {"unit": 1}),
        }
    ] + (extra_constraints or [])
    return _make_base_mir(
        model_id=model_id,
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "40000", "B": "30000"},
        constraints=cons,
    )


def _singleton_psir(problem_id: str = "iu_singleton") -> dict[str, Any]:
    return _make_base_psir(
        problem_id=problem_id,
        desc="Singleton feasible region LP (unique point A=40, B=20).",
        products=["A", "B"],
        value_type="real",
        direction="max",
        profit={"A": "40000", "B": "30000"},
        extra_requirements=[
            {
                "id": "R-MACH",
                "rule": "machine_cap",
                "statement": "2*A + B <= 100.",
                "source_ids": ["stage6_spec"],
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
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "le",
                    "left": _p_add(_p_dec("qty", "A"), _p_mul(_p_const("2"), _p_dec("qty", "B"))),
                    "right": _p_const("80"),
                },
            },
            {
                "id": "R-TOTAL-MIN",
                "rule": "min_total",
                "statement": "A + B >= 60.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "ge",
                    "left": _p_add(_p_dec("qty", "A"), _p_dec("qty", "B")),
                    "right": _p_const("60"),
                },
            },
        ],
    )


def _singleton_mir(model_id: str = "m_singleton", obj_offset: str | None = None) -> dict[str, Any]:
    cons = _prod_std_constraints() + [
        {
            "id": "c_total_min",
            "for_each": [],
            "relation": "ge",
            "left": _m_add(_m_var("x", "A"), _m_var("x", "B")),
            "right": _m_lit("60", {"unit": 1}),
        }
    ]
    obj = None
    if obj_offset is not None:
        obj = _m_add(
            {
                "op": "sum",
                "over": {"set": "P", "as": ["p"]},
                "body": _m_mul(_m_param_idx("profit", "p"), _m_var_idx("x", "p")),
            },
            _m_lit(obj_offset, {"IDR": 1}),
        )
    return _make_base_mir(
        model_id=model_id,
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "40000", "B": "30000"},
        constraints=cons,
        objective_expr=obj,
    )


def _unbounded_ip_case() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    psir = _make_base_psir(
        problem_id="iu10_unb_ip",
        desc="Unbounded pure integer program (x_A in Z>=0, max 10*x_A).",
        products=["A"],
        value_type="integer",
        direction="max",
        profit={"A": "10"},
        extra_requirements=[],
    )
    mir = _make_base_mir(
        model_id="m_iu10",
        products=["A"],
        domain="integer",
        sense="max",
        profit={"A": "10"},
        constraints=[],
    )
    return psir, mir, _direct_mapping()


def _unbounded_milp_case() -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    psir = _make_base_psir(
        problem_id="iu11_unb_milp",
        desc="Unbounded MILP (x_A >= 0 real, y_S in {0,1}, max x_A + 5*y_S).",
        products=["A"],
        value_type="real",
        direction="max",
        profit={"A": "1"},
        extra_data={"flags": ["S"]},
        extra_decision_space=[
            {
                "id": "flag",
                "shape": "total_map",
                "value_type": "binary",
                "unit": "1",
                "axes": ["/data/flags"],
            }
        ],
        extra_requirements=[
            {
                "id": "R-FLAG-BIN",
                "rule": "flag_binary",
                "statement": "flag[f] must be binary.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "f", "in": "/data/flags"}],
                    "body": {"op": "is_binary", "arg": _p_dec_v("flag", "f")},
                },
            }
        ],
        objective_expr=_p_add(
            _p_dec("qty", "A"),
            _p_mul(_p_const("5"), _p_dec("flag", "S")),
        ),
    )
    mir = _make_base_mir(
        model_id="m_iu11",
        products=["A"],
        domain="real",
        sense="max",
        profit={"A": "1"},
        constraints=[],
        extra_sets=[{"id": "F", "members": ["S"]}],
        extra_vars=[
            {
                "id": "y",
                "for_each": [{"set": "F", "as": ["f"]}],
                "unit": {},
                "domain": "binary",
            }
        ],
        objective_expr=_m_add(
            _m_mul(_m_param_lit("profit", "A"), _m_var("x", "A")),
            _m_mul(_m_lit("5", {"IDR": 1}), _m_var("y", "S")),
        ),
    )
    mapping = _direct_mapping([{"field": "flag", "variable": "y", "mode": "direct"}])
    return psir, mir, mapping


# ---------------------------------------------------------------------------
# Build IU01..IU15
# ---------------------------------------------------------------------------


def build_stage6_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []

    # IU01: Mutually infeasible LP
    cases.append(
        {
            "id": "IU01",
            "category": "infeasible_mutual_lp",
            "description": "Mutually infeasible LP (xA+xB >= 100 and xA+xB <= 50)",
            "psir": _infeas_lp_psir("iu01_infeas_lp"),
            "mir": _infeas_lp_mir("m_iu01"),
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": True,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
            "expected_solver_status": "INFEASIBLE",
            "expected_sol_ver_status": "VERIFIED_INFEASIBLE_REPORTED",
        }
    )

    # IU02: Integrality-gap infeasible IP (LP relaxation feasible, integer empty)
    iu02_psir = _make_base_psir(
        problem_id="iu02_int_gap_ip",
        desc="Integrality-gap infeasible IP (2*xA + 2*xB == 5, x in Z>=0).",
        products=["A", "B"],
        value_type="integer",
        direction="max",
        profit={"A": "10", "B": "15"},
        extra_requirements=[
            {
                "id": "R-PARITY",
                "rule": "parity_eq",
                "statement": "2*A + 2*B == 5.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "eq",
                    "left": _p_add(
                        _p_mul(_p_const("2"), _p_dec("qty", "A")),
                        _p_mul(_p_const("2"), _p_dec("qty", "B")),
                    ),
                    "right": _p_const("5"),
                },
            }
        ],
    )
    iu02_mir = _make_base_mir(
        model_id="m_iu02",
        products=["A", "B"],
        domain="integer",
        sense="max",
        profit={"A": "10", "B": "15"},
        constraints=[
            {
                "id": "c_parity",
                "for_each": [],
                "relation": "eq",
                "left": _m_add(
                    _m_mul(_m_lit("2", {}), _m_var("x", "A")),
                    _m_mul(_m_lit("2", {}), _m_var("x", "B")),
                ),
                "right": _m_lit("5", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "IU02",
            "category": "infeasible_integrality_gap_ip",
            "description": "Integrality-gap infeasible IP (2*xA + 2*xB = 5, LP relaxation feasible)",
            "psir": iu02_psir,
            "mir": iu02_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": True,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
            "expected_solver_status": "INFEASIBLE",
            "expected_sol_ver_status": "VERIFIED_INFEASIBLE_REPORTED",
        }
    )

    # IU03: Compile-time exact rational infeasibility (1/5 <= xA <= 4/5, xA in Z)
    iu03_psir = _make_base_psir(
        problem_id="iu03_compile_infeas_ip",
        desc="Compile-time exact rational infeasible IP (1/5 <= xA <= 4/5, xA in Z).",
        products=["A"],
        value_type="integer",
        direction="max",
        profit={"A": "10"},
        lower_bound="1/5",
        upper_bound="4/5",
        extra_requirements=[],
    )
    iu03_mir = _make_base_mir(
        model_id="m_iu03",
        products=["A"],
        domain="integer",
        sense="max",
        profit={"A": "10"},
        lower="1/5",
        upper="4/5",
        constraints=[],
    )
    cases.append(
        {
            "id": "IU03",
            "category": "infeasible_compile_time_exact",
            "description": "Compile-time exact rational infeasible integer bounds (1/5 <= xA <= 4/5, xA in Z)",
            "psir": iu03_psir,
            "mir": iu03_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": True,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
            "expected_solver_status": "INFEASIBLE",
            "expected_sol_ver_status": "VERIFIED_INFEASIBLE_REPORTED",
            "expect_compile_time_infeas": True,
        }
    )

    # IU04: Asymmetric infeasibility A — PSIR feasible, MIR over-constrained infeasible
    iu04_mir = _make_base_mir(
        model_id="m_iu04",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "40000", "B": "30000"},
        constraints=_prod_std_constraints()
        + [
            {
                "id": "c_over",
                "for_each": [],
                "relation": "ge",
                "left": _m_var("x", "A"),
                "right": _m_lit("200", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "IU04",
            "category": "asymmetric_infeasibility_overconstrained",
            "description": "Adversarial: PSIR feasible, MIR over-constrained infeasible (xA >= 200)",
            "psir": _prod_std_psir("iu04_psir"),
            "mir": iu04_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "FAILED",
            "expected_failed_rules": ["FRM-02"],
            "expected_empty": True,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
        }
    )

    # IU05: Asymmetric infeasibility B — PSIR infeasible, LLM silently relaxes MIR to become feasible
    iu05_mir = _make_base_mir(
        model_id="m_iu05",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "40000", "B": "30000"},
        constraints=[
            {
                "id": "c_max",
                "for_each": [],
                "relation": "le",
                "left": _m_add(_m_var("x", "A"), _m_var("x", "B")),
                "right": _m_lit("50", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "IU05",
            "category": "asymmetric_infeasibility_silent_relaxation",
            "description": "Adversarial: PSIR infeasible, LLM silently drops R-MIN so MIR becomes feasible",
            "psir": _infeas_lp_psir("iu05_psir"),
            "mir": iu05_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "FAILED",
            "expected_failed_rules": ["FRM-01"],
            "expected_empty": True,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
        }
    )

    # IU06: Vacuous objective trap on mutually infeasible problem (min vs max)
    cases.append(
        {
            "id": "IU06",
            "category": "vacuous_objective_trap",
            "description": "Vacuous truth boundary: both infeasible + flipped objective (min vs max) -> mandatory VACUITY_WARNING",
            "psir": _infeas_lp_psir("iu06_psir"),
            "mir": _infeas_lp_mir("m_iu06", sense="min"),
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": True,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
            "expected_solver_status": "INFEASIBLE",
            "expected_sol_ver_status": "VERIFIED_INFEASIBLE_REPORTED",
        }
    )

    # IU07: Singleton feasible region (|F| = 1) — equivalent
    cases.append(
        {
            "id": "IU07",
            "category": "singleton_feasible_set",
            "description": "Singleton feasible region |F|=1 (unique point A=40, B=20): preference vacuous, nonempty",
            "psir": _singleton_psir("iu07_singleton"),
            "mir": _singleton_mir("m_iu07"),
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": False,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
            "expected_solver_status": "OPTIMAL",
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "2200000",
        }
    )

    # IU08: Singleton feasible region with wrong reported objective value (+100000)
    cases.append(
        {
            "id": "IU08",
            "category": "singleton_wrong_objective_value",
            "description": "Singleton |F|=1 with +100000 objective shift: FRM-05 vacuous, FRM-06 catches mismatch at (40,20)",
            "psir": _singleton_psir("iu08_singleton"),
            "mir": _singleton_mir("m_iu08", obj_offset="100000"),
            "mapping": _direct_mapping(),
            "expected_gate": "FAILED",
            "expected_failed_rules": ["FRM-06"],
            "expected_empty": False,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
        }
    )

    # IU09: Genuinely unbounded LP
    cases.append(
        {
            "id": "IU09",
            "category": "unbounded_lp",
            "description": "Genuinely unbounded LP (xA - xB <= 10, x >= 0, max profit)",
            "psir": _unbounded_lp_psir("iu09_unb_lp"),
            "mir": _unbounded_lp_mir("m_iu09"),
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": False,
            "expected_pref_vacuous": False,
            "expect_vacuity_warning": False,
            "expected_solver_status": "UNBOUNDED",
            "expected_sol_ver_status": "UNBOUNDED_REPORTED",
        }
    )

    # IU10: Genuinely unbounded IP (auto-disambiguates HiGHS presolve kUnboundedOrInfeasible)
    iu10_psir, iu10_mir, iu10_map = _unbounded_ip_case()
    cases.append(
        {
            "id": "IU10",
            "category": "unbounded_ip_presolve_disambiguation",
            "description": "Genuinely unbounded IP (xA in Z>=0, max 10*xA) — auto-disambiguates HiGHS presolve",
            "psir": iu10_psir,
            "mir": iu10_mir,
            "mapping": iu10_map,
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": False,
            "expected_pref_vacuous": False,
            "expect_vacuity_warning": False,
            "expected_solver_status": "UNBOUNDED",
            "expected_sol_ver_status": "UNBOUNDED_REPORTED",
            "expect_presolve_disambiguated": True,
        }
    )

    # IU11: Genuinely unbounded MILP (auto-disambiguates HiGHS presolve)
    iu11_psir, iu11_mir, iu11_map = _unbounded_milp_case()
    cases.append(
        {
            "id": "IU11",
            "category": "unbounded_milp_presolve_disambiguation",
            "description": "Genuinely unbounded MILP (xA>=0 real, yS binary, max xA+5*yS) — auto-disambiguates presolve",
            "psir": iu11_psir,
            "mir": iu11_mir,
            "mapping": iu11_map,
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": False,
            "expected_pref_vacuous": False,
            "expect_vacuity_warning": False,
            "expected_solver_status": "UNBOUNDED",
            "expected_sol_ver_status": "UNBOUNDED_REPORTED",
            "expect_presolve_disambiguated": True,
        }
    )

    # IU12: Unbounded feasible polyhedron with FINITE bounded optimum
    iu12_psir = _make_base_psir(
        problem_id="iu12_unb_dom_bdd_obj",
        desc="Unbounded feasible region with finite bounded optimum (min cost s.t. xA+xB >= 60).",
        products=["A", "B"],
        value_type="real",
        direction="min",
        profit={"A": "40000", "B": "30000"},
        extra_requirements=[
            {
                "id": "R-DEMAND",
                "rule": "min_demand",
                "statement": "A + B >= 60.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "ge",
                    "left": _p_add(_p_dec("qty", "A"), _p_dec("qty", "B")),
                    "right": _p_const("60"),
                },
            }
        ],
    )
    iu12_mir = _make_base_mir(
        model_id="m_iu12",
        products=["A", "B"],
        domain="real",
        sense="min",
        profit={"A": "40000", "B": "30000"},
        constraints=[
            {
                "id": "c_demand",
                "for_each": [],
                "relation": "ge",
                "left": _m_add(_m_var("x", "A"), _m_var("x", "B")),
                "right": _m_lit("60", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "IU12",
            "category": "unbounded_domain_finite_optimum",
            "description": "Unbounded feasible polyhedron (xA+xB >= 60) with FINITE min optimum (0, 60) = 1800000",
            "psir": iu12_psir,
            "mir": iu12_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": False,
            "expected_pref_vacuous": False,
            "expect_vacuity_warning": False,
            "expected_solver_status": "OPTIMAL",
            "expected_sol_ver_status": "VERIFIED_OPTIMAL_WITHIN_TOLERANCE",
            "expected_exact_objective": "1800000",
        }
    )

    # IU13: Adversarial unboundedness bug A — PSIR bounded, MIR drops both caps -> unbounded MIR
    iu13_mir = _make_base_mir(
        model_id="m_iu13",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "40000", "B": "30000"},
        constraints=[],
    )
    cases.append(
        {
            "id": "IU13",
            "category": "adversarial_unbounded_mir",
            "description": "Adversarial: PSIR bounded, MIR drops machine & labor caps (unbounded MIR blocked pre-solver)",
            "psir": _prod_std_psir("iu13_psir"),
            "mir": iu13_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "FAILED",
            "expected_failed_rules": ["FRM-01"],
            "expected_empty": False,
            "expected_pref_vacuous": False,
            "expect_vacuity_warning": False,
        }
    )

    # IU14: Adversarial unboundedness bug B — PSIR unbounded, MIR adds artificial cap xA <= 100
    iu14_mir = _unbounded_lp_mir(
        "m_iu14",
        extra_constraints=[
            {
                "id": "c_artificial_cap",
                "for_each": [],
                "relation": "le",
                "left": _m_var("x", "A"),
                "right": _m_lit("100", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "IU14",
            "category": "adversarial_artificial_cap",
            "description": "Adversarial: PSIR unbounded, MIR silently adds artificial cap xA <= 100 (completeness fail)",
            "psir": _unbounded_lp_psir("iu14_psir"),
            "mir": iu14_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "FAILED",
            "expected_failed_rules": ["FRM-02"],
            "expected_empty": False,
            "expected_pref_vacuous": False,
            "expect_vacuity_warning": False,
        }
    )

    # IU15: Infeasible IP with unbounded LP relaxation (2*xB == 1, xA unbounded >= 0, x in Z)
    iu15_psir = _make_base_psir(
        problem_id="iu15_infeas_ip_unb_lp",
        desc="Infeasible IP with unbounded LP relaxation (2*xB == 1, xA >= 0, x in Z).",
        products=["A", "B"],
        value_type="integer",
        direction="max",
        profit={"A": "10", "B": "10"},
        extra_requirements=[
            {
                "id": "R-ODD",
                "rule": "odd_eq",
                "statement": "2*B == 1.",
                "source_ids": ["stage6_spec"],
                "predicate": {
                    "op": "eq",
                    "left": _p_mul(_p_const("2"), _p_dec("qty", "B")),
                    "right": _p_const("1"),
                },
            }
        ],
    )
    iu15_mir = _make_base_mir(
        model_id="m_iu15",
        products=["A", "B"],
        domain="integer",
        sense="max",
        profit={"A": "10", "B": "10"},
        constraints=[
            {
                "id": "c_odd",
                "for_each": [],
                "relation": "eq",
                "left": _m_mul(_m_lit("2", {}), _m_var("x", "B")),
                "right": _m_lit("1", {"unit": 1}),
            }
        ],
    )
    cases.append(
        {
            "id": "IU15",
            "category": "infeasible_ip_unbounded_lp_relaxation",
            "description": "Infeasible IP whose LP relaxation is unbounded (2*xB = 1, xA >= 0, x in Z)",
            "psir": iu15_psir,
            "mir": iu15_mir,
            "mapping": _direct_mapping(),
            "expected_gate": "PASSED_FORMALLY_VERIFIED",
            "expected_empty": True,
            "expected_pref_vacuous": True,
            "expect_vacuity_warning": True,
            "expected_solver_status": "INFEASIBLE",
            "expected_sol_ver_status": "VERIFIED_INFEASIBLE_REPORTED",
        }
    )

    return cases


def _run_iu16_contradiction_and_raw_presolve_audit() -> dict[str, Any]:
    """IU16: Direct fault-injection audit of Z3-vs-Solver contradiction guards & raw presolve honesty."""
    psir_ok = _prod_std_psir("iu16_audit")
    mir_ok = _make_base_mir(
        model_id="m_iu16",
        products=["A", "B"],
        domain="real",
        sense="max",
        profit={"A": "40000", "B": "30000"},
        constraints=_prod_std_constraints(),
    )
    inst, comp = compile_mir(mir_ok)

    # (a) Solver claims INFEASIBLE while Z3 formally proved non-empty (feasible_region_empty=False)
    fake_infeas = SolverResult(
        solver_name="highs",
        solver_version="audit",
        status=SolverStatus.INFEASIBLE,
        raw_status="kInfeasible",
    )
    rep_a = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=fake_infeas,
        psir=psir_ok,
        decision_mapping=_direct_mapping(),
        formal_feasible_region_empty=False,
    )
    check_a = (
        rep_a.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
        and "solver_infeasible_contradicts_formal_nonempty_proof" in rep_a.violations
    )

    # (b) Solver claims UNBOUNDED while Z3 formally proved empty (feasible_region_empty=True)
    fake_unb = SolverResult(
        solver_name="highs",
        solver_version="audit",
        status=SolverStatus.UNBOUNDED,
        raw_status="kUnbounded",
    )
    rep_b = verify_solution(
        instance=inst,
        compiled=comp,
        solver_result=fake_unb,
        psir=psir_ok,
        decision_mapping=_direct_mapping(),
        formal_feasible_region_empty=True,
    )
    check_b = (
        rep_b.status == SolutionVerificationStatus.REJECTED_SOLUTION_MISMATCH
        and "solver_unbounded_contradicts_formal_empty_proof" in rep_b.violations
    )

    # (c) Raw presolve='on' with disambiguate_unbounded_or_infeasible=False on IU10 reports honestly
    iu10_psir, iu10_mir, iu10_map = _unbounded_ip_case()
    e2e_raw = verify_and_solve(
        psir=iu10_psir,
        mir=iu10_mir,
        decision_mapping=iu10_map,
        solver_options=SolverOptions(presolve="on", disambiguate_unbounded_or_infeasible=False),
    )
    check_c = (
        not e2e_raw.blocked_by_gate
        and e2e_raw.solver_result is not None
        and e2e_raw.solver_result.status == SolverStatus.UNBOUNDED_OR_INFEASIBLE
        and e2e_raw.solution_verification is not None
        and e2e_raw.solution_verification.status == SolutionVerificationStatus.UNBOUNDED_OR_INFEASIBLE_REPORTED
    )

    passed = check_a and check_b and check_c
    return {
        "id": "IU16",
        "category": "solver_formal_contradiction_guards_and_raw_presolve",
        "description": "Audit: Solver INFEASIBLE vs Z3 nonempty, Solver UNBOUNDED vs Z3 empty, & raw presolve honesty",
        "expected_gate": "AUDIT_PASS",
        "actual_gate": "AUDIT_PASS" if passed else "AUDIT_FAIL",
        "checks": {
            "infeasible_contradicts_formal_nonempty_rejected": check_a,
            "unbounded_contradicts_formal_empty_rejected": check_b,
            "raw_presolve_unbounded_or_infeasible_honest": check_c,
        },
        "solver_invoked": True,
        "verdict": "PASS" if passed else "FAIL",
    }


def run_stage6_suite() -> dict[str, Any]:
    cases = build_stage6_cases()
    results: list[dict[str, Any]] = []
    solver_bypass_count = 0
    total_runtime_ms = 0.0

    for c in cases:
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
        actual_empty = rep.vacuity.feasible_region_empty
        actual_pref_vac = rep.vacuity.preference_vacuous
        has_vac_warn = any("VACUITY_WARNING" in w for w in rep.vacuity.warnings)
        gate_has_vac_warn = any("VACUITY_WARNING" in r for r in rep.gate.reasons)

        case_runtime_ms = round(sum(r.elapsed_ms for r in rep.rules), 3)
        total_runtime_ms += case_runtime_ms

        solver_invoked = not e2e.blocked_by_gate
        if actual_gate != "PASSED_FORMALLY_VERIFIED" and solver_invoked:
            solver_bypass_count += 1

        # Verify expectations strictly
        ok = actual_gate == c["expected_gate"]
        ok = ok and (actual_empty == c["expected_empty"])
        ok = ok and (actual_pref_vac == c["expected_pref_vacuous"])
        ok = ok and (has_vac_warn == c["expect_vacuity_warning"])

        if c["expected_gate"] == "PASSED_FORMALLY_VERIFIED":
            if c["expect_vacuity_warning"]:
                ok = ok and gate_has_vac_warn
            ok = ok and solver_invoked
            ok = ok and (e2e.solver_result is not None)
            ok = ok and (e2e.solution_verification is not None)
            if e2e.solver_result is not None and e2e.solution_verification is not None:
                ok = ok and (e2e.solver_result.status.value == c["expected_solver_status"])
                ok = ok and (e2e.solution_verification.status.value == c["expected_sol_ver_status"])
                if c.get("expected_exact_objective") is not None:
                    ok = ok and (
                        e2e.solution_verification.reported_business_objective_exact == c["expected_exact_objective"]
                    )
                if c.get("expect_compile_time_infeas"):
                    ok = ok and (
                        e2e.compiled_summary is not None
                        and e2e.compiled_summary.has_compile_time_infeasibility
                        and e2e.solver_result.raw_status == "compile_time_exact_infeasibility"
                    )
                if c.get("expect_presolve_disambiguated"):
                    ok = ok and any("presolve='off'" in n for n in e2e.solver_result.notes)
                if c["expected_solver_status"] in ("INFEASIBLE", "UNBOUNDED"):
                    ok = ok and (not e2e.solver_result.has_primal_solution)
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
                "frm_07_vac": by_id["FRM-07"].status.value,
                "feasible_region_empty": actual_empty,
                "preference_vacuous": actual_pref_vac,
                "vacuity_warnings": list(rep.vacuity.warnings),
                "logic": by_id["FRM-01"].evidence.get("logic"),
                "solver_invoked": solver_invoked,
                "solver_status": e2e.solver_result.status.value if e2e.solver_result else None,
                "solver_raw_status": e2e.solver_result.raw_status if e2e.solver_result else None,
                "solver_notes": list(e2e.solver_result.notes) if e2e.solver_result else [],
                "solution_verification_status": (
                    e2e.solution_verification.status.value if e2e.solution_verification else None
                ),
                "reported_business_objective_exact": (
                    e2e.solution_verification.reported_business_objective_exact
                    if e2e.solution_verification
                    else None
                ),
                "compile_time_infeasibility": (
                    e2e.compiled_summary.has_compile_time_infeasibility if e2e.compiled_summary else False
                ),
                "formal_runtime_ms": case_runtime_ms,
                "verdict": "PASS" if ok else "FAIL",
            }
        )

    iu16 = _run_iu16_contradiction_and_raw_presolve_audit()
    results.append(iu16)

    formal_cases = [r for r in results if r["id"] != "IU16"]
    passed_count = sum(1 for r in results if r["verdict"] == "PASS")
    equiv_cases = [r for r in formal_cases if r["expected_gate"] == "PASSED_FORMALLY_VERIFIED"]
    adv_cases = [r for r in formal_cases if r["expected_gate"] == "FAILED"]

    summary = {
        "total_cases": len(results),
        "passed_cases": passed_count,
        "failed_cases": len(results) - passed_count,
        "equivalent_verified_count": sum(1 for r in equiv_cases if r["verdict"] == "PASS"),
        "equivalent_total": len(equiv_cases),
        "adversarial_rejected_count": sum(1 for r in adv_cases if r["verdict"] == "PASS"),
        "adversarial_total": len(adv_cases),
        "false_acceptances": sum(
            1 for r in adv_cases if r["actual_gate"] == "PASSED_FORMALLY_VERIFIED"
        ),
        "false_rejections": sum(
            1 for r in equiv_cases if r["actual_gate"] != "PASSED_FORMALLY_VERIFIED"
        ),
        "inconclusive_count": sum(
            1 for r in formal_cases if r["actual_gate"] == "INCONCLUSIVE"
        ),
        "solver_gate_bypass_count": solver_bypass_count,
        "average_formal_runtime_ms": round(total_runtime_ms / len(formal_cases), 3),
        "all_passed": passed_count == len(results),
    }

    return {"summary": summary, "cases": results}


def main() -> None:
    report = run_stage6_suite()
    DEFAULT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    s = report["summary"]
    print(f"Stage 6 Infeasible & Unbounded Suite: {s['passed_cases']}/{s['total_cases']} PASS")
    print(
        f"  Equivalent E2E: {s['equivalent_verified_count']}/{s['equivalent_total']} | "
        f"Adversarial Rejected: {s['adversarial_rejected_count']}/{s['adversarial_total']} | "
        f"FAR={s['false_acceptances']} FRR={s['false_rejections']} Bypass={s['solver_gate_bypass_count']} | "
        f"Avg formal runtime={s['average_formal_runtime_ms']} ms"
    )
    for r in report["cases"]:
        print(
            f"  {r['id']} [{r['verdict']}] gate={r['actual_gate']} "
            f"empty={r.get('feasible_region_empty')} pref_vac={r.get('preference_vacuous')} "
            f"solver={r.get('solver_status')} sol_ver={r.get('solution_verification_status')}"
        )


if __name__ == "__main__":
    main()
