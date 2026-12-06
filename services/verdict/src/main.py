"""FastAPI service for M11 Verdict Engine."""

from __future__ import annotations

from fastapi import FastAPI
from ideon_schemas import DimensionScore, StudentProfile, VerdictResult, WhatIfProposal
from pydantic import BaseModel

from .config import VerdictConfig, load_config
from .engine import VerdictInput, compute_what_would_make_go, evaluate_verdict

app = FastAPI(title="Ideon M11 Verdict Engine", version="0.1.0")
_cfg: VerdictConfig = load_config()


class VerdictRequest(BaseModel):
    idea_id: str
    run_id: str
    version: int = 1
    profile: StudentProfile
    scores: list[DimensionScore]
    n_sources: int
    n_platforms: int
    estimated_hours: float
    risk_blocker: str | None = None
    duplicate_product: str | None = None
    accepted_objections: list[str] = []


class WhatIfRequest(VerdictRequest):
    pass


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "verdict", "version": _cfg.engine_version}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


@app.post("/verdict", response_model=VerdictResult)
def post_verdict(req: VerdictRequest) -> VerdictResult:
    inp = VerdictInput(
        idea_id=req.idea_id,
        run_id=req.run_id,
        version=req.version,
        profile=req.profile,
        scores=req.scores,
        n_sources=req.n_sources,
        n_platforms=req.n_platforms,
        estimated_hours=req.estimated_hours,
        risk_blocker=req.risk_blocker,
        duplicate_product=req.duplicate_product,
        accepted_objections=req.accepted_objections,
    )
    return evaluate_verdict(inp, _cfg)


@app.post("/whatif", response_model=list[WhatIfProposal])
def post_whatif(req: WhatIfRequest) -> list[WhatIfProposal]:
    result = post_verdict(req)
    if result.what_would_make_go:
        return result.what_would_make_go
    score_map = {s.dimension.value: s.score for s in result.scores}
    return compute_what_would_make_go(
        result.verdict,
        result.stability,
        result.scores,
        score_map,
        result.weights,
        _cfg,
    )
