"""C12: replay re-executes a stored run through the real pipeline with recorded outputs and diffs verdicts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from services.agentops.src import replay
from services.orchestrator.src.config import settings
from services.orchestrator.src.engine import Engine
from services.orchestrator.src.state import RunStatus
from services.orchestrator.tests.conftest import PROFILE, World, make_scores, new_validate_run

BORDERLINE = 3.5  # portfolio weights -> weighted score 70: GO at T_go=70, flips under perturbation


def state_dir(eng: Engine) -> Path:
    return eng.store.dir


async def replay_of(eng: Engine, run_id: str) -> replay.ReplayReport:
    await eng.drain()
    run, recording = replay.load_recorded_run(state_dir(eng), run_id)
    return await replay.replay_run(run, recording)


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replay must never touch the network: any real transport use fails the test."""
    monkeypatch.setenv("EVIDENCE_MIN_SHARED", "0")  # recorded evidence is canned, not tailored to the idea

    async def forbidden(self: Any, request: Any) -> Any:
        raise AssertionError(f"real network used: {request.url}")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)


async def test_validate_run_replays_to_an_identical_verdict_without_network(
    engine: Engine, world: World
) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED

    report = await replay_of(engine, "run_1")
    assert report.matched and report.diffs == [] and report.divergences == []
    assert report.recorded_status == report.replayed_status == "completed"
    assert report.exchanges_used == report.exchanges_recorded > 5
    # recorded outputs were used: replay triggered no new calls on the fake services
    assert world.count("agents", "/score-all") == 1 and world.count("kb", "/search") == 1


async def test_changed_thresholds_are_detected_as_a_verdict_regression(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.scores = make_scores(BORDERLINE, ids=("card_0#c0", "card_1#c0"))
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.result is not None and run.result["verdict"] == "GO"

    monkeypatch.setenv("T_GO", "95")  # someone retunes the engine: the same recorded evidence now gives PIVOT
    report = await replay_of(engine, "run_1")
    assert not report.matched
    fields = {(d["where"], d["field"]) for d in report.diffs}
    assert ("validate", "verdict") in fields and ("validate", "thresholds") in fields
    verdict_diff = next(d for d in report.diffs if d["field"] == "verdict")
    assert verdict_diff["recorded"] == "GO" and verdict_diff["replayed"] == "PIVOT"
    assert any("/internal/persist" in d for d in report.divergences)  # the persisted payload differs too


async def test_tampered_recording_is_detected(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    await engine.drain()
    stored, recording = replay.load_recorded_run(state_dir(engine), "run_1")
    for ex in recording["exchanges"]:
        if ex["url"].endswith("/score-all"):
            for s in ex["response"]["scores"]:
                s["score"] = 1.0  # pretend the scorers had answered differently
    report = await replay.replay_run(stored, recording)
    assert not report.matched
    assert any(d["field"] == "verdict" or d["field"] == "score" for d in report.diffs)


async def test_pipeline_wiring_changes_surface_as_request_divergences(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    await engine.drain()
    stored, recording = replay.load_recorded_run(state_dir(engine), "run_1")
    for ex in recording["exchanges"]:
        if ex["url"].endswith("/estimate"):
            ex["request"]["scope_factor"] = 0.5  # as if the pipeline used to send something else
    report = await replay.replay_run(stored, recording)
    assert any("/estimate: request differs" in d for d in report.divergences) and not report.matched


async def test_discover_run_replays_through_the_whole_debate(engine: Engine, world: World) -> None:
    run = engine.new_run(
        "run_d", "discover", "u_1", {"run_id": "run_d", "profile": PROFILE, "niche_wish": "devtools"}
    )
    await engine.execute(run)
    assert run.status == RunStatus.COMPLETED and run.result is not None and len(run.result["ideas"]) == 2
    report = await replay_of(engine, "run_d")
    assert report.matched and report.workflow == "discover" and report.exchanges_used > 10


async def test_runs_answered_from_the_step_cache_replay_from_recorded_cache_hits(
    engine: Engine, world: World
) -> None:
    await engine.execute(new_validate_run(engine, run_id="run_a", idea_id="idea_a"))
    second = new_validate_run(engine, run_id="run_b", idea_id="idea_b")
    await engine.execute(second)
    assert any(e.get("cache_hit") for e in second.events)
    _, rec_b = replay.load_recorded_run(state_dir(engine), "run_b")
    assert rec_b["cache_hits"] and not [e for e in rec_b["exchanges"] if e["url"].endswith("/score-all")]
    report = await replay_of(engine, "run_b")
    assert report.matched and report.divergences == []


async def test_clarification_and_approval_flows_replay_cleanly(
    engine: Engine, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "max_cost_usd", 0.001)  # forces an approval before the scorers
    profile = {**PROFILE, "hours_per_week": 12}  # 144h available vs a 105-210h range -> scope question
    run = engine.new_run(
        "run_q",
        "validate",
        "u_1",
        {
            "run_id": "run_q",
            "idea_id": "idea_q",
            "title": "T",
            "idea_text": (
                "A web app dashboard with a backend api that scrapes datasets, integrates with slack, "
                "and uses a machine learning model to predict outages for small dev teams."
            ),
            "profile": profile,
        },
    )
    await engine.execute(run)
    assert run.status == RunStatus.WAITING_CLARIFICATION
    engine.answer(run, "Core MVP only (one main feature)")
    await engine.tasks["run_q"]
    assert run.status == RunStatus.WAITING_APPROVAL
    engine.approve(run, True)
    await engine.tasks["run_q"]
    assert run.status == RunStatus.COMPLETED

    report = await replay_of(engine, "run_q")
    assert report.matched, report.to_dict()


async def test_failed_downstream_calls_replay_as_the_same_failures(engine: Engine, world: World) -> None:
    world.override("kb", "POST", "/search", lambda r: httpx.Response(500, json={"detail": "down"}))
    world.evidence = []
    run = new_validate_run(engine)
    await engine.execute(run)
    assert run.result is not None and run.result["verdict"] == "INSUFFICIENT_EVIDENCE"
    report = await replay_of(engine, "run_1")
    assert report.matched and report.divergences == []


# ------------------------------------------------------------------ CLI
async def test_cli_exit_codes_and_output(
    engine: Engine, world: World, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    world.scores = make_scores(BORDERLINE, ids=("card_0#c0", "card_1#c0"))
    await engine.execute(new_validate_run(engine))
    await engine.drain()
    args = ["run_1", "--state-dir", str(state_dir(engine))]

    # The CLI starts its own event loop, so run it in a worker thread from this async test.
    import asyncio

    code = await asyncio.to_thread(replay.main, args)
    out = capsys.readouterr().out
    assert code == 0 and "MATCH" in out and "MISMATCH" not in out

    code = await asyncio.to_thread(replay.main, [*args, "--json"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 0 and payload["matched"] is True and payload["run_id"] == "run_1"

    monkeypatch.setenv("T_GO", "95")
    code = await asyncio.to_thread(replay.main, args)
    out = capsys.readouterr().out
    assert code == 1 and "MISMATCH" in out and "DIFF validate.verdict" in out


def test_cli_returns_2_for_unknown_run_or_missing_recording(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from services.orchestrator.src.state import RunState
    from services.orchestrator.src.store import StateStore

    assert replay.main(["nope", "--state-dir", str(tmp_path)]) == 2
    assert "not found" in capsys.readouterr().err
    StateStore(tmp_path, None).save_run(RunState(run_id="old", workflow="validate", user_id="u").to_dict())
    assert replay.main(["old", "--state-dir", str(tmp_path)]) == 2
    assert "no recording" in capsys.readouterr().err


def test_diff_helpers() -> None:
    result = {"verdict": "GO", "score": 71.0, "scores": [{"dimension": "risk", "score": 3.0}]}
    assert replay.diff_results(result, dict(result), "validate") == []
    changed = replay.diff_results(result, {**result, "score": 69.0, "verdict": "PIVOT"}, "validate")
    assert {d["field"] for d in changed} == {"score", "verdict"}
    assert replay.diff_results(result, None, "validate")[0]["field"] == "(missing)"
    ranking = {"ideas": [{"idea_id": "a", "verdict": result}, {"idea_id": "b", "verdict": result}]}
    flipped = {"ideas": list(reversed(ranking["ideas"]))}
    assert [d["where"] for d in replay.diff_results(ranking, flipped, "discover")] == ["ranking"]
