"""Run orchestration proxy routes (/discover, /validate, /runs/{id}, /events, /answer, /approve)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from .. import metrics
from ..cache import cache
from ..config import settings
from ..db import ApprovalRow, IdeaRow, get_db
from ..repositories.run_repo import RunRepository
from ..repositories.user_repo import UserRepository
from ..services.auth_service import get_current_user_id, get_stream_user_id
from ..services.persistence import verdict_cache_key
from ..services.validation import ID_RX, clean_text

router = APIRouter(tags=["runs"])


class DiscoverRequest(BaseModel):
    niche_wish: str = Field(default="", max_length=300)

    @field_validator("niche_wish")
    @classmethod
    def _clean(cls, v: str) -> str:
        return clean_text(v)


class ValidateRequest(BaseModel):
    idea_id: str | None = Field(default=None, pattern=ID_RX.pattern)
    title: str = Field(..., min_length=2, max_length=200)
    idea_text: str = Field(..., min_length=10, max_length=5000)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, v: str) -> str:
        cleaned = clean_text(v)
        if len(cleaned) < 2:
            raise ValueError("title must contain at least 2 visible characters")
        return cleaned

    @field_validator("idea_text")
    @classmethod
    def _clean_text(cls, v: str) -> str:
        cleaned = clean_text(v, multiline=True)
        if len(cleaned) < 10:
            raise ValueError("idea_text must contain at least 10 visible characters")
        return cleaned


class AnswerRequest(BaseModel):
    answer: str = Field(..., min_length=1, max_length=2000)

    @field_validator("answer")
    @classmethod
    def _clean(cls, v: str) -> str:
        cleaned = clean_text(v, multiline=True)
        if not cleaned:
            raise ValueError("answer must not be blank")
        return cleaned


class ApproveRequest(BaseModel):
    approved: bool


def _require_owner(db: Session, run_id: str, user_id: str) -> None:
    """404 (not 403) when the run is unknown or belongs to someone else."""
    if RunRepository(db).owner_of(run_id) != user_id:
        raise HTTPException(status_code=404, detail="Run not found")


def _idea_available(db: Session, idea_id: str, user_id: str) -> bool:
    """True when the idea does not exist yet or is owned by ``user_id``."""
    row = db.get(IdeaRow, idea_id)
    return row is None or row.user_id == user_id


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
    return {"run_id": run_id, "status": data.get("status", "running")}


@router.post("/validate")
async def start_validate(
    req: ValidateRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    profile = UserRepository(db).get_profile(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")

    if req.idea_id and not _idea_available(db, req.idea_id, user_id):
        raise HTTPException(status_code=404, detail="Idea not found")

    cache_key = await verdict_cache_key(user_id, req.idea_text, profile.profile_version)
    cached, hit = cache.get_json(cache_key)
    if hit and cached is not None:
        metrics.inc("validate_cache_hits_total")
        return {
            "run_id": cached.get("run_id", "cached"),
            "status": "completed",
            "cache_hit": True,
            "result": cached,
        }

    metrics.inc("validate_cache_misses_total")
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
    # The orchestrator works in the background and stores the verdict (and fills the cache) through
    # /internal/persist when the run completes; the UI follows progress over SSE.
    return {"run_id": run_id, "status": data.get("status", "running"), "cache_hit": False}


@router.get("/runs/{run_id}")
async def get_run_status(
    run_id: str, user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, Any]:
    _require_owner(db, run_id, user_id)
    return await _orchestrator("GET", f"/runs/{run_id}", timeout=10.0)  # type: ignore[no-any-return]


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    last_event_id: str | None = Header(default=None),
    user_id: str = Depends(get_stream_user_id),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    _require_owner(db, run_id, user_id)

    upstream_headers = {"last-event-id": last_event_id} if last_event_id else {}

    async def event_stream() -> Any:
        async with httpx.AsyncClient(timeout=None) as client:
            url = f"{settings.orchestrator_url}/runs/{run_id}/events"
            async with client.stream("GET", url, headers=upstream_headers) as resp:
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
