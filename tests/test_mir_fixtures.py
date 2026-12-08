"""Tests for MIR parser, schema validation, semantic analysis, dimensional checks, and canonical instantiation."""

from __future__ import annotations

from fractions import Fraction
import json
from pathlib import Path

import pytest

from mmve import ModelClass, RuleStatus, parse_mir_text, verify_mir_only


REPO_ROOT = Path(__file__).resolve().parents[1]
MIR_FIXTURES_DIR = REPO_ROOT / "fixtures" / "mir"
EXPECTATIONS = json.loads((MIR_FIXTURES_DIR / "expectations.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("entry", EXPECTATIONS, ids=[e["file"] for e in EXPECTATIONS])
def test_mir_fixture_matches_expectations(entry: dict) -> None:
    fixture_path = MIR_FIXTURES_DIR / entry["file"]
    parse_res, analysis_res, rules = verify_mir_only(fixture_path)
    rule_map = {r.rule_id: r for r in rules}

    if entry["schema"] == "invalid":
        assert not parse_res.schema_ok
        assert rule_map["STR-02"].status == RuleStatus.FAILED
        assert parse_res.issues[0].code == entry["error"]
        assert analysis_res is None
        return

    assert parse_res.parse_ok
    assert parse_res.schema_ok
    assert analysis_res is not None

    if entry["semantic"] == "valid":
        assert analysis_res.valid, f"Unexpected issues: {analysis_res.issues}"
        assert analysis_res.instance is not None
        assert analysis_res.instance.model_class == ModelClass(entry["model_class"])
        for rid in ("STR-01", "STR-02", "MATH-01", "MATH-02", "MATH-03", "MATH-04", "MATH-05", "MATH-06", "MATH-07", "MATH-08", "DIM-01", "DIM-02"):
            assert rule_map[rid].status == RuleStatus.PASSED
    else:
        assert not analysis_res.valid
        assert analysis_res.primary_error_code == entry["error"]


def test_canonical_instantiation_rows_match_mir_specification() -> None:
    # 1. production.json: 2 x_A + x_B - 8 <= 0 for machine
    _, prod_res, _ = verify_mir_only(MIR_FIXTURES_DIR / "valid" / "production.json")
    assert prod_res and prod_res.instance
    machine_row = next(c for c in prod_res.instance.constraints if c.id == "capacity_limit" and c.key == ("machine",))
    assert machine_row.relation == "le"
    assert machine_row.expr.constant == Fraction(-8)
    assert machine_row.expr.coeff_map() == {
        ("production_kg", ("A",)): Fraction(2),
        ("production_kg", ("B",)): Fraction(1),
    }

    # 2. shift_assignment.json: x_{A,morning} + x_{B,morning} - 1 = 0
    _, shift_res, _ = verify_mir_only(MIR_FIXTURES_DIR / "valid" / "shift_assignment.json")
    assert shift_res and shift_res.instance
    morning_row = next(c for c in shift_res.instance.constraints if c.id == "cover_shift" and c.key == ("morning",))
    assert morning_row.relation == "eq"
    assert morning_row.expr.constant == Fraction(-1)
    assert morning_row.expr.coeff_map() == {
        ("assign", ("A", "morning")): Fraction(1),
        ("assign", ("B", "morning")): Fraction(1),
    }

    # 3. inventory.json: q_1 - s_1 - 2 = 0 and q_2 - 4 y_2 <= 0
    _, inv_res, _ = verify_mir_only(MIR_FIXTURES_DIR / "valid" / "inventory.json")
    assert inv_res and inv_res.instance
    init_bal = next(c for c in inv_res.instance.constraints if c.id == "initial_balance")
    assert init_bal.relation == "eq"
    assert init_bal.expr.constant == Fraction(-2)
    assert init_bal.expr.coeff_map() == {
        ("order_kg", ("P1",)): Fraction(1),
        ("stock_kg", ("P1",)): Fraction(-1),
    }
    act_p2 = next(c for c in inv_res.instance.constraints if c.id == "order_when_open" and c.key == ("P2",))
    assert act_p2.relation == "le"
    assert act_p2.expr.constant == Fraction(0)
    assert act_p2.expr.coeff_map() == {
        ("order_kg", ("P2",)): Fraction(1),
        ("open_slot", ("P2",)): Fraction(-4),
    }

    # 4. integer_empty_sum.json: 0 = 1 row and objective 1/2 * free_integer
    _, empty_res, _ = verify_mir_only(MIR_FIXTURES_DIR / "valid" / "integer_empty_sum.json")
    assert empty_res and empty_res.instance
    assert empty_res.instance.model_class == ModelClass.IP
    assert len(empty_res.instance.constraints) == 1
    assert empty_res.instance.constraints[0].expr.constant == Fraction(-1)
    assert empty_res.instance.constraints[0].expr.is_constant()
    assert empty_res.instance.objective.expr.coeff_map() == {("free_integer", ()): Fraction(1, 2)}


def test_duplicate_json_keys_rejected_by_str01() -> None:
    raw = '{"mir_version": "0.1.0", "mir_version": "0.1.0"}'
    res = parse_mir_text(raw)
    assert not res.parse_ok
    assert res.issues[0].code == "MIR_SCHEMA"
    assert "Duplicate JSON object key" in res.issues[0].message


def test_unsupported_mir_version_returns_inconclusive() -> None:
    doc = json.loads((MIR_FIXTURES_DIR / "valid" / "production.json").read_text(encoding="utf-8"))
    doc["mir_version"] = "0.2.0"
    parse_res, analysis_res, rules = verify_mir_only(doc)
    rmap = {r.rule_id: r for r in rules}
    assert parse_res.unsupported_version
    assert analysis_res is None
    assert rmap["STR-02"].status == RuleStatus.INCONCLUSIVE
    assert rmap["MATH-01"].status == RuleStatus.INCONCLUSIVE


def test_additional_mir_error_codes_covered() -> None:
    base = {
        "mir_version": "0.1.0",
        "model_id": "err_test",
        "base_units": ["kg"],
        "sets": [{"id": "s", "members": ["A"]}],
        "parameters": [],
        "variables": [{"id": "x", "for_each": [{"set": "s", "as": ["i"]}], "unit": {"kg": 1}, "domain": "real"}],
        "constraints": [],
        "objective": {"id": "obj", "sense": "min", "expression": {"op": "literal", "value": "0", "unit": {"kg": 1}}},
    }

    # MIR_SYMBOL: unknown variable
    d_sym = json.loads(json.dumps(base))
    d_sym["objective"]["expression"] = {"op": "variable", "id": "missing_var", "indices": []}
    _, res_sym, _ = verify_mir_only(d_sym)
    assert res_sym and res_sym.primary_error_code == "MIR_SYMBOL"

    # MIR_UNIT_UNKNOWN
    d_unit = json.loads(json.dumps(base))
    d_unit["objective"]["expression"] = {"op": "literal", "value": "1", "unit": {"ton": 1}}
    _, res_unit, _ = verify_mir_only(d_unit)
    assert res_unit and res_unit.primary_error_code == "MIR_UNIT_UNKNOWN"

    # MIR_INDEX_ARITY
    d_arity = json.loads(json.dumps(base))
    d_arity["objective"]["expression"] = {"op": "variable", "id": "x", "indices": []}
    _, res_arity, _ = verify_mir_only(d_arity)
    assert res_arity and res_arity.primary_error_code == "MIR_INDEX_ARITY"

    # MIR_SET_MEMBER
    d_member = json.loads(json.dumps(base))
    d_member["sets"].append({"id": "pairs", "axes": ["s", "s"], "members": [["A", "Z"]]})
    _, res_member, _ = verify_mir_only(d_member)
    assert res_member and res_member.primary_error_code == "MIR_SET_MEMBER"
