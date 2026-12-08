"""PSIR 0.1.0 & Verification Profile loader and precondition validator (PRE-01..PRE-03)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mmve.psir.oracles import ORACLE_REGISTRY
from mmve.types import (
    DiagnosticIssue,
    DuplicateKeyError,
    RuleStatus,
    StrictJSONError,
    load_strict_json_file,
    sha256_canonical_json,
)


SUPPORTED_PSIR_VERSIONS = {"0.1.0"}

_REQUIRED_PSIR_KEYS = {
    "problem_spec_version",
    "problem_id",
    "revision",
    "contract",
    "scope",
    "baseline",
    "sources",
    "assumptions",
    "open_questions",
    "data",
    "data_provenance",
    "decision_space",
    "observations",
    "requirements",
    "objective",
}


def resolve_json_pointer(doc: Any, pointer: str) -> tuple[bool, Any]:
    """Resolve an RFC 6901 JSON Pointer against a JSON document."""
    if pointer == "":
        return True, doc
    if not pointer.startswith("/"):
        return False, None
    cur = doc
    for raw_part in pointer.split("/")[1:]:
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list):
            try:
                idx = int(part)
                cur = cur[idx]
            except (ValueError, IndexError):
                return False, None
        else:
            return False, None
    return True, cur


@dataclass
class PSIRValidationResult:
    """Combined results of PRE-01, PRE-02, and PRE-03."""

    psir: dict[str, Any] | None
    sha256: str | None
    pre01_status: RuleStatus
    pre02_status: RuleStatus
    pre03_status: RuleStatus
    issues: dict[str, list[DiagnosticIssue]] = field(default_factory=dict)
    confirmation_summary: dict[str, Any] = field(default_factory=dict)


def validate_psir(psir: Any, *, sha256: str | None = None) -> PSIRValidationResult:
    """Run PRE-01 (structure & provenance), PRE-02 (confirmation), and PRE-03 (contract support)."""
    digest = sha256 or sha256_canonical_json(psir)
    issues: dict[str, list[DiagnosticIssue]] = {"PRE-01": [], "PRE-02": [], "PRE-03": []}

    if not isinstance(psir, dict):
        issues["PRE-01"].append(
            DiagnosticIssue(code="PSIR_SCHEMA", message="PSIR root must be a JSON object", pointer="")
        )
        return PSIRValidationResult(
            psir=None,
            sha256=digest,
            pre01_status=RuleStatus.FAILED,
            pre02_status=RuleStatus.NOT_APPLICABLE,
            pre03_status=RuleStatus.NOT_APPLICABLE,
            issues=issues,
        )

    missing_keys = sorted(_REQUIRED_PSIR_KEYS - set(psir.keys()))
    if missing_keys:
        issues["PRE-01"].append(
            DiagnosticIssue(
                code="PSIR_SCHEMA",
                message=f"Missing required PSIR fields: {missing_keys}",
                pointer="",
            )
        )

    if psir.get("problem_spec_version") not in SUPPORTED_PSIR_VERSIONS:
        issues["PRE-01"].append(
            DiagnosticIssue(
                code="PSIR_VERSION",
                message=f"Unsupported problem_spec_version: {psir.get('problem_spec_version')!r}",
                pointer="/problem_spec_version",
            )
        )

    rev = psir.get("revision")
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 1:
        issues["PRE-01"].append(
            DiagnosticIssue(
                code="PSIR_REVISION",
                message=f"PSIR revision must be a positive integer, got {rev!r}",
                pointer="/revision",
            )
        )

    # Unique IDs for sources, assumptions, requirements, decision_space, observations
    source_ids: set[str] = set()
    for idx, src in enumerate(psir.get("sources", [])):
        sid = src.get("id")
        if not sid or sid in source_ids:
            issues["PRE-01"].append(
                DiagnosticIssue(code="PSIR_ID", message=f"Invalid or duplicate source id {sid!r}", pointer=f"/sources/{idx}/id")
            )
        else:
            source_ids.add(sid)

    for section in ("assumptions", "open_questions", "requirements", "decision_space", "observations"):
        seen: set[str] = set()
        for idx, item in enumerate(psir.get(section, [])):
            iid = item.get("id")
            if not iid or iid in seen:
                issues["PRE-01"].append(
                    DiagnosticIssue(
                        code="PSIR_ID",
                        message=f"Invalid or duplicate id {iid!r} in {section}",
                        pointer=f"/{section}/{idx}/id",
                    )
                )
            else:
                seen.add(iid)

    # Validate data_provenance pointers & source_id references
    for idx, prov in enumerate(psir.get("data_provenance", [])):
        ptr = prov.get("pointer", "")
        ok, _ = resolve_json_pointer(psir, ptr)
        if not ok:
            issues["PRE-01"].append(
                DiagnosticIssue(
                    code="PSIR_PROVENANCE",
                    message=f"Data provenance pointer {ptr!r} does not resolve in PSIR",
                    pointer=f"/data_provenance/{idx}/pointer",
                )
            )
        src_id = prov.get("source_id")
        if src_id not in source_ids:
            issues["PRE-01"].append(
                DiagnosticIssue(
                    code="PSIR_PROVENANCE",
                    message=f"Unknown provenance source_id {src_id!r}",
                    pointer=f"/data_provenance/{idx}/source_id",
                )
            )

    # Validate decision_space & observations axis pointers
    for section in ("decision_space", "observations"):
        for idx, item in enumerate(psir.get(section, [])):
            for a_idx, axis_ptr in enumerate(item.get("axes", [])):
                ok, axis_val = resolve_json_pointer(psir, axis_ptr)
                if not ok or not isinstance(axis_val, list):
                    issues["PRE-01"].append(
                        DiagnosticIssue(
                            code="PSIR_AXIS",
                            message=f"Axis pointer {axis_ptr!r} does not resolve to a list",
                            pointer=f"/{section}/{idx}/axes/{a_idx}",
                        )
                    )

    if issues["PRE-01"]:
        return PSIRValidationResult(
            psir=psir,
            sha256=digest,
            pre01_status=RuleStatus.FAILED,
            pre02_status=RuleStatus.NOT_APPLICABLE,
            pre03_status=RuleStatus.NOT_APPLICABLE,
            issues=issues,
        )

    # --- PRE-02: Confirmation & open questions ---
    baseline = psir["baseline"]
    unconfirmed_assumptions = [a["id"] for a in psir["assumptions"] if a.get("status") != "confirmed"]
    unresolved_questions = [q["id"] for q in psir["open_questions"] if q.get("status") != "resolved"]

    if baseline.get("status") != "confirmed":
        issues["PRE-02"].append(
            DiagnosticIssue(
                code="PSIR_UNCONFIRMED",
                message=f"PSIR baseline status is {baseline.get('status')!r}, expected 'confirmed'",
                pointer="/baseline/status",
            )
        )
    if unconfirmed_assumptions:
        issues["PRE-02"].append(
            DiagnosticIssue(
                code="PSIR_UNCONFIRMED",
                message=f"Unconfirmed assumption(s): {unconfirmed_assumptions}",
                pointer="/assumptions",
            )
        )
    if unresolved_questions:
        issues["PRE-02"].append(
            DiagnosticIssue(
                code="PSIR_OPEN_QUESTIONS",
                message=f"Open clarification question(s): {unresolved_questions}",
                pointer="/open_questions",
            )
        )

    pre02_status = RuleStatus.INCONCLUSIVE if issues["PRE-02"] else RuleStatus.PASSED

    # --- PRE-03: Contract support ---
    contract = psir["contract"]
    if contract == "declarative":
        from mmve.psir.declarative import validate_declarative_psir

        decl_issues = validate_declarative_psir(psir)
        if decl_issues:
            issues["PRE-03"].extend(decl_issues)
            pre03_status = RuleStatus.INCONCLUSIVE
        else:
            pre03_status = RuleStatus.PASSED
    elif contract not in ORACLE_REGISTRY:
        issues["PRE-03"].append(
            DiagnosticIssue(
                code="UNSUPPORTED_CONTRACT",
                message=f"PSIR contract {contract!r} is not registered in MMVE oracle registry",
                pointer="/contract",
            )
        )
        pre03_status = RuleStatus.INCONCLUSIVE
    else:
        pre03_status = RuleStatus.PASSED

    return PSIRValidationResult(
        psir=psir,
        sha256=digest,
        pre01_status=RuleStatus.PASSED,
        pre02_status=pre02_status,
        pre03_status=pre03_status,
        issues=issues,
        confirmation_summary={
            "baseline_status": baseline.get("status"),
            "authority": baseline.get("authority"),
            "confirmed_assumptions": [a["id"] for a in psir["assumptions"] if a.get("status") == "confirmed"],
            "unconfirmed_assumptions": unconfirmed_assumptions,
            "open_questions": unresolved_questions,
        },
    )


def load_psir_file(path: str | Path) -> PSIRValidationResult:
    """Strictly load and validate a PSIR JSON file."""
    try:
        data, digest = load_strict_json_file(path)
    except (DuplicateKeyError, StrictJSONError, OSError) as exc:
        return PSIRValidationResult(
            psir=None,
            sha256=None,
            pre01_status=RuleStatus.FAILED,
            pre02_status=RuleStatus.NOT_APPLICABLE,
            pre03_status=RuleStatus.NOT_APPLICABLE,
            issues={"PRE-01": [DiagnosticIssue(code="PSIR_SCHEMA", message=str(exc), pointer="")]},
        )
    return validate_psir(data, sha256=digest)
