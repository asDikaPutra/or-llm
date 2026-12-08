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


class PipelineResult(BaseModel):
    """Final auditable outcome of the LangGraph MMVE verification & bounded repair pipeline."""

    model_config = ConfigDict(extra="forbid")

    status: PipelineOutcomeStatus
    psir_sha256: str
    psir_revision: int | None = None
    attempts_used: int
    max_repairs: int
    verified_mir: dict[str, Any] | None = None
    verified_mapping: list[dict[str, Any]] | None = None
    final_report: VerificationReport | None = None
    clarification_questions: list[dict[str, Any]] = Field(default_factory=list)
    history: list[AttemptRecord] = Field(default_factory=list)
    human_review_reason: str = ""
