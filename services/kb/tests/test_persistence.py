"""C15: persistence across restarts, idempotent ingest, vector backends, filters."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient
from ideon_schemas import IdeaCard
from sqlalchemy import inspect

from services.kb.src.db import normalize_url
from services.kb.src.embeddings import HashedEmbedder
from services.kb.src.index import LocalNumpyIndex, QdrantIndex
from services.kb.src.main import app, set_store
from services.kb.src.store import KnowledgeBaseStore


def _card(i: int, **kw: object) -> IdeaCard:
    base: dict[str, object] = {
        "id": f"card_p{i}",
        "name": f"Tool {i}",
        "summary": f"Summary of tool {i} about topic{i % 3}",
        "problem": f"People struggle with topic{i % 3} workflows",
        "niche_tags": ["alpha" if i % 2 else "beta"],
        "source": "github" if i % 2 else "hackernews",
        "url": f"https://example.com/item/{i}",
        "published_at": f"2026-0{1 + i % 5}-15",
        "text": f"Long description {i}. " + "words " * 80,
    }
    base.update(kw)
    return IdeaCard(**base)  # type: ignore[arg-type]


def test_normalize_url() -> None:
    raw = "HTTPS://www.Example.com/a/b/?utm_source=x&id=3#frag"
    assert normalize_url(raw) == "https://example.com/a/b?id=3"
    assert normalize_url("https://example.com/a/") == normalize_url("https://www.example.com/a")


def test_data_survives_restart_and_ingest_is_idempotent(tmp_path: Path) -> None:
    emb = HashedEmbedder()
    s1 = KnowledgeBaseStore(data_dir=tmp_path, embedder=emb)
    cards = [_card(i) for i in range(12)]
    res = s1.ingest_cards(cards, run_id="r1")
    assert res["added"] == 12 and res["dropped"] == 0
    hits1 = s1.search("topic1 workflows", top_k=5)
    assert hits1

    s2 = KnowledgeBaseStore(data_dir=tmp_path, embedder=emb)  # simulated restart
    assert s2.stats()["total_cards"] == 12
    assert s2.stats()["total_chunks"] == s1.stats()["total_chunks"]
    assert [h.evidence_id for h in s2.search("topic1 workflows", top_k=5)] == [h.evidence_id for h in hits1]
    again = s2.ingest_cards(cards, run_id="r2")
    assert again["added"] == 0 and again["dropped"] == 12
    assert s2.stats()["total_cards"] == 12
    assert (tmp_path / "vectors.npz").exists()


def test_url_dedupe_records_alias_source(tmp_path: Path) -> None:
    store = KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder())
    store.ingest_cards([_card(1)])
    alias = _card(99, url="https://www.example.com/item/1/?utm_campaign=z", source="producthunt")
    res = store.ingest_cards([alias])
    assert res["added"] == 0 and res["dropped"] == 1
    tables = set(inspect(store.engine).get_table_names())
    assert {"cards", "card_sources", "niches", "niche_stats", "ingestion_runs"} <= tables
    restarted = KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder())
    assert ("card_p1", "producthunt", normalize_url(alias.url)) in restarted._source_keys


def test_chunk_ids_preserved_and_filters(tmp_path: Path) -> None:
    store = KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder())
    store.ingest_cards([_card(i) for i in range(10)])
    hits = store.search("description words", top_k=20)
    assert all("#c" in h.evidence_id and h.evidence_id.split("#")[0] == h.card_id for h in hits)
    assert any(h.evidence_id.endswith("#c1") for h in hits)
    only_gh = store.search("topic1", top_k=20, source="github")
    assert only_gh and {h.source for h in only_gh} == {"github"}
    only_alpha = store.search("topic1", top_k=20, niche="alpha")
    assert only_alpha and all(int(h.card_id.removeprefix("card_p")) % 2 == 1 for h in only_alpha)
    recent = store.search("topic1", top_k=20, date_from="2026-04-01")
    assert recent and all(store.cards[h.card_id].published_at >= "2026-04-01" for h in recent)


def test_embedder_change_rebuilds_index(tmp_path: Path) -> None:
    s1 = KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder(64))
    s1.ingest_cards([_card(i) for i in range(5)])
    s2 = KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder(128))
    assert s2.search("topic1", top_k=3)
    assert s2.index.embedder_name() == "hashed-bow-128"


def test_qdrant_backend_in_memory_client() -> None:
    from qdrant_client import QdrantClient

    idx = QdrantIndex(client=QdrantClient(":memory:"))
    store = KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder(), index=idx)
    store.ingest_cards([_card(i) for i in range(8)])
    assert store.stats()["vector_backend"] == "qdrant"
    hits = store.search("topic2 workflows", top_k=4, source="github")
    assert hits and {h.source for h in hits} == {"github"}
    assert idx.ids() == {c.evidence_id for c in store.chunks}


def test_local_index_roundtrip(tmp_path: Path) -> None:
    idx = LocalNumpyIndex(tmp_path)
    idx.reset("x", 3)
    idx.upsert(["a#c0", "b#c0"], np.eye(3, dtype=np.float32)[:2], [{"source": "s"}, {"source": "t"}])
    idx.flush()
    idx2 = LocalNumpyIndex(tmp_path)
    top = idx2.search(np.array([0, 1, 0], dtype=np.float32), 1)
    assert top[0][0] == "b#c0"
    assert idx2.search(np.array([0, 1, 0], dtype=np.float32), 5, source="s")[0][0] == "a#c0"


def test_ready_checks_db(tmp_path: Path) -> None:
    store = KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder())
    set_store(store)
    client = TestClient(app)
    assert client.get("/ready").status_code == 200

    class Broken:
        def ping(self) -> bool:
            raise RuntimeError("db down")

    set_store(Broken())  # type: ignore[arg-type]
    assert client.get("/ready").status_code == 503


def test_http_ingest_search_roundtrip(tmp_path: Path) -> None:
    set_store(KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder()))
    client = TestClient(app)
    payload = {"cards": [_card(i).model_dump(mode="json") for i in range(3)], "run_id": "http1"}
    r = client.post("/ingest", json=payload)
    assert r.status_code == 200 and r.json()["added"] == 3
    r2 = client.post("/search", json={"query": "topic1 workflows", "top_k": 3})
    assert r2.status_code == 200 and r2.json()
