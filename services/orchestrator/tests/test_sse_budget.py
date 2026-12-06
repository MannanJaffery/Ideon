"""C4: live SSE ordering, immediate-return endpoints, measured cost/tokens, budgets and approval flow."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from services.orchestrator.src.budget import call_cost
from services.orchestrator.src.config import settings
from services.orchestrator.src.engine import Engine
from services.orchestrator.src.main import app
from services.orchestrator.src.models import Call
from services.orchestrator.src.state import RunStatus

from .conftest import IDEA_TEXT, PROFILE, World, make_evidence, new_validate_run


def parse_sse(chunks: list[str]) -> list[dict[str, Any]]:
    events = []
    for chunk in chunks:
        for line in chunk.splitlines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


async def collect(engine: Engine, run: Any, **kwargs: Any) -> list[str]:
    return [chunk async for chunk in engine.event_stream(run, **kwargs)]


# ----------------------------------------------------------------------------- live SSE
async def test_sse_replays_past_events_then_streams_live_in_order_until_done(
    engine: Engine, world: World
) -> None:
    gate = asyncio.Event()

    async def held(_: httpx.Request) -> httpx.Response:
        await gate.wait()
        return httpx.Response(200, json={"scores": world.scores, "usage": {}})

    world.override("agents", "POST", "/score-all", held)
    run = new_validate_run(engine)
    task = engine.launch(run)
    for _ in range(200):  # wait until the run is blocked inside the scorers step
        await asyncio.sleep(0.005)
        if any(e.get("stage") == "scorers" for e in run.events):
            break
    seen_before_subscribe = len(run.events)
    assert seen_before_subscribe >= 3

    stream_task = asyncio.ensure_future(collect(engine, run))
    await asyncio.sleep(0.05)
    assert not stream_task.done()  # still live, waiting for more events
    gate.set()
    chunks = await asyncio.wait_for(stream_task, timeout=5)
    await task

    events = parse_sse(chunks)
    seqs = [e["seq"] for e in events]
    assert seqs == list(range(1, len(run.events) + 1))  # replay + live, no gaps, no duplicates
    assert events[-1]["type"] == "done" and events[-1]["payload"]["status"] == "completed"
    assert [e["type"] for e in events].count("done") == 1
    assert all(f"id: {e['seq']}" in "".join(chunks) for e in events)


async def test_sse_for_finished_run_replays_everything_and_ends(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    events = parse_sse(await collect(engine, run))
    assert len(events) == len(run.events) and events[-1]["type"] == "done"
    resumed = parse_sse(await collect(engine, run, last_event_id=events[-3]["seq"]))
    assert [e["seq"] for e in resumed] == [events[-2]["seq"], events[-1]["seq"]]


async def test_sse_emits_heartbeat_comments_while_run_is_waiting(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "max_pages", 5)
    world.evidence = []
    run = engine.new_run("run_hb", "discover", "u_1", {"run_id": "run_hb", "profile": PROFILE})
    await engine.execute(run)
    assert run.status == RunStatus.WAITING_APPROVAL

    chunks: list[str] = []

    async def consume() -> None:
        async for chunk in engine.event_stream(run, heartbeat=0.02):
            chunks.append(chunk)

    task = asyncio.ensure_future(consume())
    await asyncio.sleep(0.12)
    assert any(c.startswith(": heartbeat") for c in chunks)
    assert not task.done()  # stays open: no done event yet
    await engine.cancel("run_hb")
    await asyncio.wait_for(task, timeout=2)
    assert parse_sse(chunks)[-1]["type"] == "done"


async def test_endpoints_return_immediately_while_work_continues(engine: Engine, world: World) -> None:
    gate = asyncio.Event()

    async def held(_: httpx.Request) -> httpx.Response:
        await gate.wait()
        return httpx.Response(200, json={"scores": world.scores})

    world.override("agents", "POST", "/score-all", held)
    transport = httpx.ASGITransport(app=app)
    body = {"run_id": "run_bg", "idea_id": "i1", "title": "T", "idea_text": IDEA_TEXT, "profile": PROFILE}
    async with httpx.AsyncClient(transport=transport, base_url="http://orch") as client:
        resp = await asyncio.wait_for(client.post("/validate", json=body), timeout=2)
        assert resp.json() == {"run_id": "run_bg", "status": "running"}
        assert (await client.get("/runs/run_bg")).json()["status"] == "running"
        assert (await client.post("/validate", json=body)).status_code == 409  # run_id reuse
        gate.set()
        await engine.tasks["run_bg"]
        final = (await client.get("/runs/run_bg")).json()
        assert final["status"] == "completed" and final["result"]["idea_id"] == "i1"

        disc = await client.post("/discover", json={"run_id": "run_dbg", "profile": PROFILE})
        assert disc.json() == {"run_id": "run_dbg", "status": "running"}
        await engine.tasks["run_dbg"]


# ----------------------------------------------------------------------------- costs
def test_cost_uses_measured_tokens_and_the_price_table() -> None:
    call = Call(
        "llm_call", "a", "m", model="llama-3.3-70b-versatile", tokens_in=1_000_000, tokens_out=500_000
    )
    assert call_cost(settings, call) == pytest.approx(0.59 + 0.395)
    mixed = Call(
        "llm_call",
        "a",
        "m",
        usage_models={
            "llama-3.3-70b-versatile": {"tokens_in": 1_000_000, "tokens_out": 0},
            "llama-3.1-8b-instant": {"tokens_in": 0, "tokens_out": 1_000_000},
        },
    )
    assert call_cost(settings, mixed) == pytest.approx(0.59 + 0.08)
    assert call_cost(settings, Call("llm_call", "a", "m", model="ideator-offline", tokens_in=10**6)) == 0.0
    assert call_cost(settings, Call("tool_call", "scout", "m", pages=10)) == 0.0  # PAGE_COST_USD default
    assert call_cost(settings, Call("decision", "verdict", "m")) == 0.0


async def test_run_cost_tokens_and_latency_are_measured_not_hardcoded(engine: Engine, world: World) -> None:
    world.override(
        "agents",
        "POST",
        "/score-all",
        lambda r: httpx.Response(
            200,
            json={
                "scores": world.scores,
                "usage": {"models": {"llama-3.3-70b-versatile": {"tokens_in": 2000, "tokens_out": 1000}}},
            },
        ),
    )
    run = new_validate_run(engine)
    await engine.execute(run)

    expected = (2000 * 0.59 + 1000 * 0.79) / 1_000_000
    assert run.cost_usd == pytest.approx(expected, abs=1e-6)
    assert (run.tokens_in, run.tokens_out) == (2000, 1000)
    llm = [e for e in run.events if e["type"] == "llm_call"]
    assert (
        len(llm) == 1
        and llm[0]["tokens_in"] == 2000
        and llm[0]["cost_usd"] == pytest.approx(expected, abs=1e-6)
    )
    assert llm[0]["total_cost_usd"] == pytest.approx(expected, abs=1e-6)
    assert run.events[-1]["total_cost_usd"] == pytest.approx(expected, abs=1e-6)
    non_llm_costs = [e.get("cost_usd", 0) for e in run.events if e["type"] != "llm_call"]
    assert sum(non_llm_costs) == 0
    assert all("latency_ms" in e for e in run.events if e["type"] in {"tool_call", "llm_call"})
    assert run.public_view()["cost_usd"] == pytest.approx(expected, abs=1e-6)


# ----------------------------------------------------------------------------- budgets
async def test_cost_budget_pauses_for_approval_and_approve_resumes_remaining_steps_only(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "max_cost_usd", 0.001)  # estimator ~$0.0007 fits, scorers ~$0.0039 do not
    run = new_validate_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.WAITING_APPROVAL and run.finished_at is None
    pending = run.pending_approval
    assert pending is not None and pending["action"] == "scorers" and pending["estimated_cost_usd"] > 0.001
    assert "exceed" in pending["reason"]
    approval_events = [e for e in run.events if e["type"] == "approval"]
    assert len(approval_events) == 1 and approval_events[0]["payload"]["step"] == "scorers"
    assert run.public_view()["pending_approval"]["action"] == "scorers"
    assert world.count("kb", "/search") == 1 and world.count("agents", "/score-all") == 0

    engine.approve(run, True)
    await engine.tasks["run_1"]

    assert run.status == RunStatus.COMPLETED
    assert world.count("kb", "/search") == 1  # evidence NOT re-fetched: only remaining steps ran
    assert world.count("agents", "/score-all") == 1
    assert run.pending_approval is None and "scorers" in run.approved_steps
    assert run.budget_usd >= pending["estimated_cost_usd"]
    assert [e["type"] for e in run.events].count("done") == 1


async def test_declining_approval_ends_run_cleanly(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "max_cost_usd", 0.0005)
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.status == RunStatus.WAITING_APPROVAL
    engine.approve(run, False)

    assert run.status == RunStatus.DECLINED and run.result is None and run.error is None
    assert run.events[-1]["type"] == "done" and run.events[-1]["payload"]["status"] == "declined"
    assert world.count("agents", "/score-all") == 0 and world.count("verdict", "/verdict") == 0
    with pytest.raises(Exception, match="Invalid run transition"):
        engine.approve(run, True)


@pytest.mark.parametrize(
    ("limit", "value", "expected_reason"),
    [("max_tokens", 1000, "tokens"), ("max_steps", 2, "steps")],
)
async def test_token_and_step_budgets_trigger_approval(
    engine: Engine, monkeypatch: pytest.MonkeyPatch, limit: str, value: int, expected_reason: str
) -> None:
    monkeypatch.setattr(settings, limit, value)
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.status == RunStatus.WAITING_APPROVAL
    assert run.pending_approval is not None and expected_reason in run.pending_approval["reason"]


async def test_page_budget_gates_deep_scouting_in_discover(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.evidence = []  # thin KB -> on-demand scouting needed
    scout_calls = {"n": 0}

    def scout(_: httpx.Request) -> httpx.Response:
        scout_calls["n"] += 1
        world.evidence = make_evidence()
        return httpx.Response(200, json={"fetched": 18, "ingested": 18, "errors": {}})

    world.override("scouts", "POST", "/scout", scout)
    run = engine.new_run("run_deep", "discover", "u_1", {"run_id": "run_deep", "profile": PROFILE})
    await engine.execute(run)  # default MAX_PAGES=20 < 24 estimated pages

    assert run.status == RunStatus.WAITING_APPROVAL
    assert run.pending_approval is not None and run.pending_approval["action"] == "deep_search"
    assert run.pending_approval["estimated_pages"] == 24 and scout_calls["n"] == 0

    engine.approve(run, True)
    await engine.tasks["run_deep"]
    assert run.status == RunStatus.COMPLETED and scout_calls["n"] == 1
    assert run.pages == 18  # measured from the scout response, not the estimate
    niche_stages = [e for e in run.events if e["type"] == "stage" and e["stage"] == "niche_analysis"]
    assert len(niche_stages) == 1  # discover-level niche analysis not repeated after approval


async def test_default_budget_does_not_interrupt_a_normal_validate(engine: Engine) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED and not [e for e in run.events if e["type"] == "approval"]
