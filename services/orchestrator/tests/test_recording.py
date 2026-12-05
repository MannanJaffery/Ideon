"""C12: the orchestrator records every downstream exchange of a run so it can be replayed exactly."""

from __future__ import annotations

import httpx

from services.orchestrator.src.engine import Engine

from .conftest import World, new_validate_run


async def test_every_exchange_is_recorded_as_a_snapshot_and_persisted(engine: Engine, world: World) -> None:
    run = new_validate_run(engine)
    await engine.execute(run)
    rec = engine.store.load_recording("run_1")
    assert rec is not None
    urls = [e["url"].split("/", 3)[-1] for e in rec["exchanges"]]
    for expected in (
        "rail",
        "search",
        "niches",
        "estimate",
        "risk",
        "score-all",
        "verdict",
        "internal/persist",
    ):
        assert expected in urls
    persisted = next(e for e in rec["exchanges"] if e["url"].endswith("/internal/persist"))
    # the recording holds the payload as sent, not a reference mutated later (the version is set afterwards)
    assert persisted["request"]["result"]["version"] == 1
    assert persisted["response"] == {"idea_id": "idea_1", "version": 1}
    assert all(e["latency_ms"] >= 0 for e in rec["exchanges"])


async def test_failures_are_recorded_with_their_status_or_error(engine: Engine, world: World) -> None:
    world.override("kb", "POST", "/search", lambda r: httpx.Response(503, json={"detail": "down"}))

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    world.override("agents", "POST", "/risk", broken)
    await engine.execute(new_validate_run(engine))
    rec = engine.store.load_recording("run_1")
    assert rec is not None
    search = [e for e in rec["exchanges"] if e["url"].endswith("/search")]
    assert len(search) == 3 and all(e["status"] == 503 for e in search)  # every retry attempt
    risk = [e for e in rec["exchanges"] if e["url"].endswith("/risk")]
    assert risk and all(e["error"] == "ConnectError" for e in risk)


async def test_recording_survives_pause_and_resume_in_the_same_file(engine: Engine, world: World) -> None:
    from services.orchestrator.src.config import settings

    settings.max_cost_usd = 0.001
    try:
        run = new_validate_run(engine)
        await engine.execute(run)  # pauses before the scorers
        first = engine.store.load_recording("run_1")
        assert first is not None and not [e for e in first["exchanges"] if e["url"].endswith("/score-all")]
        engine.approve(run, True)
        await engine.tasks["run_1"]
    finally:
        settings.max_cost_usd = 0.25
    final = engine.store.load_recording("run_1")
    assert final is not None
    assert len(final["exchanges"]) > len(first["exchanges"])
    assert [e for e in final["exchanges"] if e["url"].endswith("/score-all")]
    assert [
        e for e in final["exchanges"] if e["url"].endswith("/search")
    ].__len__() == 1  # kept, not repeated
