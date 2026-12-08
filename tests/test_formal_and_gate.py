"""End-to-end MMVE formal verification, gate, mutation detection, and 3-way differential audit tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mmve import (
    GateDecision,
    RuleStatus,
    apply_json_patch,
    evaluate_psir_decision,
    verify_candidate,
)
from mmve.formal.backend import ResourceLimits, Z3SubprocessBackend
from mmve.formal.smt_encoder import PSIR_SMT_ENCODERS, smt_and, smt_rational
from mmve.types import parse_rational


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC_DIR = REPO_ROOT / "fixtures" / "problem_spec"
VERIFICATION_SPEC = json.loads((SPEC_DIR / "verification.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("profile", VERIFICATION_SPEC["profiles"], ids=[p["id"] for p in VERIFICATION_SPEC["profiles"]])
def test_baseline_candidates_pass_formally_verified(profile: dict) -> None:
    report = verify_candidate(
        psir=SPEC_DIR / profile["problem"]["file"],
        mir=REPO_ROOT / profile["candidate"]["file"],
        decision_mapping=profile["decision_mapping"],
        checks=profile["checks"],
        cases=profile["cases"],
        preferences=profile["preferences"],
        profile_id=profile["id"],
    )
    rmap = report.rule_map()
    assert report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED, report.model_dump_json(indent=2)
    assert report.gate.evidence_level == "formal_proof"
    assert report.vacuity.feasible_region_empty is False
    assert report.vacuity.preference_vacuous is False

    assert rmap["FRM-01"].status == RuleStatus.PASSED
    assert rmap["FRM-02"].status == RuleStatus.PASSED
    assert rmap["FRM-05"].status == RuleStatus.PASSED
    assert rmap["FRM-06"].status == RuleStatus.PASSED
    assert rmap["FRM-07"].status == RuleStatus.PASSED

    if profile["id"] == "inventory_fixed":
        assert rmap["FRM-02"].evidence["strategy"] == "triangular_witness"
        assert rmap["FRM-03"].status == RuleStatus.PASSED
        assert rmap["FRM-04"].status == RuleStatus.PASSED
    else:
        assert rmap["FRM-02"].evidence["strategy"] == "direct_qf"
        assert rmap["FRM-03"].status == RuleStatus.NOT_APPLICABLE
        assert rmap["FRM-04"].status == RuleStatus.NOT_APPLICABLE

    # Verify JSON report serialization round-trip
    dumped = report.model_dump_json()
    assert profile["candidate"]["model_id"] in dumped


EXPECTED_MUTATION_FORMAL_FAILURES = {
    "widen_limit_A": {"FRM-01"},
    "tighten_limit_A": {"FRM-02"},
    "shift_reported_margin": {"FRM-06"},
    "relax_binary_assign": {"FRM-01"},
    "drop_activation": {"FRM-01"},
    "reverse_goal": {"FRM-05"},
    "drop_second_balance": {"FRM-01", "FRM-03", "FRM-04", "FRM-06"},
}


def _iter_mutations():
    for profile in VERIFICATION_SPEC["profiles"]:
        for mut in profile["mutations"]:
            yield pytest.param(profile, mut, id=f"{profile['id']}::{mut['id']}")


@pytest.mark.parametrize("profile,mutation", list(_iter_mutations()))
def test_all_phase3_mutations_detected_with_revalidated_counterexamples(profile: dict, mutation: dict) -> None:
    mir_doc = json.loads((REPO_ROOT / profile["candidate"]["file"]).read_text(encoding="utf-8"))
    mutated_mir = apply_json_patch(mir_doc, mutation["edit"])

    explicit_obs = None
    if "candidate_observations" in mutation and "case" in mutation:
        explicit_obs = {mutation["case"]: mutation["candidate_observations"]}

    report = verify_candidate(
        psir=SPEC_DIR / profile["problem"]["file"],
        mir=mutated_mir,
        decision_mapping=profile["decision_mapping"],
        checks=profile["checks"],
        cases=profile["cases"],
        preferences=profile["preferences"],
        explicit_candidate_observations=explicit_obs,
        profile_id=f"{profile['id']}::{mutation['id']}",
    )
    rmap = report.rule_map()
    assert report.gate.decision == GateDecision.FAILED

    expected_failed = EXPECTED_MUTATION_FORMAL_FAILURES[mutation["id"]]
    actual_failed = {rid for rid in ("FRM-01", "FRM-02", "FRM-03", "FRM-04", "FRM-05", "FRM-06") if rmap[rid].status == RuleStatus.FAILED}
    assert expected_failed.issubset(actual_failed), f"Expected {expected_failed}, got {actual_failed}"

    # Verify every failed formal obligation produced a re-validated exact counterexample
    for rid in expected_failed:
        assert rmap[rid].evidence.get("revalidated") is True

    # Special semantic assertions from docs/mathematical_correctness.md §6.2:
    if mutation["id"] == "shift_reported_margin":
        # Preference order & ties are STILL preserved even though reported value fails!
        assert rmap["FRM-05"].status == RuleStatus.PASSED
        assert rmap["FRM-06"].status == RuleStatus.FAILED
    if mutation["id"] == "reverse_goal":
        # Raw objective value is unchanged, while preference order fails!
        assert rmap["FRM-06"].status == RuleStatus.PASSED
        assert rmap["FRM-05"].status == RuleStatus.FAILED


@pytest.mark.parametrize("profile", VERIFICATION_SPEC["profiles"], ids=[p["id"] for p in VERIFICATION_SPEC["profiles"]])
def test_differential_audit_psir_smt_encoder_matches_procedural_oracle(profile: dict) -> None:
    """Three-way audit: verify PSIR SMT-LIB encoding agrees with procedural oracle on all 21 cases."""
    psir = json.loads((SPEC_DIR / profile["problem"]["file"]).read_text(encoding="utf-8"))
    enc = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    backend = Z3SubprocessBackend()

    for case in profile["cases"]:
        oracle_res = evaluate_psir_decision(psir, case["decision"])
        fix_clauses = []
        for fdef in psir["decision_space"]:
            fid = fdef["id"]
            if fdef["shape"] == "total_map":
                for k, v in case["decision"][fid].items():
                    fix_clauses.append(f"(= {enc.decision_symbols[(fid, (k,))]} {smt_rational(parse_rational(v))})")
            elif fdef["shape"] == "sparse_tuple":
                provided = {tuple(r["key"]): parse_rational(r["value"]) for r in case["decision"][fid]}
                for coord, sym in enc.decision_symbols.items():
                    if coord[0] == fid:
                        val = provided.get(coord[1], parse_rational("0"))
                        fix_clauses.append(f"(= {sym} {smt_rational(val)})")

        decls = "\n".join(f"(declare-const {s} Real)" for s in sorted(enc.decision_symbols.values()))
        body = decls + f"\n(assert {smt_and(fix_clauses)})\n(assert {enc.feasibility_formula})"
        smt_res = backend.solve(
            logic="QF_LRA",
            smt2_body=body,
            symbols=[(s, "Real") for s in sorted(enc.decision_symbols.values())],
            limits=ResourceLimits(timeout_ms=5000),
        )
        assert (smt_res.status == "sat") == oracle_res.feasible, f"Encoder/oracle mismatch on {case['id']}"
