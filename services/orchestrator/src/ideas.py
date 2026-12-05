"""Post-verdict actions on a stored idea: Challenge (critic re-check) and What-if (new version)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import clients
from .config import settings
from .retry import RetryableStatus, ServiceError
from .runtime import get_engine

router = APIRouter(tags=["ideas"])

DIMENSION_PATTERN = "^(demand_pain|competition|differentiation|feasibility|risk|learning)$"


class ChallengePayload(BaseModel):
    user_id: str = Field(..., min_length=1)
    claim_text: str = Field(..., min_length=5, max_length=1000)
    dimension: str = Field(..., pattern=DIMENSION_PATTERN)


class WhatIfPayload(BaseModel):
    user_id: str = Field(..., min_length=1)
    change: str = Field(..., min_length=3, max_length=500)
    dimension: str = Field(..., pattern=DIMENSION_PATTERN)
    delta: float = Field(..., ge=-5.0, le=5.0)


def load_snapshot(user_id: str, idea_id: str) -> dict[str, Any]:
    snap = get_engine().store.load_snapshot(user_id, idea_id)
    if snap is None:
        raise HTTPException(status_code=404, detail="Idea snapshot not found")
    return snap


async def call_service(method: str, url: str, body: Any = None, timeout: float = 20.0) -> Any:
    """One-shot call (users are waiting): transient failures surface as 502."""
    try:
        data, _ = await clients.request_json(method, url, json=body, timeout=timeout)
    except (RetryableStatus, ServiceError) as exc:
        raise HTTPException(status_code=502, detail=f"Downstream service error: {exc}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Downstream service unavailable: {exc}") from exc
    return data


def verdict_payload(
    snap: dict[str, Any], idea_id: str, scores: list[dict[str, Any]], **extra: Any
) -> dict[str, Any]:
    prev = snap["verdict"]
    return {
        "idea_id": idea_id,
        "run_id": prev["run_id"],
        "version": prev["version"] + 1,
        "profile": snap["profile"],
        "scores": scores,
        "n_sources": snap["n_sources"],
        "n_platforms": snap["n_platforms"],
        "estimated_hours": extra.pop("estimated_hours", snap["estimated_hours"]),
        "risk_blocker": snap.get("risk_blocker"),
        "duplicate_product": snap.get("duplicate_product"),
        **extra,
    }


async def save_new_version(
    user_id: str, idea_id: str, snap: dict[str, Any], verdict: dict[str, Any], change: str
) -> dict[str, Any]:
    """Persist verdict N+1 through the gateway history and update the snapshot atomically."""
    eng = get_engine()
    result = {
        **verdict,
        "title": snap["title"],
        "idea_text": snap["idea_text"],
        "evidence": snap["evidence"],
        "estimated_hours": snap["estimated_hours"],
        "risk_blocker": snap.get("risk_blocker"),
        "duplicate_product": snap.get("duplicate_product"),
    }
    stored = await call_service(
        "POST",
        f"{settings.gateway_url}/internal/persist",
        {
            "user_id": user_id,
            "title": snap["title"],
            "idea_text": snap["idea_text"],
            "source": snap.get("source", "own"),
            "result": result,
            "change": change,
            "cache": False,
        },
        timeout=10.0,
    )
    verdict = {**verdict, "version": stored["version"]}
    snap["verdict"] = verdict
    eng.store.save_snapshot(user_id, idea_id, snap)
    return verdict


@router.post("/ideas/{idea_id}/challenge")
async def challenge_idea(idea_id: str, payload: ChallengePayload) -> dict[str, Any]:
    """Critic re-checks a claim against the evidence its dimension cites: defended or removed.

    A removed claim counts as an accepted objection on that dimension (M11: -0.5 score, -0.1 confidence,
    capped at -1.0 per dimension in total) and creates a new, persisted version.
    """
    snap = load_snapshot(payload.user_id, idea_id)
    verdict = snap["verdict"]
    score = next((s for s in snap["scores"] if s["dimension"] == payload.dimension), None)
    if score is None:
        raise HTTPException(status_code=422, detail=f"No {payload.dimension} score on this idea")

    checked = await call_service(
        "POST",
        f"{settings.agents_url}/check",
        {
            "claims": [
                {
                    "claim_id": "challenge_1",
                    "text": payload.claim_text,
                    "evidence_ids": score.get("evidence_ids", []),
                    "dimension": payload.dimension,
                }
            ],
            "evidence": snap["evidence"],
        },
    )
    result = checked["results"][0]
    reason = str(result["reason"])
    if "injection guardrail" in reason:
        raise HTTPException(status_code=400, detail=reason)

    supported = bool(result["supported"])
    if supported:
        return {
            "outcome": "defended",
            "supported": True,
            "reason": reason,
            "verified_evidence_ids": result["verified_evidence_ids"],
            "verdict": verdict,
        }

    objections = [*snap.get("objections", []), payload.dimension]
    new_verdict = await call_service(
        "POST",
        f"{settings.verdict_url}/verdict",
        verdict_payload(snap, idea_id, snap["scores"], accepted_objections=objections),
        timeout=15.0,
    )
    snap["objections"] = objections
    new_verdict = await save_new_version(
        payload.user_id, idea_id, snap, new_verdict, f"Challenge removed claim on {payload.dimension}"
    )
    return {
        "outcome": "removed",
        "supported": False,
        "reason": reason,
        "verified_evidence_ids": [],
        "verdict": new_verdict,
    }


@router.post("/ideas/{idea_id}/whatif")
async def apply_whatif(idea_id: str, payload: WhatIfPayload) -> dict[str, Any]:
    snap = load_snapshot(payload.user_id, idea_id)
    scores = []
    for s in snap["scores"]:
        sc = dict(s)
        if sc["dimension"] == payload.dimension:
            sc["score"] = max(0.0, min(5.0, round(sc["score"] + payload.delta, 2)))
        scores.append(sc)
    new_verdict = await call_service(
        "POST",
        f"{settings.verdict_url}/verdict",
        verdict_payload(snap, idea_id, scores, accepted_objections=snap.get("objections", [])),
        timeout=15.0,
    )
    snap["scores"] = scores
    new_verdict = await save_new_version(
        payload.user_id, idea_id, snap, new_verdict, f"What-if: {payload.change}"
    )
    return {"verdict": new_verdict}
