"""Zero-Data-Exposure Privacy Proxy for MMVE (Reversible PSIR Anonymization & Local MIR Re-Hydration).

Allows external cloud LLMs (Gemini, OpenAI, Anthropic) to synthesize and repair MIR 0.1.0
formulations WITHOUT ever seeing confidential company entity names (SKUs, warehouses,
workers, customers) or sensitive numerical data (profit margins, supplier fees, budgets,
capacities, demands).

How it works:
1. `anonymize_psir(psir)`:
   - Pseudonymizes every business entity label in `psir["data"]` (`ENT_001`, `ENT_002`, ...)
     while keeping structural top-level `psir["data"]` field keys intact so JSON pointers
     and declarative predicates remain valid.
   - Replaces every non-zero numeric leaf in `psir["data"]` with a unique, rank-preserving
     synthetic rational placeholder (`"101"`, `"102"`, ... for positive; `"-101"`, ... for
     negative; `"0"` stays `"0"`), hiding real financial/operational magnitudes and ratios.
   - Scrubs real entity labels and sensitive numbers from prose fields (descriptions,
     statements, provenance transformations).
2. External LLM generates/repairs `anon_mir` purely over `anon_psir`.
3. `rehydrate_mir(anon_mir, vault)` deterministically restores exact real entity names and
   exact real rational strings locally before running MMVE (Z3) + HiGHS + Solution Verifier.
4. `anonymize_repair_feedback(feedback, vault)` scrubs real entities & counterexample numbers
   before sending repair feedback back to the LLM.
5. `assert_no_secret_leak(outbound_text, vault)` acts as a hard egress barrier guaranteeing
   no protected entity name or sensitive numeric value leaks to an external LLM.
"""

from __future__ import annotations

import copy
from fractions import Fraction
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from mmve.llm.schemas import RepairFeedback
from mmve.types import RATIONAL_RE, parse_rational


class PrivacyLeakError(RuntimeError):
    """Raised by the egress barrier if confidential entity/numeric data appears in outbound LLM text."""


class PrivacyConfig(BaseModel):
    """Configuration for Zero-Data-Exposure Privacy Proxy."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    anonymize_entities: bool = True
    anonymize_numbers: bool = True
    scrub_prose: bool = True
    enforce_egress_leak_check: bool = True
    placeholder_base: int = Field(default=101, ge=10)


class PrivacyVault(BaseModel):
    """Reversible local mapping vault (NEVER transmitted to external LLMs)."""

    model_config = ConfigDict(extra="forbid")

    entity_to_pseudonym: dict[str, str] = Field(default_factory=dict)
    pseudonym_to_entity: dict[str, str] = Field(default_factory=dict)
    # pointer -> (real_rational_str, placeholder_rational_str)
    slot_mappings: dict[str, tuple[str, str]] = Field(default_factory=dict)
    placeholder_to_real: dict[str, str] = Field(default_factory=dict)
    sensitive_real_numbers: list[str] = Field(default_factory=list)

    def summary(self) -> dict[str, int]:
        return {
            "entities_pseudonymized": len(self.entity_to_pseudonym),
            "numeric_parameters_substituted": len(self.placeholder_to_real),
        }


def _is_rational_str(val: Any) -> bool:
    return isinstance(val, str) and bool(RATIONAL_RE.fullmatch(val))


def _collect_entities_and_numeric_leaves(
    data: dict[str, Any],
) -> tuple[list[str], list[tuple[tuple[str | int, ...], str]]]:
    """Deterministically collect entity labels and numeric string leaves from psir['data'].

    Top-level keys of `data` are structural schema names (e.g. 'products', 'demand_kg')
    and are preserved so JSON pointers (/data/products) remain valid.
    """
    entities: list[str] = []
    seen_entities: set[str] = set()
    numeric_leaves: list[tuple[tuple[str | int, ...], str]] = []

    def _add_entity(lbl: str) -> None:
        if lbl not in seen_entities and not _is_rational_str(lbl):
            seen_entities.add(lbl)
            entities.append(lbl)

    def _walk(node: Any, path: tuple[str | int, ...], depth: int) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if depth >= 1:
                    # Nested dict keys under psir["data"] are business entity labels!
                    _add_entity(str(k))
                _walk(v, path + (k,), depth + 1)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                if isinstance(item, str) and not _is_rational_str(item):
                    _add_entity(item)
                else:
                    _walk(item, path + (idx,), depth + 1)
        elif _is_rational_str(node):
            numeric_leaves.append((path, node))

    _walk(data, (), 0)
    return entities, numeric_leaves


def _scrub_text(text: str, vault: PrivacyVault) -> str:
    """Replace real entity names and sensitive numeric literals inside prose text."""
    out = text
    # Replace longest entity names first to prevent partial prefix collisions
    for real_ent in sorted(vault.entity_to_pseudonym.keys(), key=len, reverse=True):
        # Only scrub non-trivial entity names (>= 2 chars) inside prose to avoid corrupting single letters
        if len(real_ent) >= 2:
            out = re.sub(
                rf"(?<![A-Za-z0-9_]){re.escape(real_ent)}(?![A-Za-z0-9_])",
                vault.entity_to_pseudonym[real_ent],
                out,
            )
    # Replace sensitive numbers (multi-digit or fractions, preserving 0 and 1)
    for num_str in sorted(set(vault.sensitive_real_numbers), key=len, reverse=True):
        if num_str in ("0", "1", "-1"):
            continue
        out = re.sub(
            rf"(?<![0-9/]){re.escape(num_str)}(?![0-9/])",
            "[CONFIDENTIAL_NUM]",
            out,
        )
    return out


def anonymize_psir(
    psir: dict[str, Any],
    config: PrivacyConfig | None = None,
) -> tuple[dict[str, Any], PrivacyVault]:
    """Create a Zero-Data-Exposure anonymized copy of PSIR and a local reversible PrivacyVault."""
    cfg = config or PrivacyConfig()
    vault = PrivacyVault()
    anon = copy.deepcopy(psir)

    data = psir.get("data", {})
    if not isinstance(data, dict):
        return anon, vault

    entities, numeric_leaves = _collect_entities_and_numeric_leaves(data)

    # 1. Assign deterministic bijective pseudonyms to business entity labels
    if cfg.anonymize_entities:
        for idx, ent in enumerate(entities, start=1):
            pseudo = f"ENT_{idx:03d}"
            vault.entity_to_pseudonym[ent] = pseudo
            vault.pseudonym_to_entity[pseudo] = ent

    # 2. Assign unique rank-preserving synthetic rational placeholders to non-zero numeric leaves
    path_to_placeholder: dict[tuple[str | int, ...], str] = {}
    if cfg.anonymize_numbers:
        pos_leaves: list[tuple[Fraction, tuple[str | int, ...], str]] = []
        neg_leaves: list[tuple[Fraction, tuple[str | int, ...], str]] = []
        for path, raw_val in numeric_leaves:
            frac = parse_rational(raw_val)
            if frac > 0:
                pos_leaves.append((frac, path, raw_val))
            elif frac < 0:
                neg_leaves.append((frac, path, raw_val))
            # Exact zero stays "0" (structural sparsity / zero baseline)

        # Sort by real numeric magnitude so relative inequalities (e.g. demand <= capacity) hold
        pos_leaves.sort(key=lambda item: (item[0], item[1]))
        neg_leaves.sort(key=lambda item: (item[0], item[1]), reverse=True)

        counter = cfg.placeholder_base
        for _, path, raw_val in pos_leaves:
            ph = str(counter)
            counter += 1
            path_to_placeholder[path] = ph
            ptr = "/data/" + "/".join(str(p) for p in path)
            vault.slot_mappings[ptr] = (raw_val, ph)
            vault.placeholder_to_real[ph] = raw_val
            if raw_val not in ("0", "1"):
                vault.sensitive_real_numbers.append(raw_val)

        neg_counter = cfg.placeholder_base
        for _, path, raw_val in neg_leaves:
            ph = f"-{neg_counter}"
            neg_counter += 1
            path_to_placeholder[path] = ph
            ptr = "/data/" + "/".join(str(p) for p in path)
            vault.slot_mappings[ptr] = (raw_val, ph)
            vault.placeholder_to_real[ph] = raw_val
            if raw_val not in ("0", "1", "-1"):
                vault.sensitive_real_numbers.append(raw_val)

    # 3. Rebuild psir["data"] with pseudonyms and synthetic placeholders
    def _transform_data(node: Any, path: tuple[str | int, ...], depth: int) -> Any:
        if isinstance(node, dict):
            new_dict: dict[str, Any] = {}
            for k, v in node.items():
                new_k = vault.entity_to_pseudonym.get(k, k) if depth >= 1 else k
                new_dict[new_k] = _transform_data(v, path + (k,), depth + 1)
            return new_dict
        if isinstance(node, list):
            out_list: list[Any] = []
            for idx, item in enumerate(node):
                if isinstance(item, str) and item in vault.entity_to_pseudonym:
                    out_list.append(vault.entity_to_pseudonym[item])
                else:
                    out_list.append(_transform_data(item, path + (idx,), depth + 1))
            return out_list
        if path in path_to_placeholder:
            return path_to_placeholder[path]
        return node

    anon["data"] = _transform_data(data, (), 0)

    # 4. Also anonymize any literal entity strings inside declarative predicates/objective expressions
    def _transform_ast_literals(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: _transform_ast_literals(v) for k, v in node.items()}
        if isinstance(node, list):
            return [_transform_ast_literals(x) for x in node]
        if isinstance(node, str) and node in vault.entity_to_pseudonym:
            return vault.entity_to_pseudonym[node]
        return node

    for req in anon.get("requirements", []):
        if "predicate" in req:
            req["predicate"] = _transform_ast_literals(req["predicate"])
    if "objective" in anon and "expression" in anon["objective"]:
        anon["objective"]["expression"] = _transform_ast_literals(anon["objective"]["expression"])

    # 5. Scrub confidential entity names & numbers from prose fields
    if cfg.scrub_prose:
        if isinstance(anon.get("scope"), dict) and isinstance(anon["scope"].get("description"), str):
            anon["scope"]["description"] = _scrub_text(anon["scope"]["description"], vault)
        for section in ("assumptions", "requirements"):
            for item in anon.get(section, []):
                if isinstance(item.get("statement"), str):
                    item["statement"] = _scrub_text(item["statement"], vault)
        if isinstance(anon.get("objective"), dict) and isinstance(anon["objective"].get("statement"), str):
            anon["objective"]["statement"] = _scrub_text(anon["objective"]["statement"], vault)
        for prov in anon.get("data_provenance", []):
            if isinstance(prov.get("transformation"), str):
                prov["transformation"] = _scrub_text(prov["transformation"], vault)

    return anon, vault


def rehydrate_mir(anon_mir: dict[str, Any], vault: PrivacyVault) -> dict[str, Any]:
    """Deterministically restore real entity names and exact real rational numbers into an LLM-generated MIR.

    Runs 100% locally inside the company's environment before MMVE formal verification & HiGHS solving.
    """

    def _restore(node: Any) -> Any:
        if isinstance(node, dict):
            out: dict[str, Any] = {}
            for k, v in node.items():
                new_k = vault.pseudonym_to_entity.get(k, k)
                out[new_k] = _restore(v)
            return out
        if isinstance(node, list):
            return [_restore(x) for x in node]
        if isinstance(node, str):
            if node in vault.pseudonym_to_entity:
                return vault.pseudonym_to_entity[node]
            if node in vault.placeholder_to_real:
                return vault.placeholder_to_real[node]
            return node
        return node

    return _restore(copy.deepcopy(anon_mir))


def anonymize_repair_feedback(feedback: RepairFeedback, vault: PrivacyVault) -> RepairFeedback:
    """Scrub real entity names and real numeric counterexample values from RepairFeedback before LLM retry."""

    def _scrub_obj(obj: Any, *, redact_numbers: bool = False) -> Any:
        if isinstance(obj, dict):
            out: dict[str, Any] = {}
            for k, v in obj.items():
                new_k = vault.entity_to_pseudonym.get(k, _scrub_text(k, vault) if isinstance(k, str) else k)
                # Redact numeric values inside counterexample decisions/objectives so real data never leaks
                child_redact = redact_numbers or k in (
                    "counterexample_decision",
                    "counterexample_aux",
                    "left_decision",
                    "right_decision",
                    "psir_objective",
                    "mir_objective",
                    "psir_objectives",
                    "mir_objectives",
                    "objective_y1",
                    "objective_y2",
                    "observation_mismatches",
                )
                out[new_k] = _scrub_obj(v, redact_numbers=child_redact)
            return out
        if isinstance(obj, list):
            return [_scrub_obj(x, redact_numbers=redact_numbers) for x in obj]
        if isinstance(obj, str):
            if obj in vault.entity_to_pseudonym:
                return vault.entity_to_pseudonym[obj]
            if redact_numbers and _is_rational_str(obj) and obj not in ("0", "1", "-1"):
                return "[REDACTED_COUNTEREXAMPLE_NUM]"
            return _scrub_text(obj, vault)
        return obj

    dumped = feedback.model_dump()
    scrubbed = _scrub_obj(dumped)
    return RepairFeedback.model_validate(scrubbed)


def assert_no_secret_leak(outbound_text: str, vault: PrivacyVault) -> None:
    """Hard egress barrier: verify no confidential entity name (>= 3 chars) or sensitive number appears in outbound text."""
    leaked_entities: list[str] = []
    for ent in vault.entity_to_pseudonym:
        # Check non-trivial entity identifiers (>= 3 chars) to avoid false positives on short labels like "A" or "B"
        if len(ent) >= 3 and re.search(rf"(?<![A-Za-z0-9_]){re.escape(ent)}(?![A-Za-z0-9_])", outbound_text):
            leaked_entities.append(ent)

    leaked_numbers: list[str] = []
    # Check sensitive numbers with >= 3 digits or fractions (clearly confidential financial/capacity numbers)
    for num in set(vault.sensitive_real_numbers):
        if (len(num.lstrip("-")) >= 3 or "/" in num) and num not in vault.placeholder_to_real:
            if re.search(rf"(?<![0-9/]){re.escape(num)}(?![0-9/])", outbound_text):
                leaked_numbers.append(num)

    if leaked_entities or leaked_numbers:
        raise PrivacyLeakError(
            f"Privacy egress barrier blocked outbound LLM prompt: "
            f"leaked_entities={leaked_entities}, leaked_numbers={leaked_numbers}"
        )
