"""Core domain types, exact rational helpers, and strict JSON utilities for MMVE."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from typing import Any


RATIONAL_RE = re.compile(r"^(0|-?[1-9][0-9]*)(/[1-9][0-9]*)?$")
IDENTIFIER_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class RuleStatus(StrEnum):
    PASSED = "PASSED"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class GateDecision(StrEnum):
    PASSED_FORMALLY_VERIFIED = "PASSED_FORMALLY_VERIFIED"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"


class GatePolicy(StrEnum):
    STRICT_FORMAL = "strict_formal"
    BEHAVIORAL_DIAGNOSTIC = "behavioral_diagnostic"


class VerificationMethod(StrEnum):
    STATIC_DETERMINISTIC = "static_deterministic"
    BEHAVIORAL_TEST = "behavioral_test"
    FORMAL_SMT = "formal_smt"
    HUMAN_REVIEW = "human_review"


class ModelClass(StrEnum):
    LP = "LP"
    IP = "IP"
    MILP = "MILP"


class DuplicateKeyError(ValueError):
    """Raised when a JSON object contains repeated member names."""


class StrictJSONError(ValueError):
    """Raised when JSON input cannot be parsed under strict MIR/PSIR rules."""


def _no_duplicate_keys_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise DuplicateKeyError(f"Duplicate JSON object key: {key!r}")
        obj[key] = value
    return obj


def loads_strict_json(raw: str) -> Any:
    """Parse JSON strictly, rejecting duplicate object keys and NaN/Infinity."""
    def _reject_constant(token: str) -> Any:
        raise StrictJSONError(f"Non-standard JSON numeric constant not allowed: {token!r}")

    try:
        return json.loads(
            raw,
            object_pairs_hook=_no_duplicate_keys_hook,
            parse_constant=_reject_constant,
        )
    except DuplicateKeyError:
        raise
    except StrictJSONError:
        raise
    except json.JSONDecodeError as exc:
        raise StrictJSONError(f"Invalid JSON at line {exc.lineno}, col {exc.colno}: {exc.msg}") from exc


def load_strict_json_file(path: str | Path) -> tuple[Any, str]:
    """Read a JSON file strictly and return (parsed_data, sha256_hex)."""
    raw_bytes = Path(path).read_bytes()
    digest = hashlib.sha256(raw_bytes).hexdigest()
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StrictJSONError(f"File is not valid UTF-8: {exc}") from exc
    return loads_strict_json(raw_text), digest


def sha256_canonical_json(data: Any) -> str:
    """Compute a deterministic SHA-256 digest of a JSON-serializable object."""
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@lru_cache(maxsize=8192)
def _parse_rational_str(value: str) -> Fraction:
    if not RATIONAL_RE.fullmatch(value):
        raise ValueError(f"Expected exact rational string, got {value!r}")
    return Fraction(value)


def parse_rational(value: Any) -> Fraction:
    """Parse an exact MIR/PSIR rational string into a Python Fraction."""
    if not isinstance(value, str):
        raise ValueError(f"Expected exact rational string, got {value!r}")
    return _parse_rational_str(value)


def format_rational(value: Fraction | int) -> str:
    """Format a Fraction or int into canonical MIR rational string form."""
    frac = Fraction(value)
    if frac.denominator == 1:
        return str(frac.numerator)
    return f"{frac.numerator}/{frac.denominator}"


@dataclass(frozen=True)
class DiagnosticIssue:
    """Structured diagnostic issue produced by MIR/PSIR validators."""

    code: str
    message: str
    pointer: str = ""
    details: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "pointer": self.pointer,
        }
        if self.details:
            out["details"] = self.details
        return out
