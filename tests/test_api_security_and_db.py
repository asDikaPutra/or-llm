"""Enterprise security & PostgreSQL persistence tests for MMVE FastAPI service."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from mmve.api import (
    APIKeyRecord,
    Role,
    SSRFViolationError,
    SecurityConfig,
    create_app,
    generate_postgresql_ddl,
    normalize_database_url,
    sign_webhook_payload,
    validate_webhook_url,
    verify_webhook_signature,
)
from tests.test_declarative_and_model_gen import _knapsack_declarative_psir, _knapsack_mir


def _make_security_config(*, rate_limit_rpm: int = 120, max_request_bytes: int = 2_000_000) -> SecurityConfig:
    return SecurityConfig(
        auth_enabled=True,
        api_keys=[
            APIKeyRecord.from_raw_key("key-viewer-a", subject="alice-viewer", role=Role.VIEWER, tenant_id="tenant_a"),
            APIKeyRecord.from_raw_key("key-op-a", subject="bob-operator", role=Role.OPERATOR, tenant_id="tenant_a"),
            APIKeyRecord.from_raw_key("key-approver-a", subject="carol-approver", role=Role.APPROVER, tenant_id="tenant_a"),
            APIKeyRecord.from_raw_key("key-approver-b", subject="dave-approver", role=Role.APPROVER, tenant_id="tenant_b"),
        ],
        rate_limit_rpm=rate_limit_rpm,
        max_request_bytes=max_request_bytes,
        webhook_signing_secret="super-secret-webhook-key",
    )


def test_authn_rbac_and_tenant_isolation_across_jobs_psir_and_audit() -> None:
    psir = _knapsack_declarative_psir()
    draft = dict(psir)
    draft["baseline"] = {"status": "draft"}
    mir = _knapsack_mir()
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    app = create_app(security_config=_make_security_config())
    with TestClient(app) as client:
        # Public probes work without API key
        assert client.get("/health").status_code == 200
        ready = client.get("/ready")
        assert ready.status_code == 200
        assert ready.json()["database_ok"] is True
        assert ready.json()["solver_ok"] is True
        # Security headers & X-Request-ID present
        assert ready.headers["x-content-type-options"] == "nosniff"
        assert ready.headers["x-frame-options"] == "DENY"
        assert ready.headers["x-request-id"]

        # 1. Missing or invalid key -> 401
        assert client.get("/api/v1/jobs").status_code == 401
        assert client.get("/api/v1/jobs", headers={"X-API-Key": "wrong-key"}).status_code == 401

        # 2. Viewer can list jobs (200) but CANNOT solve (403) or confirm PSIR (403)
        assert client.get("/api/v1/jobs", headers={"X-API-Key": "key-viewer-a"}).status_code == 200
        assert (
            client.post(
                "/api/v1/solve",
                headers={"X-API-Key": "key-viewer-a"},
                json={"psir": psir, "mir": mir, "decision_mapping": mapping},
            ).status_code
            == 403
        )

        # 3. Operator can submit solve job (Bearer token supported too!), but CANNOT confirm PSIR (403)
        assert (
            client.post(
                "/api/v1/psir/confirm",
                headers={"Authorization": "Bearer key-op-a"},
                json={"draft_psir": draft, "authority": "ops"},
            ).status_code
            == 403
        )
        r_sub = client.post(
            "/api/v1/jobs/solve",
            headers={"Authorization": "Bearer key-op-a"},
            json={"psir": psir, "mir": mir, "decision_mapping": mapping},
        )
        assert r_sub.status_code == 202
        job_id_a = r_sub.json()["job_id"]
        app.state.job_manager.wait_for(job_id_a, timeout=10.0)

        # 4. Approver A can confirm PSIR (recorded in history & audit trail)
        r_conf = client.post(
            "/api/v1/psir/confirm",
            headers={"X-API-Key": "key-approver-a"},
            json={"draft_psir": draft, "authority": "Head of Ops"},
        )
        assert r_conf.status_code == 200
        assert "carol-approver" in r_conf.json()["confirmed_psir"]["baseline"]["authority"]

        # 5. Strict Tenant Isolation: Tenant B CANNOT see Tenant A's job, PSIR history, or audit logs!
        assert client.get(f"/api/v1/jobs/{job_id_a}", headers={"X-API-Key": "key-approver-b"}).status_code == 404
        assert client.get("/api/v1/jobs", headers={"X-API-Key": "key-approver-b"}).json()["total"] == 0
        assert client.get("/api/v1/psir/history", headers={"X-API-Key": "key-approver-b"}).json()["total"] == 0
        assert client.get("/api/v1/audit/logs", headers={"X-API-Key": "key-approver-b"}).json()["total"] == 0

        # Tenant A sees its own records
        assert client.get("/api/v1/jobs", headers={"X-API-Key": "key-viewer-a"}).json()["total"] == 1
        assert client.get("/api/v1/psir/history", headers={"X-API-Key": "key-viewer-a"}).json()["total"] == 1
        assert client.get("/api/v1/audit/logs", headers={"X-API-Key": "key-viewer-a"}).json()["total"] >= 2


def test_ssrf_protection_hmac_signing_rate_limit_and_payload_cap() -> None:
    # 1. SSRF URL validator blocks dangerous targets
    for bad_url in (
        "http://127.0.0.1:8000/hook",
        "http://localhost/hook",
        "http://169.254.169.254/latest/meta-data",
        "http://10.0.0.5/internal",
        "https://service.internal/cb",
        "file:///etc/passwd",
        "https://admin:pass@example.com/cb",
    ):
        with pytest.raises(SSRFViolationError):
            validate_webhook_url(bad_url)

    assert validate_webhook_url("https://erp.example.com/mmve-hook") == "https://erp.example.com/mmve-hook"

    # 2. HMAC-SHA256 webhook signature round-trip
    body = b'{"job_id":"abc","status":"SUCCEEDED"}'
    sig = sign_webhook_payload(body, "my-secret")
    assert sig.startswith("sha256=")
    assert verify_webhook_signature(body, "my-secret", sig) is True
    assert verify_webhook_signature(body, "wrong-secret", sig) is False

    # 3. API rejects SSRF webhook_url with 400 SSRF_BLOCKED
    psir = _knapsack_declarative_psir()
    mir = _knapsack_mir()
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]
    app = create_app(security_config=_make_security_config(rate_limit_rpm=2, max_request_bytes=4_096))
    with TestClient(app) as client:
        r_ssrf = client.post(
            "/api/v1/jobs/verify",
            headers={"X-API-Key": "key-op-a"},
            json={
                "psir": psir,
                "mir": mir,
                "decision_mapping": mapping,
                "webhook_url": "http://169.254.169.254/latest/meta-data/",
            },
        )
        assert r_ssrf.status_code == 400
        assert r_ssrf.json()["detail"]["code"] == "SSRF_BLOCKED"

        # 4. Oversized request body -> 413 Content Too Large
        big_payload = {"text": "optimasi kapasitas " + ("x" * 5000)}
        r_big = client.post(
            "/api/v1/guardrails/check",
            headers={"X-API-Key": "key-viewer-a"},
            json=big_payload,
        )
        assert r_big.status_code == 413

        # 5. Rate limit (2 rpm for key-viewer-a) -> 3rd call returns 429 + Retry-After
        assert client.get("/api/v1/jobs", headers={"X-API-Key": "key-viewer-a"}).status_code == 200
        assert client.get("/api/v1/jobs", headers={"X-API-Key": "key-viewer-a"}).status_code == 200
        r_429 = client.get("/api/v1/jobs", headers={"X-API-Key": "key-viewer-a"})
        assert r_429.status_code == 429
        assert "retry-after" in r_429.headers


def test_persistence_survives_app_restart_and_postgresql_ddl_compiles(tmp_path: Path) -> None:
    # 1. Verify PostgreSQL URL normalization & exact PostgreSQL DDL compilation
    assert normalize_database_url("postgresql://u:p@db:5432/mmve") == "postgresql+psycopg://u:p@db:5432/mmve"
    assert normalize_database_url("postgres://u:p@db:5432/mmve") == "postgresql+psycopg://u:p@db:5432/mmve"
    ddl = generate_postgresql_ddl()
    assert "CREATE TABLE mmve_jobs" in ddl
    assert "CREATE TABLE mmve_psir_revisions" in ddl
    assert "CREATE TABLE mmve_audit_logs" in ddl

    # 2. Verify full durability across server restart using persistent SQLAlchemy database
    db_file = tmp_path / "mmve_persist.db"
    db_url = f"sqlite:///{db_file}"
    psir = _knapsack_declarative_psir()
    draft = dict(psir)
    draft["baseline"] = {"status": "draft"}
    mir = _knapsack_mir()
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    # Boot Server #1 -> confirm PSIR & run async solve job
    app1 = create_app(database_url=db_url, security_config=_make_security_config())
    with TestClient(app1) as c1:
        r_conf = c1.post(
            "/api/v1/psir/confirm",
            headers={"X-API-Key": "key-approver-a"},
            json={"draft_psir": draft, "authority": "ops_owner"},
        )
        assert r_conf.status_code == 200
        r_job = c1.post(
            "/api/v1/jobs/solve",
            headers={"X-API-Key": "key-op-a", "Idempotency-Key": "persist-001"},
            json={"psir": psir, "mir": mir, "decision_mapping": mapping},
        )
        assert r_job.status_code == 202
        job_id = r_job.json()["job_id"]
        app1.state.job_manager.wait_for(job_id, timeout=10.0)

    # Boot completely fresh Server #2 pointing to the same database -> all state MUST survive!
    app2 = create_app(database_url=db_url, security_config=_make_security_config())
    with TestClient(app2) as c2:
        r_get = c2.get(f"/api/v1/jobs/{job_id}", headers={"X-API-Key": "key-viewer-a"})
        assert r_get.status_code == 200
        assert r_get.json()["status"] == "SUCCEEDED"
        assert r_get.json()["result"]["solution_verification"]["recomputed_psir_objective_exact"] == "90"

        # Idempotency deduplication STILL works after restart!
        r_dup = c2.post(
            "/api/v1/jobs/solve",
            headers={"X-API-Key": "key-op-a", "Idempotency-Key": "persist-001"},
            json={"psir": psir, "mir": mir, "decision_mapping": mapping},
        )
        assert r_dup.status_code == 202
        assert r_dup.json()["deduplicated"] is True
        assert r_dup.json()["job_id"] == job_id

        # PSIR history & compliance audit logs survived restart!
        assert c2.get("/api/v1/psir/history", headers={"X-API-Key": "key-viewer-a"}).json()["total"] == 1
        assert c2.get("/api/v1/audit/logs", headers={"X-API-Key": "key-viewer-a"}).json()["total"] >= 2
