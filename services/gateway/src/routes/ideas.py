"""Idea history, versions, comparison, challenge, and what-if routes (all owner-scoped)."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..repositories.idea_repo import IdeaRepository
from ..services.auth_service import get_current_user_id
from ..services.validation import clean_text

router = APIRouter(tags=["ideas"])


_DIMENSIONS = "^(demand_pain|competition|differentiation|feasibility|risk|learning)$"


class ChallengeRequest(BaseModel):
    claim_text: str = Field(..., min_length=5, max_length=1000)
    dimension: str = Field(..., pattern=_DIMENSIONS)

    @field_validator("claim_text")
    @classmethod
    def _clean(cls, v: str) -> str:
        return clean_text(v, multiline=True)


class WhatIfApplyRequest(BaseModel):
    change: str = Field(..., min_length=3, max_length=500)
    dimension: str = Field(..., pattern=_DIMENSIONS)
    delta: float = Field(..., ge=-5.0, le=5.0)

    @field_validator("change")
    @classmethod
    def _clean(cls, v: str) -> str:
        return clean_text(v)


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


def _side(repo: IdeaRepository, idea_id: str, user_id: str) -> dict[str, Any]:
    versions = _owned_versions(repo, idea_id, user_id)
    idea = repo.get_idea(idea_id, user_id)
    latest = versions[-1]
    return {
        "id": idea_id,
        "title": idea.title if idea else idea_id,
        "version": latest["version"],
        "verdict": latest["verdict"],
    }


def dimension_diff(a: dict[str, Any] | None, b: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Per-dimension scores of both verdicts; ``delta`` is ``b - a`` (None when a side has no score)."""

    def scores(verdict: dict[str, Any] | None) -> dict[str, float]:
        return {s["dimension"]: float(s["score"]) for s in (verdict or {}).get("scores", [])}

    sa, sb = scores(a), scores(b)
    order = [d for d in ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")]
    dims = [d for d in order if d in sa or d in sb] + sorted((set(sa) | set(sb)) - set(order))
    return [
        {
            "dimension": d,
            "a": sa.get(d),
            "b": sb.get(d),
            "delta": round(sb[d] - sa[d], 2) if d in sa and d in sb else None,
        }
        for d in dims
    ]


@router.get("/compare")
def compare_ideas(
    a: str = Query(..., min_length=1, max_length=64, description="First idea_id"),
    b: str = Query(..., min_length=1, max_length=64, description="Second idea_id"),
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = IdeaRepository(db)
    side_a = _side(repo, a, user_id)
    side_b = _side(repo, b, user_id)
    return {
        "idea_a": side_a,
        "idea_b": side_b,
        "dimensions": dimension_diff(side_a["verdict"], side_b["verdict"]),
    }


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
