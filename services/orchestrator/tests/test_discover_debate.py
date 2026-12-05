"""C6: orchestrator-driven debate (Ideator, Gap Analyst, Skeptic, Critic) with live per-agent events."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from services.orchestrator.src.engine import Engine
from services.orchestrator.src.state import RunState, RunStatus

from .conftest import PROFILE, World


def discover_run(engine: Engine) -> RunState:
    return engine.new_run(
        "run_d", "discover", "u_1", {"run_id": "run_d", "profile": PROFILE, "niche_wish": "devtools"}
    )


def objection(idea_id: str, severity: str, evidence_id: str = "card_1#c0") -> dict[str, Any]:
    return {
        "idea_id": idea_id,
        "objection": f"Teams already have an existing alternative tool for flaky tests ({severity}).",
        "severity": severity,
        "dimension": "competition",
        "evidence_ids": [evidence_id],
    }


async def test_each_agent_call_is_its_own_live_event_with_measured_tokens(
    engine: Engine, world: World
) -> None:
    run = discover_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.COMPLETED
    stages = [e["stage"] for e in run.events if e["type"] == "llm_call" and e["stage"] != "scorers"]
    assert stages == ["ideator", "gap_analyst", "skeptic"]
    ideator = next(e for e in run.events if e.get("agent") == "ideator")
    assert ideator["tokens_in"] == 1200 and ideator["model"] == "llama-3.3-70b-versatile"
    assert ideator["cost_usd"] == pytest.approx((1200 * 0.59 + 500 * 0.79) / 1e6, abs=1e-6)
    critic = [e for e in run.events if e.get("stage") == "critic"]
    assert len(critic) == 1 and "survive" in critic[0]["message"]
    assert world.count("agents", "/ideate") == 1  # no revision needed -> one round


async def test_accepted_fatal_objection_drops_idea_with_reason_in_debate_log(
    engine: Engine, world: World
) -> None:
    world.objections = [objection("gen_2", "fatal")]
    run = discover_run(engine)
    await engine.execute(run)

    assert run.result is not None
    assert [i["idea_id"] for i in run.result["ideas"]] == ["run_d_gen_1"]
    dropped = [d for d in run.result["debate_log"] if d["status"] == "dropped_by_skeptic"]
    assert len(dropped) == 1 and dropped[0]["idea_id"] == "gen_2"
    assert "alternative tool" in dropped[0]["reason"] and dropped[0]["evidence_ids"] == ["card_1#c0"]
    assert [p["result"]["idea_id"] for p in world.persisted] == [
        "run_d_gen_1"
    ]  # dropped idea never persisted


async def test_objection_with_fabricated_evidence_is_rejected_and_idea_survives(
    engine: Engine, world: World
) -> None:
    world.objections = [objection("gen_1", "fatal", evidence_id="card_999#c0")]
    run = discover_run(engine)
    await engine.execute(run)

    assert run.result is not None and len(run.result["ideas"]) == 2
    rejected = [d for d in run.result["debate_log"] if d["status"] == "objection_rejected_by_critic"]
    assert len(rejected) == 1 and rejected[0]["idea_id"] == "gen_1"


async def test_major_objection_triggers_revision_and_rounds_are_bounded_to_three(
    engine: Engine, world: World
) -> None:
    world.objections = [objection("gen_1", "major")]  # the Skeptic keeps objecting every round
    revise_payloads: list[Any] = []

    def ideate(request: httpx.Request) -> httpx.Response:
        import json

        body = json.loads(request.content)
        revise_payloads.append(body["revise"])
        ideas = body["revise"] and [r["idea"] for r in body["revise"]] or world.generated["ideas"]
        return httpx.Response(200, json={"ideas": ideas, "calls": [world.agent_call("ideator", 100, 50)]})

    world.override("agents", "POST", "/ideate", ideate)
    run = discover_run(engine)
    await engine.execute(run)

    assert world.count("agents", "/ideate") == 3  # hard cap: three rounds
    assert revise_payloads[0] == [] and revise_payloads[1][0]["idea_id"] == "gen_1"
    assert revise_payloads[1][0]["objections"][0]["severity"] == "major"
    assert run.result is not None
    log = run.result["debate_log"]
    assert [d["status"] for d in log if d["idea_id"] == "gen_1"] == [
        "revision_requested",
        "revision_requested",
        "survived_with_open_objection",
    ]
    assert {i["idea_id"] for i in run.result["ideas"]} == {"run_d_gen_1", "run_d_gen_2"}


async def test_offline_fallback_agents_are_marked_and_cost_nothing(engine: Engine, world: World) -> None:
    offline = {
        "agent": "ideator-offline",
        "model": "heuristic-offline",
        "tokens_in": 0,
        "tokens_out": 0,
        "latency_ms": 3,
        "offline": True,
        "fallback": True,
        "error": "GROQ_API_KEY is not set",
        "message": "Deterministic fallback built 2 ideas from evidence",
    }
    world.override(
        "agents",
        "POST",
        "/ideate",
        lambda r: httpx.Response(200, json={"ideas": world.generated["ideas"], "calls": [offline]}),
    )
    run = discover_run(engine)
    await engine.execute(run)

    event = next(e for e in run.events if e.get("agent") == "ideator-offline")
    assert event["type"] == "decision" and event["model"] == "heuristic-offline"
    assert event["cost_usd"] == 0.0 and event["payload"]["fallback_reason"] == "GROQ_API_KEY is not set"
    assert not [e for e in run.events if e["type"] == "llm_call" and e.get("agent") == "ideator-offline"]
