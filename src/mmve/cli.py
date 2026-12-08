"""Command-line interface (CLI) for MMVE end-to-end verification, LLM repair, and HiGHS solving.

Commands:
- `mmve demo`       : Interactive offline end-to-end demo (no API key required)
- `mmve verify`     : Run 8-stage MMVE verification on a PSIR + MIR pair (or fixture profile)
- `mmve solve`      : Run MMVE Gate -> Deterministic Compiler -> HiGHS -> Independent Solution Verifier
- `mmve llm-solve`  : Run LangChain/LangGraph LLM pipeline -> MMVE Gate -> HiGHS -> Solution Verifier
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
from typing import Any, Sequence

from mmve.engine import verify_candidate
from mmve.llm import (
    PipelineOutcomeStatus,
    ScriptedChatModel,
    confirm_psir,
    run_llm_verification_pipeline,
)
from mmve.report import VerificationReport
from mmve.solver import (
    EndToEndSolveResult,
    SolverOptions,
    solve_verified_llm_result,
    verify_and_solve,
)
from mmve.types import GateDecision, GatePolicy, RuleStatus, load_strict_json_file


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _default_verification_spec_path() -> Path:
    return _repo_root() / "fixtures" / "problem_spec" / "verification.json"


def _load_fixture_profile(profile_id: str) -> dict[str, Any]:
    spec_path = _default_verification_spec_path()
    spec_data, _ = load_strict_json_file(spec_path)
    for prof in spec_data.get("profiles", []):
        if prof["id"] == profile_id:
            spec_dir = spec_path.parent
            psir_path = spec_dir / prof["problem"]["file"]
            mir_path = _repo_root() / prof["candidate"]["file"]
            psir, _ = load_strict_json_file(psir_path)
            mir, _ = load_strict_json_file(mir_path)
            return {
                "profile_id": profile_id,
                "psir": psir,
                "mir": mir,
                "decision_mapping": prof["decision_mapping"],
                "checks": prof.get("checks"),
                "cases": prof.get("cases"),
                "preferences": prof.get("preferences"),
            }
    available = [p["id"] for p in spec_data.get("profiles", [])]
    raise ValueError(f"Unknown profile {profile_id!r}. Available: {available}")


def _load_chat_model(provider: str, model_name: str | None) -> Any:
    """Instantiate a LangChain BaseChatModel for the requested provider."""
    provider = provider.lower()
    if provider == "openai":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError as exc:
            raise RuntimeError("Install provider package first: pip install 'mmve[openai]'") from exc
        return ChatOpenAI(model=model_name or "gpt-4o-mini", temperature=0)
    if provider == "gemini":
        import os

        resolved_model = model_name or os.environ.get("MMVE_GEMINI_MODEL", "gemini-3.5-flash")
        try:
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(model=resolved_model, temperature=0)
        except ImportError:
            from mmve.llm.gemini_rest import GeminiAIStudioChatModel

            return GeminiAIStudioChatModel(model=resolved_model, temperature=0.0)
    if provider == "anthropic":
        try:
            from langchain_anthropic import ChatAnthropic
        except ImportError as exc:
            raise RuntimeError("Install provider package first: pip install 'mmve[anthropic]'") from exc
        return ChatAnthropic(model=model_name or "claude-3-5-sonnet-latest", temperature=0)
    if provider == "ollama":
        try:
            from langchain_ollama import ChatOllama
        except ImportError as exc:
            raise RuntimeError("Install provider package first: pip install 'mmve[ollama]'") from exc
        return ChatOllama(model=model_name or "llama3.1", temperature=0)
    raise ValueError(f"Unsupported provider {provider!r}. Choose from: openai, gemini, anthropic, ollama")


def _print_rule(title: str) -> None:
    print(f"\n{'=' * 72}")
    print(f"  {title}")
    print(f"{'=' * 72}")


def _print_verification_summary(report: VerificationReport) -> None:
    passed = sum(1 for r in report.rules if r.status == RuleStatus.PASSED)
    failed = [r for r in report.rules if r.status == RuleStatus.FAILED]
    inconclusive = [r for r in report.rules if r.status == RuleStatus.INCONCLUSIVE]
    na = sum(1 for r in report.rules if r.status == RuleStatus.NOT_APPLICABLE)

    print(f"  Gate Decision  : {report.gate.decision.value}")
    print(f"  Evidence Level : {report.gate.evidence_level} (policy={report.gate.policy.value})")
    model_cls = report.scope.model_class.value if report.scope.model_class else "unknown"
    print(f"  Scope          : {report.scope.mode} | instance={report.scope.instance_id} | model_class={model_cls}")
    print(f"  Rule Breakdown : PASSED={passed}, FAILED={len(failed)}, INCONCLUSIVE={len(inconclusive)}, N/A={na}")
    if failed:
        print("  Failed Rules   :")
        for r in failed:
            ce = r.evidence.get("counterexample")
            extra = f" | counterexample={ce}" if ce else ""
            print(f"    - {r.rule_id} ({r.module}){extra}")
    if inconclusive:
        print("  Inconclusive   :")
        for r in inconclusive:
            print(f"    - {r.rule_id} ({r.module})")


def _print_e2e_summary(e2e: EndToEndSolveResult) -> None:
    print("\n[Tahap A] MMVE Verification Gate (8 Tahap)")
    _print_verification_summary(e2e.verification_report)

    if e2e.blocked_by_gate:
        print("\n[Tahap B] Compiler & Solver")
        print(f"  STATUS         : DIBLOKIR OLEH GATE ({e2e.gate_decision})")
        print("  Solver Invoked : False (kandidat tidak valid/belum terverifikasi tidak pernah dikirim ke HiGHS)")
        return

    assert e2e.compiled_summary is not None
    assert e2e.solver_result is not None
    assert e2e.solution_verification is not None

    cs = e2e.compiled_summary
    sr = e2e.solver_result
    sv = e2e.solution_verification

    print("\n[Tahap B] Deterministic Compiler (MIR -> CompiledOptimizationModel)")
    print(f"  Model Class    : {cs.model_class} | cols={cs.num_columns} (int={cs.num_integer_columns}) | rows={cs.num_rows} | const_rows={cs.num_constant_rows}")
    print(f"  Compiled SHA   : {cs.compiled_sha256[:16]}... | float_quantization_loss={cs.quantization_loss_detected}")

    print("\n[Tahap C] HiGHS Solver (highspy)")
    print(f"  Solver         : {sr.solver_name} {sr.solver_version} ({sr.runtime_ms:.2f} ms)")
    print(f"  Solver Status  : {sr.status.value} (raw={sr.raw_status})")
    if sr.objective_value is not None:
        print(f"  Solver Obj     : {sr.objective_value:.6g} | dual_bound={sr.dual_bound} | mip_rel_gap={sr.mip_rel_gap}")

    print("\n[Tahap D] Independent Solution Verifier (MIR Eksak + Oracle PSIR)")
    print(f"  Verif Status   : {sv.status.value}")
    if sv.recomputed_mir_objective_exact is not None:
        print(f"  Exact MIR Obj  : {sv.recomputed_mir_objective_exact} (exact_rational_feasible={sv.exact_rational_feasible})")
    if sv.recomputed_psir_objective_exact is not None:
        print(f"  Exact PSIR Obj : {sv.recomputed_psir_objective_exact}")
    if sv.business_decision is not None:
        print(f"  Business Dec.  : {json.dumps(sv.business_decision)}")
    if sv.derived_observations is not None:
        print(f"  Observations   : {json.dumps(sv.derived_observations)}")
    check_summary = ", ".join(f"{c.check_id}={'OK' if c.passed else 'FAIL'}" for c in sv.checks)
    if check_summary:
        print(f"  Checks         : {check_summary}")
    if sv.violations:
        print(f"  Violations     : {sv.violations}")


def _run_demo_scenario(scenario: str, *, as_json: bool = False) -> dict[str, Any]:
    if scenario == "production":
        prof = _load_fixture_profile("production_fixed")
        confirmed_psir, psir_sha = confirm_psir(prof["psir"], authority="demo_user")
        bad_mir = copy.deepcopy(prof["mir"])
        bad_mir["objective"]["sense"] = "min"  # LLM flips max -> min

        model = ScriptedChatModel(
            responses=[
                json.dumps({"mir": bad_mir, "decision_mapping": prof["decision_mapping"], "rationale": "Draft 1 (salah arah objektif: min alih-alih max)"}),
                json.dumps({"mir": prof["mir"], "decision_mapping": prof["decision_mapping"], "rationale": "Draft 2 (diperbaiki ke max sesuai counterexample MMVE)"}),
            ]
        )
        title = "DEMO 1 (LP — Alokasi Produksi): LLM Salah Arah Objektif -> Repair -> HiGHS -> Verifikasi Solusi"
    elif scenario == "shift":
        prof = _load_fixture_profile("shift_assignment_fixed")
        confirmed_psir, psir_sha = confirm_psir(prof["psir"], authority="demo_user")
        bad_mir = copy.deepcopy(prof["mir"])
        bad_mir["variables"][0]["domain"] = "real"  # LLM relaxes binary -> real

        model = ScriptedChatModel(
            responses=[
                json.dumps({"mir": bad_mir, "decision_mapping": prof["decision_mapping"], "rationale": "Draft 1 (salah domain: real alih-alih binary)"}),
                json.dumps({"mir": prof["mir"], "decision_mapping": prof["decision_mapping"], "rationale": "Draft 2 (diperbaiki ke binary)"}),
            ]
        )
        title = "DEMO 2 (IP Biner — Penugasan Sif): LLM Relaksasi Biner -> Repair -> HiGHS -> Verifikasi Solusi"
    elif scenario == "inventory":
        prof = _load_fixture_profile("inventory_fixed")
        confirmed_psir, psir_sha = confirm_psir(prof["psir"], authority="demo_user")
        bad_mir = copy.deepcopy(prof["mir"])
        bad_mir["constraints"] = [c for c in bad_mir["constraints"] if c["id"] != "order_when_open"]

        model = ScriptedChatModel(
            responses=[
                json.dumps({"mir": bad_mir, "decision_mapping": prof["decision_mapping"], "rationale": "Draft 1 (lupa kendala aktivasi order_when_open)"}),
                json.dumps({"mir": prof["mir"], "decision_mapping": prof["decision_mapping"], "rationale": "Draft 2 (menambahkan kembali kendala aktivasi)"}),
            ]
        )
        title = "DEMO 3 (MILP — Persediaan Berbiaya Tetap): LLM Lupa Kendala Aktivasi -> Repair -> HiGHS -> Verifikasi Solusi"
    elif scenario == "blocked":
        prof = _load_fixture_profile("inventory_fixed")
        confirmed_psir, psir_sha = confirm_psir(prof["psir"], authority="demo_user")
        bad_mir = copy.deepcopy(prof["mir"])
        bad_mir["constraints"] = [c for c in bad_mir["constraints"] if c["id"] != "order_when_open"]

        model = ScriptedChatModel(
            responses=[
                json.dumps({"mir": bad_mir, "decision_mapping": prof["decision_mapping"], "rationale": "Draft 1 (cacat)"}),
                json.dumps({"mir": bad_mir, "decision_mapping": prof["decision_mapping"], "rationale": "Draft 2 (masih cacat)"}),
                json.dumps({"mir": bad_mir, "decision_mapping": prof["decision_mapping"], "rationale": "Draft 3 (masih cacat)"}),
            ]
        )
        title = "DEMO 4 (Safety Gate — Unrecoverable Fault): LLM Gagal Memperbaiki -> Diblokir & Escalate Human Review"
    elif scenario == "knapsack":
        # Brand-new 0-1 Knapsack domain using contract="declarative" (ZERO custom Python oracle!)
        knapsack_psir = {
            "problem_spec_version": "0.1.0",
            "problem_id": "knapsack_01_demo",
            "revision": 1,
            "contract": "declarative",
            "scope": {"instance_id": "knapsack_3items", "mode": "fixed_instance", "description": "Pemilihan 3 item biner kapasitas 5 kg.", "exclusions": []},
            "baseline": {"status": "draft"},
            "sources": [{"id": "src1", "kind": "demo", "document": "cli_demo"}],
            "assumptions": [{"id": "K-A1", "statement": "Setiap item dipilih 0 atau 1 kali.", "status": "confirmed", "source_ids": ["src1"]}],
            "open_questions": [],
            "data": {
                "items": ["I1", "I2", "I3"],
                "weight_kg": {"I1": "2", "I2": "3", "I3": "4"},
                "value_idr": {"I1": "40", "I2": "50", "I3": "70"},
                "max_weight_kg": "5",
            },
            "data_provenance": [
                {"pointer": "/data/items", "source_id": "src1", "transformation": "direct"},
                {"pointer": "/data/weight_kg", "source_id": "src1", "transformation": "direct"},
                {"pointer": "/data/value_idr", "source_id": "src1", "transformation": "direct"},
                {"pointer": "/data/max_weight_kg", "source_id": "src1", "transformation": "direct"},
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
                    "source_ids": ["src1"],
                    "predicate": {
                        "op": "forall",
                        "for_each": [{"var": "i", "in": "/data/items"}],
                        "body": {"op": "is_binary", "arg": {"op": "decision", "field": "pick", "keys": [{"var": "i"}]}},
                    },
                },
                {
                    "id": "K-WEIGHT",
                    "rule": "weight_limit",
                    "statement": "Total berat item terpilih <= 5 kg.",
                    "source_ids": ["src1"],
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
                "statement": "Maksimalkan total nilai item terpilih.",
                "source_ids": ["src1"],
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
        knapsack_mir = {
            "mir_version": "0.1.0",
            "model_id": "knapsack_01_mir",
            "base_units": ["kg", "idr"],
            "sets": [{"id": "items", "members": ["I1", "I2", "I3"]}],
            "parameters": [
                {"id": "w", "for_each": [{"set": "items", "as": ["i"]}], "unit": {"kg": 1}, "values": [{"key": ["I1"], "value": "2"}, {"key": ["I2"], "value": "3"}, {"key": ["I3"], "value": "4"}]},
                {"id": "v", "for_each": [{"set": "items", "as": ["i"]}], "unit": {"idr": 1}, "values": [{"key": ["I1"], "value": "40"}, {"key": ["I2"], "value": "50"}, {"key": ["I3"], "value": "70"}]},
                {"id": "W", "for_each": [], "unit": {"kg": 1}, "values": [{"key": [], "value": "5"}]},
            ],
            "variables": [{"id": "x", "for_each": [{"set": "items", "as": ["i"]}], "unit": {}, "domain": "binary"}],
            "constraints": [
                {
                    "id": "cap",
                    "for_each": [],
                    "relation": "le",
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
        knapsack_mapping = [{"field": "pick", "variable": "x", "mode": "direct"}]
        prof = {"checks": None, "cases": None, "preferences": None}
        confirmed_psir, psir_sha = confirm_psir(knapsack_psir, authority="demo_user")
        bad_mir = copy.deepcopy(knapsack_mir)
        bad_mir["constraints"][0]["relation"] = "ge"  # LLM flips capacity <= to >=

        model = ScriptedChatModel(
            responses=[
                json.dumps({"mir": bad_mir, "decision_mapping": knapsack_mapping, "rationale": "Draft 1 (tanda kapasitas terbalik >=)"}),
                json.dumps({"mir": knapsack_mir, "decision_mapping": knapsack_mapping, "rationale": "Draft 2 (diperbaiki ke <=)"}),
            ]
        )
        title = "DEMO 5 (Declarative PSIR — 0-1 Knapsack, Zero Custom Oracle): LLM Salah Tanda -> Repair -> HiGHS"
    else:
        raise ValueError(f"Unknown demo scenario: {scenario!r}")

    llm_res = run_llm_verification_pipeline(
        model,
        confirmed_psir,
        max_repairs=2,
        checks=prof["checks"],
        cases=prof["cases"],
        preferences=prof["preferences"],
    )
    e2e = solve_verified_llm_result(
        pipeline_result=llm_res,
        confirmed_psir=confirmed_psir,
    )

    payload = {
        "scenario": scenario,
        "psir_sha256": psir_sha,
        "llm_pipeline": llm_res.model_dump(mode="json"),
        "end_to_end_solve": e2e.model_dump(mode="json"),
    }

    if not as_json:
        _print_rule(title)
        print(f"  PSIR Baseline  : {confirmed_psir['problem_id']} (rev={confirmed_psir['revision']}, contract={confirmed_psir['contract']}, sha256={psir_sha[:16]}...)")
        print(f"  LLM Trajectory : {llm_res.attempts_used} attempt(s) -> pipeline_status={llm_res.status.value}")
        for h in llm_res.history:
            print(
                f"    Attempt #{h.attempt}: gate={h.gate_decision.value}, "
                f"evidence={h.evidence_level}, failed={h.failed_rules}, elapsed={h.elapsed_ms:.1f}ms"
            )
            if h.repair_feedback and h.repair_feedback.formal_counterexamples:
                print(f"      -> Feedback Counterexample: {h.repair_feedback.formal_counterexamples[0]}")
        if llm_res.status != PipelineOutcomeStatus.VERIFIED:
            print(f"  Escalation     : {llm_res.human_review_reason}")
        _print_e2e_summary(e2e)

    return payload


def _cmd_demo(args: argparse.Namespace) -> int:
    scenarios = (
        ["production", "shift", "inventory", "knapsack", "blocked"]
        if args.scenario == "all"
        else [args.scenario]
    )
    outputs = [_run_demo_scenario(s, as_json=args.json) for s in scenarios]
    if args.json:
        print(json.dumps(outputs if len(outputs) > 1 else outputs[0], indent=2))
    else:
        print("\nDemo selesai. Gunakan `--json` untuk output terstruktur atau `mmve --help` untuk perintah lain.")
    return 0


def _load_psir_mir_mapping(args: argparse.Namespace) -> dict[str, Any]:
    if getattr(args, "profile", None):
        return _load_fixture_profile(args.profile)
    if not (args.psir and args.mir and args.mapping):
        raise ValueError("Specify either `--profile <id>` or all of `--psir`, `--mir`, and `--mapping`.")
    psir, _ = load_strict_json_file(args.psir)
    mir, _ = load_strict_json_file(args.mir)
    mapping, _ = load_strict_json_file(args.mapping)
    return {
        "profile_id": Path(args.mir).stem,
        "psir": psir,
        "mir": mir,
        "decision_mapping": mapping,
        "checks": None,
        "cases": None,
        "preferences": None,
    }


def _cmd_verify(args: argparse.Namespace) -> int:
    bundle = _load_psir_mir_mapping(args)
    policy = GatePolicy.STRICT_FORMAL if args.policy == "strict_formal" else GatePolicy.BEHAVIORAL_DIAGNOSTIC
    report = verify_candidate(
        psir=bundle["psir"],
        mir=bundle["mir"],
        decision_mapping=bundle["decision_mapping"],
        checks=bundle["checks"],
        cases=bundle["cases"],
        preferences=bundle["preferences"],
        profile_id=bundle["profile_id"],
        policy=policy,
    )
    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        _print_rule(f"MMVE Verification Report — {bundle['profile_id']}")
        _print_verification_summary(report)
    return 0 if report.gate.decision == GateDecision.PASSED_FORMALLY_VERIFIED else 2


def _cmd_solve(args: argparse.Namespace) -> int:
    bundle = _load_psir_mir_mapping(args)
    e2e = verify_and_solve(
        psir=bundle["psir"],
        mir=bundle["mir"],
        decision_mapping=bundle["decision_mapping"],
        checks=bundle["checks"],
        cases=bundle["cases"],
        preferences=bundle["preferences"],
        profile_id=bundle["profile_id"],
        solver_options=SolverOptions(time_limit_s=args.time_limit, threads=args.threads),
    )
    if args.json:
        print(e2e.model_dump_json(indent=2))
    else:
        _print_rule(f"MMVE End-to-End Verify & Solve — {bundle['profile_id']}")
        _print_e2e_summary(e2e)
    return 0 if not e2e.blocked_by_gate else 2


def _cmd_llm_solve(args: argparse.Namespace) -> int:
    if args.profile:
        bundle = _load_fixture_profile(args.profile)
        psir = bundle["psir"]
        checks, cases, preferences = bundle["checks"], bundle["cases"], bundle["preferences"]
    elif args.psir:
        psir, _ = load_strict_json_file(args.psir)
        checks, cases, preferences = None, None, None
    else:
        raise ValueError("Specify `--psir <path>` or `--profile <id>`.")

    if args.provider == "mock":
        if not args.profile:
            raise ValueError("`--provider mock` requires `--profile <production_fixed|shift_assignment_fixed|inventory_fixed>`.")
        chat_model: Any = ScriptedChatModel(
            responses=[
                json.dumps(
                    {
                        "mir": bundle["mir"],
                        "decision_mapping": bundle["decision_mapping"],
                        "rationale": "Offline mock candidate",
                    }
                )
            ]
        )
    else:
        chat_model = _load_chat_model(args.provider, args.model)

    llm_res = run_llm_verification_pipeline(
        chat_model,
        psir,
        max_repairs=args.max_repairs,
        checks=checks,
        cases=cases,
        preferences=preferences,
    )
    e2e = solve_verified_llm_result(
        pipeline_result=llm_res,
        confirmed_psir=psir,
        solver_options=SolverOptions(time_limit_s=args.time_limit, threads=args.threads),
    )

    if args.json:
        print(
            json.dumps(
                {
                    "llm_pipeline": llm_res.model_dump(mode="json"),
                    "end_to_end_solve": e2e.model_dump(mode="json"),
                },
                indent=2,
            )
        )
    else:
        _print_rule(f"MMVE LLM -> Verify -> Solve (provider={args.provider})")
        print(f"  LLM Attempts   : {llm_res.attempts_used} -> status={llm_res.status.value}")
        for h in llm_res.history:
            print(f"    Attempt #{h.attempt}: gate={h.gate_decision.value}, failed={h.failed_rules}, elapsed={h.elapsed_ms:.1f}ms")
        _print_e2e_summary(e2e)

    return 0 if (llm_res.status == PipelineOutcomeStatus.VERIFIED and not e2e.blocked_by_gate) else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mmve",
        description="Mathematical Model Verification Engine (MMVE) CLI — Verify, Repair (LangGraph), Compile & Solve (HiGHS).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # demo
    p_demo = sub.add_parser("demo", help="Run offline end-to-end demo (LLM fault -> MMVE repair -> HiGHS -> Solution Verifier)")
    p_demo.add_argument(
        "--scenario",
        choices=["production", "shift", "inventory", "knapsack", "blocked", "all"],
        default="all",
        help="Demo scenario to run (default: all)",
    )
    p_demo.add_argument("--json", action="store_true", help="Output structured JSON")
    p_demo.set_defaults(func=_cmd_demo)

    # verify
    p_ver = sub.add_parser("verify", help="Run 8-stage MMVE verification on a PSIR + MIR pair or built-in profile")
    p_ver.add_argument("--profile", help="Built-in fixture profile ID (production_fixed, shift_assignment_fixed, inventory_fixed)")
    p_ver.add_argument("--psir", help="Path to confirmed PSIR JSON file")
    p_ver.add_argument("--mir", help="Path to candidate MIR 0.1.0 JSON file")
    p_ver.add_argument("--mapping", help="Path to decision_mapping JSON file")
    p_ver.add_argument("--policy", choices=["strict_formal", "behavioral_diagnostic"], default="strict_formal")
    p_ver.add_argument("--json", action="store_true", help="Output full VerificationReport JSON")
    p_ver.set_defaults(func=_cmd_verify)

    # solve
    p_solve = sub.add_parser("solve", help="Run MMVE Gate -> Deterministic Compiler -> HiGHS -> Independent Solution Verifier")
    p_solve.add_argument("--profile", help="Built-in fixture profile ID (production_fixed, shift_assignment_fixed, inventory_fixed)")
    p_solve.add_argument("--psir", help="Path to confirmed PSIR JSON file")
    p_solve.add_argument("--mir", help="Path to candidate MIR 0.1.0 JSON file")
    p_solve.add_argument("--mapping", help="Path to decision_mapping JSON file")
    p_solve.add_argument("--time-limit", type=float, default=10.0, help="HiGHS time limit in seconds (default: 10.0)")
    p_solve.add_argument("--threads", type=int, default=1, help="HiGHS thread count (default: 1 for determinism)")
    p_solve.add_argument("--json", action="store_true", help="Output full EndToEndSolveResult JSON")
    p_solve.set_defaults(func=_cmd_solve)

    # llm-solve
    p_llm = sub.add_parser("llm-solve", help="Run LangChain/LangGraph LLM generation & repair -> MMVE Gate -> HiGHS -> Solution Verifier")
    p_llm.add_argument("--profile", help="Built-in fixture profile ID")
    p_llm.add_argument("--psir", help="Path to confirmed PSIR JSON file")
    p_llm.add_argument("--provider", choices=["mock", "openai", "gemini", "anthropic", "ollama"], default="mock")
    p_llm.add_argument("--model", help="Optional model name override for the selected provider")
    p_llm.add_argument("--max-repairs", type=int, default=3, help="Max bounded repair attempts (default: 3)")
    p_llm.add_argument("--time-limit", type=float, default=10.0, help="HiGHS time limit in seconds (default: 10.0)")
    p_llm.add_argument("--threads", type=int, default=1, help="HiGHS thread count (default: 1)")
    p_llm.add_argument("--json", action="store_true", help="Output structured JSON")
    p_llm.set_defaults(func=_cmd_llm_solve)

    # psve-verify
    p_psve = sub.add_parser("psve-verify", help="Run deterministic PSVE (PSV-01..PSV-10 + 3D Gate) on a PSIR + Traceability Bundle")
    p_psve.add_argument("--psir", required=True, help="Path to PSIR JSON file")
    p_psve.add_argument("--trace", required=True, help="Path to PSVE Traceability Bundle JSON file")
    p_psve.add_argument("--z3-timeout-ms", type=int, default=5000, help="Z3 timeout in milliseconds (default: 5000)")
    p_psve.add_argument("--json", action="store_true", help="Output full PSVEReport JSON")
    p_psve.set_defaults(func=_cmd_psve_verify)

    # serve
    p_serve = sub.add_parser("serve", help="Run the MMVE FastAPI HTTP/SSE server via uvicorn")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    p_serve.add_argument("--reload", action="store_true", help="Enable auto-reload for development")
    p_serve.set_defaults(func=_cmd_serve)

    return parser


def _cmd_psve_verify(args: argparse.Namespace) -> int:
    from mmve.psve import verify_problem_specification

    psir, _ = load_strict_json_file(Path(args.psir))
    trace_bundle, _ = load_strict_json_file(Path(args.trace))
    report = verify_problem_specification(
        psir=psir,
        trace_bundle=trace_bundle,
        z3_timeout_ms=args.z3_timeout_ms,
    )
    if args.json:
        print(json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False))
    else:
        _print_rule("PSVE — Problem Specification Verification Engine (PSV-01..PSV-10)")
        print(f"  Spec Validation   : {report.gate.specification_validation.value}")
        print(
            f"  Math Diagnostics  : feasibility={report.diagnostics.feasibility.value}, "
            f"boundedness={report.diagnostics.boundedness.value}, "
            f"cardinality={report.diagnostics.cardinality_hint.value}"
        )
        if report.diagnostics.conflict_mus:
            print(
                f"  Conflict MUS      : {report.diagnostics.conflict_mus} "
                f"(minimality_verified={report.diagnostics.mus_minimality_verified})"
            )
        print(f"  User Confirmation : {report.gate.user_confirmation.value}")
        print(f"  Gate Action       : {report.gate.gate_action.value} (can_proceed_to_mmve={report.gate.can_proceed_to_mmve})")
        print(f"  Evidence Level    : {report.gate.evidence_level}")
        for r in report.rules:
            issue_count = len(r.evidence.get("issues", [])) if isinstance(r.evidence, dict) else 0
            print(f"    - {r.rule_id} ({r.module}): {r.status.value} [issues={issue_count}]")
        if report.explanation.rendered_spec_markdown:
            print("  PSV-09 Summary    :")
            for line in report.explanation.rendered_spec_markdown.splitlines()[:6]:
                if line.strip():
                    print(f"    * {line}")
    return 0 if report.gate.can_proceed_to_mmve else 2


def _cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError as exc:
        raise RuntimeError("Install API dependencies first: pip install 'mmve[api]'") from exc
    uvicorn.run("mmve.api.app:app", host=args.host, port=args.port, reload=args.reload)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
