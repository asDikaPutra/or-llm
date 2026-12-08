"""Tests for the MMVE CLI (`mmve demo`, `mmve verify`, `mmve solve`, `mmve llm-solve`)."""

from __future__ import annotations

import json

from mmve.cli import main


def test_cli_demo_production_json(capsys) -> None:
    rc = main(["demo", "--scenario", "production", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["scenario"] == "production"
    assert payload["llm_pipeline"]["status"] == "VERIFIED"
    assert payload["llm_pipeline"]["attempts_used"] == 2
    assert payload["end_to_end_solve"]["blocked_by_gate"] is False
    assert payload["end_to_end_solve"]["solution_verification"]["recomputed_psir_objective_exact"] == "56000/3"


def test_cli_demo_blocked_enforces_hard_gate(capsys) -> None:
    rc = main(["demo", "--scenario", "blocked", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["llm_pipeline"]["status"] == "NEEDS_HUMAN_REVIEW"
    assert payload["end_to_end_solve"]["blocked_by_gate"] is True
    assert payload["end_to_end_solve"]["solver_result"] is None


def test_cli_verify_and_solve_by_profile(capsys) -> None:
    rc_v = main(["verify", "--profile", "inventory_fixed", "--json"])
    assert rc_v == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["gate"]["decision"] == "PASSED_FORMALLY_VERIFIED"

    rc_s = main(["solve", "--profile", "shift_assignment_fixed", "--json"])
    assert rc_s == 0
    e2e = json.loads(capsys.readouterr().out)
    assert e2e["blocked_by_gate"] is False
    assert e2e["solution_verification"]["recomputed_psir_objective_exact"] == "3000"


def test_cli_llm_solve_mock_provider(capsys) -> None:
    rc = main(["llm-solve", "--profile", "production_fixed", "--provider", "mock", "--json"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["llm_pipeline"]["status"] == "VERIFIED"
    assert out["end_to_end_solve"]["solution_verification"]["status"] == "VERIFIED_OPTIMAL_WITHIN_TOLERANCE"


def test_cli_demo_declarative_knapsack(capsys) -> None:
    rc = main(["demo", "--scenario", "knapsack", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["scenario"] == "knapsack"
    assert payload["llm_pipeline"]["status"] == "VERIFIED"
    assert payload["end_to_end_solve"]["solution_verification"]["recomputed_psir_objective_exact"] == "90"
