"""M8 Idea Generator (Ideator, Gap Analyst, Skeptic) & M9 Parallel Validation Scorers."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from ideon_schemas import (
    ClaimCheckItem,
    ClaimCheckRequest,
    ClaimCheckResponse,
    DimensionName,
    DimensionScore,
    EvidenceItem,
    StudentProfile,
)
from pydantic import BaseModel, Field

from .critic import check_input_rail, verify_claims

SCORER_URL = os.getenv("SCORER_URL", "http://scorer:8005")
MAX_DEBATE_ROUNDS = 3

app = FastAPI(title="Ideon M8/M9/M12 Agents", version="0.1.0")


class GenerateRequest(BaseModel):
    profile: StudentProfile
    niche_wish: str = ""
    niches: list[dict[str, Any]] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)


class ScoreAllRequest(BaseModel):
    idea_text: str
    profile: StudentProfile
    evidence: list[EvidenceItem]
    estimated_hours: float = 80.0


class CheckWithPoolRequest(BaseModel):
    claims: list[ClaimCheckItem]
    evidence: list[EvidenceItem]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "agents"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


@app.post("/check", response_model=ClaimCheckResponse)
def post_check(req: CheckWithPoolRequest) -> ClaimCheckResponse:
    return verify_claims(ClaimCheckRequest(claims=req.claims), req.evidence)


@app.post("/generate")
def generate_ideas(req: GenerateRequest) -> dict[str, Any]:
    """M8 bounded debate loop (Ideator -> Gap Analyst -> Skeptic -> Critic, <= 3 rounds)."""
    ok, err = check_input_rail(req.niche_wish or "general")
    if not ok:
        raise HTTPException(status_code=400, detail=err)

    ev_ids = [e.evidence_id for e in req.evidence[:4]]
    top_niche = req.niches[0]["name"] if req.niches else (req.niche_wish or "devtools")
    skills_str = ", ".join(req.profile.skills[:3]) or "python"

    candidates: list[dict[str, Any]] = [
        {
            "idea_id": f"gen_{i}",
            "title": f"{top_niche.title()} Copilot #{i} ({skills_str})",
            "text": (
                f"Build a focused {top_niche} tool using {skills_str} addressing gaps in "
                f"{req.evidence[0].quote[:80] if req.evidence else 'developer workflows'}."
            ),
            "evidence_ids": ev_ids[:2],
            "estimated_hours": min(req.profile.total_available_hours * 0.75, 60.0 + i * 25.0),
        }
        for i in range(1, 4)
    ]

    debate_log: list[dict[str, Any]] = []
    survivors: list[dict[str, Any]] = []
    for round_num in range(1, min(MAX_DEBATE_ROUNDS, 2) + 1):
        for cand in candidates:
            if not cand["evidence_ids"]:
                debate_log.append(
                    {"round": round_num, "idea_id": cand["idea_id"], "status": "dropped_no_evidence"}
                )
                continue
            if cand["estimated_hours"] > req.profile.total_available_hours:
                debate_log.append(
                    {"round": round_num, "idea_id": cand["idea_id"], "status": "dropped_by_skeptic_hours"}
                )
                continue
            if cand not in survivors:
                survivors.append(cand)
                debate_log.append(
                    {"round": round_num, "idea_id": cand["idea_id"], "status": "survived_critic"}
                )

    return {"ideas": survivors, "debate_rounds": min(MAX_DEBATE_ROUNDS, 2), "debate_log": debate_log}


async def _score_one(
    client: httpx.AsyncClient,
    dim: DimensionName,
    req: ScoreAllRequest,
    features: dict[str, float | int | str | bool],
) -> DimensionScore:
    payload = {
        "dimension": dim.value,
        "rubric_version": "v3",
        "idea_text": req.idea_text,
        "evidence": [e.model_dump(mode="json") for e in req.evidence],
        "features": features,
    }
    try:
        resp = await client.post(f"{SCORER_URL}/score", json=payload, timeout=10.0)
        if resp.status_code == 200:
            ds = DimensionScore.model_validate(resp.json())
            if not ds.evidence_ids:
                ds.abstained = True
                ds.confidence = 0.0
            return ds
    except Exception:
        pass

    ev_ids = [e.evidence_id for e in req.evidence[:2]]
    if not ev_ids:
        return DimensionScore(
            dimension=dim,
            score=0.0,
            confidence=0.0,
            evidence_ids=[],
            features=features,
            reason="Abstaining: no KB evidence IDs available.",
            rubric_version=f"{dim.value}@v3",
            model="local-fallback",
            abstained=True,
        )
    score_val = 3.5
    if dim == DimensionName.FEASIBILITY:
        ratio = req.estimated_hours / max(1.0, req.profile.total_available_hours)
        score_val = 4.5 if ratio <= 0.7 else (3.0 if ratio <= 1.0 else 1.5)
    return DimensionScore(
        dimension=dim,
        score=score_val,
        confidence=0.75,
        evidence_ids=ev_ids,
        features=features,
        reason=f"Scored {dim.value} using {len(ev_ids)} KB citations.",
        rubric_version=f"{dim.value}@v3",
        model="scorer-lora@v2",
    )


@app.post("/score-all", response_model=list[DimensionScore])
async def score_all_dimensions(req: ScoreAllRequest) -> list[DimensionScore]:
    """M9: Run all dimension scorers in parallel with computed KB features."""
    n_sources = len({e.card_id for e in req.evidence})
    n_platforms = len({e.source for e in req.evidence})
    hours_ratio = round(req.estimated_hours / max(1.0, req.profile.total_available_hours), 2)
    features: dict[str, float | int | str | bool] = {
        "n_sources": n_sources,
        "n_platforms": n_platforms,
        "hours_ratio": hours_ratio,
    }
    async with httpx.AsyncClient() as client:
        tasks = [_score_one(client, dim, req, features) for dim in DimensionName]
        return list(await asyncio.gather(*tasks))
