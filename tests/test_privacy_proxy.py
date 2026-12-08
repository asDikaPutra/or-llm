"""Tests for Zero-Data-Exposure Privacy Proxy (anonymization, repair scrubbing, egress barrier, local re-hydration, HiGHS solve)."""

from __future__ import annotations

import copy
import json
from typing import Any

from fastapi.testclient import TestClient
import pytest

from mmve.api import create_app
from mmve.llm import (
    ModelGenerationEngine,
    PipelineOutcomeStatus,
    PrivacyConfig,
    PrivacyLeakError,
    ScriptedChatModel,
    anonymize_psir,
    assert_no_secret_leak,
    rehydrate_mir,
)
from mmve.solver import SolutionVerificationStatus


def _confidential_knapsack_psir() -> dict[str, Any]:
    """Realistic enterprise problem with confidential SKU names and real financial margins."""
    return {
        "problem_spec_version": "0.1.0",
        "problem_id": "secret_portfolio_knapsack",
        "revision": 1,
        "contract": "declarative",
        "scope": {
            "instance_id": "q4_secret_budget",
            "mode": "fixed_instance",
            "description": "Seleksi SKU_Farmasi_Rahasia, SKU_Impor_VIP, dan SKU_Eksklusif_Z dengan kapasitas 4000.",
            "exclusions": [],
        },
        "baseline": {"status": "confirmed", "authority": "cfo_office"},
        "sources": [{"id": "erp_q4", "kind": "erp_export", "document": "erp_confidential"}],
        "assumptions": [{"id": "K-A1", "statement": "Pemilihan biner 0 atau 1.", "status": "confirmed", "source_ids": ["erp_q4"]}],
        "open_questions": [],
        "data": {
            "items": ["SKU_Farmasi_Rahasia", "SKU_Impor_VIP", "SKU_Eksklusif_Z"],
            "weight_kg": {
                "SKU_Farmasi_Rahasia": "1500",
                "SKU_Impor_VIP": "2200",
                "SKU_Eksklusif_Z": "3100",
            },
            "value_idr": {
                "SKU_Farmasi_Rahasia": "4250000",
                "SKU_Impor_VIP": "5800000",
                "SKU_Eksklusif_Z": "7900000",
            },
            "max_weight_kg": "4000",
        },
        "data_provenance": [
            {"pointer": "/data/items", "source_id": "erp_q4", "transformation": "direct"},
            {"pointer": "/data/weight_kg", "source_id": "erp_q4", "transformation": "direct"},
            {"pointer": "/data/value_idr", "source_id": "erp_q4", "transformation": "direct"},
            {"pointer": "/data/max_weight_kg", "source_id": "erp_q4", "transformation": "direct"},
        ],
        "decision_space": [
            {"id": "pick", "shape": "total_map", "value_type": "real", "unit": "one", "axes": ["/data/items"]}
        ],
        "observations": [],
        "requirements": [
            {
                "id": "K-BIN",
                "rule": "binary_pick",
                "statement": "Setiap item dipilih 0 atau 1.",
                "source_ids": ["erp_q4"],
                "predicate": {
                    "op": "forall",
                    "for_each": [{"var": "i", "in": "/data/items"}],
                    "body": {"op": "is_binary", "arg": {"op": "decision", "field": "pick", "keys": [{"var": "i"}]}},
                },
            },
            {
                "id": "K-WEIGHT",
                "rule": "weight_limit",
                "statement": "Total berat tidak melebihi batas 4000 kg.",
                "source_ids": ["erp_q4"],
                "predicate": {
                    "op": "le",
                    "left": {
                        "op": "sum",
                        "for_each": [{"var": "i", "in": "/data/items"}],
                        "body": {
                            "op": "mul",
                            "left": {"op": "data", "pointer": "/data/weight_kg", "keys": [{"var": "i"}]},
                            "right": {"op": "decision", "field": "pick", "keys": [{"var": "i"}]},
                        },
                    },
                    "right": {"op": "data", "pointer": "/data/max_weight_kg"},
                },
            },
        ],
        "objective": {
            "id": "K-VALUE",
            "direction": "max",
            "unit": "idr",
            "statement": "Maksimalkan total nilai profit.",
            "source_ids": ["erp_q4"],
            "expression": {
                "op": "sum",
                "for_each": [{"var": "i", "in": "/data/items"}],
                "body": {
                    "op": "mul",
                    "left": {"op": "data", "pointer": "/data/value_idr", "keys": [{"var": "i"}]},
                    "right": {"op": "decision", "field": "pick", "keys": [{"var": "i"}]},
                },
            },
        },
    }


def _mir_from_anon_psir(anon_psir: dict[str, Any], *, relation: str = "le") -> dict[str, Any]:
    """Construct the exact MIR an LLM would emit solely from reading `anon_psir`."""
    d = anon_psir["data"]
    items = d["items"]
    return {
        "mir_version": "0.1.0",
        "model_id": "anon_knapsack_mir",
        "base_units": ["kg", "idr"],
        "sets": [{"id": "items", "members": list(items)}],
        "parameters": [
            {
                "id": "w",
                "for_each": [{"set": "items", "as": ["i"]}],
                "unit": {"kg": 1},
                "values": [{"key": [it], "value": d["weight_kg"][it]} for it in items],
            },
            {
                "id": "v",
                "for_each": [{"set": "items", "as": ["i"]}],
                "unit": {"idr": 1},
                "values": [{"key": [it], "value": d["value_idr"][it]} for it in items],
            },
            {
                "id": "W",
                "for_each": [],
                "unit": {"kg": 1},
                "values": [{"key": [], "value": d["max_weight_kg"]}],
            },
        ],
        "variables": [{"id": "x", "for_each": [{"set": "items", "as": ["i"]}], "unit": {}, "domain": "binary"}],
        "constraints": [
            {
                "id": "cap",
                "for_each": [],
                "relation": relation,
                "left": {
                    "op": "sum",
                    "over": {"set": "items", "as": ["i"]},
                    "body": {
                        "op": "mul",
                        "left": {"op": "parameter", "id": "w", "indices": [{"index": "i"}]},
                        "right": {"op": "variable", "id": "x", "indices": [{"index": "i"}]},
                    },
                },
                "right": {"op": "parameter", "id": "W", "indices": []},
            }
        ],
        "objective": {
            "id": "total_val",
            "sense": "max",
            "expression": {
                "op": "sum",
                "over": {"set": "items", "as": ["i"]},
                "body": {
                    "op": "mul",
                    "left": {"op": "parameter", "id": "v", "indices": [{"index": "i"}]},
                    "right": {"op": "variable", "id": "x", "indices": [{"index": "i"}]},
                },
            },
        },
    }


def test_anonymize_psir_hides_confidential_entities_and_numbers_and_blocks_leaks() -> None:
    real_psir = _confidential_knapsack_psir()
    anon_psir, vault = anonymize_psir(real_psir)

    assert vault.summary() == {"entities_pseudonymized": 3, "numeric_parameters_substituted": 7}
    anon_json = json.dumps(anon_psir)

    # Zero real entity names or financial/capacity values appear anywhere in anonymized PSIR
    for secret in ("SKU_Farmasi_Rahasia", "SKU_Impor_VIP", "SKU_Eksklusif_Z", "4250000", "5800000", "7900000", "1500", "2200", "3100", "4000"):
        assert secret not in anon_json

    # Hard egress barrier passes on anonymized PSIR and raises PrivacyLeakError if real secret leaks
    assert_no_secret_leak(anon_json, vault)
    with pytest.raises(PrivacyLeakError):
        assert_no_secret_leak("Leaked SKU_Farmasi_Rahasia margin", vault)
    with pytest.raises(PrivacyLeakError):
        assert_no_secret_leak("Leaked real profit 4250000", vault)

    # Re-hydration restores exact real entities & exact real rational numbers
    anon_mir = _mir_from_anon_psir(anon_psir)
    real_mir = rehydrate_mir(anon_mir, vault)
    assert real_mir["sets"][0]["members"] == ["SKU_Farmasi_Rahasia", "SKU_Impor_VIP", "SKU_Eksklusif_Z"]
    w_vals = {tuple(row["key"]): row["value"] for row in real_mir["parameters"][0]["values"]}
    v_vals = {tuple(row["key"]): row["value"] for row in real_mir["parameters"][1]["values"]}
    assert w_vals == {("SKU_Farmasi_Rahasia",): "1500", ("SKU_Impor_VIP",): "2200", ("SKU_Eksklusif_Z",): "3100"}
    assert v_vals == {("SKU_Farmasi_Rahasia",): "4250000", ("SKU_Impor_VIP",): "5800000", ("SKU_Eksklusif_Z",): "7900000"}
    assert real_mir["parameters"][2]["values"][0]["value"] == "4000"


def test_zero_data_exposure_full_repair_loop_and_local_highs_solve() -> None:
    real_psir = _confidential_knapsack_psir()
    anon_psir, _ = anonymize_psir(real_psir)
    bad_anon_mir = _mir_from_anon_psir(anon_psir, relation="ge")  # Attempt 1: flipped capacity sign!
    good_anon_mir = _mir_from_anon_psir(anon_psir, relation="le")  # Attempt 2: repaired!
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    outbound_prompts: list[str] = []

    def _cloud_llm_responder(messages: list[Any], idx: int) -> str:
        outbound_prompts.append("\n".join(str(m.content) for m in messages))
        chosen = bad_anon_mir if idx == 0 else good_anon_mir
        return json.dumps({"mir": chosen, "decision_mapping": mapping, "rationale": f"attempt {idx + 1}"})

    model = ScriptedChatModel(responder=_cloud_llm_responder)
    engine = ModelGenerationEngine(model, privacy_config=PrivacyConfig(enabled=True))

    gen_res, e2e = engine.generate_verify_and_solve(real_psir, max_repairs=2)

    assert gen_res.status == PipelineOutcomeStatus.VERIFIED
    assert gen_res.winning_result is not None
    assert gen_res.winning_result.attempts_used == 2
    assert gen_res.winning_result.privacy_mode_used is True
    assert gen_res.winning_result.privacy_summary == {
        "entities_pseudonymized": 3,
        "numeric_parameters_substituted": 7,
    }

    # PROOF OF ZERO-DATA-EXPOSURE across BOTH initial generation AND counterexample repair prompt!
    assert len(outbound_prompts) == 2
    for prompt in outbound_prompts:
        for secret in ("SKU_Farmasi_Rahasia", "SKU_Impor_VIP", "SKU_Eksklusif_Z", "4250000", "5800000", "7900000", "1500", "2200", "3100", "4000"):
            assert secret not in prompt, f"Confidential secret {secret!r} leaked to cloud LLM!"

    # Local MMVE + HiGHS solved on REAL data to exact optimum 4250000 + 5800000 = 10050000!
    assert e2e is not None and not e2e.blocked_by_gate
    assert e2e.solution_verification is not None
    assert e2e.solution_verification.status == SolutionVerificationStatus.VERIFIED_OPTIMAL_WITHIN_TOLERANCE
    assert e2e.solution_verification.recomputed_psir_objective_exact == "10050000"
    assert e2e.solution_verification.business_decision == {
        "pick": {"SKU_Farmasi_Rahasia": "1", "SKU_Impor_VIP": "1", "SKU_Eksklusif_Z": "0"}
    }


def test_fastapi_privacy_preview_and_private_generate_and_solve() -> None:
    real_psir = _confidential_knapsack_psir()
    anon_psir, _ = anonymize_psir(real_psir)
    good_anon_mir = _mir_from_anon_psir(anon_psir, relation="le")
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    seen_prompts: list[str] = []

    def _responder(messages: list[Any], _idx: int) -> str:
        seen_prompts.append("\n".join(str(m.content) for m in messages))
        return json.dumps({"mir": good_anon_mir, "decision_mapping": mapping, "rationale": "private clean"})

    app = create_app(chat_model_resolver=lambda _p, _m: ScriptedChatModel(responder=_responder))
    with TestClient(app) as client:
        # 1. Privacy preview endpoint
        r_prev = client.post("/api/v1/privacy/preview", json={"psir": real_psir})
        assert r_prev.status_code == 200
        prev = r_prev.json()
        assert prev["summary"] == {"entities_pseudonymized": 3, "numeric_parameters_substituted": 7}
        assert "SKU_Farmasi_Rahasia" not in json.dumps(prev["anonymized_psir"])
        assert "4250000" not in json.dumps(prev["anonymized_psir"])

        # 2. Generate-and-solve with privacy_config enabled
        r_sol = client.post(
            "/api/v1/generate-and-solve",
            json={
                "confirmed_psir": real_psir,
                "provider": "mock",
                "privacy_config": {"enabled": True},
            },
        )
        assert r_sol.status_code == 200
        body = r_sol.json()
        assert body["generation"]["status"] == "VERIFIED"
        assert body["generation"]["winning_result"]["privacy_mode_used"] is True
        assert body["solve"]["solution_verification"]["recomputed_psir_objective_exact"] == "10050000"
        assert "SKU_Farmasi_Rahasia" not in seen_prompts[0]
        assert "4250000" not in seen_prompts[0]
