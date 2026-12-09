"""Direct deterministic compiler from declarative PSIR 0.1.0 to MIR 0.1.0 + decision_mapping.

Eliminates redundant second LLM calls for standard linear LP/IP/MILP declarative PSIRs
while preserving 100% independent verification soundness: every compiled MIR is still
verified by the full 8-stage MMVE (Z3 formal soundness, completeness, objective
equivalence) and solved by HiGHS + Independent Solution Verifier.

When a declarative PSIR uses non-elementary logical constructs (implies, or, abs, strict
inequalities, etc.) that require auxiliary Big-M / epigraph reformulation, this compiler
raises DirectMIRCompileUnsupported so the caller cleanly falls back to the LLM generator.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import itertools
import re
from typing import Any, Mapping

from mmve.psir.declarative import (
    DeclarativePSIRError,
    _iter_bindings,
    _lookup_data_value,
    _resolve_key_list,
    _resolve_pointer,
)
from mmve.types import format_rational, parse_rational

_MIR_IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class DirectMIRCompileUnsupported(ValueError):
    """Raised when a PSIR requires reformulation beyond direct linear MIR compilation."""


@dataclass
class LinearForm:
    """Exact rational affine form: const + sum(coeff * decision[field, keys])."""

    const: Fraction
    terms: dict[tuple[str, tuple[str, ...]], Fraction]

    @staticmethod
    def zero() -> "LinearForm":
        return LinearForm(const=Fraction(0), terms={})

    @staticmethod
    def constant(val: Fraction) -> "LinearForm":
        return LinearForm(const=val, terms={})

    @staticmethod
    def var(field_id: str, keys: tuple[str, ...]) -> "LinearForm":
        return LinearForm(const=Fraction(0), terms={(field_id, keys): Fraction(1)})

    def add(self, other: "LinearForm") -> "LinearForm":
        merged = dict(self.terms)
        for k, v in other.terms.items():
            nv = merged.get(k, Fraction(0)) + v
            if nv == 0:
                merged.pop(k, None)
            else:
                merged[k] = nv
        return LinearForm(const=self.const + other.const, terms=merged)

    def scale(self, factor: Fraction) -> "LinearForm":
        if factor == 0:
            return LinearForm.zero()
        return LinearForm(
            const=self.const * factor,
            terms={k: v * factor for k, v in self.terms.items() if v * factor != 0},
        )

    def neg(self) -> "LinearForm":
        return self.scale(Fraction(-1))

    def sub(self, other: "LinearForm") -> "LinearForm":
        return self.add(other.neg())


def _sanitize_mir_ident(raw: str, prefix: str = "id") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", raw.strip())
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"{prefix}_{cleaned}" if cleaned else prefix
    return cleaned


def _eval_linear_expr(
    psir: dict[str, Any],
    node: Any,
    env: Mapping[str, str],
    obs_forms: Mapping[tuple[str, tuple[str, ...]], LinearForm],
    prev_form: LinearForm | None = None,
) -> LinearForm:
    if not isinstance(node, dict) or "op" not in node:
        raise DirectMIRCompileUnsupported(f"Invalid expression node: {node!r}")
    op = node["op"]

    if op == "const":
        return LinearForm.constant(parse_rational(node.get("value")))

    if op == "data":
        keys = _resolve_key_list(node.get("keys", []), env)
        raw = _lookup_data_value(psir, node["pointer"], keys)
        return LinearForm.constant(parse_rational(raw))

    if op == "decision":
        fid = str(node["field"])
        keys = _resolve_key_list(node.get("keys", []), env)
        return LinearForm.var(fid, keys)

    if op == "obs":
        oid = str(node["id"])
        keys = _resolve_key_list(node.get("keys", []), env)
        if (oid, keys) not in obs_forms:
            raise DirectMIRCompileUnsupported(f"Observation ({oid}, {keys}) not resolved")
        return obs_forms[(oid, keys)]

    if op == "prev_obs":
        if prev_form is None:
            raise DirectMIRCompileUnsupported("'prev_obs' outside observation recurrence")
        return prev_form

    if op == "neg":
        return _eval_linear_expr(psir, node["arg"], env, obs_forms, prev_form).neg()

    if op == "add":
        acc = LinearForm.zero()
        for arg in node.get("args", []):
            acc = acc.add(_eval_linear_expr(psir, arg, env, obs_forms, prev_form))
        return acc

    if op == "sub":
        lf = _eval_linear_expr(psir, node["left"], env, obs_forms, prev_form)
        rf = _eval_linear_expr(psir, node["right"], env, obs_forms, prev_form)
        return lf.sub(rf)

    if op == "mul":
        lf = _eval_linear_expr(psir, node["left"], env, obs_forms, prev_form)
        rf = _eval_linear_expr(psir, node["right"], env, obs_forms, prev_form)
        if not lf.terms:
            return rf.scale(lf.const)
        if not rf.terms:
            return lf.scale(rf.const)
        raise DirectMIRCompileUnsupported("Nonlinear decision*decision product")

    if op == "div":
        lf = _eval_linear_expr(psir, node["left"], env, obs_forms, prev_form)
        rf = _eval_linear_expr(psir, node["right"], env, obs_forms, prev_form)
        if rf.terms or rf.const == 0:
            raise DirectMIRCompileUnsupported("Nonlinear or zero division")
        return lf.scale(Fraction(1) / rf.const)

    if op == "sum":
        bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
        acc = LinearForm.zero()
        for b in bindings:
            acc = acc.add(_eval_linear_expr(psir, node["body"], b, obs_forms, prev_form))
        return acc

    raise DirectMIRCompileUnsupported(f"Unsupported direct-compile expression op: {op!r}")


def expand_declarative_psir_linear(
    psir: dict[str, Any],
    domain_preds_out: dict[tuple[str, tuple[str, ...]], set[str]] | None = None,
) -> tuple[
    dict[tuple[str, tuple[str, ...]], LinearForm],
    list[tuple[str, str, str, LinearForm, LinearForm]],
    LinearForm,
]:
    """Expand a declarative PSIR into exact linear forms for observations, constraints, and objective.

    Returns `(obs_forms, linear_constraints, objective_form)` where each constraint tuple is:
    `(req_id, statement, relation_le_eq_ge, lhs_form, rhs_form)`.
    """
    if psir.get("contract") != "declarative":
        raise DirectMIRCompileUnsupported(f"Direct compiler requires contract='declarative', got {psir.get('contract')!r}")

    obs_forms: dict[tuple[str, tuple[str, ...]], LinearForm] = {}
    for obs in psir.get("observations", []):
        oid = str(obs["id"])
        defn = obs.get("definition", {})
        if not isinstance(defn, dict):
            raise DirectMIRCompileUnsupported(f"Invalid observation definition for {oid}")
        bindings = _iter_bindings(psir, defn.get("for_each", []), defn.get("where"), {})
        var_order = [item["var"] for item in defn.get("for_each", [])]
        if "recurrence" in defn:
            cur = _eval_linear_expr(psir, defn["initial"], {}, obs_forms)
            for b in bindings:
                cur = _eval_linear_expr(psir, defn["recurrence"], b, obs_forms, prev_form=cur)
                key = tuple(b[v] for v in var_order)
                obs_forms[(oid, key)] = cur
        else:
            for b in bindings:
                val = _eval_linear_expr(psir, defn["expr"], b, obs_forms)
                key = tuple(b[v] for v in var_order)
                obs_forms[(oid, key)] = val

    constraints: list[tuple[str, str, str, LinearForm, LinearForm]] = []

    def _collect_pred(req_id: str, stmt: str, node: Any, env: Mapping[str, str], suffix: str) -> None:
        if not isinstance(node, dict) or "op" not in node:
            raise DirectMIRCompileUnsupported(f"Invalid predicate node in {req_id}")
        op = node["op"]
        if op == "forall":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            var_order = [item["var"] for item in node.get("for_each", [])]
            for b in bindings:
                idx_tag = "_".join(b[v] for v in var_order) if var_order else ""
                next_suf = f"{suffix}_{idx_tag}" if (suffix and idx_tag) else (idx_tag or suffix)
                _collect_pred(req_id, stmt, node["body"], b, next_suf)
            return
        if op == "and":
            for i, arg in enumerate(node.get("args", []), start=1):
                next_suf = f"{suffix}_{i}" if suffix else str(i)
                _collect_pred(req_id, stmt, arg, env, next_suf)
            return
        if op in ("le", "eq", "ge"):
            lf = _eval_linear_expr(psir, node["left"], env, obs_forms)
            rf = _eval_linear_expr(psir, node["right"], env, obs_forms)
            cid = f"{req_id}_{suffix}" if suffix else req_id
            constraints.append((cid, stmt, op, lf, rf))
            return
        if op in ("is_binary", "is_integer"):
            arg = node.get("arg")
            if isinstance(arg, dict) and arg.get("op") == "decision":
                fid = str(arg.get("field", ""))
                keys = tuple(_resolve_key_list(arg.get("keys", []), env))
                if domain_preds_out is not None:
                    domain_preds_out.setdefault((fid, keys), set()).add(op)
                return
            raise DirectMIRCompileUnsupported(
                f"Predicate {op!r} in {req_id} must apply directly to a decision field"
            )
        raise DirectMIRCompileUnsupported(f"Unsupported predicate op {op!r} for direct linear compilation")

    try:
        for req in psir.get("requirements", []):
            _collect_pred(
                str(req["id"]),
                str(req.get("statement", req["id"])),
                req["predicate"],
                {},
                "",
            )
        obj_form = _eval_linear_expr(psir, psir["objective"]["expression"], {}, obs_forms)
    except DeclarativePSIRError as exc:
        raise DirectMIRCompileUnsupported(str(exc)) from exc

    return obs_forms, constraints, obj_form


def _parse_psir_unit(raw: Any) -> dict[str, int]:
    """Normalize a PSIR unit field (string, dict, or None) into a MIR unit exponent map."""
    if not raw or raw in ("1", "one", "dimensionless"):
        return {}
    if isinstance(raw, dict):
        out: dict[str, int] = {}
        for k, v in raw.items():
            iv = int(v)
            if iv != 0:
                out[_sanitize_mir_ident(str(k), prefix="u")] = iv
        return out
    if isinstance(raw, str):
        s = raw.strip()
        if not s or s.lower() in ("1", "one", "dimensionless"):
            return {}
        return {_sanitize_mir_ident(s, prefix="u"): 1}
    return {}


def _div_units(num: Mapping[str, int], den: Mapping[str, int]) -> dict[str, int]:
    out = dict(num)
    for k, v in den.items():
        nv = out.get(k, 0) - v
        if nv == 0:
            out.pop(k, None)
        else:
            out[k] = nv
    return out


def _mir_literal(val: Fraction, unit: Mapping[str, int] | None = None) -> dict[str, Any]:
    return {"op": "literal", "value": format_rational(val), "unit": dict(unit or {})}


def _mir_var_ref(var_id: str, keys: tuple[str, ...]) -> dict[str, Any]:
    return {
        "op": "variable",
        "id": var_id,
        "indices": [{"member": k} for k in keys],
    }


def _linear_form_to_mir_expr(
    form: LinearForm,
    field_to_var: Mapping[str, str],
    field_units: Mapping[str, dict[str, int]],
    target_unit: Mapping[str, int],
) -> dict[str, Any]:
    parts: list[dict[str, Any]] = []
    for (fid, keys) in sorted(form.terms.keys()):
        coeff = form.terms[(fid, keys)]
        if coeff == 0:
            continue
        vref = _mir_var_ref(field_to_var[fid], keys)
        coeff_unit = _div_units(target_unit, field_units.get(fid, {}))
        if coeff == 1 and not coeff_unit:
            parts.append(vref)
        elif coeff == -1 and not coeff_unit:
            parts.append({"op": "neg", "arg": vref})
        else:
            parts.append({"op": "mul", "left": _mir_literal(coeff, coeff_unit), "right": vref})

    if form.const != 0 or not parts:
        parts.append(_mir_literal(form.const, target_unit))

    if len(parts) == 1:
        return parts[0]
    return {"op": "add", "args": parts}


def compile_declarative_psir_to_mir(
    psir: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Deterministically compile a linear declarative PSIR into schema-valid `(mir, decision_mapping)`.

    Raises DirectMIRCompileUnsupported if any construct requires MILP reformulation
    or non-identifier set members.
    """
    domain_preds: dict[tuple[str, tuple[str, ...]], set[str]] = {}
    _, linear_constraints, obj_form = expand_declarative_psir_linear(
        psir, domain_preds_out=domain_preds
    )

    base_units_set: set[str] = set()

    # 1. Build MIR sets from all unique decision_space axis pointers
    axis_ptr_to_set_id: dict[str, str] = {}
    axis_ptr_to_members: dict[str, list[str]] = {}
    mir_sets: list[dict[str, Any]] = []
    used_set_ids: set[str] = set()

    for fdef in psir.get("decision_space", []):
        for ax_ptr in fdef.get("axes", []):
            if ax_ptr in axis_ptr_to_set_id:
                continue
            ok, members = _resolve_pointer(psir, ax_ptr)
            if not ok or not isinstance(members, list) or not members:
                raise DirectMIRCompileUnsupported(f"Invalid axis pointer {ax_ptr!r}")
            str_members = [str(m) for m in members]
            for m in str_members:
                if not _MIR_IDENT_RE.match(m):
                    raise DirectMIRCompileUnsupported(
                        f"Set member {m!r} at {ax_ptr!r} is not a valid MIR identifier"
                    )
            base_name = _sanitize_mir_ident(ax_ptr.split("/")[-1], prefix="S")
            sid = base_name
            suffix = 2
            while sid in used_set_ids:
                sid = f"{base_name}_{suffix}"
                suffix += 1
            used_set_ids.add(sid)
            axis_ptr_to_set_id[ax_ptr] = sid
            axis_ptr_to_members[ax_ptr] = str_members
            mir_sets.append({"id": sid, "members": str_members})

    # 2. Build MIR variables + direct decision_mapping (preserving exact PSIR units!)
    mir_variables: list[dict[str, Any]] = []
    decision_mapping: list[dict[str, Any]] = []
    field_to_var: dict[str, str] = {}
    field_units: dict[str, dict[str, int]] = {}
    used_var_ids: set[str] = set()

    for fdef in psir.get("decision_space", []):
        fid = str(fdef["id"])
        vid = _sanitize_mir_ident(fid, prefix="v")
        suffix = 2
        while vid in used_var_ids:
            vid = f"{_sanitize_mir_ident(fid, prefix='v')}_{suffix}"
            suffix += 1
        used_var_ids.add(vid)
        field_to_var[fid] = vid

        vunit = _parse_psir_unit(fdef.get("unit"))
        field_units[fid] = vunit
        base_units_set.update(vunit.keys())

        for_each: list[dict[str, Any]] = []
        axes_lists: list[list[str]] = []
        for idx_i, ax_ptr in enumerate(fdef.get("axes", []), start=1):
            for_each.append({"set": axis_ptr_to_set_id[ax_ptr], "as": [f"i{idx_i}"]})
            axes_lists.append(axis_ptr_to_members[ax_ptr])

        dom = str(fdef.get("domain") or fdef.get("value_type") or "real")
        if dom not in ("real", "integer", "binary"):
            raise DirectMIRCompileUnsupported(f"Unsupported variable domain {dom!r}")

        all_keys = list(itertools.product(*axes_lists)) if axes_lists else [()]
        bin_keys = [k for k in all_keys if "is_binary" in domain_preds.get((fid, k), set())]
        int_keys = [k for k in all_keys if "is_integer" in domain_preds.get((fid, k), set())]

        if bin_keys:
            if len(bin_keys) == len(all_keys):
                dom = "binary"
            elif dom != "binary":
                raise DirectMIRCompileUnsupported(
                    f"Partial is_binary predicate on field {fid!r} requires per-index domain handling"
                )
        if int_keys:
            if len(int_keys) == len(all_keys):
                if dom == "real":
                    dom = "integer"
            elif dom == "real":
                raise DirectMIRCompileUnsupported(
                    f"Partial is_integer predicate on field {fid!r} requires per-index domain handling"
                )

        var_entry: dict[str, Any] = {
            "id": vid,
            "for_each": for_each,
            "unit": vunit,
            "domain": dom,
        }
        if fdef.get("lower_bound") is not None:
            var_entry["lower"] = _mir_literal(parse_rational(fdef["lower_bound"]), vunit)
        if fdef.get("upper_bound") is not None:
            var_entry["upper"] = _mir_literal(parse_rational(fdef["upper_bound"]), vunit)

        mir_variables.append(var_entry)
        decision_mapping.append({"mode": "direct", "field": fid, "variable": vid})

    # 3. Build MIR constraints (dimensionless normalized rows with exact inverse variable units)
    mir_constraints: list[dict[str, Any]] = []
    used_con_ids: set[str] = set()

    for raw_cid, _stmt, rel, lf, rf in linear_constraints:
        cid = _sanitize_mir_ident(raw_cid, prefix="C")
        suffix = 2
        while cid in used_con_ids:
            cid = f"{_sanitize_mir_ident(raw_cid, prefix='C')}_{suffix}"
            suffix += 1
        used_con_ids.add(cid)

        diff = lf.sub(rf)
        lhs_only = LinearForm(const=Fraction(0), terms=diff.terms)
        rhs_const = -diff.const

        mir_constraints.append(
            {
                "id": cid,
                "for_each": [],
                "relation": rel,
                "left": _linear_form_to_mir_expr(lhs_only, field_to_var, field_units, {}),
                "right": _mir_literal(rhs_const, {}),
            }
        )

    # 4. Build MIR objective (preserving exact PSIR objective unit!)
    obj_sense = str(psir["objective"]["direction"])
    if obj_sense not in ("min", "max"):
        raise DirectMIRCompileUnsupported(f"Unsupported objective direction {obj_sense!r}")

    obj_unit = _parse_psir_unit(psir["objective"].get("unit"))
    base_units_set.update(obj_unit.keys())

    mir_obj_id = _sanitize_mir_ident(str(psir["objective"].get("id", "OBJ")), prefix="OBJ")
    mir_model_id = _sanitize_mir_ident(str(psir.get("problem_id", "compiled_model")), prefix="M")

    mir: dict[str, Any] = {
        "mir_version": "0.1.0",
        "model_id": mir_model_id,
        "base_units": sorted(base_units_set),
        "sets": mir_sets,
        "parameters": [],
        "variables": mir_variables,
        "constraints": mir_constraints,
        "objective": {
            "id": mir_obj_id,
            "sense": obj_sense,
            "expression": _linear_form_to_mir_expr(obj_form, field_to_var, field_units, obj_unit),
        },
    }
    return mir, decision_mapping
