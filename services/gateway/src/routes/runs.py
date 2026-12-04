"""Run orchestration proxy routes (/discover, /validate, /runs/{id}, /events, /answer, /approve)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from ideon_schemas import VerdictResult
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..cache import cache
from ..config import settings
from ..db import ApprovalRow, get_db
from ..repositories.idea_repo import IdeaRepository
from ..repositories.user_repo import UserRepository
from ..services.auth_service import get_current_user_id

router = APIRouter(tags=["runs"])


class DiscoverRequest(BaseModel):
    niche_wish: str = Field(default="", max_length=500)


class ValidateRequest(BaseModel):
    idea_id: str | None = None
    title: str = Field(..., min_length=2, max_length=200)
    idea_text: str = Field(..., min_length=10, max_length=5000)


class AnswerRequest(BaseModel):
    answer: str = Field(..., min_length=1, max_length=2000)


class ApproveRequest(BaseModel):
    approved: bool


@router.post("/discover")
async def start_discover(
    req: DiscoverRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = UserRepository(db).get_profile(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")

    run_id = f"run_{uuid.uuid4().hex[:10]}"
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{settings.orchestrator_url}/discover",
            json={"run_id": run_id, "profile": profile.model_dump(mode="json"), "niche_wish": req.niche_wish},
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]


@router.post("/validate")
async def start_validate(
    req: ValidateRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = UserRepository(db).get_profile(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")

    cache_key = cache.build_verdict_key(req.idea_text, profile.profile_version, "r1", "m11@v1")
    cached, hit = cache.get_json(cache_key)
    if hit and cached is not None:
        return {"run_id": cached.get("run_id", "cached"), "cache_hit": True, "result": cached}

    run_id = f"run_{uuid.uuid4().hex[:10]}"
    idea_id = req.idea_id or f"idea_{uuid.uuid4().hex[:8]}"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{settings.orchestrator_url}/validate",
            json={
                "run_id": run_id,
                "idea_id": idea_id,
                "title": req.title,
                "idea_text": req.idea_text,
                "profile": profile.model_dump(mode="json"),
            },
        )
        resp.raise_for_status()
        data = resp.json()
        data["cache_hit"] = False
        if data.get("result"):
            verdict_obj = VerdictResult.model_validate(data["result"])
            IdeaRepository(db).save_idea_verdict(
                user_id=user_id,
                title=req.title,
                idea_text=req.idea_text,
                source="own",
                verdict=verdict_obj,
            )
            cache.set_json(cache_key, data["result"])
        return data  # type: ignore[no-any-return]


@router.get("/runs/{run_id}")
async def get_run_status(run_id: str, _: str = Depends(get_current_user_id)) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{settings.orchestrator_url}/runs/{run_id}")
        if resp.status_code == 404:
            raise HTTPException(status_code=404, detail="Run not found")
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]


@router.get("/runs/{run_id}/events")
async def stream_run_events(run_id: str) -> StreamingResponse:
    async def event_stream() -> Any:
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("GET", f"{settings.orchestrator_url}/runs/{run_id}/events") as resp:
                async for chunk in resp.aiter_bytes():
                    yield chunk

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/runs/{run_id}/answer")
async def answer_clarifying(
    run_id: str, req: AnswerRequest, _: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{settings.orchestrator_url}/runs/{run_id}/answer", json={"answer": req.answer}
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]


@router.post("/runs/{run_id}/approve")
async def approve_step(
    run_id: str,
    req: ApproveRequest,
    _: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = db.query(ApprovalRow).filter(ApprovalRow.run_id == run_id).first()
    decision = "approved" if req.approved else "declined"
    if row is None:
        row = ApprovalRow(run_id=run_id, action="deep_search", decision=decision)
        db.add(row)
    else:
        row.decision = decision
    db.commit()

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(
            f"{settings.orchestrator_url}/runs/{run_id}/approve", json={"approved": req.approved}
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]
