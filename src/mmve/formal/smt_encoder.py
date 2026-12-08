"""Canonical SMT-LIB 2.6/2.7 encoder for MIR 0.1.0 and PSIR 0.1.0 contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from itertools import product
from typing import Any, Callable, Mapping

from mmve.formal.witness import WitnessPlan
from mmve.mir.analyzer import AffineExpr, CanonicalInstance, VarCoord
from mmve.psir.loader import resolve_json_pointer
from mmve.types import parse_rational


BusinessCoord = tuple[str, tuple[str, ...]]


def smt_rational(val: Fraction) -> str:
    """Format an exact rational as a portable SMT-LIB 2.x Real term."""
    if val == 0:
        return "0.0"
    neg = val < 0
    aval = -val if neg else val
    core = f"{aval.numerator}.0" if aval.denominator == 1 else f"(/ {aval.numerator}.0 {aval.denominator}.0)"
    return f"(- {core})" if neg else core


def smt_and(terms: list[str]) -> str:
    cleaned = [t for t in terms if t and t != "true"]
    if not cleaned:
        return "true"
    if len(cleaned) == 1:
        return cleaned[0]
    return "(and " + " ".join(cleaned) + ")"


def smt_or(terms: list[str]) -> str:
    cleaned = [t for t in terms if t and t != "false"]
    if not cleaned:
        return "false"
    if len(cleaned) == 1:
        return cleaned[0]
    return "(or " + " ".join(cleaned) + ")"


def smt_add(terms: list[str]) -> str:
    cleaned = [t for t in terms if t and t != "0.0"]
    if not cleaned:
        return "0.0"
    if len(cleaned) == 1:
        return cleaned[0]
    return "(+ " + " ".join(cleaned) + ")"


def smt_mul_const(coeff: Fraction, term: str) -> str:
    if coeff == 0:
        return "0.0"
    if coeff == 1:
        return term
    if coeff == -1:
        return f"(- {term})"
    return f"(* {smt_rational(coeff)} {term})"


def smt_sym_name(prefix: str, item_id: str, key: tuple[str, ...]) -> str:
    """Deterministic, collision-free SMT-LIB identifier for a coordinate."""
    suffix = "__".join(key) if key else "scalar"
    return f"{prefix}__{item_id}__{suffix}"


def smt_affine_expr(expr: AffineExpr, coord_terms: Mapping[VarCoord, str]) -> str:
    """Encode an AffineExpr into an SMT-LIB Real term using coord_terms."""
    parts: list[str] = []
    if expr.constant != 0:
        parts.append(smt_rational(expr.constant))
    for coord, coeff in expr.coeffs:
        parts.append(smt_mul_const(coeff, coord_terms[coord]))
    return smt_add(parts)


@dataclass(frozen=True)
class EncodedPSIR:
    """SMT-LIB encoding of PSIR feasibility, objective, and derived observations."""

    decision_symbols: dict[BusinessCoord, str]
    feasibility_formula: str
    objective_term: str
    observation_terms: dict[BusinessCoord, str] = field(default_factory=dict)
    uses_int_theory: bool = False


PSIREncoderFn = Callable[[dict[str, Any], str], EncodedPSIR]


def _encode_psir_production(psir: dict[str, Any], prefix: str) -> EncodedPSIR:
    data = psir["data"]
    products = data["products"]
    resources = data["resources"]
    syms: dict[BusinessCoord, str] = {
        ("quantity_kg", (p,)): smt_sym_name(f"{prefix}x", "quantity_kg", (p,))
        for p in products
    }
    clauses: list[str] = []
    for p in products:
        v = syms[("quantity_kg", (p,))]
        clauses.append(f"(>= {v} 0.0)")
        clauses.append(f"(<= {v} {smt_rational(parse_rational(data['max_output_kg'][p]))})")
    for r in resources:
        usage_terms = [
            smt_mul_const(parse_rational(data["hours_per_kg"][p][r]), syms[("quantity_kg", (p,))])
            for p in products
        ]
        clauses.append(f"(<= {smt_add(usage_terms)} {smt_rational(parse_rational(data['capacity_hours'][r]))})")

    obj_terms = [
        smt_mul_const(parse_rational(data["margin_idr_per_kg"][p]), syms[("quantity_kg", (p,))])
        for p in products
    ]
    return EncodedPSIR(
        decision_symbols=syms,
        feasibility_formula=smt_and(clauses),
        objective_term=smt_add(obj_terms),
        observation_terms={},
        uses_int_theory=False,
    )


def _encode_psir_shift_assignment(psir: dict[str, Any], prefix: str) -> EncodedPSIR:
    data = psir["data"]
    workers = data["workers"]
    shifts = data["shifts"]
    avail = {w: set(data["available_shifts"][w]) for w in workers}

    syms: dict[BusinessCoord, str] = {
        ("assignment_share", (w, s)): smt_sym_name(f"{prefix}x", "assignment_share", (w, s))
        for w, s in product(workers, shifts)
    }
    clauses: list[str] = []
    for w, s in product(workers, shifts):
        v = syms[("assignment_share", (w, s))]
        clauses.append(f"(or (= {v} 0.0) (= {v} 1.0))")
        if s not in avail[w]:
            clauses.append(f"(= {v} 0.0)")
    for s in shifts:
        clauses.append(f"(= {smt_add([syms[('assignment_share', (w, s))] for w in workers])} 1.0)")
    for w in workers:
        clauses.append(f"(<= {smt_add([syms[('assignment_share', (w, s))] for s in shifts])} 1.0)")

    obj_terms = [
        smt_mul_const(parse_rational(data["fee_idr"][w][s]), syms[("assignment_share", (w, s))])
        for w in workers
        for s in data["available_shifts"][w]
    ]
    return EncodedPSIR(
        decision_symbols=syms,
        feasibility_formula=smt_and(clauses),
        objective_term=smt_add(obj_terms),
        observation_terms={},
        uses_int_theory=False,
    )


def _encode_psir_inventory(psir: dict[str, Any], prefix: str) -> EncodedPSIR:
    data = psir["data"]
    periods = data["periods"]
    syms: dict[BusinessCoord, str] = {}
    for t in periods:
        syms[("order_kg", (t,))] = smt_sym_name(f"{prefix}x", "order_kg", (t,))
        syms[("slot_open", (t,))] = smt_sym_name(f"{prefix}x", "slot_open", (t,))

    clauses: list[str] = []
    obs_terms: dict[BusinessCoord, str] = {}
    obj_terms: list[str] = []

    stock_expr = smt_rational(parse_rational(data["initial_stock_kg"]))
    for t in periods:
        q = syms[("order_kg", (t,))]
        y = syms[("slot_open", (t,))]
        d = parse_rational(data["demand_kg"][t])
        cap = parse_rational(data["capacity_kg"][t])

        clauses.append(f"(>= {q} 0.0)")
        clauses.append(f"(or (= {y} 0.0) (= {y} 1.0))")
        clauses.append(f"(=> (= {y} 0.0) (= {q} 0.0))")
        clauses.append(f"(<= {q} {smt_rational(cap)})")

        stock_expr = smt_add([stock_expr, q, smt_rational(-d)])
        clauses.append(f"(>= {stock_expr} 0.0)")
        obs_terms[("stock_end_kg", (t,))] = stock_expr

        obj_terms.append(smt_mul_const(parse_rational(data["setup_idr"][t]), y))
        obj_terms.append(smt_mul_const(parse_rational(data["purchase_idr_per_kg"][t]), q))
        obj_terms.append(smt_mul_const(parse_rational(data["holding_idr_per_kg"][t]), stock_expr))

    return EncodedPSIR(
        decision_symbols=syms,
        feasibility_formula=smt_and(clauses),
        objective_term=smt_add(obj_terms),
        observation_terms=obs_terms,
        uses_int_theory=False,
    )


from mmve.psir.declarative import encode_declarative_psir_smt


PSIR_SMT_ENCODERS: dict[str, PSIREncoderFn] = {
    "production": _encode_psir_production,
    "shift_assignment": _encode_psir_shift_assignment,
    "inventory": _encode_psir_inventory,
    "declarative": encode_declarative_psir_smt,
}


def register_psir_smt_encoder(contract: str, fn: PSIREncoderFn) -> None:
    """Register an SMT-LIB encoder for a PSIR domain contract."""
    PSIR_SMT_ENCODERS[contract] = fn


@dataclass(frozen=True)
class EncodedMIR:
    """Lifted candidate predicate M_hat(x, y) and objective term f_M(x, y)."""

    coord_terms: dict[VarCoord, str]
    aux_symbols: dict[VarCoord, str]
    feasibility_formula: str
    objective_term: str
    uses_int_theory: bool


def _collect_psir_field_keys(psir: dict[str, Any], field_id: str) -> list[tuple[str, ...]]:
    fdef = next(f for f in psir["decision_space"] if f["id"] == field_id)
    axis_lists: list[list[str]] = []
    for ax_ptr in fdef.get("axes", []):
        _, ax_val = resolve_json_pointer(psir, ax_ptr)
        axis_lists.append(list(ax_val))
    return [tuple(c) for c in product(*axis_lists)] if axis_lists else [()]


def encode_lifted_mir(
    instance: CanonicalInstance,
    psir: dict[str, Any],
    decision_mapping: list[dict[str, Any]],
    psir_syms: Mapping[BusinessCoord, str],
    *,
    aux_prefix: str = "y",
    aux_override_terms: Mapping[VarCoord, str] | None = None,
) -> EncodedMIR:
    """Build the lifted MIR feasibility formula M_hat(x, y) and objective f_M(x, y)."""
    from mmve.mir.mapping import collect_all_affine_maps

    coord_terms: dict[VarCoord, str] = {}
    aux_symbols: dict[VarCoord, str] = {}
    clauses: list[str] = []
    uses_int = False

    for entry in decision_mapping:
        mode = entry["mode"]
        if mode == "affine":
            continue
        var_id = entry["variable"]
        var_coords = sorted(c for c in instance.variables if c[0] == var_id)
        support_keys = {c[1] for c in var_coords}

        if mode in ("direct", "zero_outside_support"):
            field_id = entry["field"]
            for coord in var_coords:
                coord_terms[coord] = psir_syms[(field_id, coord[1])]
            if mode == "zero_outside_support":
                for bkey in _collect_psir_field_keys(psir, field_id):
                    if bkey not in support_keys:
                        clauses.append(f"(= {psir_syms[(field_id, bkey)]} 0.0)")
        elif mode in ("derived_observation", "auxiliary"):
            for coord in var_coords:
                if aux_override_terms and coord in aux_override_terms:
                    coord_terms[coord] = aux_override_terms[coord]
                else:
                    sname = smt_sym_name(aux_prefix, coord[0], coord[1])
                    coord_terms[coord] = sname
                    aux_symbols[coord] = sname

    # Any remaining MIR coordinates (e.g. referenced via mode='affine') become internal SMT symbols
    for coord in sorted(instance.variables.keys()):
        if coord not in coord_terms:
            if aux_override_terms and coord in aux_override_terms:
                coord_terms[coord] = aux_override_terms[coord]
            else:
                sname = smt_sym_name(aux_prefix, coord[0], coord[1])
                coord_terms[coord] = sname
                aux_symbols[coord] = sname

    # Emit exact affine linking equalities: x[field, key] == offset + sum(coeff * v[coord])
    for cmap in collect_all_affine_maps(decision_mapping, psir, instance):
        rhs_terms: list[str] = []
        if cmap.offset != 0:
            rhs_terms.append(smt_rational(cmap.offset))
        for coord, coeff in cmap.terms:
            rhs_terms.append(smt_mul_const(coeff, coord_terms[coord]))
        rhs = smt_add(rhs_terms) if rhs_terms else "0.0"
        clauses.append(f"(= {psir_syms[(cmap.field_id, cmap.key)]} {rhs})")

    # Domain & bound clauses for every MIR coordinate
    for coord, var in sorted(instance.variables.items()):
        vterm = coord_terms[coord]
        if var.domain == "binary":
            clauses.append(f"(or (= {vterm} 0.0) (= {vterm} 1.0))")
        elif var.domain == "integer":
            clauses.append(f"(is_int {vterm})")
            uses_int = True
        if var.lower is not None:
            clauses.append(f"(>= {vterm} {smt_rational(var.lower)})")
        if var.upper is not None:
            clauses.append(f"(<= {vterm} {smt_rational(var.upper)})")

    # Canonical affine constraints
    for con in instance.constraints:
        lhs = smt_affine_expr(con.expr, coord_terms)
        op = "<=" if con.relation == "le" else ("=" if con.relation == "eq" else ">=")
        clauses.append(f"({op} {lhs} 0.0)")

    obj_term = smt_affine_expr(instance.objective.expr, coord_terms)
    return EncodedMIR(
        coord_terms=coord_terms,
        aux_symbols=aux_symbols,
        feasibility_formula=smt_and(clauses),
        objective_term=obj_term,
        uses_int_theory=uses_int,
    )


def select_logic(*, uses_int: bool, quantified: bool) -> str:
    """Choose the minimal SMT-LIB 2.x logic required for a formula."""
    base = "LIRA" if uses_int else "LRA"
    return base if quantified else f"QF_{base}"


@dataclass(frozen=True)
class SMTQuery:
    """Self-contained SMT-LIB 2.x query ready for any SMTBackend."""

    obligation_id: str
    logic: str
    smt2_body: str
    symbols: list[tuple[str, str]]
    primary_sym_map: dict[BusinessCoord, str]
    aux_sym_map: dict[VarCoord, str] = field(default_factory=dict)
    secondary_primary_sym_map: dict[BusinessCoord, str] = field(default_factory=dict)
    secondary_aux_sym_map: dict[VarCoord, str] = field(default_factory=dict)
    strategy: str = "direct_qf"


def _build_declarations(symbols: list[tuple[str, str]]) -> str:
    return "\n".join(f"(declare-const {name} {sort})" for name, sort in symbols)


def _signed_score(sense: str, term: str) -> str:
    return term if sense == "min" else f"(- {term})"


def build_diag_nonempty_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
) -> SMTQuery:
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y")
    symbols = [(s, "Real") for s in sorted(set(enc_p.decision_symbols.values()) | set(enc_m.aux_symbols.values()))]
    body = _build_declarations(symbols) + f"\n(assert {enc_p.feasibility_formula})\n(assert {enc_m.feasibility_formula})"
    logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False)
    return SMTQuery(
        obligation_id="DIAG-NONEMPTY",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p.decision_symbols,
        aux_sym_map=enc_m.aux_symbols,
    )


def build_diag_two_points_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
) -> SMTQuery:
    enc_p1 = PSIR_SMT_ENCODERS[psir["contract"]](psir, "a_")
    enc_m1 = encode_lifted_mir(instance, psir, decision_mapping, enc_p1.decision_symbols, aux_prefix="a_y")
    enc_p2 = PSIR_SMT_ENCODERS[psir["contract"]](psir, "b_")
    enc_m2 = encode_lifted_mir(instance, psir, decision_mapping, enc_p2.decision_symbols, aux_prefix="b_y")

    diff_terms = [
        f"(not (= {enc_p1.decision_symbols[k]} {enc_p2.decision_symbols[k]}))"
        for k in sorted(enc_p1.decision_symbols)
    ]
    all_syms = sorted(
        set(enc_p1.decision_symbols.values())
        | set(enc_m1.aux_symbols.values())
        | set(enc_p2.decision_symbols.values())
        | set(enc_m2.aux_symbols.values())
    )
    symbols = [(s, "Real") for s in all_syms]
    body = (
        _build_declarations(symbols)
        + f"\n(assert {enc_p1.feasibility_formula})"
        + f"\n(assert {enc_m1.feasibility_formula})"
        + f"\n(assert {enc_p2.feasibility_formula})"
        + f"\n(assert {enc_m2.feasibility_formula})"
        + f"\n(assert {smt_or(diff_terms)})"
    )
    logic = select_logic(
        uses_int=(enc_p1.uses_int_theory or enc_m1.uses_int_theory),
        quantified=False,
    )
    return SMTQuery(
        obligation_id="DIAG-TWO-POINTS",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p1.decision_symbols,
        aux_sym_map=enc_m1.aux_symbols,
        secondary_primary_sym_map=enc_p2.decision_symbols,
        secondary_aux_sym_map=enc_m2.aux_symbols,
    )


def build_soundness_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
) -> SMTQuery:
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y")
    symbols = [(s, "Real") for s in sorted(set(enc_p.decision_symbols.values()) | set(enc_m.aux_symbols.values()))]
    body = (
        _build_declarations(symbols)
        + f"\n(assert {enc_m.feasibility_formula})"
        + f"\n(assert (not {enc_p.feasibility_formula}))"
    )
    logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False)
    return SMTQuery(
        obligation_id="PO-SOUND",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p.decision_symbols,
        aux_sym_map=enc_m.aux_symbols,
    )


def build_completeness_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    witness_plan: WitnessPlan,
    *,
    force_quantified: bool = False,
) -> SMTQuery:
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    symbols = [(s, "Real") for s in sorted(enc_p.decision_symbols.values())]

    # Map primary MIR coords -> PSIR symbol terms (needed for witness substitution)
    primary_coord_terms: dict[VarCoord, str] = {}
    for entry in decision_mapping:
        if entry["mode"] in ("direct", "zero_outside_support"):
            var_id, field_id = entry["variable"], entry["field"]
            for coord in instance.variables:
                if coord[0] == var_id:
                    primary_coord_terms[coord] = enc_p.decision_symbols[(field_id, coord[1])]

    strategy = "quantified_qe" if force_quantified else witness_plan.strategy

    if strategy == "direct_qf":
        enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y")
        body = (
            _build_declarations(symbols)
            + f"\n(assert {enc_p.feasibility_formula})"
            + f"\n(assert (not {enc_m.feasibility_formula}))"
        )
        logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False)
        return SMTQuery(
            obligation_id="PO-COMP",
            logic=logic,
            smt2_body=body,
            symbols=symbols,
            primary_sym_map=enc_p.decision_symbols,
            strategy="direct_qf",
        )

    if strategy in ("triangular_witness", "declared_witness"):
        aux_terms = {
            coord: smt_affine_expr(expr, primary_coord_terms)
            for coord, expr in witness_plan.witness_exprs.items()
        }
        enc_m = encode_lifted_mir(
            instance,
            psir,
            decision_mapping,
            enc_p.decision_symbols,
            aux_override_terms=aux_terms,
        )
        body = (
            _build_declarations(symbols)
            + f"\n(assert {enc_p.feasibility_formula})"
            + f"\n(assert (not {enc_m.feasibility_formula}))"
        )
        logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False)
        return SMTQuery(
            obligation_id="PO-COMP",
            logic=logic,
            smt2_body=body,
            symbols=symbols,
            primary_sym_map=enc_p.decision_symbols,
            strategy=strategy,
        )

    if strategy == "finite_expansion":
        aux_coords = list(witness_plan.aux_coords)
        domain_lists = [witness_plan.finite_domains[c] for c in aux_coords]
        negated_branches: list[str] = []
        uses_int = enc_p.uses_int_theory
        for combo in product(*domain_lists):
            override = {coord: smt_rational(val) for coord, val in zip(aux_coords, combo)}
            enc_m = encode_lifted_mir(
                instance,
                psir,
                decision_mapping,
                enc_p.decision_symbols,
                aux_override_terms=override,
            )
            uses_int = uses_int or enc_m.uses_int_theory
            negated_branches.append(f"(not {enc_m.feasibility_formula})")
        body = (
            _build_declarations(symbols)
            + f"\n(assert {enc_p.feasibility_formula})"
            + f"\n(assert {smt_and(negated_branches)})"
        )
        logic = select_logic(uses_int=uses_int, quantified=False)
        return SMTQuery(
            obligation_id="PO-COMP",
            logic=logic,
            smt2_body=body,
            symbols=symbols,
            primary_sym_map=enc_p.decision_symbols,
            strategy="finite_expansion",
        )

    # Quantified fallback: exists x: P(x) and forall y: not M_hat(x, y)
    enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="qy")
    binders = " ".join(f"({sname} Real)" for _, sname in sorted(enc_m.aux_symbols.items()))
    forall_clause = f"(forall ({binders}) (not {enc_m.feasibility_formula}))"
    body = (
        _build_declarations(symbols)
        + f"\n(assert {enc_p.feasibility_formula})"
        + f"\n(assert {forall_clause})"
    )
    logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=True)
    return SMTQuery(
        obligation_id="PO-COMP",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p.decision_symbols,
        strategy="quantified_qe",
    )


def build_aux_existence_check_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    fixed_x: Mapping[BusinessCoord, Fraction],
) -> SMTQuery:
    """Check exists y: M_hat(fixed_x, y) to confirm a candidate PO-COMP witness x*."""
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y")
    symbols = [(s, "Real") for s in sorted(set(enc_p.decision_symbols.values()) | set(enc_m.aux_symbols.values()))]
    fix_clauses = [
        f"(= {enc_p.decision_symbols[coord]} {smt_rational(val)})"
        for coord, val in sorted(fixed_x.items())
    ]
    body = (
        _build_declarations(symbols)
        + f"\n(assert {smt_and(fix_clauses)})"
        + f"\n(assert {enc_m.feasibility_formula})"
    )
    logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False)
    return SMTQuery(
        obligation_id="PO-COMP-EXIST-Y",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p.decision_symbols,
        aux_sym_map=enc_m.aux_symbols,
    )


def build_observation_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
) -> SMTQuery | None:
    obs_entries = [e for e in decision_mapping if e["mode"] == "derived_observation"]
    if not obs_entries:
        return None
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y")
    disagreements: list[str] = []
    for entry in obs_entries:
        field_id, var_id = entry["field"], entry["variable"]
        for coord, sym in sorted(enc_m.aux_symbols.items()):
            if coord[0] == var_id:
                ref_term = enc_p.observation_terms[(field_id, coord[1])]
                disagreements.append(f"(not (= {sym} {ref_term}))")
    symbols = [(s, "Real") for s in sorted(set(enc_p.decision_symbols.values()) | set(enc_m.aux_symbols.values()))]
    body = (
        _build_declarations(symbols)
        + f"\n(assert {enc_p.feasibility_formula})"
        + f"\n(assert {enc_m.feasibility_formula})"
        + f"\n(assert {smt_or(disagreements)})"
    )
    logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False)
    return SMTQuery(
        obligation_id="PO-OBS",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p.decision_symbols,
        aux_sym_map=enc_m.aux_symbols,
    )


def build_objective_determinism_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
) -> SMTQuery | None:
    primary_var_ids = {
        e["variable"] for e in decision_mapping if e["mode"] in ("direct", "zero_outside_support")
    }
    aux_var_ids = set(instance.variable_decls.keys()) - primary_var_ids
    if not any(coord[0] in aux_var_ids for coord, _ in instance.objective.expr.coeffs):
        return None
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    enc_m1 = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y1")
    enc_m2 = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y2")
    all_syms = sorted(
        set(enc_p.decision_symbols.values())
        | set(enc_m1.aux_symbols.values())
        | set(enc_m2.aux_symbols.values())
    )
    symbols = [(s, "Real") for s in all_syms]
    body = (
        _build_declarations(symbols)
        + f"\n(assert {enc_p.feasibility_formula})"
        + f"\n(assert {enc_m1.feasibility_formula})"
        + f"\n(assert {enc_m2.feasibility_formula})"
        + f"\n(assert (not (= {enc_m1.objective_term} {enc_m2.objective_term})))"
    )
    logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m1.uses_int_theory), quantified=False)
    return SMTQuery(
        obligation_id="PO-OBJ-DET",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p.decision_symbols,
        aux_sym_map=enc_m1.aux_symbols,
        secondary_aux_sym_map=enc_m2.aux_symbols,
    )


def build_objective_preference_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
) -> SMTQuery:
    enc_p1 = PSIR_SMT_ENCODERS[psir["contract"]](psir, "a_")
    enc_m1 = encode_lifted_mir(instance, psir, decision_mapping, enc_p1.decision_symbols, aux_prefix="a_y")
    enc_p2 = PSIR_SMT_ENCODERS[psir["contract"]](psir, "b_")
    enc_m2 = encode_lifted_mir(instance, psir, decision_mapping, enc_p2.decision_symbols, aux_prefix="b_y")

    p_dir = psir["objective"]["direction"]
    m_dir = instance.objective.sense
    fp1 = _signed_score(p_dir, enc_p1.objective_term)
    fp2 = _signed_score(p_dir, enc_p2.objective_term)
    fm1 = _signed_score(m_dir, enc_m1.objective_term)
    fm2 = _signed_score(m_dir, enc_m2.objective_term)

    mismatch = smt_or([
        f"(and (< {fp1} {fp2}) (>= {fm1} {fm2}))",
        f"(and (= {fp1} {fp2}) (not (= {fm1} {fm2})))",
    ])
    all_syms = sorted(
        set(enc_p1.decision_symbols.values())
        | set(enc_m1.aux_symbols.values())
        | set(enc_p2.decision_symbols.values())
        | set(enc_m2.aux_symbols.values())
    )
    symbols = [(s, "Real") for s in all_syms]
    body = (
        _build_declarations(symbols)
        + f"\n(assert {enc_p1.feasibility_formula})"
        + f"\n(assert {enc_m1.feasibility_formula})"
        + f"\n(assert {enc_p2.feasibility_formula})"
        + f"\n(assert {enc_m2.feasibility_formula})"
        + f"\n(assert {mismatch})"
    )
    logic = select_logic(uses_int=(enc_p1.uses_int_theory or enc_m1.uses_int_theory), quantified=False)
    return SMTQuery(
        obligation_id="PO-OBJ-PREF",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p1.decision_symbols,
        aux_sym_map=enc_m1.aux_symbols,
        secondary_primary_sym_map=enc_p2.decision_symbols,
        secondary_aux_sym_map=enc_m2.aux_symbols,
    )


def build_objective_value_query(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    *,
    objective_unit_scale: Fraction = Fraction(1),
) -> SMTQuery:
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y")
    scaled_m = smt_mul_const(objective_unit_scale, enc_m.objective_term)
    symbols = [(s, "Real") for s in sorted(set(enc_p.decision_symbols.values()) | set(enc_m.aux_symbols.values()))]
    body = (
        _build_declarations(symbols)
        + f"\n(assert {enc_p.feasibility_formula})"
        + f"\n(assert {enc_m.feasibility_formula})"
        + f"\n(assert (not (= {scaled_m} {enc_p.objective_term})))"
    )
    logic = select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False)
    return SMTQuery(
        obligation_id="PO-OBJ-VAL",
        logic=logic,
        smt2_body=body,
        symbols=symbols,
        primary_sym_map=enc_p.decision_symbols,
        aux_sym_map=enc_m.aux_symbols,
    )


def build_epigraph_queries(
    psir: dict[str, Any],
    instance: CanonicalInstance,
    decision_mapping: list[dict[str, Any]],
    *,
    objective_unit_scale: Fraction = Fraction(1),
) -> tuple[SMTQuery, SMTQuery]:
    """Build Regime 2 (epigraph) obligations: PO-OBJ-EPI-BOUND and PO-OBJ-EPI-ATTAIN."""
    enc_p = PSIR_SMT_ENCODERS[psir["contract"]](psir, "")
    p_dir = psir["objective"]["direction"]
    m_dir = instance.objective.sense

    # 1. PO-OBJ-EPI-BOUND: exists x, y: P(x) and M(x, y) and kappa * f_M_tilde(x, y) < f_P_tilde(x)
    enc_m = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="y")
    fp = _signed_score(p_dir, enc_p.objective_term)
    fm = _signed_score(m_dir, smt_mul_const(objective_unit_scale, enc_m.objective_term))
    bound_syms = [(s, "Real") for s in sorted(set(enc_p.decision_symbols.values()) | set(enc_m.aux_symbols.values()))]
    bound_body = (
        _build_declarations(bound_syms)
        + f"\n(assert {enc_p.feasibility_formula})"
        + f"\n(assert {enc_m.feasibility_formula})"
        + f"\n(assert (< {fm} {fp}))"
    )
    bound_q = SMTQuery(
        obligation_id="PO-OBJ-EPI-BOUND",
        logic=select_logic(uses_int=(enc_p.uses_int_theory or enc_m.uses_int_theory), quantified=False),
        smt2_body=bound_body,
        symbols=bound_syms,
        primary_sym_map=enc_p.decision_symbols,
        aux_sym_map=enc_m.aux_symbols,
    )

    # 2. PO-OBJ-EPI-ATTAIN: exists x: P(x) and forall y: M(x, y) => kappa * f_M_tilde(x, y) > f_P_tilde(x)
    enc_mq = encode_lifted_mir(instance, psir, decision_mapping, enc_p.decision_symbols, aux_prefix="qy")
    fmq = _signed_score(m_dir, smt_mul_const(objective_unit_scale, enc_mq.objective_term))
    attain_syms = [(s, "Real") for s in sorted(enc_p.decision_symbols.values())]
    binders = " ".join(f"({sname} Real)" for _, sname in sorted(enc_mq.aux_symbols.items()))
    forall_clause = f"(forall ({binders}) (=> {enc_mq.feasibility_formula} (> {fmq} {fp})))"
    attain_body = (
        _build_declarations(attain_syms)
        + f"\n(assert {enc_p.feasibility_formula})"
        + f"\n(assert {forall_clause})"
    )
    attain_q = SMTQuery(
        obligation_id="PO-OBJ-EPI-ATTAIN",
        logic=select_logic(uses_int=(enc_p.uses_int_theory or enc_mq.uses_int_theory), quantified=True),
        smt2_body=attain_body,
        symbols=attain_syms,
        primary_sym_map=enc_p.decision_symbols,
        strategy="quantified_qe",
    )
    return bound_q, attain_q
