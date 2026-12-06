"""Health, readiness, Prometheus /metrics, and M1 Gateway system observability proxy routes."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import metrics as metrics_module
from ..cache import cache
from ..config import settings
from ..db import get_db
from ..repositories.run_repo import RunRepository
from ..services.auth_service import get_current_user_id

router = APIRouter(tags=["ops"])


class ScoutTriggerRequest(BaseModel):
    sources: list[str] = ["hackernews", "github"]
    limit: int = 10


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "gateway"}


@router.get("/ready")
def ready(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ready"}


@router.get("/metrics")
def metrics() -> Response:
    body = metrics_module.render(
        {"ideon_cache_hits_total": cache.hits, "ideon_cache_misses_total": cache.misses}
    )
    return Response(content=body, media_type="text/plain; version=0.0.4")


async def _probe(client: httpx.AsyncClient, name: str, base_url: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        resp = await client.get(f"{base_url}/health")
    except Exception as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return {"name": name, "status": "down", "latency_ms": ms, "error": str(exc)[:200], "url": base_url}
    ms = int((time.perf_counter() - t0) * 1000)
    status = "ok" if resp.status_code == 200 else "degraded"
    return {"name": name, "status": status, "latency_ms": ms, "url": base_url}


@router.get("/system/status")
async def system_status() -> dict[str, Any]:
    """Probe all Ideon microservices concurrently and return live status + latency."""
    async with httpx.AsyncClient(timeout=2.0) as client:
        probes = await asyncio.gather(
            *(_probe(client, name, url) for name, url in settings.service_endpoints().items())
        )
    services: list[dict[str, Any]] = [{"name": "gateway", "status": "ok", "latency_ms": 1}, *probes]
    return {"services": services, "cache_hits": cache.hits, "cache_misses": cache.misses}


@router.get("/system/kb")
async def system_kb(_: str = Depends(get_current_user_id)) -> dict[str, Any]:
    kb_url = settings.kb_url
    async with httpx.AsyncClient(timeout=5.0) as client:
        stats: dict[str, Any] = {}
        niches: list[dict[str, Any]] = []
        try:
            r1 = await client.get(f"{kb_url}/stats")
            if r1.status_code == 200:
                stats = r1.json()
            r2 = await client.get(f"{kb_url}/niches")
            if r2.status_code == 200:
                niches = r2.json()
        except Exception:
            pass
    return {"stats": stats, "niches": niches}


@router.get("/system/agentops")
async def system_agentops(_: str = Depends(get_current_user_id)) -> dict[str, Any]:
    ops_url = settings.agentops_url
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            resp = await client.get(f"{ops_url}/dashboard")
            if resp.status_code == 200:
                return resp.json()  # type: ignore[no-any-return]
        except Exception:
            pass
    return {
        "total_runs": 0,
        "total_steps": 0,
        "cost_per_verdict_usd": 0.0,
        "avg_latency_ms": 0.0,
        "cache_hit_rate": 0.0,
        "errors": 0,
        "fallbacks": 0,
        "approvals": 0,
        "blocked_injections": 0,
        "agent_avg_latency_ms": {},
        "latest_drift": None,
        "available": False,
    }


@router.post("/system/scout")
async def trigger_system_scout(
    req: ScoutTriggerRequest, _: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    scouts_url = settings.scouts_url
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{scouts_url}/scout",
            json={"sources": req.sources, "limit": req.limit, "ingest": True},
        )
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"Scouts error: {resp.text[:200]}")
        return resp.json()  # type: ignore[no-any-return]


@router.get("/system/runs/{run_id}/trace")
async def system_run_trace(
    run_id: str, user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> list[dict[str, Any]]:
    """Step-by-step trace (tokens, latency, cost, errors) of one of the caller's runs."""
    if RunRepository(db).owner_of(run_id) != user_id:
        raise HTTPException(status_code=404, detail="Run not found")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.agentops_url}/runs/{run_id}/trace")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"AgentOps unavailable: {exc}") from exc
    if resp.status_code == 404:
        raise HTTPException(status_code=404, detail="Trace not found")
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail="AgentOps error")
    return resp.json()  # type: ignore[no-any-return]


@router.get("/system/prompts")
async def system_prompts(_: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Versions of every prompt and rubric the verdicts are produced with."""
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.agentops_url}/registry")
        resp.raise_for_status()
        data = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"AgentOps registry unavailable: {exc}") from exc

    def slim(items: list[dict[str, Any]]) -> list[dict[str, str]]:
        return [{"name": i["name"], "version": str(i["version"]), "sha": i["sha"]} for i in items]

    return {"prompts": slim(data["prompts"]), "rubrics": slim(data["rubrics"])}
