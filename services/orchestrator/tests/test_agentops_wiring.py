"""C11: what the orchestrator tells AgentOps (budget limits, approvals, verdict labels, prompt versions)."""

from __future__ import annotations

import httpx
import pytest

from services.orchestrator.src.config import settings
from services.orchestrator.src.engine import Engine
from services.orchestrator.src.state import RunStatus

from .conftest import PROFILE, World, new_validate_run

REGISTRY = {"prompts": [], "rubrics": [], "bundle": {"prompts": "prm-bundle-1", "rubrics": "rub-bundle-1"}}


async def test_verdicts_record_the_prompt_bundle_version(engine: Engine, world: World) -> None:
    world.override("agentops", "GET", "/registry", lambda r: httpx.Response(200, json=REGISTRY))
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.result is not None
    assert run.result["versions"]["prompts"] == "prm-bundle-1"
    assert run.result["versions"]["engine"] and run.result["versions"]["rubrics"]  # M11's own versions kept
    assert world.persisted[0]["result"]["versions"]["prompts"] == "prm-bundle-1"
    assert engine.store.load_snapshot("u_1", "idea_1")["verdict"]["versions"]["prompts"] == "prm-bundle-1"  # type: ignore[index]


async def test_registry_outage_is_visible_not_silent(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)  # /registry is not mocked -> 404
    await engine.execute(run)
    assert run.result is not None and run.result["versions"]["prompts"] == "unversioned"


async def test_registry_lookup_is_cached(engine: Engine, world: World) -> None:
    world.override("agentops", "GET", "/registry", lambda r: httpx.Response(200, json=REGISTRY))
    await engine.execute(new_validate_run(engine, run_id="run_1", idea_id="i1"))
    await engine.execute(
        new_validate_run(engine, run_id="run_2", idea_id="i2", text="Another web app for students")
    )
    assert world.count("agentops", "/registry") == 1


async def test_budget_limits_are_registered_with_agentops_at_run_start(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.drain()
    registered = [b for s, m, p, b in world.calls if (s, m, p) == ("agentops", "POST", "/budget/run_1")]
    assert registered == [run.limits] and set(run.limits) == {"cost_usd", "tokens", "pages", "steps"}


async def test_approval_lifecycle_is_traced_for_the_approvals_metric(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "max_cost_usd", 0.001)
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.status == RunStatus.WAITING_APPROVAL
    engine.approve(run, True)
    await engine.tasks["run_1"]
    await engine.drain()
    gate = [(t["tool"], t["kind"]) for t in world.traces if t["agent"] == "approval_gate"]
    assert gate == [("approval.requested", "decision"), ("approval.approved", "decision")]


async def test_declined_approval_is_traced(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "max_cost_usd", 0.001)
    run = new_validate_run(engine)
    await engine.execute(run)
    engine.approve(run, False)
    await engine.drain()
    assert [t["tool"] for t in world.traces if t["agent"] == "approval_gate"] == [
        "approval.requested",
        "approval.declined",
    ]


async def test_traces_carry_measured_tokens_cost_and_the_verdict_label(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    await engine.drain()
    scorers = next(t for t in world.traces if t["agent"] == "validation_scorers")
    assert scorers["kind"] == "llm_call" and scorers["tokens_in"] == 900 and scorers["tokens_out"] == 300
    assert scorers["cost_usd"] == pytest.approx((900 * 0.59 + 300 * 0.79) / 1e6, abs=1e-6)
    assert scorers["latency_ms"] >= 0 and scorers["model"]
    verdict = next(
        t for t in world.traces if t["agent"] == "verdict_engine" and t["tool"] == "verdict.evaluate"
    )
    assert verdict["input"]["verdict"] == run.result["verdict"]  # type: ignore[index]
    assert {t["run_id"] for t in world.traces} == {"run_1"}
    assert PROFILE["user_id"] == "u_1"
