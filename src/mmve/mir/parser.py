"""MIR strict JSON parser and JSON Schema Draft 2020-12 validator (STR-01, STR-02)."""

from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from mmve.types import (
    DiagnosticIssue,
    DuplicateKeyError,
    StrictJSONError,
    load_strict_json_file,
    loads_strict_json,
    sha256_canonical_json,
)


SUPPORTED_MIR_VERSIONS = {"0.1.0"}

_DEFAULT_SCHEMA_PATH = Path(__file__).resolve().parents[3] / "schemas" / "mir" / "0.1.0.schema.json"
_VALIDATOR_CACHE: dict[Path, Draft202012Validator] = {}


def _get_schema_validator(schema_path: Path | None = None) -> Draft202012Validator:
    path = (schema_path or _DEFAULT_SCHEMA_PATH).resolve()
    if path not in _VALIDATOR_CACHE:
        schema = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(schema)
        _VALIDATOR_CACHE[path] = Draft202012Validator(schema)
    return _VALIDATOR_CACHE[path]


def _format_json_pointer(path_parts: Any) -> str:
    parts = [str(p).replace("~", "~0").replace("/", "~1") for p in path_parts]
    return "/" + "/".join(parts) if parts else ""


@dataclass
class ParseResult:
    """Result of STR-01 (strict parse) and STR-02 (schema validation)."""

    data: dict[str, Any] | None
    sha256: str | None
    parse_ok: bool
    schema_ok: bool
    unsupported_version: bool = False
    mir_version: str | None = None
    issues: list[DiagnosticIssue] = field(default_factory=list)


def validate_mir_schema(
    data: Any,
    *,
    sha256: str | None = None,
    schema_path: Path | None = None,
) -> ParseResult:
    """Run STR-02 schema validation on an already-parsed MIR JSON object."""
    digest = sha256 or sha256_canonical_json(data)
    if not isinstance(data, dict):
        return ParseResult(
            data=None,
            sha256=digest,
            parse_ok=True,
            schema_ok=False,
            issues=[
                DiagnosticIssue(
                    code="MIR_SCHEMA",
                    message="MIR document root must be a JSON object",
                    pointer="",
                )
            ],
        )

    mir_version = data.get("mir_version")
    if isinstance(mir_version, str) and mir_version not in SUPPORTED_MIR_VERSIONS:
        return ParseResult(
            data=data,
            sha256=digest,
            parse_ok=True,
            schema_ok=False,
            unsupported_version=True,
            mir_version=mir_version,
            issues=[
                DiagnosticIssue(
                    code="MIR_SCHEMA",
                    message=f"Unsupported mir_version {mir_version!r}; supported: {sorted(SUPPORTED_MIR_VERSIONS)}",
                    pointer="/mir_version",
                )
            ],
        )

    validator = _get_schema_validator(schema_path)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        issues = [
            DiagnosticIssue(
                code="MIR_SCHEMA",
                message=err.message,
                pointer=_format_json_pointer(err.absolute_path),
            )
            for err in errors
        ]
        return ParseResult(
            data=data,
            sha256=digest,
            parse_ok=True,
            schema_ok=False,
            mir_version=mir_version if isinstance(mir_version, str) else None,
            issues=issues,
        )

    return ParseResult(
        data=data,
        sha256=digest,
        parse_ok=True,
        schema_ok=True,
        mir_version=str(mir_version),
        issues=[],
    )


def parse_mir_text(raw: str, *, schema_path: Path | None = None) -> ParseResult:
    """Parse raw MIR JSON string strictly (STR-01) and validate schema (STR-02)."""
    try:
        data = loads_strict_json(raw)
    except (DuplicateKeyError, StrictJSONError) as exc:
        return ParseResult(
            data=None,
            sha256=None,
            parse_ok=False,
            schema_ok=False,
            issues=[DiagnosticIssue(code="MIR_SCHEMA", message=str(exc), pointer="")],
        )
    return validate_mir_schema(data, schema_path=schema_path)


def parse_mir_file(path: str | Path, *, schema_path: Path | None = None) -> ParseResult:
    """Read, strictly parse (STR-01), and schema-validate (STR-02) a MIR JSON file."""
    try:
        data, digest = load_strict_json_file(path)
    except (DuplicateKeyError, StrictJSONError, OSError) as exc:
        return ParseResult(
            data=None,
            sha256=None,
            parse_ok=False,
            schema_ok=False,
            issues=[DiagnosticIssue(code="MIR_SCHEMA", message=str(exc), pointer="")],
        )
    return validate_mir_schema(data, sha256=digest, schema_path=schema_path)
