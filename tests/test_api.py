"""Automated tests for the MMVE FastAPI HTTP & SSE service (v1)."""

from __future__ import annotations

import copy
import json
from typing import Any

from fastapi.testclient import TestClient

from mmve.api import create_app
from mmve.llm import ScriptedChatModel
from tests.test_declarative_and_model_gen import _knapsack_declarative_psir, _knapsack_mir


def test_health_meta_and_cors_headers() -> None:
    app = create_app(cors_origins=["http://localhost:3000"])
    with TestClient(app) as client:
        resp = client.get("/health", headers={"Origin": "http://localhost:3000"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["solver_backend"] == "highspy"
        assert "declarative" in body["supported_contracts"]
        assert "IP-KNAPSACK-SELECTION" in body["modeling_patterns"]
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:3000"

        meta = client.get("/api/v1/meta")
        assert meta.status_code == 200
        assert meta.json()["service"] == "mmve-api"


def test_psir_lifecycle_extract_validate_confirm_and_revise() -> None:
    draft = _knapsack_declarative_psir()
    draft["baseline"] = {"status": "draft"}
    draft["assumptions"][0]["status"] = "proposed"
    draft["open_questions"] = [{"id": "Q1", "question": "Apakah biner?", "status": "open"}]

    model = ScriptedChatModel(responses=[json.dumps(draft)])
    app = create_app(chat_model_resolver=lambda _p, _m: model)

    with TestClient(app) as client:
        # 1. Extract draft PSIR
        r_ext = client.post(
            "/api/v1/psir/extract",
            json={"user_requirements": "Pilih item biner kapasitas 5 kg", "provider": "mock"},
        )
        assert r_ext.status_code == 200
        ext = r_ext.json()
        assert ext["proposal"]["psir"]["baseline"]["status"] == "draft"
        assert ext["clarification"]["ready_to_confirm"] is False
        assert len(ext["clarification"]["open_questions"]) == 1

        # 2. Validate draft PSIR (PRE-02 INCONCLUSIVE, PRE-03 PASSED)
        r_val = client.post("/api/v1/psir/validate", json={"psir": ext["proposal"]["psir"]})
        assert r_val.status_code == 200
        val = r_val.json()
        assert val["pre01_status"] == "PASSED"
        assert val["pre02_status"] == "INCONCLUSIVE"
        assert val["pre03_status"] == "PASSED"

        # 3. Confirm PSIR with answers + assumptions -> SHA-256 baseline lock
        r_conf = client.post(
            "/api/v1/psir/confirm",
            json={
                "draft_psir": ext["proposal"]["psir"],
                "authority": "ops_manager",
                "question_resolutions": {"Q1": "Ya, biner 0/1."},
                "confirm_assumption_ids": ["K-A1"],
            },
        )
        assert r_conf.status_code == 200
        conf = r_conf.json()
        assert conf["confirmed_psir"]["baseline"]["status"] == "confirmed"
        assert len(conf["psir_sha256"]) == 64
        assert conf["revision"] == 1

        # 4. Revise requirement -> increments revision & resets baseline to draft
        r_rev = client.post(
            "/api/v1/psir/revise",
            json={
                "psir": conf["confirmed_psir"],
                "requirement_id": "K-WEIGHT",
                "new_statement": "Total berat item terpilih <= 6 kg.",
                "data_updates": {"max_weight_kg": "6"},
            },
        )
        assert r_rev.status_code == 200
        rev = r_rev.json()
        assert rev["revision"] == 2
        assert rev["draft_psir"]["baseline"]["status"] == "draft"
        assert rev["draft_psir"]["data"]["max_weight_kg"] == "6"


def test_sync_verify_solve_and_gate_blocking() -> None:
    psir = _knapsack_declarative_psir()
    mir = _knapsack_mir()
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    app = create_app()
    with TestClient(app) as client:
        # Valid verify
        r_ver = client.post(
            "/api/v1/verify",
            json={"psir": psir, "mir": mir, "decision_mapping": mapping},
        )
        assert r_ver.status_code == 200
        assert r_ver.json()["gate"]["decision"] == "PASSED_FORMALLY_VERIFIED"

        # Valid solve -> HiGHS optimal 90 + independent solution verified
        r_sol = client.post(
            "/api/v1/solve",
            json={"psir": psir, "mir": mir, "decision_mapping": mapping},
        )
        assert r_sol.status_code == 200
        sol = r_sol.json()
        assert sol["blocked_by_gate"] is False
        assert sol["solution_verification"]["status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"
        assert sol["solution_verification"]["recomputed_psir_objective_exact"] == "90"

        # Mutated MIR -> blocked by gate, solver never invoked
        bad_mir = copy.deepcopy(mir)
        bad_mir["constraints"][0]["relation"] = "ge"
        r_bad = client.post(
            "/api/v1/solve",
            json={"psir": psir, "mir": bad_mir, "decision_mapping": mapping},
        )
        assert r_bad.status_code == 200
        bad = r_bad.json()
        assert bad["blocked_by_gate"] is True
        assert bad["gate_decision"] == "FAILED"
        assert bad["solver_result"] is None


def test_sync_generate_and_solve_with_psir_lock_guard() -> None:
    psir = _knapsack_declarative_psir()
    mir = _knapsack_mir()
    bad_mir = copy.deepcopy(mir)
    bad_mir["objective"]["sense"] = "min"
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    model = ScriptedChatModel(
        responses=[
            json.dumps({"mir": bad_mir, "decision_mapping": mapping, "rationale": "attempt 1 faulty"}),
            json.dumps({"mir": mir, "decision_mapping": mapping, "rationale": "attempt 2 fixed"}),
        ]
    )
    app = create_app(chat_model_resolver=lambda _p, _m: model)

    with TestClient(app) as client:
        # Wrong SHA-256 lock -> 409 Conflict
        r_conflict = client.post(
            "/api/v1/generate-and-solve",
            json={
                "confirmed_psir": psir,
                "psir_sha256": "0" * 64,
                "provider": "mock",
            },
        )
        assert r_conflict.status_code == 409

        # Valid generation + bounded repair + HiGHS solve + solution verification
        r_ok = client.post(
            "/api/v1/generate-and-solve",
            json={
                "confirmed_psir": psir,
                "provider": "mock",
                "max_repairs": 2,
                "num_candidates": 1,
            },
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["generation"]["status"] == "VERIFIED"
        assert body["solve"]["blocked_by_gate"] is False
        assert body["solve"]["solution_verification"]["recomputed_psir_objective_exact"] == "90"


def test_async_jobs_idempotency_sse_and_webhook_delivery() -> None:
    psir = _knapsack_declarative_psir()
    mir = _knapsack_mir()
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    webhook_calls: list[tuple[str, dict[str, Any]]] = []

    def _fake_webhook(url: str, payload: dict[str, Any]) -> bool:
        webhook_calls.append((url, payload))
        return True

    model = ScriptedChatModel(
        responses=[json.dumps({"mir": mir, "decision_mapping": mapping, "rationale": "clean"})]
    )
    app = create_app(
        max_workers=2,
        chat_model_resolver=lambda _p, _m: model,
        webhook_sender=_fake_webhook,
    )

    with TestClient(app) as client:
        # 1. Submit async solve job with Idempotency-Key + webhook
        r_sub1 = client.post(
            "/api/v1/jobs/solve",
            headers={"Idempotency-Key": "erp-order-42"},
            json={
                "psir": psir,
                "mir": mir,
                "decision_mapping": mapping,
                "webhook_url": "https://erp.example.internal/mmve-callback",
            },
        )
        assert r_sub1.status_code == 202
        sub1 = r_sub1.json()
        assert sub1["deduplicated"] is False
        job_id = sub1["job_id"]

        # 2. Retry with same Idempotency-Key -> deduplicated!
        r_sub2 = client.post(
            "/api/v1/jobs/solve",
            headers={"Idempotency-Key": "erp-order-42"},
            json={"psir": psir, "mir": mir, "decision_mapping": mapping},
        )
        assert r_sub2.status_code == 202
        sub2 = r_sub2.json()
        assert sub2["deduplicated"] is True
        assert sub2["job_id"] == job_id

        # 3. Stream SSE events until terminal done event
        with client.stream("GET", sub1["events_url"]) as sse:
            assert sse.status_code == 200
            raw_stream = "".join(sse.iter_text())
        assert "event: progress" in raw_stream
        assert "event: done" in raw_stream
        assert '"SUCCEEDED"' in raw_stream

        # 4. Wait & verify job result + webhook delivery
        app.state.job_manager.wait_for(job_id, timeout=10.0)
        r_job = client.get(sub1["status_url"])
        assert r_job.status_code == 200
        job = r_job.json()
        assert job["status"] == "SUCCEEDED"
        assert job["result"]["solution_verification"]["recomputed_psir_objective_exact"] == "90"
        assert len(webhook_calls) == 1
        assert webhook_calls[0][0] == "https://erp.example.internal/mmve-callback"
        assert webhook_calls[0][1]["job_id"] == job_id

        # 5. Async generate-and-solve job
        r_gen_job = client.post(
            "/api/v1/jobs/generate-and-solve",
            json={"confirmed_psir": psir, "provider": "mock", "max_repairs": 1},
        )
        assert r_gen_job.status_code == 202
        gen_job_id = r_gen_job.json()["job_id"]
        done_gen = app.state.job_manager.wait_for(gen_job_id, timeout=10.0)
        assert done_gen is not None and done_gen.status.value == "SUCCEEDED"
        assert done_gen.result["generation"]["status"] == "VERIFIED"
        assert done_gen.result["solve"]["solution_verification"]["recomputed_psir_objective_exact"] == "90"

        # 6. List jobs endpoint
        r_list = client.get("/api/v1/jobs")
        assert r_list.status_code == 200
        assert r_list.json()["total"] == 2
