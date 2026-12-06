"""C17: real niche clustering, trends, gaps and persistence."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from ideon_schemas import IdeaCard

from services.kb.src.analyst import analyze_niches, load_niches
from services.kb.src.embeddings import HashedEmbedder
from services.kb.src.main import app, set_store
from services.kb.src.store import KnowledgeBaseStore

TOPICS = {
    "k8s": (
        "kubernetes cluster networkpolicy pods ingress helm deployment",
        "Debugging kubernetes networkpolicy egress is painful and tedious.",
    ),
    "recipes": (
        "recipe cooking kitchen ingredients meal planner grocery pantry",
        "Meal planning is annoying and I wish there was a grocery tool.",
    ),
    "finance": (
        "invoice accounting freelancer tax ledger bookkeeping payments",
        "Freelancers struggle with quarterly tax paperwork, it is a headache.",
    ),
}


def _corpus() -> list[IdeaCard]:
    cards: list[IdeaCard] = []
    growth = [m for m, n in enumerate([1, 1, 2, 2, 3, 4, 5, 6], start=1) for _ in range(n)]
    for key, (words, complaint) in TOPICS.items():
        for i in range(24):
            # the recipes topic grows over time, the others stay flat
            month = 1 + (i % 6) if key != "recipes" else growth[i]
            cards.append(
                IdeaCard(
                    id=f"card_{key}_{i}",
                    name=f"{key} tool {i}",
                    summary=f"{words} helper number {i}",
                    problem=complaint if i % 3 == 0 else "",
                    niche_tags=["showhn", key if i % 2 else "misc"],
                    source="github" if i % 2 else "hackernews",
                    url=f"https://example.com/{key}/{i}",
                    published_at=f"2026-{month:02d}-10",
                    fetched_at="2026-12-01",
                    text=f"{words}. Variant {i}. {complaint if i % 3 == 0 else ''}",
                )
            )
    return cards


def _store(tmp_path: Path | None = None) -> KnowledgeBaseStore:
    if tmp_path is None:
        return KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder())
    return KnowledgeBaseStore(data_dir=tmp_path, embedder=HashedEmbedder())


def test_clusters_separate_topics_and_name_from_terms(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ingest_cards(_corpus())
    niches = analyze_niches(store)
    assert len(niches) >= 3
    assert sum(n["size"] for n in niches) == 72
    # every niche is dominated by a single topic (purity) and every topic is covered
    members: dict[str, list[str]] = {}
    for cid, name in store.card_niche.items():
        members.setdefault(name or "", []).append(cid.split("_")[1])
    for topics in members.values():
        top = max(set(topics), key=topics.count)
        assert topics.count(top) / len(topics) >= 0.9
    assert {max(set(t), key=t.count) for t in members.values()} == set(TOPICS)
    names = {n["name"] for n in niches}
    assert len(names) == len(niches)
    joined = " ".join(names)
    assert any(w in joined for w in ("kubernetes", "networkpolicy", "k8s"))
    assert set(niches[0]) == {"name", "size", "trend_slope", "trend_status", "monthly_series", "gaps"}


def test_trend_status_and_series() -> None:
    store = _store()
    store.ingest_cards(_corpus())
    niches = analyze_niches(store)
    by_key: dict[str, dict] = {}
    for n in niches:
        topics = [cid.split("_")[1] for cid, name in store.card_niche.items() if name == n["name"]]
        by_key.setdefault(max(set(topics), key=topics.count), n)
    assert by_key["recipes"]["trend_status"] == "rising"
    assert by_key["recipes"]["trend_slope"] > 0
    assert by_key["k8s"]["trend_status"] in {"flat", "saturated"}
    series = by_key["recipes"]["monthly_series"]
    assert [p["month"] for p in series] == sorted(p["month"] for p in series)
    assert sum(p["mentions"] for p in series) == by_key["recipes"]["size"]
    assert all(p["mentions"] >= 0 for p in series)


def test_gaps_are_complaints_with_real_evidence_ids() -> None:
    store = _store()
    store.ingest_cards(_corpus())
    niches = analyze_niches(store)
    gaps = [g for n in niches for g in n["gaps"]]
    assert gaps
    chunk_ids = {c.evidence_id for c in store.chunks}
    for g in gaps:
        assert g["evidence_id"] in chunk_ids and g["evidence_id"].startswith(g["card_id"] + "#c")
        assert g["problem"]
    assert any("painful" in g["problem"] or "annoying" in g["problem"] for g in gaps)


def test_niches_persist_and_survive_restart(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.ingest_cards(_corpus())
    first = analyze_niches(store)
    assert store.stats()["niches_covered"] == len(first)

    restarted = _store(tmp_path)
    assert restarted.card_niche == store.card_niche
    assert load_niches(restarted) == first
    assert analyze_niches(restarted) == first  # served from DB, same shape


def test_search_niche_filter_accepts_cluster_name() -> None:
    store = _store()
    store.ingest_cards(_corpus())
    niches = analyze_niches(store)
    name = store.card_niche["card_k8s_3"]
    assert name and name in {n["name"] for n in niches}
    hits = store.search("helper number", top_k=10, niche=name)
    assert hits and all(store.card_niche[h.card_id] == name for h in hits)


def test_niches_endpoint_and_refresh() -> None:
    set_store(_store())
    client = TestClient(app)
    assert client.get("/niches").json() == []
    client.post("/ingest", json={"cards": [c.model_dump() for c in _corpus()], "run_id": "n1"})
    body = client.get("/niches").json()
    assert len(body) >= 3 and "monthly_series" in body[0]
    assert client.get("/niches", params={"refresh": "true"}).json() == body
