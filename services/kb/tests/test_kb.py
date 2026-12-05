"""Tests for M6 KB ingestion deduplication, hybrid search, and M7 niche analysis."""

from __future__ import annotations

from fastapi.testclient import TestClient
from ideon_schemas import IdeaCard

from services.kb.src.analyst import analyze_niches
from services.kb.src.embeddings import HashedEmbedder
from services.kb.src.main import app
from services.kb.src.store import KnowledgeBaseStore


def _store() -> KnowledgeBaseStore:
    return KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder())


def test_ingest_dedupe_and_search() -> None:
    store = _store()
    c1 = IdeaCard(
        id="card_001",
        name="KubeGuard",
        summary="Kubernetes NetworkPolicy visualizer and auditor",
        problem="Hard to debug default-deny egress policies in Kubernetes",
        niche_tags=["kubernetes", "security"],
        source="github",
        url="https://github.com/example/kubeguard",
        published_at="2026-02-01",
        text="Visualizes Kubernetes NetworkPolicy egress and ingress rules.",
    )
    c1_dup = c1.model_copy(update={"id": "card_002"})
    res1 = store.ingest_cards([c1, c1_dup])
    assert res1["added"] == 1
    assert res1["dropped"] == 1

    hits = store.search("Kubernetes NetworkPolicy", top_k=3)
    assert len(hits) == 1
    assert hits[0].card_id == "card_001"
    assert hits[0].evidence_id.startswith("card_001#c")


def test_niche_trend_analyst() -> None:
    store = _store()
    cards = [
        IdeaCard(
            id=f"card_n{i}",
            name=f"Tool {i}",
            summary="Devtools helper",
            problem="Slow CI builds",
            niche_tags=["devtools"],
            source="hackernews",
            url=f"https://news.ycombinator.com/item?id={i}",
            published_at=f"2026-0{1 + (i % 3)}-10",
            text="CI pipeline optimization tool.",
        )
        for i in range(1, 5)
    ]
    store.ingest_cards(cards)
    niches = analyze_niches(store)
    assert len(niches) == 1
    assert niches[0]["name"] == "devtools"
    assert niches[0]["size"] == 4


def test_kb_fastapi_endpoints() -> None:
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
