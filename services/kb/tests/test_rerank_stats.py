"""C16: reranking after RRF and enriched /stats."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from ideon_schemas import IdeaCard

from services.kb.src.embeddings import HashedEmbedder
from services.kb.src.main import app, set_store
from services.kb.src.rerank import Candidate, LexicalReranker, build_reranker
from services.kb.src.store import KnowledgeBaseStore


def test_lexical_rerank_prefers_phrase_and_coverage() -> None:
    cands = [
        Candidate("unrelated text about kubernetes pods", "Pods", 0.03),
        Candidate("a postgres query plan analyzer with index advice", "PgExplain", 0.025),
    ]
    scores = LexicalReranker().score("postgres query plan analyzer", cands)
    assert scores[1] > scores[0]


def test_build_reranker_modes() -> None:
    assert build_reranker("off") is None
    assert isinstance(build_reranker("lexical"), LexicalReranker)


def _card(i: int, fetched: str, source: str = "github") -> IdeaCard:
    return IdeaCard(
        id=f"card_s{i}",
        name=f"Thing {i}",
        summary=f"Does thing {i}",
        source=source,
        url=f"https://example.com/s/{i}",
        fetched_at=fetched,
        niche_tags=["x"],
        text="body text " * 5,
    )


def test_stats_freshness_sources_and_last_ingest(tmp_path: Path) -> None:
    store = KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder())
    today = datetime.now(UTC).date()
    old = (today - timedelta(days=90)).isoformat()
    store.ingest_cards(
        [_card(1, today.isoformat()), _card(2, old), _card(3, today.isoformat(), "hackernews")]
    )
    st = store.stats()
    assert st["freshness_ratio"] == round(2 / 3, 4)
    assert st["by_source"] == {"github": 2, "hackernews": 1}
    assert st["niches_covered"] == 1
    assert st["last_ingest_at"] is not None
    assert st["reranker"] == "lexical-fusion"
    assert KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder()).stats()["last_ingest_at"]


def test_stats_endpoint_empty_store() -> None:
    set_store(KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder()))
    body = TestClient(app).get("/stats").json()
    assert body["total_cards"] == 0 and body["freshness_ratio"] == 0.0
    assert body["last_ingest_at"] is None and body["niches_covered"] == 0


def test_per_card_diversity_cap() -> None:
    store = KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder())
    long_text = " ".join(f"alpha beta gamma sentence number {i} about widgets" for i in range(60))
    store.ingest_cards(
        [
            IdeaCard(
                id="card_big",
                name="Big",
                summary="widgets",
                source="github",
                url="https://example.com/big",
                text=long_text,
            )
        ]
    )
    hits = store.search("alpha beta gamma widgets", top_k=10)
    assert len(hits) == 2 and {h.card_id for h in hits} == {"card_big"}
