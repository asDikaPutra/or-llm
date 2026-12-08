"""Problem Specification Verification Engine (PSVE) — deterministic, LLM-independent verification of PSIR against user requirements."""

from mmve.psve.engine import confirm_psve_specification, verify_problem_specification
from mmve.psve.gate import build_confirmation_record, evaluate_psve_gate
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
    "PSVEExplanationCard",
    "PSVEGateAction",
    "PSVEGateDecision",
    "PSVEReport",
    "PSVRuleResult",
    "PSVRuleStatus",
    "PSVSeverity",
    "SpecValidationStatus",
    "build_confirmation_record",
    "compute_corpus_sha256",
    "confirm_psve_specification",
    "evaluate_psve_gate",
    "verify_problem_specification",
]
