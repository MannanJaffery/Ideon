"""C3: validate/discover workflows through the engine, retries, timeouts, restart recovery, cancellation."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from services.orchestrator.src.config import settings
from services.orchestrator.src.engine import Engine
from services.orchestrator.src.runtime import build_engine
from services.orchestrator.src.state import RunStatus

from .conftest import PROFILE, World, make_evidence, new_validate_run


async def test_validate_happy_path_events_result_and_persistence(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.COMPLETED and run.finished_at
    stages = [e["stage"] for e in run.events if e["type"] == "stage"]
    # the risk scan is an evidence-derived step, reported under the "evidence" stage
    assert stages == ["intake", "evidence", "estimate", "evidence", "scorers", "verdict", "persist"]
    assert [e["seq"] for e in run.events] == list(range(1, len(run.events) + 1))
    assert run.events[-1]["type"] == "done"
    assert any(e["type"] == "decision" and e.get("stage") == "stability" for e in run.events)

    result = run.result
    assert result is not None
    assert result["idea_id"] == "idea_1" and result["title"] == "CI log helper"
    assert len(result["evidence"]) == 4 and result["estimated_hours"] > 0
    assert result["verdict"] in {"GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"}
    assert world.persisted[0]["source"] == "own" and world.persisted[0]["cache"] is True
    assert world.persisted[0]["user_id"] == "u_1"

    # run state and the idea snapshot are durable and keyed by user + idea
    assert engine.store.load_run("run_1")["status"] == "completed"  # type: ignore[index]
    snap = engine.store.load_snapshot("u_1", "idea_1")
    assert snap is not None and snap["estimated_hours"] == result["estimated_hours"]
    assert engine.store.load_snapshot("u_2", "idea_1") is None


async def test_transient_kb_failures_are_retried_with_backoff_events(engine: Engine, world: World) -> None:
    state = {"n": 0}

    def flaky(_: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] <= 2:
            return httpx.Response(503, json={"detail": "warming up"})
        return httpx.Response(200, json=world.evidence)

    world.override("kb", "POST", "/search", flaky)
    run = new_validate_run(engine)
    await engine.execute(run)
    await engine.drain()

    assert run.status == RunStatus.COMPLETED and state["n"] == 3
    retry_events = [e for e in run.events if "retrying" in e["message"]]
    assert len(retry_events) == 2
    kb_traces = [t for t in world.traces if t.get("tool") == "kb.search"]
    assert kb_traces and kb_traces[0]["retries"] == 2


async def test_kb_outage_degrades_to_insufficient_evidence_and_run_continues(
    engine: Engine, world: World
) -> None:
    world.override("kb", "POST", "/search", lambda r: httpx.Response(500, json={"detail": "down"}))
    world.evidence = []
    run = new_validate_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.COMPLETED
    assert any(e["type"] == "error" and e.get("stage") == "evidence" for e in run.events)
    assert run.result is not None and run.result["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert run.result["gates"]["evidence"] == "fail"


async def test_critical_step_failure_fails_the_run_cleanly(engine: Engine, world: World) -> None:
    world.override("verdict", "POST", "/verdict", lambda r: httpx.Response(503, json={"detail": "x"}))
    run = new_validate_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.FAILED
    assert run.error and "verdict" in run.error
    assert run.events[-1]["type"] == "done" and run.events[-1]["payload"]["status"] == "failed"
    assert run.result is None


async def test_step_timeout_is_enforced_then_retried(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(settings.step_timeouts, "scorers", 0.05)
    calls = {"n": 0}

    async def slow(_: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        await asyncio.sleep(1.0)
        return httpx.Response(200, json=[])

    world.override("agents", "POST", "/score-all", slow)
    run = new_validate_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.FAILED
    assert calls["n"] == settings.retry_attempts  # every attempt timed out
    assert "scorers" in (run.error or "")


async def test_restart_resumes_only_remaining_steps(tmp_path: Path, world: World, engine: Engine) -> None:
    run = new_validate_run(engine, run_id="run_resume")
    run.step_outputs = {
        "intake": {
            "texts": {"title": "CI log helper", "idea_text": run.request["idea_text"]},
            "lists": {"skills": ["python"], "interests": []},
            "blocked": {},
            "blocked_injections": 0,
        },
        "evidence": {"evidence": make_evidence(), "n_sources": 4, "n_platforms": 2},
        "estimate": {"estimate": {"estimated_hours": 60.0, "low": 42.0, "high": 96.0, "method": "t"}},
    }
    engine.save(run)

    reborn = build_engine(str(tmp_path / "state"), redis_url="")  # simulates a process restart
    assert await reborn.recover() == 1
    task = reborn.tasks["run_resume"]
    await task

    resumed = reborn.get("run_resume")
    assert resumed is not None and resumed.status == RunStatus.COMPLETED
    assert world.count("kb", "/search") == 0  # evidence step was not repeated
    assert world.count("agents", "/score-all") == 1
    assert any("resuming" in e["message"] for e in resumed.events)


async def test_waiting_and_terminal_runs_are_not_auto_resumed(tmp_path: Path, engine: Engine) -> None:
    waiting = new_validate_run(engine, run_id="run_wait")
    engine.set_status(waiting, RunStatus.WAITING_APPROVAL)
    done = new_validate_run(engine, run_id="run_done")
    engine.finish(done, RunStatus.COMPLETED)
    reborn = build_engine(str(tmp_path / "state"), redis_url="")
    assert await reborn.recover() == 0
    loaded = reborn.get("run_wait")
    assert loaded is not None and loaded.status == RunStatus.WAITING_APPROVAL


async def test_cancel_running_run_stops_it_and_emits_done(engine: Engine, world: World) -> None:
    started = asyncio.Event()

    async def slow(_: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.sleep(5)
        return httpx.Response(200, json=[])

    world.override("agents", "POST", "/score-all", slow)
    run = new_validate_run(engine)
    task = engine.launch(run)
    await asyncio.wait_for(started.wait(), timeout=2)
    cancelled = await engine.cancel("run_1")
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=2)

    assert cancelled is not None and cancelled.status == RunStatus.CANCELLED
    assert run.events[-1]["type"] == "done" and run.events[-1]["payload"]["status"] == "cancelled"
    assert world.count("verdict", "/verdict") == 0
    assert (await engine.cancel("run_1")).status == RunStatus.CANCELLED  # type: ignore[union-attr]


async def test_cancel_waiting_run_transitions_directly(engine: Engine) -> None:
    run = new_validate_run(engine)
    engine.set_status(run, RunStatus.WAITING_CLARIFICATION)
    result = await engine.cancel("run_1")
    assert result is not None and result.status == RunStatus.CANCELLED
    assert await engine.cancel("nope") is None


async def test_discover_ranks_ideas_and_persists_each_as_generated(engine: Engine, world: World) -> None:
    run = engine.new_run(
        "run_d", "discover", "u_1", {"run_id": "run_d", "profile": PROFILE, "niche_wish": "devtools"}
    )
    await engine.execute(run)

    assert run.status == RunStatus.COMPLETED and run.result is not None
    ideas = run.result["ideas"]
    assert {i["idea_id"] for i in ideas} == {"run_d_gen_1", "run_d_gen_2"}  # namespaced per run
    scores = [i["verdict"]["score"] for i in ideas]
    assert scores == sorted(scores, reverse=True)
    assert all(i["estimated_hours"] > 0 and i["verdict"]["idea_id"] == i["idea_id"] for i in ideas)
    assert [p["source"] for p in world.persisted] == ["generated", "generated"]
    assert engine.store.load_snapshot("u_1", "run_d_gen_1") is not None
    assert run.result["niches"][0]["name"] == "devtools"


def test_discover_ranking_puts_better_verdicts_before_higher_scores() -> None:
    from services.orchestrator.src.pipeline import _VERDICT_ORDER

    items: list[dict[str, dict[str, Any]]] = [
        {"verdict": {"verdict": "NO-GO", "score": 70.5}},
        {"verdict": {"verdict": "PIVOT", "score": 63.5}},
        {"verdict": {"verdict": "GO", "score": 71.0}},
        {"verdict": {"verdict": "PIVOT", "score": 66.0}},
    ]
    items.sort(key=lambda i: (_VERDICT_ORDER.get(i["verdict"]["verdict"], 9), -i["verdict"]["score"]))
    assert [i["verdict"]["verdict"] for i in items] == ["GO", "PIVOT", "PIVOT", "NO-GO"]
    assert [i["verdict"]["score"] for i in items][1:3] == [66.0, 63.5]


async def test_scorer_failures_surface_as_error_events_and_traces(engine: Engine, world: World) -> None:
    abstained = [
        {**s, "abstained": True, "confidence": 0.0, "score": 0.0, "evidence_ids": []} for s in world.scores
    ]
    calls = [
        {
            "agent": "scorer.risk",
            "model": "scorer-unavailable",
            "latency_ms": 12,
            "error": "scorer HTTP 500",
            "message": "risk: scorer failed (scorer HTTP 500); abstained",
        },
        {"agent": "scorer.learning", "model": "scorer-test", "latency_ms": 9, "message": "learning: 4.0/5"},
    ]
    world.override(
        "agents",
        "POST",
        "/score-all",
        lambda r: httpx.Response(
            200, json={"scores": abstained, "features": {}, "calls": calls, "usage": {}}
        ),
    )
    run = new_validate_run(engine)
    await engine.execute(run)
    await engine.drain()

    errors = [e for e in run.events if e["type"] == "error" and e.get("agent") == "scorer.risk"]
    assert len(errors) == 1 and errors[0]["stage"] == "scorers" and "HTTP 500" in errors[0]["message"]
    assert any(t.get("error") == "scorer HTTP 500" for t in world.traces)
    assert run.result is not None and run.result["verdict"] == "INSUFFICIENT_EVIDENCE"  # all abstained


async def test_scorers_receive_niche_trends_and_niche_outage_is_not_fatal(
    engine: Engine, world: World
) -> None:
    run = new_validate_run(engine, run_id="run_n1")
    await engine.execute(run)
    sent = [b for s, _, p, b in world.calls if (s, p) == ("agents", "/score-all")][0]
    assert sent["niches"][0]["name"] == "devtools" and sent["niches"][0]["trend_slope"] == 0.5

    world.override("kb", "GET", "/niches", lambda r: httpx.Response(500, json={}))
    other = new_validate_run(
        engine, run_id="run_n2", idea_id="idea_2", text="Another web app dashboard idea for students."
    )
    await engine.execute(other)
    assert other.status == RunStatus.COMPLETED and other.step_outputs["evidence"]["niches"] == []
    assert any("Niche trends unavailable" in e["message"] for e in other.events)
