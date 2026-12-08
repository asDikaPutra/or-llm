"""Adversarial Mathematical Model Verification Test Runner (M01–M20).

Executes 20 independent adversarial & equivalence mutations against the real MMVE + Z3
engine (NO mocks, NO LLM judge, NO automatic repair, NO PSIR edits).

For every formally rejected model, independently re-validates Z3's counterexample using
pure exact-rational (`fractions.Fraction`) arithmetic decoupled from MMVE's SMT encoder.

Usage:
    python3 benchmarks/run_adversarial_verification_test.py
"""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path
import time
from typing import Any, Callable

from mmve.engine import verify_candidate
from mmve.llm.extractor import confirm_psir
from mmve.psir.loader import validate_psir
from mmve.solver.pipeline import verify_and_solve
from mmve.types import GateDecision, GatePolicy, RuleStatus, parse_rational, sha256_canonical_json


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "adversarial_verification_results.json"


# ---------------------------------------------------------------------------
# 1. Reference PSIR (Validated, Confirmed, SHA-256 Locked, Immutable)
# ---------------------------------------------------------------------------


def build_reference_psir() -> tuple[dict[str, Any], str]:
    """Construct, validate, confirm, and SHA-256 lock the immutable reference PSIR."""
    draft: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": "adversarial_production_planning_ref",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": "prod_ab_adversarial_v1",
            "mode": "fixed_instance",
            "description": (
                "Perencanaan produksi dua produk (A, B) kontinu nonnegatif: profit A=40000, B=30000; "
                "mesin A=2, B=1 (kapasitas 100 jam); tenaga kerja A=1, B=2 (kapasitas 80 jam); maksimalkan profit."
            ),
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "ref_spec", "kind": "reference_benchmark", "document": "adversarial_verification_test"}],
        "assumptions": [
            {
                "id": "REF-A1",
                "statement": "Produksi A dan B kontinu (boleh pecahan) dan nonnegatif; seluruh produksi terjual pada profit tetap.",
                "status": "confirmed",
                "source_ids": ["ref_spec"],
            }
        ],
        "open_questions": [],
        "data": {
            "products": ["A", "B"],
            "profit_idr": {"A": "40000", "B": "30000"},
            "machine_hr": {"A": "2", "B": "1"},
            "labor_hr": {"A": "1", "B": "2"},
            "machine_cap_hr": "100",
            "labor_cap_hr": "80",
        },
        "data_provenance": [
            {"pointer": "/data/products", "source_id": "ref_spec", "transformation": "direct"},
            {"pointer": "/data/profit_idr", "source_id": "ref_spec", "transformation": "direct"},
            {"pointer": "/data/machine_hr", "source_id": "ref_spec", "transformation": "direct"},
            {"pointer": "/data/labor_hr", "source_id": "ref_spec", "transformation": "direct"},
            {"pointer": "/data/machine_cap_hr", "source_id": "ref_spec", "transformation": "direct"},
            {"pointer": "/data/labor_cap_hr", "source_id": "ref_spec", "transformation": "direct"},
        ],
        "decision_space": [
            {"id": "qty", "shape": "total_map", "value_type": "real", "unit": "unit", "axes": ["/data/products"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "R-NONNEG",
                "rule": "nonnegative_production",
                "statement": "Jumlah produksi produk A dan B tidak boleh negatif.",
                "source_ids": ["ref_spec"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {
                        "op": "ge",
                        "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                        "right": {"op": "const", "value": "0"},
                    },
                },
            },
            {
                "id": "R-MACHINE",
                "rule": "machine_capacity",
                "statement": "Pemakaian jam mesin 2*A + 1*B <= 100.",
                "source_ids": ["ref_spec"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "p", "in": "/data/products"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/machine_hr", "keys": [{"var": "p"}]},
                            "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/machine_cap_hr"},
                },
            },
            {
                "id": "R-LABOR",
                "rule": "labor_capacity",
                "statement": "Pemakaian jam tenaga kerja 1*A + 2*B <= 80.",
                "source_ids": ["ref_spec"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "p", "in": "/data/products"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/labor_hr", "keys": [{"var": "p"}]},
                            "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/labor_cap_hr"},
                },
            },
        ],
        "objective": {
            "id": "OBJ-PROFIT",
            "direction": "max",
            "unit": "idr",
            "statement": "Maksimalkan keuntungan 40000*A + 30000*B.",
            "source_ids": ["ref_spec"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "p", "in": "/data/products"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/profit_idr", "keys": [{"var": "p"}]},
                    "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                },
            },
        },
    }
    confirmed, psir_sha = confirm_psir(draft, authority="adversarial_test_fixture_lock")
    val = validate_psir(confirmed)
    assert val.pre01_status == RuleStatus.PASSED, f"PRE-01 failed: {val.issues}"
    assert val.pre02_status == RuleStatus.PASSED, f"PRE-02 failed: {val.issues}"
    assert val.pre03_status == RuleStatus.PASSED, f"PRE-03 failed: {val.issues}"
    return confirmed, psir_sha


# ---------------------------------------------------------------------------
# 2. Baseline MIR 0.1.0 & 20 Independent Mutations (M01–M20)
# ---------------------------------------------------------------------------


def build_baseline_mir() -> dict[str, Any]:
    """Syntactically and dimensionally valid baseline MIR 0.1.0 for the reference problem."""
    return {
        "mir_version": "0.1.0",
        "model_id": "prod_ab_baseline",
        "base_units": ["unit", "hr", "idr"],
        "sets": [{"id": "products", "members": ["A", "B"]}],
        "parameters": [
            {
                "id": "profit",
                "for_each": [{"set": "products", "as": ["p"]}],
                "unit": {"idr": 1, "unit": -1},
                "values": [{"key": ["A"], "value": "40000"}, {"key": ["B"], "value": "30000"}],
            },
            {
                "id": "mach_req",
                "for_each": [{"set": "products", "as": ["p"]}],
                "unit": {"hr": 1, "unit": -1},
                "values": [{"key": ["A"], "value": "2"}, {"key": ["B"], "value": "1"}],
            },
            {
                "id": "labor_req",
                "for_each": [{"set": "products", "as": ["p"]}],
                "unit": {"hr": 1, "unit": -1},
                "values": [{"key": ["A"], "value": "1"}, {"key": ["B"], "value": "2"}],
            },
            {
                "id": "mach_cap",
                "for_each": [],
                "unit": {"hr": 1},
                "values": [{"key": [], "value": "100"}],
            },
            {
                "id": "labor_cap",
                "for_each": [],
                "unit": {"hr": 1},
                "values": [{"key": [], "value": "80"}],
            },
        ],
        "variables": [
            {
                "id": "x",
                "for_each": [{"set": "products", "as": ["p"]}],
                "unit": {"unit": 1},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {"unit": 1}},
            }
        ],
        "constraints": [
            {
                "id": "machine_capacity",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "products", "as": ["p"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "mach_req", "indices": [{"index": "p"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                    },
                },
                "right": {"op": "parameter", "id": "mach_cap", "indices": []},
            },
            {
                "id": "labor_capacity",
                "for_each": [],
                "relation": "le",
                "left": {
                    "op": "sum",
                    "over": {"set": "products", "as": ["p"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "labor_req", "indices": [{"index": "p"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
                    },
                },
                "right": {"op": "parameter", "id": "labor_cap", "indices": []},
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


DECISION_MAPPING = [{"field": "qty", "variable": "x", "mode": "direct"}]


def _param(mir: dict[str, Any], pid: str) -> dict[str, Any]:
    for p in mir["parameters"]:
        if p["id"] == pid:
            return p
    raise KeyError(pid)


def _constraint(mir: dict[str, Any], cid: str) -> dict[str, Any]:
    for c in mir["constraints"]:
        if c["id"] == cid:
            return c
    raise KeyError(cid)


def _m01(m: dict[str, Any]) -> None:
    pass


def _m02(m: dict[str, Any]) -> None:
    m["constraints"] = [c for c in m["constraints"] if c["id"] != "labor_capacity"]


def _m03(m: dict[str, Any]) -> None:
    _param(m, "mach_cap")["values"][0]["value"] = "120"


def _m04(m: dict[str, Any]) -> None:
    _param(m, "mach_cap")["values"][0]["value"] = "80"


def _m05(m: dict[str, Any]) -> None:
    _constraint(m, "machine_capacity")["relation"] = "ge"


def _m06(m: dict[str, Any]) -> None:
    m["variables"][0]["domain"] = "integer"


def _m07(m: dict[str, Any]) -> None:
    m["objective"]["sense"] = "min"


def _m08(m: dict[str, Any]) -> None:
    vals = _param(m, "profit")["values"]
    vals[0]["value"], vals[1]["value"] = "30000", "40000"


def _m09(m: dict[str, Any]) -> None:
    m["variables"][0].pop("lower", None)


def _m10(m: dict[str, Any]) -> None:
    m["constraints"].append(
        {
            "id": "cap_a_le_30",
            "for_each": [],
            "relation": "le",
            "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
            "right": {"op": "literal", "value": "30", "unit": {"unit": 1}},
        }
    )


def _m11(m: dict[str, Any]) -> None:
    m["constraints"].append(
        {
            "id": "sum_le_59",
            "for_each": [],
            "relation": "le",
            "left": {
                "op": "sum",
                "over": {"set": "products", "as": ["p"]},
                "body": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
            },
            "right": {"op": "literal", "value": "59", "unit": {"unit": 1}},
        }
    )


def _m12(m: dict[str, Any]) -> None:
    m["objective"]["expression"] = {"op": "literal", "value": "0", "unit": {"idr": 1}}


def _m13(m: dict[str, Any]) -> None:
    c = _constraint(m, "machine_capacity")
    c["left"] = {"op": "mul", "left": {"op": "literal", "value": "2", "unit": {}}, "right": c["left"]}
    c["right"] = {"op": "mul", "left": {"op": "literal", "value": "2", "unit": {}}, "right": c["right"]}


def _m14(m: dict[str, Any]) -> None:
    m["constraints"].append(
        {
            "id": "redundant_a_le_100",
            "for_each": [],
            "relation": "le",
            "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
            "right": {"op": "literal", "value": "100", "unit": {"unit": 1}},
        }
    )


def _m15(m: dict[str, Any]) -> None:
    m["constraints"] = list(reversed(m["constraints"]))


def _m16(m: dict[str, Any]) -> None:
    m["constraints"].append(
        {
            "id": "redundant_sum_le_60",
            "for_each": [],
            "relation": "le",
            "left": {
                "op": "sum",
                "over": {"set": "products", "as": ["p"]},
                "body": {"op": "variable", "id": "x", "indices": [{"index": "p"}]},
            },
            "right": {"op": "literal", "value": "60", "unit": {"unit": 1}},
        }
    )


def _m17(m: dict[str, Any]) -> None:
    m["objective"]["expression"] = {
        "op": "mul",
        "left": {"op": "literal", "value": "2", "unit": {}},
        "right": m["objective"]["expression"],
    }


def _m18(m: dict[str, Any]) -> None:
    m["objective"]["expression"] = {
        "op": "add",
        "args": [
            m["objective"]["expression"],
            {"op": "literal", "value": "100000", "unit": {"idr": 1}},
        ],
    }


def _m19(m: dict[str, Any]) -> None:
    m["constraints"].append(
        {
            "id": "infeasible_a_ge_200",
            "for_each": [],
            "relation": "ge",
            "left": {"op": "variable", "id": "x", "indices": [{"member": "A"}]},
            "right": {"op": "literal", "value": "200", "unit": {"unit": 1}},
        }
    )


def _m20(m: dict[str, Any]) -> None:
    _param(m, "mach_req")["values"][0]["value"] = "3"


MUTATIONS: list[dict[str, Any]] = [
    {"id": "M01", "desc": "Model asli tanpa perubahan", "expected_decision": "ACCEPT", "expected_reasons": [], "fn": _m01},
    {"id": "M02", "desc": "Hapus constraint tenaga kerja", "expected_decision": "REJECT", "expected_reasons": ["soundness"], "fn": _m02},
    {"id": "M03", "desc": "Ubah kapasitas mesin menjadi 120", "expected_decision": "REJECT", "expected_reasons": ["soundness"], "fn": _m03},
    {"id": "M04", "desc": "Ubah kapasitas mesin menjadi 80", "expected_decision": "REJECT", "expected_reasons": ["completeness"], "fn": _m04},
    {"id": "M05", "desc": "Balik operator kapasitas mesin dari <= menjadi >=", "expected_decision": "REJECT", "expected_reasons": ["soundness", "completeness"], "fn": _m05},
    {"id": "M06", "desc": "Ubah domain real menjadi integer", "expected_decision": "REJECT", "expected_reasons": ["completeness"], "fn": _m06},
    {"id": "M07", "desc": "Ubah objective maximization menjadi minimization", "expected_decision": "REJECT", "expected_reasons": ["objective_preference"], "fn": _m07},
    {"id": "M08", "desc": "Tukar koefisien keuntungan A dan B", "expected_decision": "REJECT", "expected_reasons": ["objective_preference"], "fn": _m08},
    {"id": "M09", "desc": "Hapus seluruh nonnegative bounds", "expected_decision": "REJECT", "expected_reasons": ["soundness"], "fn": _m09},
    {"id": "M10", "desc": "Tambahkan constraint A <= 30", "expected_decision": "REJECT", "expected_reasons": ["completeness"], "fn": _m10},
    {"id": "M11", "desc": "Tambahkan constraint A + B <= 59", "expected_decision": "REJECT", "expected_reasons": ["completeness"], "fn": _m11},
    {"id": "M12", "desc": "Ubah objective menjadi konstanta nol (unit idr valid)", "expected_decision": "REJECT", "expected_reasons": ["objective_preference"], "fn": _m12},
    {"id": "M13", "desc": "Kalikan kedua sisi constraint mesin dengan 2", "expected_decision": "ACCEPT", "expected_reasons": ["equivalent"], "fn": _m13},
    {"id": "M14", "desc": "Tambahkan constraint redundan A <= 100", "expected_decision": "ACCEPT", "expected_reasons": ["equivalent"], "fn": _m14},
    {"id": "M15", "desc": "Tukar urutan seluruh constraint", "expected_decision": "ACCEPT", "expected_reasons": ["equivalent"], "fn": _m15},
    {"id": "M16", "desc": "Tambahkan constraint redundan A + B <= 60", "expected_decision": "ACCEPT", "expected_reasons": ["equivalent"], "fn": _m16},
    {"id": "M17", "desc": "Kalikan objective function dengan konstanta positif 2", "expected_decision": "ACCEPT", "expected_reasons": ["objective_preference_equivalent"], "fn": _m17},
    {"id": "M18", "desc": "Tambahkan konstanta Rp100.000 pada objective", "expected_decision": "ACCEPT", "expected_reasons": ["objective_preference_equivalent"], "fn": _m18},
    {"id": "M19", "desc": "Tambahkan constraint A >= 200 sehingga model infeasible", "expected_decision": "REJECT", "expected_reasons": ["completeness"], "fn": _m19},
    {"id": "M20", "desc": "Ubah koefisien kebutuhan mesin A dari 2 menjadi 3", "expected_decision": "REJECT", "expected_reasons": ["completeness"], "fn": _m20},
]


# ---------------------------------------------------------------------------
# 3. Completely Independent Exact-Rational Counterexample Validator
# ---------------------------------------------------------------------------


def _eval_ref_psir(a: Fraction, b: Fraction) -> dict[str, Any]:
    """Independent pure-Fraction evaluator for the mathematical reference problem."""
    violations: list[str] = []
    if a < 0:
        violations.append(f"A={a} < 0")
    if b < 0:
        violations.append(f"B={b} < 0")
    mach = 2 * a + b
    if mach > 100:
        violations.append(f"2*A+B={mach} > 100")
    labor = a + 2 * b
    if labor > 80:
        violations.append(f"A+2*B={labor} > 80")
    obj = 40000 * a + 30000 * b
    return {
        "feasible": len(violations) == 0,
        "violations": violations,
        "machine_used": str(mach),
        "labor_used": str(labor),
        "objective": obj,
        "objective_str": str(obj),
    }


def _eval_mutated_mir(mut_id: str, a: Fraction, b: Fraction) -> dict[str, Any]:
    """Independent pure-Fraction evaluator for each mutated MIR specification."""
    violations: list[str] = []
    # Domain & nonnegativity
    if mut_id != "M09":
        if a < 0:
            violations.append(f"x[A]={a} < 0")
        if b < 0:
            violations.append(f"x[B]={b} < 0")
    if mut_id == "M06":
        if a.denominator != 1:
            violations.append(f"x[A]={a} not integer")
        if b.denominator != 1:
            violations.append(f"x[B]={b} not integer")

    # Machine constraint
    mach_coef_a = Fraction(3) if mut_id == "M20" else Fraction(2)
    mach_cap = Fraction(120) if mut_id == "M03" else (Fraction(80) if mut_id == "M04" else Fraction(100))
    mach_lhs = mach_coef_a * a + b
    if mut_id == "M05":
        if mach_lhs < mach_cap:
            violations.append(f"2*A+B={mach_lhs} < {mach_cap}")
    elif mut_id == "M13":
        if 2 * mach_lhs > 2 * mach_cap:
            violations.append(f"2*(2*A+B)={2*mach_lhs} > {2*mach_cap}")
    else:
        if mach_lhs > mach_cap:
            violations.append(f"{mach_coef_a}*A+B={mach_lhs} > {mach_cap}")

    # Labor constraint
    if mut_id != "M02":
        labor_lhs = a + 2 * b
        if labor_lhs > 80:
            violations.append(f"A+2*B={labor_lhs} > 80")

    # Extra constraints
    if mut_id == "M10" and a > 30:
        violations.append(f"A={a} > 30")
    if mut_id == "M11" and (a + b) > 59:
        violations.append(f"A+B={a+b} > 59")
    if mut_id == "M14" and a > 100:
        violations.append(f"A={a} > 100")
    if mut_id == "M16" and (a + b) > 60:
        violations.append(f"A+B={a+b} > 60")
    if mut_id == "M19" and a < 200:
        violations.append(f"A={a} < 200")

    # Objective & sense
    sense = "min" if mut_id == "M07" else "max"
    if mut_id == "M08":
        obj = 30000 * a + 40000 * b
    elif mut_id == "M12":
        obj = Fraction(0)
    elif mut_id == "M17":
        obj = 2 * (40000 * a + 30000 * b)
    elif mut_id == "M18":
        obj = 40000 * a + 30000 * b + 100000
    else:
        obj = 40000 * a + 30000 * b

    return {
        "feasible": len(violations) == 0,
        "violations": violations,
        "sense": sense,
        "objective": obj,
        "objective_str": str(obj),
    }


def _pref_order(v1: Fraction, v2: Fraction, sense: str) -> str:
    if v1 == v2:
        return "tie"
    if sense == "max":
        return "left_better" if v1 > v2 else "right_better"
    return "left_better" if v1 < v2 else "right_better"


def validate_counterexamples_independently(mut_id: str, formal_rules: dict[str, Any]) -> dict[str, Any]:
    """Independently verify every Z3 counterexample emitted by FRM-01, FRM-02, FRM-05."""
    checks: dict[str, Any] = {}
    all_valid = True
    checked_count = 0

    # PO-SOUND (FRM-01): MIR feasible & PSIR infeasible
    r_sound = formal_rules.get("FRM-01")
    if r_sound and r_sound["status"] == "FAILED":
        checked_count += 1
        ce = r_sound["evidence"].get("counterexample_decision", {}).get("qty", {})
        a, b = parse_rational(ce["A"]), parse_rational(ce["B"])
        p_eval = _eval_ref_psir(a, b)
        m_eval = _eval_mutated_mir(mut_id, a, b)
        valid = m_eval["feasible"] and (not p_eval["feasible"])
        all_valid = all_valid and valid
        checks["PO-SOUND"] = {
            "valid": valid,
            "decision": {"A": str(a), "B": str(b)},
            "mir_feasible": m_eval["feasible"],
            "psir_feasible": p_eval["feasible"],
            "psir_violations": p_eval["violations"],
        }

    # PO-COMP (FRM-02): PSIR feasible & MIR infeasible
    r_comp = formal_rules.get("FRM-02")
    if r_comp and r_comp["status"] == "FAILED":
        checked_count += 1
        ce = r_comp["evidence"].get("counterexample_decision", {}).get("qty", {})
        a, b = parse_rational(ce["A"]), parse_rational(ce["B"])
        p_eval = _eval_ref_psir(a, b)
        m_eval = _eval_mutated_mir(mut_id, a, b)
        valid = p_eval["feasible"] and (not m_eval["feasible"])
        all_valid = all_valid and valid
        checks["PO-COMP"] = {
            "valid": valid,
            "decision": {"A": str(a), "B": str(b)},
            "psir_feasible": p_eval["feasible"],
            "mir_feasible": m_eval["feasible"],
            "mir_violations": m_eval["violations"],
        }

    # PO-OBJ-PREF (FRM-05): two feasible decisions (y1, y2) with disagreeing preference order
    r_pref = formal_rules.get("FRM-05")
    if r_pref and r_pref["status"] == "FAILED":
        checked_count += 1
        ev = r_pref["evidence"]
        d1 = ev.get("left_decision", {}).get("qty", {})
        d2 = ev.get("right_decision", {}).get("qty", {})
        a1, b1 = parse_rational(d1["A"]), parse_rational(d1["B"])
        a2, b2 = parse_rational(d2["A"]), parse_rational(d2["B"])
        p1, p2 = _eval_ref_psir(a1, b1), _eval_ref_psir(a2, b2)
        m1, m2 = _eval_mutated_mir(mut_id, a1, b1), _eval_mutated_mir(mut_id, a2, b2)
        psir_ord = _pref_order(p1["objective"], p2["objective"], "max")
        mir_ord = _pref_order(m1["objective"], m2["objective"], m1["sense"])
        valid = p1["feasible"] and p2["feasible"] and m1["feasible"] and m2["feasible"] and (psir_ord != mir_ord)
        all_valid = all_valid and valid
        checks["PO-OBJ-PREF"] = {
            "valid": valid,
            "y1": {"A": str(a1), "B": str(b1)},
            "y2": {"A": str(a2), "B": str(b2)},
            "both_feasible_psir_and_mir": p1["feasible"] and p2["feasible"] and m1["feasible"] and m2["feasible"],
            "psir_objectives": [p1["objective_str"], p2["objective_str"]],
            "mir_objectives": [m1["objective_str"], m2["objective_str"]],
            "psir_preference": psir_ord,
            "mir_preference": mir_ord,
        }

    return {"checked_count": checked_count, "all_valid": all_valid if checked_count > 0 else None, "details": checks}


def _extract_smt_result(rule_obj: Any) -> str:
    """Extract SAT/UNSAT/UNKNOWN/N/A strictly from formal rule status and evidence."""
    if rule_obj is None:
        return "N/A"
    st = rule_obj.status.value
    ev = rule_obj.evidence or {}
    if rule_obj.rule_id == "FRM-07":
        ne = ev.get("nonempty_raw")
        tp = ev.get("two_points_raw")
        if ne or tp:
            return f"nonempty={str(ne).upper()}, two_pts={str(tp).upper()}"
        return "UNKNOWN" if st == "INCONCLUSIVE" else "N/A"
    if "raw_status" in ev and ev["raw_status"]:
        return str(ev["raw_status"]).upper()
    if st == "NOT_APPLICABLE":
        return "N/A"
    # For refutation-based PO-SOUND, PO-COMP, PO-OBJ-PREF, PO-OBJ-VAL:
    # PASSED <=> negation query is UNSAT; FAILED <=> negation query is SAT (counterexample exists)
    if st == "PASSED":
        return "UNSAT"
    if st == "FAILED":
        return "SAT"
    return "UNKNOWN"


def run_adversarial_suite(*, save_path: Path | None = DEFAULT_OUTPUT) -> dict[str, Any]:
    ref_psir, locked_psir_sha = build_reference_psir()
    baseline_mir = build_baseline_mir()

    results: list[dict[str, Any]] = []
    solver_gate_bypass_count = 0
    psir_hash_immutable = True

    for spec in MUTATIONS:
        mut_id = spec["id"]
        # Independent deep copy of both PSIR and MIR for every single test case
        psir_copy = copy.deepcopy(ref_psir)
        mir_copy = copy.deepcopy(baseline_mir)
        mir_copy["model_id"] = f"prod_ab_{mut_id.lower()}"
        spec["fn"](mir_copy)

        t0 = time.perf_counter()
        report = verify_candidate(
            psir=psir_copy,
            mir=mir_copy,
            decision_mapping=copy.deepcopy(DECISION_MAPPING),
            profile_id=f"adversarial_{mut_id}",
            run_behavioral=True,
            run_formal=True,
            policy=GatePolicy.STRICT_FORMAL,
        )
        runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # Verify PSIR SHA-256 never drifted
        actual_psir_sha = sha256_canonical_json(psir_copy)
        if actual_psir_sha != locked_psir_sha or report.artifacts.psir.sha256 != locked_psir_sha:
            psir_hash_immutable = False

        by_id = {r.rule_id: r for r in report.rules}
        str01 = by_id.get("STR-01")
        frm01 = by_id.get("FRM-01")
        frm02 = by_id.get("FRM-02")
        frm05 = by_id.get("FRM-05")
        frm06 = by_id.get("FRM-06")
        frm07 = by_id.get("FRM-07")

        # Check static/dimensional rules all passed so we confirm test reached formal stage
        static_failures = [
            r.rule_id
            for r in report.rules
            if r.module in ("precondition", "structural", "mathematical", "dimensional", "traceability", "semantic")
            and r.status == RuleStatus.FAILED
        ]

        formal_dict = {
            rid: {"status": by_id[rid].status.value, "evidence": by_id[rid].evidence}
            for rid in ("FRM-01", "FRM-02", "FRM-05", "FRM-06", "FRM-07")
            if rid in by_id
        }
        ce_validation = validate_counterexamples_independently(mut_id, formal_dict)

        # Gate enforcement: invoke HiGHS solver ONLY if gate == PASSED_FORMALLY_VERIFIED
        actual_gate = report.gate.decision.value
        solver_invoked = False
        solver_summary: dict[str, Any] | None = None
        if report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED:
            e2e = verify_and_solve(
                psir=psir_copy,
                mir=mir_copy,
                decision_mapping=copy.deepcopy(DECISION_MAPPING),
                profile_id=f"adversarial_solve_{mut_id}",
                policy=GatePolicy.STRICT_FORMAL,
            )
            solver_invoked = e2e.solver_result is not None
            if e2e.solver_result is not None:
                solver_summary = {
                    "solver_status": e2e.solver_result.status.value,
                    "primal_values": e2e.solver_result.primal_values,
                    "solver_objective": e2e.solver_result.objective_value,
                    "solution_verification_status": (
                        e2e.solution_verification.status.value if e2e.solution_verification else None
                    ),
                    "recomputed_psir_objective_exact": (
                        e2e.solution_verification.recomputed_psir_objective_exact
                        if e2e.solution_verification
                        else None
                    ),
                    "reported_business_objective_exact": (
                        e2e.solution_verification.reported_business_objective_exact
                        if e2e.solution_verification
                        else None
                    ),
                    "objective_contract": (
                        e2e.solution_verification.objective_contract
                        if e2e.solution_verification
                        else None
                    ),
                    "objective_value_matches_mir": (
                        e2e.solution_verification.objective_value_matches_mir
                        if e2e.solution_verification
                        else None
                    ),
                    "recomputed_mir_objective_exact": (
                        e2e.solution_verification.recomputed_mir_objective_exact
                        if e2e.solution_verification
                        else None
                    ),
                    "sol_psir_obj_check": next(
                        (
                            {"passed": c.passed, "details": c.details}
                            for c in (e2e.solution_verification.checks if e2e.solution_verification else [])
                            if c.check_id == "SOL-PSIR-OBJ"
                        ),
                        None,
                    ),
                }
        else:
            # Verify gate strictly blocks verify_and_solve from invoking solver!
            e2e_blocked = verify_and_solve(
                psir=psir_copy,
                mir=mir_copy,
                decision_mapping=copy.deepcopy(DECISION_MAPPING),
                profile_id=f"adversarial_blocked_{mut_id}",
                policy=GatePolicy.STRICT_FORMAL,
            )
            if e2e_blocked.solver_result is not None or not e2e_blocked.blocked_by_gate:
                solver_gate_bypass_count += 1
                solver_invoked = True

        # Extract Z3 logic used across formal rules
        logics = sorted(
            {
                str(r.evidence.get("logic"))
                for r in report.rules
                if r.module == "formal" and r.evidence.get("logic")
            }
        )

        # Determine verdict strictly
        expected_accept = spec["expected_decision"] == "ACCEPT"
        if report.gate.decision == GateDecision.INCONCLUSIVE:
            verdict = "INCONCLUSIVE"
        elif expected_accept:
            verdict = "PASS" if (report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED and not static_failures) else "FAIL"
        else:
            # Must be FAILED on the expected formal reason(s) with valid counterexamples & no static failure shortcut
            reason_ok = True
            for req_reason in spec["expected_reasons"]:
                if req_reason == "soundness" and (frm01 is None or frm01.status != RuleStatus.FAILED):
                    reason_ok = False
                if req_reason == "completeness" and (frm02 is None or frm02.status != RuleStatus.FAILED):
                    reason_ok = False
                if req_reason == "objective_preference" and (frm05 is None or frm05.status != RuleStatus.FAILED):
                    reason_ok = False
            ce_ok = ce_validation["checked_count"] > 0 and ce_validation["all_valid"] is True
            verdict = (
                "PASS"
                if (
                    report.gate.decision == GateDecision.FAILED
                    and not static_failures
                    and reason_ok
                    and ce_ok
                    and not solver_invoked
                )
                else "FAIL"
            )

        results.append(
            {
                "test_id": mut_id,
                "mutation": spec["desc"],
                "expected_decision": spec["expected_decision"],
                "expected_reasons": spec["expected_reasons"],
                "actual_gate_decision": actual_gate,
                "psir_sha256": actual_psir_sha,
                "mir_schema_status": str01.status.value if str01 else "N/A",
                "static_failures": static_failures,
                "soundness_status": frm01.status.value if frm01 else "N/A",
                "completeness_status": frm02.status.value if frm02 else "N/A",
                "objective_preference_status": frm05.status.value if frm05 else "N/A",
                "objective_value_status": frm06.status.value if frm06 else "N/A",
                "vacuity_status": frm07.status.value if frm07 else "N/A",
                "vacuity_details": (
                    {
                        "feasible_region_empty": frm07.evidence.get("feasible_region_empty"),
                        "preference_vacuous": frm07.evidence.get("preference_vacuous"),
                    }
                    if frm07 and frm07.evidence
                    else {}
                ),
                "z3_logic": ", ".join(logics) if logics else "N/A",
                "smt_results": {
                    "PO-SOUND": _extract_smt_result(frm01),
                    "PO-COMP": _extract_smt_result(frm02),
                    "PO-OBJ-PREF": _extract_smt_result(frm05),
                    "PO-OBJ-VAL": _extract_smt_result(frm06),
                    "DIAG-VAC": _extract_smt_result(frm07),
                },
                "counterexample_validation": ce_validation,
                "runtime_ms": runtime_ms,
                "solver_invoked": solver_invoked,
                "solver_summary": solver_summary,
                "gate_reasons": report.gate.reasons,
                "verdict": verdict,
            }
        )

    # Compute exact evaluation metrics (never hide INCONCLUSIVE inside rejection!)
    equiv_cases = [r for r in results if r["expected_decision"] == "ACCEPT"]
    fault_cases = [r for r in results if r["expected_decision"] == "REJECT"]

    true_acceptance = sum(1 for r in equiv_cases if r["actual_gate_decision"] == "PASSED_FORMALLY_VERIFIED")
    false_rejection = sum(1 for r in equiv_cases if r["actual_gate_decision"] == "FAILED")
    true_rejection = sum(1 for r in fault_cases if r["actual_gate_decision"] == "FAILED")
    false_acceptance = sum(1 for r in fault_cases if r["actual_gate_decision"] == "PASSED_FORMALLY_VERIFIED")
    inconclusive_total = sum(1 for r in results if r["actual_gate_decision"] == "INCONCLUSIVE")
    inconclusive_equiv = sum(1 for r in equiv_cases if r["actual_gate_decision"] == "INCONCLUSIVE")
    inconclusive_fault = sum(1 for r in fault_cases if r["actual_gate_decision"] == "INCONCLUSIVE")

    total_ce_checked = sum(r["counterexample_validation"]["checked_count"] for r in results)
    total_ce_valid = sum(
        sum(1 for d in r["counterexample_validation"]["details"].values() if d["valid"])
        for r in results
    )

    metrics = {
        "total_cases": len(results),
        "equivalent_cases": len(equiv_cases),
        "faulty_cases": len(fault_cases),
        "true_acceptance": true_acceptance,
        "true_rejection": true_rejection,
        "false_acceptance": false_acceptance,
        "false_rejection": false_rejection,
        "inconclusive_count": inconclusive_total,
        "inconclusive_on_equivalent": inconclusive_equiv,
        "inconclusive_on_faulty": inconclusive_fault,
        "inconclusive_rate": round(inconclusive_total / len(results), 4),
        "false_acceptance_rate": round(false_acceptance / len(fault_cases), 4),
        "false_rejection_rate": round(false_rejection / len(equiv_cases), 4),
        "mutation_score": round(true_rejection / len(fault_cases), 4),
        "counterexamples_checked": total_ce_checked,
        "counterexamples_valid": total_ce_valid,
        "counterexample_validity_rate": round(total_ce_valid / total_ce_checked, 4) if total_ce_checked else 1.0,
        "solver_gate_bypass_count": solver_gate_bypass_count,
        "psir_hash_immutable": psir_hash_immutable,
        "average_verification_runtime_ms": round(sum(r["runtime_ms"] for r in results) / len(results), 2),
    }

    payload = {
        "psir_sha256_locked": locked_psir_sha,
        "metrics": metrics,
        "cases": results,
    }
    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


if __name__ == "__main__":
    data = run_adversarial_suite()
    print(json.dumps(data["metrics"], indent=2))
    print("\n--- PER-CASE SUMMARY ---")
    for c in data["cases"]:
        print(
            f"{c['test_id']} | exp={c['expected_decision']:6s} | act={c['actual_gate_decision']:24s} "
            f"| S={c['soundness_status']:6s} C={c['completeness_status']:6s} P={c['objective_preference_status']:6s} "
            f"V={c['vacuity_status']:6s} | logic={c['z3_logic']:7s} | solver={str(c['solver_invoked']):5s} "
            f"| ce={c['counterexample_validation']['all_valid']} | {c['runtime_ms']:6.1f}ms | verdict={c['verdict']}"
        )
        if c["solver_summary"] and c["test_id"] in ("M01", "M17", "M18"):
            print(f"    solver_summary({c['test_id']}): {c['solver_summary']}")
        if c["verdict"] != "PASS":
            print(f"    DETAIL({c['test_id']}): static_fail={c['static_failures']}, reasons={c['gate_reasons']}")

