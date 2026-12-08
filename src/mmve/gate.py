"""Strict Verification Gate policy (docs/verification_rule_catalog.md §5).

Core safety invariant:
- UNKNOWN / timeout / unconfirmed PSIR / unsupported contract NEVER becomes PASSED.
- Behavioral tests passing without formal UNSAT NEVER becomes PASSED_FORMALLY_VERIFIED.
"""

from __future__ import annotations

from collections import Counter

from mmve.report import EvidenceSummary, GateSummary, RuleResult, VacuityFlags
from mmve.types import GateDecision, GatePolicy, RuleStatus, VerificationMethod


_STATIC_REQUIRED_RULES = {
    "PRE-01",
    "PRE-02",
    "PRE-03",
    "STR-01",
    "STR-02",
    "MATH-01",
    "MATH-02",
    "MATH-03",
    "MATH-04",
    "MATH-05",
    "MATH-06",
    "MATH-07",
    "MATH-08",
    "DIM-01",
    "DIM-02",
    "TRC-01",
    "TRC-02",
    "SEM-01",
    "SEM-02",
}

_FORMAL_REQUIRED_RULES = {
    "FRM-01",
    "FRM-02",
    "FRM-03",
    "FRM-04",
    "FRM-05",
    "FRM-06",
}


def summarize_evidence(rules: list[RuleResult]) -> EvidenceSummary:
    """Count rule statuses separately by verification method."""
    buckets: dict[VerificationMethod, Counter[str]] = {
        VerificationMethod.STATIC_DETERMINISTIC: Counter(),
        VerificationMethod.BEHAVIORAL_TEST: Counter(),
        VerificationMethod.FORMAL_SMT: Counter(),
    }
    for r in rules:
        if r.method in buckets:
            buckets[r.method][r.status.value] += 1
    return EvidenceSummary(
        static_deterministic=dict(buckets[VerificationMethod.STATIC_DETERMINISTIC]),
        behavioral_test=dict(buckets[VerificationMethod.BEHAVIORAL_TEST]),
        formal_smt=dict(buckets[VerificationMethod.FORMAL_SMT]),
    )


def evaluate_gate(
    rules: list[RuleResult],
    vacuity: VacuityFlags,
    *,
    policy: GatePolicy = GatePolicy.STRICT_FORMAL,
) -> GateSummary:
    """Compute the final gate decision from individual rule results."""
    by_id = {r.rule_id: r for r in rules}
    failed_ids = [r.rule_id for r in rules if r.status == RuleStatus.FAILED]
    if failed_ids:
        return GateSummary(
            policy=policy,
            decision=GateDecision.FAILED,
            evidence_level="rejected",
            reasons=[f"Failed rule(s): {', '.join(failed_ids)}"],
        )

    # Check static / precondition rules
    static_inconclusive = [
        rid
        for rid in sorted(_STATIC_REQUIRED_RULES)
        if rid in by_id and by_id[rid].status == RuleStatus.INCONCLUSIVE
    ]
    if static_inconclusive:
        return GateSummary(
            policy=policy,
            decision=GateDecision.INCONCLUSIVE,
            evidence_level="inconclusive",
            reasons=[f"Static/precondition rule(s) inconclusive: {', '.join(static_inconclusive)}"],
        )

    # Check formal obligations
    formal_present = [by_id[rid] for rid in sorted(_FORMAL_REQUIRED_RULES) if rid in by_id]
    formal_inconclusive = [r.rule_id for r in formal_present if r.status == RuleStatus.INCONCLUSIVE]
    formal_passed = [r.rule_id for r in formal_present if r.status == RuleStatus.PASSED]

    if policy == GatePolicy.BEHAVIORAL_DIAGNOSTIC:
        # Even in diagnostic mode, NEVER emit PASSED_FORMALLY_VERIFIED without formal proofs
        if formal_present and not formal_inconclusive and formal_passed:
            reasons = ["All applicable formal proof obligations proved UNSAT within scope."]
            if vacuity.warnings:
                reasons.extend(vacuity.warnings)
            return GateSummary(
                policy=policy,
                decision=GateDecision.PASSED_FORMALLY_VERIFIED,
                evidence_level="formal_proof",
                reasons=reasons,
            )
        return GateSummary(
            policy=policy,
            decision=GateDecision.INCONCLUSIVE,
            evidence_level="testing_only",
            reasons=[
                "Behavioral diagnostic checks passed without complete formal proofs; "
                "testing_only evidence cannot be promoted to PASSED_FORMALLY_VERIFIED."
            ],
        )

    # Default STRICT_FORMAL policy
    if formal_inconclusive:
        beh_passed = any(
            r.method == VerificationMethod.BEHAVIORAL_TEST and r.status == RuleStatus.PASSED
            for r in rules
        )
        return GateSummary(
            policy=policy,
            decision=GateDecision.INCONCLUSIVE,
            evidence_level="testing_only" if beh_passed else "inconclusive",
            reasons=[
                f"Formal obligation(s) inconclusive: {', '.join(formal_inconclusive)}. "
                "UNKNOWN/timeout is never promoted to PASSED."
            ],
        )

    if not formal_present or not formal_passed:
        beh_passed = any(
            r.method == VerificationMethod.BEHAVIORAL_TEST and r.status == RuleStatus.PASSED
            for r in rules
        )
        return GateSummary(
            policy=policy,
            decision=GateDecision.INCONCLUSIVE,
            evidence_level="testing_only" if beh_passed else "inconclusive",
            reasons=["Formal verification obligations were not executed or yielded no proof."],
        )

    # All required static & applicable formal obligations PASSED!
    reasons = ["All static rules and applicable formal proof obligations passed within fixed_instance scope."]
    if vacuity.warnings:
        reasons.extend(vacuity.warnings)
    return GateSummary(
        policy=policy,
        decision=GateDecision.PASSED_FORMALLY_VERIFIED,
        evidence_level="formal_proof",
        reasons=reasons,
    )
