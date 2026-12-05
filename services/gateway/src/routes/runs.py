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
from ..repositories.run_repo import RunRepository
from ..repositories.user_repo import UserRepository
from ..services.auth_service import get_current_user_id, get_stream_user_id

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


def _require_owner(db: Session, run_id: str, user_id: str) -> None:
    """404 (not 403) when the run is unknown or belongs to someone else."""
    if RunRepository(db).owner_of(run_id) != user_id:
        raise HTTPException(status_code=404, detail="Run not found")


async def _orchestrator(
    method: str, path: str, *, json: dict[str, Any] | None = None, timeout: float = 60.0
) -> Any:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.request(method, f"{settings.orchestrator_url}{path}", json=json)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Orchestrator unavailable: {exc}") from exc
    if resp.status_code >= 400:
        detail: Any = resp.text
        try:
            detail = resp.json().get("detail", detail)
        except ValueError:
            pass
        raise HTTPException(status_code=resp.status_code, detail=detail)
    return resp.json()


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
    RunRepository(db).register(run_id, user_id, "discover")
    data = await _orchestrator(
        "POST",
        "/discover",
        json={"run_id": run_id, "profile": profile.model_dump(mode="json"), "niche_wish": req.niche_wish},
    )
    return data  # type: ignore[no-any-return]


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
    RunRepository(db).register(run_id, user_id, "validate", idea_id)
    data = await _orchestrator(
        "POST",
        "/validate",
        json={
            "run_id": run_id,
            "idea_id": idea_id,
            "title": req.title,
            "idea_text": req.idea_text,
            "profile": profile.model_dump(mode="json"),
        },
    )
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
async def get_run_status(
    run_id: str, user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, Any]:
    _require_owner(db, run_id, user_id)
    return await _orchestrator("GET", f"/runs/{run_id}", timeout=10.0)  # type: ignore[no-any-return]


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    user_id: str = Depends(get_stream_user_id),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    _require_owner(db, run_id, user_id)

    async def event_stream() -> Any:
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("GET", f"{settings.orchestrator_url}/runs/{run_id}/events") as resp:
                async for chunk in resp.aiter_bytes():
                    yield chunk

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/runs/{run_id}/answer")
async def answer_clarifying(
    run_id: str,
    req: AnswerRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_owner(db, run_id, user_id)
    return await _orchestrator(  # type: ignore[no-any-return]
        "POST", f"/runs/{run_id}/answer", json={"answer": req.answer}, timeout=10.0
    )


@router.post("/runs/{run_id}/approve")
async def approve_step(
    run_id: str,
    req: ApproveRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _require_owner(db, run_id, user_id)
    row = db.query(ApprovalRow).filter(ApprovalRow.run_id == run_id).first()
    decision = "approved" if req.approved else "declined"
    if row is None:
        row = ApprovalRow(run_id=run_id, action="deep_search", decision=decision)
        db.add(row)
    else:
        row.decision = decision
    db.commit()
    return await _orchestrator(  # type: ignore[no-any-return]
        "POST", f"/runs/{run_id}/approve", json={"approved": req.approved}, timeout=10.0
    )


@router.post("/runs/{run_id}/cancel")
async def cancel_run(
    run_id: str, user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, Any]:
    _require_owner(db, run_id, user_id)
    return await _orchestrator("POST", f"/runs/{run_id}/cancel", json={}, timeout=10.0)  # type: ignore[no-any-return]
