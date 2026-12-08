"""Problem Specification Verification Engine (PSVE) — deterministic, LLM-independent verification of PSIR against user requirements."""

from mmve.psve.engine import confirm_psve_specification, verify_problem_specification
from mmve.psve.gate import build_confirmation_record, evaluate_psve_gate
from mmve.psve.handoff import (
    PSVEConfirmedHandoff,
    PSVEHandoffError,
    build_locked_source_corpus,
    build_psve_handoff,
    build_psve_repair_feedback,
    verify_psve_handoff,
)
from mmve.psve.schemas import (
    BoundednessDiagStatus,
    CardinalityDiagStatus,
    ConfirmationStatus,
    FeasibilityDiagStatus,
    MathematicalDiagnostics,
    PSVEExplanationCard,
    PSVEGateAction,
    PSVEGateDecision,
    PSVEReport,
    PSVRuleResult,
    PSVRuleStatus,
    PSVSeverity,
    SpecValidationStatus,
    compute_corpus_sha256,
)

__all__ = [
    "BoundednessDiagStatus",
    "CardinalityDiagStatus",
    "ConfirmationStatus",
    "FeasibilityDiagStatus",
    "MathematicalDiagnostics",
    "PSVEConfirmedHandoff",
    "PSVEExplanationCard",
    "PSVEGateAction",
    "PSVEGateDecision",
    "PSVEHandoffError",
    "PSVEReport",
    "PSVRuleResult",
    "PSVRuleStatus",
    "PSVSeverity",
    "SpecValidationStatus",
    "build_confirmation_record",
    "build_locked_source_corpus",
    "build_psve_handoff",
    "build_psve_repair_feedback",
    "compute_corpus_sha256",
    "confirm_psve_specification",
    "evaluate_psve_gate",
    "verify_problem_specification",
    "verify_psve_handoff",
]
