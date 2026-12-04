"""Idea history, versions, comparison, challenge, and what-if routes."""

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


@router.get("/ideas")
def list_ideas(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    return IdeaRepository(db).list_ideas(user_id)


@router.get("/ideas/{idea_id}/versions")
def get_idea_versions(
    idea_id: str,
    _: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    versions = IdeaRepository(db).get_versions(idea_id)
    if not versions:
        raise HTTPException(status_code=404, detail="Idea not found")
    return versions


@router.get("/compare")
def compare_ideas(
    a: str = Query(..., description="First idea_id"),
    b: str = Query(..., description="Second idea_id"),
    _: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = IdeaRepository(db)
    va = repo.get_versions(a)
    vb = repo.get_versions(b)
    if not va or not vb:
        raise HTTPException(status_code=404, detail="One or both ideas not found")
    return {"idea_a": {"id": a, "latest": va[-1]}, "idea_b": {"id": b, "latest": vb[-1]}}


@router.post("/ideas/{idea_id}/challenge")
async def challenge_claim(
    idea_id: str,
    req: ChallengeRequest,
    _: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{settings.orchestrator_url}/ideas/{idea_id}/challenge",
            json=req.model_dump(),
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]


@router.post("/ideas/{idea_id}/whatif")
async def apply_whatif(
    idea_id: str,
    req: WhatIfApplyRequest,
    _: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            f"{settings.orchestrator_url}/ideas/{idea_id}/whatif",
            json=req.model_dump(),
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]
