"""M9 Validation Scorers: five groups (Demand & Pain, Competition & Differentiation, Feasibility, Risk,
Learning) scored in parallel through the M10 scoring model, grounded in features computed from evidence."""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx
import yaml
from ideon_schemas import DimensionName, DimensionScore, EvidenceItem, StudentProfile

from .assets import assets_root
from .features import Feature, compute_features

SCORER_URL = os.getenv("SCORER_URL", "http://scorer:8005")
KB_URL = os.getenv("KB_URL", "http://kb:8003")

GROUPS: dict[str, list[DimensionName]] = {
    "demand_pain": [DimensionName.DEMAND_PAIN],
    "competition_differentiation": [DimensionName.COMPETITION, DimensionName.DIFFERENTIATION],
    "feasibility": [DimensionName.FEASIBILITY],
    "risk": [DimensionName.RISK],
    "learning": [DimensionName.LEARNING],
}
SCORER_MODEL_UNAVAILABLE = "scorer-unavailable"


def scorer_client(timeout: float = 15.0) -> httpx.AsyncClient:
    """Single seam for tests (mock transport)."""
    return httpx.AsyncClient(timeout=timeout)


def rubric_version(dimension: DimensionName) -> str:
    """Version string from rubrics/<dimension>.yaml (``version: 3`` -> ``v3``)."""
    path = assets_root() / "rubrics" / f"{dimension.value}.yaml"
    try:
        raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return f"v{raw['version']}"
    except (OSError, KeyError, yaml.YAMLError):
        return "v3"


def abstained_score(
    dim: DimensionName, features: dict[str, Feature], reason: str, model: str = SCORER_MODEL_UNAVAILABLE
) -> DimensionScore:
    return DimensionScore(
        dimension=dim,
        score=0.0,
        confidence=0.0,
        evidence_ids=[],
        features=features,
        reason=f"Abstaining: {reason}",
        rubric_version=f"{dim.value}@{rubric_version(dim)}",
        model=model,
        abstained=True,
    )


async def fetch_niches() -> list[dict[str, Any]]:
    try:
        async with scorer_client(5.0) as client:
            resp = await client.get(f"{KB_URL}/niches")
        if resp.status_code == 200:
            data = resp.json()
            return data if isinstance(data, list) else []
    except (httpx.HTTPError, ValueError):
        pass
    return []


async def score_dimension(
    client: httpx.AsyncClient,
    dim: DimensionName,
    idea_text: str,
    evidence: list[EvidenceItem],
    features: dict[str, Feature],
) -> tuple[DimensionScore, dict[str, Any]]:
    """Call the scorer for one dimension. Never invents a score: failures and uncited scores abstain."""
    t0 = time.perf_counter()
    call: dict[str, Any] = {"agent": f"scorer.{dim.value}", "model": SCORER_MODEL_UNAVAILABLE}
    if not evidence:
        call.update(latency_ms=0, message=f"{dim.value}: abstained (no evidence)")
        return abstained_score(dim, features, "no KB evidence available.", model="no-evidence"), call
    payload = {
        "dimension": dim.value,
        "rubric_version": rubric_version(dim),
        "idea_text": idea_text,
        "evidence": [e.model_dump(mode="json") for e in evidence],
        "features": features,
    }
    pool = {e.evidence_id for e in evidence}
    error = ""
    for attempt in range(2):
        try:
            resp = await client.post(f"{SCORER_URL}/score", json=payload, timeout=15.0)
        except httpx.HTTPError as exc:
            error = f"{type(exc).__name__}: {exc}"
        else:
            if resp.status_code == 200:
                try:
                    score = DimensionScore.model_validate(resp.json())
                except ValueError as exc:
                    error = f"invalid scorer payload: {str(exc)[:120]}"
                    break
                cited = [i for i in score.evidence_ids if i in pool]
                score.evidence_ids = cited
                score.features = {**score.features, **features}
                if not cited:
                    score.abstained = True
                    score.confidence = 0.0
                    score.reason = f"Abstaining: score cited no real evidence ids ({score.reason[:80]})"
                call.update(
                    model=score.model,
                    latency_ms=int((time.perf_counter() - t0) * 1000),
                    message=f"{dim.value}: {'abstained' if score.abstained else f'{score.score:.1f}/5'}",
                )
                return score, call
            error = f"scorer HTTP {resp.status_code}"
            if resp.status_code < 500:
                break
        if attempt == 0:
            await asyncio.sleep(0.2)
    call.update(
        latency_ms=int((time.perf_counter() - t0) * 1000),
        error=error,
        message=f"{dim.value}: scorer failed ({error}); abstained",
    )
    return abstained_score(dim, features, f"scorer unavailable ({error}).", SCORER_MODEL_UNAVAILABLE), call


async def score_group(
    client: httpx.AsyncClient,
    group: str,
    idea_text: str,
    evidence: list[EvidenceItem],
    features: dict[str, Feature],
) -> list[tuple[DimensionScore, dict[str, Any]]]:
    return list(
        await asyncio.gather(
            *(score_dimension(client, d, idea_text, evidence, features) for d in GROUPS[group])
        )
    )


async def score_all(
    idea_text: str,
    profile: StudentProfile,
    evidence: list[EvidenceItem],
    estimated_hours: float,
    niches: list[dict[str, Any]] | None,
    dimensions: list[DimensionName] | None = None,
) -> dict[str, Any]:
    """Run the scorer groups in parallel; returns scores in canonical dimension order.

    ``dimensions`` limits scoring to the groups that contain those dimensions (what-if re-runs only the
    affected scorers); every dimension of a selected group is re-scored.
    """
    if niches is None:
        niches = await fetch_niches()
    features = compute_features(
        idea_text=idea_text,
        profile=profile,
        evidence=evidence,
        estimated_hours=estimated_hours,
        niches=niches,
    )
    wanted = set(dimensions) if dimensions else set(DimensionName)
    selected = [g for g, dims in GROUPS.items() if wanted & set(dims)]
    async with scorer_client() as client:
        grouped = await asyncio.gather(
            *(score_group(client, g, idea_text, evidence, features[g]) for g in selected)
        )
    results = [pair for group in grouped for pair in group]
    by_dim = {score.dimension: score for score, _ in results}
    scores = [by_dim[d] for d in DimensionName if d in by_dim]
    calls = [call for _, call in results]
    return {
        "scores": [s.model_dump(mode="json") for s in scores],
        "features": features,
        "calls": calls,
        "errors": [{"dimension": c["agent"], "error": c["error"]} for c in calls if c.get("error")],
        "usage": {
            "tokens_in": 0,
            "tokens_out": 0,
            "models": {},
            "fallbacks": sum(1 for c in calls if c.get("error")),
        },
    }
