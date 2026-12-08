"""Static semantic analyzer, dimensional checker, and exact rational instantiator for MIR 0.1.0.

Implements rules MATH-01..MATH-08 and DIM-01..DIM-02 from docs/verification_rule_catalog.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from itertools import product
from typing import Any

from mmve.mir.units import (
    UnitVector,
    div_units,
    format_unit,
    mul_units,
    normalize_unit,
    units_equal,
    validate_unit_symbols,
)
from mmve.types import DiagnosticIssue, ModelClass, format_rational, parse_rational


VarCoord = tuple[str, tuple[str, ...]]


@dataclass(frozen=True)
class AffineExpr:
    """Exact rational affine expression: constant + sum(coeff * var_coord)."""

    constant: Fraction = Fraction(0)
    coeffs: tuple[tuple[VarCoord, Fraction], ...] = ()

    @staticmethod
    def from_parts(constant: Fraction, coeffs: dict[VarCoord, Fraction]) -> "AffineExpr":
        cleaned = tuple(sorted((k, v) for k, v in coeffs.items() if v != 0))
        return AffineExpr(constant=constant, coeffs=cleaned)

    def coeff_map(self) -> dict[VarCoord, Fraction]:
        return dict(self.coeffs)

    def is_constant(self) -> bool:
        return len(self.coeffs) == 0

    def __add__(self, other: "AffineExpr") -> "AffineExpr":
        merged = self.coeff_map()
        for coord, val in other.coeffs:
            merged[coord] = merged.get(coord, Fraction(0)) + val
        return AffineExpr.from_parts(self.constant + other.constant, merged)

    def __neg__(self) -> "AffineExpr":
        return AffineExpr.from_parts(-self.constant, {k: -v for k, v in self.coeffs})

    def __sub__(self, other: "AffineExpr") -> "AffineExpr":
        return self + (-other)

    def scale(self, factor: Fraction) -> "AffineExpr":
        if factor == 0:
            return AffineExpr()
        return AffineExpr.from_parts(self.constant * factor, {k: v * factor for k, v in self.coeffs})


@dataclass(frozen=True)
class CanonicalVariable:
    id: str
    key: tuple[str, ...]
    domain: str  # "real", "integer", "binary"
    unit: UnitVector
    lower: Fraction | None
    upper: Fraction | None

    @property
    def coord(self) -> VarCoord:
        return (self.id, self.key)


@dataclass(frozen=True)
class CanonicalConstraint:
    id: str
    key: tuple[str, ...]
    relation: str  # "le", "eq", "ge"
    expr: AffineExpr  # left - right <relation> 0
    unit: UnitVector


@dataclass(frozen=True)
class CanonicalObjective:
    id: str
    sense: str  # "min", "max"
    expr: AffineExpr
    unit: UnitVector


@dataclass
class CanonicalInstance:
    """Exact rational canonical LP/IP/MILP representation produced by MATH-08."""

    model_id: str
    mir_version: str
    model_class: ModelClass
    base_units: tuple[str, ...]
    sets: dict[str, list[tuple[str, ...]]]
    set_axes: dict[str, tuple[str, ...]]
    parameters: dict[str, dict[tuple[str, ...], Fraction]]
    parameter_units: dict[str, UnitVector]
    variable_decls: dict[str, dict[str, Any]]
    variables: dict[VarCoord, CanonicalVariable]
    constraints: list[CanonicalConstraint]
    objective: CanonicalObjective


@dataclass
class AnalysisResult:
    """Full result of static semantic & dimensional analysis (MATH-01..08, DIM-01..02)."""

    valid: bool
    instance: CanonicalInstance | None
    issues: list[DiagnosticIssue] = field(default_factory=list)
    rule_issues: dict[str, list[DiagnosticIssue]] = field(default_factory=dict)

    @property
    def primary_error_code(self) -> str | None:
        return self.issues[0].code if self.issues else None


@dataclass(frozen=True)
class _StaticExprInfo:
    unit: UnitVector | None
    depends_on_var: bool


def _add_issue(
    issues: list[DiagnosticIssue],
    rule_issues: dict[str, list[DiagnosticIssue]],
    rule_id: str,
    code: str,
    message: str,
    pointer: str,
    details: dict[str, Any] | None = None,
) -> None:
    issue = DiagnosticIssue(code=code, message=message, pointer=pointer, details=details)
    issues.append(issue)
    rule_issues.setdefault(rule_id, []).append(issue)


def analyze_mir(doc: dict[str, Any]) -> AnalysisResult:
    """Run MATH-01..MATH-08 and DIM-01..DIM-02 on a schema-valid MIR 0.1.0 document."""
    issues: list[DiagnosticIssue] = []
    rule_issues: dict[str, list[DiagnosticIssue]] = {
        rid: []
        for rid in (
            "MATH-01",
            "MATH-02",
            "MATH-03",
            "MATH-04",
            "MATH-05",
            "MATH-06",
            "MATH-07",
            "MATH-08",
            "DIM-01",
            "DIM-02",
        )
    }

    base_units = set(doc["base_units"])

    # --- MATH-01: Symbol table ---
    symbols: dict[str, tuple[str, dict[str, Any], str]] = {}
    sets_by_id: dict[str, dict[str, Any]] = {}
    params_by_id: dict[str, dict[str, Any]] = {}
    vars_by_id: dict[str, dict[str, Any]] = {}
    cons_by_id: dict[str, dict[str, Any]] = {}

    def _register(kind: str, item: dict[str, Any], pointer: str) -> bool:
        sym_id = item["id"]
        if sym_id in symbols:
            _add_issue(
                issues,
                rule_issues,
                "MATH-01",
                "MIR_SYMBOL",
                f"Duplicate declaration id {sym_id!r} (already declared at {symbols[sym_id][2]})",
                f"{pointer}/id",
            )
            return False
        symbols[sym_id] = (kind, item, pointer)
        return True

    for idx, s in enumerate(doc["sets"]):
        if _register("set", s, f"/sets/{idx}"):
            sets_by_id[s["id"]] = s
    for idx, p in enumerate(doc["parameters"]):
        if _register("parameter", p, f"/parameters/{idx}"):
            params_by_id[p["id"]] = p
    for idx, v in enumerate(doc["variables"]):
        if _register("variable", v, f"/variables/{idx}"):
            vars_by_id[v["id"]] = v
    for idx, c in enumerate(doc["constraints"]):
        if _register("constraint", c, f"/constraints/{idx}"):
            cons_by_id[c["id"]] = c
    _register("objective", doc["objective"], "/objective")

    # --- MATH-02: Set declarations & tuple members ---
    atomic_sets: dict[str, set[str]] = {}
    set_members: dict[str, list[tuple[str, ...]]] = {}
    set_axes: dict[str, tuple[str, ...]] = {}

    for idx, s in enumerate(doc["sets"]):
        sid = s["id"]
        if "axes" not in s:
            members_list = list(s["members"])
            atomic_sets[sid] = set(members_list)
            set_axes[sid] = (sid,)
            set_members[sid] = [(m,) for m in members_list]

    for idx, s in enumerate(doc["sets"]):
        sid = s["id"]
        if "axes" not in s:
            continue
        axes = tuple(s["axes"])
        axes_valid = True
        for a_idx, ax in enumerate(axes):
            if ax not in sets_by_id:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-01",
                    "MIR_SYMBOL",
                    f"Set {sid!r} axis references unknown set {ax!r}",
                    f"/sets/{idx}/axes/{a_idx}",
                )
                axes_valid = False
            elif ax not in atomic_sets:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-02",
                    "MIR_SET_MEMBER",
                    f"Set {sid!r} axis {ax!r} must reference an atomic set",
                    f"/sets/{idx}/axes/{a_idx}",
                )
                axes_valid = False
        set_axes[sid] = axes
        tuples: list[tuple[str, ...]] = []
        for m_idx, raw_tuple in enumerate(s["members"]):
            if len(raw_tuple) != len(axes):
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-02",
                    "MIR_SET_MEMBER",
                    f"Tuple member length {len(raw_tuple)} does not match axes length {len(axes)}",
                    f"/sets/{idx}/members/{m_idx}",
                )
                continue
            if axes_valid:
                bad = False
                for pos, (label, ax) in enumerate(zip(raw_tuple, axes)):
                    if label not in atomic_sets[ax]:
                        _add_issue(
                            issues,
                            rule_issues,
                            "MATH-02",
                            "MIR_SET_MEMBER",
                            f"Member {label!r} at position {pos} is not in atomic set {ax!r}",
                            f"/sets/{idx}/members/{m_idx}/{pos}",
                        )
                        bad = True
                if not bad:
                    tuples.append(tuple(raw_tuple))
        set_members[sid] = tuples

    # --- DIM-01: Declared units on parameters & variables ---
    param_units: dict[str, UnitVector] = {}
    for idx, p in enumerate(doc["parameters"]):
        unknown = validate_unit_symbols(p["unit"], base_units)
        if unknown:
            _add_issue(
                issues,
                rule_issues,
                "DIM-01",
                "MIR_UNIT_UNKNOWN",
                f"Parameter {p['id']!r} uses undeclared base unit(s): {unknown}",
                f"/parameters/{idx}/unit",
            )
        param_units[p["id"]] = normalize_unit(p["unit"])

    var_units: dict[str, UnitVector] = {}
    for idx, v in enumerate(doc["variables"]):
        unknown = validate_unit_symbols(v["unit"], base_units)
        if unknown:
            _add_issue(
                issues,
                rule_issues,
                "DIM-01",
                "MIR_UNIT_UNKNOWN",
                f"Variable {v['id']!r} uses undeclared base unit(s): {unknown}",
                f"/variables/{idx}/unit",
            )
        var_units[v["id"]] = normalize_unit(v["unit"])

    # --- Helper to validate binder lists (MATH-01, MATH-03, MATH-04) ---
    def _validate_binders(
        binders: list[dict[str, Any]],
        pointer_prefix: str,
        outer_scope: dict[str, str],
    ) -> tuple[dict[str, str], tuple[str, ...], bool]:
        """Return (new_scope, key_axis_types, ok)."""
        scope = dict(outer_scope)
        key_axes: list[str] = []
        ok = True
        for b_idx, binder in enumerate(binders):
            b_ptr = f"{pointer_prefix}/{b_idx}"
            set_id = binder["set"]
            names = binder["as"]
            if set_id not in sets_by_id:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-01",
                    "MIR_SYMBOL",
                    f"Binder references unknown set {set_id!r}",
                    f"{b_ptr}/set",
                )
                ok = False
                continue
            axes = set_axes.get(set_id, ())
            if len(names) != len(axes):
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-03",
                    "MIR_INDEX_ARITY",
                    f"Binder for set {set_id!r} expects {len(axes)} name(s), got {len(names)}",
                    f"{b_ptr}/as",
                )
                ok = False
                continue
            for n_idx, (name, ax_type) in enumerate(zip(names, axes)):
                if name in scope:
                    _add_issue(
                        issues,
                        rule_issues,
                        "MATH-04",
                        "MIR_INDEX_SCOPE",
                        f"Index name {name!r} shadows or duplicates an active index in scope",
                        f"{b_ptr}/as/{n_idx}",
                    )
                    ok = False
                else:
                    scope[name] = ax_type
                key_axes.append(ax_type)
        return scope, tuple(key_axes), ok

    def _expand_binders(binders: list[dict[str, Any]]) -> list[tuple[dict[str, str], tuple[str, ...]]]:
        """Expand a for_each list into concrete (env, key_tuple) bindings."""
        if not binders:
            return [({}, ())]
        factor_lists: list[list[tuple[dict[str, str], tuple[str, ...]]]] = []
        for binder in binders:
            set_id = binder["set"]
            names = binder["as"]
            members = set_members.get(set_id, [])
            if not members:
                return []
            factor_lists.append(
                [(dict(zip(names, tup)), tup) for tup in members]
            )
        results: list[tuple[dict[str, str], tuple[str, ...]]] = []
        for combo in product(*factor_lists):
            env: dict[str, str] = {}
            key: list[str] = []
            for sub_env, sub_tup in combo:
                env.update(sub_env)
                key.extend(sub_tup)
            results.append((env, tuple(key)))
        return results

    # --- Validate declaration binders & parameter tables (MATH-03..06) ---
    param_axes: dict[str, tuple[str, ...]] = {}
    param_values: dict[str, dict[tuple[str, ...], Fraction]] = {}
    for idx, p in enumerate(doc["parameters"]):
        pid = p["id"]
        _, axes, ok = _validate_binders(p["for_each"], f"/parameters/{idx}/for_each", {})
        param_axes[pid] = axes
        if not ok:
            param_values[pid] = {}
            continue
        expected_keys = [key for _, key in _expand_binders(p["for_each"])]
        expected_set = set(expected_keys)
        seen_keys: set[tuple[str, ...]] = set()
        val_map: dict[tuple[str, ...], Fraction] = {}
        for v_idx, rec in enumerate(p["values"]):
            k = tuple(rec["key"])
            if k in seen_keys:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-06",
                    "MIR_PARAMETER_KEYS",
                    f"Duplicate key {list(k)} in parameter {pid!r}",
                    f"/parameters/{idx}/values/{v_idx}/key",
                )
            elif k not in expected_set:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-06",
                    "MIR_PARAMETER_KEYS",
                    f"Unexpected key {list(k)} not in domain of parameter {pid!r}",
                    f"/parameters/{idx}/values/{v_idx}/key",
                )
            else:
                val_map[k] = parse_rational(rec["value"])
            seen_keys.add(k)
        missing = [list(k) for k in expected_keys if k not in seen_keys]
        if missing:
            _add_issue(
                issues,
                rule_issues,
                "MATH-06",
                "MIR_PARAMETER_KEYS",
                f"Parameter {pid!r} is missing value(s) for key(s): {missing}",
                f"/parameters/{idx}/values",
            )
        param_values[pid] = val_map

    var_axes: dict[str, tuple[str, ...]] = {}
    var_scopes: dict[str, dict[str, str]] = {}
    var_support: dict[str, set[tuple[str, ...]]] = {}
    for idx, v in enumerate(doc["variables"]):
        vid = v["id"]
        scope, axes, ok = _validate_binders(v["for_each"], f"/variables/{idx}/for_each", {})
        var_axes[vid] = axes
        var_scopes[vid] = scope
        var_support[vid] = {key for _, key in _expand_binders(v["for_each"])} if ok else set()

    # --- Static AST analysis (MATH-01,03,04,05,07 and DIM-01,02) ---
    def _check_expr_static(expr: dict[str, Any], scope: dict[str, str], ptr: str) -> _StaticExprInfo:
        op = expr["op"]

        if op == "literal":
            unknown = validate_unit_symbols(expr["unit"], base_units)
            if unknown:
                _add_issue(
                    issues,
                    rule_issues,
                    "DIM-01",
                    "MIR_UNIT_UNKNOWN",
                    f"Literal uses undeclared base unit(s): {unknown}",
                    f"{ptr}/unit",
                )
                return _StaticExprInfo(unit=None, depends_on_var=False)
            return _StaticExprInfo(unit=normalize_unit(expr["unit"]), depends_on_var=False)

        if op in ("parameter", "variable"):
            sym_id = expr["id"]
            if sym_id not in symbols:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-01",
                    "MIR_SYMBOL",
                    f"Unknown {op} symbol {sym_id!r}",
                    f"{ptr}/id",
                )
                return _StaticExprInfo(unit=None, depends_on_var=(op == "variable"))
            actual_kind = symbols[sym_id][0]
            if actual_kind != op:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-01",
                    "MIR_SYMBOL",
                    f"Symbol {sym_id!r} is a {actual_kind}, referenced as {op}",
                    f"{ptr}/id",
                )
                return _StaticExprInfo(unit=None, depends_on_var=(op == "variable"))

            expected_axes = param_axes[sym_id] if op == "parameter" else var_axes[sym_id]
            indices = expr["indices"]
            if len(indices) != len(expected_axes):
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-03",
                    "MIR_INDEX_ARITY",
                    f"{op.capitalize()} {sym_id!r} expects {len(expected_axes)} index(es), got {len(indices)}",
                    f"{ptr}/indices",
                )
            else:
                for i_pos, (term, ax_type) in enumerate(zip(indices, expected_axes)):
                    t_ptr = f"{ptr}/indices/{i_pos}"
                    if "index" in term:
                        idx_name = term["index"]
                        if idx_name not in scope:
                            _add_issue(
                                issues,
                                rule_issues,
                                "MATH-04",
                                "MIR_INDEX_SCOPE",
                                f"Unbound index {idx_name!r}",
                                f"{t_ptr}/index",
                            )
                        elif scope[idx_name] != ax_type:
                            _add_issue(
                                issues,
                                rule_issues,
                                "MATH-05",
                                "MIR_INDEX_TYPE",
                                f"Index {idx_name!r} has atomic set {scope[idx_name]!r}, expected {ax_type!r}",
                                f"{t_ptr}/index",
                            )
                    else:
                        member = term["member"]
                        if ax_type in atomic_sets and member not in atomic_sets[ax_type]:
                            _add_issue(
                                issues,
                                rule_issues,
                                "MATH-05",
                                "MIR_INDEX_TYPE",
                                f"Literal member {member!r} is not in atomic set {ax_type!r}",
                                f"{t_ptr}/member",
                            )

            unit = param_units[sym_id] if op == "parameter" else var_units[sym_id]
            return _StaticExprInfo(unit=unit, depends_on_var=(op == "variable"))

        if op == "neg":
            return _check_expr_static(expr["arg"], scope, f"{ptr}/arg")

        if op == "add":
            infos = [
                _check_expr_static(arg, scope, f"{ptr}/args/{i}")
                for i, arg in enumerate(expr["args"])
            ]
            ref_unit: UnitVector | None = None
            dep = any(info.depends_on_var for info in infos)
            for i, info in enumerate(infos):
                if info.unit is None:
                    continue
                if ref_unit is None:
                    ref_unit = info.unit
                elif not units_equal(ref_unit, info.unit):
                    _add_issue(
                        issues,
                        rule_issues,
                        "DIM-02",
                        "MIR_UNIT_MISMATCH",
                        f"Addition operand unit {format_unit(info.unit)} does not match {format_unit(ref_unit)}",
                        f"{ptr}/args/{i}",
                    )
            return _StaticExprInfo(unit=ref_unit, depends_on_var=dep)

        if op == "mul":
            left_info = _check_expr_static(expr["left"], scope, f"{ptr}/left")
            right_info = _check_expr_static(expr["right"], scope, f"{ptr}/right")
            if left_info.depends_on_var and right_info.depends_on_var:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-07",
                    "MIR_NON_AFFINE",
                    "Product of two variable-dependent expressions is non-affine",
                    ptr,
                )
            unit = (
                mul_units(left_info.unit, right_info.unit)
                if left_info.unit is not None and right_info.unit is not None
                else None
            )
            return _StaticExprInfo(
                unit=unit,
                depends_on_var=(left_info.depends_on_var or right_info.depends_on_var),
            )

        if op == "div":
            left_info = _check_expr_static(expr["left"], scope, f"{ptr}/left")
            right_info = _check_expr_static(expr["right"], scope, f"{ptr}/right")
            if right_info.depends_on_var:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-07",
                    "MIR_NON_AFFINE",
                    "Divisor must not depend on decision variables",
                    f"{ptr}/right",
                )
            unit = (
                div_units(left_info.unit, right_info.unit)
                if left_info.unit is not None and right_info.unit is not None
                else None
            )
            return _StaticExprInfo(unit=unit, depends_on_var=left_info.depends_on_var)

        if op == "sum":
            new_scope, _, _ = _validate_binders([expr["over"]], f"{ptr}/over", scope)
            for w_idx, eq in enumerate(expr.get("where", [])):
                w_ptr = f"{ptr}/where/{w_idx}"
                lt, rt = eq["left"], eq["right"]
                l_is_idx = "index" in lt
                r_is_idx = "index" in rt
                if not l_is_idx and not r_is_idx:
                    _add_issue(
                        issues,
                        rule_issues,
                        "MATH-05",
                        "MIR_INDEX_TYPE",
                        "Filter equality must include at least one bound index name",
                        w_ptr,
                    )
                    continue
                l_type: str | None = None
                r_type: str | None = None
                if l_is_idx:
                    if lt["index"] not in new_scope:
                        _add_issue(
                            issues,
                            rule_issues,
                            "MATH-04",
                            "MIR_INDEX_SCOPE",
                            f"Unbound index {lt['index']!r} in sum.where",
                            f"{w_ptr}/left/index",
                        )
                    else:
                        l_type = new_scope[lt["index"]]
                if r_is_idx:
                    if rt["index"] not in new_scope:
                        _add_issue(
                            issues,
                            rule_issues,
                            "MATH-04",
                            "MIR_INDEX_SCOPE",
                            f"Unbound index {rt['index']!r} in sum.where",
                            f"{w_ptr}/right/index",
                        )
                    else:
                        r_type = new_scope[rt["index"]]
                if l_is_idx and r_is_idx and l_type is not None and r_type is not None:
                    if l_type != r_type:
                        _add_issue(
                            issues,
                            rule_issues,
                            "MATH-05",
                            "MIR_INDEX_TYPE",
                            f"Filter indices have incompatible atomic sets {l_type!r} and {r_type!r}",
                            w_ptr,
                        )
                elif l_is_idx and not r_is_idx and l_type is not None:
                    if l_type in atomic_sets and rt["member"] not in atomic_sets[l_type]:
                        _add_issue(
                            issues,
                            rule_issues,
                            "MATH-05",
                            "MIR_INDEX_TYPE",
                            f"Filter literal {rt['member']!r} is not in atomic set {l_type!r}",
                            f"{w_ptr}/right/member",
                        )
                elif r_is_idx and not l_is_idx and r_type is not None:
                    if r_type in atomic_sets and lt["member"] not in atomic_sets[r_type]:
                        _add_issue(
                            issues,
                            rule_issues,
                            "MATH-05",
                            "MIR_INDEX_TYPE",
                            f"Filter literal {lt['member']!r} is not in atomic set {r_type!r}",
                            f"{w_ptr}/left/member",
                        )

            return _check_expr_static(expr["body"], new_scope, f"{ptr}/body")

        raise AssertionError(f"Unexpected AST op after schema validation: {op!r}")

    # Static check variable bounds
    for idx, v in enumerate(doc["variables"]):
        v_scope = var_scopes[v["id"]]
        v_unit = var_units[v["id"]]
        for side in ("lower", "upper"):
            if side in v:
                b_ptr = f"/variables/{idx}/{side}"
                b_info = _check_expr_static(v[side], v_scope, b_ptr)
                if b_info.depends_on_var:
                    _add_issue(
                        issues,
                        rule_issues,
                        "MATH-07",
                        "MIR_BOUND_DEPENDENCY",
                        f"Variable {v['id']!r} {side} bound must not depend on decision variables",
                        b_ptr,
                    )
                if b_info.unit is not None and not units_equal(b_info.unit, v_unit):
                    _add_issue(
                        issues,
                        rule_issues,
                        "DIM-02",
                        "MIR_UNIT_MISMATCH",
                        f"Variable {v['id']!r} {side} bound unit {format_unit(b_info.unit)} does not match variable unit {format_unit(v_unit)}",
                        b_ptr,
                    )

    # Static check constraints
    con_units: dict[str, UnitVector] = {}
    con_scopes: dict[str, dict[str, str]] = {}
    for idx, c in enumerate(doc["constraints"]):
        c_scope, _, _ = _validate_binders(c["for_each"], f"/constraints/{idx}/for_each", {})
        con_scopes[c["id"]] = c_scope
        l_info = _check_expr_static(c["left"], c_scope, f"/constraints/{idx}/left")
        r_info = _check_expr_static(c["right"], c_scope, f"/constraints/{idx}/right")
        if l_info.unit is not None and r_info.unit is not None and not units_equal(l_info.unit, r_info.unit):
            _add_issue(
                issues,
                rule_issues,
                "DIM-02",
                "MIR_UNIT_MISMATCH",
                f"Constraint {c['id']!r} left unit {format_unit(l_info.unit)} does not match right unit {format_unit(r_info.unit)}",
                f"/constraints/{idx}",
            )
        con_units[c["id"]] = l_info.unit if l_info.unit is not None else {}

    # Static check objective
    obj_info = _check_expr_static(doc["objective"]["expression"], {}, "/objective/expression")
    obj_unit = obj_info.unit if obj_info.unit is not None else {}

    # If any static MATH-01..07 or DIM-01..02 failed, do not attempt instantiation
    if issues:
        return AnalysisResult(valid=False, instance=None, issues=issues, rule_issues=rule_issues)

    # --- MATH-08: Exact rational instantiation ---
    def _resolve_term(term: dict[str, Any], env: dict[str, str]) -> str:
        return env[term["index"]] if "index" in term else term["member"]

    def _eval_affine(expr: dict[str, Any], env: dict[str, str], ptr: str) -> AffineExpr | None:
        op = expr["op"]
        if op == "literal":
            return AffineExpr(constant=parse_rational(expr["value"]))

        if op == "parameter":
            pid = expr["id"]
            key = tuple(_resolve_term(t, env) for t in expr["indices"])
            if key not in param_values[pid]:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-08",
                    "MIR_INDEX_SUPPORT",
                    f"Parameter {pid!r} has no value for tuple {list(key)}",
                    ptr,
                )
                return None
            return AffineExpr(constant=param_values[pid][key])

        if op == "variable":
            vid = expr["id"]
            key = tuple(_resolve_term(t, env) for t in expr["indices"])
            if key not in var_support[vid]:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-08",
                    "MIR_INDEX_SUPPORT",
                    f"Variable {vid!r} is not declared for tuple {list(key)}",
                    ptr,
                )
                return None
            return AffineExpr.from_parts(Fraction(0), {(vid, key): Fraction(1)})

        if op == "neg":
            val = _eval_affine(expr["arg"], env, f"{ptr}/arg")
            return -val if val is not None else None

        if op == "add":
            acc = AffineExpr()
            for i, arg in enumerate(expr["args"]):
                val = _eval_affine(arg, env, f"{ptr}/args/{i}")
                if val is None:
                    return None
                acc = acc + val
            return acc

        if op == "mul":
            left = _eval_affine(expr["left"], env, f"{ptr}/left")
            right = _eval_affine(expr["right"], env, f"{ptr}/right")
            if left is None or right is None:
                return None
            if left.is_constant():
                return right.scale(left.constant)
            if right.is_constant():
                return left.scale(right.constant)
            _add_issue(
                issues,
                rule_issues,
                "MATH-07",
                "MIR_NON_AFFINE",
                "Non-affine product encountered during instantiation",
                ptr,
            )
            return None

        if op == "div":
            left = _eval_affine(expr["left"], env, f"{ptr}/left")
            right = _eval_affine(expr["right"], env, f"{ptr}/right")
            if left is None or right is None:
                return None
            if not right.is_constant():
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-07",
                    "MIR_NON_AFFINE",
                    "Variable-dependent divisor encountered during instantiation",
                    f"{ptr}/right",
                )
                return None
            if right.constant == 0:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-08",
                    "MIR_ZERO_DIVISOR",
                    "Division by zero in evaluated expression",
                    f"{ptr}/right",
                )
                return None
            return left.scale(Fraction(1, 1) / right.constant)

        if op == "sum":
            binder = expr["over"]
            members = set_members[binder["set"]]
            names = binder["as"]
            where = expr.get("where", [])
            const_acc = Fraction(0)
            coeff_acc: dict[VarCoord, Fraction] = {}
            for tup in members:
                sub_env = dict(env)
                sub_env.update(zip(names, tup))
                if all(
                    _resolve_term(eq["left"], sub_env) == _resolve_term(eq["right"], sub_env)
                    for eq in where
                ):
                    val = _eval_affine(expr["body"], sub_env, f"{ptr}/body")
                    if val is None:
                        return None
                    const_acc += val.constant
                    for coord, coeff in val.coeffs:
                        coeff_acc[coord] = coeff_acc.get(coord, Fraction(0)) + coeff
            return AffineExpr.from_parts(const_acc, coeff_acc)

        raise AssertionError(f"Unexpected op: {op!r}")

    # Instantiate variables and bounds
    canonical_vars: dict[VarCoord, CanonicalVariable] = {}
    for idx, v in enumerate(doc["variables"]):
        vid = v["id"]
        v_unit = var_units[vid]
        for env, key in _expand_binders(v["for_each"]):
            low_val: Fraction | None = None
            up_val: Fraction | None = None
            if "lower" in v:
                low_aff = _eval_affine(v["lower"], env, f"/variables/{idx}/lower")
                if low_aff is not None:
                    low_val = low_aff.constant
            if "upper" in v:
                up_aff = _eval_affine(v["upper"], env, f"/variables/{idx}/upper")
                if up_aff is not None:
                    up_val = up_aff.constant
            if low_val is not None and up_val is not None and low_val > up_val:
                _add_issue(
                    issues,
                    rule_issues,
                    "MATH-08",
                    "MIR_BOUND_ORDER",
                    f"Variable {vid!r} at key {list(key)} has lower bound {format_rational(low_val)} > upper bound {format_rational(up_val)}",
                    f"/variables/{idx}",
                )
            canonical_vars[(vid, key)] = CanonicalVariable(
                id=vid,
                key=key,
                domain=v["domain"],
                unit=v_unit,
                lower=low_val,
                upper=up_val,
            )

    # Instantiate constraints
    canonical_cons: list[CanonicalConstraint] = []
    for idx, c in enumerate(doc["constraints"]):
        cid = c["id"]
        c_unit = con_units[cid]
        for env, key in _expand_binders(c["for_each"]):
            left_aff = _eval_affine(c["left"], env, f"/constraints/{idx}/left")
            right_aff = _eval_affine(c["right"], env, f"/constraints/{idx}/right")
            if left_aff is None or right_aff is None:
                continue
            canonical_cons.append(
                CanonicalConstraint(
                    id=cid,
                    key=key,
                    relation=c["relation"],
                    expr=left_aff - right_aff,
                    unit=c_unit,
                )
            )

    # Instantiate objective
    obj_aff = _eval_affine(doc["objective"]["expression"], {}, "/objective/expression")

    if issues or obj_aff is None:
        return AnalysisResult(valid=False, instance=None, issues=issues, rule_issues=rule_issues)

    # Derive model class from instantiated coordinates
    domains = {var.domain for var in canonical_vars.values()}
    has_real = "real" in domains
    has_discrete = ("integer" in domains) or ("binary" in domains)
    if not domains or (has_real and not has_discrete):
        model_class = ModelClass.LP
    elif has_discrete and not has_real:
        model_class = ModelClass.IP
    else:
        model_class = ModelClass.MILP

    instance = CanonicalInstance(
        model_id=doc["model_id"],
        mir_version=doc["mir_version"],
        model_class=model_class,
        base_units=tuple(doc["base_units"]),
        sets=set_members,
        set_axes=set_axes,
        parameters=param_values,
        parameter_units=param_units,
        variable_decls=vars_by_id,
        variables=canonical_vars,
        constraints=canonical_cons,
        objective=CanonicalObjective(
            id=doc["objective"]["id"],
            sense=doc["objective"]["sense"],
            expr=obj_aff,
            unit=obj_unit,
        ),
    )
    return AnalysisResult(valid=True, instance=instance, issues=[], rule_issues=rule_issues)
