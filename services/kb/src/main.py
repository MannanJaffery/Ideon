"""FastAPI service for M6 Knowledge Base, M6i Ingestion, and M7 Niche Analyst."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import FastAPI, HTTPException
from ideon_schemas import EvidenceItem, IdeaCard
from pydantic import BaseModel, Field

from .analyst import analyze_niches
from .store import KnowledgeBaseStore

app = FastAPI(title="Ideon M6 Knowledge Base & M7 Analyst", version="0.2.0")

_store: KnowledgeBaseStore | None = None


def get_store() -> KnowledgeBaseStore:
    """Lazily create the process-wide store (DB + vector index are opened on first use)."""
    global _store
    if _store is None:
        _store = KnowledgeBaseStore()
    return _store


def set_store(store: KnowledgeBaseStore | None) -> None:
    global _store
    _store = store


class IngestRequest(BaseModel):
    cards: list[IdeaCard]
    run_id: str | None = None


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(default=8, ge=1, le=50)
    source: str | None = None
    niche: str | None = None
    date_from: str | None = None


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "kb"}


@app.get("/ready")
def ready() -> dict[str, str]:
    try:
        get_store().ping()
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"database unavailable: {exc}") from exc
    return {"status": "ready"}


@app.post("/ingest")
def ingest(req: IngestRequest) -> dict[str, int]:
    run_id = req.run_id or f"ing_{uuid.uuid4().hex[:8]}"
    return get_store().ingest_cards(req.cards, run_id=run_id)


@app.post("/search", response_model=list[EvidenceItem])
def search(req: SearchRequest) -> list[EvidenceItem]:
    return get_store().search(
        query=req.query,
        top_k=req.top_k,
        source=req.source,
        niche=req.niche,
        date_from=req.date_from,
    )


@app.get("/niches")
def get_niches(refresh: bool = False) -> list[dict[str, Any]]:
    return analyze_niches(get_store(), refresh=refresh)


@app.get("/stats")
def get_stats() -> dict[str, Any]:
    return get_store().stats()
