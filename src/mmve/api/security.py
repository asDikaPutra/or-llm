"""Enterprise API security controls for MMVE FastAPI service.

Provides:
- Role-based access control (RBAC: viewer < operator < approver < admin) + tenant scoping.
- Constant-time SHA-256 hashed API Key authentication (X-API-Key or Authorization: Bearer).
- SSRF protection for outbound webhook URLs (blocks loopback, RFC1918 private, link-local/metadata IPs).
- HMAC-SHA256 webhook payload signing & verification (`X-MMVE-Signature: sha256=<hex>`).
- Thread-safe per-principal sliding-window rate limiter.
"""

from __future__ import annotations

from collections import deque
from enum import StrEnum
import hashlib
import hmac
import ipaddress
import json
import os
import socket
import threading
import time
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field


class Role(StrEnum):
    VIEWER = "viewer"
    OPERATOR = "operator"
    APPROVER = "approver"
    ADMIN = "admin"


_ROLE_RANK: dict[Role, int] = {
    Role.VIEWER: 10,
    Role.OPERATOR: 20,
    Role.APPROVER: 30,
    Role.ADMIN: 40,
}


def role_at_least(actual: Role, minimum: Role) -> bool:
    return _ROLE_RANK[actual] >= _ROLE_RANK[minimum]


class Principal(BaseModel):
    """Authenticated caller identity with role and tenant scope."""

    model_config = ConfigDict(extra="forbid")

    subject: str
    role: Role
    tenant_id: str = "default"
    auth_method: str = "api_key"


class APIKeyRecord(BaseModel):
    """Hashed API key binding to a Principal (raw secret never stored in memory/logs)."""

    model_config = ConfigDict(extra="forbid")

    key_sha256: str
    subject: str
    role: Role
    tenant_id: str = "default"

    @classmethod
    def from_raw_key(
        cls,
        raw_key: str,
        *,
        subject: str,
        role: Role,
        tenant_id: str = "default",
    ) -> "APIKeyRecord":
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        return cls(key_sha256=digest, subject=subject, role=role, tenant_id=tenant_id)


class SecurityConfig(BaseModel):
    """Configurable enterprise security controls for MMVE FastAPI."""

    model_config = ConfigDict(extra="forbid")

    auth_enabled: bool = False
    api_keys: list[APIKeyRecord] = Field(default_factory=list)
    rate_limit_rpm: int = Field(default=120, ge=0)
    max_request_bytes: int = Field(default=2_000_000, ge=1_024)
    webhook_signing_secret: str | None = None
    webhook_allow_private_ips: bool = False
    webhook_allowed_hosts: list[str] = Field(default_factory=list)

    @classmethod
    def from_env(cls) -> "SecurityConfig":
        """Load SecurityConfig from environment variables (safe defaults for local dev)."""
        raw_keys_env = os.getenv("MMVE_API_KEYS", "").strip()
        keys: list[APIKeyRecord] = []
        if raw_keys_env:
            if raw_keys_env.startswith("["):
                for item in json.loads(raw_keys_env):
                    if "raw_key" in item:
                        keys.append(
                            APIKeyRecord.from_raw_key(
                                item["raw_key"],
                                subject=item["subject"],
                                role=Role(item["role"]),
                                tenant_id=item.get("tenant_id", "default"),
                            )
                        )
                    else:
                        keys.append(APIKeyRecord.model_validate(item))
            else:
                # Format: raw_key:subject:role[:tenant_id],...
                for entry in raw_keys_env.split(","):
                    parts = [p.strip() for p in entry.split(":") if p.strip()]
                    if len(parts) >= 3:
                        keys.append(
                            APIKeyRecord.from_raw_key(
                                parts[0],
                                subject=parts[1],
                                role=Role(parts[2]),
                                tenant_id=parts[3] if len(parts) >= 4 else "default",
                            )
                        )

        auth_flag = os.getenv("MMVE_AUTH_ENABLED", "").strip().lower()
        auth_enabled = (auth_flag in ("1", "true", "yes")) or bool(keys)
        rate_rpm = int(os.getenv("MMVE_RATE_LIMIT_RPM", "120"))
        max_bytes = int(os.getenv("MMVE_MAX_REQUEST_BYTES", "2000000"))
        wh_secret = os.getenv("MMVE_WEBHOOK_SECRET") or None
        wh_allow_priv = os.getenv("MMVE_WEBHOOK_ALLOW_PRIVATE_IPS", "").strip().lower() in ("1", "true", "yes")
        wh_hosts = [h.strip().lower() for h in os.getenv("MMVE_WEBHOOK_ALLOWED_HOSTS", "").split(",") if h.strip()]

        return cls(
            auth_enabled=auth_enabled,
            api_keys=keys,
            rate_limit_rpm=rate_rpm,
            max_request_bytes=max_bytes,
            webhook_signing_secret=wh_secret,
            webhook_allow_private_ips=wh_allow_priv,
            webhook_allowed_hosts=wh_hosts,
        )


def authenticate_api_key(raw_key: str, records: list[APIKeyRecord]) -> Principal | None:
    """Verify raw API key against hashed records using constant-time digest comparison."""
    candidate_hash = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    matched: APIKeyRecord | None = None
    for rec in records:
        if hmac.compare_digest(candidate_hash, rec.key_sha256):
            matched = rec
    if matched is None:
        return None
    return Principal(
        subject=matched.subject,
        role=matched.role,
        tenant_id=matched.tenant_id,
        auth_method="api_key",
    )


class SSRFViolationError(ValueError):
    """Raised when an outbound webhook URL fails SSRF security validation."""


def _is_forbidden_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_webhook_url(
    url: str,
    *,
    allow_private_ips: bool = False,
    allowed_hosts: list[str] | None = None,
    resolve_dns: bool = False,
) -> str:
    """Validate an outbound webhook URL against SSRF rules.

    Rejects:
    - Non-http(s) schemes (file://, ftp://, gopher://, etc.)
    - Embedded credentials (user:pass@host)
    - Loopback, RFC1918 private, link-local/cloud metadata (169.254.169.254), and internal domains
      unless `allow_private_ips=True`.
    - Hosts outside `allowed_hosts` if an explicit allowlist is configured.
    """
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise SSRFViolationError(f"Webhook URL scheme must be http or https, got {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise SSRFViolationError("Webhook URL must not contain embedded user credentials")

    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise SSRFViolationError("Webhook URL must specify a valid hostname")

    if allowed_hosts:
        allowed_lower = {h.lower() for h in allowed_hosts}
        if host not in allowed_lower:
            raise SSRFViolationError(f"Webhook host {host!r} is not in webhook_allowed_hosts")

    if not allow_private_ips:
        if host in ("localhost", "localhost.localdomain") or host.endswith((".localhost", ".local", ".internal")):
            raise SSRFViolationError(f"Webhook host {host!r} is a blocked internal/loopback domain (SSRF protection)")

        # Check literal IP address (parse first so SSRFViolationError is never caught by except ValueError)
        parsed_ip: ipaddress.IPv4Address | ipaddress.IPv6Address | None = None
        try:
            parsed_ip = ipaddress.ip_address(host)
        except ValueError:
            parsed_ip = None

        if parsed_ip is not None:
            if _is_forbidden_ip(str(parsed_ip)):
                raise SSRFViolationError(
                    f"Webhook IP {host!r} is private, loopback, or metadata range (SSRF protection)"
                )
        elif resolve_dns:
            try:
                infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
            except OSError as exc:
                raise SSRFViolationError(f"Unable to resolve webhook host {host!r}: {exc}") from exc
            for info in infos:
                ip_addr = info[4][0]
                if _is_forbidden_ip(ip_addr):
                    raise SSRFViolationError(
                        f"Webhook host {host!r} resolves to blocked IP {ip_addr!r} (SSRF protection)"
                    )

    return url.strip()


def sign_webhook_payload(payload_bytes: bytes, secret: str) -> str:
    """Compute HMAC-SHA256 webhook signature header value (`sha256=<hex>`)."""
    mac = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def verify_webhook_signature(payload_bytes: bytes, secret: str, signature_header: str) -> bool:
    """Verify an incoming `X-MMVE-Signature` header in constant time."""
    expected = sign_webhook_payload(payload_bytes, secret)
    return hmac.compare_digest(expected, signature_header.strip())


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding 60-second window rate limiter."""

    def __init__(self, requests_per_minute: int) -> None:
        self._limit = int(requests_per_minute)
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        if self._limit <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self._limit:
                retry_after = max(1, int(60.0 - (now - q[0])) + 1)
                return False, retry_after
            q.append(now)
            return True, 0
