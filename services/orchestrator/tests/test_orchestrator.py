"""HTTP-level tests for the orchestrator API (ASGI transport, fake downstream services)."""

from __future__ import annotations

import httpx

from services.orchestrator.src.engine import Engine
from services.orchestrator.src.main import app

from .conftest import IDEA_TEXT, PROFILE, World


def api() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://orch")


async def test_health_and_ready(engine: Engine) -> None:
    async with api() as client:
        assert (await client.get("/health")).status_code == 200
        ready = await client.get("/ready")
        assert ready.status_code == 200 and ready.json()["state_backend"] == "file"


async def test_validate_endpoint_and_run_view(engine: Engine, world: World) -> None:
    body = {
        "run_id": "run_api",
        "idea_id": "idea_api",
        "title": "CI log helper",
        "idea_text": IDEA_TEXT,
        "profile": PROFILE,
    }
    async with api() as client:
        resp = await client.post("/validate", json=body)
        assert resp.status_code == 200 and resp.json()["status"] == "running"
        await engine.tasks["run_api"]
        run = (await client.get("/runs/run_api")).json()
        assert run["workflow"] == "validate" and run["status"] == "completed"
        assert run["result"]["idea_id"] == "idea_api" and "step_outputs" not in run
        assert (await client.get("/runs/unknown")).status_code == 404
        events = await client.get("/runs/run_api/events")
        assert events.status_code == 200 and '"type": "done"' in events.text


async def test_answer_and_approve_conflict_when_not_waiting(engine: Engine, world: World) -> None:
    body = {"run_id": "run_c", "idea_id": "i", "title": "T", "idea_text": IDEA_TEXT, "profile": PROFILE}
    async with api() as client:
        await client.post("/validate", json=body)
        await engine.tasks["run_c"]
        assert (await client.post("/runs/run_c/answer", json={"answer": "x"})).status_code == 409
        assert (await client.post("/runs/run_c/approve", json={"approved": True})).status_code == 409
        cancelled = await client.post("/runs/run_c/cancel")
        assert cancelled.status_code == 200 and cancelled.json()["status"] == "completed"
        assert (await client.post("/runs/none/cancel")).status_code == 404
