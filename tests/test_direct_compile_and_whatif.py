"""Tests for Direct Deterministic PSIR->MIR Compiler, Readable Proof Summary, and Instant What-If API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from mmve.api import create_app
from mmve.gate import GatePolicy
from mmve.mir.psir_compiler import compile_declarative_psir_to_mir
from mmve.solver import verify_and_solve
from mmve.solver.audit_proof import build_post_solve_proof_summary, build_readable_formulation
from tests.test_declarative_and_model_gen import _knapsack_declarative_psir


def test_direct_compiler_passes_full_z3_and_highs() -> None:
    psir = _knapsack_declarative_psir()
    mir, mapping = compile_declarative_psir_to_mir(psir)

    res = verify_and_solve(
        psir=psir,
        mir=mir,
        decision_mapping=mapping,
        run_behavioral=False,
        run_formal=True,
        policy=GatePolicy.STRICT_FORMAL,
    )
    assert res.blocked_by_gate is False
    assert res.gate_decision == "PASSED_FORMALLY_VERIFIED"
    assert res.solver_result is not None
    assert res.solver_result.status == "OPTIMAL"
    assert res.solver_result.objective_value == 90.0
    assert res.solution_verification is not None
    assert res.solution_verification.status == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"

    formulation = build_readable_formulation(psir)
    assert formulation["problem_id"] == psir["problem_id"]
    assert len(formulation["constraints"]) >= 1
    assert len(formulation["editable_parameters"]) >= 1

    proof = build_post_solve_proof_summary(
        psir=psir,
        primal_values=res.solver_result.primal_values,
        solver_status=str(res.solver_result.status.value),
        objective_value=res.solver_result.objective_value,
        verification_status=str(res.solution_verification.status.value),
        compile_mode="direct_deterministic",
        total_ms=12.5,
    )
    assert proof["compile_mode"] == "direct_deterministic"
    assert len(proof["proof_layers"]) == 3
    assert len(proof["constraint_audit"]) >= 1
    assert all(row["passed"] is True for row in proof["constraint_audit"])


def test_api_what_if_and_direct_generate_and_solve() -> None:
    psir = _knapsack_declarative_psir()
    app = create_app()
    with TestClient(app) as client:
        # 1. Direct deterministic fast-path on /api/v1/generate-and-solve (provider != "mock")
        r_gen = client.post(
            "/api/v1/generate-and-solve",
            json={
                "confirmed_psir": psir,
                "provider": "gemini",
                "prefer_direct_compile": True,
                "require_psve_handoff": False,
            },
        )
        assert r_gen.status_code == 200
        body = r_gen.json()
        assert body["generation"]["status"] == "VERIFIED"
        assert body["generation"]["winning_result"]["total_tokens_used"] == 0
        assert body["solve"]["blocked_by_gate"] is False
        assert body["solve"]["solver_result"]["status"] == "OPTIMAL"
        assert body["solve"]["solver_result"]["objective_value"] == 90.0
        assert body["proof_summary"] is not None
        assert body["proof_summary"]["compile_mode"] == "direct_deterministic"

        # 2. Instant What-If simulator: increase max_weight_kg from 5 -> 7
        r_wi = client.post(
            "/api/v1/what-if",
            json={
                "base_psir": psir,
                "data_overrides": {"/data/max_weight_kg": 7},
            },
        )
        assert r_wi.status_code == 200
        wi = r_wi.json()
        assert wi["blocked_by_gate"] is False
        assert wi["gate_decision"] == "PASSED_FORMALLY_VERIFIED"
        assert wi["solver_status"] == "OPTIMAL"
        assert wi["objective_value"] is not None
        assert wi["objective_value"] > 90.0
        assert wi["proof_summary"] is not None
        assert wi["proof_summary"]["compile_mode"] == "direct_deterministic"
