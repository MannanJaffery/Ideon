"""Health, readiness, and Prometheus-style /metrics routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..cache import cache
from ..db import get_db

router = APIRouter(tags=["ops"])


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
