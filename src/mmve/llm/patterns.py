"""Verified LP/IP/MILP formulation pattern library for pattern-guided MIR 0.1.0 generation.

Provides deterministic retrieval of structural MIR patterns (big-M activation,
sparse support zero_outside_support, flow balance, knapsack/binary selection,
and epigraph absolute-deviation linearization) to anchor LLM generation without
hardcoding problem instances.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any


@dataclass(frozen=True)
class ModelingPattern:
    """One verified MIR 0.1.0 modeling pattern for prompt guidance."""

    pattern_id: str
    title: str
    tags: tuple[str, ...]
    when_to_use: str
    mir_guidance: str


PATTERN_LIBRARY: tuple[ModelingPattern, ...] = (
    ModelingPattern(
        pattern_id="LP-RESOURCE-ALLOC",
        title="Continuous Resource Allocation (LP)",
        tags=("lp", "total_map", "continuous", "sum", "capacity"),
        when_to_use="1D continuous decision variables with upper/lower bounds and linear resource sums.",
        mir_guidance=(
            "Declare atomic set for items and resources; use domain='real' with explicit lower/upper "
            "expressions; represent resource consumption via sum over items of mul(param, var) <= capacity; "
            "map total_map fields with mode='direct'."
        ),
    ),
    ModelingPattern(
        pattern_id="IP-BINARY-SPARSE-SUPPORT",
        title="Binary Assignment on Sparse Eligible Pairs (zero_outside_support)",
        tags=("ip", "binary", "sparse_tuple", "in_allowed", "zero_outside_support"),
        when_to_use="2D sparse_tuple decisions where only allowed tuples from a table may be non-zero.",
        mir_guidance=(
            "Declare a tuple set with axes=[set1, set2] containing ONLY allowed pairs; declare binary "
            "variable indexed over that tuple set; map with mode='zero_outside_support' so excluded pairs "
            "are guaranteed zero without redundant variables; sum over the tuple set filtered by index equality "
            "or over axis sets using 'where' / tuple bindings."
        ),
    ),
    ModelingPattern(
        pattern_id="MILP-BIGM-ACTIVATION",
        title="Fixed-Charge / Indicator Activation (implies -> big-M MILP)",
        tags=("milp", "implies", "binary", "fixed_charge", "big_m"),
        when_to_use="Business rule of form 'if open == 0 then flow/order == 0' with known finite upper capacity M.",
        mir_guidance=(
            "Linearize (open[i] == 0 => qty[i] == 0) using tight exact capacity M[i]: "
            "qty[i] <= mul(capacity[i], open[i]) where open[i] has domain='binary' and qty[i] >= 0. "
            "Do NOT choose an arbitrary huge M that disagrees with capacity bounds; verify qty[i] <= capacity[i] "
            "still holds when open[i] = 1."
        ),
    ),
    ModelingPattern(
        pattern_id="MILP-STATE-RECURRENCE",
        title="Sequential Balance / Derived Observation (stock/state equations)",
        tags=("observations", "recurrence", "balance", "derived_observation"),
        when_to_use="PSIR defines sequential observations (e.g., end-of-period stock = prev_stock + order - demand).",
        mir_guidance=(
            "Introduce a state variable (e.g. stock[t] >= 0) mapped with mode='derived_observation' to the PSIR "
            "observation ID; write exact equality constraints for the first period (initial_stock + order[p1] - demand[p1] == stock[p1]) "
            "and subsequent period pairs via an ordered transition tuple set."
        ),
    ),
    ModelingPattern(
        pattern_id="LP-TRANSPORTATION-FLOW",
        title="2D Transportation / Supply-Demand Network Flow",
        tags=("lp", "sparse_tuple", "2d", "transportation", "supply", "demand"),
        when_to_use="2D decisions ship[origin, dest] >= 0 with supply upper bounds per origin and demand lower bounds per destination.",
        mir_guidance=(
            "Declare atomic sets for origins and destinations; declare decision variable with for_each over "
            "[origins, destinations] (or tuple set of routes), domain='real', lower='0'; express supply via "
            "sum over destinations <= supply[o] and demand via sum over origins >= demand[d]; map sparse_tuple "
            "with mode='direct' (if all pairs included) or 'zero_outside_support' (if subset of routes)."
        ),
    ),
    ModelingPattern(
        pattern_id="IP-KNAPSACK-SELECTION",
        title="Binary / General Integer Selection (Knapsack / Batching)",
        tags=("ip", "binary", "integer", "knapsack", "selection"),
        when_to_use="Binary (0/1) or general integer (is_int) selection of items subject to budget/weight/capacity.",
        mir_guidance=(
            "Use domain='binary' for 0/1 item selection or domain='integer' with lower='0' for batch counts; "
            "ensure all constraint and objective units match base_units consistently."
        ),
    ),
    ModelingPattern(
        pattern_id="LP-EPIGRAPH-ABS",
        title="Epigraph Linearization for Absolute Value Objective (Regime 2)",
        tags=("epigraph", "abs", "auxiliary"),
        when_to_use="PSIR objective minimizes |expr| (contains 'abs' operator).",
        mir_guidance=(
            "Introduce scalar auxiliary variable t (domain='real', mapped with mode='auxiliary'), set "
            "objective_regime='epigraph', add constraints t >= expr and t >= -expr, and minimize t."
        ),
    ),
)


def _walk_ops(node: Any) -> set[str]:
    ops: set[str] = set()
    if isinstance(node, dict):
        if "op" in node and isinstance(node["op"], str):
            ops.add(node["op"])
        for v in node.values():
            ops.update(_walk_ops(v))
    elif isinstance(node, list):
        for item in node:
            ops.update(_walk_ops(item))
    return ops


def select_relevant_patterns(psir: dict[str, Any], *, max_patterns: int = 3) -> list[ModelingPattern]:
    """Deterministically select the most relevant verified MIR modeling patterns for a PSIR."""
    ops = _walk_ops(psir.get("requirements", [])) | _walk_ops(psir.get("objective", {}))
    shapes = {f.get("shape", "") for f in psir.get("decision_space", [])}
    max_axes = max((len(f.get("axes", [])) for f in psir.get("decision_space", [])), default=1)
    has_obs = bool(psir.get("observations"))
    text_blob = json.dumps(
        {
            "contract": psir.get("contract"),
            "reqs": [r.get("statement", "") for r in psir.get("requirements", [])],
        }
    ).lower()

    scored: list[tuple[int, int, ModelingPattern]] = []
    for idx, pat in enumerate(PATTERN_LIBRARY):
        score = 0
        if pat.pattern_id == "LP-EPIGRAPH-ABS" and "abs" in ops:
            score += 10
        if pat.pattern_id == "MILP-BIGM-ACTIVATION" and ("implies" in ops or "slot" in text_blob or "open" in text_blob):
            score += 8
        if pat.pattern_id == "MILP-STATE-RECURRENCE" and has_obs:
            score += 9
        if pat.pattern_id == "IP-BINARY-SPARSE-SUPPORT" and ("in_allowed" in ops or ("sparse_tuple" in shapes and "is_binary" in ops)):
            score += 8
        if pat.pattern_id == "LP-TRANSPORTATION-FLOW" and ("sparse_tuple" in shapes and max_axes >= 2 and "in_allowed" not in ops):
            score += 8
        if pat.pattern_id == "IP-KNAPSACK-SELECTION" and (("is_binary" in ops or "is_int" in ops) and "implies" not in ops):
            score += 7
        if pat.pattern_id == "LP-RESOURCE-ALLOC" and ("total_map" in shapes and "is_binary" not in ops and "is_int" not in ops):
            score += 6
        if score > 0:
            scored.append((score, -idx, pat))

    scored.sort(reverse=True)
    selected = [p for _, _, p in scored[:max_patterns]]
    if not selected:
        selected = [PATTERN_LIBRARY[0]]
    return selected


def format_patterns_for_prompt(patterns: list[ModelingPattern]) -> str:
    """Format selected modeling patterns as concise prompt guidance."""
    if not patterns:
        return "None."
    lines: list[str] = []
    for p in patterns:
        lines.append(f"- [{p.pattern_id}] {p.title}: {p.mir_guidance}")
    return "\n".join(lines)
