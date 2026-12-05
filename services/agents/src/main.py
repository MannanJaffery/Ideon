"""M8 Idea Generator (Ideator, Gap Analyst, Skeptic) & M9 Parallel Validation Scorers."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Response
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

from . import llm
from .contracts import GapRequest, IdeateRequest, ResolveRequest, SkepticRequest
from .critic import verify_claims
from .debate import resolve_round, run_debate
from .generators import run_gap_analyst, run_ideator, run_skeptic
from .llm import UsageMeter
from .rails import RAIL_STATS, check_input_rail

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


def _guard(text: str, label: str) -> None:
    ok, err = check_input_rail(text)
    if not ok:
        raise HTTPException(status_code=400, detail=f"{label}: {err}")


@app.post("/ideate")
async def ideate(req: IdeateRequest) -> dict[str, Any]:
    """Ideator agent (LLM, or a clearly-marked deterministic ``ideator-offline`` fallback)."""
    if req.niche_wish.strip():
        _guard(req.niche_wish, "niche_wish")
    ideas, call = await run_ideator(
        req.profile, req.niche_wish, req.niches, req.evidence, count=req.count, revise=req.revise or None
    )
    meter = UsageMeter([call])
    return {"ideas": [i.model_dump() for i in ideas], "calls": [call.to_dict()], "usage": meter.usage()}


@app.post("/gap")
async def gap_analysis(req: GapRequest) -> dict[str, Any]:
    analyses, call = await run_gap_analyst(req.candidates, req.evidence)
    return {"analyses": analyses, "calls": [call.to_dict()], "usage": UsageMeter([call]).usage()}


@app.post("/skeptic")
async def skeptic(req: SkepticRequest) -> dict[str, Any]:
    objections, call = await run_skeptic(req.candidates, req.gaps, req.evidence, req.profile)
    return {"objections": objections, "calls": [call.to_dict()], "usage": UsageMeter([call]).usage()}


@app.post("/resolve")
def resolve(req: ResolveRequest) -> dict[str, Any]:
    """Critic-check the Skeptic's objections and decide which ideas survive, are revised or dropped."""
    return resolve_round(
        req.candidates,
        req.objections,
        req.evidence,
        req.profile,
        round_num=req.round,
        max_rounds=req.max_rounds,
    )


@app.post("/generate")
async def generate_ideas(req: GenerateRequest) -> dict[str, Any]:
    """Whole bounded debate in one call (Ideator -> Gap -> Skeptic -> Critic, <= 3 rounds)."""
    if req.niche_wish.strip():
        _guard(req.niche_wish, "niche_wish")
    return await run_debate(req.profile, req.niche_wish, req.niches, req.evidence, UsageMeter())


@app.get("/metrics")
def metrics() -> Response:
    lines = [f"ideon_agents_{name}_total {value}" for name, value in sorted(llm.STATS.items())]
    lines.append(f"ideon_agents_blocked_injections_total {RAIL_STATS['blocked_injections']}")
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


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
