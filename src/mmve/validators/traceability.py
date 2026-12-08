"""Traceability and decision-mapping validators (TRC-01, TRC-02)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from mmve.mir.analyzer import CanonicalInstance
from mmve.mir.mapping import expand_affine_mapping_entry
from mmve.types import DiagnosticIssue, RuleStatus


VALID_MAPPING_MODES = {"direct", "zero_outside_support", "derived_observation", "auxiliary", "affine"}


@dataclass
class TraceabilityResult:
    trc01_status: RuleStatus
    trc02_status: RuleStatus
    issues: dict[str, list[DiagnosticIssue]] = field(default_factory=dict)
    mapping_summary: list[dict[str, Any]] = field(default_factory=list)
    traceability_summary: dict[str, Any] = field(default_factory=dict)


def validate_traceability(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    checks: list[dict[str, Any]] | None = None,
) -> TraceabilityResult:
    """Run TRC-01 (decision_mapping completeness) and TRC-02 (requirement traceability)."""
    issues: dict[str, list[DiagnosticIssue]] = {"TRC-01": [], "TRC-02": []}

    ds_ids = {f["id"] for f in psir["decision_space"]}
    obs_ids = {o["id"] for o in psir.get("observations", [])}
    mir_var_ids = set(instance.variable_decls.keys())

    mapped_ds: set[str] = set()
    mapped_mir_vars: set[str] = set()
    direct_mapped_mir_vars: set[str] = set()
    summary: list[dict[str, Any]] = []

    trc01_failed = False
    trc01_inconclusive = False

    for idx, entry in enumerate(decision_mapping):
        ptr = f"/decision_mapping/{idx}"
        mode = entry.get("mode")
        var_id = entry.get("variable")
        field_id = entry.get("field")

        if mode not in VALID_MAPPING_MODES:
            issues["TRC-01"].append(
                DiagnosticIssue(code="TRC_MAPPING", message=f"Unknown mapping mode {mode!r}", pointer=f"{ptr}/mode")
            )
            trc01_failed = True
            continue

        if mode == "affine":
            if field_id not in ds_ids:
                issues["TRC-01"].append(
                    DiagnosticIssue(code="TRC_MAPPING", message=f"Mapped decision_space field {field_id!r} not found", pointer=f"{ptr}/field")
                )
                trc01_failed = True
                continue
            if field_id in mapped_ds:
                issues["TRC-01"].append(
                    DiagnosticIssue(code="TRC_MAPPING", message=f"PSIR field {field_id!r} mapped more than once", pointer=f"{ptr}/field")
                )
                trc01_failed = True
                continue
            cmaps, ref_vars, aff_issues = expand_affine_mapping_entry(entry, psir, instance, pointer_prefix=ptr)
            if aff_issues:
                issues["TRC-01"].extend(aff_issues)
                trc01_failed = True
                continue
            mapped_ds.add(field_id)
            mapped_mir_vars.update(ref_vars)
            summary.append({"mode": "affine", "field": field_id, "variables": sorted(ref_vars), "coords": len(cmaps)})
            continue

        if var_id not in mir_var_ids:
            issues["TRC-01"].append(
                DiagnosticIssue(code="TRC_MAPPING", message=f"Mapped MIR variable {var_id!r} not found", pointer=f"{ptr}/variable")
            )
            trc01_failed = True
            continue

        if var_id in direct_mapped_mir_vars:
            issues["TRC-01"].append(
                DiagnosticIssue(code="TRC_MAPPING", message=f"MIR variable {var_id!r} mapped more than once", pointer=f"{ptr}/variable")
            )
            trc01_failed = True
            continue

        if mode in ("direct", "zero_outside_support"):
            if field_id not in ds_ids:
                issues["TRC-01"].append(
                    DiagnosticIssue(code="TRC_MAPPING", message=f"Mapped decision_space field {field_id!r} not found", pointer=f"{ptr}/field")
                )
                trc01_failed = True
                continue
            if field_id in mapped_ds:
                issues["TRC-01"].append(
                    DiagnosticIssue(code="TRC_MAPPING", message=f"PSIR field {field_id!r} mapped more than once", pointer=f"{ptr}/field")
                )
                trc01_failed = True
                continue
            mapped_ds.add(field_id)
        elif mode == "derived_observation":
            if field_id not in obs_ids:
                issues["TRC-01"].append(
                    DiagnosticIssue(code="TRC_MAPPING", message=f"Mapped observation {field_id!r} not found in PSIR", pointer=f"{ptr}/field")
                )
                trc01_failed = True
                continue

        direct_mapped_mir_vars.add(var_id)
        mapped_mir_vars.add(var_id)
        summary.append({"mode": mode, "field": field_id, "variable": var_id})

    unmapped_ds = sorted(ds_ids - mapped_ds)
    if unmapped_ds:
        issues["TRC-01"].append(
            DiagnosticIssue(
                code="TRC_MAPPING",
                message=f"PSIR decision_space field(s) not mapped to MIR: {unmapped_ds}",
                pointer="/decision_mapping",
            )
        )
        trc01_failed = True

    unclassified_mir_vars = sorted(mir_var_ids - mapped_mir_vars)
    if unclassified_mir_vars:
        issues["TRC-01"].append(
            DiagnosticIssue(
                code="TRC_UNCLASSIFIED_VAR",
                message=f"MIR variable(s) not classified in decision_mapping (map or mark as 'auxiliary'): {unclassified_mir_vars}",
                pointer="/decision_mapping",
            )
        )
        trc01_inconclusive = True

    if trc01_failed:
        trc01_status = RuleStatus.FAILED
    elif trc01_inconclusive:
        trc01_status = RuleStatus.INCONCLUSIVE
    else:
        trc01_status = RuleStatus.PASSED

    # --- TRC-02: Requirement & objective check coverage ---
    if trc01_status != RuleStatus.PASSED:
        trc02_status = RuleStatus.NOT_APPLICABLE if trc01_status == RuleStatus.FAILED else RuleStatus.INCONCLUSIVE
        return TraceabilityResult(
            trc01_status=trc01_status,
            trc02_status=trc02_status,
            issues=issues,
            mapping_summary=summary,
        )

    req_ids = {r["id"] for r in psir["requirements"]}
    obj_id = psir["objective"]["id"]
    all_psir_refs = req_ids | {obj_id} | obs_ids

    referenced: set[str] = set()
    trc02_failed = False
    trc02_inconclusive = False

    if checks:
        for idx, chk in enumerate(checks):
            for r_idx, ref in enumerate(chk.get("references", [])):
                if ref not in all_psir_refs:
                    issues["TRC-02"].append(
                        DiagnosticIssue(
                            code="TRC_INVALID_REF",
                            message=f"Check {chk.get('id')!r} references unknown PSIR id {ref!r}",
                            pointer=f"/checks/{idx}/references/{r_idx}",
                        )
                    )
                    trc02_failed = True
                else:
                    referenced.add(ref)

        missing_req_refs = sorted(req_ids - referenced)
        if missing_req_refs:
            issues["TRC-02"].append(
                DiagnosticIssue(
                    code="TRC_ORPHAN_REQ",
                    message=f"PSIR requirement(s) not covered by any verification check: {missing_req_refs}",
                    pointer="/checks",
                )
            )
            trc02_inconclusive = True
        if obj_id not in referenced:
            issues["TRC-02"].append(
                DiagnosticIssue(
                    code="TRC_ORPHAN_OBJ",
                    message=f"PSIR objective {obj_id!r} not covered by any verification check",
                    pointer="/checks",
                )
            )
            trc02_inconclusive = True

    if trc02_failed:
        trc02_status = RuleStatus.FAILED
    elif trc02_inconclusive:
        trc02_status = RuleStatus.INCONCLUSIVE
    else:
        trc02_status = RuleStatus.PASSED

    return TraceabilityResult(
        trc01_status=trc01_status,
        trc02_status=trc02_status,
        issues=issues,
        mapping_summary=summary,
        traceability_summary={
            "requirements_total": len(req_ids),
            "requirements_covered": len(req_ids & referenced) if checks else len(req_ids),
            "objective_covered": (obj_id in referenced) if checks else True,
            "mir_constraints_count": len(instance.constraints),
        },
    )
