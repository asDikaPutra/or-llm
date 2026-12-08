"""Edge-case tests: timeout/UNKNOWN safety, ENCODING_MISMATCH, vacuity, epigraph Regime 2, open-slot zero-order, and metamorphic invariants."""

from __future__ import annotations

import copy
from fractions import Fraction
import json
from pathlib import Path

from mmve import (
    BackendResult,
    GateDecision,
    GatePolicy,
    RuleStatus,
    register_oracle,
    register_psir_smt_encoder,
    verify_candidate,
)
from mmve.formal.smt_encoder import EncodedPSIR, smt_and, smt_rational, smt_sym_name
from mmve.types import parse_rational


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = REPO_ROOT / "fixtures" / "problem_spec"
VERIFICATION_SPEC = json.loads((SPEC_DIR / "verification.json").read_text(encoding="utf-8"))


class _TimeoutFakeBackend:
    """Stub backend simulating solver timeout / UNKNOWN."""

    def solve(self, *, logic, smt2_body, symbols, limits) -> BackendResult:
        return BackendResult(
            status="timeout",
            backend="fake_timeout",
            version="0.0",
            logic=logic,
            smt2_sha256="0" * 64,
            elapsed_ms=float(limits.timeout_ms),
            reason_unknown="simulated timeout",
        )


class _BogusSatFakeBackend:
    """Stub backend returning a bogus SAT model that is actually feasible in both P and M."""

    def solve(self, *, logic, smt2_body, symbols, limits) -> BackendResult:
        # Return (5/2, 5/2) for production: feasible in both P and M, so PO-SOUND re-validation MUST fail!
        model = {name: Fraction(5, 2) for name, _ in symbols}
        return BackendResult(
            status="sat",
            backend="fake_bogus_sat",
            version="0.0",
            logic=logic,
            smt2_sha256="1" * 64,
            elapsed_ms=1.0,
            model=model,
        )


def test_timeout_unknown_never_promoted_to_passed_even_when_behavioral_passes() -> None:
    profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "production_fixed")
    report = verify_candidate(
        psir=SPEC_DIR / profile["problem"]["file"],
        mir=REPO_ROOT / profile["candidate"]["file"],
        decision_mapping=profile["decision_mapping"],
        checks=profile["checks"],
        cases=profile["cases"],
        preferences=profile["preferences"],
        backend=_TimeoutFakeBackend(),
        policy=GatePolicy.STRICT_FORMAL,
    )
    rmap = report.rule_map()
    assert rmap["BEH-01"].status == RuleStatus.PASSED
    assert rmap["BEH-02"].status == RuleStatus.PASSED
    assert rmap["FRM-01"].status == RuleStatus.INCONCLUSIVE
    assert report.gate.decision == GateDecision.INCONCLUSIVE
    assert report.gate.evidence_level == "testing_only"


def test_behavioral_diagnostic_policy_never_claims_formally_verified() -> None:
    profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "production_fixed")
    report = verify_candidate(
        psir=SPEC_DIR / profile["problem"]["file"],
        mir=REPO_ROOT / profile["candidate"]["file"],
        decision_mapping=profile["decision_mapping"],
        checks=profile["checks"],
        cases=profile["cases"],
        preferences=profile["preferences"],
        run_formal=False,
        policy=GatePolicy.BEHAVIORAL_DIAGNOSTIC,
    )
    assert report.gate.decision == GateDecision.INCONCLUSIVE
    assert report.gate.evidence_level == "testing_only"


def test_bogus_sat_model_caught_by_revalidation_as_encoding_mismatch() -> None:
    profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "production_fixed")
    report = verify_candidate(
        psir=SPEC_DIR / profile["problem"]["file"],
        mir=REPO_ROOT / profile["candidate"]["file"],
        decision_mapping=profile["decision_mapping"],
        checks=profile["checks"],
        backend=_BogusSatFakeBackend(),
        run_behavioral=False,
    )
    rmap = report.rule_map()
    assert rmap["FRM-01"].status == RuleStatus.INCONCLUSIVE
    assert rmap["FRM-01"].evidence["error_code"] == "ENCODING_MISMATCH"
    assert report.gate.decision == GateDecision.INCONCLUSIVE


def test_infeasible_specification_and_matching_mir_surface_vacuity_warning() -> None:
    """Infeasible spec (d1=10, s0=1, C1=5) with matching MIR: sound & complete, but vacuity flagged."""
    inv_psir = json.loads((SPEC_DIR / "inventory.json").read_text(encoding="utf-8"))
    inv_mir = json.loads((REPO_ROOT / "fixtures" / "mir" / "valid" / "inventory.json").read_text(encoding="utf-8"))
    inv_profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "inventory_fixed")

    inv_psir["data"]["demand_kg"]["P1"] = "10"
    for p in inv_mir["parameters"]:
        if p["id"] == "demand":
            for rec in p["values"]:
                if rec["key"] == ["P1"]:
                    rec["value"] = "10"

    report = verify_candidate(
        psir=inv_psir,
        mir=inv_mir,
        decision_mapping=inv_profile["decision_mapping"],
        checks=inv_profile["checks"],
        run_behavioral=False,
    )
    assert report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
    assert report.vacuity.feasible_region_empty is True
    assert any("VACUITY_WARNING" in w for w in report.vacuity.warnings)


def test_open_slot_with_zero_order_inventory_instance() -> None:
    """Manual model test closing the traceability.md gap: open slot with q=0 still pays setup cost."""
    inv_psir = json.loads((SPEC_DIR / "inventory.json").read_text(encoding="utf-8"))
    inv_mir = json.loads((REPO_ROOT / "fixtures" / "mir" / "valid" / "inventory.json").read_text(encoding="utf-8"))
    inv_profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "inventory_fixed")

    # Increase initial stock to 4 so P1 can satisfy demand=3 with order_kg[P1]=0 even if slot_open[P1]=1
    inv_psir["data"]["initial_stock_kg"] = "4"
    for p in inv_mir["parameters"]:
        if p["id"] == "initial_stock":
            p["values"][0]["value"] = "4"

    cases = [
        {
            "id": "open_slot_zero_order",
            "decision": {"order_kg": {"P1": "0", "P2": "3"}, "slot_open": {"P1": "1", "P2": "1"}},
            # P1: stock=4+0-3=1, setup=5000, hold=1000. P2: stock=1+3-4=0, setup=6000, buy=6000. Total=18000.
        }
    ]
    report = verify_candidate(
        psir=inv_psir,
        mir=inv_mir,
        decision_mapping=inv_profile["decision_mapping"],
        checks=inv_profile["checks"],
        cases=cases,
    )
    assert report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
    assert report.rule_map()["BEH-01"].status == RuleStatus.PASSED
    assert report.rule_map()["BEH-02"].status == RuleStatus.PASSED


def test_epigraph_regime2_manual_model_valid_and_invalid() -> None:
    """Manual Regime 2 (epigraph) test: min |x - 2| for 0 <= x <= 5 via auxiliary t >= x-2, t >= 2-x."""
    contract_name = "abs_dev_epigraph_test"

    def _oracle_abs_dev(data, decision):
        x = parse_rational(decision["x"]["v"])
        lo, hi = parse_rational(data["lo"]), parse_rational(data["hi"])
        target = parse_rational(data["target"])
        checks = {"in_bounds": lo <= x <= hi}
        if not checks["in_bounds"]:
            return checks, None, {}
        return checks, abs(x - target), {}

    def _smt_abs_dev(psir, prefix):
        data = psir["data"]
        x = smt_sym_name(f"{prefix}x", "x", ("v",))
        lo = smt_rational(parse_rational(data["lo"]))
        hi = smt_rational(parse_rational(data["hi"]))
        tgt = smt_rational(parse_rational(data["target"]))
        diff = f"(- {x} {tgt})"
        obj = f"(ite (>= {diff} 0.0) {diff} (- {diff}))"
        return EncodedPSIR(
            decision_symbols={("x", ("v",)): x},
            feasibility_formula=smt_and([f"(>= {x} {lo})", f"(<= {x} {hi})"]),
            objective_term=obj,
        )

    register_oracle(contract_name, _oracle_abs_dev)
    register_psir_smt_encoder(contract_name, _smt_abs_dev)

    psir = {
        "problem_spec_version": "0.1.0",
        "problem_id": "abs_dev",
        "revision": 1,
        "contract": contract_name,
        "scope": {"instance_id": "abs_dev_1", "mode": "fixed_instance", "description": "min |x-2|", "exclusions": []},
        "baseline": {"status": "confirmed", "authority": "test_author"},
        "sources": [{"id": "s1", "kind": "manual"}],
        "assumptions": [{"id": "A1", "statement": "Continuous x", "status": "confirmed", "source_ids": ["s1"]}],
        "open_questions": [],
        "data": {"axes_v": ["v"], "lo": "0", "hi": "5", "target": "2"},
        "data_provenance": [{"pointer": "/data/target", "source_id": "s1", "transformation": "direct"}],
        "decision_space": [{"id": "x", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/axes_v"]}],
        "observations": [],
        "requirements": [{"id": "R-BOUNDS", "rule": "in_bounds", "statement": "0 <= x <= 5", "source_ids": ["s1"]}],
        "objective": {
            "id": "OBJ-ABS",
            "metric": "abs_dev",
            "direction": "min",
            "unit": "one",
            "require_reported_value": True,
            "statement": "Minimize |x - 2|",
            "source_ids": ["s1"],
        },
    }

    mir_valid = {
        "mir_version": "0.1.0",
        "model_id": "abs_dev_epigraph",
        "base_units": [],
        "sets": [{"id": "items", "members": ["v"]}],
        "parameters": [],
        "variables": [
            {
                "id": "x",
                "for_each": [{"set": "items", "as": ["i"]}],
                "unit": {},
                "domain": "real",
                "lower": {"op": "literal", "value": "0", "unit": {}},
                "upper": {"op": "literal", "value": "5", "unit": {}},
            },
            {"id": "t", "for_each": [], "unit": {}, "domain": "real"},
        ],
        "constraints": [
            {
                "id": "epi_pos",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "variable", "id": "t", "indices": []},
                "right": {
                    "op": "add",
                    "args": [
                        {"op": "variable", "id": "x", "indices": [{"member": "v"}]},
                        {"op": "literal", "value": "-2", "unit": {}},
                    ],
                },
            },
            {
                "id": "epi_neg",
                "for_each": [],
                "relation": "ge",
                "left": {"op": "variable", "id": "t", "indices": []},
                "right": {
                    "op": "add",
                    "args": [
                        {"op": "literal", "value": "2", "unit": {}},
                        {"op": "neg", "arg": {"op": "variable", "id": "x", "indices": [{"member": "v"}]}},
                    ],
                },
            },
        ],
        "objective": {"id": "objective", "sense": "min", "expression": {"op": "variable", "id": "t", "indices": []}},
    }

    mapping = [
        {"field": "x", "variable": "x", "mode": "direct"},
        {"variable": "t", "mode": "auxiliary"},
    ]

    rep_valid = verify_candidate(
        psir=psir,
        mir=mir_valid,
        decision_mapping=mapping,
        objective_regime="epigraph",
        run_behavioral=False,
    )
    assert rep_valid.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
    assert rep_valid.rule_map()["FRM-02"].evidence["strategy"] == "quantified_qe"
    assert rep_valid.rule_map()["FRM-05"].status == RuleStatus.PASSED

    # Break epigraph by dropping epi_neg -> t can be negative for x < 2 -> PO-OBJ-EPI-BOUND fails!
    mir_broken = copy.deepcopy(mir_valid)
    mir_broken["constraints"].pop(1)
    rep_broken = verify_candidate(
        psir=psir,
        mir=mir_broken,
        decision_mapping=mapping,
        objective_regime="epigraph",
        run_behavioral=False,
    )
    assert rep_broken.gate.decision == GateDecision.FAILED
    assert rep_broken.rule_map()["FRM-05"].status == RuleStatus.FAILED
    assert rep_broken.rule_map()["FRM-05"].evidence["disagreement"] == "epigraph_bound_violated"


def test_metamorphic_redundant_constraint_and_additive_shift_without_reported_value() -> None:
    """MR-5 (redundant constraint) and MR-3 (additive constant when require_reported_value=false) do not cause false rejection."""
    prod_psir = json.loads((SPEC_DIR / "production.json").read_text(encoding="utf-8"))
    prod_mir = json.loads((REPO_ROOT / "fixtures" / "mir" / "valid" / "production.json").read_text(encoding="utf-8"))
    prod_profile = next(p for p in VERIFICATION_SPEC["profiles"] if p["id"] == "production_fixed")

    # Add redundant constraint x_A + x_B <= 7 (implied by u_A=3, u_B=4)
    prod_mir["constraints"].append(
        {
            "id": "redundant_total",
            "for_each": [],
            "relation": "le",
            "left": {
                "op": "add",
                "args": [
                    {"op": "variable", "id": "production_kg", "indices": [{"member": "A"}]},
                    {"op": "variable", "id": "production_kg", "indices": [{"member": "B"}]},
                ],
            },
            "right": {"op": "literal", "value": "7", "unit": {"kg": 1}},
        }
    )
    # Add constant +500 to objective and set require_reported_value = False
    prod_psir["objective"]["require_reported_value"] = False
    prod_mir["objective"]["expression"] = {
        "op": "add",
        "args": [
            prod_mir["objective"]["expression"],
            {"op": "literal", "value": "500", "unit": {"idr": 1}},
        ],
    }

    report = verify_candidate(
        psir=prod_psir,
        mir=prod_mir,
        decision_mapping=prod_profile["decision_mapping"],
        checks=prod_profile["checks"],
        cases=prod_profile["cases"],
        preferences=prod_profile["preferences"],
    )
    assert report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED
    assert report.rule_map()["FRM-05"].status == RuleStatus.PASSED
    assert report.rule_map()["FRM-06"].status == RuleStatus.NOT_APPLICABLE


def test_persistent_z3_backend_auto_respawns_after_worker_termination() -> None:
    """Verify persistent isolated Z3 worker cleanly recovers after kill/close."""
    from mmve import ResourceLimits, Z3SubprocessBackend

    with Z3SubprocessBackend(persistent=True) as backend:
        smt = "(declare-const x Real)\n(assert (= x (/ 3 2)))"
        r1 = backend.solve(logic="QF_LRA", smt2_body=smt, symbols=[("x", "Real")], limits=ResourceLimits(timeout_ms=3000))
        assert r1.status == "sat" and r1.model["x"] == Fraction(3, 2)

        # Simulate unexpected worker death and confirm clean respawn on next query
        backend.close()
        r2 = backend.solve(logic="QF_LRA", smt2_body=smt, symbols=[("x", "Real")], limits=ResourceLimits(timeout_ms=3000))
        assert r2.status == "sat" and r2.model["x"] == Fraction(3, 2)

