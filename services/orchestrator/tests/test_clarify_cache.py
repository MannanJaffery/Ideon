"""C5: clarifying questions (only when the verdict could change) and the input-keyed step cache."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from services.orchestrator.src import clarify
from services.orchestrator.src.engine import Engine
from services.orchestrator.src.main import app
from services.orchestrator.src.state import RunState, RunStatus
from services.orchestrator.src.store import StateStore

from .conftest import PROFILE, World, make_scores, new_validate_run

BIG_IDEA = (
    "A web app dashboard with a backend api that scrapes datasets, integrates with slack, "
    "and uses a machine learning model to predict outages for small dev teams."
)
NO_AUDIENCE = "Summarise noisy build output into short digests with a small python script."


def borderline_scores() -> list[dict[str, Any]]:
    return make_scores(3.5)  # portfolio weights -> weighted score exactly at T_go=70: flips when perturbed


def make_run(engine: Engine, text: str, *, hours_per_week: float = 20, run_id: str = "run_q") -> RunState:
    profile = {**PROFILE, "hours_per_week": hours_per_week}
    return engine.new_run(
        run_id,
        "validate",
        "u_1",
        {"run_id": run_id, "idea_id": "idea_q", "title": "Idea", "idea_text": text, "profile": profile},
    )


# ------------------------------------------------------------------ pure decision rules
def test_audience_detection() -> None:
    assert clarify.has_audience("A planner for students")
    assert clarify.has_audience("helps freelancers invoice faster")
    assert not clarify.has_audience(NO_AUDIENCE)


def test_scope_question_only_when_hours_range_straddles_availability() -> None:
    est = {"low": 70.0, "high": 160.0}
    assert clarify.scope_question(est, 100.0) is not None  # 70 <= 100 < 160: feasibility could go either way
    assert clarify.scope_question(est, 200.0) is None  # fits for the whole range
    assert clarify.scope_question(est, 50.0) is None  # fails for the whole range
    question = clarify.scope_question(est, 100.0)
    assert question is not None and question["question_id"] == "scope" and "100h" in question["why"]


def test_target_user_question_requires_borderline_verdict_and_passing_gates() -> None:
    passing = {"evidence": "pass", "feasibility": "pass", "risk": "pass", "duplicate": "pass"}
    borderline = {"stability": "BORDERLINE", "gates": passing, "sensitivity": {"flipped": 3, "runs": 14}}
    assert clarify.target_user_question(NO_AUDIENCE, borderline) is not None
    assert clarify.target_user_question("A tool for students", borderline) is None
    assert clarify.target_user_question(NO_AUDIENCE, {**borderline, "stability": "STABLE"}) is None
    failed = {**borderline, "gates": {**passing, "evidence": "fail"}}
    assert clarify.target_user_question(NO_AUDIENCE, failed) is None


def test_idea_context_merges_answers_and_scope_factor() -> None:
    answers = [{"question_id": "scope", "answer": "Core MVP only"}]
    assert "Intended scope: Core MVP only" in clarify.idea_context("Idea text", answers)
    assert clarify.idea_context("Idea text", []) == "Idea text"
    assert clarify.scope_factor(answers) == 0.6
    assert clarify.scope_factor([{"question_id": "scope", "answer": "Full feature set"}]) == 1.0


# ------------------------------------------------------------------ end-to-end flows
async def test_scope_question_pauses_run_and_answer_reruns_only_affected_steps(
    engine: Engine, world: World
) -> None:
    run = make_run(engine, BIG_IDEA, hours_per_week=12)  # 144h available vs ~119-272h estimate range
    await engine.execute(run)

    assert run.status == RunStatus.WAITING_CLARIFICATION and run.result is None
    question = run.clarifying_question
    assert question is not None and question["question_id"] == "scope" and question["options"]
    assert run.public_view()["clarifying_question"]["why"]
    clarify_events = [e for e in run.events if e["type"] == "clarify"]
    assert len(clarify_events) == 1 and clarify_events[0]["payload"]["question_id"] == "scope"
    assert world.count("agents", "/score-all") == 0  # nothing expensive ran before the question

    first_hours = run.step_outputs["estimate"]["estimate"]["estimated_hours"]
    engine.answer(run, "Core MVP only (one main feature)")
    await engine.tasks["run_q"]

    assert run.status == RunStatus.COMPLETED
    assert world.count("kb", "/search") == 1  # evidence retrieval was NOT repeated
    assert world.count("agents", "/score-all") == 1
    assert run.result is not None and run.result["estimated_hours"] < first_hours
    assert run.result["estimated_hours"] == round(first_hours * 0.6, 1)
    assert not [e for e in run.events if e["type"] == "clarify"][1:]  # never asked twice
    assert run.answers == [{"question_id": "scope", "answer": "Core MVP only (one main feature)"}]


async def test_no_question_when_hours_range_does_not_straddle(engine: Engine, world: World) -> None:
    run = make_run(engine, BIG_IDEA, hours_per_week=40)  # 480h available: fits the whole range
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED and not [e for e in run.events if e["type"] == "clarify"]


async def test_target_user_asked_only_for_borderline_verdict_then_affected_steps_rerun(
    engine: Engine, world: World
) -> None:
    world.scores = borderline_scores()
    run = make_run(engine, NO_AUDIENCE)
    await engine.execute(run)

    assert run.status == RunStatus.WAITING_CLARIFICATION
    assert run.clarifying_question is not None and run.clarifying_question["question_id"] == "target_user"
    assert "borderline" in run.clarifying_question["why"]
    assert world.count("agents", "/score-all") == 1 and world.count("verdict", "/verdict") == 1

    engine.answer(run, "Students")
    await engine.tasks["run_q"]

    assert run.status == RunStatus.COMPLETED
    assert world.count("kb", "/search") == 1  # unchanged input -> reused
    assert world.count("agents", "/score-all") == 2  # context changed -> scorers re-ran
    # scorer output was identical, so the verdict step's inputs are unchanged and it is not repeated
    assert world.count("verdict", "/verdict") == 1
    scorer_payload = [b for s, _, p, b in world.calls if (s, p) == ("agents", "/score-all")][1]
    assert "Target user: Students" in scorer_payload["idea_text"]
    assert run.result is not None and "Target user: Students" not in run.result["idea_text"]


async def test_stable_verdict_is_never_interrupted(engine: Engine, world: World) -> None:
    world.scores = make_scores(4.5)
    run = make_run(engine, NO_AUDIENCE)
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED and run.result is not None
    assert run.result["stability"] == "STABLE" and not [e for e in run.events if e["type"] == "clarify"]


async def test_hard_gate_verdict_is_never_interrupted(engine: Engine, world: World) -> None:
    world.scores = borderline_scores()
    world.evidence = world.evidence[:1]  # evidence gate fails -> INSUFFICIENT_EVIDENCE
    run = make_run(engine, NO_AUDIENCE)
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED and run.result is not None
    assert run.result["verdict"] == "INSUFFICIENT_EVIDENCE"


async def test_cancel_while_waiting_for_an_answer(engine: Engine, world: World) -> None:
    world.scores = borderline_scores()
    run = make_run(engine, NO_AUDIENCE)
    await engine.execute(run)
    assert run.status == RunStatus.WAITING_CLARIFICATION
    cancelled = await engine.cancel("run_q")
    assert cancelled is not None and cancelled.status == RunStatus.CANCELLED
    assert run.clarifying_question is None and run.events[-1]["type"] == "done"


async def test_waiting_run_survives_restart_and_can_be_answered(
    tmp_path: Any, engine: Engine, world: World
) -> None:
    from services.orchestrator.src.runtime import build_engine

    world.scores = borderline_scores()
    run = make_run(engine, NO_AUDIENCE)
    await engine.execute(run)
    reborn = build_engine(str(tmp_path / "state"), redis_url="")
    assert await reborn.recover() == 0  # waiting runs stay parked
    again = reborn.get("run_q")
    assert again is not None and again.status == RunStatus.WAITING_CLARIFICATION
    reborn.answer(again, "Developers")
    await reborn.tasks["run_q"]
    assert again.status == RunStatus.COMPLETED


# ------------------------------------------------------------------ step cache
async def test_identical_inputs_reuse_cached_steps_across_runs(engine: Engine, world: World) -> None:
    first = new_validate_run(engine, run_id="run_a", idea_id="idea_a")
    await engine.execute(first)
    calls_after_first = (world.count("kb", "/search"), world.count("agents", "/score-all"))

    second = new_validate_run(engine, run_id="run_b", idea_id="idea_b")
    await engine.execute(second)

    assert (world.count("kb", "/search"), world.count("agents", "/score-all")) == calls_after_first
    hits = [e for e in second.events if e.get("cache_hit")]
    assert {e["stage"] for e in hits} == {"evidence", "estimate", "scorers"}
    assert second.cost_usd == 0.0 and second.result is not None
    assert second.result["verdict"] == first.result["verdict"]  # type: ignore[index]
    assert world.count("verdict", "/verdict") == 2  # the deterministic engine always re-runs


async def test_changed_input_misses_the_cache(engine: Engine, world: World) -> None:
    await engine.execute(new_validate_run(engine, run_id="run_a", idea_id="idea_a"))
    other = new_validate_run(engine, run_id="run_b", idea_id="idea_b", text=IDEA_VARIANT)
    await engine.execute(other)
    assert world.count("kb", "/search") == 2 and world.count("agents", "/score-all") == 2
    assert not [e for e in other.events if e.get("cache_hit")]


IDEA_VARIANT = "A mobile app for students that turns lecture recordings into flashcards with an llm."


async def test_failed_steps_are_not_cached(engine: Engine, world: World) -> None:
    world.override("kb", "POST", "/search", lambda r: httpx.Response(500, json={}))
    await engine.execute(new_validate_run(engine, run_id="run_a", idea_id="idea_a"))
    world.overrides.clear()
    ok = new_validate_run(engine, run_id="run_b", idea_id="idea_b")
    await engine.execute(ok)
    assert ok.result is not None and len(ok.result["evidence"]) == 4  # fresh retrieval, no cached error


async def test_answer_endpoint_resumes_run_and_validates_state(engine: Engine, world: World) -> None:
    world.scores = borderline_scores()
    run = make_run(engine, NO_AUDIENCE, run_id="run_api")
    await engine.execute(run)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://orch") as client:
        assert (await client.post("/runs/run_api/answer", json={"answer": ""})).status_code == 422
        resp = await client.post("/runs/run_api/answer", json={"answer": "Students"})
        assert resp.status_code == 200 and resp.json()["status"] == "running"
        await engine.tasks["run_api"]
        assert (await client.get("/runs/run_api")).json()["status"] == "completed"
        assert (await client.post("/runs/run_api/answer", json={"answer": "again"})).status_code == 409


async def test_discover_never_asks_clarifying_questions(engine: Engine, world: World) -> None:
    world.scores = borderline_scores()
    run = engine.new_run("run_d", "discover", "u_1", {"run_id": "run_d", "profile": PROFILE})
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED and not [e for e in run.events if e["type"] == "clarify"]


async def test_cache_keys_follow_the_evidence_content_not_just_its_ids(engine: Engine, world: World) -> None:
    engine.cfg.cache_ttls["evidence"] = 0  # cached retrievals expire at once, so the KB is queried again
    try:
        await engine.execute(new_validate_run(engine, run_id="run_a", idea_id="idea_a"))
        changed = [{**e, "quote": e["quote"] + " (re-ingested with new content)"} for e in world.evidence]
        world.evidence = changed  # same evidence ids, different text behind them
        second = new_validate_run(engine, run_id="run_b", idea_id="idea_b")
        await engine.execute(second)
    finally:
        engine.cfg.cache_ttls["evidence"] = 900
    assert world.count("kb", "/search") == 2
    assert world.count("agents", "/score-all") == 2 and world.count("agents", "/risk") == 2
    assert [e["stage"] for e in second.events if e.get("cache_hit")] == ["estimate"]  # text unchanged


def test_cache_entries_expire_in_the_file_backend(tmp_path: Path) -> None:
    store = StateStore(tmp_path, None)
    store.cache_set("k_live", {"output": 1}, ttl=3600)
    store.cache_set("k_dead", {"output": 2}, ttl=-1)
    assert store.cache_get("k_live") == {"output": 1}
    assert store.cache_get("k_dead") is None and store.cache_get("missing") is None
