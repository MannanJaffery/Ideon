"""M3 Orchestrator: Discover & Validate workflows with a persisted state machine."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from ideon_schemas import StudentProfile
from pydantic import BaseModel, Field

from . import clients
from .config import settings
from .runtime import get_engine
from .state import RunState, RunStatus


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await get_engine().recover()
    yield


app = FastAPI(title="Ideon M3 Orchestrator", version="0.2.0", lifespan=lifespan)


class DiscoverStartRequest(BaseModel):
    run_id: str
    profile: StudentProfile
    niche_wish: str = ""


class ValidateStartRequest(BaseModel):
    run_id: str
    idea_id: str
    title: str
    idea_text: str
    profile: StudentProfile


class AnswerPayload(BaseModel):
    answer: str = Field(..., min_length=1)


class ApprovePayload(BaseModel):
    approved: bool


class ChallengePayload(BaseModel):
    user_id: str
    claim_text: str
    dimension: str


class WhatIfPayload(BaseModel):
    user_id: str
    change: str
    dimension: str
    delta: float


def _run_or_404(run_id: str) -> RunState:
    run = get_engine().get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "orchestrator"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready", "state_backend": get_engine().store.backend}


@app.post("/discover")
async def start_discover(req: DiscoverStartRequest) -> dict[str, Any]:
    eng = get_engine()
    if eng.get(req.run_id) is not None:
        raise HTTPException(status_code=409, detail="run_id already exists")
    run = eng.new_run(req.run_id, "discover", req.profile.user_id, req.model_dump(mode="json"))
    eng.launch(run)
    return {"run_id": run.run_id, "status": run.status.value}


@app.post("/validate")
async def start_validate(req: ValidateStartRequest) -> dict[str, Any]:
    eng = get_engine()
    if eng.get(req.run_id) is not None:
        raise HTTPException(status_code=409, detail="run_id already exists")
    run = eng.new_run(req.run_id, "validate", req.profile.user_id, req.model_dump(mode="json"))
    eng.launch(run)
    return {"run_id": run.run_id, "status": run.status.value}


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    return _run_or_404(run_id).public_view()


@app.get("/runs/{run_id}/events")
async def stream_events(run_id: str, request: Request) -> StreamingResponse:
    """Replay past events, then stream live ones (heartbeat comments); ends after the ``done`` event."""
    run = _run_or_404(run_id)
    try:
        last_id = int(request.headers.get("last-event-id", "0"))
    except ValueError:
        last_id = 0
    return StreamingResponse(
        get_engine().event_stream(run, last_event_id=last_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/runs/{run_id}/answer")
async def answer_question(run_id: str, payload: AnswerPayload) -> dict[str, Any]:
    run = _run_or_404(run_id)
    if run.status != RunStatus.WAITING_CLARIFICATION:
        raise HTTPException(status_code=409, detail=f"Run is {run.status.value}, not waiting for an answer")
    get_engine().answer(run, payload.answer.strip())
    return {"run_id": run_id, "status": run.status.value}


@app.post("/runs/{run_id}/approve")
async def approve_run(run_id: str, payload: ApprovePayload) -> dict[str, Any]:
    run = _run_or_404(run_id)
    if run.status != RunStatus.WAITING_APPROVAL:
        raise HTTPException(status_code=409, detail=f"Run is {run.status.value}, not waiting for approval")
    get_engine().approve(run, payload.approved)
    return {"run_id": run_id, "status": run.status.value}


@app.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str) -> dict[str, Any]:
    _run_or_404(run_id)
    run = await get_engine().cancel(run_id)
    assert run is not None
    return {"run_id": run_id, "status": run.status.value}


def _snapshot_or_404(user_id: str, idea_id: str) -> dict[str, Any]:
    snap = get_engine().store.load_snapshot(user_id, idea_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="Idea snapshot not found")
    return snap


@app.post("/ideas/{idea_id}/challenge")
async def challenge_idea(idea_id: str, payload: ChallengePayload) -> dict[str, Any]:
    eng = get_engine()
    snap = _snapshot_or_404(payload.user_id, idea_id)
    async with clients.new_client(15.0) as client:
        chk = await client.post(
            f"{settings.agents_url}/check",
            json={
                "claims": [
                    {
                        "claim_id": f"chk_{uuid.uuid4().hex[:6]}",
                        "text": payload.claim_text,
                        "evidence_ids": [e["evidence_id"] for e in snap["evidence"][:1]],
                        "dimension": payload.dimension,
                    }
                ],
                "evidence": snap["evidence"],
            },
        )
        supported = bool(chk.json()["results"][0]["supported"]) if chk.status_code == 200 else False
        verdict_data = snap["verdict"]
        if supported:
            vrd = await client.post(
                f"{settings.verdict_url}/verdict",
                json={
                    "idea_id": idea_id,
                    "run_id": verdict_data["run_id"],
                    "version": verdict_data["version"] + 1,
                    "profile": snap["profile"],
                    "scores": verdict_data["scores"],
                    "n_sources": snap["n_sources"],
                    "n_platforms": snap["n_platforms"],
                    "estimated_hours": snap["estimated_hours"],
                    "accepted_objections": [payload.dimension],
                },
            )
            if vrd.status_code == 200:
                snap["verdict"] = vrd.json()
                eng.store.save_snapshot(payload.user_id, idea_id, snap)
    return {"supported": supported, "verdict": snap["verdict"]}


@app.post("/ideas/{idea_id}/whatif")
async def apply_whatif(idea_id: str, payload: WhatIfPayload) -> dict[str, Any]:
    eng = get_engine()
    snap = _snapshot_or_404(payload.user_id, idea_id)
    verdict_data = snap["verdict"]
    updated_scores = []
    for s in verdict_data["scores"]:
        sc = dict(s)
        if sc["dimension"] == payload.dimension:
            sc["score"] = min(5.0, round(sc["score"] + payload.delta, 2))
        updated_scores.append(sc)
    try:
        async with clients.new_client(15.0) as client:
            vrd = await client.post(
                f"{settings.verdict_url}/verdict",
                json={
                    "idea_id": idea_id,
                    "run_id": verdict_data["run_id"],
                    "version": verdict_data["version"] + 1,
                    "profile": snap["profile"],
                    "scores": updated_scores,
                    "n_sources": snap["n_sources"],
                    "n_platforms": snap["n_platforms"],
                    "estimated_hours": snap["estimated_hours"],
                },
            )
            vrd.raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Verdict service error: {exc}") from exc
    snap["verdict"] = vrd.json()
    eng.store.save_snapshot(payload.user_id, idea_id, snap)
    return {"verdict": snap["verdict"]}
