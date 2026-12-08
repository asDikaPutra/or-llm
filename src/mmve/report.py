"""Pydantic v2 structured Verification Report schema (docs/verification_rule_catalog.md §4)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from mmve.types import GateDecision, GatePolicy, ModelClass, RuleStatus, VerificationMethod


class ArtifactRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    version: str | None = None
    revision: int | None = None
    instance_id: str | None = None
    sha256: str | None = None


class ArtifactsMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mmve_version: str = "0.1.0"
    mir: ArtifactRef = Field(default_factory=ArtifactRef)
    psir: ArtifactRef | None = None
    verification_profile: ArtifactRef | None = None


class ScopeSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str = "fixed_instance"
    instance_id: str | None = None
    model_class: ModelClass | None = None
    confirmed_assumptions: list[str] = Field(default_factory=list)
    exclusions: list[str] = Field(default_factory=list)


class VacuityFlags(BaseModel):
    model_config = ConfigDict(extra="forbid")

    feasible_region_empty: bool | None = None
    preference_vacuous: bool | None = None
    warnings: list[str] = Field(default_factory=list)


class RuleResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str
    module: str
    method: VerificationMethod
    status: RuleStatus
    blocked_by: list[str] = Field(default_factory=list)
    location: str = ""
    evidence: dict[str, Any] = Field(default_factory=dict)
    tolerance: str = "exact_rational"
    elapsed_ms: float = 0.0
    backend_meta: dict[str, Any] = Field(default_factory=dict)


class GateSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    policy: GatePolicy
    decision: GateDecision
    evidence_level: str  # "formal_proof" | "testing_only" | "static_only" | "rejected" | "inconclusive"
    reasons: list[str] = Field(default_factory=list)


class EvidenceSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    static_deterministic: dict[str, int] = Field(default_factory=dict)
    behavioral_test: dict[str, int] = Field(default_factory=dict)
    formal_smt: dict[str, int] = Field(default_factory=dict)


class VerificationReport(BaseModel):
    """Top-level auditable MMVE verification report (separate from candidate MIR)."""

    model_config = ConfigDict(extra="forbid")

    report_version: str = "0.1.0"
    artifacts: ArtifactsMetadata
    scope: ScopeSummary
    gate: GateSummary
    evidence_summary: EvidenceSummary
    vacuity: VacuityFlags = Field(default_factory=VacuityFlags)
    rules: list[RuleResult] = Field(default_factory=list)
    limitations: list[str] = Field(
        default_factory=lambda: [
            "Verification scope is restricted to fixed_instance exact rational semantics.",
            "Formal UNSAT proves conformance to the formalized PSIR, not unstated human intent.",
            "Floating-point tolerances of downstream OR solvers are verified separately in Phase 9.",
        ]
    )

    def rule_map(self) -> dict[str, RuleResult]:
        return {r.rule_id: r for r in self.rules}
