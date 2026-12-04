"""Health, readiness, Prometheus /metrics, and M1 Gateway system observability proxy routes."""

from __future__ import annotations

import os
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..cache import cache
from ..config import settings
from ..db import get_db

router = APIRouter(tags=["ops"])

SERVICE_ENDPOINTS: dict[str, str] = {
    "orchestrator": os.getenv("ORCHESTRATOR_URL", "http://localhost:8001"),
    "tool-layer": os.getenv("TOOL_LAYER_URL", "http://localhost:8002"),
    "kb": os.getenv("KB_URL", "http://localhost:8003"),
    "agents": os.getenv("AGENTS_URL", "http://localhost:8004"),
    "scorer": os.getenv("SCORER_URL", "http://localhost:8005"),
    "verdict": os.getenv("VERDICT_URL", "http://localhost:8006"),
    "agentops": os.getenv("AGENTOPS_URL", "http://localhost:8007"),
    "scouts": os.getenv("SCOUTS_URL", "http://localhost:8008"),
}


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
    body = (
        "# HELP ideon_cache_hits_total Total Redis/memory cache hits\n"
        "# TYPE ideon_cache_hits_total counter\n"
        f"ideon_cache_hits_total {cache.hits}\n"
        "# HELP ideon_cache_misses_total Total Redis/memory cache misses\n"
        "# TYPE ideon_cache_misses_total counter\n"
        f"ideon_cache_misses_total {cache.misses}\n"
    )
    return Response(content=body, media_type="text/plain; version=0.0.4")


@router.get("/system/status")
async def system_status() -> dict[str, Any]:
    """Probe all Ideon microservices and return live status + latency."""
    statuses: list[dict[str, Any]] = [{"name": "gateway", "status": "ok", "latency_ms": 1, "port": 8000}]
    async with httpx.AsyncClient(timeout=2.0) as client:
        for name, base_url in SERVICE_ENDPOINTS.items():
            t0 = time.perf_counter()
            try:
                resp = await client.get(f"{base_url}/health")
                ms = int((time.perf_counter() - t0) * 1000)
                statuses.append(
                    {
                        "name": name,
                        "status": "ok" if resp.status_code == 200 else "degraded",
                        "latency_ms": ms,
                        "url": base_url,
                    }
                )
            except Exception as exc:
                ms = int((time.perf_counter() - t0) * 1000)
                statuses.append(
                    {"name": name, "status": "down", "latency_ms": ms, "error": str(exc), "url": base_url}
                )
    return {"services": statuses, "cache_hits": cache.hits, "cache_misses": cache.misses}


@router.get("/system/kb")
async def system_kb() -> dict[str, Any]:
    kb_url = SERVICE_ENDPOINTS["kb"]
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
async def system_agentops() -> dict[str, Any]:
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
        "agent_avg_latency_ms": {},
    }


@router.post("/system/scout")
async def trigger_system_scout(req: ScoutTriggerRequest) -> dict[str, Any]:
    scouts_url = SERVICE_ENDPOINTS["scouts"]
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{scouts_url}/scout",
            json={"sources": req.sources, "limit": req.limit, "ingest": True},
        )
        resp.raise_for_status()
        return resp.json()  # type: ignore[no-any-return]
