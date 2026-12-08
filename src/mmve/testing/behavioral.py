"""Behavioral testing validator (BEH-01..BEH-04) using independent PSIR oracles and exact MIR evaluator."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import product
import random
from typing import Any

from mmve.formal.witness import extract_triangular_witness
from mmve.mir.analyzer import CanonicalInstance, VarCoord, analyze_mir
from mmve.mir.evaluator import eval_affine, evaluate_canonical, map_business_decision_to_mir
from mmve.psir.loader import resolve_json_pointer
from mmve.psir.oracles import compare_objective_preference, evaluate_psir_decision
from mmve.types import RuleStatus, format_rational, parse_rational


@dataclass
class BehavioralRuleOutcome:
    rule_id: str
    status: RuleStatus
    evidence: dict[str, Any] = field(default_factory=dict)


@dataclass
class BehavioralSuiteResult:
    outcomes: dict[str, BehavioralRuleOutcome]


def _complete_aux_for_decision(
    instance: CanonicalInstance,
    psir: dict[str, Any],
    decision_mapping: list[dict[str, Any]],
    decision: dict[str, Any],
    *,
    explicit_observations: dict[str, Any] | None = None,
    oracle_observations: dict[str, Any] | None = None,
) -> tuple[dict[VarCoord, Fraction] | None, list[str]]:
    """Map decision and fill any derived_observation/auxiliary coords using triangular witness or oracle."""
    primary_var_ids = {e["variable"] for e in decision_mapping if e["mode"] in ("direct", "zero_outside_support")}
    primary_coords = {c for c in instance.variables if c[0] in primary_var_ids}
    aux_coords = set(instance.variables.keys()) - primary_coords

    obs_to_use = explicit_observations if explicit_observations is not None else oracle_observations
    assignment, viols = map_business_decision_to_mir(
        instance,
        psir,
        decision_mapping,
        decision,
        observations=obs_to_use,
    )
    if assignment is None:
        return None, viols

    missing_aux = [c for c in aux_coords if c not in assignment]
    if missing_aux:
        tri = extract_triangular_witness(instance, primary_coords, aux_coords)
        if tri is not None:
            for c in missing_aux:
                assignment[c] = eval_affine(tri[c], assignment)
    return assignment, []


def _generate_boundary_and_property_decisions(
    psir: dict[str, Any],
    property_samples: int,
    seed: int,
) -> list[dict[str, Any]]:
    """Generate deterministic boundary-targeted + seeded property decisions for ANY PSIR contract."""
    rng = random.Random(seed)
    contract = psir["contract"]
    data = psir["data"]
    decisions: list[dict[str, Any]] = []

    # 1. Domain-aware boundary cases for built-in contracts
    if contract == "production":
        products = data["products"]
        limits = {p: parse_rational(data["max_output_kg"][p]) for p in products}
        decisions.append({"quantity_kg": {p: "0" for p in products}})
        for p in products:
            # At limit, above limit, negative, and fractional
            decisions.append({"quantity_kg": {q: format_rational(limits[q]) if q == p else "0" for q in products}})
            decisions.append({"quantity_kg": {q: format_rational(limits[q] + 1) if q == p else "0" for q in products}})
            decisions.append({"quantity_kg": {q: "-1" if q == p else "0" for q in products}})
            decisions.append({"quantity_kg": {q: "1/2" if q == p else "0" for q in products}})
    elif contract == "shift_assignment":
        workers = data["workers"]
        shifts = data["shifts"]
        avail = {w: set(data["available_shifts"][w]) for w in workers}
        # Exercise every eligible pair individually in a valid-like pattern and double-cover pattern
        for s in shifts:
            elig_w = [w for w in workers if s in avail[w]]
            # Double-cover on shift s (targets MUT-02 eq -> ge) + 1 worker on other shifts
            if len(elig_w) >= 2:
                rows = [{"key": [elig_w[0], s], "value": "1"}, {"key": [elig_w[1], s], "value": "1"}]
                used = {elig_w[0], elig_w[1]}
                for s2 in shifts:
                    if s2 == s:
                        continue
                    cand_w = [w for w in workers if s2 in avail[w] and w not in used]
                    if cand_w:
                        rows.append({"key": [cand_w[0], s2], "value": "1"})
                        used.add(cand_w[0])
                decisions.append({"assignment_share": rows})
        # Exercise every eligible (w, s) pair inside a greedy feasible completion (targets MUT-12 narrow support!)
        for w0 in workers:
            for s0 in data["available_shifts"][w0]:
                rows = [{"key": [w0, s0], "value": "1"}]
                used_w = {w0}
                for s2 in shifts:
                    if s2 == s0:
                        continue
                    cand_w = [w for w in workers if s2 in avail[w] and w not in used_w]
                    if cand_w:
                        rows.append({"key": [cand_w[0], s2], "value": "1"})
                        used_w.add(cand_w[0])
                decisions.append({"assignment_share": rows})
        # Fractional assignment (targets MUT-05 binary relaxation)
        decisions.append(
            {
                "assignment_share": [
                    {"key": [w, s], "value": "1/2"}
                    for w in workers
                    for s in data["available_shifts"][w]
                ]
            }
        )
    elif contract == "inventory":
        periods = data["periods"]
        caps = {t: parse_rational(data["capacity_kg"][t]) for t in periods}
        demands = {t: parse_rational(data["demand_kg"][t]) for t in periods}
        # Full-capacity order plan (targets MUT-04 tightened upper bound < capacity!)
        decisions.append(
            {
                "order_kg": {t: format_rational(caps[t]) for t in periods},
                "slot_open": {t: "1" for t in periods},
            }
        )
        # Demand-matching plan
        decisions.append(
            {
                "order_kg": {t: format_rational(demands[t]) for t in periods},
                "slot_open": {t: "1" for t in periods},
            }
        )
        # Closed-slot positive order (targets MUT-01 drop activation)
        decisions.append(
            {
                "order_kg": {t: format_rational(demands[t]) for t in periods},
                "slot_open": {t: "0" if i == len(periods) - 1 else "1" for i, t in enumerate(periods)},
            }
        )
    else:
        # Generic boundary vectors (all-0, single-1, single-(-1), single-1/2) for any registered contract
        for fdef in psir["decision_space"]:
            if fdef["shape"] == "total_map" and len(psir["decision_space"]) == 1:
                fid = fdef["id"]
                _, labels = resolve_json_pointer(psir, fdef["axes"][0])
                decisions.append({fid: {lbl: "0" for lbl in labels}})
                if len(labels) <= 12:
                    probe_labels = labels
                else:
                    # Deterministic O(1) representative subset (always includes first and last)
                    # plus dense all-1/all-(-1)/all-1/2 vectors; Z3 proves all N vars universally.
                    step = (len(labels) - 1) / 11.0
                    probe_labels = [labels[round(i * step)] for i in range(12)]
                    decisions.append({fid: {k: "1" for k in labels}})
                    decisions.append({fid: {k: "-1" for k in labels}})
                    decisions.append({fid: {k: "1/2" for k in labels}})
                for lbl in probe_labels:
                    decisions.append({fid: {k: "1" if k == lbl else "0" for k in labels}})
                    decisions.append({fid: {k: "-1" if k == lbl else "0" for k in labels}})
                    decisions.append({fid: {k: "1/2" if k == lbl else "0" for k in labels}})

    # 2. Seeded random samples (works generically for ANY PSIR contract via decision_space!)
    for _ in range(property_samples):
        decisions.append(_sample_generic_or_contract_decision(psir, rng))

    return decisions


def _sample_generic_or_contract_decision(psir: dict[str, Any], rng: random.Random) -> dict[str, Any]:
    """Sample a rational/integer decision for built-in or arbitrary registered PSIR contracts."""
    contract = psir["contract"]
    data = psir["data"]

    if contract == "production":
        pool = [Fraction(k, 2) for k in range(-2, 13)]
        return {"quantity_kg": {p: format_rational(rng.choice(pool)) for p in data["products"]}}

    if contract == "shift_assignment":
        val_pool = [Fraction(0), Fraction(1), Fraction(1, 2)]
        rows = []
        for w in data["workers"]:
            for s in data["shifts"]:
                v = rng.choice(val_pool)
                if v != 0:
                    rows.append({"key": [w, s], "value": format_rational(v)})
        return {"assignment_share": rows}

    if contract == "inventory":
        q_pool = [Fraction(k, 2) for k in range(-1, 13)]
        y_pool = [Fraction(0), Fraction(1), Fraction(1, 2)]
        return {
            "order_kg": {t: format_rational(rng.choice(q_pool)) for t in data["periods"]},
            "slot_open": {t: format_rational(rng.choice(y_pool)) for t in data["periods"]},
        }

    # Contract-agnostic generic sampler driven purely by PSIR decision_space metadata
    generic_pool = [
        Fraction(-2),
        Fraction(-1),
        Fraction(0),
        Fraction(1, 2),
        Fraction(1),
        Fraction(2),
        Fraction(3),
        Fraction(4),
        Fraction(5),
    ]
    decision: dict[str, Any] = {}
    for fdef in psir["decision_space"]:
        fid = fdef["id"]
        axis_lists: list[list[str]] = []
        for ax_ptr in fdef.get("axes", []):
            _, ax_val = resolve_json_pointer(psir, ax_ptr)
            axis_lists.append(list(ax_val))
        if fdef["shape"] == "total_map":
            labels = axis_lists[0] if axis_lists else []
            decision[fid] = {lbl: format_rational(rng.choice(generic_pool)) for lbl in labels}
        elif fdef["shape"] == "sparse_tuple":
            rows = []
            for combo in product(*axis_lists):
                v = rng.choice(generic_pool)
                if v != 0:
                    rows.append({"key": list(combo), "value": format_rational(v)})
            decision[fid] = rows
    return decision


def run_behavioral_suite(
    psir: dict[str, Any],
    mir_doc: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    *,
    cases: list[dict[str, Any]] | None = None,
    preferences: list[dict[str, Any]] | None = None,
    objective_unit_scale: Fraction = Fraction(1),
    property_samples: int = 40,
    seed: int = 0,
    explicit_candidate_observations: dict[str, dict[str, Any]] | None = None,
) -> BehavioralSuiteResult:
    """Run BEH-01 (explicit cases), BEH-02 (preferences & objective values), BEH-03 (boundary + property + pairwise prefs), BEH-04 (metamorphic)."""
    outcomes: dict[str, BehavioralRuleOutcome] = {}
    cases_list = cases or []
    prefs_list = preferences or []
    explicit_obs_map = explicit_candidate_observations or {}

    # --- BEH-01: Explicit cases (feasibility & derived observations) ---
    case_evals: dict[str, tuple[Any, Any]] = {}
    if not cases_list:
        outcomes["BEH-01"] = BehavioralRuleOutcome(
            rule_id="BEH-01",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={"reason": "No explicit test cases provided"},
        )
    else:
        failures: list[dict[str, Any]] = []
        for case in cases_list:
            cid = case["id"]
            decision = case["decision"]
            p_eval = evaluate_psir_decision(psir, decision)
            cand_obs = explicit_obs_map.get(cid)
            assignment, map_viols = _complete_aux_for_decision(
                instance,
                psir,
                decision_mapping,
                decision,
                explicit_observations=cand_obs,
                oracle_observations=p_eval.observations if p_eval.feasible else None,
            )
            if assignment is None:
                m_feasible = False
                m_obj = None
                m_viols = map_viols
            elif any(c not in assignment for c in instance.variables):
                m_feasible = False
                m_obj = None
                m_viols = ["incomplete_aux_completion"]
            else:
                m_eval = evaluate_canonical(instance, assignment)
                m_feasible = m_eval.feasible
                m_obj = m_eval.objective
                m_viols = m_eval.violations

            case_evals[cid] = (p_eval, (m_feasible, m_obj, assignment))

            if p_eval.feasible != m_feasible:
                failures.append(
                    {
                        "case_id": cid,
                        "disagreement": (
                            "candidate_accepts_forbidden"
                            if (m_feasible and not p_eval.feasible)
                            else "candidate_rejects_allowed"
                        ),
                        "decision": decision,
                        "psir_feasible": p_eval.feasible,
                        "psir_violations": p_eval.violations,
                        "mir_feasible": m_feasible,
                        "mir_violations": m_viols,
                    }
                )
            elif p_eval.feasible and m_feasible and cand_obs is not None:
                for entry in decision_mapping:
                    if entry["mode"] != "derived_observation":
                        continue
                    fid, vid = entry["field"], entry["variable"]
                    expected_map = p_eval.observations.get(fid, {})
                    for label, exp_val in expected_map.items():
                        actual_val = assignment[(vid, (label,))]
                        if actual_val != exp_val:
                            failures.append(
                                {
                                    "case_id": cid,
                                    "disagreement": "derived_value_mismatch",
                                    "field": fid,
                                    "key": [label],
                                    "psir": format_rational(exp_val),
                                    "mir": format_rational(actual_val),
                                }
                            )

        outcomes["BEH-01"] = BehavioralRuleOutcome(
            rule_id="BEH-01",
            status=RuleStatus.FAILED if failures else RuleStatus.PASSED,
            evidence={
                "cases_evaluated": len(cases_list),
                "failures": failures,
                "evidence_level": "testing_only",
            },
        )

    # --- BEH-02: Preferences & reported objective values ---
    require_val = bool(psir["objective"].get("require_reported_value", False))
    p_dir = psir["objective"]["direction"]
    m_dir = instance.objective.sense

    if not prefs_list and not (require_val and cases_list):
        outcomes["BEH-02"] = BehavioralRuleOutcome(
            rule_id="BEH-02",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={"reason": "No preference pairs or objective value checks applicable"},
        )
    else:
        beh02_failures: list[dict[str, Any]] = []
        for pref in prefs_list:
            pid = pref["id"]
            l_id, r_id = pref["left"], pref["right"]
            if l_id not in case_evals or r_id not in case_evals:
                continue
            p_l, (ml_f, ml_obj, _) = case_evals[l_id]
            p_r, (mr_f, mr_obj, _) = case_evals[r_id]
            if p_l.feasible and p_r.feasible and ml_f and mr_f and ml_obj is not None and mr_obj is not None:
                p_ord = compare_objective_preference(p_dir, p_l.objective, p_r.objective)
                m_ord = compare_objective_preference(m_dir, ml_obj, mr_obj)
                if p_ord != m_ord:
                    beh02_failures.append(
                        {
                            "preference_id": pid,
                            "disagreement": "opposite_preference",
                            "psir_preference": p_ord,
                            "mir_preference": m_ord,
                            "left_case": l_id,
                            "right_case": r_id,
                        }
                    )

        if require_val:
            for cid, (p_eval, (m_f, m_obj, _)) in case_evals.items():
                if p_eval.feasible and m_f and p_eval.objective is not None and m_obj is not None:
                    if objective_unit_scale * m_obj != p_eval.objective:
                        beh02_failures.append(
                            {
                                "case_id": cid,
                                "disagreement": "reported_value_mismatch",
                                "psir_objective": format_rational(p_eval.objective),
                                "mir_objective": format_rational(m_obj),
                                "kappa": format_rational(objective_unit_scale),
                            }
                        )

        outcomes["BEH-02"] = BehavioralRuleOutcome(
            rule_id="BEH-02",
            status=RuleStatus.FAILED if beh02_failures else RuleStatus.PASSED,
            evidence={
                "preferences_evaluated": len(prefs_list),
                "objective_value_checked": require_val,
                "failures": beh02_failures,
                "evidence_level": "testing_only",
            },
        )

    # --- BEH-03: Deterministic boundary + generic property sampling + pairwise preference checks ---
    if property_samples <= 0:
        outcomes["BEH-03"] = BehavioralRuleOutcome(
            rule_id="BEH-03",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={"reason": "Property sampling disabled"},
        )
    else:
        sample_decisions = _generate_boundary_and_property_decisions(psir, property_samples, seed)
        prop_failures: list[dict[str, Any]] = []
        sampled_count = 0
        feasible_points: list[tuple[dict[str, Any], Fraction, Fraction]] = []

        for decision in sample_decisions:
            sampled_count += 1
            p_eval = evaluate_psir_decision(psir, decision)
            assignment, _ = _complete_aux_for_decision(
                instance,
                psir,
                decision_mapping,
                decision,
                oracle_observations=p_eval.observations if p_eval.feasible else None,
            )
            if assignment is None:
                m_f = False
                m_obj = None
            elif any(c not in assignment for c in instance.variables):
                # Auxiliary variables not functionally determined (e.g., epigraph) -> cannot judge directly here
                continue
            else:
                m_eval = evaluate_canonical(instance, assignment)
                m_f = m_eval.feasible
                m_obj = m_eval.objective

            if p_eval.feasible != m_f:
                prop_failures.append(
                    {
                        "disagreement": (
                            "candidate_accepts_forbidden" if m_f else "candidate_rejects_allowed"
                        ),
                        "decision": decision,
                        "psir_feasible": p_eval.feasible,
                        "mir_feasible": m_f,
                    }
                )
                break

            if p_eval.feasible and m_f and p_eval.objective is not None and m_obj is not None:
                if require_val and objective_unit_scale * m_obj != p_eval.objective:
                    prop_failures.append(
                        {
                            "disagreement": "reported_value_mismatch",
                            "decision": decision,
                            "psir_objective": format_rational(p_eval.objective),
                            "mir_objective": format_rational(m_obj),
                        }
                    )
                    break
                feasible_points.append((decision, p_eval.objective, m_obj))

        # Check pairwise objective preferences across sampled feasible points
        if not prop_failures and len(feasible_points) >= 2:
            for idx in range(len(feasible_points) - 1):
                d1, po1, mo1 = feasible_points[idx]
                d2, po2, mo2 = feasible_points[idx + 1]
                p_ord = compare_objective_preference(p_dir, po1, po2)
                m_ord = compare_objective_preference(m_dir, mo1, mo2)
                if p_ord != m_ord:
                    prop_failures.append(
                        {
                            "disagreement": "opposite_preference",
                            "left_decision": d1,
                            "right_decision": d2,
                            "psir_preference": p_ord,
                            "mir_preference": m_ord,
                        }
                    )
                    break

        outcomes["BEH-03"] = BehavioralRuleOutcome(
            rule_id="BEH-03",
            status=RuleStatus.FAILED if prop_failures else RuleStatus.PASSED,
            evidence={
                "seed": seed,
                "samples_evaluated": sampled_count,
                "feasible_samples": len(feasible_points),
                "failures": prop_failures,
                "evidence_level": "testing_only",
            },
        )

    # --- BEH-04: Metamorphic invariance checks (MR-1: permutation, MR-4: relation flip with negation) ---
    mr_failures: list[str] = []
    perm_doc = copy.deepcopy(mir_doc)
    perm_doc["constraints"] = list(reversed(perm_doc["constraints"]))
    for s in perm_doc["sets"]:
        s["members"] = list(reversed(s["members"]))
    perm_res = analyze_mir(perm_doc)
    if not perm_res.valid or perm_res.instance is None:
        mr_failures.append("MR-1: permuted MIR failed static analysis")
    elif perm_res.instance.model_class != instance.model_class:
        mr_failures.append("MR-1: permuted MIR changed model_class")
    elif perm_res.instance.objective.expr != instance.objective.expr:
        mr_failures.append("MR-1: permuted MIR changed canonical objective")

    flip_doc = copy.deepcopy(mir_doc)
    for con in flip_doc["constraints"]:
        if con["relation"] in ("le", "ge"):
            con["relation"] = "ge" if con["relation"] == "le" else "le"
            con["left"] = {"op": "neg", "arg": con["left"]}
            con["right"] = {"op": "neg", "arg": con["right"]}
    flip_res = analyze_mir(flip_doc)
    if not flip_res.valid or flip_res.instance is None:
        mr_failures.append("MR-4: flipped-relation MIR failed static analysis")
    else:
        for cid, (_, (m_f, m_obj, assignment)) in case_evals.items():
            if assignment is not None and all(c in assignment for c in flip_res.instance.variables):
                fe = evaluate_canonical(flip_res.instance, assignment)
                if fe.feasible != m_f or fe.objective != m_obj:
                    mr_failures.append(f"MR-4: evaluation mismatch on case {cid!r}")
                    break

    outcomes["BEH-04"] = BehavioralRuleOutcome(
        rule_id="BEH-04",
        status=RuleStatus.FAILED if mr_failures else RuleStatus.PASSED,
        evidence={
            "relations_checked": ["MR-1", "MR-4"],
            "failures": mr_failures,
            "evidence_level": "testing_only",
        },
    )

    return BehavioralSuiteResult(outcomes=outcomes)
