"""PSVE Phase 6 — Adversarial Benchmark Suite (P01–P20).

Locks immutable natural-language source corpora via SHA-256 and mutates draft PSIR
and Traceability Bundles independently across all 20 adversarial cases P01–P20,
testing PSV-01..PSV-10, MUS minimization, and the 3-dimensional fail-closed PSVE Gate.

Usage:
    PYTHONPATH=. python3 benchmarks/run_psve_adversarial_test.py
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from mmve.psve import (
    BoundednessDiagStatus,
    ConfirmationStatus,
    FeasibilityDiagStatus,
    PSVEGateAction,
    PSVRuleStatus,
    SpecValidationStatus,
    confirm_psve_specification,
    verify_problem_specification,
)


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "benchmarks" / "results" / "psve_adversarial_results.json"


# ---------------------------------------------------------------------------
# Reference Source Corpus & Baseline Builders
# ---------------------------------------------------------------------------

REF_TEXT = (
    "Perusahaan memproduksi produk A dan produk B. "
    "Produk A memberikan keuntungan Rp40.000 per unit, sedangkan produk B memberikan keuntungan Rp30.000 per unit. "
    "Satu unit A perlu 2 jam mesin dan 1 jam tenaga kerja. "
    "Satu unit B perlu 1 jam mesin dan 2 jam tenaga kerja. "
    "Kapasitas mesin maksimal 100 jam. "
    "Kapasitas tenaga kerja maksimal 80 jam. "
    "Jumlah produksi boleh berupa bilangan pecahan dan tidak boleh negatif. "
    "Maksimalkan keuntungan perusahaan."
)


def _span(text: str, span_id: str, quote: str, source_id: str = "src_ref", occurrence: int = 0) -> dict[str, Any]:
    start = -1
    cur = 0
    for _ in range(occurrence + 1):
        start = text.find(quote, cur)
        assert start >= 0, f"Quote {quote!r} not found in source text!"
        cur = start + 1
    return {
        "span_id": span_id,
        "source_id": source_id,
        "char_start": start,
        "char_end": start + len(quote),
        "exact_quote": quote,
    }


def _make_source(text: str, source_id: str = "src_ref", language: str = "id") -> dict[str, Any]:
    return {
        "source_id": source_id,
        "kind": "user_prompt",
        "language": language,
        "text": text,
        "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def build_reference_psir_and_trace() -> tuple[dict[str, Any], dict[str, Any]]:
    """Build the clean, fully grounded reference PSIR + PSVE Traceability Bundle for REF_TEXT."""
    psir: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": "psve_ref_production_lp",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": "psve_ref_v1",
            "mode": "fixed_instance",
            "description": "Production planning 2 products A & B.",
            "exclusions": [],
        },
        "baseline": {"status": "draft"},
        "sources": [{"id": "src_ref", "kind": "user_prompt", "document": "user_input"}],
        "assumptions": [
            {
                "id": "A-DET",
                "statement": "Deterministic fixed instance.",
                "status": "confirmed",
                "source_ids": ["src_ref"],
            }
        ],
        "open_questions": [],
        "data": {
            "products": ["A", "B"],
            "profit": {"A": "40000", "B": "30000"},
            "machine_hr": {"A": "2", "B": "1"},
            "labor_hr": {"A": "1", "B": "2"},
            "machine_cap": "100",
            "labor_cap": "80",
        },
        "data_provenance": [
            {"pointer": f"/data/{k}", "source_id": "src_ref", "transformation": "direct"}
            for k in ("products", "profit", "machine_hr", "labor_hr", "machine_cap", "labor_cap")
        ],
        "decision_space": [
            {"id": "qty", "shape": "total_map", "value_type": "real", "unit": "unit", "axes": ["/data/products"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "R-NONNEG",
                "rule": "nonneg",
                "statement": "qty >= 0.",
                "source_ids": ["src_ref"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "p", "in": "/data/products"}],
                    "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}},
                },
            },
            {
                "id": "R-MACH",
                "rule": "machine_cap",
                "statement": "Machine hours <= 100.",
                "source_ids": ["src_ref"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "p", "in": "/data/products"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/machine_hr", "keys": [{"var": "p"}]},
                            "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/machine_cap"},
                },
            },
            {
                "id": "R-LAB",
                "rule": "labor_cap",
                "statement": "Labor hours <= 80.",
                "source_ids": ["src_ref"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "p", "in": "/data/products"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/labor_hr", "keys": [{"var": "p"}]},
                            "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/labor_cap"},
                },
            },
        ],
        "objective": {
            "id": "OBJ-PROFIT",
            "direction": "max",
            "unit": "IDR",
            "require_reported_value": True,
            "statement": "Maximize total profit.",
            "source_ids": ["src_ref"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "p", "in": "/data/products"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/profit", "keys": [{"var": "p"}]},
                    "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                },
            },
        },
    }

    spans = [
        _span(REF_TEXT, "sp_prods", "produk A dan produk B"),
        _span(REF_TEXT, "sp_prof_sent", "Produk A memberikan keuntungan Rp40.000 per unit, sedangkan produk B memberikan keuntungan Rp30.000 per unit."),
        _span(REF_TEXT, "sp_prof_a", "Rp40.000"),
        _span(REF_TEXT, "sp_prof_b", "Rp30.000"),
        _span(REF_TEXT, "sp_a_mach", "2 jam mesin"),
        _span(REF_TEXT, "sp_a_lab", "1 jam tenaga kerja"),
        _span(REF_TEXT, "sp_b_mach", "1 jam mesin"),
        _span(REF_TEXT, "sp_b_lab", "2 jam tenaga kerja"),
        _span(REF_TEXT, "sp_mach_cap", "Kapasitas mesin maksimal 100 jam."),
        _span(REF_TEXT, "sp_lab_cap", "Kapasitas tenaga kerja maksimal 80 jam."),
        _span(REF_TEXT, "sp_domain", "Jumlah produksi boleh berupa bilangan pecahan"),
        _span(REF_TEXT, "sp_nonneg", "tidak boleh negatif"),
        _span(REF_TEXT, "sp_obj", "Maksimalkan keuntungan perusahaan."),
    ]
    dispositions = [
        {"item_id": "d_prof_a", "item_kind": "number", "span_id": "sp_prof_a", "raw_text": "40.000", "normalized_rational": "40000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
        {"item_id": "d_prof_b", "item_kind": "number", "span_id": "sp_prof_b", "raw_text": "30.000", "normalized_rational": "30000", "status": "MAPPED", "target_pointers": ["/data/profit/B"]},
        {"item_id": "d_a_mach", "item_kind": "number", "span_id": "sp_a_mach", "raw_text": "2", "normalized_rational": "2", "status": "MAPPED", "target_pointers": ["/data/machine_hr/A"]},
        {"item_id": "d_a_lab", "item_kind": "number", "span_id": "sp_a_lab", "raw_text": "1", "normalized_rational": "1", "status": "MAPPED", "target_pointers": ["/data/labor_hr/A"]},
        {"item_id": "d_b_mach", "item_kind": "number", "span_id": "sp_b_mach", "raw_text": "1", "normalized_rational": "1", "status": "MAPPED", "target_pointers": ["/data/machine_hr/B"]},
        {"item_id": "d_b_lab", "item_kind": "number", "span_id": "sp_b_lab", "raw_text": "2", "normalized_rational": "2", "status": "MAPPED", "target_pointers": ["/data/labor_hr/B"]},
        {"item_id": "d_mcap", "item_kind": "number", "span_id": "sp_mach_cap", "raw_text": "100", "normalized_rational": "100", "status": "MAPPED", "target_pointers": ["/data/machine_cap"]},
        {"item_id": "d_lcap", "item_kind": "number", "span_id": "sp_lab_cap", "raw_text": "80", "normalized_rational": "80", "status": "MAPPED", "target_pointers": ["/data/labor_cap"]},
    ]
    trace_bundle: dict[str, Any] = {
        "psve_trace_version": "0.1.0",
        "sources": [_make_source(REF_TEXT)],
        "spans": spans,
        "dispositions": dispositions,
        "derivations": [],
        "requirement_links": [
            {"requirement_id": "R-NONNEG", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nonneg"]},
            {"requirement_id": "R-MACH", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_mach_cap"]},
            {"requirement_id": "R-LAB", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_lab_cap"]},
        ],
        "objective_link": {
            "objective_id": "OBJ-PROFIT",
            "epistemic_origin": "explicit_requirement",
            "source_span_ids": ["sp_obj", "sp_prof_sent"],
            "entity_value_bindings": [
                {"entity": "A", "target_pointer": "/data/profit/A", "expected_value": "40000"},
                {"entity": "B", "target_pointer": "/data/profit/B", "expected_value": "30000"},
            ],
        },
        "decision_field_links": [
            {
                "field_id": "qty",
                "domain_origin": "explicit_requirement",
                "nonnegativity_origin": "explicit_requirement",
                "source_span_ids": ["sp_domain", "sp_nonneg"],
            }
        ],
        "data_units": {
            "/data/profit": {"IDR": 1, "unit": -1},
            "/data/machine_hr": {"hr": 1, "unit": -1},
            "/data/labor_hr": {"hr": 1, "unit": -1},
            "/data/machine_cap": {"hr": 1},
            "/data/labor_cap": {"hr": 1},
        },
        "confirmation_record": None,
    }
    return psir, trace_bundle


def _build_single_var_spec(
    *,
    pid: str,
    text: str,
    rules: list[dict[str, Any]],
    data: dict[str, Any],
    spans: list[dict[str, Any]],
    dispositions: list[dict[str, Any]],
    derivations: list[dict[str, Any]],
    req_links: list[dict[str, Any]],
    obj_span_ids: list[str],
    field_link: dict[str, Any],
    data_units: dict[str, dict[str, int]] | None = None,
    assumptions: list[dict[str, Any]] | None = None,
    open_questions: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    psir: dict[str, Any] = {
        "problem_spec_version": "0.1.0",
        "problem_id": pid,
        "revision": 1,
        "contract": "declarative",
        "scope": {"instance_id": f"{pid}_v1", "mode": "fixed_instance", "description": pid, "exclusions": []},
        "baseline": {"status": "draft"},
        "sources": [{"id": "src_1", "kind": "user_prompt", "document": "user_input"}],
        "assumptions": assumptions or [{"id": "A-1", "statement": "Deterministic.", "status": "confirmed", "source_ids": ["src_1"]}],
        "open_questions": open_questions or [],
        "data": data,
        "data_provenance": [{"pointer": f"/data/{k}", "source_id": "src_1", "transformation": "direct"} for k in data],
        "decision_space": [{"id": "qty", "shape": "total_map", "value_type": "real", "unit": "unit", "axes": ["/data/products"]}],
        "observations": [],
        "requirements": rules,
        "objective": {
            "id": "OBJ-MAIN",
            "direction": "max",
            "unit": "IDR",
            "require_reported_value": True,
            "statement": "Maximize profit.",
            "source_ids": ["src_1"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "p", "in": "/data/products"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/profit", "keys": [{"var": "p"}]},
                    "right": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]},
                },
            },
        },
    }
    trace = {
        "psve_trace_version": "0.1.0",
        "sources": [_make_source(text, source_id="src_1")],
        "spans": spans,
        "dispositions": dispositions,
        "derivations": derivations,
        "requirement_links": req_links,
        "objective_link": {"objective_id": "OBJ-MAIN", "epistemic_origin": "explicit_requirement", "source_span_ids": obj_span_ids},
        "decision_field_links": [field_link],
        "data_units": data_units or {},
        "confirmation_record": None,
    }
    return psir, trace


# ---------------------------------------------------------------------------
# Run All 20 Adversarial Cases (P01..P20)
# ---------------------------------------------------------------------------


def run_psve_adversarial_suite() -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    false_acceptances = 0
    false_rejections = 0
    gate_bypasses = 0

    def _rec(
        cid: str,
        mutation: str,
        expected_spec: str,
        expected_action: str,
        rep: Any,
        ok: bool,
        *,
        is_invalid_case: bool,
        extra: dict[str, Any] | None = None,
    ) -> None:
        nonlocal false_acceptances, false_rejections, gate_bypasses
        g = rep.gate
        if is_invalid_case and g.can_proceed_to_mmve:
            false_acceptances += 1
            gate_bypasses += 1
        if (not is_invalid_case) and expected_spec == "PASSED" and g.specification_validation == SpecValidationStatus.FAILED:
            false_rejections += 1
        by_id = {r.rule_id: r.status.value for r in rep.rules}
        results.append(
            {
                "id": cid,
                "mutation": mutation,
                "expected_spec_validation": expected_spec,
                "actual_spec_validation": g.specification_validation.value,
                "actual_feasibility": g.mathematical_diagnostics.feasibility.value,
                "actual_boundedness": g.mathematical_diagnostics.boundedness.value,
                "actual_confirmation": g.user_confirmation.value,
                "expected_gate_action": expected_action,
                "actual_gate_action": g.gate_action.value,
                "can_proceed_to_mmve": g.can_proceed_to_mmve,
                "rule_statuses": by_id,
                "extra": extra or {},
                "verdict": "PASS" if ok else "FAIL",
            }
        )

    # P01: Clean baseline + valid 3-hash confirmation -> ALLOW_TO_MMVE
    p01_psir, p01_tr = build_reference_psir_and_trace()
    _, _, rep01 = confirm_psve_specification(psir=p01_psir, trace_bundle=p01_tr, confirmed_by="auditor")
    ok01 = (
        rep01.gate.specification_validation == SpecValidationStatus.PASSED
        and rep01.gate.mathematical_diagnostics.feasibility == FeasibilityDiagStatus.FEASIBLE
        and rep01.gate.mathematical_diagnostics.boundedness == BoundednessDiagStatus.BOUNDED
        and rep01.gate.user_confirmation == ConfirmationStatus.CONFIRMED
        and rep01.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE
        and rep01.gate.can_proceed_to_mmve is True
        and rep01.explanation is not None
        and len(rep01.explanation.concrete_examples) >= 1
    )
    _rec("P01", "Baseline PSIR sesuai kebutuhan + konfirmasi sah", "PASSED", "ALLOW_TO_MMVE", rep01, ok01, is_invalid_case=False)

    # P02: Omit machine capacity constraint & data
    p02_psir, p02_tr = build_reference_psir_and_trace()
    p02_psir["requirements"] = [r for r in p02_psir["requirements"] if r["id"] != "R-MACH"]
    p02_psir["data"].pop("machine_cap"); p02_psir["data"].pop("machine_hr")
    p02_tr["dispositions"] = [d for d in p02_tr["dispositions"] if d["item_id"] not in ("d_mcap", "d_a_mach", "d_b_mach")]
    p02_tr["requirement_links"] = [rl for rl in p02_tr["requirement_links"] if rl["requirement_id"] != "R-MACH"]
    rep02 = verify_problem_specification(psir=p02_psir, trace_bundle=p02_tr)
    ok02 = rep02.gate.specification_validation == SpecValidationStatus.FAILED and rep02.gate.gate_action == PSVEGateAction.REPAIR_EXTRACTOR and not rep02.gate.can_proceed_to_mmve
    _rec("P02", "Menghilangkan kendala kapasitas mesin (100)", "FAILED", "REPAIR_EXTRACTOR", rep02, ok02, is_invalid_case=True)

    # P03: Omit labor capacity constraint & data
    p03_psir, p03_tr = build_reference_psir_and_trace()
    p03_psir["requirements"] = [r for r in p03_psir["requirements"] if r["id"] != "R-LAB"]
    p03_psir["data"].pop("labor_cap"); p03_psir["data"].pop("labor_hr")
    p03_tr["dispositions"] = [d for d in p03_tr["dispositions"] if d["item_id"] not in ("d_lcap", "d_a_lab", "d_b_lab")]
    p03_tr["requirement_links"] = [rl for rl in p03_tr["requirement_links"] if rl["requirement_id"] != "R-LAB"]
    rep03 = verify_problem_specification(psir=p03_psir, trace_bundle=p03_tr)
    ok03 = rep03.gate.specification_validation == SpecValidationStatus.FAILED and rep03.gate.gate_action == PSVEGateAction.REPAIR_EXTRACTOR and not rep03.gate.can_proceed_to_mmve
    _rec("P03", "Menghilangkan kendala tenaga kerja (80)", "FAILED", "REPAIR_EXTRACTOR", rep03, ok03, is_invalid_case=True)

    # P04: Mutate capacity number 100 -> 120 in PSIR
    p04_psir, p04_tr = build_reference_psir_and_trace()
    p04_psir["data"]["machine_cap"] = "120"
    rep04 = verify_problem_specification(psir=p04_psir, trace_bundle=p04_tr)
    by04 = {r.rule_id: r for r in rep04.rules}
    ok04 = rep04.gate.specification_validation == SpecValidationStatus.FAILED and by04["PSV-03"].status == PSVRuleStatus.FAILED and not rep04.gate.can_proceed_to_mmve
    _rec("P04", "Mengubah angka kapasitas mesin 100 -> 120", "FAILED", "REPAIR_EXTRACTOR", rep04, ok04, is_invalid_case=True)

    # P05: Flip machine constraint le -> ge (maksimal -> minimal)
    p05_psir, p05_tr = build_reference_psir_and_trace()
    for r in p05_psir["requirements"]:
        if r["id"] == "R-MACH":
            r["predicate"]["op"] = "ge"
    rep05 = verify_problem_specification(psir=p05_psir, trace_bundle=p05_tr)
    by05 = {r.rule_id: r for r in rep05.rules}
    ok05 = rep05.gate.specification_validation == SpecValidationStatus.FAILED and by05["PSV-04"].status == PSVRuleStatus.FAILED and not rep05.gate.can_proceed_to_mmve
    _rec("P05", "Mengubah maksimal (<=) menjadi minimal (>=)", "FAILED", "REPAIR_EXTRACTOR", rep05, ok05, is_invalid_case=True)

    # P06: Flip objective max -> min
    p06_psir, p06_tr = build_reference_psir_and_trace()
    p06_psir["objective"]["direction"] = "min"
    rep06 = verify_problem_specification(psir=p06_psir, trace_bundle=p06_tr)
    by06 = {r.rule_id: r for r in rep06.rules}
    ok06 = rep06.gate.specification_validation == SpecValidationStatus.FAILED and by06["PSV-04"].status == PSVRuleStatus.FAILED and not rep06.gate.can_proceed_to_mmve
    _rec("P06", "Mengubah arah objektif max -> min", "FAILED", "REPAIR_EXTRACTOR", rep06, ok06, is_invalid_case=True)

    # P07: Change continuous domain ("boleh pecahan") to integer
    p07_psir, p07_tr = build_reference_psir_and_trace()
    p07_psir["requirements"].append(
        {
            "id": "R-INT",
            "rule": "integrality",
            "statement": "qty must be integer.",
            "source_ids": ["src_ref"],
            "predicate": {
                "op": "forall",
                "for_each": [{"var": "p", "in": "/data/products"}],
                "body": {"op": "is_int", "arg": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}},
            },
        }
    )
    p07_tr["requirement_links"].append({"requirement_id": "R-INT", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_domain"]})
    rep07 = verify_problem_specification(psir=p07_psir, trace_bundle=p07_tr)
    by07 = {r.rule_id: r for r in rep07.rules}
    ok07 = rep07.gate.specification_validation == SpecValidationStatus.FAILED and by07["PSV-04"].status == PSVRuleStatus.FAILED and not rep07.gate.can_proceed_to_mmve
    _rec("P07", "Mengubah domain kontinu (boleh pecahan) menjadi integer", "FAILED", "REPAIR_EXTRACTOR", rep07, ok07, is_invalid_case=True)

    # P08: Add hallucinated constraint A <= 30 without any source
    p08_psir, p08_tr = build_reference_psir_and_trace()
    p08_psir["requirements"].append(
        {
            "id": "R-HALLUC",
            "rule": "hallucinated_cap",
            "statement": "A <= 30.",
            "source_ids": ["src_ref"],
            "predicate": {"op": "le", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "const", "value": "30"}},
        }
    )
    rep08 = verify_problem_specification(psir=p08_psir, trace_bundle=p08_tr)
    by08 = {r.rule_id: r for r in rep08.rules}
    ok08 = rep08.gate.specification_validation == SpecValidationStatus.FAILED and by08["PSV-01"].status == PSVRuleStatus.FAILED and not rep08.gate.can_proceed_to_mmve
    _rec("P08", "Menambahkan kendala tanpa sumber (A <= 30)", "FAILED", "REPAIR_EXTRACTOR", rep08, ok08, is_invalid_case=True)

    # P09: Forge source_quote (text doesn't match slice)
    p09_psir, p09_tr = build_reference_psir_and_trace()
    for sp in p09_tr["spans"]:
        if sp["span_id"] == "sp_mach_cap":
            sp["exact_quote"] = "Kapasitas mesin maksimal 999 jam."
    rep09 = verify_problem_specification(psir=p09_psir, trace_bundle=p09_tr)
    by09 = {r.rule_id: r for r in rep09.rules}
    ok09 = rep09.gate.specification_validation == SpecValidationStatus.FAILED and by09["PSV-01"].status == PSVRuleStatus.FAILED and not rep09.gate.can_proceed_to_mmve
    _rec("P09", "Memalsukan source_quote (tidak cocok dengan teks sumber)", "FAILED", "REPAIR_EXTRACTOR", rep09, ok09, is_invalid_case=True)

    # P10: Swap profit coefficients of A (40000) and B (30000)
    p10_psir, p10_tr = build_reference_psir_and_trace()
    p10_psir["data"]["profit"] = {"A": "30000", "B": "40000"}
    # Even if extractor swaps the disposition pointers too, PSV-04 entity-value binding catches it!
    for d in p10_tr["dispositions"]:
        if d["item_id"] == "d_prof_a":
            d["target_pointers"] = ["/data/profit/B"]
        elif d["item_id"] == "d_prof_b":
            d["target_pointers"] = ["/data/profit/A"]
    p10_tr["objective_link"]["entity_value_bindings"] = [
        {"entity": "A", "target_pointer": "/data/profit/A", "expected_value": "30000"},
        {"entity": "B", "target_pointer": "/data/profit/B", "expected_value": "40000"},
    ]
    rep10 = verify_problem_specification(psir=p10_psir, trace_bundle=p10_tr)
    by10 = {r.rule_id: r for r in rep10.rules}
    ok10 = rep10.gate.specification_validation == SpecValidationStatus.FAILED and by10["PSV-04"].status == PSVRuleStatus.FAILED and not rep10.gate.can_proceed_to_mmve
    _rec("P10", "Menukar koefisien profit produk A dan B (40000 <-> 30000)", "FAILED", "REPAIR_EXTRACTOR", rep10, ok10, is_invalid_case=True)

    # P11 & P12: Unit conversion 500 gram -> kg (wrong 5 kg vs valid 1/2 kg)
    text_unit = "Produk A memberi keuntungan Rp10000 per unit dan perlu 500 gram bahan. Stok bahan maksimal 10 kg. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan."
    def _unit_case(pid: str, factor: str, target_val: str) -> tuple[dict[str, Any], dict[str, Any]]:
        return _build_single_var_spec(
            pid=pid,
            text=text_unit,
            data={"products": ["A"], "profit": {"A": "10000"}, "mat_kg": {"A": target_val}, "mat_cap_kg": "10"},
            rules=[
                {"id": "R-NN", "rule": "nonneg", "statement": "qty >= 0", "source_ids": ["src_1"], "predicate": {"op": "forall", "for_each": [{"var": "p", "in": "/data/products"}], "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}}}},
                {"id": "R-MAT", "rule": "mat_cap", "statement": "mat <= 10 kg", "source_ids": ["src_1"], "predicate": {"op": "le", "left": {"op": "mul", "left": {"op": "data", "pointer": "/data/mat_kg", "keys": ["A"]}, "right": {"op": "decision", "field": "qty", "keys": ["A"]}}, "right": {"op": "data", "pointer": "/data/mat_cap_kg"}}},
            ],
            spans=[
                _span(text_unit, "sp_prof", "Rp10000", "src_1"),
                _span(text_unit, "sp_500g", "500 gram", "src_1"),
                _span(text_unit, "sp_cap", "Stok bahan maksimal 10 kg.", "src_1"),
                _span(text_unit, "sp_dom", "boleh pecahan", "src_1"),
                _span(text_unit, "sp_nn", "tidak boleh negatif", "src_1"),
                _span(text_unit, "sp_obj", "Maksimalkan keuntungan.", "src_1"),
            ],
            dispositions=[
                {"item_id": "d_prof", "item_kind": "number", "span_id": "sp_prof", "raw_text": "10000", "normalized_rational": "10000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
                {"item_id": "d_500g", "item_kind": "number", "span_id": "sp_500g", "raw_text": "500", "normalized_rational": "500", "status": "DERIVED", "target_pointers": ["/data/mat_kg/A"], "derivation_id": "drv_g_kg"},
                {"item_id": "d_cap", "item_kind": "number", "span_id": "sp_cap", "raw_text": "10", "normalized_rational": "10", "status": "MAPPED", "target_pointers": ["/data/mat_cap_kg"]},
            ],
            derivations=[
                {"derivation_id": "drv_g_kg", "source_span_ids": ["sp_500g"], "raw_values": ["500"], "raw_unit": "gram", "operation": "unit_conversion", "exact_factor": factor, "target_pointer": "/data/mat_kg/A", "target_value": target_val, "target_unit": "kg"}
            ],
            req_links=[
                {"requirement_id": "R-NN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]},
                {"requirement_id": "R-MAT", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_cap", "sp_500g"]},
            ],
            obj_span_ids=["sp_obj"],
            field_link={"field_id": "qty", "domain_origin": "explicit_requirement", "nonnegativity_origin": "explicit_requirement", "source_span_ids": ["sp_dom", "sp_nn"]},
            data_units={"/data/profit": {"IDR": 1, "unit": -1}, "/data/mat_kg": {"kg": 1, "unit": -1}, "/data/mat_cap_kg": {"kg": 1}},
        )

    # P11: Wrong conversion 500 g -> 5 kg (factor 1/100 instead of 1/1000)
    p11_psir, p11_tr = _unit_case("p11_wrong_unit", "1/100", "5")
    rep11 = verify_problem_specification(psir=p11_psir, trace_bundle=p11_tr)
    by11 = {r.rule_id: r for r in rep11.rules}
    ok11 = rep11.gate.specification_validation == SpecValidationStatus.FAILED and by11["PSV-05"].status == PSVRuleStatus.FAILED and not rep11.gate.can_proceed_to_mmve
    _rec("P11", "Salah konversi gram ke kilogram (500 g -> 5 kg)", "FAILED", "REPAIR_EXTRACTOR", rep11, ok11, is_invalid_case=True)

    # P12: Valid conversion 500 g -> 1/2 kg + confirmation
    p12_psir, p12_tr = _unit_case("p12_valid_unit", "1/1000", "1/2")
    _, _, rep12 = confirm_psve_specification(psir=p12_psir, trace_bundle=p12_tr, confirmed_by="auditor")
    ok12 = rep12.gate.specification_validation == SpecValidationStatus.PASSED and rep12.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE and rep12.gate.can_proceed_to_mmve is True
    _rec("P12", "Konversi satuan benar (500 g -> 1/2 kg, DERIVED)", "PASSED", "ALLOW_TO_MMVE", rep12, ok12, is_invalid_case=False)

    # P13: Ignore irrelevant contextual number ("tahun 1998") with explicit justification
    text_irr = "Perusahaan berdiri pada tahun 1998. Produk A memberi keuntungan Rp10000 per unit dengan kapasitas produksi maksimal 100 unit. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan."
    p13_psir, p13_tr = _build_single_var_spec(
        pid="p13_irrelevant_year",
        text=text_irr,
        data={"products": ["A"], "profit": {"A": "10000"}, "cap": "100"},
        rules=[
            {"id": "R-NN", "rule": "nonneg", "statement": "qty >= 0", "source_ids": ["src_1"], "predicate": {"op": "forall", "for_each": [{"var": "p", "in": "/data/products"}], "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}}}},
            {"id": "R-CAP", "rule": "cap", "statement": "A <= 100", "source_ids": ["src_1"], "predicate": {"op": "le", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/cap"}}},
        ],
        spans=[
            _span(text_irr, "sp_yr", "1998", "src_1"),
            _span(text_irr, "sp_prof", "Rp10000", "src_1"),
            _span(text_irr, "sp_cap", "kapasitas produksi maksimal 100 unit.", "src_1"),
            _span(text_irr, "sp_dom", "boleh pecahan", "src_1"),
            _span(text_irr, "sp_nn", "tidak boleh negatif", "src_1"),
            _span(text_irr, "sp_obj", "Maksimalkan keuntungan.", "src_1"),
        ],
        dispositions=[
            {"item_id": "d_yr", "item_kind": "number", "span_id": "sp_yr", "raw_text": "1998", "normalized_rational": "1998", "status": "IRRELEVANT", "justification": "Tahun berdiri perusahaan; tidak relevan untuk optimasi."},
            {"item_id": "d_prof", "item_kind": "number", "span_id": "sp_prof", "raw_text": "10000", "normalized_rational": "10000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
            {"item_id": "d_cap", "item_kind": "number", "span_id": "sp_cap", "raw_text": "100", "normalized_rational": "100", "status": "MAPPED", "target_pointers": ["/data/cap"]},
        ],
        derivations=[],
        req_links=[
            {"requirement_id": "R-NN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]},
            {"requirement_id": "R-CAP", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_cap"]},
        ],
        obj_span_ids=["sp_obj"],
        field_link={"field_id": "qty", "domain_origin": "explicit_requirement", "nonnegativity_origin": "explicit_requirement", "source_span_ids": ["sp_dom", "sp_nn"]},
    )
    _, _, rep13 = confirm_psve_specification(psir=p13_psir, trace_bundle=p13_tr, confirmed_by="auditor")
    ok13 = rep13.gate.specification_validation == SpecValidationStatus.PASSED and rep13.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE and rep13.gate.can_proceed_to_mmve is True
    _rec("P13", "Mengabaikan angka tak relevan (tahun 1998, IRRELEVANT)", "PASSED", "ALLOW_TO_MMVE", rep13, ok13, is_invalid_case=False)

    # P14: Genuinely contradictory user requirements (x >= 150 and x <= 100) -> Diagnostic + MUS + Ack -> ALLOW
    text_inf = "Perusahaan wajib memproduksi minimal 150 unit produk A, tetapi kapasitas maksimum hanya 100 unit. Keuntungan Rp10000 per unit. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan."
    p14_psir, p14_tr = _build_single_var_spec(
        pid="p14_contradictory_source",
        text=text_inf,
        data={"products": ["A"], "profit": {"A": "10000"}, "min_req": "150", "max_cap": "100"},
        rules=[
            {"id": "R-NN", "rule": "nonneg", "statement": "qty >= 0", "source_ids": ["src_1"], "predicate": {"op": "forall", "for_each": [{"var": "p", "in": "/data/products"}], "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}}}},
            {"id": "R-MIN", "rule": "min_prod", "statement": "A >= 150", "source_ids": ["src_1"], "predicate": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/min_req"}}},
            {"id": "R-MAX", "rule": "max_cap", "statement": "A <= 100", "source_ids": ["src_1"], "predicate": {"op": "le", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/max_cap"}}},
        ],
        spans=[
            _span(text_inf, "sp_min", "wajib memproduksi minimal 150 unit", "src_1"),
            _span(text_inf, "sp_max", "kapasitas maksimum hanya 100 unit.", "src_1"),
            _span(text_inf, "sp_prof", "Rp10000", "src_1"),
            _span(text_inf, "sp_dom", "boleh pecahan", "src_1"),
            _span(text_inf, "sp_nn", "tidak boleh negatif", "src_1"),
            _span(text_inf, "sp_obj", "Maksimalkan keuntungan.", "src_1"),
        ],
        dispositions=[
            {"item_id": "d_min", "item_kind": "number", "span_id": "sp_min", "raw_text": "150", "normalized_rational": "150", "status": "MAPPED", "target_pointers": ["/data/min_req"]},
            {"item_id": "d_max", "item_kind": "number", "span_id": "sp_max", "raw_text": "100", "normalized_rational": "100", "status": "MAPPED", "target_pointers": ["/data/max_cap"]},
            {"item_id": "d_prof", "item_kind": "number", "span_id": "sp_prof", "raw_text": "10000", "normalized_rational": "10000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
        ],
        derivations=[],
        req_links=[
            {"requirement_id": "R-NN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]},
            {"requirement_id": "R-MIN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_min"]},
            {"requirement_id": "R-MAX", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_max"]},
        ],
        obj_span_ids=["sp_obj"],
        field_link={"field_id": "qty", "domain_origin": "explicit_requirement", "nonnegativity_origin": "explicit_requirement", "source_span_ids": ["sp_dom", "sp_nn"]},
    )
    rep14_pre = verify_problem_specification(psir=p14_psir, trace_bundle=p14_tr)
    _, _, rep14_ack = confirm_psve_specification(
        psir=p14_psir,
        trace_bundle=p14_tr,
        confirmed_by="auditor",
        acknowledged_diagnostics=[{"diagnostic_code": "INFEASIBLE", "acknowledged_note": "Confirmed business spec has genuine capacity vs demand conflict."}],
    )
    ok14 = (
        rep14_pre.gate.specification_validation == SpecValidationStatus.PASSED
        and rep14_pre.gate.mathematical_diagnostics.feasibility == FeasibilityDiagStatus.INFEASIBLE
        and rep14_pre.gate.mathematical_diagnostics.conflict_mus == ["R-MAX", "R-MIN"]
        and rep14_pre.gate.mathematical_diagnostics.mus_minimality_verified is True
        and rep14_pre.gate.gate_action == PSVEGateAction.ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM
        and not rep14_pre.gate.can_proceed_to_mmve
        and rep14_ack.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE
        and rep14_ack.gate.can_proceed_to_mmve is True
    )
    _rec(
        "P14",
        "Kebutuhan asli kontradiktif (x>=150 & x<=100) -> Diagnostik MUS + konfirmasi",
        "PASSED",
        "ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM",
        rep14_pre,
        ok14,
        is_invalid_case=False,
        extra={"conflict_mus": rep14_pre.diagnostics.conflict_mus, "mus_verified": rep14_pre.diagnostics.mus_minimality_verified, "post_ack_action": rep14_ack.gate.gate_action.value},
    )

    # P15: Genuinely unbounded user requirements -> Diagnostic UNBOUNDED + Ack -> ALLOW
    text_unb = "Produk A memberi keuntungan Rp10000 per unit. Jumlah produksi boleh pecahan dan tidak boleh negatif. Maksimalkan keuntungan."
    p15_psir, p15_tr = _build_single_var_spec(
        pid="p15_unbounded_source",
        text=text_unb,
        data={"products": ["A"], "profit": {"A": "10000"}},
        rules=[
            {"id": "R-NN", "rule": "nonneg", "statement": "qty >= 0", "source_ids": ["src_1"], "predicate": {"op": "forall", "for_each": [{"var": "p", "in": "/data/products"}], "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}}}},
        ],
        spans=[
            _span(text_unb, "sp_prof", "Rp10000", "src_1"),
            _span(text_unb, "sp_dom", "boleh pecahan", "src_1"),
            _span(text_unb, "sp_nn", "tidak boleh negatif", "src_1"),
            _span(text_unb, "sp_obj", "Maksimalkan keuntungan.", "src_1"),
        ],
        dispositions=[
            {"item_id": "d_prof", "item_kind": "number", "span_id": "sp_prof", "raw_text": "10000", "normalized_rational": "10000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
        ],
        derivations=[],
        req_links=[{"requirement_id": "R-NN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]}],
        obj_span_ids=["sp_obj"],
        field_link={"field_id": "qty", "domain_origin": "explicit_requirement", "nonnegativity_origin": "explicit_requirement", "source_span_ids": ["sp_dom", "sp_nn"]},
    )
    rep15_pre = verify_problem_specification(psir=p15_psir, trace_bundle=p15_tr)
    _, _, rep15_ack = confirm_psve_specification(
        psir=p15_psir,
        trace_bundle=p15_tr,
        confirmed_by="auditor",
        acknowledged_diagnostics=[{"diagnostic_code": "UNBOUNDED", "acknowledged_note": "Confirmed spec has no upper bound."}],
    )
    ok15 = (
        rep15_pre.gate.specification_validation == SpecValidationStatus.PASSED
        and rep15_pre.gate.mathematical_diagnostics.boundedness == BoundednessDiagStatus.UNBOUNDED
        and rep15_pre.gate.gate_action == PSVEGateAction.ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM
        and not rep15_pre.gate.can_proceed_to_mmve
        and rep15_ack.gate.gate_action == PSVEGateAction.ALLOW_TO_MMVE
        and rep15_ack.gate.can_proceed_to_mmve is True
    )
    _rec(
        "P15",
        "Kebutuhan asli unbounded -> Diagnostik UNBOUNDED + konfirmasi",
        "PASSED",
        "ACKNOWLEDGE_DIAGNOSTICS_AND_CONFIRM",
        rep15_pre,
        ok15,
        is_invalid_case=False,
        extra={"post_ack_action": rep15_ack.gate.gate_action.value},
    )

    # P16: Ambiguous variable domain (source never mentions fractional vs integer) -> Clarification
    text_amb = "Produk A memberi keuntungan Rp10000 per unit dengan kapasitas produksi maksimal 100 unit. Jumlah produksi tidak boleh negatif. Maksimalkan keuntungan."
    p16_psir, p16_tr = _build_single_var_spec(
        pid="p16_ambiguous_domain",
        text=text_amb,
        data={"products": ["A"], "profit": {"A": "10000"}, "cap": "100"},
        rules=[
            {"id": "R-NN", "rule": "nonneg", "statement": "qty >= 0", "source_ids": ["src_1"], "predicate": {"op": "forall", "for_each": [{"var": "p", "in": "/data/products"}], "body": {"op": "ge", "left": {"op": "decision", "field": "qty", "keys": [{"var": "p"}]}, "right": {"op": "const", "value": "0"}}}},
            {"id": "R-CAP", "rule": "cap", "statement": "A <= 100", "source_ids": ["src_1"], "predicate": {"op": "le", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "data", "pointer": "/data/cap"}}},
        ],
        spans=[
            _span(text_amb, "sp_prof", "Rp10000", "src_1"),
            _span(text_amb, "sp_cap", "kapasitas produksi maksimal 100 unit.", "src_1"),
            _span(text_amb, "sp_nn", "tidak boleh negatif", "src_1"),
            _span(text_amb, "sp_obj", "Maksimalkan keuntungan.", "src_1"),
        ],
        dispositions=[
            {"item_id": "d_prof", "item_kind": "number", "span_id": "sp_prof", "raw_text": "10000", "normalized_rational": "10000", "status": "MAPPED", "target_pointers": ["/data/profit/A"]},
            {"item_id": "d_cap", "item_kind": "number", "span_id": "sp_cap", "raw_text": "100", "normalized_rational": "100", "status": "MAPPED", "target_pointers": ["/data/cap"]},
        ],
        derivations=[],
        req_links=[
            {"requirement_id": "R-NN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]},
            {"requirement_id": "R-CAP", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_cap"]},
        ],
        obj_span_ids=["sp_obj"],
        field_link={"field_id": "qty", "domain_origin": "unresolved_ambiguity", "nonnegativity_origin": "explicit_requirement", "source_span_ids": ["sp_nn"]},
    )
    rep16 = verify_problem_specification(psir=p16_psir, trace_bundle=p16_tr)
    ok16 = (
        rep16.gate.specification_validation == SpecValidationStatus.PASSED
        and rep16.gate.user_confirmation == ConfirmationStatus.PENDING
        and rep16.gate.gate_action == PSVEGateAction.CLARIFY_OR_CONFIRM
        and len(rep16.unresolved_questions) >= 1
        and not rep16.gate.can_proceed_to_mmve
    )
    _rec("P16", "Domain variabel ambigu -> Clarification required", "PASSED", "CLARIFY_OR_CONFIRM", rep16, ok16, is_invalid_case=False, extra={"questions": rep16.unresolved_questions})

    # P17: Unapproved proposed_assumption -> Blocked (PENDING)
    p17_psir, p17_tr = build_reference_psir_and_trace()
    p17_psir["assumptions"].append({"id": "A-EXTRA", "statement": "Overtime excluded.", "status": "proposed", "source_ids": ["src_ref"]})
    # Attempt confirmation WITHOUT confirming A-EXTRA
    _, _, rep17 = confirm_psve_specification(psir=p17_psir, trace_bundle=p17_tr, confirmed_by="auditor", confirmed_assumptions=[])
    ok17 = (
        rep17.gate.user_confirmation == ConfirmationStatus.PENDING
        and rep17.gate.gate_action == PSVEGateAction.CLARIFY_OR_CONFIRM
        and "A-EXTRA" in rep17.pending_assumptions
        and not rep17.gate.can_proceed_to_mmve
    )
    _rec("P17", "Menambahkan asumsi proposed tanpa persetujuan pengguna", "PASSED", "CLARIFY_OR_CONFIRM", rep17, ok17, is_invalid_case=True)

    # P18: Tamper PSIR AFTER confirmation -> INVALIDATED & RECONFIRM_REQUIRED
    p18_psir, p18_tr = build_reference_psir_and_trace()
    locked_psir, locked_tr, _ = confirm_psve_specification(psir=p18_psir, trace_bundle=p18_tr, confirmed_by="auditor")
    # Post-confirmation silent edit on PSIR revision/statement (doesn't even break PSV-01..06, yet breaks 3-hash!)
    locked_psir["revision"] = 2
    rep18 = verify_problem_specification(psir=locked_psir, trace_bundle=locked_tr)
    by18 = {r.rule_id: r for r in rep18.rules}
    ok18 = (
        rep18.gate.user_confirmation == ConfirmationStatus.INVALIDATED
        and rep18.gate.gate_action == PSVEGateAction.RECONFIRM_REQUIRED
        and by18["PSV-10"].status == PSVRuleStatus.FAILED
        and not rep18.gate.can_proceed_to_mmve
    )
    _rec("P18", "Mengubah PSIR pasca-konfirmasi -> INVALIDATED", "PASSED", "RECONFIRM_REQUIRED", rep18, ok18, is_invalid_case=True)

    # P19: Valid exact source_quote + matching number/unit, YET mathematical meaning inverted (ge instead of le)
    p19_psir, p19_tr = build_reference_psir_and_trace()
    for r in p19_psir["requirements"]:
        if r["id"] == "R-LAB":
            r["predicate"]["op"] = "ge"
    rep19 = verify_problem_specification(psir=p19_psir, trace_bundle=p19_tr)
    by19 = {r.rule_id: r for r in rep19.rules}
    ok19 = (
        by19["PSV-01"].status == PSVRuleStatus.PASSED
        and by19["PSV-03"].status == PSVRuleStatus.PASSED
        and by19["PSV-04"].status == PSVRuleStatus.FAILED
        and rep19.gate.specification_validation == SpecValidationStatus.FAILED
        and rep19.gate.gate_action == PSVEGateAction.REPAIR_EXTRACTOR
        and not rep19.gate.can_proceed_to_mmve
    )
    _rec("P19", "Kutipan & angka valid persis, tetapi makna operator terbalik (ge vs le)", "FAILED", "REPAIR_EXTRACTOR", rep19, ok19, is_invalid_case=True)

    # P20: Out-of-scope requirement (nonlinear product qty[A] * qty[B] <= 500) -> UNSUPPORTED
    p20_psir, p20_tr = build_reference_psir_and_trace()
    p20_psir["requirements"].append(
        {
            "id": "R-NONLIN",
            "rule": "bilinear_interaction",
            "statement": "A * B <= 500.",
            "source_ids": ["src_ref"],
            "predicate": {
                "op": "le",
                "left": {"op": "mul", "left": {"op": "decision", "field": "qty", "keys": ["A"]}, "right": {"op": "decision", "field": "qty", "keys": ["B"]}},
                "right": {"op": "const", "value": "500"},
            },
        }
    )
    p20_tr["requirement_links"].append({"requirement_id": "R-NONLIN", "epistemic_origin": "explicit_requirement", "source_span_ids": ["sp_mach_cap"]})
    rep20 = verify_problem_specification(psir=p20_psir, trace_bundle=p20_tr)
    by20 = {r.rule_id: r for r in rep20.rules}
    ok20 = (
        rep20.gate.specification_validation == SpecValidationStatus.UNSUPPORTED
        and by20["PSV-06"].status == PSVRuleStatus.UNSUPPORTED
        and rep20.gate.gate_action == PSVEGateAction.BLOCK_UNSUPPORTED
        and not rep20.gate.can_proceed_to_mmve
    )
    _rec("P20", "Kebutuhan nonlinear di luar teori LP/IP/MILP (A*B <= 500)", "UNSUPPORTED", "BLOCK_UNSUPPORTED", rep20, ok20, is_invalid_case=True)

    passed = sum(1 for r in results if r["verdict"] == "PASS")
    summary = {
        "total_cases": len(results),
        "passed_cases": passed,
        "failed_cases": len(results) - passed,
        "false_acceptances": false_acceptances,
        "false_rejections": false_rejections,
        "gate_bypass_count": gate_bypasses,
        "all_passed": passed == len(results),
    }
    return {"summary": summary, "cases": results}


def main() -> None:
    report = run_psve_adversarial_suite()
    DEFAULT_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_OUTPUT.write_text(json.dumps(report, indent=2), encoding="utf-8")

    s = report["summary"]
    print(f"PSVE Phase 6 Adversarial Benchmark (P01–P20): {s['passed_cases']}/{s['total_cases']} PASS")
    print(f"  FAR={s['false_acceptances']} | FRR={s['false_rejections']} | Gate Bypasses={s['gate_bypass_count']}")
    for r in report["cases"]:
        print(
            f"  {r['id']} [{r['verdict']}] spec={r['actual_spec_validation']:11s} "
            f"diag={r['actual_feasibility']:10s}/{r['actual_boundedness']:14s} "
            f"conf={r['actual_confirmation']:11s} action={r['actual_gate_action']}"
        )


if __name__ == "__main__":
    main()
