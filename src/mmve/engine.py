"""High-level MMVE verification engine orchestrating Stages 0-7, reporting, and gate policy."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any

from mmve.formal.backend import SMTBackend
from mmve.formal.verifier import FormalBudgets, run_formal_verification
from mmve.mir.analyzer import AffineExpr, AnalysisResult, VarCoord, analyze_mir
from mmve.mir.parser import ParseResult, parse_mir_file, parse_mir_text, validate_mir_schema
from mmve.psir.loader import load_psir_file, validate_psir
from mmve.report import (
    ArtifactRef,
    ArtifactsMetadata,
    RuleResult,
    ScopeSummary,
    VacuityFlags,
    VerificationReport,
)
from mmve.testing.behavioral import run_behavioral_suite
from mmve.types import (
    GateDecision,
    GatePolicy,
    RuleStatus,
    VerificationMethod,
    sha256_canonical_json,
)
from mmve.validators.semantic import validate_semantic_static
from mmve.validators.traceability import validate_traceability
from mmve.gate import evaluate_gate, summarize_evidence


def _mir_static_rules(parse_res: ParseResult, analysis_res: AnalysisResult | None) -> list[RuleResult]:
    """Build RuleResult entries for STR-01..02, MATH-01..08, and DIM-01..02."""
    rules: list[RuleResult] = []

    # STR-01
    if not parse_res.parse_ok:
        rules.append(
            RuleResult(
                rule_id="STR-01",
                module="structural",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=RuleStatus.FAILED,
                evidence={"issues": [i.to_dict() for i in parse_res.issues]},
            )
        )
        rules.append(
            RuleResult(
                rule_id="STR-02",
                module="structural",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=RuleStatus.NOT_APPLICABLE,
                blocked_by=["STR-01"],
            )
        )
    else:
        rules.append(
            RuleResult(
                rule_id="STR-01",
                module="structural",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=RuleStatus.PASSED,
                evidence={"sha256": parse_res.sha256},
            )
        )
        if parse_res.unsupported_version:
            str02_status = RuleStatus.INCONCLUSIVE
        elif parse_res.schema_ok:
            str02_status = RuleStatus.PASSED
        else:
            str02_status = RuleStatus.FAILED
        rules.append(
            RuleResult(
                rule_id="STR-02",
                module="structural",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=str02_status,
                location=parse_res.issues[0].pointer if parse_res.issues else "",
                evidence={
                    "mir_version": parse_res.mir_version,
                    "issues": [i.to_dict() for i in parse_res.issues],
                },
            )
        )

    math_dim_ids = [
        ("MATH-01", "mathematical"),
        ("MATH-02", "mathematical"),
        ("MATH-03", "mathematical"),
        ("MATH-04", "mathematical"),
        ("MATH-05", "mathematical"),
        ("MATH-06", "mathematical"),
        ("MATH-07", "mathematical"),
        ("MATH-08", "mathematical"),
        ("DIM-01", "dimensional"),
        ("DIM-02", "dimensional"),
    ]

    if analysis_res is None:
        blocker = "STR-01" if not parse_res.parse_ok else "STR-02"
        blocked_status = RuleStatus.INCONCLUSIVE if parse_res.unsupported_version else RuleStatus.NOT_APPLICABLE
        for rid, mod in math_dim_ids:
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module=mod,
                    method=VerificationMethod.STATIC_DETERMINISTIC,
                    status=blocked_status,
                    blocked_by=[blocker],
                )
            )
        return rules

    static_pre_inst_failed = any(
        analysis_res.rule_issues.get(rid)
        for rid in ("MATH-01", "MATH-02", "MATH-03", "MATH-04", "MATH-05", "MATH-06", "MATH-07", "DIM-01", "DIM-02")
    )

    for rid, mod in math_dim_ids:
        r_issues = analysis_res.rule_issues.get(rid, [])
        if rid == "MATH-08" and static_pre_inst_failed and not r_issues:
            blockers = [
                k for k in ("MATH-01", "MATH-02", "MATH-03", "MATH-04", "MATH-05", "MATH-06", "MATH-07", "DIM-01", "DIM-02")
                if analysis_res.rule_issues.get(k)
            ]
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module=mod,
                    method=VerificationMethod.STATIC_DETERMINISTIC,
                    status=RuleStatus.NOT_APPLICABLE,
                    blocked_by=blockers,
                )
            )
            continue

        status = RuleStatus.FAILED if r_issues else RuleStatus.PASSED
        ev: dict[str, Any] = {"issues": [i.to_dict() for i in r_issues]}
        if rid == "MATH-08" and status == RuleStatus.PASSED and analysis_res.instance is not None:
            inst = analysis_res.instance
            ev.update(
                {
                    "model_class": inst.model_class.value,
                    "variable_coordinates": len(inst.variables),
                    "constraint_rows": len(inst.constraints),
                    "objective_sense": inst.objective.sense,
                }
            )
        rules.append(
            RuleResult(
                rule_id=rid,
                module=mod,
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=status,
                location=r_issues[0].pointer if r_issues else "",
                evidence=ev,
            )
        )
    return rules


def verify_mir_only(
    mir: str | Path | dict[str, Any],
    *,
    is_raw_json: bool = False,
) -> tuple[ParseResult, AnalysisResult | None, list[RuleResult]]:
    """Run standalone MIR static validation (STR-01..02, MATH-01..08, DIM-01..02)."""
    if isinstance(mir, dict):
        parse_res = validate_mir_schema(mir)
    elif is_raw_json and isinstance(mir, str):
        parse_res = parse_mir_text(mir)
    else:
        parse_res = parse_mir_file(mir)

    analysis_res = analyze_mir(parse_res.data) if (parse_res.parse_ok and parse_res.schema_ok and parse_res.data is not None) else None
    rules = _mir_static_rules(parse_res, analysis_res)
    return parse_res, analysis_res, rules


def verify_candidate(
    *,
    psir: str | Path | dict[str, Any],
    mir: str | Path | dict[str, Any],
    decision_mapping: list[dict[str, Any]],
    checks: list[dict[str, Any]] | None = None,
    cases: list[dict[str, Any]] | None = None,
    preferences: list[dict[str, Any]] | None = None,
    explicit_candidate_observations: dict[str, dict[str, Any]] | None = None,
    objective_unit_scale: Fraction = Fraction(1),
    objective_regime: str = "deterministic",
    declared_witness: dict[VarCoord, AffineExpr] | None = None,
    profile_id: str | None = None,
    run_behavioral: bool = True,
    run_formal: bool = True,
    property_samples: int = 40,
    policy: GatePolicy = GatePolicy.STRICT_FORMAL,
    backend: SMTBackend | None = None,
    budgets: FormalBudgets | None = None,
    psve_handoff: Any | None = None,
    require_psve_handoff: bool = False,
) -> VerificationReport:
    """Run the full 8-stage MMVE verification pipeline and emit a VerificationReport."""
    # Stage 0: PSIR preconditions (PRE-01..03) + optional PSVE anti-tamper handoff guard
    psir_res = validate_psir(psir) if isinstance(psir, dict) else load_psir_file(psir)

    pre02_status = psir_res.pre02_status
    pre02_issues = [i.to_dict() for i in psir_res.issues.get("PRE-02", [])]
    psve_handoff_evidence: dict[str, Any] = {}

    if require_psve_handoff and psve_handoff is None:
        pre02_status = RuleStatus.FAILED
        pre02_issues.append(
            {
                "rule_id": "PRE-02",
                "code": "PSVE_HANDOFF_REQUIRED",
                "pointer": "/baseline",
                "message": "PSVEConfirmedHandoff is required by policy before MMVE verification.",
            }
        )
        psve_handoff_evidence = {"verified": False, "error_code": "PSVE_HANDOFF_REQUIRED"}
    elif psve_handoff is not None:
        from mmve.psve.handoff import PSVEHandoffError, verify_psve_handoff

        try:
            psve_rep = verify_psve_handoff(
                psve_handoff,
                psir=psir_res.psir,
                reverify=True,
            )
            psve_handoff_evidence = {
                "verified": True,
                "psir_sha256": psve_handoff.psir_sha256,
                "confirmation_record_sha256": psve_handoff.confirmation_record_sha256,
                "evidence_level": psve_rep.gate.evidence_level,
                "gate_action": psve_rep.gate.gate_action.value,
            }
        except PSVEHandoffError as exc:
            pre02_status = RuleStatus.FAILED
            pre02_issues.append(
                {
                    "rule_id": "PRE-02",
                    "code": exc.code,
                    "pointer": "/baseline",
                    "message": str(exc),
                }
            )
            psve_handoff_evidence = {"verified": False, "error_code": exc.code, "message": str(exc)}

    rules: list[RuleResult] = [
        RuleResult(
            rule_id="PRE-01",
            module="precondition",
            method=VerificationMethod.STATIC_DETERMINISTIC,
            status=psir_res.pre01_status,
            location=psir_res.issues.get("PRE-01", [None])[0].pointer if psir_res.issues.get("PRE-01") else "",
            evidence={"issues": [i.to_dict() for i in psir_res.issues.get("PRE-01", [])]},
        ),
        RuleResult(
            rule_id="PRE-02",
            module="precondition",
            method=VerificationMethod.STATIC_DETERMINISTIC,
            status=pre02_status,
            blocked_by=["PRE-01"] if psir_res.pre01_status != RuleStatus.PASSED else [],
            evidence={
                "confirmation": psir_res.confirmation_summary,
                "psve_handoff": psve_handoff_evidence,
                "issues": pre02_issues,
            },
        ),
        RuleResult(
            rule_id="PRE-03",
            module="precondition",
            method=VerificationMethod.STATIC_DETERMINISTIC,
            status=psir_res.pre03_status,
            blocked_by=["PRE-01"] if psir_res.pre01_status != RuleStatus.PASSED else [],
            evidence={
                "contract": psir_res.psir.get("contract") if psir_res.psir else None,
                "issues": [i.to_dict() for i in psir_res.issues.get("PRE-03", [])],
            },
        ),
    ]

    # Stages 1-3: MIR Structural, Mathematical, Dimensional
    parse_res, analysis_res, mir_rules = verify_mir_only(mir)
    rules.extend(mir_rules)

    mir_ok = (analysis_res is not None) and analysis_res.valid and (analysis_res.instance is not None)
    psir_struct_ok = psir_res.pre01_status == RuleStatus.PASSED and psir_res.psir is not None
    psir_ready = (
        psir_struct_ok
        and pre02_status == RuleStatus.PASSED
        and psir_res.pre03_status == RuleStatus.PASSED
    )

    # Stage 4: Traceability & Mapping (TRC-01..02)
    trc_ok = False
    if psir_struct_ok and mir_ok:
        trc_res = validate_traceability(psir_res.psir, analysis_res.instance, decision_mapping, checks)
        rules.append(
            RuleResult(
                rule_id="TRC-01",
                module="traceability",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=trc_res.trc01_status,
                evidence={
                    "mapping": trc_res.mapping_summary,
                    "issues": [i.to_dict() for i in trc_res.issues.get("TRC-01", [])],
                },
            )
        )
        rules.append(
            RuleResult(
                rule_id="TRC-02",
                module="traceability",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=trc_res.trc02_status,
                blocked_by=["TRC-01"] if trc_res.trc01_status != RuleStatus.PASSED else [],
                evidence={
                    "summary": trc_res.traceability_summary,
                    "issues": [i.to_dict() for i in trc_res.issues.get("TRC-02", [])],
                },
            )
        )
        trc_ok = trc_res.trc01_status == RuleStatus.PASSED
    else:
        blockers = ([] if psir_struct_ok else ["PRE-01"]) + ([] if mir_ok else ["MATH-08"])
        for rid in ("TRC-01", "TRC-02"):
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module="traceability",
                    method=VerificationMethod.STATIC_DETERMINISTIC,
                    status=RuleStatus.NOT_APPLICABLE,
                    blocked_by=blockers,
                )
            )

    # Stage 5: Semantic Static (SEM-01..02)
    sem_ok = False
    if psir_ready and mir_ok and trc_ok:
        sem_res = validate_semantic_static(
            psir_res.psir,
            analysis_res.instance,
            decision_mapping,
            objective_unit_scale=objective_unit_scale,
        )
        rules.append(
            RuleResult(
                rule_id="SEM-01",
                module="semantic",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=sem_res.sem01_status,
                evidence={
                    **sem_res.details,
                    "issues": [i.to_dict() for i in sem_res.issues.get("SEM-01", [])],
                },
            )
        )
        rules.append(
            RuleResult(
                rule_id="SEM-02",
                module="semantic",
                method=VerificationMethod.STATIC_DETERMINISTIC,
                status=sem_res.sem02_status,
                blocked_by=["SEM-01"] if sem_res.sem01_status != RuleStatus.PASSED else [],
                evidence={"issues": [i.to_dict() for i in sem_res.issues.get("SEM-02", [])]},
            )
        )
        sem_ok = sem_res.sem01_status == RuleStatus.PASSED
    else:
        blockers: list[str] = []
        if psir_res.pre01_status != RuleStatus.PASSED:
            blockers.append("PRE-01")
        if psir_res.pre02_status == RuleStatus.INCONCLUSIVE:
            blockers.append("PRE-02")
        if psir_res.pre03_status == RuleStatus.INCONCLUSIVE:
            blockers.append("PRE-03")
        if not mir_ok:
            blockers.append("MATH-08")
        if not trc_ok:
            blockers.append("TRC-01")
        st = (
            RuleStatus.INCONCLUSIVE
            if (psir_res.pre02_status == RuleStatus.INCONCLUSIVE or psir_res.pre03_status == RuleStatus.INCONCLUSIVE)
            else RuleStatus.NOT_APPLICABLE
        )
        for rid in ("SEM-01", "SEM-02"):
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module="semantic",
                    method=VerificationMethod.STATIC_DETERMINISTIC,
                    status=st,
                    blocked_by=blockers,
                )
            )

    # Stage 6: Behavioral Testing (BEH-01..04)
    if run_behavioral and psir_ready and mir_ok and sem_ok and parse_res.data is not None:
        beh_res = run_behavioral_suite(
            psir_res.psir,
            parse_res.data,
            analysis_res.instance,
            decision_mapping,
            cases=cases,
            preferences=preferences,
            objective_unit_scale=objective_unit_scale,
            property_samples=property_samples,
            explicit_candidate_observations=explicit_candidate_observations,
        )
        for rid in ("BEH-01", "BEH-02", "BEH-03", "BEH-04"):
            out = beh_res.outcomes[rid]
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module="behavioral",
                    method=VerificationMethod.BEHAVIORAL_TEST,
                    status=out.status,
                    evidence=out.evidence,
                )
            )
    else:
        st = (
            RuleStatus.INCONCLUSIVE
            if (psir_res.pre02_status == RuleStatus.INCONCLUSIVE or psir_res.pre03_status == RuleStatus.INCONCLUSIVE)
            else RuleStatus.NOT_APPLICABLE
        )
        for rid in ("BEH-01", "BEH-02", "BEH-03", "BEH-04"):
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module="behavioral",
                    method=VerificationMethod.BEHAVIORAL_TEST,
                    status=st,
                    blocked_by=[] if not run_behavioral else ["SEM-01"],
                )
            )

    # Stage 7: Formal Verification (FRM-01..07)
    vacuity = VacuityFlags()
    if run_formal and psir_ready and mir_ok and sem_ok:
        frm_res = run_formal_verification(
            psir_res.psir,
            analysis_res.instance,
            decision_mapping,
            objective_unit_scale=objective_unit_scale,
            objective_regime=objective_regime,
            declared_witness=declared_witness,
            backend=backend,
            budgets=budgets,
        )
        for rid in ("FRM-01", "FRM-02", "FRM-03", "FRM-04", "FRM-05", "FRM-06", "FRM-07"):
            out = frm_res.outcomes[rid]
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module="formal",
                    method=VerificationMethod.FORMAL_SMT,
                    status=out.status,
                    evidence={
                        "obligation_id": out.obligation_id,
                        "logic": out.logic,
                        "strategy": out.strategy,
                        **out.evidence,
                    },
                    elapsed_ms=out.elapsed_ms,
                    backend_meta=out.backend_meta,
                )
            )
        warnings: list[str] = []
        if frm_res.feasible_region_empty is True:
            warnings.append("VACUITY_WARNING: F_P cap F_M is empty (objective/observation obligations hold vacuously).")
        elif frm_res.preference_vacuous is True:
            warnings.append("VACUITY_WARNING: |F_P cap F_M| < 2 (preference obligation holds vacuously).")
        vacuity = VacuityFlags(
            feasible_region_empty=frm_res.feasible_region_empty,
            preference_vacuous=frm_res.preference_vacuous,
            warnings=warnings,
        )
    else:
        st = (
            RuleStatus.INCONCLUSIVE
            if (
                not run_formal
                or psir_res.pre02_status == RuleStatus.INCONCLUSIVE
                or psir_res.pre03_status == RuleStatus.INCONCLUSIVE
            )
            else RuleStatus.NOT_APPLICABLE
        )
        for rid in ("FRM-01", "FRM-02", "FRM-03", "FRM-04", "FRM-05", "FRM-06", "FRM-07"):
            rules.append(
                RuleResult(
                    rule_id=rid,
                    module="formal",
                    method=VerificationMethod.FORMAL_SMT,
                    status=st,
                    blocked_by=["PRE-02"]
                    if psir_res.pre02_status == RuleStatus.INCONCLUSIVE
                    else (["PRE-03"] if psir_res.pre03_status == RuleStatus.INCONCLUSIVE else (["SEM-01"] if run_formal else [])),
                    evidence={"reason": "Formal verification skipped by configuration"} if not run_formal else {},
                )
            )

    gate_summary = evaluate_gate(rules, vacuity, policy=policy)
    evidence_summary = summarize_evidence(rules)

    psir_doc = psir_res.psir or {}
    mir_doc_data = parse_res.data or {}
    artifacts = ArtifactsMetadata(
        mir=ArtifactRef(
            id=mir_doc_data.get("model_id") if isinstance(mir_doc_data, dict) else None,
            version=parse_res.mir_version,
            sha256=parse_res.sha256,
        ),
        psir=ArtifactRef(
            id=psir_doc.get("problem_id") if isinstance(psir_doc, dict) else None,
            version=psir_doc.get("problem_spec_version") if isinstance(psir_doc, dict) else None,
            revision=psir_doc.get("revision") if isinstance(psir_doc, dict) else None,
            instance_id=psir_doc.get("scope", {}).get("instance_id") if isinstance(psir_doc.get("scope"), dict) else None,
            sha256=psir_res.sha256,
        ),
        verification_profile=ArtifactRef(
            id=profile_id,
            version="0.1.0",
            sha256=sha256_canonical_json({"decision_mapping": decision_mapping, "checks": checks or []}),
        ),
    )

    scope = ScopeSummary(
        mode=psir_doc.get("scope", {}).get("mode", "fixed_instance") if isinstance(psir_doc.get("scope"), dict) else "fixed_instance",
        instance_id=psir_doc.get("scope", {}).get("instance_id") if isinstance(psir_doc.get("scope"), dict) else None,
        model_class=analysis_res.instance.model_class if (analysis_res and analysis_res.instance) else None,
        confirmed_assumptions=psir_res.confirmation_summary.get("confirmed_assumptions", []),
        exclusions=psir_doc.get("scope", {}).get("exclusions", []) if isinstance(psir_doc.get("scope"), dict) else [],
    )

    return VerificationReport(
        artifacts=artifacts,
        scope=scope,
        gate=gate_summary,
        evidence_summary=evidence_summary,
        vacuity=vacuity,
        rules=rules,
    )
