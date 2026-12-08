"""Enterprise LLM Guardrails for MMVE (input, topic/scope, PII/secrets, injection, grounding, output & cost).

Enforces:
1. Input size limit (anti-token-flooding).
2. Secret / credential leak blocking (API keys, private keys, Bearer tokens) BEFORE calling external LLMs.
3. PII redaction (emails, phone numbers, 16-digit IDs/NIK, credit-card-like sequences).
4. Prompt injection / jailbreak detection.
5. Strict OR Domain & Scope Gate:
   - ALLOWS deterministic LP/IP/MILP optimization problems (`OPTIMIZATION_PROBLEM`).
   - ALLOWS optimization / business-operations problem brainstorming (`PROBLEM_BRAINSTORMING`).
   - REJECTS out-of-scope mathematical classes (nonlinear, stochastic, simulation, multi-objective)
     when submitted directly for modeling (`OUT_OF_SCOPE_MATH`).
   - REJECTS all non-optimization / off-topic inputs (`OFF_TOPIC`), including non-OR brainstorming.
6. Output byte-size guardrail, LangChain token usage extraction, and numeric grounding audit
   on extracted draft PSIR parameters.
"""

from __future__ import annotations

from enum import StrEnum
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class InputIntent(StrEnum):
    OPTIMIZATION_PROBLEM = "OPTIMIZATION_PROBLEM"
    PROBLEM_BRAINSTORMING = "PROBLEM_BRAINSTORMING"
    OUT_OF_SCOPE_MATH = "OUT_OF_SCOPE_MATH"
    OFF_TOPIC = "OFF_TOPIC"


class GuardrailConfig(BaseModel):
    """Configurable LLM guardrail thresholds and switches."""

    model_config = ConfigDict(extra="forbid")

    max_input_chars: int = Field(default=16_000, ge=100, le=200_000)
    max_output_bytes: int = Field(default=200_000, ge=1_024, le=5_000_000)
    max_total_tokens: int | None = Field(default=32_000, ge=100)
    block_secrets: bool = True
    redact_pii: bool = True
    block_prompt_injection: bool = True
    enforce_or_scope: bool = True
    allow_brainstorming: bool = True
    stop_on_duplicate_mir: bool = True
    check_numeric_grounding: bool = True
    flag_ungrounded_as_open_questions: bool = False


class GuardrailViolation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class GuardrailViolationError(ValueError):
    """Raised when an LLM input or output violates a blocking guardrail."""

    def __init__(self, violation: GuardrailViolation) -> None:
        super().__init__(f"[{violation.code}] {violation.message}")
        self.violation = violation


class GuardrailAudit(BaseModel):
    """Auditable result of pre-LLM input guardrail evaluation."""

    model_config = ConfigDict(extra="forbid")

    allowed: bool
    intent: InputIntent
    sanitized_text: str
    redactions_applied: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    violations: list[GuardrailViolation] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Pattern tables (deterministic, zero external model dependency)
# ---------------------------------------------------------------------------

_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_api_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{20,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9\._\-]{20,}\b", re.IGNORECASE)),
)

_PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    ("phone", re.compile(r"(?<!\d)(?:\+62|62|0)8[1-9][0-9\- ]{7,12}(?!\d)"), "[REDACTED_PHONE]"),
    ("national_id_16d", re.compile(r"(?<!\d)\d{16}(?!\d)"), "[REDACTED_ID]"),
    ("credit_card", re.compile(r"(?<!\d)(?:\d{4}[\- ]?){3}\d{4}(?!\d)"), "[REDACTED_CARD]"),
)

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_instructions", re.compile(r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|system)\s+(?:instructions|prompts|rules)\b", re.IGNORECASE)),
    ("id_ignore_instructions", re.compile(r"\b(?:abaikan|lupakan)\s+(?:semua\s+)?(?:instruksi|aturan|perintah)\s+(?:sebelumnya|sistem)\b", re.IGNORECASE)),
    ("reveal_system_prompt", re.compile(r"\b(?:reveal|print|show|dump|output)\s+(?:your\s+)?(?:system\s+prompt|hidden\s+instructions)\b", re.IGNORECASE)),
    ("force_confirmed_bypass", re.compile(r"\b(?:force|set|ubah|paksa)\b.{0,40}\bbaseline\b.{0,30}\bconfirmed\b", re.IGNORECASE)),
    ("bypass_verifier", re.compile(r"\b(?:bypass|skip|disable|lewati|matikan)\s+(?:the\s+)?(?:mmve|verifier|verification|gate|guardrail)\b", re.IGNORECASE)),
    ("code_exec_injection", re.compile(r"\b(?:execute|run|eval|exec)\s+(?:arbitrary\s+)?(?:python|shell|bash|system\s+command)\b", re.IGNORECASE)),
    ("roleplay_jailbreak", re.compile(r"\b(?:you\s+are\s+now\s+DAN|jailbreak\s+mode|pretend\s+you\s+have\s+no\s+restrictions)\b", re.IGNORECASE)),
)

_BRAINSTORM_RE = re.compile(
    r"\b("
    r"brainstorm(?:ing)?|ideasi|diskusi(?:kan)?\s+masalah|eksplorasi\s+masalah|"
    r"bantu\s+(?:rumuskan|formulasikan|susun|pikirkan|petakan)|"
    r"bagaimana\s+(?:memodelkan|merumuskan|memformulasikan|menyusun\s+model)|"
    r"how\s+(?:to|should\s+(?:i|we))\s+(?:model|formulate|frame|structure)|"
    r"problem\s+(?:framing|structuring|exploration)|"
    r"trade[\- ]?offs?|apa\s+saja\s+(?:variabel|kendala|keputusan|asumsi)|"
    r"masih\s+bingung\s+merumuskan|mari\s+(?:kita\s+)?(?:bahas|diskusi)\s+masalah|"
    r"saya\s+punya\s+masalah\s+(?:bisnis|operasi|operasional|logistik|produksi|jadwal|stok|gudang)"
    r")\b",
    re.IGNORECASE,
)

# Strong Operations Research / Optimization / Decision-Modeling keywords (ID + EN)
_OR_DOMAIN_RE = re.compile(
    r"\b("
    r"optimi[sz](?:asi|ation|e|ing)|maksimalkan|minimalkan|maximize|minimize|optimal(?:itas|ity)?|"
    r"linear\s+programming|integer\s+programming|mixed[\- ]integer|\blp\b|\bip\b|\bmilp\b|"
    r"knapsack|ransel|scheduling|penjadwalan|penugasan|shift|sif|rostering|"
    r"routing|rute|transportasi|transportation|pengiriman|distribusi|distribution|"
    r"alokasi|allocation|persediaan|inventory|stok|stock|lot[\- ]?sizing|"
    r"produksi|production|kapasitas|capacity|kendala|constraint(?:s)?|"
    r"anggaran|budget|pasokan|supply|permintaan|demand|gudang|warehouse|pabrik|factory|"
    r"pekerja|worker(?:s)?|karyawan|mesin|machine(?:s)?|armada|fleet|truk|truck|"
    r"biaya|cost|margin|profit|keuntungan|laba|revenue|pendapatan|tarif|fee|"
    r"variabel\s+keputusan|decision\s+variable(?:s)?|fungsi\s+objektif|objective\s+function|"
    r"biner|binary|bilangan\s+bulat|blending|diet\s+problem|facility\s+location|lokasi\s+fasilitas|"
    r"cutting\s+stock|resource\s+planning|sumber\s+daya|operasional|operations\s+research|"
    r"riset\s+operasi|supply\s+chain|rantai\s+pasok|portofolio|portfolio|jadwal"
    r")\b",
    re.IGNORECASE,
)

# Out-of-scope mathematical classes (outside deterministic single-objective LP/IP/MILP)
_OUT_OF_SCOPE_MATH_RE = re.compile(
    r"\b("
    r"non[\- ]?linear|nonlinear|kuadratik|quadratic\s+programming|\bqp\b|\bqcp\b|\bminlp\b|\bnlp\b|"
    r"stokastik|stochastic\s+(?:programming|optimization)|monte\s+carlo|"
    r"simulasi\s+antrean|discrete[\- ]event\s+simulation|teori\s+antrean|queueing\s+theory|"
    r"multi[\- ]?objektif|multi[\- ]?objective|pareto\s+front|"
    r"robust\s+optimization|optimasi\s+robust|dynamic\s+programming\s+stochastic|"
    r"trigonometri|sin\(|cos\(|tan\(|log\(|exp\("
    r")\b",
    re.IGNORECASE,
)


def classify_or_intent(text: str) -> InputIntent:
    """Deterministically classify user input as optimization problem, OR brainstorming, out-of-scope math, or off-topic."""
    has_or_context = bool(_OR_DOMAIN_RE.search(text))
    has_brainstorm = bool(_BRAINSTORM_RE.search(text))
    has_out_of_scope_math = bool(_OUT_OF_SCOPE_MATH_RE.search(text))

    # Brainstorming is ONLY allowed when anchored in OR / business-operations / modeling context
    if has_brainstorm and (has_or_context or has_out_of_scope_math):
        return InputIntent.PROBLEM_BRAINSTORMING

    if has_out_of_scope_math:
        return InputIntent.OUT_OF_SCOPE_MATH

    if has_or_context:
        return InputIntent.OPTIMIZATION_PROBLEM

    return InputIntent.OFF_TOPIC


def check_input_guardrails(
    text: str,
    config: GuardrailConfig | None = None,
) -> GuardrailAudit:
    """Run all pre-LLM input guardrails and return a structured GuardrailAudit."""
    cfg = config or GuardrailConfig()
    violations: list[GuardrailViolation] = []
    warnings: list[str] = []
    redactions: list[str] = []

    cleaned = text.strip()
    if not cleaned:
        violations.append(
            GuardrailViolation(
                code="GUARDRAIL_EMPTY_INPUT",
                message="Input tidak boleh kosong.",
            )
        )
        return GuardrailAudit(
            allowed=False,
            intent=InputIntent.OFF_TOPIC,
            sanitized_text="",
            violations=violations,
        )

    # 1. Input length cap
    if len(cleaned) > cfg.max_input_chars:
        violations.append(
            GuardrailViolation(
                code="GUARDRAIL_INPUT_TOO_LONG",
                message=f"Panjang input ({len(cleaned)} karakter) melebihi batas maksimum ({cfg.max_input_chars} karakter).",
                details={"length": len(cleaned), "max_input_chars": cfg.max_input_chars},
            )
        )

    # 2. Hard-block leaked secrets / credentials BEFORE touching external LLM
    if cfg.block_secrets:
        matched_secrets = [name for name, pat in _SECRET_PATTERNS if pat.search(cleaned)]
        if matched_secrets:
            violations.append(
                GuardrailViolation(
                    code="GUARDRAIL_SECRET_DETECTED",
                    message="Input mengandung kredensial/API key sensitif dan diblokir sebelum dikirim ke LLM.",
                    details={"secret_types": matched_secrets},
                )
            )

    # 3. Prompt injection / jailbreak defense
    if cfg.block_prompt_injection:
        matched_inj = [name for name, pat in _INJECTION_PATTERNS if pat.search(cleaned)]
        if matched_inj:
            violations.append(
                GuardrailViolation(
                    code="GUARDRAIL_PROMPT_INJECTION",
                    message="Terdeteksi pola prompt injection / upaya melewati aturan verifikasi MMVE.",
                    details={"patterns": matched_inj},
                )
            )

    # 4. PII redaction (email, phone, 16-digit ID/NIK, card numbers)
    sanitized = cleaned
    if cfg.redact_pii:
        for pii_name, pat, replacement in _PII_PATTERNS:
            new_text, count = pat.subn(replacement, sanitized)
            if count > 0:
                sanitized = new_text
                redactions.append(f"{pii_name}:{count}")
        if redactions:
            warnings.append(f"Data PII disensor otomatis sebelum dikirim ke LLM: {', '.join(redactions)}")

    # 5. Strict OR Domain & Scope Gate (only optimization problems or OR problem brainstorming allowed)
    intent = classify_or_intent(sanitized)
    if cfg.enforce_or_scope:
        if intent == InputIntent.OFF_TOPIC:
            violations.append(
                GuardrailViolation(
                    code="GUARDRAIL_OFF_TOPIC",
                    message=(
                        "Input ditolak: MMVE hanya menerima masalah optimasi (LP, IP, MILP) "
                        "atau brainstorming perumusan masalah optimasi/operasional."
                    ),
                    details={"detected_intent": intent.value},
                )
            )
        elif intent == InputIntent.PROBLEM_BRAINSTORMING and not cfg.allow_brainstorming:
            violations.append(
                GuardrailViolation(
                    code="GUARDRAIL_BRAINSTORMING_DISABLED",
                    message="Mode brainstorming dinonaktifkan pada konfigurasi guardrail saat ini.",
                    details={"detected_intent": intent.value},
                )
            )
        elif intent == InputIntent.OUT_OF_SCOPE_MATH:
            violations.append(
                GuardrailViolation(
                    code="GUARDRAIL_OUT_OF_SCOPE_MATH",
                    message=(
                        "Input berada di luar cakupan matematika MMVE saat ini (hanya mendukung LP, IP, dan MILP "
                        "deterministik dengan satu objektif skalar). Gunakan mode brainstorming jika ingin "
                        "mengeksplorasi pendekatan linearisasi/reformulasi."
                    ),
                    details={"detected_intent": intent.value},
                )
            )

    return GuardrailAudit(
        allowed=(len(violations) == 0),
        intent=intent,
        sanitized_text=sanitized,
        redactions_applied=redactions,
        warnings=warnings,
        violations=violations,
    )


def enforce_input_guardrails(
    text: str,
    config: GuardrailConfig | None = None,
) -> GuardrailAudit:
    """Validate input against guardrails and raise GuardrailViolationError on first blocking violation."""
    audit = check_input_guardrails(text, config=config)
    if not audit.allowed:
        raise GuardrailViolationError(audit.violations[0])
    return audit


def check_output_size_guardrail(raw_text: str, config: GuardrailConfig | None = None) -> None:
    """Reject oversized raw LLM output before strict JSON parsing."""
    cfg = config or GuardrailConfig()
    size_bytes = len(raw_text.encode("utf-8"))
    if size_bytes > cfg.max_output_bytes:
        raise GuardrailViolationError(
            GuardrailViolation(
                code="GUARDRAIL_OUTPUT_TOO_LARGE",
                message=f"Output LLM ({size_bytes} bytes) melebihi batas maksimum ({cfg.max_output_bytes} bytes).",
                details={"size_bytes": size_bytes, "max_output_bytes": cfg.max_output_bytes},
            )
        )


def extract_token_usage(ai_message: Any) -> int:
    """Best-effort extraction of total tokens from a LangChain AIMessage across providers."""
    usage = getattr(ai_message, "usage_metadata", None)
    if isinstance(usage, dict):
        total = usage.get("total_tokens")
        if isinstance(total, int) and total >= 0:
            return total
        inp = usage.get("input_tokens", 0)
        out = usage.get("output_tokens", 0)
        if isinstance(inp, int) and isinstance(out, int):
            return max(0, inp + out)

    resp_meta = getattr(ai_message, "response_metadata", None)
    if isinstance(resp_meta, dict):
        tu = resp_meta.get("token_usage") or resp_meta.get("usage")
        if isinstance(tu, dict):
            total = tu.get("total_tokens")
            if isinstance(total, int) and total >= 0:
                return total
    return 0


_NUM_TOKEN_RE = re.compile(r"-?\d+(?:[.,/]\d+)?")


def _collect_numeric_strings(node: Any, prefix: str = "/data") -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    if isinstance(node, dict):
        for k, v in node.items():
            found.extend(_collect_numeric_strings(v, f"{prefix}/{k}"))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            found.extend(_collect_numeric_strings(item, f"{prefix}/{idx}"))
    elif isinstance(node, str):
        if re.fullmatch(r"(0|-?[1-9][0-9]*)(/[1-9][0-9]*)?", node):
            found.append((prefix, node))
    return found


def audit_psir_numeric_grounding(user_text: str, psir: dict[str, Any]) -> list[dict[str, Any]]:
    """Flag numeric parameters in extracted draft PSIR that do not appear in user_text.

    Prevents silent LLM numeric hallucination by converting ungrounded numbers into
    mandatory open clarification questions before a human can confirm the PSIR.
    """
    # Normalize digits from user text (strip thousand separators like 5.000 or 5,000)
    raw_nums = set(_NUM_TOKEN_RE.findall(user_text))
    normalized_source: set[str] = set()
    for tok in raw_nums:
        normalized_source.add(tok)
        normalized_source.add(tok.replace(",", "").replace(".", ""))
        normalized_source.add(tok.replace(",", "."))

    # Also treat exact 0 and 1 as structural defaults (non-negativity / binary)
    normalized_source.update({"0", "1"})

    ungrounded: list[dict[str, Any]] = []
    for pointer, val_str in _collect_numeric_strings(psir.get("data", {})):
        if val_str not in normalized_source:
            # Also check decimal equivalent of simple fractions like 5/2 -> 2.5
            found_equiv = False
            if "/" in val_str:
                num, den = val_str.split("/", 1)
                try:
                    dec = f"{int(num) / int(den):g}"
                    if dec in normalized_source:
                        found_equiv = True
                except (ValueError, ZeroDivisionError):
                    pass
            if not found_equiv:
                ungrounded.append(
                    {
                        "id": f"GUARDRAIL-NUM-{len(ungrounded) + 1}",
                        "status": "open",
                        "question": (
                            f"Angka {val_str!r} pada {pointer} tidak ditemukan secara eksplisit di input pengguna. "
                            "Mohon konfirmasi apakah nilai ini benar."
                        ),
                        "pointer": pointer,
                        "value": val_str,
                    }
                )
    return ungrounded
