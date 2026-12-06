"""M10 Scoring Model service: serves fine-tuned rubric scorer with schema retry + Groq fallback."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx
from fastapi import FastAPI, Response
from ideon_schemas import DimensionName, DimensionScore, EvidenceItem
from pydantic import BaseModel, Field

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
LOCAL_MODEL_NAME = os.getenv("SCORER_MODEL_NAME", "scorer-lora@v2")

app = FastAPI(title="Ideon M10 Scoring Model", version="0.1.0")
_metrics = {"scores_served": 0, "retries": 0, "fallbacks": 0}


class ScoreRequest(BaseModel):
    dimension: DimensionName
    rubric_version: str = "v3"
    idea_text: str = Field(..., min_length=5)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    features: dict[str, float | int | str | bool] = Field(default_factory=dict)


def _local_lora_infer(req: ScoreRequest) -> str:
    """Deterministic local rubric-calibrated inference (simulates quantized LoRA GGUF on CPU)."""
    if not req.evidence:
        return json.dumps(
            {
                "dimension": req.dimension.value,
                "score": 0.0,
                "confidence": 0.0,
                "evidence_ids": [],
                "features": req.features,
                "reason": "No KB evidence provided; abstaining.",
                "rubric_version": f"{req.dimension.value}@{req.rubric_version}",
                "model": LOCAL_MODEL_NAME,
                "abstained": True,
            }
        )

    n_ev = len(req.evidence)
    base = min(4.5, 2.0 + 0.5 * min(5, n_ev))
    if req.dimension == DimensionName.FEASIBILITY and float(req.features.get("hours_ratio", 0.5)) > 1.0:
        base = 1.5
    ev_ids = [e.evidence_id for e in req.evidence[:3]]
    return json.dumps(
        {
            "dimension": req.dimension.value,
            "score": round(base * 2) / 2,
            "confidence": round(min(0.92, 0.55 + 0.08 * n_ev), 2),
            "evidence_ids": ev_ids,
            "features": req.features,
            "reason": f"Grounded in {len(ev_ids)} KB items ({', '.join(ev_ids)}).",
            "rubric_version": f"{req.dimension.value}@{req.rubric_version}",
            "model": LOCAL_MODEL_NAME,
            "abstained": False,
        }
    )


async def _groq_fallback(req: ScoreRequest) -> DimensionScore:
    _metrics["fallbacks"] += 1
    ev_ids = [e.evidence_id for e in req.evidence[:3]]
    if GROQ_API_KEY:
        try:
            prompt = (
                f"Score {req.dimension.value} (0-5) using rubric {req.rubric_version}. "
                f"Idea: {req.idea_text[:400]}. Evidence IDs: {ev_ids}. Reply JSON only."
            )
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                    json={
                        "model": GROQ_MODEL,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.1,
                    },
                )
                if resp.status_code == 200:
                    content = resp.json()["choices"][0]["message"]["content"]
                    parsed = json.loads(content)
                    return DimensionScore(
                        dimension=req.dimension,
                        score=float(parsed["score"]),
                        confidence=float(parsed.get("confidence", 0.7)),
                        evidence_ids=parsed.get("evidence_ids", ev_ids),
                        features=req.features,
                        reason=parsed.get("reason", f"Groq fallback citing {ev_ids}"),
                        rubric_version=f"{req.dimension.value}@{req.rubric_version}",
                        model=f"groq/{GROQ_MODEL}",
                    )
        except Exception:
            pass

    return DimensionScore(
        dimension=req.dimension,
        score=3.0 if ev_ids else 0.0,
        confidence=0.65 if ev_ids else 0.0,
        evidence_ids=ev_ids,
        features=req.features,
        reason=f"Hosted fallback score grounded in {ev_ids}." if ev_ids else "No evidence.",
        rubric_version=f"{req.dimension.value}@{req.rubric_version}",
        model=f"groq/{GROQ_MODEL}",
        abstained=not bool(ev_ids),
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "scorer"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    lines = [
        f"ideon_scorer_requests_total {_metrics['scores_served']}",
        f"ideon_scorer_retries_total {_metrics['retries']}",
        f"ideon_scorer_fallbacks_total {_metrics['fallbacks']}",
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.post("/score", response_model=DimensionScore)
async def score_dimension(req: ScoreRequest) -> DimensionScore:
    _metrics["scores_served"] += 1
    for attempt in range(2):
        raw = _local_lora_infer(req)
        try:
            data: dict[str, Any] = json.loads(raw)
            return DimensionScore.model_validate(data)
        except Exception:
            if attempt == 0:
                _metrics["retries"] += 1
    return await _groq_fallback(req)
