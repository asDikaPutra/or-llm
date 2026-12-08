"""Structured schemas, enums, and canonical hashing helpers for PSVE (Phase 5)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from mmve.types import sha256_canonical_json


class PSVRuleStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"
    UNSUPPORTED = "UNSUPPORTED"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class PSVSeverity(StrEnum):
    BLOCKING = "BLOCKING"
    CLARIFICATION = "CLARIFICATION"
    DIAGNOSTIC = "DIAGNOSTIC"
    ADVISORY = "ADVISORY"


class SpecValidationStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"
    UNSUPPORTED = "UNSUPPORTED"


class FeasibilityDiagStatus(StrEnum):
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"


class BoundednessDiagStatus(StrEnum):
    BOUNDED = "BOUNDED"
    UNBOUNDED = "UNBOUNDED"
    NOT_APPLICABLE = "NOT_APPLICABLE"
    UNKNOWN = "UNKNOWN"


class CardinalityDiagStatus(StrEnum):
    MULTIPLE = "MULTIPLE"
    SINGLETON = "SINGLETON"
    EMPTY = "EMPTY"
    UNKNOWN = "UNKNOWN"


class ConfirmationStatus(StrEnum):
    CONFIRMED = "CONFIRMED"
    PENDING = "PENDING"
    INVALIDATED = "INVALIDATED"


class PSVEGateAction(StrEnum):
    ALLOW_TO_MMVE = "ALLOW_TO_MMVE"
    ALLOW_TO_MMVE_WITH_MANUAL_AUDIT = "ALLOW_TO_MMVE_WITH_MANUAL_AUDIT"
    BLOCK_UNSUPPORTED = "BLOCK_UNSUPPORTED"
    REPAIR_EXTRACTOR = "REPAIR_EXTRACTOR"
    RECONFIRM_REQUIRED = "RECONFIRM_REQUIRED"
    CLARIFY_OR_CONFIRM = "CLARIFY_OR_CONFIRM"
    ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM = "ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM"
    MANUAL_REVIEW_REQUIRED = "MANUAL_REVIEW_REQUIRED"


class PSVRuleResult(BaseModel):
    """Structured outcome of a single PSVE module (PSV-01..PSV-10)."""

    rule_id: str
    module: str
    severity: PSVSeverity
    status: PSVRuleStatus
    elapsed_ms: float = 0.0
    evidence: dict[str, Any] = Field(default_factory=dict)


class MathematicalDiagnostics(BaseModel):
    """Dimension 2 of PSVE Gate: intrinsic mathematical properties of PSIR (separate from correctness)."""

    feasibility: FeasibilityDiagStatus = FeasibilityDiagStatus.UNKNOWN
    boundedness: BoundednessDiagStatus = BoundednessDiagStatus.UNKNOWN
    cardinality_hint: CardinalityDiagStatus = CardinalityDiagStatus.UNKNOWN
    conflict_mus: list[str] = Field(default_factory=list)
    mus_minimality_verified: bool | None = None
    implied_finite_bounds: dict[str, dict[str, bool]] = Field(default_factory=dict)
    feasible_witness: dict[str, Any] | None = None
    second_feasible_witness: dict[str, Any] | None = None


class PSVEExplanationCard(BaseModel):
    """Deterministic back-translation and Z3-synthesized concrete business examples (PSV-09)."""

    rendered_spec_markdown: str
    concrete_examples: list[dict[str, Any]] = Field(default_factory=list)
    explanation_sha256: str = ""


class PSVEGateDecision(BaseModel):
    """3-dimensional fail-closed PSVE Gate decision."""

    specification_validation: SpecValidationStatus
    mathematical_diagnostics: MathematicalDiagnostics
    user_confirmation: ConfirmationStatus
    gate_action: PSVEGateAction
    can_proceed_to_mmve: bool
    evidence_level: str
    reasons: list[str] = Field(default_factory=list)


class PSVEReport(BaseModel):
    """Complete auditable PSVE verification report."""

    psve_version: str = "0.1.0"
    corpus_sha256: str
    psir_sha256: str
    report_sha256: str
    rules: list[PSVRuleResult]
    diagnostics: MathematicalDiagnostics
    pending_assumptions: list[str] = Field(default_factory=list)
    unresolved_questions: list[dict[str, Any]] = Field(default_factory=list)
    explanation: PSVEExplanationCard | None = None
    gate: PSVEGateDecision


def compute_corpus_sha256(sources: list[dict[str, Any]]) -> str:
    """Compute canonical SHA-256 over the sorted list of source IDs and content hashes."""
    canonical_entries = [
        {"source_id": str(s.get("source_id", "")), "source_sha256": str(s.get("source_sha256", ""))}
        for s in sorted(sources, key=lambda item: str(item.get("source_id", "")))
    ]
    return sha256_canonical_json(canonical_entries)


def compute_report_sha256_for_confirmation(
    *,
    corpus_sha256: str,
    psir_sha256: str,
    rules_pre_confirmation: list[PSVRuleResult],
    diagnostics: MathematicalDiagnostics,
    pending_assumptions: list[str],
    unresolved_questions: list[dict[str, Any]],
) -> str:
    """Compute deterministic SHA-256 of the pre-confirmation PSVE findings bound by ConfirmationRecord.

    Excludes runtime timings and PSV-10 itself so confirmation binds the exact verification
    substance without circularity.
    """
    payload = {
        "corpus_sha256": corpus_sha256,
        "psir_sha256": psir_sha256,
        "rules": [
            {
                "rule_id": r.rule_id,
                "status": r.status.value,
                "severity": r.severity.value,
                "evidence": r.evidence,
            }
            for r in rules_pre_confirmation
            if r.rule_id != "PSV-10"
        ],
        "diagnostics": {
            "feasibility": diagnostics.feasibility.value,
            "boundedness": diagnostics.boundedness.value,
            "cardinality_hint": diagnostics.cardinality_hint.value,
            "conflict_mus": diagnostics.conflict_mus,
            "mus_minimality_verified": diagnostics.mus_minimality_verified,
        },
        "pending_assumptions": sorted(pending_assumptions),
        "unresolved_questions": unresolved_questions,
    }
    return sha256_canonical_json(payload)
