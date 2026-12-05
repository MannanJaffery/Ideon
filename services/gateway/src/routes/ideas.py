"""Idea history, versions, comparison, challenge, and what-if routes (all owner-scoped)."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..repositories.idea_repo import IdeaRepository
from ..services.auth_service import get_current_user_id

router = APIRouter(tags=["ideas"])


class ChallengeRequest(BaseModel):
    claim_text: str
    dimension: str


class WhatIfApplyRequest(BaseModel):
    change: str
    dimension: str
    delta: float


def _owned_versions(repo: IdeaRepository, idea_id: str, user_id: str) -> list[dict[str, Any]]:
    if repo.get_idea(idea_id, user_id) is None:
        raise HTTPException(status_code=404, detail="Idea not found")
    versions = repo.get_versions(idea_id)
    if not versions:
        raise HTTPException(status_code=404, detail="Idea not found")
    return versions


@router.get("/ideas")
def list_ideas(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return IdeaRepository(db).list_ideas(user_id)


@router.get("/ideas/{idea_id}/versions")
def get_idea_versions(
    idea_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return _owned_versions(IdeaRepository(db), idea_id, user_id)


@router.get("/compare")
def compare_ideas(
    a: str = Query(..., description="First idea_id"),
    b: str = Query(..., description="Second idea_id"),
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = IdeaRepository(db)
    va = _owned_versions(repo, a, user_id)
    vb = _owned_versions(repo, b, user_id)
    return {"idea_a": {"id": a, "latest": va[-1]}, "idea_b": {"id": b, "latest": vb[-1]}}


async def _proxy_post(path: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(f"{settings.orchestrator_url}{path}", json=body)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Orchestrator unavailable: {exc}") from exc
    if resp.status_code >= 400:
        detail: Any = resp.text
        try:
            detail = resp.json().get("detail", detail)
        except ValueError:
            pass
        raise HTTPException(status_code=resp.status_code, detail=detail)
    return resp.json()  # type: ignore[no-any-return]


@router.post("/ideas/{idea_id}/challenge")
async def challenge_claim(
    idea_id: str,
    req: ChallengeRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _owned_versions(IdeaRepository(db), idea_id, user_id)
    return await _proxy_post(f"/ideas/{idea_id}/challenge", {**req.model_dump(), "user_id": user_id})


@router.post("/ideas/{idea_id}/whatif")
async def apply_whatif(
    idea_id: str,
    req: WhatIfApplyRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _owned_versions(IdeaRepository(db), idea_id, user_id)
    return await _proxy_post(f"/ideas/{idea_id}/whatif", {**req.model_dump(), "user_id": user_id})
