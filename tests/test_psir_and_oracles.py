"""Tests for PSIR loading, PRE-01..03 preconditions, and independent domain oracles."""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path

import pytest

from mmve import (
    GateDecision,
    RuleStatus,
    UnconfirmedSpecificationError,
    compare_objective_preference,
    evaluate_psir_decision,
    load_psir_file,
    verify_candidate,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = REPO_ROOT / "fixtures" / "problem_spec"
VERIFICATION_SPEC = json.loads((SPEC_DIR / "verification.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("profile", VERIFICATION_SPEC["profiles"], ids=[p["id"] for p in VERIFICATION_SPEC["profiles"]])
def test_psir_preconditions_and_all_explicit_oracle_cases(profile: dict) -> None:
    psir_res = load_psir_file(SPEC_DIR / profile["problem"]["file"])
    assert psir_res.pre01_status == RuleStatus.PASSED
    assert psir_res.pre02_status == RuleStatus.PASSED
    assert psir_res.pre03_status == RuleStatus.PASSED
    assert psir_res.psir is not None

    evals = {}
    for case in profile["cases"]:
        res = evaluate_psir_decision(psir_res.psir, case["decision"])
        exp = case["expected"]
        assert res.feasible == exp["feasible"], f"Feasibility mismatch on {case['id']}"
        assert res.violations == exp["violations"], f"Violations mismatch on {case['id']}"
        if exp["objective"] is None:
            assert res.objective is None
        else:
            assert res.objective == Fraction(exp["objective"])
        for obs_name, obs_map in exp["observations"].items():
            assert res.observations[obs_name] == {k: Fraction(v) for k, v in obs_map.items()}
        evals[case["id"]] = res

    direction = psir_res.psir["objective"]["direction"]
    for pref in profile["preferences"]:
        left_obj = evals[pref["left"]].objective
        right_obj = evals[pref["right"]].objective
        assert left_obj is not None and right_obj is not None
        assert compare_objective_preference(direction, left_obj, right_obj) == pref["expected"]


def test_unconfirmed_psir_blocks_oracle_and_returns_inconclusive_gate() -> None:
    inv_psir = json.loads((SPEC_DIR / "inventory.json").read_text(encoding="utf-8"))
    draft_psir = copy.deepcopy(inv_psir)
    draft_psir["baseline"] = {"status": "draft"}
    draft_psir["open_questions"] = [
        {"id": "INV-Q1", "status": "open", "question": "Apakah pesanan tiba pada periode yang sama?"}
    ]

    with pytest.raises(UnconfirmedSpecificationError):
        evaluate_psir_decision(draft_psir, {"order_kg": {"P1": "2", "P2": "4"}, "slot_open": {"P1": "1", "P2": "1"}})

    inv_profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "inventory_fixed")
    report = verify_candidate(
        psir=draft_psir,
        mir=REPO_ROOT / inv_profile["candidate"]["file"],
        decision_mapping=inv_profile["decision_mapping"],
        checks=inv_profile["checks"],
        cases=inv_profile["cases"],
    )
    rmap = report.rule_map()
    assert rmap["PRE-02"].status == RuleStatus.INCONCLUSIVE
    assert rmap["FRM-01"].status == RuleStatus.INCONCLUSIVE
    assert report.gate.decision == GateDecision.INCONCLUSIVE


def test_unsupported_contract_returns_inconclusive_never_passed() -> None:
    prod_psir = json.loads((SPEC_DIR / "production.json").read_text(encoding="utf-8"))
    prod_psir["contract"] = "unknown_routing_contract"
    prod_profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "production_fixed")

    report = verify_candidate(
        psir=prod_psir,
        mir=REPO_ROOT / prod_profile["candidate"]["file"],
        decision_mapping=prod_profile["decision_mapping"],
        checks=prod_profile["checks"],
    )
    rmap = report.rule_map()
    assert rmap["PRE-03"].status == RuleStatus.INCONCLUSIVE
    assert report.gate.decision == GateDecision.INCONCLUSIVE
