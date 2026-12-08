"""Behavioral testing validator (BEH-01..BEH-04) using independent PSIR oracles and exact MIR evaluator."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from fractions import Fraction
import random
from typing import Any

from mmve.formal.witness import extract_triangular_witness
from mmve.mir.analyzer import CanonicalInstance, VarCoord, analyze_mir
from mmve.mir.evaluator import eval_affine, evaluate_canonical, map_business_decision_to_mir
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

    # Fill any still-missing aux coords via triangular witness if available
    missing_aux = [c for c in aux_coords if c not in assignment]
    if missing_aux:
        tri = extract_triangular_witness(instance, primary_coords, aux_coords)
        if tri is not None:
            for c in missing_aux:
                assignment[c] = eval_affine(tri[c], assignment)
    return assignment, []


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
    """Run BEH-01 (explicit cases), BEH-02 (preferences & objective values), BEH-03 (seeded property), BEH-04 (metamorphic)."""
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
            else:
                if any(c not in assignment for c in instance.variables):
                    # Cannot complete aux vars for infeasible case where oracle didn't emit obs ->
                    # check primary bounds/constraints or skip aux-only check if oracle already infeasible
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
                # Check derived observations when explicit candidate observations were provided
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
    if not prefs_list and not (require_val and cases_list):
        outcomes["BEH-02"] = BehavioralRuleOutcome(
            rule_id="BEH-02",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={"reason": "No preference pairs or objective value checks applicable"},
        )
    else:
        beh02_failures: list[dict[str, Any]] = []
        p_dir = psir["objective"]["direction"]
        m_dir = instance.objective.sense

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

    # --- BEH-03: Deterministic seeded boundary & property-based sampling ---
    if property_samples <= 0:
        outcomes["BEH-03"] = BehavioralRuleOutcome(
            rule_id="BEH-03",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={"reason": "Property sampling disabled"},
        )
    else:
        rng = random.Random(seed)
        contract = psir["contract"]
        prop_failures: list[dict[str, Any]] = []
        sampled_count = 0
        feasible_count = 0

        for _ in range(property_samples):
            decision = _sample_decision_for_contract(contract, psir["data"], rng)
            if decision is None:
                break
            sampled_count += 1
            p_eval = evaluate_psir_decision(psir, decision)
            if p_eval.feasible:
                feasible_count += 1
            assignment, map_viols = _complete_aux_for_decision(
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
                # Cannot uniquely determine aux vars without triangular witness -> skip ambiguous point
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
            if (
                require_val
                and p_eval.feasible
                and m_f
                and p_eval.objective is not None
                and m_obj is not None
                and objective_unit_scale * m_obj != p_eval.objective
            ):
                prop_failures.append(
                    {
                        "disagreement": "reported_value_mismatch",
                        "decision": decision,
                        "psir_objective": format_rational(p_eval.objective),
                        "mir_objective": format_rational(m_obj),
                    }
                )
                break

        if sampled_count == 0:
            outcomes["BEH-03"] = BehavioralRuleOutcome(
                rule_id="BEH-03",
                status=RuleStatus.NOT_APPLICABLE,
                evidence={"reason": f"No property generator registered for contract {contract!r}"},
            )
        else:
            outcomes["BEH-03"] = BehavioralRuleOutcome(
                rule_id="BEH-03",
                status=RuleStatus.FAILED if prop_failures else RuleStatus.PASSED,
                evidence={
                    "seed": seed,
                    "samples_evaluated": sampled_count,
                    "feasible_samples": feasible_count,
                    "failures": prop_failures,
                    "evidence_level": "testing_only",
                },
            )

    # --- BEH-04: Metamorphic invariance checks (MR-1: permutation, MR-4: relation flip with negation) ---
    mr_failures: list[str] = []
    # MR-1: Reverse declaration order of constraints and sets.members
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

    # MR-4: Flip le <-> ge with negated operands on constraints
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


def _sample_decision_for_contract(
    contract: str,
    data: dict[str, Any],
    rng: random.Random,
) -> dict[str, Any] | None:
    """Deterministic rational/integer decision sampler for built-in contracts."""
    if contract == "production":
        pool = [Fraction(k, 2) for k in range(-2, 11)]
        return {
            "quantity_kg": {p: format_rational(rng.choice(pool)) for p in data["products"]}
        }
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
        q_pool = [Fraction(k, 2) for k in range(-1, 12)]
        y_pool = [Fraction(0), Fraction(1), Fraction(1, 2)]
        return {
            "order_kg": {t: format_rational(rng.choice(q_pool)) for t in data["periods"]},
            "slot_open": {t: format_rational(rng.choice(y_pool)) for t in data["periods"]},
        }
    return None
