"""Deterministic PSVE mathematical consistency, Z3 diagnostics + MUS, ambiguity & explanation (PSV-06..PSV-09)."""

from __future__ import annotations

from fractions import Fraction
import hashlib
from itertools import product
import re
import time
from typing import Any, Mapping

import z3

from mmve.psir.declarative import (
    _eval_data_filter,
    _iter_bindings,
    _lookup_data_value,
    _resolve_key_list,
    _resolve_pointer,
)
from mmve.psir.loader import validate_psir
from mmve.psir.oracles import compare_objective_preference, evaluate_psir_decision
from mmve.psve.grounding import _BIN_DOMAIN_CUES, _CONT_DOMAIN_CUES, _INT_DOMAIN_CUES
from mmve.psve.schemas import (
    BoundednessDiagStatus,
    CardinalityDiagStatus,
    FeasibilityDiagStatus,
    MathematicalDiagnostics,
    PSVEExplanationCard,
    PSVRuleResult,
    PSVRuleStatus,
    PSVSeverity,
)
from mmve.types import RuleStatus, format_rational, parse_rational


# ---------------------------------------------------------------------------
# PSV-06: Mathematical Consistency Validator
# ---------------------------------------------------------------------------

_UNSUPPORTED_SPEC_CUES = re.compile(
    r"\b(stokastik|probabilistik|peluang|distribusi\s+normal|robust\s+optimization|"
    r"multi-objektif|multi-objective|pareto|kuadratik|quadratic|nonlinear|non-linear|"
    r"sin\(|cos\(|exp\(|log\(|antrean|queueing|simulasi)\b",
    re.IGNORECASE,
)


def run_psv06_mathematical_consistency(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    sources_by_id: dict[str, dict[str, Any]],
) -> PSVRuleResult:
    """Validate PSIR structural/mathematical consistency and enforce LP/IP/MILP linear theory boundary."""
    t0 = time.perf_counter()
    psir_res = validate_psir(psir)
    pre01_issues = [i.to_dict() for i in psir_res.issues.get("PRE-01", [])]
    pre03_issues = [i.to_dict() for i in psir_res.issues.get("PRE-03", [])]

    unsupported_reasons: list[dict[str, Any]] = []
    # Check PRE-03 codes indicating out-of-scope mathematical theory (e.g. DECL_NONLINEAR, DECL_UNSUPPORTED_OP, unregistered contract)
    for iss in pre03_issues:
        code = iss.get("code", "")
        if code in ("DECL_NONLINEAR", "DECL_UNSUPPORTED_OP", "PSIR_UNSUPPORTED_CONTRACT"):
            unsupported_reasons.append(iss)
    if psir_res.pre03_status == RuleStatus.INCONCLUSIVE and not unsupported_reasons:
        # Unregistered contract or declarative theory error
        for iss in pre03_issues:
            if "unsupported" in iss.get("message", "").lower() or "nonlinear" in iss.get("message", "").lower() or "contract" in iss.get("message", "").lower():
                unsupported_reasons.append(iss)

    # Also check explicit UNSUPPORTED dispositions or clear out-of-scope theory cues in source text
    for d in trace_bundle.get("dispositions", []):
        if d.get("status") == "UNSUPPORTED":
            unsupported_reasons.append({"code": "PSV_DISPOSITION_UNSUPPORTED", "item_id": d["item_id"], "raw_text": d["raw_text"]})
    for sid, src in sources_by_id.items():
        m = _UNSUPPORTED_SPEC_CUES.search(src.get("text", ""))
        if m is not None:
            unsupported_reasons.append(
                {"code": "PSV_SOURCE_OUT_OF_SCOPE_THEORY", "source_id": sid, "matched_phrase": m.group(0)}
            )

    if unsupported_reasons:
        status = PSVRuleStatus.UNSUPPORTED
    elif psir_res.pre01_status == RuleStatus.FAILED:
        status = PSVRuleStatus.FAILED
    elif psir_res.pre03_status != RuleStatus.PASSED:
        status = PSVRuleStatus.FAILED if pre03_issues else PSVRuleStatus.INCONCLUSIVE
    else:
        status = PSVRuleStatus.PASSED

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return PSVRuleResult(
        rule_id="PSV-06",
        module="mathematical_consistency",
        severity=PSVSeverity.BLOCKING,
        status=status,
        elapsed_ms=elapsed_ms,
        evidence={
            "psir_schema_ok": psir_res.pre01_status == RuleStatus.PASSED,
            "contract": psir.get("contract"),
            "pre01_issues": pre01_issues,
            "pre03_issues": pre03_issues,
            "unsupported_reasons": unsupported_reasons,
        },
    )


# ---------------------------------------------------------------------------
# Direct Native Z3 Encoder for Declarative PSIR (Per-Requirement for MUS & Diagnostics)
# ---------------------------------------------------------------------------


def _z3_q(frac: Fraction) -> z3.ArithRef:
    return z3.Q(frac.numerator, frac.denominator)


def _z3_val_to_fraction(val: z3.ExprRef) -> Fraction:
    if z3.is_int_value(val):
        return Fraction(val.as_long())
    if z3.is_rational_value(val):
        return val.as_fraction()
    if z3.is_algebraic_value(val):
        return Fraction(str(val.approx(20)))
    return Fraction(0)


def _decode_z3_model_to_decision(
    psir: dict[str, Any],
    model: z3.ModelRef,
    z3_vars: Mapping[tuple[str, tuple[str, ...]], z3.ArithRef],
) -> dict[str, Any]:
    decision: dict[str, Any] = {}
    for fdef in psir["decision_space"]:
        fid = fdef["id"]
        coords = sorted(c for c in z3_vars if c[0] == fid)
        if fdef["shape"] == "total_map":
            decision[fid] = {
                c[1][0]: format_rational(_z3_val_to_fraction(model.eval(z3_vars[c], model_completion=True)))
                for c in coords
            }
        elif fdef["shape"] == "sparse_tuple":
            rows = []
            for c in coords:
                fv = _z3_val_to_fraction(model.eval(z3_vars[c], model_completion=True))
                if fv != 0:
                    rows.append({"key": list(c[1]), "value": format_rational(fv)})
            decision[fid] = rows
    return decision


def _encode_declarative_psir_to_z3(
    psir: dict[str, Any],
    prefix: str = "",
) -> tuple[
    dict[tuple[str, tuple[str, ...]], z3.ArithRef],
    list[tuple[str, z3.BoolRef]],
    z3.ArithRef,
]:
    """Encode declarative PSIR into native Z3 variables, per-requirement BoolRefs, and objective ArithRef."""
    z3_vars: dict[tuple[str, tuple[str, ...]], z3.ArithRef] = {}
    for fdef in psir["decision_space"]:
        fid = fdef["id"]
        axis_lists: list[list[str]] = []
        for ax_ptr in fdef.get("axes", []):
            ok, ax_val = _resolve_pointer(psir, ax_ptr)
            if not ok or not isinstance(ax_val, list):
                raise ValueError(f"Invalid axis pointer {ax_ptr!r}")
            axis_lists.append([str(v) for v in ax_val])
        for combo in product(*axis_lists):
            key = tuple(combo)
            sym = f"{prefix}{fid}_{'_'.join(key)}"
            z3_vars[(fid, key)] = z3.Real(sym)

    obs_terms: dict[tuple[str, tuple[str, ...]], z3.ArithRef] = {}

    def _enc_expr(node: dict[str, Any], env: Mapping[str, str], prev_term: z3.ArithRef | None = None) -> z3.ArithRef:
        op = node["op"]
        if op == "const":
            return _z3_q(parse_rational(node["value"]))
        if op == "data":
            keys = _resolve_key_list(node.get("keys", []), env)
            return _z3_q(parse_rational(_lookup_data_value(psir, node["pointer"], keys)))
        if op == "decision":
            keys = _resolve_key_list(node.get("keys", []), env)
            return z3_vars[(node["field"], keys)]
        if op == "obs":
            keys = _resolve_key_list(node.get("keys", []), env)
            return obs_terms[(node["id"], keys)]
        if op == "prev_obs":
            assert prev_term is not None
            return prev_term
        if op == "neg":
            return -_enc_expr(node["arg"], env, prev_term)
        if op == "abs":
            inner = _enc_expr(node["arg"], env, prev_term)
            return z3.If(inner >= 0, inner, -inner)
        if op == "add":
            terms = [_enc_expr(a, env, prev_term) for a in node["args"]]
            return z3.Sum(terms) if terms else z3.RealVal(0)
        if op == "sub":
            return _enc_expr(node["left"], env, prev_term) - _enc_expr(node["right"], env, prev_term)
        if op == "mul":
            return _enc_expr(node["left"], env, prev_term) * _enc_expr(node["right"], env, prev_term)
        if op == "div":
            return _enc_expr(node["left"], env, prev_term) / _enc_expr(node["right"], env, prev_term)
        if op == "sum":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            terms = [_enc_expr(node["body"], b, prev_term) for b in bindings]
            return z3.Sum(terms) if terms else z3.RealVal(0)
        raise ValueError(f"Unsupported declarative expr op {op!r}")

    def _enc_pred(node: dict[str, Any], env: Mapping[str, str]) -> z3.BoolRef:
        op = node["op"]
        if op == "forall":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            parts = [_enc_pred(node["body"], b) for b in bindings]
            return z3.And(parts) if parts else z3.BoolVal(True)
        if op == "and":
            return z3.And([_enc_pred(a, env) for a in node["args"]])
        if op == "or":
            return z3.Or([_enc_pred(a, env) for a in node["args"]])
        if op == "not":
            return z3.Not(_enc_pred(node["arg"], env))
        if op == "implies":
            return z3.Implies(_enc_pred(node["if"], env), _enc_pred(node["then"], env))
        if op == "le":
            return _enc_expr(node["left"], env) <= _enc_expr(node["right"], env)
        if op == "ge":
            return _enc_expr(node["left"], env) >= _enc_expr(node["right"], env)
        if op == "eq":
            return _enc_expr(node["left"], env) == _enc_expr(node["right"], env)
        if op == "lt":
            return _enc_expr(node["left"], env) < _enc_expr(node["right"], env)
        if op == "gt":
            return _enc_expr(node["left"], env) > _enc_expr(node["right"], env)
        if op == "is_binary":
            t = _enc_expr(node["arg"], env)
            return z3.Or(t == 0, t == 1)
        if op == "is_int":
            return z3.IsInt(_enc_expr(node["arg"], env))
        if op == "in_allowed":
            return z3.BoolVal(_eval_data_filter(psir, node, env))
        raise ValueError(f"Unsupported declarative pred op {op!r}")

    # Encode observations
    for obs in psir.get("observations", []):
        oid = obs["id"]
        defn = obs["definition"]
        bindings = _iter_bindings(psir, defn.get("for_each", []), defn.get("where"), {})
        var_order = [item["var"] for item in defn.get("for_each", [])]
        if "recurrence" in defn:
            cur = _enc_expr(defn["initial"], {})
            for b in bindings:
                cur = _enc_expr(defn["recurrence"], b, prev_term=cur)
                key = tuple(b[v] for v in var_order)
                obs_terms[(oid, key)] = cur
        else:
            for b in bindings:
                val = _enc_expr(defn["expr"], b)
                key = tuple(b[v] for v in var_order)
                obs_terms[(oid, key)] = val

    req_formulas: list[tuple[str, z3.BoolRef]] = [
        (req["id"], _enc_pred(req["predicate"], {})) for req in psir.get("requirements", [])
    ]
    obj_expr = _enc_expr(psir["objective"]["expression"], {})
    return z3_vars, req_formulas, obj_expr


# ---------------------------------------------------------------------------
# PSV-07: Mathematical Diagnostics Engine (Feasibility, MUS, Boundedness, Singleton, Implied Bounds)
# ---------------------------------------------------------------------------


def run_psv07_mathematical_diagnostics(
    psir: dict[str, Any],
    *,
    timeout_ms: int = 5000,
) -> tuple[PSVRuleResult, MathematicalDiagnostics]:
    """Diagnose PSIR feasibility, verified MUS, boundedness, cardinality, and implied variable bounds."""
    t0 = time.perf_counter()
    if psir.get("contract") != "declarative":
        diag = MathematicalDiagnostics()
        res = PSVRuleResult(
            rule_id="PSV-07",
            module="mathematical_diagnostics",
            severity=PSVSeverity.DIAGNOSTIC,
            status=PSVRuleStatus.NOT_APPLICABLE,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            evidence={"reason": f"Direct PSIR Z3 diagnostics require contract='declarative', got {psir.get('contract')!r}"},
        )
        return res, diag

    try:
        z3_vars, req_formulas, obj_expr = _encode_declarative_psir_to_z3(psir)
    except Exception as exc:
        diag = MathematicalDiagnostics()
        res = PSVRuleResult(
            rule_id="PSV-07",
            module="mathematical_diagnostics",
            severity=PSVSeverity.DIAGNOSTIC,
            status=PSVRuleStatus.INCONCLUSIVE,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 3),
            evidence={"reason": f"PSIR Z3 encoding failed: {exc}"},
        )
        return res, diag

    # 1. Feasibility check with named tracking literals for UNSAT core
    solver = z3.Solver()
    solver.set("timeout", timeout_ms)
    track_to_rid: dict[str, str] = {}
    req_by_id: dict[str, z3.BoolRef] = {}
    for rid, formula in req_formulas:
        tname = f"__trk_{rid}"
        track_to_rid[tname] = rid
        req_by_id[rid] = formula
        solver.assert_and_track(formula, z3.Bool(tname))

    chk = solver.check()
    feasibility = FeasibilityDiagStatus.UNKNOWN
    boundedness = BoundednessDiagStatus.UNKNOWN
    cardinality = CardinalityDiagStatus.UNKNOWN
    conflict_mus: list[str] = []
    mus_verified: bool | None = None
    implied_bounds: dict[str, dict[str, bool]] = {}
    witness_1: dict[str, Any] | None = None
    witness_2: dict[str, Any] | None = None

    if chk == z3.unsat:
        feasibility = FeasibilityDiagStatus.INFEASIBLE
        boundedness = BoundednessDiagStatus.NOT_APPLICABLE
        cardinality = CardinalityDiagStatus.EMPTY

        # Step A: Raw Z3 UNSAT core
        raw_core = sorted(
            track_to_rid[str(lit)] for lit in solver.unsat_core() if str(lit) in track_to_rid
        )
        # Step B: Deterministic deletion-based MUS minimization!
        current_mus = list(raw_core)
        mus_verified = True
        for rid in list(raw_core):
            trial = [r for r in current_mus if r != rid]
            s_try = z3.Solver()
            s_try.set("timeout", max(1000, timeout_ms // 2))
            for r in trial:
                s_try.add(req_by_id[r])
            res_try = s_try.check()
            if res_try == z3.unsat:
                current_mus = trial  # r is redundant for the conflict
            elif res_try == z3.unknown:
                mus_verified = False  # conservatively keep r, mark minimality unverified
        conflict_mus = sorted(current_mus)

    elif chk == z3.sat:
        feasibility = FeasibilityDiagStatus.FEASIBLE
        m1 = solver.model()
        witness_1 = _decode_z3_model_to_decision(psir, m1, z3_vars)

        # 2. Cardinality check: does a second distinct feasible decision exist?
        s2 = z3.Solver()
        s2.set("timeout", timeout_ms)
        for _, formula in req_formulas:
            s2.add(formula)
        diff_lits = [
            z3_vars[c] != _z3_q(_z3_val_to_fraction(m1.eval(z3_vars[c], model_completion=True)))
            for c in sorted(z3_vars)
        ]
        s2.add(z3.Or(diff_lits) if diff_lits else z3.BoolVal(False))
        chk2 = s2.check()
        if chk2 == z3.unsat:
            cardinality = CardinalityDiagStatus.SINGLETON
        elif chk2 == z3.sat:
            cardinality = CardinalityDiagStatus.MULTIPLE
            witness_2 = _decode_z3_model_to_decision(psir, s2.model(), z3_vars)

        # 3. Boundedness check (independent from feasibility!) via z3.Optimize()
        direction = psir["objective"]["direction"]
        opt = z3.Optimize()
        opt.set("timeout", timeout_ms)
        for _, formula in req_formulas:
            opt.add(formula)
        h = opt.maximize(obj_expr) if direction == "max" else opt.minimize(obj_expr)
        ochk = opt.check()
        if ochk == z3.sat:
            bound_val = opt.upper(h) if direction == "max" else opt.lower(h)
            b_str = str(bound_val)
            if "oo" in b_str or "inf" in b_str.lower():
                boundedness = BoundednessDiagStatus.UNBOUNDED
            else:
                boundedness = BoundednessDiagStatus.BOUNDED
        else:
            boundedness = BoundednessDiagStatus.UNKNOWN

        # 4. Implied finite bounds per coordinate (for <= 50 vars; feeds PSV-08)
        if len(z3_vars) <= 50:
            for c in sorted(z3_vars):
                lbl = f"{c[0]}[{','.join(c[1])}]"
                opt_lo = z3.Optimize()
                opt_lo.set("timeout", max(500, timeout_ms // 4))
                for _, formula in req_formulas:
                    opt_lo.add(formula)
                h_lo = opt_lo.minimize(z3_vars[c])
                lo_fin = opt_lo.check() == z3.sat and ("oo" not in str(opt_lo.lower(h_lo)))

                opt_hi = z3.Optimize()
                opt_hi.set("timeout", max(500, timeout_ms // 4))
                for _, formula in req_formulas:
                    opt_hi.add(formula)
                h_hi = opt_hi.maximize(z3_vars[c])
                hi_fin = opt_hi.check() == z3.sat and ("oo" not in str(opt_hi.upper(h_hi)))
                implied_bounds[lbl] = {"lower_finite": lo_fin, "upper_finite": hi_fin}

    diag = MathematicalDiagnostics(
        feasibility=feasibility,
        boundedness=boundedness,
        cardinality_hint=cardinality,
        conflict_mus=conflict_mus,
        mus_minimality_verified=mus_verified,
        implied_finite_bounds=implied_bounds,
        feasible_witness=witness_1,
        second_feasible_witness=witness_2,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    rule_status = (
        PSVRuleStatus.INCONCLUSIVE
        if feasibility == FeasibilityDiagStatus.UNKNOWN
        else PSVRuleStatus.PASSED
    )
    res = PSVRuleResult(
        rule_id="PSV-07",
        module="mathematical_diagnostics",
        severity=PSVSeverity.DIAGNOSTIC,
        status=rule_status,
        elapsed_ms=elapsed_ms,
        evidence={
            "feasibility": feasibility.value,
            "boundedness": boundedness.value,
            "cardinality_hint": cardinality.value,
            "conflict_mus": conflict_mus,
            "mus_minimality_verified": mus_verified,
            "implied_finite_bounds_count": len(implied_bounds),
        },
    )
    return res, diag


# ---------------------------------------------------------------------------
# PSV-08: Ambiguity & Assumption Analyzer
# ---------------------------------------------------------------------------


def run_psv08_ambiguity_and_assumptions(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    spans_by_id: dict[str, dict[str, Any]],
    diagnostics: MathematicalDiagnostics,
) -> tuple[PSVRuleResult, list[str], list[dict[str, Any]]]:
    """Classify epistemic origins, detect unapproved assumptions, and surface genuine ambiguities (avoiding implied-bound false positives)."""
    t0 = time.perf_counter()
    epistemic_counts: dict[str, int] = {}
    pending_assumptions: list[str] = []
    unresolved_questions: list[dict[str, Any]] = []
    auto_clarifications: list[dict[str, Any]] = []

    def _bump(origin: str) -> None:
        epistemic_counts[origin] = epistemic_counts.get(origin, 0) + 1

    # 1. Track PSIR assumptions with status != "confirmed"
    psir_assumptions_by_id = {a["id"]: a for a in psir.get("assumptions", []) if "id" in a}
    for aid, a in psir_assumptions_by_id.items():
        if a.get("status") != "confirmed":
            pending_assumptions.append(aid)

    # 2. Track existing open questions in PSIR
    existing_q_ids: set[str] = set()
    for q in psir.get("open_questions", []):
        qid = q.get("id", "")
        existing_q_ids.add(qid)
        if q.get("status") != "resolved":
            unresolved_questions.append(dict(q))

    # 3. Inspect requirement links for proposed_assumption / unresolved_ambiguity
    for rl in trace_bundle.get("requirement_links", []):
        origin = rl["epistemic_origin"]
        _bump(origin)
        if origin == "proposed_assumption":
            aid = rl.get("assumption_id") or f"ASSUMP_{rl['requirement_id']}"
            if aid not in pending_assumptions:
                if aid not in psir_assumptions_by_id or psir_assumptions_by_id[aid].get("status") != "confirmed":
                    pending_assumptions.append(aid)

    _bump(trace_bundle.get("objective_link", {}).get("epistemic_origin", "explicit_requirement"))

    # 4. Inspect decision_field_links for domain ambiguity (P16) vs explicit / convention
    for fl in trace_bundle.get("decision_field_links", []):
        fid = fl["field_id"]
        dom_origin = fl["domain_origin"]
        _bump(dom_origin)
        if dom_origin == "unresolved_ambiguity":
            qid = fl.get("question_id") or f"Q-DOMAIN-{fid}"
            if qid not in existing_q_ids:
                clar = {
                    "id": qid,
                    "status": "open",
                    "field_id": fid,
                    "question": f"Apakah variabel keputusan '{fid}' boleh bernilai pecahan (kontinu) atau harus bilangan bulat (integer)?",
                }
                auto_clarifications.append(clar)
                unresolved_questions.append(clar)
                existing_q_ids.add(qid)
        elif dom_origin == "proposed_assumption":
            aid = fl.get("assumption_id") or f"ASSUMP_DOM_{fid}"
            if aid not in pending_assumptions:
                pending_assumptions.append(aid)
        elif dom_origin == "explicit_requirement":
            # Verify there is actually an explicit domain cue in cited spans; if not, surface ambiguity!
            f_texts = " ".join(spans_by_id[s]["exact_quote"] for s in fl.get("source_span_ids", []) if s in spans_by_id)
            has_any_dom_cue = bool(
                _CONT_DOMAIN_CUES.search(f_texts)
                or _INT_DOMAIN_CUES.search(f_texts)
                or _BIN_DOMAIN_CUES.search(f_texts)
            )
            if not has_any_dom_cue:
                qid = f"Q-DOMAIN-{fid}"
                if qid not in existing_q_ids:
                    clar = {
                        "id": qid,
                        "status": "open",
                        "field_id": fid,
                        "question": f"Domain variabel '{fid}' tidak disebutkan eksplisit di teks sumber; apakah kontinu (real) atau bilangan bulat (integer)?",
                    }
                    auto_clarifications.append(clar)
                    unresolved_questions.append(clar)
                    existing_q_ids.add(qid)

    # 5. Implied bounds awareness: verify we DO NOT falsely flag missing explicit upper bounds when implied finite!
    implied_upper_verified = [
        lbl for lbl, b in diagnostics.implied_finite_bounds.items() if b.get("upper_finite") is True
    ]

    # 6. Check strict inequality (< / >) on continuous variables
    for req in psir.get("requirements", []):
        pred = req.get("predicate", {})
        if isinstance(pred, dict) and pred.get("op") in ("lt", "gt"):
            qid = f"Q-STRICT-{req['id']}"
            if qid not in existing_q_ids:
                clar = {
                    "id": qid,
                    "status": "open",
                    "requirement_id": req["id"],
                    "question": f"Aturan '{req['id']}' memakai ketidaksamaan ketat ({pred['op']}); apakah batas inklusif (<= / >=) dimaksudkan pada LP kontinu?",
                }
                auto_clarifications.append(clar)
                unresolved_questions.append(clar)
                existing_q_ids.add(qid)

    needs_clar = bool(pending_assumptions or unresolved_questions)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    res = PSVRuleResult(
        rule_id="PSV-08",
        module="ambiguity_and_assumptions",
        severity=PSVSeverity.CLARIFICATION,
        status=PSVRuleStatus.PASSED if not needs_clar else PSVRuleStatus.INCONCLUSIVE,
        elapsed_ms=elapsed_ms,
        evidence={
            "epistemic_breakdown": epistemic_counts,
            "pending_assumptions": sorted(set(pending_assumptions)),
            "unresolved_questions": unresolved_questions,
            "auto_generated_clarifications": auto_clarifications,
            "implied_finite_upper_bounds_recognized": implied_upper_verified,
        },
    )
    return res, sorted(set(pending_assumptions)), unresolved_questions


# ---------------------------------------------------------------------------
# PSV-09: Deterministic Explanation Engine (Zero-LLM Back-Translation + Z3 Scenarios)
# ---------------------------------------------------------------------------


def _render_psir_expr(node: Any) -> str:
    if not isinstance(node, dict):
        return str(node)
    op = node.get("op")
    if op == "const":
        return str(node["value"])
    if op == "data":
        ptr = node["pointer"].replace("/data/", "")
        ks = node.get("keys", [])
        if not ks:
            return ptr
        kstr = ",".join(k["var"] if isinstance(k, dict) and "var" in k else str(k) for k in ks)
        return f"{ptr}[{kstr}]"
    if op == "decision":
        ks = node.get("keys", [])
        kstr = ",".join(k["var"] if isinstance(k, dict) and "var" in k else str(k) for k in ks)
        return f"{node['field']}[{kstr}]"
    if op == "obs":
        ks = node.get("keys", [])
        kstr = ",".join(k["var"] if isinstance(k, dict) and "var" in k else str(k) for k in ks)
        return f"obs:{node['id']}[{kstr}]"
    if op == "neg":
        return f"-({_render_psir_expr(node['arg'])})"
    if op == "add":
        return " + ".join(_render_psir_expr(a) for a in node.get("args", []))
    if op == "sub":
        return f"({_render_psir_expr(node['left'])} - {_render_psir_expr(node['right'])})"
    if op == "mul":
        return f"{_render_psir_expr(node['left'])} * {_render_psir_expr(node['right'])}"
    if op == "div":
        return f"({_render_psir_expr(node['left'])} / {_render_psir_expr(node['right'])})"
    if op == "sum":
        fe = ", ".join(f"{it['var']} in {it['in'].replace('/data/', '')}" for it in node.get("for_each", []))
        return f"SUM({fe}: {_render_psir_expr(node['body'])})"
    return str(op)


def _render_psir_pred(node: Any) -> str:
    if not isinstance(node, dict):
        return str(node)
    op = node.get("op")
    if op == "forall":
        fe = ", ".join(f"{it['var']} in {it['in'].replace('/data/', '')}" for it in node.get("for_each", []))
        return f"FORALL({fe}): {_render_psir_pred(node['body'])}"
    rel_map = {"le": "<=", "ge": ">=", "eq": "==", "lt": "<", "gt": ">"}
    if op in rel_map:
        return f"{_render_psir_expr(node['left'])} {rel_map[op]} {_render_psir_expr(node['right'])}"
    if op == "is_int":
        return f"{_render_psir_expr(node['arg'])} in Z"
    if op == "is_binary":
        return f"{_render_psir_expr(node['arg'])} in {{0, 1}}"
    if op == "implies":
        return f"IF ({_render_psir_pred(node['if'])}) THEN ({_render_psir_pred(node['then'])})"
    return str(op)


def run_psv09_deterministic_explanation(
    psir: dict[str, Any],
    trace_bundle: dict[str, Any],
    spans_by_id: dict[str, dict[str, Any]],
    diagnostics: MathematicalDiagnostics,
) -> tuple[PSVRuleResult, PSVEExplanationCard]:
    """Deterministically back-translate PSIR AST to human-readable specification card + Z3 concrete examples."""
    t0 = time.perf_counter()
    lines: list[str] = [f"### Ringkasan Spesifikasi Formal (`{psir.get('problem_id', 'unknown')}`)"]

    # 1. Decision variables
    lines.append("\n**Variabel Keputusan:**")
    fl_by_id = {fl["field_id"]: fl for fl in trace_bundle.get("decision_field_links", [])}
    for fdef in psir.get("decision_space", []):
        fid = fdef["id"]
        fl = fl_by_id.get(fid, {})
        origin = fl.get("domain_origin", "unknown")
        lines.append(f"- `{fid}` (unit: `{fdef.get('unit')}`, axes: `{fdef.get('axes')}`, origin domain: `{origin}`)")

    # 2. Objective
    obj = psir.get("objective", {})
    obj_link = trace_bundle.get("objective_link", {})
    obj_quotes = [spans_by_id[s]["exact_quote"] for s in obj_link.get("source_span_ids", []) if s in spans_by_id]
    lines.append("\n**Tujuan (Objective):**")
    lines.append(
        f"- `{obj.get('direction', '?').upper()}` `{_render_psir_expr(obj.get('expression'))}` "
        f"(unit: `{obj.get('unit')}`, require_reported_value: `{obj.get('require_reported_value', False)}`)"
    )
    if obj_quotes:
        lines.append(f"  - Sumber: \"{'; '.join(obj_quotes)}\"")

    # 3. Requirements with exact source quotes side-by-side
    lines.append("\n**Aturan Kelayakan:**")
    rl_by_id = {rl["requirement_id"]: rl for rl in trace_bundle.get("requirement_links", [])}
    for req in psir.get("requirements", []):
        rid = req["id"]
        rl = rl_by_id.get(rid, {})
        quotes = [spans_by_id[s]["exact_quote"] for s in rl.get("source_span_ids", []) if s in spans_by_id]
        q_disp = f' | sumber: "{"; ".join(quotes)}"' if quotes else f" | origin: `{rl.get('epistemic_origin', 'unlinked')}`"
        lines.append(f"- `{rid}`: `{_render_psir_pred(req.get('predicate'))}`{q_disp}")

    # 4. Derived & Irrelevant dispositions
    derivs = trace_bundle.get("derivations", [])
    if derivs:
        lines.append("\n**Derivasi / Konversi Satuan Eksak (`DERIVED`):**")
        for drv in derivs:
            lines.append(
                f"- `{drv['derivation_id']}`: `{drv['raw_values']}` ({drv.get('raw_unit', '')}) "
                f"`{drv['operation']}` (faktor `{drv.get('exact_factor')}`) -> `{drv['target_pointer']} = {drv['target_value']}` ({drv.get('target_unit', '')})"
            )

    irrelevants = [d for d in trace_bundle.get("dispositions", []) if d.get("status") == "IRRELEVANT"]
    if irrelevants:
        lines.append("\n**Informasi Diabaikan (`IRRELEVANT`):**")
        for d in irrelevants:
            lines.append(f"- `{d['raw_text']}` — justifikasi: {d.get('justification', '')}")

    # 5. Concrete Z3-synthesized business scenarios
    examples: list[dict[str, Any]] = []
    # Build temporary confirmed view solely for independent exact oracle evaluation of concrete examples
    eval_psir = dict(psir)
    eval_psir["baseline"] = {"status": "confirmed", "authority": "psve_explanation_eval"}
    eval_psir["assumptions"] = [{**a, "status": "confirmed"} for a in psir.get("assumptions", [])]
    eval_psir["open_questions"] = [{**q, "status": "resolved"} for q in psir.get("open_questions", [])]

    if diagnostics.feasibility == FeasibilityDiagStatus.FEASIBLE and diagnostics.feasible_witness is not None:
        try:
            ev1 = evaluate_psir_decision(eval_psir, diagnostics.feasible_witness)
            examples.append(
                {
                    "kind": "feasible_example",
                    "decision": diagnostics.feasible_witness,
                    "feasible": ev1.feasible,
                    "objective": format_rational(ev1.objective) if ev1.objective is not None else None,
                }
            )
            if diagnostics.second_feasible_witness is not None:
                ev2 = evaluate_psir_decision(eval_psir, diagnostics.second_feasible_witness)
                pref = (
                    compare_objective_preference(psir["objective"]["direction"], ev1.objective, ev2.objective)
                    if (ev1.objective is not None and ev2.objective is not None)
                    else None
                )
                examples.append(
                    {
                        "kind": "preference_comparison",
                        "left_decision": diagnostics.feasible_witness,
                        "right_decision": diagnostics.second_feasible_witness,
                        "left_objective": format_rational(ev1.objective) if ev1.objective is not None else None,
                        "right_objective": format_rational(ev2.objective) if ev2.objective is not None else None,
                        "preferred": pref,
                    }
                )
        except Exception:
            pass
    elif diagnostics.feasibility == FeasibilityDiagStatus.INFEASIBLE:
        examples.append(
            {
                "kind": "infeasible_conflict_mus",
                "conflict_mus": list(diagnostics.conflict_mus),
                "mus_minimality_verified": diagnostics.mus_minimality_verified,
            }
        )

    if diagnostics.boundedness == BoundednessDiagStatus.UNBOUNDED:
        examples.append(
            {
                "kind": "unbounded_diagnostic",
                "direction": psir.get("objective", {}).get("direction"),
                "note": "Objektif dapat membaik tanpa batas pada himpunan layak PSIR.",
            }
        )

    rendered = "\n".join(lines)
    exp_sha = hashlib.sha256(rendered.encode("utf-8")).hexdigest()
    card = PSVEExplanationCard(
        rendered_spec_markdown=rendered,
        concrete_examples=examples,
        explanation_sha256=exp_sha,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    res = PSVRuleResult(
        rule_id="PSV-09",
        module="deterministic_explanation",
        severity=PSVSeverity.ADVISORY,
        status=PSVRuleStatus.PASSED,
        elapsed_ms=elapsed_ms,
        evidence={"explanation_sha256": exp_sha, "examples_synthesized": len(examples)},
    )
    return res, card
