"""Pydantic v2 contracts for Phase 8 LangChain/LangGraph LLM orchestration."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from mmve.report import VerificationReport
from mmve.types import GateDecision


class PipelineOutcomeStatus(StrEnum):
    VERIFIED = "VERIFIED"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"


class CandidateBundle(BaseModel):
    """Structured JSON output expected from the LLM MIR generator (zero executable code)."""

    model_config = ConfigDict(extra="forbid")

    mir: dict[str, Any]
    decision_mapping: list[dict[str, Any]]
    objective_regime: Literal["deterministic", "epigraph"] = "deterministic"
    objective_unit_scale: str = "1"
    rationale: str = ""


class DraftPSIRProposal(BaseModel):
    """Draft PSIR returned by the LLM requirement extractor (always forced to status='draft')."""

    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any]
    open_questions: list[dict[str, Any]] = Field(default_factory=list)
    unconfirmed_assumptions: list[dict[str, Any]] = Field(default_factory=list)
    ungrounded_numbers: list[dict[str, Any]] = Field(default_factory=list)
    guardrail_warnings: list[str] = Field(default_factory=list)
    detected_intent: str = "OPTIMIZATION_PROBLEM"
    trace_bundle: dict[str, Any] | None = None
    psve_report: Any | None = None
    source_corpus_sha256: str | None = None


class PSVEExtractionAttemptRecord(BaseModel):
    """Audit record for one PSVE-verified requirement extraction / repair attempt."""

    model_config = ConfigDict(extra="forbid")

    attempt: int
    psir_sha256: str | None = None
    specification_validation: str | None = None
    gate_action: str | None = None
    failed_rules: list[str] = Field(default_factory=list)
    parse_error: str | None = None
    repair_feedback: dict[str, Any] | None = None
    elapsed_ms: float = 0.0
    tokens_used: int = 0


class PSVEDraftExtractionResult(BaseModel):
    """Outcome of PSVE-verified NL -> Draft PSIR + Traceability extraction with bounded repair."""

    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any] | None = None
    trace_bundle: dict[str, Any] | None = None
    psve_report: Any | None = None
    source_corpus_sha256: str
    gate_action: str
    specification_validation: str
    attempts_used: int
    max_repairs: int
    total_tokens_used: int = 0
    history: list[PSVEExtractionAttemptRecord] = Field(default_factory=list)
    guardrail_warnings: list[str] = Field(default_factory=list)
    detected_intent: str = "OPTIMIZATION_PROBLEM"
    ready_for_human_confirmation: bool = False
    blocked_unsupported: bool = False
    summary: str = ""


class BrainstormProposal(BaseModel):
    """Structured problem-framing output for OR problem brainstorming mode."""

    model_config = ConfigDict(extra="forbid")

    problem_framing: str
    recommended_model_class: Literal["LP", "IP", "MILP", "NEEDS_REFORMULATION"] = "MILP"
    candidate_decisions: list[str] = Field(default_factory=list)
    candidate_objectives: list[str] = Field(default_factory=list)
    candidate_constraints: list[str] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    scope_notes: str = ""


class RepairFeedback(BaseModel):
    """Structured, deterministic feedback distilled from a FAILED VerificationReport."""

    model_config = ConfigDict(extra="forbid")

    attempt: int
    gate_decision: GateDecision
    failed_rules: list[str] = Field(default_factory=list)
    parse_error: str | None = None
    static_errors: list[dict[str, Any]] = Field(default_factory=list)
    formal_counterexamples: list[dict[str, Any]] = Field(default_factory=list)
    behavioral_failures: list[dict[str, Any]] = Field(default_factory=list)
    summary: str = ""


class AttemptRecord(BaseModel):
    """Audit record for one generation/repair attempt inside the bounded repair loop."""

    model_config = ConfigDict(extra="forbid")

    attempt: int
    mir_sha256: str | None = None
    gate_decision: GateDecision
    evidence_level: str
    failed_rules: list[str] = Field(default_factory=list)
    inconclusive_rules: list[str] = Field(default_factory=list)
    parse_error: str | None = None
    repair_feedback: RepairFeedback | None = None
    elapsed_ms: float = 0.0
    tokens_used: int = 0


class PipelineResult(BaseModel):
    """Final auditable outcome of the LangGraph MMVE verification & bounded repair pipeline."""

    model_config = ConfigDict(extra="forbid")

    status: PipelineOutcomeStatus
    psir_sha256: str
    psir_revision: int | None = None
    attempts_used: int
    max_repairs: int
    total_tokens_used: int = 0
    privacy_mode_used: bool = False
    privacy_summary: dict[str, int] = Field(default_factory=dict)
    psve_verified: bool = False
    psve_evidence_level: str | None = None
    psve_confirmation_sha256: str | None = None
    verified_mir: dict[str, Any] | None = None
    verified_mapping: list[dict[str, Any]] | None = None
    final_report: VerificationReport | None = None
    clarification_questions: list[dict[str, Any]] = Field(default_factory=list)
    history: list[AttemptRecord] = Field(default_factory=list)
    human_review_reason: str = ""
