"""M8 Idea Generator (Ideator, Gap Analyst, Skeptic) & M9 Parallel Validation Scorers."""

from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from ideon_schemas import (
    ClaimCheckItem,
    ClaimCheckRequest,
    ClaimCheckResponse,
    DimensionName,
    EvidenceItem,
    StudentProfile,
)
from pydantic import BaseModel, Field

from . import llm
from .contracts import GapRequest, IdeateRequest, ResolveRequest, SkepticRequest
from .critic import verify_claims_async
from .debate import resolve_round, run_debate
from .estimator import run_estimator
from .generators import run_gap_analyst, run_ideator, run_skeptic
from .llm import UsageMeter
from .rails import RAIL_STATS, check_input_rail, run_rail, sanitize_untrusted
from .risk import scan_async
from .scoring import score_all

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
    estimated_hours: float = Field(default=80.0, gt=0, le=10000)
    niches: list[dict[str, Any]] | None = None
    dimensions: list[DimensionName] | None = None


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
async def post_check(req: CheckWithPoolRequest) -> ClaimCheckResponse:
    """M12 quote-level claim verification against the cited evidence (optional LLM judge)."""
    return await verify_claims_async(ClaimCheckRequest(claims=req.claims), req.evidence)


class RailRequest(BaseModel):
    texts: dict[str, str] = Field(default_factory=dict)
    lists: dict[str, list[str]] = Field(default_factory=dict)


@app.post("/rail")
def post_rail(req: RailRequest) -> dict[str, Any]:
    """Input guardrail for user-authored text and profile lists (blocks injections, strips controls)."""
    return run_rail(req.texts, req.lists)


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


class EstimateRequest(BaseModel):
    idea_text: str = Field(..., min_length=5, max_length=8000)
    profile: StudentProfile
    scope_factor: float = Field(default=1.0, gt=0, le=2.0)


@app.post("/estimate")
async def estimate_hours(req: EstimateRequest) -> dict[str, Any]:
    """Build-hours estimate: LLM with rubric + sanity bounds, or the marked heuristic fallback."""
    _guard(req.idea_text, "idea_text")
    estimate, call = await run_estimator(req.idea_text, req.profile, req.scope_factor)
    return {"estimate": estimate, "calls": [call.to_dict()], "usage": UsageMeter([call]).usage()}


class RiskRequest(BaseModel):
    idea_text: str = Field(..., min_length=5, max_length=8000)
    evidence: list[EvidenceItem] = Field(default_factory=list)


@app.post("/risk")
async def risk_scan(req: RiskRequest) -> dict[str, Any]:
    """Risk blocker and duplicate-product detection from retrieved evidence (feeds the M11 gates)."""
    _guard(req.idea_text, "idea_text")
    evidence = [e.model_copy(update={"quote": sanitize_untrusted(e.quote)[0]}) for e in req.evidence]
    return await scan_async(req.idea_text, evidence)


@app.post("/score-all")
async def score_all_dimensions(req: ScoreAllRequest) -> dict[str, Any]:
    """M9: five scorer groups in parallel with features computed from evidence, niches and the profile."""
    _guard(req.idea_text, "idea_text")
    evidence = [e.model_copy(update={"quote": sanitize_untrusted(e.quote)[0]}) for e in req.evidence]
    return await score_all(
        req.idea_text, req.profile, evidence, req.estimated_hours, req.niches, req.dimensions
    )
