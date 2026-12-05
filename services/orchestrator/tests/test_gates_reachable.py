"""C9: feasibility / risk / duplicate gates are reachable end-to-end; inputs are stored on the run."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from services.orchestrator.src.engine import Engine
from services.orchestrator.src.state import RunState, RunStatus

from .conftest import IDEA_TEXT, PROFILE, World, make_evidence, make_scores, new_validate_run


def estimate_response(hours: float, method: str = "llm:llama-3.3-70b-versatile") -> httpx.Response:
    call = {
        "agent": "estimator",
        "model": "llama-3.3-70b-versatile",
        "tokens_in": 800,
        "tokens_out": 150,
        "latency_ms": 55,
        "offline": False,
        "fallback": False,
        "message": f"Estimated {hours:.0f}h ({method})",
    }
    estimate = {
        "estimated_hours": hours,
        "low": hours * 0.7,
        "high": hours * 1.4,
        "method": method,
        "confidence": "medium",
        "components": ["web ui", "api"],
        "rationale": "rubric",
    }
    return httpx.Response(200, json={"estimate": estimate, "calls": [call]})


def make_run(engine: Engine, text: str = IDEA_TEXT, hours_per_week: float = 20) -> RunState:
    profile = {**PROFILE, "hours_per_week": hours_per_week}  # 20h/wk x 12 weeks = 240h available
    return engine.new_run(
        "run_g",
        "validate",
        "u_1",
        {"run_id": "run_g", "idea_id": "idea_g", "title": "Idea", "idea_text": text, "profile": profile},
    )


async def test_feasibility_gate_fires_when_the_estimate_exceeds_available_hours(
    engine: Engine, world: World
) -> None:
    world.override("agents", "POST", "/estimate", lambda r: estimate_response(900.0))
    run = make_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.COMPLETED and run.result is not None
    assert run.result["gates"]["feasibility"] == "fail"
    assert run.result["verdict"] == "NO-GO" and "900" in run.result["reason"]
    assert run.result["estimated_hours"] == 900.0 and run.result["estimate"]["method"].startswith("llm:")
    llm_events = [e for e in run.events if e.get("agent") == "estimator" and e["type"] == "llm_call"]
    assert llm_events and llm_events[0]["tokens_in"] == 800 and llm_events[0]["cost_usd"] > 0
    assert engine.store.load_snapshot("u_1", "idea_g")["estimated_hours"] == 900.0  # type: ignore[index]


async def test_same_idea_is_feasible_with_more_hours_so_the_gate_depends_on_the_student(
    engine: Engine, world: World
) -> None:
    world.override("agents", "POST", "/estimate", lambda r: estimate_response(300.0))
    solo = make_run(engine, hours_per_week=5)  # 60h available
    await engine.execute(solo)
    assert solo.result is not None and solo.result["gates"]["feasibility"] == "fail"

    team = engine.new_run(
        "run_team",
        "validate",
        "u_1",
        {
            "run_id": "run_team",
            "idea_id": "idea_team",
            "title": "Idea",
            "idea_text": IDEA_TEXT,
            "profile": {**PROFILE, "hours_per_week": 40, "team_size": 2},  # 960h
        },
    )
    await engine.execute(team)
    assert team.result is not None and team.result["gates"]["feasibility"] == "pass"


async def test_risk_blocker_from_evidence_fires_the_risk_gate_and_is_stored(
    engine: Engine, world: World
) -> None:
    evidence = make_evidence()
    evidence[2]["quote"] = "A startup was sued and fined after scraping customer emails for CI lead lists."
    world.evidence = evidence
    text = "A web app dashboard for student teams that scrapes customer emails to build CI lead lists."
    run = make_run(engine, text)
    await engine.execute(run)

    assert run.result is not None
    assert run.result["risk_blocker"].startswith("Evidence of legal/platform risk")
    assert run.result["risk_evidence_ids"] == ["card_2#c0"]
    assert run.result["gates"]["risk"] == "fail" and run.result["verdict"] == "NO-GO"
    snap = engine.store.load_snapshot("u_1", "idea_g")
    assert snap is not None and snap["risk_blocker"] == run.result["risk_blocker"]
    sent = [b for s, _, p, b in world.calls if (s, p) == ("verdict", "/verdict")][0]
    assert sent["risk_blocker"] == run.result["risk_blocker"]


async def test_duplicate_gate_needs_a_named_product_and_low_differentiation(
    engine: Engine, world: World
) -> None:
    evidence = make_evidence()
    evidence[1]["quote"] = (
        "Datadog is an existing tool that already covers CI log summaries and flaky tests for teams."
    )
    world.evidence = evidence
    text = "A web app dashboard that summarises CI logs and flags flaky tests for student teams."

    scores = make_scores(4.0)
    for s in scores:
        if s["dimension"] == "differentiation":
            s["score"] = 2.0
    world.scores = scores
    low = make_run(engine, text)
    await engine.execute(low)
    assert low.result is not None and low.result["duplicate_product"] == "Datadog"
    assert low.result["gates"]["duplicate"] == "fail" and low.result["verdict"] == "NO-GO"
    assert "Datadog" in low.result["gates"]["failure_reasons"]["duplicate"]

    world.scores = make_scores(4.0)  # differentiation 4.0 >= 3.0: the same duplicate no longer blocks
    high = engine.new_run(
        "run_high",
        "validate",
        "u_1",
        {
            "run_id": "run_high",
            "idea_id": "idea_high",
            "title": "Idea",
            "idea_text": text + " Includes weekly digests.",  # new input: no step-cache reuse of old scores
            "profile": PROFILE,
        },
    )
    await engine.execute(high)
    assert high.result is not None and high.result["duplicate_product"] == "Datadog"
    assert high.result["gates"]["duplicate"] == "pass"


async def test_clean_idea_has_no_blockers_and_fields_are_still_reported(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.result is not None
    assert run.result["risk_blocker"] is None and run.result["duplicate_product"] is None
    assert run.result["gates"]["risk"] == "pass" and run.result["gates"]["duplicate"] == "pass"


async def test_estimator_outage_falls_back_to_the_orchestrator_heuristic_and_says_so(
    engine: Engine, world: World
) -> None:
    world.override("agents", "POST", "/estimate", lambda r: httpx.Response(503, json={}))
    run = new_validate_run(engine)
    await engine.execute(run)

    assert run.status == RunStatus.COMPLETED and run.result is not None
    assert run.result["estimate"]["method"] == "heuristic-v1 (orchestrator fallback)"
    assert any(e["type"] == "error" and e.get("stage") == "estimate" for e in run.events)


async def test_risk_scan_outage_does_not_block_the_run(engine: Engine, world: World) -> None:
    world.override("agents", "POST", "/risk", lambda r: httpx.Response(500, json={}))
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED and run.result is not None
    assert run.result["risk_blocker"] is None
    assert any(e["type"] == "error" and e.get("agent") == "risk_scan" for e in run.events)


async def test_scope_answer_reaches_the_estimator(engine: Engine, world: World) -> None:
    seen: list[Any] = []

    def capture(request: httpx.Request) -> httpx.Response:
        import json

        seen.append(json.loads(request.content))
        return estimate_response(150.0)  # range 105-210h straddles the 144h available -> scope question

    world.override("agents", "POST", "/estimate", capture)
    run = make_run(engine, hours_per_week=12)
    await engine.execute(run)
    assert run.status == RunStatus.WAITING_CLARIFICATION
    engine.answer(run, "Core MVP only (one main feature)")
    await engine.tasks["run_g"]
    assert seen[0]["scope_factor"] == 1.0 and seen[1]["scope_factor"] == 0.6
    assert "Intended scope: Core MVP only" in seen[1]["idea_text"]
    assert run.status == RunStatus.COMPLETED


async def test_off_topic_evidence_does_not_pass_the_evidence_gate(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EVIDENCE_MIN_SHARED", "3")
    thin = (
        "A scheduling app for left-handed accordion players to book rehearsal slots in micro-tonal ensembles."
    )
    run = make_run(engine, thin)  # canned evidence is about CI logs and flaky tests
    await engine.execute(run)
    assert run.result is not None and run.result["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert run.result["gates"]["evidence"] == "fail"
