"""Formal verification orchestrator (FRM-01..FRM-07) with mandatory exact counterexample re-validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Mapping

from mmve.formal.backend import BackendResult, ResourceLimits, SMTBackend, Z3SubprocessBackend
from mmve.formal.smt_encoder import (
    BusinessCoord,
    PSIR_SMT_ENCODERS,
    SMTQuery,
    build_aux_existence_check_query,
    build_completeness_query,
    build_diag_nonempty_query,
    build_diag_two_points_query,
    build_epigraph_queries,
    build_objective_determinism_query,
    build_objective_preference_query,
    build_objective_value_query,
    build_observation_query,
    build_soundness_query,
)
from mmve.formal.witness import plan_auxiliary_reduction
from mmve.mir.analyzer import AffineExpr, CanonicalInstance, VarCoord
from mmve.mir.evaluator import evaluate_canonical, map_business_decision_to_mir
from mmve.psir.oracles import compare_objective_preference, evaluate_psir_decision
from mmve.types import RuleStatus, format_rational


@dataclass(frozen=True)
class FormalBudgets:
    """Per-obligation timeout and resource budgets (docs/formal_verification_protocol.md §1.3)."""

    diag_timeout_ms: int = 5000
    qf_timeout_ms: int = 15000
    pref_timeout_ms: int = 20000
    quantified_timeout_ms: int = 30000
    memory_mb: int = 2048
    rlimit: int = 0
    seed: int = 0
    finite_expansion_limit: int = 64


@dataclass
class FormalRuleOutcome:
    """Outcome of a single formal rule FRM-01..FRM-07."""

    rule_id: str
    obligation_id: str
    status: RuleStatus
    logic: str | None = None
    strategy: str | None = None
    elapsed_ms: float = 0.0
    evidence: dict[str, Any] = field(default_factory=dict)
    backend_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class FormalSuiteResult:
    """Aggregated result of running FRM-01..FRM-07."""

    outcomes: dict[str, FormalRuleOutcome]
    feasible_region_empty: bool | None = None
    preference_vacuous: bool | None = None


def _decode_business_decision(
    psir: dict[str, Any],
    model: Mapping[str, Fraction],
    sym_map: Mapping[BusinessCoord, str],
) -> dict[str, Any]:
    """Decode an exact rational SMT model into a PSIR business decision dictionary."""
    decision: dict[str, Any] = {}
    for fdef in psir["decision_space"]:
        fid = fdef["id"]
        coords = sorted(c for c in sym_map if c[0] == fid)
        if fdef["shape"] == "total_map":
            decision[fid] = {c[1][0]: format_rational(model[sym_map[c]]) for c in coords}
        elif fdef["shape"] == "sparse_tuple":
            decision[fid] = [
                {"key": list(c[1]), "value": format_rational(model[sym_map[c]])}
                for c in coords
                if model[sym_map[c]] != 0
            ]
        else:
            raise ValueError(f"Unsupported PSIR field shape: {fdef['shape']!r}")
    return decision


def _decode_aux_assignment(
    model: Mapping[str, Fraction],
    aux_sym_map: Mapping[VarCoord, str],
) -> dict[VarCoord, Fraction]:
    return {coord: model[sname] for coord, sname in aux_sym_map.items()}


def _backend_meta(res: BackendResult) -> dict[str, Any]:
    return {
        "backend": res.backend,
        "version": res.version,
        "logic": res.logic,
        "raw_status": res.status,
        "smt2_sha256": res.smt2_sha256,
        "elapsed_ms": res.elapsed_ms,
        "reason_unknown": res.reason_unknown,
    }


def _eval_candidate_from_model(
    instance: CanonicalInstance,
    psir: dict[str, Any],
    decision_mapping: list[dict[str, Any]],
    decision: dict[str, Any],
    aux_vals: Mapping[VarCoord, Fraction],
):
    assignment, map_violations = map_business_decision_to_mir(
        instance, psir, decision_mapping, decision, aux_values=aux_vals
    )
    if assignment is None:
        return None, map_violations
    return evaluate_canonical(instance, assignment), []


def run_formal_verification(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    *,
    objective_unit_scale: Fraction = Fraction(1),
    objective_regime: str = "deterministic",  # "deterministic" (Regime 1) | "epigraph" (Regime 2)
    declared_witness: dict[VarCoord, AffineExpr] | None = None,
    backend: SMTBackend | None = None,
    budgets: FormalBudgets | None = None,
) -> FormalSuiteResult:
    """Execute FRM-01..FRM-07 according to docs/formal_verification_protocol.md."""
    owned_backend = backend is None
    solver: SMTBackend = backend if backend is not None else Z3SubprocessBackend()
    cfg = budgets or FormalBudgets()
    try:
        return _run_formal_verification_impl(
            psir=psir,
            instance=instance,
            decision_mapping=decision_mapping,
            objective_unit_scale=objective_unit_scale,
            objective_regime=objective_regime,
            declared_witness=declared_witness,
            solver=solver,
            cfg=cfg,
        )
    finally:
        if owned_backend and isinstance(solver, Z3SubprocessBackend):
            solver.close()


def _run_formal_verification_impl(
    *,
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    objective_unit_scale: Fraction,
    objective_regime: str,
    declared_witness: dict[VarCoord, AffineExpr] | None,
    solver: SMTBackend,
    cfg: FormalBudgets,
) -> FormalSuiteResult:
    outcomes: dict[str, FormalRuleOutcome] = {}

    contract = psir["contract"]
    if contract not in PSIR_SMT_ENCODERS:
        for rid, oid in [
            ("FRM-01", "PO-SOUND"),
            ("FRM-02", "PO-COMP"),
            ("FRM-03", "PO-OBS"),
            ("FRM-04", "PO-OBJ-DET"),
            ("FRM-05", "PO-OBJ-PREF"),
            ("FRM-06", "PO-OBJ-VAL"),
            ("FRM-07", "DIAG-VAC"),
        ]:
            outcomes[rid] = FormalRuleOutcome(
                rule_id=rid,
                obligation_id=oid,
                status=RuleStatus.INCONCLUSIVE,
                evidence={"reason": f"No audited SMT-LIB encoder registered for contract {contract!r}"},
            )
        return FormalSuiteResult(outcomes=outcomes)

    def _run_q(q: SMTQuery, timeout_ms: int) -> BackendResult:
        return solver.solve(
            logic=q.logic,
            smt2_body=q.smt2_body,
            symbols=q.symbols,
            limits=ResourceLimits(
                timeout_ms=timeout_ms,
                rlimit=cfg.rlimit,
                memory_mb=cfg.memory_mb,
                seed=cfg.seed,
            ),
        )

    # Partition coordinates into primary vs aux
    primary_var_ids = {e["variable"] for e in decision_mapping if e["mode"] in ("direct", "zero_outside_support")}
    primary_coords = {c for c in instance.variables if c[0] in primary_var_ids}
    aux_coords = set(instance.variables.keys()) - primary_coords

    witness_plan = plan_auxiliary_reduction(
        instance,
        primary_coords,
        aux_coords,
        declared_witness=declared_witness,
        finite_expansion_limit=cfg.finite_expansion_limit,
    )

    # --- 1. DIAG-NONEMPTY ---
    q_nonempty = build_diag_nonempty_query(psir, instance, decision_mapping)
    res_nonempty = _run_q(q_nonempty, cfg.diag_timeout_ms)
    feasible_region_empty: bool | None = None
    if res_nonempty.status == "sat":
        feasible_region_empty = False
    elif res_nonempty.status == "unsat":
        feasible_region_empty = True

    # --- 2. FRM-01 (PO-SOUND) ---
    q_sound = build_soundness_query(psir, instance, decision_mapping)
    res_sound = _run_q(q_sound, cfg.qf_timeout_ms)
    if res_sound.status == "unsat":
        outcomes["FRM-01"] = FormalRuleOutcome(
            rule_id="FRM-01",
            obligation_id="PO-SOUND",
            status=RuleStatus.PASSED,
            logic=q_sound.logic,
            strategy="direct_qf",
            elapsed_ms=res_sound.elapsed_ms,
            evidence={"proof": "UNSAT", "meaning": "F_M subseteq F_P within fixed_instance scope"},
            backend_meta=_backend_meta(res_sound),
        )
    elif res_sound.status == "sat":
        x_star = _decode_business_decision(psir, res_sound.model, q_sound.primary_sym_map)
        y_star = _decode_aux_assignment(res_sound.model, q_sound.aux_sym_map)
        p_eval = evaluate_psir_decision(psir, x_star)
        m_eval, map_viol = _eval_candidate_from_model(instance, psir, decision_mapping, x_star, y_star)
        confirmed = (m_eval is not None) and m_eval.feasible and (not p_eval.feasible)
        if confirmed:
            outcomes["FRM-01"] = FormalRuleOutcome(
                rule_id="FRM-01",
                obligation_id="PO-SOUND",
                status=RuleStatus.FAILED,
                logic=q_sound.logic,
                strategy="direct_qf",
                elapsed_ms=res_sound.elapsed_ms,
                evidence={
                    "revalidated": True,
                    "disagreement": "candidate_accepts_forbidden",
                    "counterexample_decision": x_star,
                    "counterexample_aux": {f"{c[0]}{list(c[1])}": format_rational(v) for c, v in y_star.items()},
                    "psir_violations": p_eval.violations,
                },
                backend_meta=_backend_meta(res_sound),
            )
        else:
            outcomes["FRM-01"] = FormalRuleOutcome(
                rule_id="FRM-01",
                obligation_id="PO-SOUND",
                status=RuleStatus.INCONCLUSIVE,
                logic=q_sound.logic,
                strategy="direct_qf",
                elapsed_ms=res_sound.elapsed_ms,
                evidence={
                    "error_code": "ENCODING_MISMATCH",
                    "revalidated": False,
                    "candidate_decision": x_star,
                    "psir_feasible": p_eval.feasible,
                    "mir_feasible": m_eval.feasible if m_eval else False,
                    "mapping_violations": map_viol,
                },
                backend_meta=_backend_meta(res_sound),
            )
    else:
        outcomes["FRM-01"] = FormalRuleOutcome(
            rule_id="FRM-01",
            obligation_id="PO-SOUND",
            status=RuleStatus.INCONCLUSIVE,
            logic=q_sound.logic,
            strategy="direct_qf",
            elapsed_ms=res_sound.elapsed_ms,
            evidence={"reason": res_sound.reason_unknown or res_sound.status},
            backend_meta=_backend_meta(res_sound),
        )

    # --- 3. FRM-03 (PO-OBS) ---
    q_obs = build_observation_query(psir, instance, decision_mapping)
    if q_obs is None:
        outcomes["FRM-03"] = FormalRuleOutcome(
            rule_id="FRM-03",
            obligation_id="PO-OBS",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={"reason": "No derived_observation entries in decision_mapping"},
        )
    else:
        res_obs = _run_q(q_obs, cfg.qf_timeout_ms)
        if res_obs.status == "unsat":
            outcomes["FRM-03"] = FormalRuleOutcome(
                rule_id="FRM-03",
                obligation_id="PO-OBS",
                status=RuleStatus.PASSED,
                logic=q_obs.logic,
                strategy="direct_qf",
                elapsed_ms=res_obs.elapsed_ms,
                evidence={"proof": "UNSAT", "meaning": "Derived observations match PSIR oracle on F_P cap F_M"},
                backend_meta=_backend_meta(res_obs),
            )
        elif res_obs.status == "sat":
            x_star = _decode_business_decision(psir, res_obs.model, q_obs.primary_sym_map)
            y_star = _decode_aux_assignment(res_obs.model, q_obs.aux_sym_map)
            p_eval = evaluate_psir_decision(psir, x_star)
            m_eval, _ = _eval_candidate_from_model(instance, psir, decision_mapping, x_star, y_star)
            mismatch_details: dict[str, Any] = {}
            if p_eval.feasible and m_eval is not None and m_eval.feasible:
                for entry in decision_mapping:
                    if entry["mode"] != "derived_observation":
                        continue
                    fid, vid = entry["field"], entry["variable"]
                    expected_map = p_eval.observations.get(fid, {})
                    for coord, val in y_star.items():
                        if coord[0] == vid:
                            exp_val = expected_map.get(coord[1][0])
                            if exp_val != val:
                                mismatch_details[f"{fid}{list(coord[1])}"] = {
                                    "psir": format_rational(exp_val) if exp_val is not None else None,
                                    "mir": format_rational(val),
                                }
            if mismatch_details:
                outcomes["FRM-03"] = FormalRuleOutcome(
                    rule_id="FRM-03",
                    obligation_id="PO-OBS",
                    status=RuleStatus.FAILED,
                    logic=q_obs.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_obs.elapsed_ms,
                    evidence={
                        "revalidated": True,
                        "disagreement": "derived_value_mismatch",
                        "counterexample_decision": x_star,
                        "observation_mismatches": mismatch_details,
                    },
                    backend_meta=_backend_meta(res_obs),
                )
            else:
                outcomes["FRM-03"] = FormalRuleOutcome(
                    rule_id="FRM-03",
                    obligation_id="PO-OBS",
                    status=RuleStatus.INCONCLUSIVE,
                    logic=q_obs.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_obs.elapsed_ms,
                    evidence={"error_code": "ENCODING_MISMATCH", "revalidated": False},
                    backend_meta=_backend_meta(res_obs),
                )
        else:
            outcomes["FRM-03"] = FormalRuleOutcome(
                rule_id="FRM-03",
                obligation_id="PO-OBS",
                status=RuleStatus.INCONCLUSIVE,
                logic=q_obs.logic,
                strategy="direct_qf",
                elapsed_ms=res_obs.elapsed_ms,
                evidence={"reason": res_obs.reason_unknown or res_obs.status},
                backend_meta=_backend_meta(res_obs),
            )

    # --- 4. FRM-04 (PO-OBJ-DET) ---
    if objective_regime != "deterministic":
        outcomes["FRM-04"] = FormalRuleOutcome(
            rule_id="FRM-04",
            obligation_id="PO-OBJ-DET",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={"reason": f"Objective regime is {objective_regime!r} (Regime 2 epigraph)"},
        )
    else:
        q_det = build_objective_determinism_query(psir, instance, decision_mapping)
        if q_det is None:
            outcomes["FRM-04"] = FormalRuleOutcome(
                rule_id="FRM-04",
                obligation_id="PO-OBJ-DET",
                status=RuleStatus.NOT_APPLICABLE,
                evidence={"reason": "No auxiliary/observation variables appear in MIR objective"},
            )
        else:
            res_det = _run_q(q_det, cfg.qf_timeout_ms)
            if res_det.status == "unsat":
                outcomes["FRM-04"] = FormalRuleOutcome(
                    rule_id="FRM-04",
                    obligation_id="PO-OBJ-DET",
                    status=RuleStatus.PASSED,
                    logic=q_det.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_det.elapsed_ms,
                    evidence={"proof": "UNSAT", "meaning": "f_M(x, y) is uniquely determined for every x in F_P cap F_M"},
                    backend_meta=_backend_meta(res_det),
                )
            elif res_det.status == "sat":
                x_star = _decode_business_decision(psir, res_det.model, q_det.primary_sym_map)
                y1 = _decode_aux_assignment(res_det.model, q_det.aux_sym_map)
                y2 = _decode_aux_assignment(res_det.model, q_det.secondary_aux_sym_map)
                p_eval = evaluate_psir_decision(psir, x_star)
                m1, _ = _eval_candidate_from_model(instance, psir, decision_mapping, x_star, y1)
                m2, _ = _eval_candidate_from_model(instance, psir, decision_mapping, x_star, y2)
                if (
                    p_eval.feasible
                    and m1 is not None and m1.feasible
                    and m2 is not None and m2.feasible
                    and m1.objective != m2.objective
                ):
                    outcomes["FRM-04"] = FormalRuleOutcome(
                        rule_id="FRM-04",
                        obligation_id="PO-OBJ-DET",
                        status=RuleStatus.FAILED,
                        logic=q_det.logic,
                        strategy="direct_qf",
                        elapsed_ms=res_det.elapsed_ms,
                        evidence={
                            "revalidated": True,
                            "disagreement": "non_deterministic_objective_on_aux",
                            "counterexample_decision": x_star,
                            "objective_y1": format_rational(m1.objective) if m1.objective is not None else None,
                            "objective_y2": format_rational(m2.objective) if m2.objective is not None else None,
                        },
                        backend_meta=_backend_meta(res_det),
                    )
                else:
                    outcomes["FRM-04"] = FormalRuleOutcome(
                        rule_id="FRM-04",
                        obligation_id="PO-OBJ-DET",
                        status=RuleStatus.INCONCLUSIVE,
                        logic=q_det.logic,
                        strategy="direct_qf",
                        elapsed_ms=res_det.elapsed_ms,
                        evidence={"error_code": "ENCODING_MISMATCH", "revalidated": False},
                        backend_meta=_backend_meta(res_det),
                    )
            else:
                outcomes["FRM-04"] = FormalRuleOutcome(
                    rule_id="FRM-04",
                    obligation_id="PO-OBJ-DET",
                    status=RuleStatus.INCONCLUSIVE,
                    logic=q_det.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_det.elapsed_ms,
                    evidence={"reason": res_det.reason_unknown or res_det.status},
                    backend_meta=_backend_meta(res_det),
                )

    # --- 5. FRM-02 (PO-COMP) ---
    q_comp = build_completeness_query(psir, instance, decision_mapping, witness_plan)
    comp_timeout = cfg.quantified_timeout_ms if q_comp.strategy == "quantified_qe" else cfg.qf_timeout_ms
    res_comp = _run_q(q_comp, comp_timeout)

    # Safe fallback if witness strategy returned SAT but another valid y exists for that x*
    if res_comp.status == "sat" and q_comp.strategy in ("triangular_witness", "declared_witness"):
        fixed_x = {coord: res_comp.model[sname] for coord, sname in q_comp.primary_sym_map.items()}
        q_exist_y = build_aux_existence_check_query(psir, instance, decision_mapping, fixed_x)
        res_exist_y = _run_q(q_exist_y, cfg.qf_timeout_ms)
        if res_exist_y.status == "sat":
            # Witness g(x*) wasn't valid, yet another y exists -> retry with quantified completeness
            q_comp = build_completeness_query(
                psir, instance, decision_mapping, witness_plan, force_quantified=True
            )
            res_comp = _run_q(q_comp, cfg.quantified_timeout_ms)

    if res_comp.status == "unsat":
        outcomes["FRM-02"] = FormalRuleOutcome(
            rule_id="FRM-02",
            obligation_id="PO-COMP",
            status=RuleStatus.PASSED,
            logic=q_comp.logic,
            strategy=q_comp.strategy,
            elapsed_ms=res_comp.elapsed_ms,
            evidence={"proof": "UNSAT", "meaning": "F_P subseteq F_M within fixed_instance scope"},
            backend_meta=_backend_meta(res_comp),
        )
    elif res_comp.status == "sat":
        x_star = _decode_business_decision(psir, res_comp.model, q_comp.primary_sym_map)
        p_eval = evaluate_psir_decision(psir, x_star)
        if not aux_coords:
            m_eval, map_viol = _eval_candidate_from_model(instance, psir, decision_mapping, x_star, {})
            mir_rejected = (m_eval is None) or (not m_eval.feasible)
            reject_info = map_viol if m_eval is None else m_eval.violations
        else:
            fixed_x = {coord: res_comp.model[sname] for coord, sname in q_comp.primary_sym_map.items()}
            q_exist_y = build_aux_existence_check_query(psir, instance, decision_mapping, fixed_x)
            res_exist_y = _run_q(q_exist_y, cfg.qf_timeout_ms)
            mir_rejected = res_exist_y.status == "unsat"
            reject_info = ["no_feasible_auxiliary_completion"] if mir_rejected else []

        if p_eval.feasible and mir_rejected:
            outcomes["FRM-02"] = FormalRuleOutcome(
                rule_id="FRM-02",
                obligation_id="PO-COMP",
                status=RuleStatus.FAILED,
                logic=q_comp.logic,
                strategy=q_comp.strategy,
                elapsed_ms=res_comp.elapsed_ms,
                evidence={
                    "revalidated": True,
                    "disagreement": "candidate_rejects_allowed",
                    "counterexample_decision": x_star,
                    "mir_violations": reject_info,
                },
                backend_meta=_backend_meta(res_comp),
            )
        else:
            outcomes["FRM-02"] = FormalRuleOutcome(
                rule_id="FRM-02",
                obligation_id="PO-COMP",
                status=RuleStatus.INCONCLUSIVE,
                logic=q_comp.logic,
                strategy=q_comp.strategy,
                elapsed_ms=res_comp.elapsed_ms,
                evidence={"error_code": "ENCODING_MISMATCH", "revalidated": False, "candidate_decision": x_star},
                backend_meta=_backend_meta(res_comp),
            )
    else:
        outcomes["FRM-02"] = FormalRuleOutcome(
            rule_id="FRM-02",
            obligation_id="PO-COMP",
            status=RuleStatus.INCONCLUSIVE,
            logic=q_comp.logic,
            strategy=q_comp.strategy,
            elapsed_ms=res_comp.elapsed_ms,
            evidence={"reason": res_comp.reason_unknown or res_comp.status},
            backend_meta=_backend_meta(res_comp),
        )

    # --- 6. FRM-05 (PO-OBJ-PREF / Epigraph Regime 2) ---
    if objective_regime == "epigraph":
        q_bound, q_attain = build_epigraph_queries(
            psir, instance, decision_mapping, objective_unit_scale=objective_unit_scale
        )
        res_bound = _run_q(q_bound, cfg.qf_timeout_ms)
        if res_bound.status == "sat":
            x_star = _decode_business_decision(psir, res_bound.model, q_bound.primary_sym_map)
            y_star = _decode_aux_assignment(res_bound.model, q_bound.aux_sym_map)
            p_eval = evaluate_psir_decision(psir, x_star)
            m_eval, _ = _eval_candidate_from_model(instance, psir, decision_mapping, x_star, y_star)
            p_sign = 1 if psir["objective"]["direction"] == "min" else -1
            m_sign = 1 if instance.objective.sense == "min" else -1
            if (
                p_eval.feasible and p_eval.objective is not None
                and m_eval is not None and m_eval.feasible and m_eval.objective is not None
                and m_sign * objective_unit_scale * m_eval.objective < p_sign * p_eval.objective
            ):
                outcomes["FRM-05"] = FormalRuleOutcome(
                    rule_id="FRM-05",
                    obligation_id="PO-OBJ-EPI-BOUND",
                    status=RuleStatus.FAILED,
                    logic=q_bound.logic,
                    strategy="epigraph_bound",
                    elapsed_ms=res_bound.elapsed_ms,
                    evidence={
                        "revalidated": True,
                        "disagreement": "epigraph_bound_violated",
                        "counterexample_decision": x_star,
                        "psir_objective": format_rational(p_eval.objective),
                        "mir_objective": format_rational(m_eval.objective),
                    },
                    backend_meta=_backend_meta(res_bound),
                )
            else:
                outcomes["FRM-05"] = FormalRuleOutcome(
                    rule_id="FRM-05",
                    obligation_id="PO-OBJ-EPI-BOUND",
                    status=RuleStatus.INCONCLUSIVE,
                    logic=q_bound.logic,
                    evidence={"error_code": "ENCODING_MISMATCH", "revalidated": False},
                    backend_meta=_backend_meta(res_bound),
                )
        elif res_bound.status != "unsat":
            outcomes["FRM-05"] = FormalRuleOutcome(
                rule_id="FRM-05",
                obligation_id="PO-OBJ-EPI-BOUND",
                status=RuleStatus.INCONCLUSIVE,
                logic=q_bound.logic,
                elapsed_ms=res_bound.elapsed_ms,
                evidence={"reason": res_bound.reason_unknown or res_bound.status},
                backend_meta=_backend_meta(res_bound),
            )
        else:
            res_attain = _run_q(q_attain, cfg.quantified_timeout_ms)
            if res_attain.status == "unsat":
                outcomes["FRM-05"] = FormalRuleOutcome(
                    rule_id="FRM-05",
                    obligation_id="PO-OBJ-EPI",
                    status=RuleStatus.PASSED,
                    logic=q_attain.logic,
                    strategy="epigraph_bound_and_attain",
                    elapsed_ms=res_bound.elapsed_ms + res_attain.elapsed_ms,
                    evidence={"proof": "UNSAT", "meaning": "Epigraph bound and attainability proved"},
                    backend_meta=_backend_meta(res_attain),
                )
            elif res_attain.status == "sat":
                x_star = _decode_business_decision(psir, res_attain.model, q_attain.primary_sym_map)
                p_eval = evaluate_psir_decision(psir, x_star)
                if p_eval.feasible:
                    outcomes["FRM-05"] = FormalRuleOutcome(
                        rule_id="FRM-05",
                        obligation_id="PO-OBJ-EPI-ATTAIN",
                        status=RuleStatus.FAILED,
                        logic=q_attain.logic,
                        strategy="epigraph_attain",
                        elapsed_ms=res_bound.elapsed_ms + res_attain.elapsed_ms,
                        evidence={
                            "revalidated": True,
                            "disagreement": "epigraph_value_unattainable",
                            "counterexample_decision": x_star,
                            "psir_objective": format_rational(p_eval.objective) if p_eval.objective is not None else None,
                        },
                        backend_meta=_backend_meta(res_attain),
                    )
                else:
                    outcomes["FRM-05"] = FormalRuleOutcome(
                        rule_id="FRM-05",
                        obligation_id="PO-OBJ-EPI-ATTAIN",
                        status=RuleStatus.INCONCLUSIVE,
                        logic=q_attain.logic,
                        evidence={"error_code": "ENCODING_MISMATCH", "revalidated": False},
                        backend_meta=_backend_meta(res_attain),
                    )
            else:
                outcomes["FRM-05"] = FormalRuleOutcome(
                    rule_id="FRM-05",
                    obligation_id="PO-OBJ-EPI-ATTAIN",
                    status=RuleStatus.INCONCLUSIVE,
                    logic=q_attain.logic,
                    elapsed_ms=res_bound.elapsed_ms + res_attain.elapsed_ms,
                    evidence={"reason": res_attain.reason_unknown or res_attain.status},
                    backend_meta=_backend_meta(res_attain),
                )
    else:
        q_pref = build_objective_preference_query(psir, instance, decision_mapping)
        res_pref = _run_q(q_pref, cfg.pref_timeout_ms)
        if res_pref.status == "unsat":
            outcomes["FRM-05"] = FormalRuleOutcome(
                rule_id="FRM-05",
                obligation_id="PO-OBJ-PREF",
                status=RuleStatus.PASSED,
                logic=q_pref.logic,
                strategy="direct_qf",
                elapsed_ms=res_pref.elapsed_ms,
                evidence={"proof": "UNSAT", "meaning": "Preference order and ties preserved on F_P cap F_M"},
                backend_meta=_backend_meta(res_pref),
            )
        elif res_pref.status == "sat":
            x1 = _decode_business_decision(psir, res_pref.model, q_pref.primary_sym_map)
            y1 = _decode_aux_assignment(res_pref.model, q_pref.aux_sym_map)
            x2 = _decode_business_decision(psir, res_pref.model, q_pref.secondary_primary_sym_map)
            y2 = _decode_aux_assignment(res_pref.model, q_pref.secondary_aux_sym_map)
            p1 = evaluate_psir_decision(psir, x1)
            p2 = evaluate_psir_decision(psir, x2)
            m1, _ = _eval_candidate_from_model(instance, psir, decision_mapping, x1, y1)
            m2, _ = _eval_candidate_from_model(instance, psir, decision_mapping, x2, y2)
            confirmed = False
            p_pref = m_pref = None
            if (
                p1.feasible and p2.feasible
                and p1.objective is not None and p2.objective is not None
                and m1 is not None and m1.feasible and m1.objective is not None
                and m2 is not None and m2.feasible and m2.objective is not None
            ):
                p_pref = compare_objective_preference(psir["objective"]["direction"], p1.objective, p2.objective)
                m_pref = compare_objective_preference(instance.objective.sense, m1.objective, m2.objective)
                confirmed = p_pref != m_pref
            if confirmed:
                outcomes["FRM-05"] = FormalRuleOutcome(
                    rule_id="FRM-05",
                    obligation_id="PO-OBJ-PREF",
                    status=RuleStatus.FAILED,
                    logic=q_pref.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_pref.elapsed_ms,
                    evidence={
                        "revalidated": True,
                        "disagreement": "preference_mismatch",
                        "left_decision": x1,
                        "right_decision": x2,
                        "psir_preference": p_pref,
                        "mir_preference": m_pref,
                        "psir_objectives": [format_rational(p1.objective), format_rational(p2.objective)],
                        "mir_objectives": [format_rational(m1.objective), format_rational(m2.objective)],
                    },
                    backend_meta=_backend_meta(res_pref),
                )
            else:
                outcomes["FRM-05"] = FormalRuleOutcome(
                    rule_id="FRM-05",
                    obligation_id="PO-OBJ-PREF",
                    status=RuleStatus.INCONCLUSIVE,
                    logic=q_pref.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_pref.elapsed_ms,
                    evidence={"error_code": "ENCODING_MISMATCH", "revalidated": False},
                    backend_meta=_backend_meta(res_pref),
                )
        else:
            outcomes["FRM-05"] = FormalRuleOutcome(
                rule_id="FRM-05",
                obligation_id="PO-OBJ-PREF",
                status=RuleStatus.INCONCLUSIVE,
                logic=q_pref.logic,
                strategy="direct_qf",
                elapsed_ms=res_pref.elapsed_ms,
                evidence={"reason": res_pref.reason_unknown or res_pref.status},
                backend_meta=_backend_meta(res_pref),
            )

    # --- 7. FRM-06 (PO-OBJ-VAL) ---
    require_val = bool(psir["objective"].get("require_reported_value", False))
    if not require_val or objective_regime == "epigraph":
        outcomes["FRM-06"] = FormalRuleOutcome(
            rule_id="FRM-06",
            obligation_id="PO-OBJ-VAL",
            status=RuleStatus.NOT_APPLICABLE,
            evidence={
                "reason": (
                    "require_reported_value is false"
                    if not require_val
                    else "Epigraph objective checked via PO-OBJ-EPI-BOUND/ATTAIN"
                )
            },
        )
    else:
        q_val = build_objective_value_query(
            psir, instance, decision_mapping, objective_unit_scale=objective_unit_scale
        )
        res_val = _run_q(q_val, cfg.qf_timeout_ms)
        if res_val.status == "unsat":
            outcomes["FRM-06"] = FormalRuleOutcome(
                rule_id="FRM-06",
                obligation_id="PO-OBJ-VAL",
                status=RuleStatus.PASSED,
                logic=q_val.logic,
                strategy="direct_qf",
                elapsed_ms=res_val.elapsed_ms,
                evidence={
                    "proof": "UNSAT",
                    "kappa": format_rational(objective_unit_scale),
                    "meaning": "Reported objective value matches PSIR on F_P cap F_M",
                },
                backend_meta=_backend_meta(res_val),
            )
        elif res_val.status == "sat":
            x_star = _decode_business_decision(psir, res_val.model, q_val.primary_sym_map)
            y_star = _decode_aux_assignment(res_val.model, q_val.aux_sym_map)
            p_eval = evaluate_psir_decision(psir, x_star)
            m_eval, _ = _eval_candidate_from_model(instance, psir, decision_mapping, x_star, y_star)
            if (
                p_eval.feasible and p_eval.objective is not None
                and m_eval is not None and m_eval.feasible and m_eval.objective is not None
                and objective_unit_scale * m_eval.objective != p_eval.objective
            ):
                outcomes["FRM-06"] = FormalRuleOutcome(
                    rule_id="FRM-06",
                    obligation_id="PO-OBJ-VAL",
                    status=RuleStatus.FAILED,
                    logic=q_val.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_val.elapsed_ms,
                    evidence={
                        "revalidated": True,
                        "disagreement": "reported_value_mismatch",
                        "counterexample_decision": x_star,
                        "psir_objective": format_rational(p_eval.objective),
                        "mir_objective": format_rational(m_eval.objective),
                        "kappa": format_rational(objective_unit_scale),
                    },
                    backend_meta=_backend_meta(res_val),
                )
            else:
                outcomes["FRM-06"] = FormalRuleOutcome(
                    rule_id="FRM-06",
                    obligation_id="PO-OBJ-VAL",
                    status=RuleStatus.INCONCLUSIVE,
                    logic=q_val.logic,
                    strategy="direct_qf",
                    elapsed_ms=res_val.elapsed_ms,
                    evidence={"error_code": "ENCODING_MISMATCH", "revalidated": False},
                    backend_meta=_backend_meta(res_val),
                )
        else:
            outcomes["FRM-06"] = FormalRuleOutcome(
                rule_id="FRM-06",
                obligation_id="PO-OBJ-VAL",
                status=RuleStatus.INCONCLUSIVE,
                logic=q_val.logic,
                strategy="direct_qf",
                elapsed_ms=res_val.elapsed_ms,
                evidence={"reason": res_val.reason_unknown or res_val.status},
                backend_meta=_backend_meta(res_val),
            )

    # --- 8. FRM-07 (DIAG-TWO-POINTS + Vacuity summary) ---
    q_two = build_diag_two_points_query(psir, instance, decision_mapping)
    res_two = _run_q(q_two, cfg.diag_timeout_ms)
    preference_vacuous: bool | None = None
    if res_two.status == "sat":
        preference_vacuous = False
    elif res_two.status == "unsat":
        preference_vacuous = True

    if feasible_region_empty is None or preference_vacuous is None:
        vac_status = RuleStatus.INCONCLUSIVE
    else:
        vac_status = RuleStatus.PASSED

    outcomes["FRM-07"] = FormalRuleOutcome(
        rule_id="FRM-07",
        obligation_id="DIAG-VAC",
        status=vac_status,
        logic=q_two.logic,
        strategy="direct_qf",
        elapsed_ms=res_nonempty.elapsed_ms + res_two.elapsed_ms,
        evidence={
            "feasible_region_empty": feasible_region_empty,
            "preference_vacuous": preference_vacuous,
            "nonempty_raw": res_nonempty.status,
            "two_points_raw": res_two.status,
        },
        backend_meta=_backend_meta(res_two),
    )

    return FormalSuiteResult(
        outcomes=outcomes,
        feasible_region_empty=feasible_region_empty,
        preference_vacuous=preference_vacuous,
    )
