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
        assert "ZERO-DATA-EXPOSURE PRIVACY MODE ACTIVE" in seen_prompts[0]


def test_collision_free_placeholders_and_metadata_scrubbing() -> None:
    """Real data containing 'ENT_001' or '101'/'102' must never collide; metadata & observations must be scrubbed."""
    from mmve.llm import rehydrate_decision_mapping

    psir = _confidential_knapsack_psir()
    psir["problem_id"] = "pt_garuda_q4_secret_plan"
    psir["scope"]["instance_id"] = "garuda_2026_confidential"
    psir["scope"]["exclusions"] = ["Exclude SKU_Impor_VIP special batch 4250000"]
    psir["baseline"]["authority"] = "budi.santoso@garuda.co.id"
    psir["sources"][0]["document"] = "SAP_ERP_PROD_CONFIDENTIAL.xlsx"
    psir["data"]["items"] = ["ENT_001", "SKU_Impor_VIP", "SKU_Eksklusif_Z"]
    psir["data"]["weight_kg"] = {"ENT_001": "101", "SKU_Impor_VIP": "102", "SKU_Eksklusif_Z": "3100"}
    psir["data"]["value_idr"] = {"ENT_001": "4250000", "SKU_Impor_VIP": "5800000", "SKU_Eksklusif_Z": "7900000"}
    psir["observations"] = [
        {
            "id": "obs_dummy",
            "value_type": "real",
            "unit": "one",
            "axes": [],
            "description": "Tracking ENT_001 and SKU_Impor_VIP",
            "definition": {"op": "decision", "field": "pick", "keys": [{"const": "SKU_Impor_VIP"}]},
        }
    ]

    anon, vault = anonymize_psir(psir, PrivacyConfig(placeholder_base=101))
    anon_json = json.dumps(anon)

    # Prefix switched away from ENT_ because real entity literally named ENT_001
    assert vault.entity_prefix == "PRIV_ENT_"
    # Numeric placeholders strictly disjoint from real numbers ("101", "102", "3100", ...)
    real_nums = {"101", "102", "3100", "4250000", "5800000", "7900000", "4000"}
    assert set(vault.placeholder_to_real.keys()).isdisjoint(real_nums)

    # Zero leakage of confidential metadata, sources, authority, or entities
    for secret in (
        "pt_garuda_q4_secret_plan",
        "garuda_2026_confidential",
        "budi.santoso@garuda.co.id",
        "SAP_ERP_PROD_CONFIDENTIAL.xlsx",
        "SKU_Impor_VIP",
        "SKU_Eksklusif_Z",
        "4250000",
    ):
        assert secret not in anon_json

    # Observation AST literal entity anonymized & decision_mapping re-hydrates cleanly
    vip_pseudo = vault.entity_to_pseudonym["SKU_Impor_VIP"]
    assert anon["observations"][0]["definition"]["keys"][0]["const"] == vip_pseudo
    rehydrated_map = rehydrate_decision_mapping(
        [{"field": "pick", "variable": "x", "fixed_index": [vip_pseudo]}],
        vault,
    )
    assert rehydrated_map[0]["fixed_index"] == ["SKU_Impor_VIP"]


def test_hallucinated_pseudonym_caught_and_repaired_before_z3() -> None:
    """If LLM invents unknown pseudonym ENT_999, local audit rejects before Z3 and guides repair."""
    real_psir = _confidential_knapsack_psir()
    anon_psir, _ = anonymize_psir(real_psir)
    hallucinated_mir = _mir_from_anon_psir(anon_psir, relation="le")
    hallucinated_mir["sets"][0]["members"] = ["ENT_001", "ENT_002", "ENT_999"]
    good_mir = _mir_from_anon_psir(anon_psir, relation="le")
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    seen_prompts: list[str] = []

    def _responder(messages: list[Any], idx: int) -> str:
        seen_prompts.append("\n".join(str(m.content) for m in messages))
        chosen = hallucinated_mir if idx == 0 else good_mir
        return json.dumps({"mir": chosen, "decision_mapping": mapping, "rationale": f"try {idx + 1}"})

    engine = ModelGenerationEngine(ScriptedChatModel(responder=_responder), privacy_config=PrivacyConfig(enabled=True))
    gen_res, e2e = engine.generate_verify_and_solve(real_psir, max_repairs=2)

    assert gen_res.status == PipelineOutcomeStatus.VERIFIED
    assert gen_res.winning_result is not None
    assert gen_res.winning_result.attempts_used == 2
    assert gen_res.winning_result.history[0].failed_rules == ["PRIVACY_UNRESOLVED_PSEUDONYM"]
    assert "PRIVACY_UNRESOLVED_PSEUDONYM" in seen_prompts[1]
    assert "ENT_999" in seen_prompts[1]
    assert e2e is not None and e2e.solution_verification is not None
    assert e2e.solution_verification.recomputed_psir_objective_exact == "10050000"


def test_derived_bigm_constant_triggers_privacy_diagnostic_and_repairs() -> None:
    """If LLM hardcodes a derived constant ('500') instead of PSIR placeholder, repair feedback flags PRIVACY_DERIVED_CONSTANT."""
    real_psir = _confidential_knapsack_psir()
    anon_psir, _ = anonymize_psir(real_psir)
    bad_const_mir = _mir_from_anon_psir(anon_psir, relation="le")
    # LLM wrongly invents hardcoded capacity "500" instead of copying placeholder from anon_psir
    bad_const_mir["parameters"][2]["values"][0]["value"] = "500"
    good_mir = _mir_from_anon_psir(anon_psir, relation="le")
    mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]

    seen_prompts: list[str] = []

    def _responder(messages: list[Any], idx: int) -> str:
        seen_prompts.append("\n".join(str(m.content) for m in messages))
        chosen = bad_const_mir if idx == 0 else good_mir
        return json.dumps({"mir": chosen, "decision_mapping": mapping, "rationale": f"try {idx + 1}"})

    engine = ModelGenerationEngine(ScriptedChatModel(responder=_responder), privacy_config=PrivacyConfig(enabled=True))
    gen_res, e2e = engine.generate_verify_and_solve(real_psir, max_repairs=2)

    assert gen_res.status == PipelineOutcomeStatus.VERIFIED
    assert gen_res.winning_result is not None
    assert gen_res.winning_result.attempts_used == 2
    assert "PRIVACY_DERIVED_CONSTANT" in seen_prompts[1]
    assert "parameter:W=500" in seen_prompts[1]
    assert "4000" not in seen_prompts[1]
    assert e2e is not None and e2e.solution_verification is not None
    assert e2e.solution_verification.recomputed_psir_objective_exact == "10050000"


def test_behavioral_failures_redaction_and_strategy_hint_egress_barrier() -> None:
    """anonymize_repair_feedback must redact behavioral_failures; strategy_hint leaks must raise PrivacyLeakError."""
    from mmve.llm import RepairFeedback, anonymize_repair_feedback, generate_candidate_bundle
    from mmve.types import GateDecision

    real_psir = _confidential_knapsack_psir()
    anon_psir, vault = anonymize_psir(real_psir)

    fb = RepairFeedback(
        attempt=1,
        gate_decision=GateDecision.FAILED,
        failed_rules=["BEH-01"],
        behavioral_failures=[
            {
                "rule_id": "BEH-01",
                "detail": {
                    "decision": {"pick": {"SKU_Farmasi_Rahasia": "1"}},
                    "expected": "4250000",
                    "actual": "5800000",
                },
            }
        ],
        summary="Mismatch on SKU_Farmasi_Rahasia expected 4250000",
    )
    scrubbed = anonymize_repair_feedback(fb, vault)
    scrubbed_json = scrubbed.model_dump_json()
    assert "SKU_Farmasi_Rahasia" not in scrubbed_json
    assert "4250000" not in scrubbed_json
    assert "5800000" not in scrubbed_json
    assert "[REDACTED_COUNTEREXAMPLE_NUM]" in scrubbed_json

    # Hard egress barrier also catches leaks injected through strategy_hint
    dummy_model = ScriptedChatModel(responses=["{}"])
    with pytest.raises(PrivacyLeakError):
        generate_candidate_bundle(
            dummy_model,
            anon_psir,
            strategy_hint="Prioritize SKU_Farmasi_Rahasia profit 4250000",
            privacy_vault=vault,
        )


def test_concurrent_shared_langgraph_vault_isolation() -> None:
    """One compiled LangGraph reused concurrently across two different tenants must never cross-contaminate vaults."""
    from concurrent.futures import ThreadPoolExecutor

    from mmve.llm import build_mmve_langgraph
    from mmve.types import sha256_canonical_json

    psir_a = _confidential_knapsack_psir()
    psir_b = copy.deepcopy(psir_a)
    psir_b["problem_id"] = "tenant_b_knapsack"
    psir_b["data"] = {
        "items": ["TenantB_Alpha", "TenantB_Beta", "TenantB_Gamma"],
        "weight_kg": {"TenantB_Alpha": "700", "TenantB_Beta": "900", "TenantB_Gamma": "1800"},
        "value_idr": {"TenantB_Alpha": "1100000", "TenantB_Beta": "1900000", "TenantB_Gamma": "2500000"},
        "max_weight_kg": "2000",
    }

    def _dynamic_llm(messages: list[Any], _idx: int) -> str:
        # Parse the exact anonymized PSIR embedded in the human prompt
        human_text = str(messages[-1].content)
        start = human_text.index("Confirmed PSIR 0.1.0:\n") + len("Confirmed PSIR 0.1.0:\n")
        end = human_text.index("\n\nRelevant verified MIR")
        seen_anon = json.loads(human_text[start:end])
        mir = _mir_from_anon_psir(seen_anon, relation="le")
        return json.dumps(
            {"mir": mir, "decision_mapping": [{"field": "pick", "variable": "x", "mode": "direct"}], "rationale": "ok"}
        )

    shared_graph = build_mmve_langgraph(
        ScriptedChatModel(responder=_dynamic_llm),
        privacy_config=PrivacyConfig(enabled=True),
    )

    def _invoke(psir: dict[str, Any]) -> dict[str, Any]:
        return shared_graph.invoke(
            {
                "psir": psir,
                "psir_sha256_lock": sha256_canonical_json(psir),
                "attempt": 0,
                "max_repairs": 1,
                "candidate_mir": None,
                "anon_candidate_mir": None,
                "decision_mapping": None,
                "objective_regime": "deterministic",
                "objective_unit_scale": "1",
                "parse_error": None,
                "last_report": None,
                "repair_feedback": None,
                "history": [],
                "clarification_questions": [],
                "human_review_reason": "",
                "seen_mir_hashes": [],
                "total_tokens_used": 0,
                "last_attempt_tokens": 0,
                "privacy_summary": {},
                "privacy_session_id": None,
                "privacy_warnings": [],
            }
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_a = pool.submit(_invoke, psir_a)
        fut_b = pool.submit(_invoke, psir_b)
        res_a = fut_a.result()
        res_b = fut_b.result()

    assert res_a["status"] == PipelineOutcomeStatus.VERIFIED
    assert res_b["status"] == PipelineOutcomeStatus.VERIFIED
    assert res_a["candidate_mir"]["sets"][0]["members"] == ["SKU_Farmasi_Rahasia", "SKU_Impor_VIP", "SKU_Eksklusif_Z"]
    assert res_b["candidate_mir"]["sets"][0]["members"] == ["TenantB_Alpha", "TenantB_Beta", "TenantB_Gamma"]


def test_declarative_prose_redaction_strips_unindexed_company_names() -> None:
    """Unindexed company/project names in declarative prose MUST be redacted before LLM egress."""
    psir = _confidential_knapsack_psir()
    psir["scope"]["description"] = "Rencana rahasia PT_Nusantara_Internal untuk SKU_Farmasi_Rahasia."
    psir["assumptions"][0]["statement"] = "Kebijakan internal PT_Nusantara_Internal."
    psir["objective"]["statement"] = "Maksimalkan profit PT_Nusantara_Internal."

    anon, _ = anonymize_psir(psir, PrivacyConfig(enabled=True, scrub_prose=True, redact_declarative_prose=True))
    wire_str = json.dumps(anon)
    assert "PT_Nusantara_Internal" not in wire_str
    assert "SKU_Farmasi_Rahasia" not in wire_str
    assert anon["scope"]["description"] == "[REDACTED_PROSE]"
    assert anon["assumptions"][0]["statement"] == "[REDACTED_PROSE]"
    assert anon["objective"]["statement"] == "[REDACTED_PROSE]"


