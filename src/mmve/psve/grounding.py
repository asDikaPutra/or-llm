"""Deterministic PSVE grounding, coverage, semantic, and dimensional validators (PSV-01..PSV-05)."""

from __future__ import annotations

from fractions import Fraction
import hashlib
import json
from pathlib import Path
import re
import time
from typing import Any

from jsonschema import Draft202012Validator

from mmve.psir.loader import resolve_json_pointer
from mmve.psve.schemas import (
    PSVRuleResult,
    PSVRuleStatus,
    PSVSeverity,
    compute_corpus_sha256,
)
from mmve.types import format_rational, parse_rational


_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "psve" / "0.1.0.schema.json"
_VALIDATOR_CACHE: Draft202012Validator | None = None


def _get_psve_validator() -> Draft202012Validator:
    global _VALIDATOR_CACHE
    if _VALIDATOR_CACHE is None:
        schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
        _VALIDATOR_CACHE = Draft202012Validator(schema)
    return _VALIDATOR_CACHE


# ---------------------------------------------------------------------------
# Deterministic Text Tokenization (Indonesian + English numbers & clauses)
# ---------------------------------------------------------------------------

# Matches fractions (1/2), Indonesian currency/thousands (Rp40.000, 40.000, 0,5), English decimals (0.5, 40,000)
_NUM_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_/])(?:Rp\.?\s*)?(\d+(?:/\d+|\.\d{3}(?:\.\d{3})*(?:,\d+)?|,\d{3}(?:,\d{3})*(?:\.\d+)?|[.,]\d+)?)(?![A-Za-z0-9_/])"
)

_NORMATIVE_CLAUSE_CUE_RE = re.compile(
    r"\b("
    r"kapasitas|maksimal|maksimum|minimal|minimum|paling\s+banyak|paling\s+sedikit|"
    r"tidak\s+boleh|tidak\s+melebihi|tidak\s+lebih\s+dari|tidak\s+kurang\s+dari|"
    r"wajib|harus|tepat|sama\s+dengan|maksimalkan|minimalkan|keuntungan|biaya|"
    r"at\s+most|at\s+least|must|cannot\s+exceed|no\s+more\s+than|no\s+less\s+than|"
    r"maximum|minimum|maximize|minimize|capacity|exactly|nonnegative|non-negative"
    r")\b",
    re.IGNORECASE,
)


def normalize_numeric_token(raw: str, language: str = "id") -> Fraction | None:
    """Deterministically normalize Indonesian/English numeric tokens to exact Fraction."""
    s = raw.strip()
    s = re.sub(r"^Rp\.?\s*", "", s, flags=re.IGNORECASE).strip()
    if not s:
        return None
    if "/" in s:
        try:
            return parse_rational(s)
        except ValueError:
            return None

    # Indonesian thousands pattern: e.g. 40.000 or 2.200.000 or 1.500,5
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):
        s_clean = s.replace(".", "").replace(",", ".")
        return Fraction(s_clean)
    # English thousands pattern: e.g. 40,000 or 2,200,000.5
    if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", s):
        s_clean = s.replace(",", "")
        return Fraction(s_clean)
    # Decimal with comma (Indonesian): e.g. 0,5 or 12,25
    if "," in s and "." not in s:
        return Fraction(s.replace(",", "."))
    # Plain integer or dot-decimal
    try:
        return Fraction(s)
    except ValueError:
        return None


def extract_source_numbers(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract all quantitative number occurrences with character offsets from sources."""
    out: list[dict[str, Any]] = []
    for src in sources:
        sid = src["source_id"]
        text = src["text"]
        lang = src.get("language", "id")
        for m in _NUM_TOKEN_RE.finditer(text):
            num_str = m.group(1)
            frac = normalize_numeric_token(num_str, language=lang)
            if frac is None:
                continue
            out.append(
                {
                    "source_id": sid,
                    "char_start": m.start(1),
                    "char_end": m.end(1),
                    "raw_text": num_str,
                    "normalized_rational": format_rational(frac),
                }
            )
    return out


def extract_normative_clauses(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Split source text into sentence/clause spans containing normative OR cues."""
    out: list[dict[str, Any]] = []
    for src in sources:
        sid = src["source_id"]
        text = src["text"]
        # Split on sentence boundaries (. ! ? ; \n) while preserving character offsets
        pos = 0
        for part in re.split(r"(?<=[.!?;])\s+|\n+", text):
            if not part.strip():
                continue
            idx = text.find(part, pos)
            if idx < 0:
                idx = pos
            end = idx + len(part)
            pos = end
            if _NORMATIVE_CLAUSE_CUE_RE.search(part):
                has_num = bool(_NUM_TOKEN_RE.search(part))
                out.append(
                    {
                        "source_id": sid,
                        "char_start": idx,
                        "char_end": end,
                        "text": part.strip(),
                        "has_number": has_num,
                    }
                )
    return out


def _spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return max(a_start, b_start) < min(a_end, b_end)


# ---------------------------------------------------------------------------
# PSV-01: Source Integrity Validator
# ---------------------------------------------------------------------------


def run_psv01_source_integrity(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
) -> tuple[PSVRuleResult, dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Validate PSVE Traceability Bundle schema, source SHA-256 hashes, and exact span slices."""
    t0 = time.perf_counter()
    issues: list[dict[str, Any]] = []

    validator = _get_psve_validator()
    schema_errs = sorted(validator.iter_errors(trace_bundle), key=lambda e: list(e.path))
    for err in schema_errs:
        issues.append(
            {
                "code": "PSV_TRACE_SCHEMA",
                "message": err.message,
                "pointer": "/" + "/".join(str(p) for p in err.path),
            }
        )

    sources_by_id: dict[str, dict[str, Any]] = {}
    spans_by_id: dict[str, dict[str, Any]] = {}

    if not schema_errs:
        for src in trace_bundle["sources"]:
            sid = src["source_id"]
            if sid in sources_by_id:
                issues.append({"code": "PSV_DUP_SOURCE_ID", "message": f"Duplicate source_id {sid!r}"})
            sources_by_id[sid] = src
            actual_hash = hashlib.sha256(src["text"].encode("utf-8")).hexdigest()
            if actual_hash != src["source_sha256"]:
                issues.append(
                    {
                        "code": "PSV_SOURCE_HASH_MISMATCH",
                        "source_id": sid,
                        "expected": src["source_sha256"],
                        "actual": actual_hash,
                    }
                )

        for sp in trace_bundle["spans"]:
            spid = sp["span_id"]
            if spid in spans_by_id:
                issues.append({"code": "PSV_DUP_SPAN_ID", "message": f"Duplicate span_id {spid!r}"})
            spans_by_id[spid] = sp
            sid = sp["source_id"]
            if sid not in sources_by_id:
                issues.append({"code": "PSV_UNKNOWN_SOURCE_REF", "span_id": spid, "source_id": sid})
                continue
            text = sources_by_id[sid]["text"]
            cs, ce = sp["char_start"], sp["char_end"]
            if cs < 0 or ce <= cs or ce > len(text):
                issues.append(
                    {
                        "code": "PSV_SPAN_OUT_OF_BOUNDS",
                        "span_id": spid,
                        "char_start": cs,
                        "char_end": ce,
                        "text_len": len(text),
                    }
                )
            elif text[cs:ce] != sp["exact_quote"]:
                issues.append(
                    {
                        "code": "PSV_SPAN_QUOTE_MISMATCH",
                        "span_id": spid,
                        "expected_slice": text[cs:ce],
                        "claimed_quote": sp["exact_quote"],
                    }
                )

        # Check all span_id references across dispositions, derivations, and links
        def _check_span_ref(spid: str, owner: str) -> None:
            if spid not in spans_by_id:
                issues.append({"code": "PSV_UNKNOWN_SPAN_REF", "owner": owner, "span_id": spid})

        for d in trace_bundle["dispositions"]:
            _check_span_ref(d["span_id"], f"disposition:{d['item_id']}")
        for drv in trace_bundle["derivations"]:
            for spid in drv["source_span_ids"]:
                _check_span_ref(spid, f"derivation:{drv['derivation_id']}")

        req_links_by_id: dict[str, dict[str, Any]] = {}
        for rl in trace_bundle["requirement_links"]:
            rid = rl["requirement_id"]
            req_links_by_id[rid] = rl
            for spid in rl["source_span_ids"]:
                _check_span_ref(spid, f"requirement:{rid}")
            if rl["epistemic_origin"] == "explicit_requirement" and not rl["source_span_ids"]:
                issues.append(
                    {
                        "code": "PSV_MISSING_EXPLICIT_SPAN",
                        "requirement_id": rid,
                        "message": "explicit_requirement must reference at least one verified SourceSpan",
                    }
                )

        # Every PSIR requirement must have a requirement_link (no sourceless requirements — catches P08!)
        for req in psir.get("requirements", []):
            rid = req.get("id", "")
            if rid not in req_links_by_id:
                issues.append(
                    {
                        "code": "PSV_UNLINKED_PSIR_REQUIREMENT",
                        "requirement_id": rid,
                        "message": f"PSIR requirement {rid!r} has no RequirementTraceLink (possible hallucination)",
                    }
                )

        obj_link = trace_bundle["objective_link"]
        for spid in obj_link["source_span_ids"]:
            _check_span_ref(spid, f"objective:{obj_link['objective_id']}")
        if obj_link["epistemic_origin"] == "explicit_requirement" and not obj_link["source_span_ids"]:
            issues.append(
                {
                    "code": "PSV_MISSING_EXPLICIT_SPAN",
                    "objective_id": obj_link["objective_id"],
                }
            )

        for fl in trace_bundle["decision_field_links"]:
            for spid in fl["source_span_ids"]:
                _check_span_ref(spid, f"decision_field:{fl['field_id']}")

    corpus_sha = (
        compute_corpus_sha256(trace_bundle.get("sources", []))
        if isinstance(trace_bundle.get("sources"), list)
        else ""
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    res = PSVRuleResult(
        rule_id="PSV-01",
        module="source_integrity",
        severity=PSVSeverity.BLOCKING,
        status=PSVRuleStatus.FAILED if issues else PSVRuleStatus.PASSED,
        elapsed_ms=elapsed_ms,
        evidence={
            "corpus_sha256": corpus_sha,
            "sources_checked": len(sources_by_id),
            "spans_checked": len(spans_by_id),
            "issues": issues,
        },
    )
    return res, sources_by_id, spans_by_id


# ---------------------------------------------------------------------------
# PSV-02: Requirement Coverage Validator (Forward Grounding & Dead Data)
# ---------------------------------------------------------------------------


def _collect_referenced_data_pointers(psir: dict[str, Any]) -> set[str]:
    refs: set[str] = set()

    for fdef in psir.get("decision_space", []):
        for ax in fdef.get("axes", []):
            if isinstance(ax, str):
                refs.add(ax)

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            ptr = node.get("pointer")
            if isinstance(ptr, str) and ptr.startswith("/data/"):
                refs.add(ptr)
            in_ptr = node.get("in")
            if isinstance(in_ptr, str) and in_ptr.startswith("/data/"):
                refs.add(in_ptr)
            tbl = node.get("table")
            if isinstance(tbl, str) and tbl.startswith("/data/"):
                refs.add(tbl)
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for x in node:
                _walk(x)

    for req in psir.get("requirements", []):
        _walk(req.get("predicate"))
    for obs in psir.get("observations", []):
        _walk(obs.get("definition"))
        for ax in obs.get("axes", []):
            if isinstance(ax, str):
                refs.add(ax)
    _walk(psir.get("objective", {}).get("expression"))
    return refs


def run_psv02_requirement_coverage(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    sources_by_id: dict[str, dict[str, Any]],
    spans_by_id: dict[str, dict[str, Any]],
) -> PSVRuleResult:
    """Detect omitted source numbers/clauses (forward coverage) and unused dead /data keys."""
    t0 = time.perf_counter()
    sources = list(sources_by_id.values())
    dispositions = trace_bundle.get("dispositions", [])

    source_numbers = extract_source_numbers(sources)
    unmapped_numbers: list[dict[str, Any]] = []
    irrelevant_items: list[dict[str, Any]] = []
    unsupported_items: list[dict[str, Any]] = []

    # Build lookup of dispositions with their resolved source span coordinates
    disp_spans: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for d in dispositions:
        sp = spans_by_id.get(d["span_id"])
        if sp is not None:
            disp_spans.append((d, sp))
        if d["status"] == "IRRELEVANT":
            irrelevant_items.append({"item_id": d["item_id"], "raw_text": d["raw_text"], "justification": d.get("justification", "")})
        elif d["status"] == "UNSUPPORTED":
            unsupported_items.append({"item_id": d["item_id"], "raw_text": d["raw_text"], "justification": d.get("justification", "")})

    # 1. Every source number must be covered by at least one non-UNMAPPED disposition
    for num in source_numbers:
        matching = [
            d
            for d, sp in disp_spans
            if sp["source_id"] == num["source_id"]
            and _spans_overlap(sp["char_start"], sp["char_end"], num["char_start"], num["char_end"])
        ]
        if not matching:
            unmapped_numbers.append({**num, "reason": "no_disposition_record"})
        elif all(d["status"] == "UNMAPPED" for d in matching):
            unmapped_numbers.append({**num, "reason": "explicitly_unmapped"})

    # Also catch any explicit UNMAPPED disposition even if qualitative
    explicit_unmapped = [d["item_id"] for d in dispositions if d["status"] == "UNMAPPED"]

    # 2. Normative clause coverage
    norm_clauses = extract_normative_clauses(sources)
    linked_spans: list[dict[str, Any]] = []
    for rl in trace_bundle.get("requirement_links", []):
        for spid in rl.get("source_span_ids", []):
            if spid in spans_by_id:
                linked_spans.append(spans_by_id[spid])
    for spid in trace_bundle.get("objective_link", {}).get("source_span_ids", []):
        if spid in spans_by_id:
            linked_spans.append(spans_by_id[spid])
    for fl in trace_bundle.get("decision_field_links", []):
        for spid in fl.get("source_span_ids", []):
            if spid in spans_by_id:
                linked_spans.append(spans_by_id[spid])
    for d, sp in disp_spans:
        if d["status"] in ("MAPPED", "DERIVED", "IRRELEVANT", "AMBIGUOUS", "UNSUPPORTED"):
            linked_spans.append(sp)

    omitted_quant_clauses: list[dict[str, Any]] = []
    unlinked_qual_clauses: list[dict[str, Any]] = []
    for cl in norm_clauses:
        covered = any(
            sp["source_id"] == cl["source_id"]
            and _spans_overlap(sp["char_start"], sp["char_end"], cl["char_start"], cl["char_end"])
            for sp in linked_spans
        )
        if not covered:
            if cl["has_number"]:
                omitted_quant_clauses.append(cl)
            else:
                unlinked_qual_clauses.append(cl)

    # 3. Dead-data check: top-level /data/<k> keys not referenced in PSIR AST
    refs = _collect_referenced_data_pointers(psir)
    dead_data_pointers: list[str] = []
    for k in psir.get("data", {}):
        ptr = f"/data/{k}"
        if not any(r == ptr or r.startswith(ptr + "/") for r in refs):
            dead_data_pointers.append(ptr)

    if unsupported_items:
        status = PSVRuleStatus.UNSUPPORTED
    elif unmapped_numbers or explicit_unmapped or omitted_quant_clauses or dead_data_pointers:
        status = PSVRuleStatus.FAILED
    elif unlinked_qual_clauses:
        status = PSVRuleStatus.INCONCLUSIVE
    else:
        status = PSVRuleStatus.PASSED

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return PSVRuleResult(
        rule_id="PSV-02",
        module="requirement_coverage",
        severity=PSVSeverity.BLOCKING,
        status=status,
        elapsed_ms=elapsed_ms,
        evidence={
            "source_numbers_found": len(source_numbers),
            "unmapped_numbers": unmapped_numbers,
            "explicit_unmapped_ids": explicit_unmapped,
            "omitted_quantitative_clauses": omitted_quant_clauses,
            "unlinked_qualitative_clauses": unlinked_qual_clauses,
            "dead_data_pointers": dead_data_pointers,
            "irrelevant_items": irrelevant_items,
            "unsupported_items": unsupported_items,
        },
    )


# ---------------------------------------------------------------------------
# PSV-03: Data Grounding Validator (Reverse Grounding & Exact DerivationProof)
# ---------------------------------------------------------------------------


def _collect_psir_numeric_leaves(psir: dict[str, Any]) -> list[tuple[str, Fraction]]:
    leaves: list[tuple[str, Fraction]] = []

    def _walk_data(node: Any, ptr: str) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                _walk_data(v, f"{ptr}/{k}")
        elif isinstance(node, list):
            for idx, v in enumerate(node):
                _walk_data(v, f"{ptr}/{idx}")
        elif isinstance(node, str):
            try:
                leaves.append((ptr, parse_rational(node)))
            except ValueError:
                pass

    _walk_data(psir.get("data", {}), "/data")

    # Also collect non-trivial inline numeric constants in declarative predicates & objective
    def _walk_ast(node: Any, ptr: str) -> None:
        if isinstance(node, dict):
            if node.get("op") == "const" and isinstance(node.get("value"), str):
                try:
                    val = parse_rational(node["value"])
                    # Structural {0, 1, -1} are standard nonnegativity/binary constants
                    if val not in (Fraction(0), Fraction(1), Fraction(-1)):
                        leaves.append((ptr, val))
                except ValueError:
                    pass
            for k, v in node.items():
                _walk_ast(v, f"{ptr}/{k}")
        elif isinstance(node, list):
            for idx, v in enumerate(node):
                _walk_ast(v, f"{ptr}/{idx}")

    for idx, req in enumerate(psir.get("requirements", [])):
        _walk_ast(req.get("predicate"), f"/requirements/{idx}/predicate")
    _walk_ast(psir.get("objective", {}).get("expression"), "/objective/expression")
    return leaves


def _evaluate_derivation_exact(drv: dict[str, Any]) -> tuple[Fraction | None, str | None]:
    raw_vals = [parse_rational(v) for v in drv["raw_values"]]
    op = drv["operation"]
    factor = parse_rational(drv["exact_factor"]) if drv.get("exact_factor") is not None else None

    if op in ("unit_conversion", "scale"):
        if factor is None or len(raw_vals) != 1:
            return None, f"Operation {op!r} requires 1 raw_value and exact_factor"
        return raw_vals[0] * factor, None
    if op == "sum":
        return sum(raw_vals, Fraction(0)), None
    if op == "difference":
        if len(raw_vals) != 2:
            return None, "Operation 'difference' requires exactly 2 raw_values"
        return raw_vals[0] - raw_vals[1], None
    if op == "ratio":
        if len(raw_vals) != 2 or raw_vals[1] == 0:
            return None, "Operation 'ratio' requires 2 raw_values with non-zero denominator"
        return raw_vals[0] / raw_vals[1], None
    if op == "negation":
        if len(raw_vals) != 1:
            return None, "Operation 'negation' requires 1 raw_value"
        return -raw_vals[0], None
    return None, f"Unsupported derivation operation {op!r}"


def run_psv03_data_grounding(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    sources_by_id: dict[str, dict[str, Any]],
    spans_by_id: dict[str, dict[str, Any]],
) -> PSVRuleResult:
    """Verify reverse grounding of every PSIR numeric leaf, DerivationProof arithmetic, and disposition validity."""
    t0 = time.perf_counter()
    dispositions = trace_bundle.get("dispositions", [])
    derivations_by_id = {d["derivation_id"]: d for d in trace_bundle.get("derivations", [])}
    open_q_ids = {q.get("id") for q in psir.get("open_questions", [])}

    issues: list[dict[str, Any]] = []
    verified_derivations: list[str] = []
    has_unsupported = False

    # Map target_pointer -> list[DispositionRecord]
    by_target: dict[str, list[dict[str, Any]]] = {}
    for d in dispositions:
        st = d["status"]
        sp = spans_by_id.get(d["span_id"])
        if st == "UNSUPPORTED":
            has_unsupported = True
        elif st == "IRRELEVANT":
            if not str(d.get("justification", "")).strip():
                issues.append({"code": "PSV_IRRELEVANT_MISSING_JUSTIFICATION", "item_id": d["item_id"]})
        elif st == "AMBIGUOUS":
            qid = d.get("question_id")
            if not qid or qid not in open_q_ids:
                issues.append({"code": "PSV_AMBIGUOUS_MISSING_QUESTION", "item_id": d["item_id"], "question_id": qid})
        elif st in ("MAPPED", "DERIVED"):
            tptrs = d.get("target_pointers", [])
            if not tptrs:
                issues.append({"code": "PSV_MAPPED_NO_TARGET", "item_id": d["item_id"]})
            for tp in tptrs:
                ok_ptr, _ = resolve_json_pointer(psir, tp)
                if not ok_ptr:
                    issues.append({"code": "PSV_INVALID_TARGET_POINTER", "item_id": d["item_id"], "pointer": tp})
                by_target.setdefault(tp, []).append(d)
            # Verify normalized_rational actually matches the span text when item_kind == "number"
            if d["item_kind"] == "number" and sp is not None and d.get("normalized_rational") is not None:
                lang = sources_by_id.get(sp["source_id"], {}).get("language", "id")
                nums_in_span = [
                    normalize_numeric_token(m.group(1), language=lang)
                    for m in _NUM_TOKEN_RE.finditer(sp["exact_quote"])
                ]
                claimed_norm = parse_rational(d["normalized_rational"])
                if claimed_norm not in nums_in_span:
                    issues.append(
                        {
                            "code": "PSV_SPAN_NUMBER_MISMATCH",
                            "item_id": d["item_id"],
                            "claimed": d["normalized_rational"],
                            "span_quote": sp["exact_quote"],
                        }
                    )

    # Verify all DerivationProofs mathematically
    for drv_id, drv in derivations_by_id.items():
        computed, err = _evaluate_derivation_exact(drv)
        if err is not None or computed is None:
            issues.append({"code": "PSV_DERIVATION_INVALID", "derivation_id": drv_id, "message": err})
            continue
        target_val = parse_rational(drv["target_value"])
        if computed != target_val:
            issues.append(
                {
                    "code": "PSV_DERIVATION_MISMATCH",
                    "derivation_id": drv_id,
                    "computed": format_rational(computed),
                    "claimed_target_value": drv["target_value"],
                }
            )
            continue
        # Verify raw_values actually appear in the cited source_span_ids
        span_nums: set[Fraction] = set()
        for spid in drv["source_span_ids"]:
            sp = spans_by_id.get(spid)
            if sp is None:
                continue
            lang = sources_by_id.get(sp["source_id"], {}).get("language", "id")
            for m in _NUM_TOKEN_RE.finditer(sp["exact_quote"]):
                f = normalize_numeric_token(m.group(1), language=lang)
                if f is not None:
                    span_nums.add(f)
        for rv in drv["raw_values"]:
            if parse_rational(rv) not in span_nums:
                issues.append(
                    {
                        "code": "PSV_DERIVATION_RAW_UNGROUNDED",
                        "derivation_id": drv_id,
                        "raw_value": rv,
                    }
                )
        else:
            verified_derivations.append(drv_id)

    # Reverse numeric grounding on every PSIR numeric leaf
    psir_leaves = _collect_psir_numeric_leaves(psir)
    for ptr, exact_val in psir_leaves:
        linked_disps = by_target.get(ptr, [])
        if not linked_disps:
            issues.append(
                {
                    "code": "PSV_UNGROUNDED_DATA",
                    "pointer": ptr,
                    "value": format_rational(exact_val),
                    "message": f"PSIR numeric value {format_rational(exact_val)} at {ptr} has no grounding disposition",
                }
            )
            continue

        matched_any = False
        for d in linked_disps:
            if d["status"] == "MAPPED" and d.get("normalized_rational") is not None:
                if parse_rational(d["normalized_rational"]) == exact_val:
                    matched_any = True
                    break
            elif d["status"] == "DERIVED":
                drv_id = d.get("derivation_id")
                drv = derivations_by_id.get(drv_id) if drv_id else None
                if drv is not None and drv["target_pointer"] == ptr:
                    computed, err = _evaluate_derivation_exact(drv)
                    if err is None and computed == exact_val:
                        matched_any = True
                        break
        if not matched_any:
            missing_drv_ids = [
                d["item_id"]
                for d in linked_disps
                if d["status"] == "DERIVED" and not d.get("derivation_id")
            ]
            hint = (
                f"DERIVED disposition(s) {missing_drv_ids} must reference a matching derivation_id in derivations[] with target_pointer={ptr}."
                if missing_drv_ids
                else f"No MAPPED disposition normalized_rational or linked DERIVED derivation_id matches psir value {format_rational(exact_val)} at {ptr}."
            )
            issues.append(
                {
                    "code": "PSV_VALUE_MISMATCH",
                    "pointer": ptr,
                    "psir_value": format_rational(exact_val),
                    "dispositions": [d["item_id"] for d in linked_disps],
                    "message": hint,
                }
            )

    if has_unsupported and not issues:
        status = PSVRuleStatus.UNSUPPORTED
    elif issues:
        status = PSVRuleStatus.FAILED
    else:
        status = PSVRuleStatus.PASSED

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return PSVRuleResult(
        rule_id="PSV-03",
        module="data_grounding",
        severity=PSVSeverity.BLOCKING,
        status=status,
        elapsed_ms=elapsed_ms,
        evidence={
            "checked_numeric_leaves": len(psir_leaves),
            "verified_derivations": verified_derivations,
            "issues": issues,
        },
    )


# ---------------------------------------------------------------------------
# PSV-04: Semantic Grounding Validator (Operators, Direction, Domain, Binding)
# ---------------------------------------------------------------------------

_UPPER_BOUND_CUES = re.compile(
    r"\b(maksimal|maksimum|paling\s+banyak|batas\s+atas|kapasitas|tidak\s+melebihi|tidak\s+lebih\s+dari|at\s+most|no\s+more\s+than|cannot\s+exceed|maximum|capacity)\b",
    re.IGNORECASE,
)
_LOWER_BOUND_CUES = re.compile(
    r"\b(minimal|minimum|paling\s+sedikit|sekurang-kurangnya|tidak\s+kurang\s+dari|tidak\s+boleh\s+kurang|wajib\s+memenuhi|tidak\s+boleh\s+negatif|nonnegatif|at\s+least|no\s+less\s+than|nonnegative|non-negative)\b",
    re.IGNORECASE,
)
_EQUALITY_CUES = re.compile(
    r"\b(tepat|persis|harus\s+sama\s+dengan|sama\s+dengan|exactly|equal\s+to)\b",
    re.IGNORECASE,
)
_DOUBLE_NEGATION_RE = re.compile(
    r"\b(tidak|bukan|jangan|not|no)\b[^.;,]{0,25}\b(tidak|bukan|jangan|not|no)\b",
    re.IGNORECASE,
)
_MAX_OBJ_CUES = re.compile(
    r"\b(maksimalkan|keuntungan\s+(?:perusahaan\s+)?maksimal|laba\s+maksimal|profit\s+maksimal|sebesar-besarnya|maximize|maximum\s+profit)\b",
    re.IGNORECASE,
)
_MIN_OBJ_CUES = re.compile(
    r"\b(minimalkan|biaya\s+(?:total\s+)?minimal|biaya\s+terendah|ongkos\s+terkecil|sekecil-kecilnya|minimize|minimum\s+cost)\b",
    re.IGNORECASE,
)
_CONT_DOMAIN_CUES = re.compile(
    r"\b(pecahan|kontinu|desimal|riil|real|fractional|continuous)\b",
    re.IGNORECASE,
)
_INT_DOMAIN_CUES = re.compile(
    r"\b(bilangan\s+bulat|harus\s+bulat|utuh|tidak\s+boleh\s+pecahan|integer|whole\s+number)\b",
    re.IGNORECASE,
)
_BIN_DOMAIN_CUES = re.compile(
    r"\b(biner|0\s+atau\s+1|ya\s+atau\s+tidak|pilih\s+atau\s+tidak|binary)\b",
    re.IGNORECASE,
)


def _extract_primary_predicate_op(pred: dict[str, Any]) -> tuple[str | None, bool]:
    """Extract primary relation op from a declarative PSIR predicate and note if LHS is negated."""
    if not isinstance(pred, dict):
        return None, False
    op = pred.get("op")
    if op == "forall":
        return _extract_primary_predicate_op(pred.get("body", {}))
    if op in ("le", "ge", "eq", "lt", "gt"):
        # Check simple negation sign flip: if left is neg(...) and right is neg(...) or negative const
        left = pred.get("left", {})
        if isinstance(left, dict) and left.get("op") == "neg":
            flipped = {"le": "ge", "ge": "le", "lt": "gt", "gt": "lt", "eq": "eq"}[op]
            return flipped, True
        return op, False
    if op in ("is_int", "is_binary", "implies", "and", "or"):
        return op, False
    return None, False


def _psir_field_has_domain_predicate(psir: dict[str, Any], field_id: str) -> str:
    """Detect effective mathematical domain enforced on `field_id` in PSIR ('binary'|'integer'|'real')."""
    found_int = False
    found_bin = False

    def _walk(node: Any) -> None:
        nonlocal found_int, found_bin
        if not isinstance(node, dict):
            return
        op = node.get("op")
        if op == "is_binary":
            arg = node.get("arg", {})
            if isinstance(arg, dict) and arg.get("op") == "decision" and arg.get("field") == field_id:
                found_bin = True
        elif op == "is_int":
            arg = node.get("arg", {})
            if isinstance(arg, dict) and arg.get("op") == "decision" and arg.get("field") == field_id:
                found_int = True
        for v in node.values():
            if isinstance(v, dict):
                _walk(v)
            elif isinstance(v, list):
                for x in v:
                    _walk(x)

    for req in psir.get("requirements", []):
        _walk(req.get("predicate"))
    if found_bin:
        return "binary"
    if found_int:
        return "integer"
    # Fallback to decision_space value_type metadata
    for fdef in psir.get("decision_space", []):
        if fdef.get("id") == field_id:
            vt = fdef.get("value_type", "real")
            if vt in ("binary", "integer"):
                return vt
    return "real"


def _infer_clause_relation_cue(text: str) -> tuple[str | None, str | None]:
    """Infer expected relation ('le'|'ge'|'eq') from span text with negation & conflict safety."""
    if _DOUBLE_NEGATION_RE.search(text):
        return None, "complex_double_negation"
    has_up = bool(_UPPER_BOUND_CUES.search(text))
    has_lo = bool(_LOWER_BOUND_CUES.search(text))
    has_eq = bool(_EQUALITY_CUES.search(text))
    matches = sum([has_up, has_lo, has_eq])
    if matches > 1:
        return None, "conflicting_relation_cues_in_span"
    if has_up:
        return "le", None
    if has_lo:
        return "ge", None
    if has_eq:
        return "eq", None
    return None, "no_recognized_relation_cue"


def _check_entity_value_bindings_in_text(
    bindings: list[dict[str, Any]],
    span_texts: list[str],
    psir: dict[str, Any],
    language: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Check whether PSIR entity->value bindings match the source text proximity pairing (catches P10)."""
    mismatches: list[dict[str, Any]] = []
    checked: list[dict[str, Any]] = []
    if len(bindings) < 2:
        return checked, mismatches

    full_text = " ".join(span_texts)
    # Find closest numeric token following each entity mention within the same clause
    entity_inferred_val: dict[str, Fraction] = {}
    clauses = re.split(r"(?<!\d)[.;,](?!\d)|\n+|\bsedangkan\b|\bwhile\b|\band\b", full_text, flags=re.IGNORECASE)
    for b in bindings:
        ent = b["entity"]
        ent_re = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(ent)}(?![A-Za-z0-9_])")
        for cl in clauses:
            em = ent_re.search(cl)
            if em is None:
                continue
            # Ensure this clause mentions ONLY this entity among the bound entities
            other_present = any(
                ob["entity"] != ent
                and re.search(rf"(?<![A-Za-z0-9_]){re.escape(ob['entity'])}(?![A-Za-z0-9_])", cl)
                for ob in bindings
            )
            if other_present:
                continue
            nums = [
                (m.start(1), normalize_numeric_token(m.group(1), language=language))
                for m in _NUM_TOKEN_RE.finditer(cl)
            ]
            nums_after = [(pos, val) for pos, val in nums if val is not None and pos >= em.end()]
            if len(nums_after) == 1:
                entity_inferred_val[ent] = nums_after[0][1]
                break

    for b in bindings:
        ent = b["entity"]
        ptr = b["target_pointer"]
        ok_ptr, raw_psir_val = resolve_json_pointer(psir, ptr)
        if not ok_ptr or not isinstance(raw_psir_val, str):
            continue
        actual_val = parse_rational(raw_psir_val)
        expected_val = parse_rational(b["expected_value"])
        checked.append({"entity": ent, "pointer": ptr, "psir_value": format_rational(actual_val)})
        if actual_val != expected_val:
            mismatches.append(
                {
                    "code": "PSV_ENTITY_VALUE_BINDING_MISMATCH",
                    "entity": ent,
                    "pointer": ptr,
                    "psir_value": format_rational(actual_val),
                    "expected_value": format_rational(expected_val),
                }
            )
        elif ent in entity_inferred_val and entity_inferred_val[ent] != actual_val:
            mismatches.append(
                {
                    "code": "PSV_ENTITY_VALUE_SWAP",
                    "entity": ent,
                    "pointer": ptr,
                    "psir_value": format_rational(actual_val),
                    "source_clause_value": format_rational(entity_inferred_val[ent]),
                }
            )
    return checked, mismatches


def run_psv04_semantic_grounding(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    sources_by_id: dict[str, dict[str, Any]],
    spans_by_id: dict[str, dict[str, Any]],
) -> PSVRuleResult:
    """Deterministic Semantic Operator Grounding (relation polarity, objective direction, domain, entity-value binding)."""
    t0 = time.perf_counter()
    mismatches: list[dict[str, Any]] = []
    inconclusive_items: list[dict[str, Any]] = []
    reqs_by_id = {r["id"]: r for r in psir.get("requirements", [])}

    # 1. Requirement relation operator & binding grounding
    checked_reqs = 0
    for rl in trace_bundle.get("requirement_links", []):
        rid = rl["requirement_id"]
        if rl["epistemic_origin"] != "explicit_requirement":
            continue
        req = reqs_by_id.get(rid)
        if req is None:
            continue
        checked_reqs += 1
        span_texts = [spans_by_id[s]["exact_quote"] for s in rl["source_span_ids"] if s in spans_by_id]
        combined = " ".join(span_texts)
        lang = (
            sources_by_id.get(spans_by_id[rl["source_span_ids"][0]]["source_id"], {}).get("language", "id")
            if rl["source_span_ids"] and rl["source_span_ids"][0] in spans_by_id
            else "id"
        )

        actual_op, _ = _extract_primary_predicate_op(req.get("predicate", {}))
        if actual_op in ("le", "ge", "eq"):
            expected_op, reason = _infer_clause_relation_cue(combined)
            if expected_op is not None and expected_op != actual_op:
                mismatches.append(
                    {
                        "code": "PSV_OPERATOR_POLARITY_MISMATCH",
                        "requirement_id": rid,
                        "expected_relation": expected_op,
                        "actual_relation": actual_op,
                        "source_quote": combined,
                    }
                )
            elif expected_op is None and reason in ("complex_double_negation", "conflicting_relation_cues_in_span"):
                inconclusive_items.append({"requirement_id": rid, "reason": reason, "source_quote": combined})
        elif actual_op in ("is_int", "is_binary"):
            pass

        if rl.get("entity_value_bindings"):
            _, b_mism = _check_entity_value_bindings_in_text(rl["entity_value_bindings"], span_texts, psir, lang)
            mismatches.extend(b_mism)

    # 2. Objective direction & binding grounding
    obj_link = trace_bundle.get("objective_link", {})
    obj_span_texts = [spans_by_id[s]["exact_quote"] for s in obj_link.get("source_span_ids", []) if s in spans_by_id]
    obj_combined = " ".join(obj_span_texts)
    obj_lang = (
        sources_by_id.get(spans_by_id[obj_link["source_span_ids"][0]]["source_id"], {}).get("language", "id")
        if obj_link.get("source_span_ids") and obj_link["source_span_ids"][0] in spans_by_id
        else "id"
    )
    actual_dir = psir.get("objective", {}).get("direction")
    has_max = bool(_MAX_OBJ_CUES.search(obj_combined))
    has_min = bool(_MIN_OBJ_CUES.search(obj_combined))
    if has_max and has_min:
        inconclusive_items.append({"objective_id": obj_link.get("objective_id"), "reason": "conflicting_objective_cues"})
    elif has_max and actual_dir != "max":
        mismatches.append(
            {
                "code": "PSV_OBJECTIVE_DIRECTION_MISMATCH",
                "expected_direction": "max",
                "actual_direction": actual_dir,
                "source_quote": obj_combined,
            }
        )
    elif has_min and actual_dir != "min":
        mismatches.append(
            {
                "code": "PSV_OBJECTIVE_DIRECTION_MISMATCH",
                "expected_direction": "min",
                "actual_direction": actual_dir,
                "source_quote": obj_combined,
            }
        )
    if obj_link.get("entity_value_bindings"):
        _, ob_mism = _check_entity_value_bindings_in_text(obj_link["entity_value_bindings"], obj_span_texts, psir, obj_lang)
        mismatches.extend(ob_mism)

    # 3. Explicit domain grounding on decision_field_links (catches P07!)
    checked_domains = 0
    for fl in trace_bundle.get("decision_field_links", []):
        fid = fl["field_id"]
        f_texts = [spans_by_id[s]["exact_quote"] for s in fl.get("source_span_ids", []) if s in spans_by_id]
        f_combined = " ".join(f_texts)
        if not f_combined:
            continue
        checked_domains += 1
        actual_dom = _psir_field_has_domain_predicate(psir, fid)
        says_int = bool(_INT_DOMAIN_CUES.search(f_combined))
        says_cont = bool(_CONT_DOMAIN_CUES.search(f_combined)) and not re.search(
            r"tidak\s+boleh\s+pecahan", f_combined, re.IGNORECASE
        )
        says_bin = bool(_BIN_DOMAIN_CUES.search(f_combined))

        if says_cont and actual_dom != "real":
            mismatches.append(
                {
                    "code": "PSV_DOMAIN_CONFLICT",
                    "field_id": fid,
                    "expected_domain": "real",
                    "actual_domain": actual_dom,
                    "source_quote": f_combined,
                }
            )
        elif says_int and actual_dom != "integer":
            mismatches.append(
                {
                    "code": "PSV_DOMAIN_CONFLICT",
                    "field_id": fid,
                    "expected_domain": "integer",
                    "actual_domain": actual_dom,
                    "source_quote": f_combined,
                }
            )
        elif says_bin and actual_dom != "binary":
            mismatches.append(
                {
                    "code": "PSV_DOMAIN_CONFLICT",
                    "field_id": fid,
                    "expected_domain": "binary",
                    "actual_domain": actual_dom,
                    "source_quote": f_combined,
                }
            )

    if mismatches:
        status = PSVRuleStatus.FAILED
    elif inconclusive_items:
        status = PSVRuleStatus.INCONCLUSIVE
    else:
        status = PSVRuleStatus.PASSED

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return PSVRuleResult(
        rule_id="PSV-04",
        module="semantic_grounding",
        severity=PSVSeverity.BLOCKING,
        status=status,
        elapsed_ms=elapsed_ms,
        evidence={
            "checked_requirements": checked_reqs,
            "checked_domains": checked_domains,
            "mismatches": mismatches,
            "inconclusive_items": inconclusive_items,
        },
    )


# ---------------------------------------------------------------------------
# PSV-05: Dimensional Validator (Canonical Conversions & PSIR Unit Algebra)
# ---------------------------------------------------------------------------

_UNIT_ALIASES: dict[str, str] = {
    "gram": "g",
    "gr": "g",
    "g": "g",
    "kilogram": "kg",
    "kg": "kg",
    "mg": "mg",
    "miligram": "mg",
    "ton": "ton",
    "jam": "hr",
    "hour": "hr",
    "hours": "hr",
    "hr": "hr",
    "menit": "min",
    "minute": "min",
    "minutes": "min",
    "min": "min",
    "detik": "sec",
    "second": "sec",
    "sec": "sec",
    "cm": "cm",
    "m": "m",
    "meter": "m",
    "km": "km",
    "rp": "idr",
    "idr": "idr",
    "ribu_idr": "ribu_idr",
    "juta_idr": "juta_idr",
    "unit": "unit",
    "one": "1",
    "1": "1",
}

_CANONICAL_UNIT_CONVERSIONS: dict[tuple[str, str], Fraction] = {
    ("g", "kg"): Fraction(1, 1000),
    ("kg", "g"): Fraction(1000),
    ("mg", "g"): Fraction(1, 1000),
    ("g", "mg"): Fraction(1000),
    ("mg", "kg"): Fraction(1, 1_000_000),
    ("kg", "mg"): Fraction(1_000_000),
    ("kg", "ton"): Fraction(1, 1000),
    ("ton", "kg"): Fraction(1000),
    ("min", "hr"): Fraction(1, 60),
    ("hr", "min"): Fraction(60),
    ("sec", "min"): Fraction(1, 60),
    ("min", "sec"): Fraction(60),
    ("sec", "hr"): Fraction(1, 3600),
    ("hr", "sec"): Fraction(3600),
    ("cm", "m"): Fraction(1, 100),
    ("m", "cm"): Fraction(100),
    ("m", "km"): Fraction(1, 1000),
    ("km", "m"): Fraction(1000),
    ("ribu_idr", "idr"): Fraction(1000),
    ("idr", "ribu_idr"): Fraction(1, 1000),
    ("juta_idr", "idr"): Fraction(1_000_000),
    ("idr", "juta_idr"): Fraction(1, 1_000_000),
}


def _norm_unit_name(u: str) -> str:
    return _UNIT_ALIASES.get(u.strip().lower(), u.strip().lower())


def _clean_dim(d: dict[str, int]) -> dict[str, int]:
    return {k: v for k, v in d.items() if v != 0}


def _mul_dim(a: dict[str, int], b: dict[str, int]) -> dict[str, int]:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) + v
    return _clean_dim(out)


def _div_dim(a: dict[str, int], b: dict[str, int]) -> dict[str, int]:
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, 0) - v
    return _clean_dim(out)


def run_psv05_dimensional(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
) -> PSVRuleResult:
    """Validate unit conversion derivations against exact canonical table and check PSIR expression dimensions."""
    t0 = time.perf_counter()
    errors: list[dict[str, Any]] = []
    inconclusive: list[dict[str, Any]] = []
    verified_conversions: list[str] = []

    # 1. Verify all unit_conversion DerivationProofs against exact canonical conversion table (catches P11, passes P12!)
    for drv in trace_bundle.get("derivations", []):
        if drv.get("operation") != "unit_conversion":
            continue
        drv_id = drv["derivation_id"]
        ru = _norm_unit_name(drv.get("raw_unit", ""))
        tu = _norm_unit_name(drv.get("target_unit", ""))
        if not ru or not tu:
            inconclusive.append({"derivation_id": drv_id, "reason": "missing_raw_or_target_unit"})
            continue
        if ru == tu:
            expected_factor = Fraction(1)
        elif (ru, tu) in _CANONICAL_UNIT_CONVERSIONS:
            expected_factor = _CANONICAL_UNIT_CONVERSIONS[(ru, tu)]
        else:
            inconclusive.append({"derivation_id": drv_id, "reason": f"unknown_conversion:{ru}->{tu}"})
            continue

        actual_factor = parse_rational(drv["exact_factor"]) if drv.get("exact_factor") is not None else None
        if actual_factor != expected_factor:
            errors.append(
                {
                    "code": "PSV_UNIT_CONVERSION_ERROR",
                    "derivation_id": drv_id,
                    "conversion": f"{ru}->{tu}",
                    "expected_factor": format_rational(expected_factor),
                    "actual_factor": format_rational(actual_factor) if actual_factor is not None else None,
                }
            )
        else:
            verified_conversions.append(drv_id)

    # 2. Optional dimensional exponent algebra on PSIR declarative expressions when data_units provided
    data_units_raw: dict[str, dict[str, int]] = trace_bundle.get("data_units") or {}
    expr_checks = 0
    if data_units_raw and psir.get("contract") == "declarative":
        field_dims: dict[str, dict[str, int]] = {}
        for fdef in psir.get("decision_space", []):
            u = _norm_unit_name(fdef.get("unit", "1"))
            field_dims[fdef["id"]] = {} if u == "1" else {u: 1}

        data_dims = {ptr: _clean_dim({_norm_unit_name(k): v for k, v in d.items()}) for ptr, d in data_units_raw.items()}

        def _infer_expr_dim(node: Any, ptr: str) -> dict[str, int] | None:
            if not isinstance(node, dict):
                return None
            op = node.get("op")
            if op == "decision":
                return field_dims.get(node.get("field", ""))
            if op == "data":
                p = node.get("pointer", "")
                return data_dims.get(p)
            if op == "const":
                return None  # dimensionless or context-inferred scalar
            if op in ("neg", "abs"):
                return _infer_expr_dim(node.get("arg"), f"{ptr}/arg")
            if op == "sum":
                return _infer_expr_dim(node.get("body"), f"{ptr}/body")
            if op == "add":
                dims = [_infer_expr_dim(a, f"{ptr}/args/{i}") for i, a in enumerate(node.get("args", []))]
                non_none = [d for d in dims if d is not None]
                if not non_none:
                    return None
                first = non_none[0]
                for d in non_none[1:]:
                    if d != first:
                        errors.append({"code": "PSV_DIM_ADD_MISMATCH", "pointer": ptr, "dims": [first, d]})
                return first
            if op == "sub":
                ld = _infer_expr_dim(node.get("left"), f"{ptr}/left")
                rd = _infer_expr_dim(node.get("right"), f"{ptr}/right")
                if ld is not None and rd is not None and ld != rd:
                    errors.append({"code": "PSV_DIM_SUB_MISMATCH", "pointer": ptr, "dims": [ld, rd]})
                return ld if ld is not None else rd
            if op == "mul":
                ld = _infer_expr_dim(node.get("left"), f"{ptr}/left")
                rd = _infer_expr_dim(node.get("right"), f"{ptr}/right")
                if ld is not None and rd is not None:
                    return _mul_dim(ld, rd)
                return ld if ld is not None else rd
            if op == "div":
                ld = _infer_expr_dim(node.get("left"), f"{ptr}/left")
                rd = _infer_expr_dim(node.get("right"), f"{ptr}/right")
                if ld is not None and rd is not None:
                    return _div_dim(ld, rd)
                return ld
            return None

        def _check_pred(node: Any, ptr: str) -> None:
            nonlocal expr_checks
            if not isinstance(node, dict):
                return
            op = node.get("op")
            if op == "forall":
                _check_pred(node.get("body"), f"{ptr}/body")
            elif op in ("and", "or"):
                for i, a in enumerate(node.get("args", [])):
                    _check_pred(a, f"{ptr}/args/{i}")
            elif op == "implies":
                _check_pred(node.get("if"), f"{ptr}/if")
                _check_pred(node.get("then"), f"{ptr}/then")
            elif op in ("le", "ge", "eq", "lt", "gt"):
                expr_checks += 1
                ld = _infer_expr_dim(node.get("left"), f"{ptr}/left")
                rd = _infer_expr_dim(node.get("right"), f"{ptr}/right")
                if ld is not None and rd is not None and ld != rd:
                    errors.append({"code": "PSV_DIM_REL_MISMATCH", "pointer": ptr, "left_dim": ld, "right_dim": rd})

        for i, req in enumerate(psir.get("requirements", [])):
            _check_pred(req.get("predicate"), f"/requirements/{i}/predicate")

        obj = psir.get("objective", {})
        obj_unit = _norm_unit_name(obj.get("unit", "1"))
        expected_obj_dim = {} if obj_unit == "1" else {obj_unit: 1}
        inferred_obj_dim = _infer_expr_dim(obj.get("expression"), "/objective/expression")
        if inferred_obj_dim is not None:
            expr_checks += 1
            if inferred_obj_dim != expected_obj_dim:
                errors.append(
                    {
                        "code": "PSV_DIM_OBJECTIVE_MISMATCH",
                        "expected_dim": expected_obj_dim,
                        "inferred_dim": inferred_obj_dim,
                    }
                )

    if errors:
        status = PSVRuleStatus.FAILED
    elif inconclusive:
        status = PSVRuleStatus.INCONCLUSIVE
    else:
        status = PSVRuleStatus.PASSED

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return PSVRuleResult(
        rule_id="PSV-05",
        module="dimensional",
        severity=PSVSeverity.BLOCKING,
        status=status,
        elapsed_ms=elapsed_ms,
        evidence={
            "verified_conversions": verified_conversions,
            "expression_checks": expr_checks,
            "errors": errors,
            "inconclusive": inconclusive,
        },
    )
