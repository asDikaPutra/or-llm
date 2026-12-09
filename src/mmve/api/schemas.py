"""Strict Pydantic v2 request/response schemas for the MMVE FastAPI service (v1)."""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from mmve.llm.guardrails import GuardrailAudit, GuardrailConfig
from mmve.llm.model_gen_engine import ClarificationReport, MultiCandidateGenerationResult
from mmve.llm.privacy import PrivacyConfig
from mmve.llm.schemas import BrainstormProposal, DraftPSIRProposal
from mmve.solver.schemas import EndToEndSolveResult, SolutionTolerances, SolverOptions


class HealthResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str = "ok"
    service: str = "mmve-api"
    api_version: str = "1.0.0"
    mmve_version: str = "0.1.0"
    solver_backend: str = "highspy"
    solver_version: str = ""
    database_dialect: str = "sqlite"
    auth_enabled: bool = False
    supported_contracts: list[str] = Field(default_factory=list)
    modeling_patterns: list[str] = Field(default_factory=list)


class ReadinessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    database_ok: bool
    database_dialect: str
    solver_ok: bool


class PSIRHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    revisions: list[dict[str, Any]] = Field(default_factory=list)


class AuditLogListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    logs: list[dict[str, Any]] = Field(default_factory=list)


class GuardrailCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    config: GuardrailConfig | None = None


class BrainstormRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_input: str = Field(..., min_length=1)
    provider: Literal["openai", "gemini", "anthropic", "ollama", "mock"] = "gemini"
    model_name: str | None = None
    guardrail_config: GuardrailConfig | None = None


class BrainstormResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal: BrainstormProposal
    guardrail_audit: GuardrailAudit


class PSIRValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any]


class PSIRValidateResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sha256: str | None = None
    pre01_status: str
    pre02_status: str
    pre03_status: str
    clarification: ClarificationReport
    issues: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)


class PSIRExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_requirements: str = Field(..., min_length=1)
    contract_hint: str = "declarative"
    provider: Literal["openai", "gemini", "anthropic", "ollama", "mock"] = "gemini"
    model_name: str | None = None
    guardrail_config: GuardrailConfig | None = None


class PSIRExtractResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    proposal: DraftPSIRProposal
    clarification: ClarificationReport


class PSIRConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_psir: dict[str, Any]
    authority: str = Field(..., min_length=1)
    question_resolutions: dict[str, str] = Field(default_factory=dict)
    confirm_assumption_ids: list[str] = Field(default_factory=list)


class PSIRConfirmResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed_psir: dict[str, Any]
    psir_sha256: str
    revision: int


class PSIRReviseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any]
    requirement_id: str = Field(..., min_length=1)
    new_statement: str = Field(..., min_length=1)
    data_updates: dict[str, Any] | None = None


class PSIRReviseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_psir: dict[str, Any]
    revision: int
    clarification: ClarificationReport


class VerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any]
    mir: dict[str, Any]
    decision_mapping: list[dict[str, Any]]
    checks: list[dict[str, Any]] | None = None
    cases: list[dict[str, Any]] | None = None
    preferences: list[dict[str, Any]] | None = None
    explicit_candidate_observations: dict[str, dict[str, Any]] | None = None
    objective_unit_scale: str = "1"
    objective_regime: Literal["deterministic", "epigraph"] = "deterministic"
    policy: Literal["strict_formal", "behavioral_diagnostic"] = "strict_formal"
    run_behavioral: bool = True
    run_formal: bool = True
    property_samples: int = Field(default=40, ge=0, le=500)
    profile_id: str | None = None
    webhook_url: str | None = None
    idempotency_key: str | None = None


class SolveRequest(VerifyRequest):
    solver_options: SolverOptions = Field(default_factory=SolverOptions)
    solution_tolerances: SolutionTolerances = Field(default_factory=SolutionTolerances)


class PrivacyPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any]
    privacy_config: PrivacyConfig | None = None


class PrivacyPreviewResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    anonymized_psir: dict[str, Any]
    summary: dict[str, int]


class PSVEExtractRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_requirements: str = Field(..., min_length=1)
    contract_hint: str = "declarative"
    language: Literal["id", "en", "mixed"] = "id"
    max_repairs: int = Field(default=2, ge=0, le=5)
    z3_timeout_ms: int = Field(default=5000, ge=100, le=60000)
    provider: Literal["openai", "gemini", "anthropic", "ollama", "mock"] = "gemini"
    model_name: str | None = None
    guardrail_config: GuardrailConfig | None = None


class PSVEVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    psir: dict[str, Any]
    trace_bundle: dict[str, Any]
    z3_timeout_ms: int = Field(default=5000, ge=100, le=60000)


class PSVEConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_psir: dict[str, Any]
    trace_bundle: dict[str, Any]
    confirmed_by: str = Field(..., min_length=1)
    confirmed_assumptions: list[str] = Field(default_factory=list)
    resolved_questions: list[dict[str, str]] = Field(default_factory=list)
    acknowledged_diagnostics: list[dict[str, str]] = Field(default_factory=list)
    manual_review_overrides: list[dict[str, str]] = Field(default_factory=list)
    z3_timeout_ms: int = Field(default=5000, ge=100, le=60000)


class PSVEConfirmResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    can_proceed_to_mmve: bool
    gate_action: str
    psve_report: Any
    handoff: Any | None = None


class GenerateAndSolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed_psir: dict[str, Any]
    psir_sha256: str | None = None
    psve_handoff: Any | None = None
    require_psve_handoff: bool = False
    provider: Literal["openai", "gemini", "anthropic", "ollama", "mock"] = "gemini"
    model_name: str | None = None
    max_repairs: int = Field(default=3, ge=0, le=10)
    num_candidates: int = Field(default=1, ge=1, le=5)
    checks: list[dict[str, Any]] | None = None
    cases: list[dict[str, Any]] | None = None
    preferences: list[dict[str, Any]] | None = None
    objective_unit_scale: str = "1"
    objective_regime: Literal["deterministic", "epigraph"] = "deterministic"
    solve_after_verify: bool = True
    solver_options: SolverOptions = Field(default_factory=SolverOptions)
    solution_tolerances: SolutionTolerances = Field(default_factory=SolutionTolerances)
    guardrail_config: GuardrailConfig | None = None
    privacy_config: PrivacyConfig | None = None
    prefer_direct_compile: bool = True
    webhook_url: str | None = None
    idempotency_key: str | None = None


class GenerateAndSolveResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    generation: MultiCandidateGenerationResult
    solve: EndToEndSolveResult | None = None
    proof_summary: dict[str, Any] | None = None


class WhatIfRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_psir: dict[str, Any]
    data_overrides: dict[str, float | int | str] = Field(default_factory=dict)
    solver_options: SolverOptions = Field(default_factory=SolverOptions)
    solution_tolerances: SolutionTolerances = Field(default_factory=SolutionTolerances)


class WhatIfResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    elapsed_ms: float
    blocked_by_gate: bool
    gate_decision: str
    solver_status: str
    objective_value: float | None = None
    primal_values: dict[str, float] = Field(default_factory=dict)
    verification_status: str | None = None
    proof_summary: dict[str, Any] | None = None
    message: str = ""


class JobStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class JobKind(StrEnum):
    VERIFY = "VERIFY"
    SOLVE = "SOLVE"
    GENERATE_AND_SOLVE = "GENERATE_AND_SOLVE"


class JobEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: str
    stage: str
    message: str


class JobRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    kind: JobKind
    status: JobStatus
    progress_stage: str = "queued"
    created_at: str
    started_at: str | None = None
    finished_at: str | None = None
    idempotency_key: str | None = None
    webhook_url: str | None = None
    webhook_delivered: bool | None = None
    events: list[JobEvent] = Field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None


class JobSubmitResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    kind: JobKind
    status: JobStatus
    status_url: str
    events_url: str
    deduplicated: bool = False


class JobListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total: int
    jobs: list[JobRecord] = Field(default_factory=list)
