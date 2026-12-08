"""Decision-mapping helpers for direct, sparse, observation, auxiliary, and affine projection modes.

Provides a single source of truth for expanding and validating `mode: "affine"` entries
in `decision_mapping`, supporting both:
1. Uniform indexed scaling/shift shorthand:
   `{"mode": "affine", "field": "qty", "variable": "u", "scale": "1/2", "offset": "0"}`
2. General multi-variable affine coordinate expressions:
   `{
       "mode": "affine",
       "field": "qty",
       "expressions": [
           {"key": ["A"], "offset": "0", "terms": [{"variable": "y1", "key": [], "coeff": "1"}, {"variable": "y2", "key": [], "coeff": "1"}]},
           {"key": ["B"], "offset": "0", "terms": [{"variable": "xb", "key": [], "coeff": "1"}]}
       ]
   }`
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from itertools import product
from typing import Any

from mmve.mir.analyzer import CanonicalInstance, VarCoord
from mmve.psir.loader import resolve_json_pointer
from mmve.types import DiagnosticIssue, parse_rational


@dataclass(frozen=True)
class AffineCoordinateMap:
    """Exact affine projection x[field_id, key] = offset + sum(coeff * v[coord])."""

    field_id: str
    key: tuple[str, ...]
    offset: Fraction
    terms: tuple[tuple[VarCoord, Fraction], ...]


def collect_psir_field_keys(psir: dict[str, Any], field_id: str) -> list[tuple[str, ...]]:
    """Return ordered list of all business index tuples for a PSIR decision_space field."""
    fdef = next(f for f in psir["decision_space"] if f["id"] == field_id)
    axis_lists: list[list[str]] = []
    for ax_ptr in fdef.get("axes", []):
        _, ax_val = resolve_json_pointer(psir, ax_ptr)
        axis_lists.append(list(ax_val))
    return [tuple(c) for c in product(*axis_lists)] if axis_lists else [()]


def expand_affine_mapping_entry(
    entry: dict[str, Any],
    psir: dict[str, Any],
    instance: CanonicalInstance,
    *,
    pointer_prefix: str = "/decision_mapping",
) -> tuple[list[AffineCoordinateMap], set[str], list[DiagnosticIssue]]:
    """Expand and validate a single `mode: "affine"` decision_mapping entry.

    Returns `(coord_maps, referenced_mir_vars, issues)`.
    """
    issues: list[DiagnosticIssue] = []
    ref_vars: set[str] = set()
    coord_maps: list[AffineCoordinateMap] = []

    field_id = entry.get("field")
    ds_by_id = {f["id"]: f for f in psir.get("decision_space", [])}
    if not isinstance(field_id, str) or field_id not in ds_by_id:
        issues.append(
            DiagnosticIssue(
                code="TRC_MAPPING",
                message=f"Affine mapping field {field_id!r} not found in PSIR decision_space",
                pointer=f"{pointer_prefix}/field",
            )
        )
        return [], set(), issues

    psir_keys = collect_psir_field_keys(psir, field_id)
    psir_key_set = set(psir_keys)

    # Form 1: Explicit expressions list
    if "expressions" in entry:
        exprs = entry["expressions"]
        if not isinstance(exprs, list) or not exprs:
            issues.append(
                DiagnosticIssue(
                    code="TRC_MAPPING",
                    message="Affine mapping 'expressions' must be a non-empty list",
                    pointer=f"{pointer_prefix}/expressions",
                )
            )
            return [], set(), issues

        seen_keys: set[tuple[str, ...]] = set()
        for e_idx, spec in enumerate(exprs):
            e_ptr = f"{pointer_prefix}/expressions/{e_idx}"
            if not isinstance(spec, dict):
                issues.append(
                    DiagnosticIssue(code="TRC_MAPPING", message="Affine expression entry must be an object", pointer=e_ptr)
                )
                continue
            raw_key = spec.get("key")
            if not isinstance(raw_key, list) or not all(isinstance(k, str) for k in raw_key):
                issues.append(
                    DiagnosticIssue(code="TRC_MAPPING", message="Affine expression 'key' must be a list of strings", pointer=f"{e_ptr}/key")
                )
                continue
            bkey = tuple(raw_key)
            if bkey not in psir_key_set:
                issues.append(
                    DiagnosticIssue(
                        code="SEM_AXIS_MISMATCH",
                        message=f"Affine expression key {list(bkey)} is not in PSIR field {field_id!r} axes",
                        pointer=f"{e_ptr}/key",
                    )
                )
                continue
            if bkey in seen_keys:
                issues.append(
                    DiagnosticIssue(
                        code="TRC_MAPPING",
                        message=f"Duplicate affine expression for PSIR field {field_id!r} key {list(bkey)}",
                        pointer=f"{e_ptr}/key",
                    )
                )
                continue
            seen_keys.add(bkey)

            raw_offset = spec.get("offset", "0")
            try:
                offset = parse_rational(raw_offset) if isinstance(raw_offset, str) else Fraction(raw_offset)
            except (ValueError, TypeError):
                issues.append(
                    DiagnosticIssue(
                        code="TRC_MAPPING",
                        message=f"Invalid exact rational offset {raw_offset!r} in affine mapping",
                        pointer=f"{e_ptr}/offset",
                    )
                )
                continue

            raw_terms = spec.get("terms")
            if not isinstance(raw_terms, list) or not raw_terms:
                issues.append(
                    DiagnosticIssue(
                        code="TRC_MAPPING",
                        message="Affine expression 'terms' must be a non-empty list",
                        pointer=f"{e_ptr}/terms",
                    )
                )
                continue

            terms: list[tuple[VarCoord, Fraction]] = []
            for t_idx, term in enumerate(raw_terms):
                t_ptr = f"{e_ptr}/terms/{t_idx}"
                if not isinstance(term, dict):
                    issues.append(
                        DiagnosticIssue(code="TRC_MAPPING", message="Affine term must be an object", pointer=t_ptr)
                    )
                    continue
                vid = term.get("variable")
                tkey_raw = term.get("key", [])
                rcoeff = term.get("coeff", "1")
                if not isinstance(vid, str) or vid not in instance.variable_decls:
                    issues.append(
                        DiagnosticIssue(
                            code="TRC_MAPPING",
                            message=f"Affine term references unknown MIR variable {vid!r}",
                            pointer=f"{t_ptr}/variable",
                        )
                    )
                    continue
                if not isinstance(tkey_raw, list) or not all(isinstance(k, str) for k in tkey_raw):
                    issues.append(
                        DiagnosticIssue(
                            code="TRC_MAPPING",
                            message="Affine term 'key' must be a list of strings",
                            pointer=f"{t_ptr}/key",
                        )
                    )
                    continue
                coord: VarCoord = (vid, tuple(tkey_raw))
                if coord not in instance.variables:
                    issues.append(
                        DiagnosticIssue(
                            code="TRC_MAPPING",
                            message=f"Affine term references unknown MIR coordinate {vid}{list(tkey_raw)}",
                            pointer=t_ptr,
                        )
                    )
                    continue
                try:
                    coeff = parse_rational(rcoeff) if isinstance(rcoeff, str) else Fraction(rcoeff)
                except (ValueError, TypeError):
                    issues.append(
                        DiagnosticIssue(
                            code="TRC_MAPPING",
                            message=f"Invalid exact rational coeff {rcoeff!r} in affine term",
                            pointer=f"{t_ptr}/coeff",
                        )
                    )
                    continue
                if coeff == 0:
                    issues.append(
                        DiagnosticIssue(
                            code="TRC_MAPPING",
                            message=f"Affine term coeff for {vid}{list(tkey_raw)} must be non-zero",
                            pointer=f"{t_ptr}/coeff",
                        )
                    )
                    continue
                ref_vars.add(vid)
                terms.append((coord, coeff))

            if terms:
                coord_maps.append(AffineCoordinateMap(field_id=field_id, key=bkey, offset=offset, terms=tuple(terms)))

        missing_keys = [list(k) for k in psir_keys if k not in seen_keys]
        if missing_keys:
            issues.append(
                DiagnosticIssue(
                    code="SEM_AXIS_MISMATCH",
                    message=f"Affine mapping for {field_id!r} missing PSIR key(s): {missing_keys}",
                    pointer=f"{pointer_prefix}/expressions",
                )
            )
        return coord_maps, ref_vars, issues

    # Form 2: Uniform indexed scaling/shift shorthand (variable + scale + offset)
    vid = entry.get("variable")
    if not isinstance(vid, str) or vid not in instance.variable_decls:
        issues.append(
            DiagnosticIssue(
                code="TRC_MAPPING",
                message=f"Affine mapping shorthand requires valid MIR 'variable' (or explicit 'expressions'), got {vid!r}",
                pointer=f"{pointer_prefix}/variable",
            )
        )
        return [], set(), issues

    raw_scale = entry.get("scale", "1")
    raw_offset = entry.get("offset", "0")
    try:
        scale = parse_rational(raw_scale) if isinstance(raw_scale, str) else Fraction(raw_scale)
    except (ValueError, TypeError):
        issues.append(
            DiagnosticIssue(
                code="TRC_MAPPING",
                message=f"Invalid exact rational scale {raw_scale!r} in affine mapping",
                pointer=f"{pointer_prefix}/scale",
            )
        )
        return [], set(), issues
    if scale == 0:
        issues.append(
            DiagnosticIssue(
                code="TRC_MAPPING",
                message="Affine mapping 'scale' must be non-zero",
                pointer=f"{pointer_prefix}/scale",
            )
        )
        return [], set(), issues

    try:
        offset = parse_rational(raw_offset) if isinstance(raw_offset, str) else Fraction(raw_offset)
    except (ValueError, TypeError):
        issues.append(
            DiagnosticIssue(
                code="TRC_MAPPING",
                message=f"Invalid exact rational offset {raw_offset!r} in affine mapping",
                pointer=f"{pointer_prefix}/offset",
            )
        )
        return [], set(), issues

    mir_keys = {c[1] for c in instance.variables if c[0] == vid}
    if mir_keys != psir_key_set:
        issues.append(
            DiagnosticIssue(
                code="SEM_AXIS_MISMATCH",
                message=f"MIR variable {vid!r} keys {sorted(mir_keys)} do not match PSIR {field_id!r} keys {sorted(psir_key_set)}",
                pointer=pointer_prefix,
            )
        )
        return [], set(), issues

    ref_vars.add(vid)
    for bkey in psir_keys:
        coord_maps.append(AffineCoordinateMap(field_id=field_id, key=bkey, offset=offset, terms=(((vid, bkey), scale),)))
    return coord_maps, ref_vars, issues


def collect_all_affine_maps(
    decision_mapping: list[dict[str, Any]],
    psir: dict[str, Any],
    instance: CanonicalInstance,
) -> list[AffineCoordinateMap]:
    """Expand all `mode: "affine"` entries in a validated decision_mapping."""
    out: list[AffineCoordinateMap] = []
    for idx, entry in enumerate(decision_mapping):
        if entry.get("mode") == "affine":
            cmaps, _, _ = expand_affine_mapping_entry(entry, psir, instance, pointer_prefix=f"/decision_mapping/{idx}")
            out.extend(cmaps)
    return out
