"""Declarative PSIR 0.1.0 Rule DSL: validator, exact-rational evaluator, and SMT-LIB encoder.

Allows any deterministic LP, IP, or MILP problem within MMVE's supported mathematical
scope to be specified declaratively in PSIR (`"contract": "declarative"`) without
writing domain-specific Python oracle or SMT encoder code.

Anti-tautology & safety invariants:
- Zero exec()/eval(): operates strictly over a closed, statically validated AST.
- Supports richer business-level logical constructs than MIR (implications, binary/int
  predicates, abs(), data membership filters, sequential observation recurrences), so
  MIR must still formulate valid linear/MILP representations independently.
- Uses exact fractions.Fraction arithmetic in the procedural evaluator and exact
  SMT-LIB 2.x rational encoding in the formal encoder.
- Rejects nonlinear decision*decision products or unsupported operators fail-safely
  (PRE-03 -> INCONCLUSIVE).
"""

from __future__ import annotations

from fractions import Fraction
from itertools import product
from typing import Any, Mapping

from mmve.types import DiagnosticIssue, parse_rational


class DeclarativePSIRError(ValueError):
    """Raised when a declarative PSIR specification contains invalid or unsupported constructs."""


def _resolve_pointer(doc: Any, pointer: str) -> tuple[bool, Any]:
    if pointer == "":
        return True, doc
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        return False, None
    cur = doc
    for raw_part in pointer.split("/")[1:]:
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return False, None
        else:
            return False, None
    return True, cur


def _resolve_key_list(keys: list[Any], env: Mapping[str, str]) -> tuple[str, ...]:
    out: list[str] = []
    for k in keys:
        if isinstance(k, str):
            out.append(k)
        elif isinstance(k, dict) and "var" in k:
            vname = k["var"]
            if vname not in env:
                raise DeclarativePSIRError(f"Unbound index variable {vname!r}")
            out.append(env[vname])
        else:
            raise DeclarativePSIRError(f"Invalid key specifier: {k!r}")
    return tuple(out)


def _lookup_data_value(psir: dict[str, Any], pointer: str, keys: tuple[str, ...]) -> Any:
    ok, cur = _resolve_pointer(psir, pointer)
    if not ok:
        raise DeclarativePSIRError(f"Data pointer {pointer!r} does not resolve")
    for k in keys:
        if not isinstance(cur, dict) or k not in cur:
            raise DeclarativePSIRError(f"Missing key {k!r} under data pointer {pointer!r} (keys={keys!r})")
        cur = cur[k]
    return cur


def _eval_data_filter(psir: dict[str, Any], flt: dict[str, Any] | None, env: Mapping[str, str]) -> bool:
    if flt is None:
        return True
    if not isinstance(flt, dict) or "op" not in flt:
        raise DeclarativePSIRError(f"Invalid filter node: {flt!r}")
    op = flt["op"]
    if op == "in_allowed":
        key_vars = flt.get("key_vars", [])
        table_ptr = flt.get("table", "")
        ok, table = _resolve_pointer(psir, table_ptr)
        if not ok:
            raise DeclarativePSIRError(f"Unknown allowed table pointer {table_ptr!r}")
        resolved = [env[v] if isinstance(v, str) and v in env else v for v in key_vars]
        if len(resolved) == 2 and isinstance(table, dict):
            outer, inner = resolved
            return inner in table.get(outer, [])
        if isinstance(table, list):
            return resolved in table or (len(resolved) == 1 and resolved[0] in table)
        raise DeclarativePSIRError(f"Unsupported in_allowed table shape at {table_ptr!r}")
    if op == "not":
        return not _eval_data_filter(psir, flt["arg"], env)
    if op == "and":
        return all(_eval_data_filter(psir, a, env) for a in flt.get("args", []))
    if op == "or":
        return any(_eval_data_filter(psir, a, env) for a in flt.get("args", []))
    if op == "eq_str":
        left = flt["left"]
        right = flt["right"]
        lv = env[left["var"]] if isinstance(left, dict) and "var" in left else str(left)
        rv = env[right["var"]] if isinstance(right, dict) and "var" in right else str(right)
        return lv == rv
    raise DeclarativePSIRError(f"Unsupported data filter operator {op!r}")


def _iter_bindings(
    psir: dict[str, Any],
    for_each: list[dict[str, Any]],
    where: dict[str, Any] | None,
    base_env: Mapping[str, str],
) -> list[dict[str, str]]:
    if not for_each:
        env = dict(base_env)
        return [env] if _eval_data_filter(psir, where, env) else []

    var_names: list[str] = []
    axis_values: list[list[str]] = []
    for item in for_each:
        vname = item.get("var")
        ptr = item.get("in")
        if not isinstance(vname, str) or not isinstance(ptr, str):
            raise DeclarativePSIRError(f"Invalid for_each binding: {item!r}")
        ok, vals = _resolve_pointer(psir, ptr)
        if not ok or not isinstance(vals, list):
            raise DeclarativePSIRError(f"for_each pointer {ptr!r} must resolve to a list")
        var_names.append(vname)
        axis_values.append([str(v) for v in vals])

    out: list[dict[str, str]] = []
    for combo in product(*axis_values):
        env = dict(base_env)
        for vn, val in zip(var_names, combo):
            env[vn] = val
        if _eval_data_filter(psir, where, env):
            out.append(env)
    return out


# ---------------------------------------------------------------------------
# 1. Static Validator (called by PRE-03 for contract == "declarative")
# ---------------------------------------------------------------------------


def validate_declarative_psir(psir: dict[str, Any]) -> list[DiagnosticIssue]:
    """Validate structure, references, and conservative LRA/LIRA linearity of declarative PSIR."""
    issues: list[DiagnosticIssue] = []
    field_ids = {f["id"] for f in psir.get("decision_space", [])}
    obs_ids: set[str] = set()

    def _err(code: str, msg: str, ptr: str) -> None:
        issues.append(DiagnosticIssue(code=code, message=msg, pointer=ptr))

    def _check_expr(
        node: Any,
        env: Mapping[str, str],
        ptr: str,
        *,
        allow_prev_obs: bool = False,
        prev_obs_depends: bool = False,
    ) -> tuple[bool, Fraction | None]:
        """Validate expression; returns (depends_on_decision, exact_const_val_if_independent)."""
        if not isinstance(node, dict) or "op" not in node:
            _err("DECL_EXPR", f"Expression must be an object with 'op', got {node!r}", ptr)
            return False, None
        op = node["op"]

        if op == "const":
            try:
                return False, parse_rational(node.get("value"))
            except ValueError as exc:
                _err("DECL_RATIONAL", str(exc), ptr)
                return False, None

        if op == "data":
            dptr = node.get("pointer", "")
            try:
                keys = _resolve_key_list(node.get("keys", []), env)
                raw = _lookup_data_value(psir, dptr, keys)
                return False, parse_rational(raw)
            except (DeclarativePSIRError, ValueError) as exc:
                _err("DECL_DATA", str(exc), ptr)
                return False, None

        if op == "decision":
            fid = node.get("field")
            if fid not in field_ids:
                _err("DECL_FIELD", f"Unknown decision field {fid!r}", ptr)
            try:
                _resolve_key_list(node.get("keys", []), env)
            except DeclarativePSIRError as exc:
                _err("DECL_KEY", str(exc), ptr)
            return True, None

        if op == "obs":
            oid = node.get("id")
            if oid not in obs_ids:
                _err("DECL_OBS", f"Unknown or not-yet-defined observation {oid!r}", ptr)
            try:
                _resolve_key_list(node.get("keys", []), env)
            except DeclarativePSIRError as exc:
                _err("DECL_KEY", str(exc), ptr)
            return True, None

        if op == "prev_obs":
            if not allow_prev_obs:
                _err("DECL_PREV_OBS", "'prev_obs' is only allowed inside an observation recurrence", ptr)
            return prev_obs_depends, None

        if op == "neg":
            dep, val = _check_expr(
                node.get("arg"), env, f"{ptr}/arg",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            return dep, (-val if (not dep and val is not None) else None)

        if op == "abs":
            dep, val = _check_expr(
                node.get("arg"), env, f"{ptr}/arg",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            return dep, (abs(val) if (not dep and val is not None) else None)

        if op == "add":
            args = node.get("args")
            if not isinstance(args, list):
                _err("DECL_EXPR", "'add' requires list 'args'", ptr)
                return False, None
            any_dep = False
            const_sum = Fraction(0)
            all_const = True
            for i, a in enumerate(args):
                dep, val = _check_expr(
                    a, env, f"{ptr}/args/{i}",
                    allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
                )
                any_dep = any_dep or dep
                if dep or val is None:
                    all_const = False
                else:
                    const_sum += val
            return any_dep, (const_sum if all_const else None)

        if op == "sub":
            ld, lv = _check_expr(
                node.get("left"), env, f"{ptr}/left",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            rd, rv = _check_expr(
                node.get("right"), env, f"{ptr}/right",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            dep = ld or rd
            return dep, (lv - rv if (not dep and lv is not None and rv is not None) else None)

        if op == "mul":
            ld, lv = _check_expr(
                node.get("left"), env, f"{ptr}/left",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            rd, rv = _check_expr(
                node.get("right"), env, f"{ptr}/right",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            if ld and rd:
                _err("DECL_NONLINEAR", "Nonlinear product of two decision-dependent expressions is unsupported", ptr)
                return True, None
            dep = ld or rd
            return dep, (lv * rv if (not dep and lv is not None and rv is not None) else None)

        if op == "div":
            ld, lv = _check_expr(
                node.get("left"), env, f"{ptr}/left",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            rd, rv = _check_expr(
                node.get("right"), env, f"{ptr}/right",
                allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
            )
            if rd:
                _err("DECL_NONLINEAR", "Division by a decision-dependent expression is unsupported", ptr)
                return True, None
            if rv == 0:
                _err("DECL_ZERO_DIV", "Division by zero in declarative PSIR expression", ptr)
                return ld, None
            return ld, (lv / rv if (not ld and lv is not None and rv is not None) else None)

        if op == "sum":
            try:
                bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            except DeclarativePSIRError as exc:
                _err("DECL_BINDING", str(exc), ptr)
                return False, None
            any_dep = False
            const_sum = Fraction(0)
            all_const = True
            for b in bindings:
                dep, val = _check_expr(
                    node.get("body"), b, f"{ptr}/body",
                    allow_prev_obs=allow_prev_obs, prev_obs_depends=prev_obs_depends,
                )
                any_dep = any_dep or dep
                if dep or val is None:
                    all_const = False
                else:
                    const_sum += val
            return any_dep, (const_sum if all_const else None)

        _err("DECL_UNSUPPORTED_OP", f"Unsupported declarative numeric operator {op!r}", ptr)
        return False, None

    def _check_pred(node: Any, env: Mapping[str, str], ptr: str) -> None:
        if not isinstance(node, dict) or "op" not in node:
            _err("DECL_PRED", f"Predicate must be an object with 'op', got {node!r}", ptr)
            return
        op = node["op"]
        if op == "forall":
            try:
                bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            except DeclarativePSIRError as exc:
                _err("DECL_BINDING", str(exc), ptr)
                return
            for b in bindings:
                _check_pred(node.get("body"), b, f"{ptr}/body")
            return
        if op in ("and", "or"):
            args = node.get("args")
            if not isinstance(args, list):
                _err("DECL_PRED", f"Predicate {op!r} requires list 'args'", ptr)
                return
            for i, a in enumerate(args):
                _check_pred(a, env, f"{ptr}/args/{i}")
            return
        if op == "not":
            _check_pred(node.get("arg"), env, f"{ptr}/arg")
            return
        if op == "implies":
            _check_pred(node.get("if"), env, f"{ptr}/if")
            _check_pred(node.get("then"), env, f"{ptr}/then")
            return
        if op in ("le", "ge", "eq", "lt", "gt"):
            _check_expr(node.get("left"), env, f"{ptr}/left")
            _check_expr(node.get("right"), env, f"{ptr}/right")
            return
        if op in ("is_binary", "is_int"):
            _check_expr(node.get("arg"), env, f"{ptr}/arg")
            return
        if op == "in_allowed":
            try:
                _eval_data_filter(psir, node, env)
            except DeclarativePSIRError as exc:
                _err("DECL_FILTER", str(exc), ptr)
            return
        _err("DECL_UNSUPPORTED_OP", f"Unsupported declarative predicate operator {op!r}", ptr)

    # Validate observations definitions in order
    for idx, obs in enumerate(psir.get("observations", [])):
        oid = obs.get("id", f"obs_{idx}")
        defn = obs.get("definition")
        if defn is None:
            _err("DECL_OBS_DEF", f"Observation {oid!r} must include a 'definition' in declarative contract", f"/observations/{idx}")
            continue
        ptr = f"/observations/{idx}/definition"
        try:
            bindings = _iter_bindings(psir, defn.get("for_each", []), defn.get("where"), {})
        except DeclarativePSIRError as exc:
            _err("DECL_BINDING", str(exc), ptr)
            continue
        if "recurrence" in defn:
            dep_prev, _ = _check_expr(defn.get("initial"), {}, f"{ptr}/initial")
            for b in bindings:
                dep_prev, _ = _check_expr(
                    defn.get("recurrence"), b, f"{ptr}/recurrence",
                    allow_prev_obs=True, prev_obs_depends=dep_prev,
                )
        elif "expr" in defn:
            for b in bindings:
                _check_expr(defn.get("expr"), b, f"{ptr}/expr")
        else:
            _err("DECL_OBS_DEF", f"Observation {oid!r} definition must contain 'expr' or 'recurrence'", ptr)
        obs_ids.add(oid)

    # Validate requirements predicates
    for idx, req in enumerate(psir.get("requirements", [])):
        pred = req.get("predicate")
        if pred is None:
            _err("DECL_REQ_PRED", f"Requirement {req.get('id')!r} missing 'predicate' in declarative contract", f"/requirements/{idx}")
        else:
            _check_pred(pred, {}, f"/requirements/{idx}/predicate")

    # Validate objective expression
    obj = psir.get("objective", {})
    if obj.get("direction") not in ("min", "max"):
        _err("DECL_OBJ", f"Objective direction must be 'min' or 'max', got {obj.get('direction')!r}", "/objective/direction")
    if "expression" not in obj:
        _err("DECL_OBJ", "Objective missing 'expression' in declarative contract", "/objective")
    else:
        _check_expr(obj["expression"], {}, "/objective/expression")

    return issues


# ---------------------------------------------------------------------------
# 2. Procedural Exact-Rational Evaluator (Independent of MIR & Solvers)
# ---------------------------------------------------------------------------


def _parse_decision_space_values(
    psir: dict[str, Any],
    decision: dict[str, Any],
) -> dict[tuple[str, tuple[str, ...]], Fraction]:
    """Parse business decision into exact Fraction map keyed by (field_id, key_tuple)."""
    values: dict[tuple[str, tuple[str, ...]], Fraction] = {}
    for fdef in psir["decision_space"]:
        fid = fdef["id"]
        if fid not in decision:
            raise ValueError(f"Missing decision field {fid!r}")
        raw = decision[fid]
        shape = fdef["shape"]
        axis_lists: list[list[str]] = []
        for ax_ptr in fdef.get("axes", []):
            ok, ax_val = _resolve_pointer(psir, ax_ptr)
            if not ok or not isinstance(ax_val, list):
                raise ValueError(f"Invalid axis pointer {ax_ptr!r}")
            axis_lists.append([str(v) for v in ax_val])

        if shape == "total_map":
            if len(axis_lists) != 1:
                raise ValueError(f"total_map field {fid!r} expects exactly 1 axis")
            labels = axis_lists[0]
            if not isinstance(raw, dict) or set(raw.keys()) != set(labels):
                raise ValueError(f"Decision map {fid!r} must cover exactly labels {labels!r}")
            for lbl in labels:
                v = raw[lbl]
                values[(fid, (lbl,))] = parse_rational(v) if isinstance(v, str) else Fraction(v)
        elif shape == "sparse_tuple":
            if not isinstance(raw, list):
                raise ValueError(f"sparse_tuple field {fid!r} must be a list of records")
            all_keys = {tuple(combo) for combo in product(*axis_lists)}
            for k in all_keys:
                values[(fid, k)] = Fraction(0)
            seen: set[tuple[str, ...]] = set()
            for row in raw:
                if not isinstance(row, dict) or set(row.keys()) != {"key", "value"}:
                    raise ValueError(f"Sparse record in {fid!r} must have exactly 'key' and 'value'")
                rk = tuple(str(x) for x in row["key"])
                if rk not in all_keys or rk in seen:
                    raise ValueError(f"Unknown or duplicate tuple key {rk!r} in {fid!r}")
                rv = row["value"]
                values[(fid, rk)] = parse_rational(rv) if isinstance(rv, str) else Fraction(rv)
                seen.add(rk)
        else:
            raise ValueError(f"Unsupported PSIR field shape {shape!r}")
    return values


def evaluate_declarative_psir_raw(
    psir: dict[str, Any],
    decision: dict[str, Any],
) -> tuple[dict[str, bool], Fraction | None, dict[str, Any]]:
    """Evaluate a declarative PSIR contract using exact Python Fraction arithmetic.

    Returns (rule_checks, objective_or_none, observations_dict).
    """
    dec_vals = _parse_decision_space_values(psir, decision)
    obs_vals: dict[tuple[str, tuple[str, ...]], Fraction] = {}
    obs_output: dict[str, Any] = {}

    def _eval_expr(node: dict[str, Any], env: Mapping[str, str], prev_val: Fraction | None = None) -> Fraction:
        op = node["op"]
        if op == "const":
            return parse_rational(node["value"])
        if op == "data":
            keys = _resolve_key_list(node.get("keys", []), env)
            return parse_rational(_lookup_data_value(psir, node["pointer"], keys))
        if op == "decision":
            keys = _resolve_key_list(node.get("keys", []), env)
            return dec_vals[(node["field"], keys)]
        if op == "obs":
            keys = _resolve_key_list(node.get("keys", []), env)
            return obs_vals[(node["id"], keys)]
        if op == "prev_obs":
            if prev_val is None:
                raise DeclarativePSIRError("prev_obs evaluated without an initial value")
            return prev_val
        if op == "neg":
            return -_eval_expr(node["arg"], env, prev_val)
        if op == "abs":
            return abs(_eval_expr(node["arg"], env, prev_val))
        if op == "add":
            return sum((_eval_expr(a, env, prev_val) for a in node["args"]), Fraction(0))
        if op == "sub":
            return _eval_expr(node["left"], env, prev_val) - _eval_expr(node["right"], env, prev_val)
        if op == "mul":
            return _eval_expr(node["left"], env, prev_val) * _eval_expr(node["right"], env, prev_val)
        if op == "div":
            denom = _eval_expr(node["right"], env, prev_val)
            if denom == 0:
                raise DeclarativePSIRError("Division by zero during declarative evaluation")
            return _eval_expr(node["left"], env, prev_val) / denom
        if op == "sum":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            return sum((_eval_expr(node["body"], b, prev_val) for b in bindings), Fraction(0))
        raise DeclarativePSIRError(f"Unsupported numeric operator {op!r}")

    def _eval_pred(node: dict[str, Any], env: Mapping[str, str]) -> bool:
        op = node["op"]
        if op == "forall":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            return all(_eval_pred(node["body"], b) for b in bindings)
        if op == "and":
            return all(_eval_pred(a, env) for a in node["args"])
        if op == "or":
            return any(_eval_pred(a, env) for a in node["args"])
        if op == "not":
            return not _eval_pred(node["arg"], env)
        if op == "implies":
            return (not _eval_pred(node["if"], env)) or _eval_pred(node["then"], env)
        if op == "le":
            return _eval_expr(node["left"], env) <= _eval_expr(node["right"], env)
        if op == "ge":
            return _eval_expr(node["left"], env) >= _eval_expr(node["right"], env)
        if op == "eq":
            return _eval_expr(node["left"], env) == _eval_expr(node["right"], env)
        if op == "lt":
            return _eval_expr(node["left"], env) < _eval_expr(node["right"], env)
        if op == "gt":
            return _eval_expr(node["left"], env) > _eval_expr(node["right"], env)
        if op == "is_binary":
            return _eval_expr(node["arg"], env) in (Fraction(0), Fraction(1))
        if op == "is_int":
            return _eval_expr(node["arg"], env).denominator == 1
        if op == "in_allowed":
            return _eval_data_filter(psir, node, env)
        raise DeclarativePSIRError(f"Unsupported predicate operator {op!r}")

    # 1. Compute derived observations in declaration order
    for obs in psir.get("observations", []):
        oid = obs["id"]
        defn = obs["definition"]
        bindings = _iter_bindings(psir, defn.get("for_each", []), defn.get("where"), {})
        var_order = [item["var"] for item in defn.get("for_each", [])]
        obs_map: dict[str, Fraction] = {}
        if "recurrence" in defn:
            cur = _eval_expr(defn["initial"], {})
            for b in bindings:
                cur = _eval_expr(defn["recurrence"], b, prev_val=cur)
                key = tuple(b[v] for v in var_order)
                obs_vals[(oid, key)] = cur
                obs_map[key[0] if len(key) == 1 else ",".join(key)] = cur
        else:
            for b in bindings:
                val = _eval_expr(defn["expr"], b)
                key = tuple(b[v] for v in var_order)
                obs_vals[(oid, key)] = val
                obs_map[key[0] if len(key) == 1 else ",".join(key)] = val
        obs_output[oid] = obs_map

    # 2. Evaluate requirements predicates
    rule_checks: dict[str, bool] = {}
    for req in psir["requirements"]:
        rule_checks[req["rule"]] = _eval_pred(req["predicate"], {})

    if not all(rule_checks.values()):
        return rule_checks, None, {}

    # 3. Evaluate exact rational objective
    obj_val = _eval_expr(psir["objective"]["expression"], {})
    return rule_checks, obj_val, obs_output


# ---------------------------------------------------------------------------
# 3. Independent SMT-LIB 2.x Encoder (registered for contract == "declarative")
# ---------------------------------------------------------------------------


def encode_declarative_psir_smt(psir: dict[str, Any], prefix: str) -> Any:
    """Encode a declarative PSIR specification directly into SMT-LIB 2.x (LRA / LIRA)."""
    # Local import avoids circular dependency between psir and formal packages
    from mmve.formal.smt_encoder import (
        EncodedPSIR,
        smt_add,
        smt_and,
        smt_mul_const,
        smt_rational,
        smt_sym_name,
    )

    syms: dict[tuple[str, tuple[str, ...]], str] = {}
    for fdef in psir["decision_space"]:
        fid = fdef["id"]
        axis_lists: list[list[str]] = []
        for ax_ptr in fdef.get("axes", []):
            _, ax_val = _resolve_pointer(psir, ax_ptr)
            axis_lists.append([str(v) for v in ax_val])
        for combo in (product(*axis_lists) if axis_lists else [()]):
            key = tuple(combo)
            syms[(fid, key)] = smt_sym_name(f"{prefix}x", fid, key)

    obs_terms: dict[tuple[str, tuple[str, ...]], str] = {}
    uses_int = False

    def _eval_const(node: dict[str, Any], env: Mapping[str, str]) -> Fraction | None:
        """If node is purely decision-free, evaluate its exact Fraction constant; else None."""
        op = node["op"]
        if op == "const":
            return parse_rational(node["value"])
        if op == "data":
            keys = _resolve_key_list(node.get("keys", []), env)
            return parse_rational(_lookup_data_value(psir, node["pointer"], keys))
        if op in ("decision", "obs", "prev_obs"):
            return None
        if op == "neg":
            v = _eval_const(node["arg"], env)
            return -v if v is not None else None
        if op == "abs":
            v = _eval_const(node["arg"], env)
            return abs(v) if v is not None else None
        if op == "add":
            vals = [_eval_const(a, env) for a in node["args"]]
            return sum(vals, Fraction(0)) if all(v is not None for v in vals) else None
        if op == "sub":
            lv, rv = _eval_const(node["left"], env), _eval_const(node["right"], env)
            return (lv - rv) if (lv is not None and rv is not None) else None
        if op == "mul":
            lv, rv = _eval_const(node["left"], env), _eval_const(node["right"], env)
            return (lv * rv) if (lv is not None and rv is not None) else None
        if op == "div":
            lv, rv = _eval_const(node["left"], env), _eval_const(node["right"], env)
            return (lv / rv) if (lv is not None and rv is not None and rv != 0) else None
        if op == "sum":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            vals = [_eval_const(node["body"], b) for b in bindings]
            return sum(vals, Fraction(0)) if all(v is not None for v in vals) else None
        return None

    def _enc_expr(node: dict[str, Any], env: Mapping[str, str], prev_term: str | None = None) -> str:
        op = node["op"]
        if op == "const":
            return smt_rational(parse_rational(node["value"]))
        if op == "data":
            keys = _resolve_key_list(node.get("keys", []), env)
            return smt_rational(parse_rational(_lookup_data_value(psir, node["pointer"], keys)))
        if op == "decision":
            keys = _resolve_key_list(node.get("keys", []), env)
            return syms[(node["field"], keys)]
        if op == "obs":
            keys = _resolve_key_list(node.get("keys", []), env)
            return obs_terms[(node["id"], keys)]
        if op == "prev_obs":
            if prev_term is None:
                raise DeclarativePSIRError("prev_obs encoded without an initial term")
            return prev_term
        if op == "neg":
            return f"(- {_enc_expr(node['arg'], env, prev_term)})"
        if op == "abs":
            inner = _enc_expr(node["arg"], env, prev_term)
            return f"(ite (>= {inner} 0.0) {inner} (- {inner}))"
        if op == "add":
            return smt_add([_enc_expr(a, env, prev_term) for a in node["args"]])
        if op == "sub":
            return f"(- {_enc_expr(node['left'], env, prev_term)} {_enc_expr(node['right'], env, prev_term)})"
        if op == "mul":
            lc = _eval_const(node["left"], env)
            rc = _eval_const(node["right"], env)
            if lc is not None and rc is not None:
                return smt_rational(lc * rc)
            if lc is not None:
                return smt_mul_const(lc, _enc_expr(node["right"], env, prev_term))
            if rc is not None:
                return smt_mul_const(rc, _enc_expr(node["left"], env, prev_term))
            raise DeclarativePSIRError("Nonlinear mul in declarative SMT encoder")
        if op == "div":
            rc = _eval_const(node["right"], env)
            if rc is None or rc == 0:
                raise DeclarativePSIRError("Division by decision-dependent or zero expression in declarative SMT encoder")
            return smt_mul_const(Fraction(1) / rc, _enc_expr(node["left"], env, prev_term))
        if op == "sum":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            return smt_add([_enc_expr(node["body"], b, prev_term) for b in bindings])
        raise DeclarativePSIRError(f"Unsupported SMT expr operator {op!r}")

    def _enc_pred(node: dict[str, Any], env: Mapping[str, str]) -> str:
        nonlocal uses_int
        op = node["op"]
        if op == "forall":
            bindings = _iter_bindings(psir, node.get("for_each", []), node.get("where"), env)
            return smt_and([_enc_pred(node["body"], b) for b in bindings])
        if op == "and":
            return smt_and([_enc_pred(a, env) for a in node["args"]])
        if op == "or":
            args = [_enc_pred(a, env) for a in node["args"]]
            if not args:
                return "false"
            return args[0] if len(args) == 1 else f"(or {' '.join(args)})"
        if op == "not":
            return f"(not {_enc_pred(node['arg'], env)})"
        if op == "implies":
            return f"(=> {_enc_pred(node['if'], env)} {_enc_pred(node['then'], env)})"
        if op == "le":
            return f"(<= {_enc_expr(node['left'], env)} {_enc_expr(node['right'], env)})"
        if op == "ge":
            return f"(>= {_enc_expr(node['left'], env)} {_enc_expr(node['right'], env)})"
        if op == "eq":
            return f"(= {_enc_expr(node['left'], env)} {_enc_expr(node['right'], env)})"
        if op == "lt":
            return f"(< {_enc_expr(node['left'], env)} {_enc_expr(node['right'], env)})"
        if op == "gt":
            return f"(> {_enc_expr(node['left'], env)} {_enc_expr(node['right'], env)})"
        if op == "is_binary":
            t = _enc_expr(node["arg"], env)
            return f"(or (= {t} 0.0) (= {t} 1.0))"
        if op == "is_int":
            uses_int = True
            return f"(is_int {_enc_expr(node['arg'], env)})"
        if op == "in_allowed":
            return "true" if _eval_data_filter(psir, node, env) else "false"
        raise DeclarativePSIRError(f"Unsupported SMT predicate operator {op!r}")

    # 1. Encode derived observations
    for obs in psir.get("observations", []):
        oid = obs["id"]
        defn = obs["definition"]
        bindings = _iter_bindings(psir, defn.get("for_each", []), defn.get("where"), {})
        var_order = [item["var"] for item in defn.get("for_each", [])]
        if "recurrence" in defn:
            cur_term = _enc_expr(defn["initial"], {})
            for b in bindings:
                cur_term = _enc_expr(defn["recurrence"], b, prev_term=cur_term)
                key = tuple(b[v] for v in var_order)
                obs_terms[(oid, key)] = cur_term
        else:
            for b in bindings:
                val_term = _enc_expr(defn["expr"], b)
                key = tuple(b[v] for v in var_order)
                obs_terms[(oid, key)] = val_term

    # 2. Encode all requirements predicates
    clauses = [_enc_pred(req["predicate"], {}) for req in psir["requirements"]]

    # 3. Encode objective expression
    obj_term = _enc_expr(psir["objective"]["expression"], {})

    return EncodedPSIR(
        decision_symbols=syms,
        feasibility_formula=smt_and(clauses),
        objective_term=obj_term,
        observation_terms=obs_terms,
        uses_int_theory=uses_int,
    )
