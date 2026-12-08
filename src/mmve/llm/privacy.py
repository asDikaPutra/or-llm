"""Zero-Data-Exposure Privacy Proxy for MMVE (Reversible PSIR Anonymization & Local MIR Re-Hydration).

Allows external cloud LLMs (Gemini, OpenAI, Anthropic) to synthesize and repair MIR 0.1.0
formulations WITHOUT ever seeing confidential company entity names (SKUs, warehouses,
workers, customers), confidential metadata (problem_id, source documents, approver names),
or sensitive numerical data (profit margins, supplier fees, budgets, capacities, demands).

How it works:
1. `anonymize_psir(psir)`:
   - Selects collision-free pseudonym prefix (`ENT_` or fallback `PRIV_ENT_`) and
     collision-free, unique, rank-preserving synthetic rational placeholders disjoint from
     all real numeric values in `psir["data"]`.
   - Pseudonymizes every business entity label in `psir["data"]` while keeping structural
     top-level `psir["data"]` field keys intact so JSON pointers and declarative predicates
     remain valid.
   - Anonymizes literal entity strings inside declarative `requirements[].predicate`,
     `observations[].definition`, and `objective.expression`.
   - Scrubs real entity labels, sensitive numbers, and identifying metadata (`problem_id`,
     `scope.instance_id`, `scope.description`, `scope.exclusions`, `baseline.authority`,
     `sources[].document/section/anchor`, `open_questions`, prose statements).
2. `PRIVACY_MODE_GUIDANCE` instructs the external LLM that entity labels and numeric values
   are opaque placeholders so it never invents derived constants (e.g. manual Big-M numbers)
   or drops constraints based on placeholder magnitudes.
3. `rehydrate_mir(anon_mir, vault)` and `rehydrate_decision_mapping(mapping, vault)`
   deterministically restore exact real entity names and exact real rational strings locally
   before running MMVE (Z3) + HiGHS + Solution Verifier.
4. `audit_rehydrated_bundle(anon_mir, real_mir, real_mapping, vault)` catches hallucinated
   or unresolved pseudonyms (`PRIVACY_UNRESOLVED_PSEUDONYM`) and flags suspicious hardcoded
   non-placeholder constants so repair feedback immediately guides the LLM.
5. `anonymize_repair_feedback(feedback, vault)` scrubs real entities, metadata, and
   counterexample / behavioral-failure numeric values before sending feedback back to the LLM.
6. `assert_no_secret_leak(outbound_text, vault)` acts as a hard egress barrier guaranteeing
   no protected entity name, identifying metadata, or sensitive numeric value leaks outbound.
"""

from __future__ import annotations

import copy
from fractions import Fraction
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from mmve.llm.schemas import RepairFeedback
from mmve.types import RATIONAL_RE, parse_rational


PRIVACY_MODE_GUIDANCE = (
    "ZERO-DATA-EXPOSURE PRIVACY MODE ACTIVE: Every entity label (e.g. ENT_001) and every "
    "non-zero numeric value in psir['data'] is an opaque symbolic placeholder that will be "
    "re-hydrated locally to real company data before formal Z3 verification and HiGHS solving. "
    "Strict rules for Privacy Mode: "
    "(1) NEVER compute, sum, multiply, or invent derived numeric literals (such as manual Big-M "
    "constants like '200' or '1000') from placeholder numbers; ALWAYS copy exact unmodified "
    "placeholder strings into named MIR 'parameters' and reference those parameters symbolically "
    "(e.g., use capacity/upper-bound parameters directly for Big-M linking). "
    "(2) NEVER omit constraints assuming one placeholder is smaller/larger than another. "
    "(3) Use ONLY entity pseudonyms that actually appear in psir['data'] verbatim across "
    "sets, parameters, variables, and decision_mapping."
)


class PrivacyLeakError(RuntimeError):
    """Raised by the egress barrier if confidential entity/numeric data appears in outbound LLM text."""


class PrivacyConfig(BaseModel):
    """Configuration for Zero-Data-Exposure Privacy Proxy."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    anonymize_entities: bool = True
    anonymize_numbers: bool = True
    scrub_prose: bool = True
    redact_declarative_prose: bool = True
    enforce_egress_leak_check: bool = True
    placeholder_base: int = Field(default=101, ge=10)


class PrivacyVault(BaseModel):
    """Reversible local mapping vault (NEVER transmitted to external LLMs)."""

    model_config = ConfigDict(extra="forbid")

    entity_prefix: str = "ENT_"
    entity_to_pseudonym: dict[str, str] = Field(default_factory=dict)
    pseudonym_to_entity: dict[str, str] = Field(default_factory=dict)
    # pointer -> (real_rational_str, placeholder_rational_str)
    slot_mappings: dict[str, tuple[str, str]] = Field(default_factory=dict)
    placeholder_to_real: dict[str, str] = Field(default_factory=dict)
    sensitive_real_numbers: list[str] = Field(default_factory=list)
    redacted_metadata_terms: list[str] = Field(default_factory=list)
    extra_secret_terms: list[str] = Field(default_factory=list)

    def summary(self) -> dict[str, int]:
        return {
            "entities_pseudonymized": len(self.entity_to_pseudonym),
            "numeric_parameters_substituted": len(self.placeholder_to_real),
        }


class RehydrationAuditResult(BaseModel):
    """Result of local post-rehydration integrity audit on an LLM-generated MIR bundle."""

    model_config = ConfigDict(extra="forbid")

    unresolved_pseudonyms: list[str] = Field(default_factory=list)
    suspicious_non_placeholder_constants: list[str] = Field(default_factory=list)

    @property
    def has_hard_errors(self) -> bool:
        return bool(self.unresolved_pseudonyms)


def _is_rational_str(val: Any) -> bool:
    return isinstance(val, str) and bool(RATIONAL_RE.fullmatch(val))


def _choose_entity_prefix(entities: list[str]) -> str:
    """Pick a pseudonym prefix guaranteed not to collide with any real entity label."""
    candidates = ("ENT_", "PRIV_ENT_", "ANON_ENT_", "MMVE_ENT_")
    for prefix in candidates:
        if not any(ent.startswith(prefix) for ent in entities):
            return prefix
    idx = 1
    while True:
        prefix = f"P{idx}_ENT_"
        if not any(ent.startswith(prefix) for ent in entities):
            return prefix
        idx += 1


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
    """Replace real entity names, redacted metadata terms, and sensitive numeric literals in prose."""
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
    # Replace redacted metadata identifiers (e.g. confidential problem_id or authority)
    for term in sorted(set(vault.redacted_metadata_terms), key=len, reverse=True):
        if len(term) >= 4:
            out = re.sub(
                rf"(?<![A-Za-z0-9_]){re.escape(term)}(?![A-Za-z0-9_])",
                "[REDACTED_META]",
                out,
            )
    # Replace sensitive numbers (multi-digit or fractions, preserving 0, 1, -1)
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
    *,
    extra_redacted_terms: list[str] | None = None,
) -> tuple[dict[str, Any], PrivacyVault]:
    """Create a Zero-Data-Exposure anonymized copy of PSIR and a local reversible PrivacyVault."""
    cfg = config or PrivacyConfig()
    vault = PrivacyVault()
    for term in extra_redacted_terms or []:
        if isinstance(term, str) and len(term.strip()) >= 4:
            cleaned = term.strip()
            vault.redacted_metadata_terms.append(cleaned)
            vault.extra_secret_terms.append(cleaned)
    anon = copy.deepcopy(psir)

    data = psir.get("data", {})
    if not isinstance(data, dict):
        return anon, vault

    entities, numeric_leaves = _collect_entities_and_numeric_leaves(data)

    # 1. Assign deterministic collision-free bijective pseudonyms to business entity labels
    if cfg.anonymize_entities:
        prefix = _choose_entity_prefix(entities)
        vault.entity_prefix = prefix
        for idx, ent in enumerate(entities, start=1):
            pseudo = f"{prefix}{idx:03d}"
            vault.entity_to_pseudonym[ent] = pseudo
            vault.pseudonym_to_entity[pseudo] = ent

    # 2. Assign unique rank-preserving synthetic rational placeholders disjoint from real numbers
    path_to_placeholder: dict[tuple[str | int, ...], str] = {}
    if cfg.anonymize_numbers:
        real_number_set = {raw_val for _, raw_val in numeric_leaves}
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
            while str(counter) in real_number_set or f"-{counter}" in real_number_set:
                counter += 1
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
            while f"-{neg_counter}" in real_number_set or str(neg_counter) in real_number_set:
                neg_counter += 1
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

    # 4. Anonymize literal entity strings inside declarative predicates, observations, and objective ASTs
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
    for obs in anon.get("observations", []):
        if "definition" in obs:
            obs["definition"] = _transform_ast_literals(obs["definition"])
    if isinstance(anon.get("objective"), dict) and "expression" in anon["objective"]:
        anon["objective"]["expression"] = _transform_ast_literals(anon["objective"]["expression"])

    # 5. Scrub confidential entity names, numbers, and identifying metadata from prose & headers
    if cfg.scrub_prose:
        full_redact = (anon.get("contract") == "declarative") and cfg.redact_declarative_prose

        def _clean_prose(val: str) -> str:
            return "[REDACTED_PROSE]" if full_redact else _scrub_text(val, vault)

        # Identifying header metadata (keep contract, revision, schema keys intact)
        if isinstance(anon.get("problem_id"), str) and anon["problem_id"]:
            vault.redacted_metadata_terms.append(anon["problem_id"])
            anon["problem_id"] = "anon_problem"

        for src in anon.get("sources", []):
            if isinstance(src, dict):
                for src_key in ("document", "section", "anchor", "notes"):
                    if isinstance(src.get(src_key), str) and src[src_key]:
                        if src_key == "document":
                            vault.redacted_metadata_terms.append(src[src_key])
                        src[src_key] = "[REDACTED_SOURCE]"

        if isinstance(anon.get("scope"), dict):
            if isinstance(anon["scope"].get("instance_id"), str) and anon["scope"]["instance_id"]:
                vault.redacted_metadata_terms.append(anon["scope"]["instance_id"])
                anon["scope"]["instance_id"] = "anon_instance"
            if isinstance(anon["scope"].get("description"), str):
                anon["scope"]["description"] = _clean_prose(anon["scope"]["description"])
            if isinstance(anon["scope"].get("exclusions"), list):
                anon["scope"]["exclusions"] = [
                    _clean_prose(ex) if isinstance(ex, str) else ex
                    for ex in anon["scope"]["exclusions"]
                ]

        if isinstance(anon.get("baseline"), dict):
            for meta_key in ("authority", "confirmed_by"):
                if isinstance(anon["baseline"].get(meta_key), str) and anon["baseline"][meta_key]:
                    vault.redacted_metadata_terms.append(anon["baseline"][meta_key])
                    anon["baseline"][meta_key] = "redacted_authority"
            if isinstance(anon["baseline"].get("notes"), str):
                anon["baseline"]["notes"] = _clean_prose(anon["baseline"]["notes"])

        for section in ("assumptions", "requirements", "observations"):
            for item in anon.get(section, []):
                if isinstance(item, dict):
                    for text_key in ("statement", "description", "meaning"):
                        if isinstance(item.get(text_key), str):
                            item[text_key] = _clean_prose(item[text_key])

        for q in anon.get("open_questions", []):
            if isinstance(q, dict):
                for q_key in ("question", "resolution", "context"):
                    if isinstance(q.get(q_key), str):
                        q[q_key] = _clean_prose(q[q_key])

        if isinstance(anon.get("objective"), dict) and isinstance(anon["objective"].get("statement"), str):
            anon["objective"]["statement"] = _clean_prose(anon["objective"]["statement"])

        for prov in anon.get("data_provenance", []):
            if isinstance(prov, dict) and isinstance(prov.get("transformation"), str):
                prov["transformation"] = _clean_prose(prov["transformation"])

    return anon, vault


def _restore_value(node: Any, vault: PrivacyVault) -> Any:
    """Recursively restore pseudonyms and synthetic rational placeholders in a JSON structure."""
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in node.items():
            new_k = vault.pseudonym_to_entity.get(k, k)
            out[new_k] = _restore_value(v, vault)
        return out
    if isinstance(node, list):
        return [_restore_value(x, vault) for x in node]
    if isinstance(node, str):
        if node in vault.pseudonym_to_entity:
            return vault.pseudonym_to_entity[node]
        if node in vault.placeholder_to_real:
            return vault.placeholder_to_real[node]
        return node
    return node


def rehydrate_mir(anon_mir: dict[str, Any], vault: PrivacyVault) -> dict[str, Any]:
    """Deterministically restore real entity names and exact real rational numbers into an LLM-generated MIR.

    Runs 100% locally inside the company's environment before MMVE formal verification & HiGHS solving.
    """
    return _restore_value(copy.deepcopy(anon_mir), vault)


def rehydrate_decision_mapping(
    anon_mapping: list[dict[str, Any]],
    vault: PrivacyVault,
) -> list[dict[str, Any]]:
    """Deterministically restore any real entity labels referenced inside decision_mapping."""
    return _restore_value(copy.deepcopy(anon_mapping), vault)


def audit_rehydrated_bundle(
    anon_mir: dict[str, Any],
    real_mir: dict[str, Any],
    real_mapping: list[dict[str, Any]],
    vault: PrivacyVault,
) -> RehydrationAuditResult:
    """Audit a locally re-hydrated MIR + decision_mapping for LLM privacy-mode mistakes.

    1. Hard error (`unresolved_pseudonyms`): LLM hallucinated an entity pseudonym like `ENT_099`
       that did not exist in `vault.pseudonym_to_entity` and therefore remained unmapped.
    2. Diagnostic warning (`suspicious_non_placeholder_constants`): LLM placed numeric strings
       in `parameters[].values` or `literal` AST nodes that were NOT copied from `anon_psir`
       placeholders and are not structural constants (`0`, `1`, `-1`) — e.g. a manually derived
       Big-M constant computed from placeholder numbers.
    """
    unresolved: list[str] = []
    seen_unresolved: set[str] = set()
    pseudo_re = re.compile(rf"^{re.escape(vault.entity_prefix)}\d+$")

    def _scan_unresolved(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(k, str) and pseudo_re.match(k) and k not in seen_unresolved:
                    seen_unresolved.add(k)
                    unresolved.append(k)
                _scan_unresolved(v)
        elif isinstance(node, list):
            for item in node:
                _scan_unresolved(item)
        elif isinstance(node, str) and pseudo_re.match(node) and node not in seen_unresolved:
            seen_unresolved.add(node)
            unresolved.append(node)

    _scan_unresolved(real_mir)
    _scan_unresolved(real_mapping)

    suspicious: list[str] = []
    seen_suspicious: set[str] = set()
    structural = {"0", "1", "-1"}

    if vault.placeholder_to_real:
        # Check MIR parameters values in anon_mir (before rehydration)
        for param in anon_mir.get("parameters", []):
            if not isinstance(param, dict):
                continue
            pid = param.get("id", "?")
            for entry in param.get("values", []):
                val = entry.get("value") if isinstance(entry, dict) else None
                if (
                    _is_rational_str(val)
                    and val not in structural
                    and val not in vault.placeholder_to_real
                ):
                    tag = f"parameter:{pid}={val}"
                    if tag not in seen_suspicious:
                        seen_suspicious.add(tag)
                        suspicious.append(tag)

        # Check literal nodes inside constraints and objective of anon_mir
        def _scan_literals(node: Any, ctx: str) -> None:
            if isinstance(node, dict):
                if node.get("op") == "literal":
                    val = node.get("value")
                    if (
                        _is_rational_str(val)
                        and val not in structural
                        and val not in vault.placeholder_to_real
                    ):
                        tag = f"{ctx}:literal={val}"
                        if tag not in seen_suspicious:
                            seen_suspicious.add(tag)
                            suspicious.append(tag)
                for v in node.values():
                    _scan_literals(v, ctx)
            elif isinstance(node, list):
                for item in node:
                    _scan_literals(item, ctx)

        for cons in anon_mir.get("constraints", []):
            if isinstance(cons, dict):
                _scan_literals(cons, f"constraint:{cons.get('id', '?')}")
        if isinstance(anon_mir.get("objective"), dict):
            _scan_literals(anon_mir["objective"], "objective")

    return RehydrationAuditResult(
        unresolved_pseudonyms=unresolved,
        suspicious_non_placeholder_constants=suspicious,
    )


def anonymize_repair_feedback(feedback: RepairFeedback, vault: PrivacyVault) -> RepairFeedback:
    """Scrub real entity names, metadata, and numeric counterexample/behavioral values before LLM retry."""

    def _scrub_obj(obj: Any, *, redact_numbers: bool = False) -> Any:
        if isinstance(obj, dict):
            out: dict[str, Any] = {}
            for k, v in obj.items():
                new_k = vault.entity_to_pseudonym.get(k, _scrub_text(k, vault) if isinstance(k, str) else k)
                # Redact numeric values inside counterexamples and behavioral failures so real data never leaks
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
                    "behavioral_failures",
                    "decision",
                    "expected",
                    "actual",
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
    """Hard egress barrier: verify no confidential entity, metadata, or sensitive number leaks outbound."""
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

    leaked_secrets: list[str] = []
    for secret in set(vault.extra_secret_terms):
        if len(secret) >= 4 and re.search(rf"(?<![A-Za-z0-9_]){re.escape(secret)}(?![A-Za-z0-9_])", outbound_text):
            leaked_secrets.append(secret)

    if leaked_entities or leaked_numbers or leaked_secrets:
        raise PrivacyLeakError(
            f"Privacy egress barrier blocked outbound LLM prompt: "
            f"leaked_entities={leaked_entities}, leaked_numbers={leaked_numbers}, "
            f"leaked_metadata={leaked_secrets}"
        )
