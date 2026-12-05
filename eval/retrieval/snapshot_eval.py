"""Retrieval evaluation on the committed real snapshot (data/snapshots/cards.jsonl).

``python -m eval.retrieval.snapshot_eval`` measures Recall@5 / MRR for every query in ``queries.json`` and
WRITES ``eval/results/retrieval_baseline.json``. The pytest gate (``test_snapshot_retrieval.py``) re-measures
and fails if Recall@5 drops more than 0.02 below that stored baseline. Numbers are never typed by hand.
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from jobs.ingest.bulk_ingest import load_snapshot
from services.kb.src.embeddings import Embedder, HashedEmbedder
from services.kb.src.rerank import LexicalReranker
from services.kb.src.store import KnowledgeBaseStore

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "data" / "snapshots" / "cards.jsonl"
QUERIES = Path(__file__).resolve().parent / "queries.json"
BASELINE = ROOT / "eval" / "results" / "retrieval_baseline.json"
TOLERANCE = 0.02
TOP_K = 5


def load_queries(path: Path = QUERIES) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return data


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_store(embedder: Embedder | None = None, snapshot: Path = SNAPSHOT) -> KnowledgeBaseStore:
    store = KnowledgeBaseStore(
        database_url="sqlite://", embedder=embedder or HashedEmbedder(), reranker=LexicalReranker()
    )
    store.ingest_cards(load_snapshot(snapshot), run_id="retrieval_eval")
    return store


def evaluate(store: KnowledgeBaseStore, queries: list[dict[str, Any]], k: int = TOP_K) -> dict[str, Any]:
    hits = 0
    rr_sum = 0.0
    misses: list[str] = []
    for item in queries:
        expected = set(item["expected_card_ids"])
        results = store.search(item["query"], top_k=k)
        ranked_cards: list[str] = []
        for r in results:
            if r.card_id not in ranked_cards:
                ranked_cards.append(r.card_id)
        first = next((i for i, cid in enumerate(ranked_cards, start=1) if cid in expected), None)
        if first is not None and first <= k:
            hits += 1
            rr_sum += 1.0 / first
        else:
            misses.append(item["query"])
    n = len(queries)
    return {
        "recall_at_5": round(hits / n, 4),
        "mrr_at_5": round(rr_sum / n, 4),
        "n_queries": n,
        "misses": misses,
    }


def measure(embedder: Embedder | None = None) -> dict[str, Any]:
    store = build_store(embedder)
    out = evaluate(store, load_queries())
    out["embedder"] = store.embedder.name
    out["reranker"] = "lexical-fusion"
    out["n_cards"] = len(store.cards)
    return out


def main() -> int:
    cfgs: dict[str, dict[str, Any]] = {}
    base = measure(HashedEmbedder())
    cfgs["hashed+bm25+lexical"] = base
    try:  # informational only: real embeddings if the model is available offline/online
        from services.kb.src.embeddings import FastEmbedder

        real = measure(FastEmbedder())
        cfgs[real["embedder"]] = real
    except Exception as exc:
        cfgs["fastembed"] = {"status": "not_measured", "reason": f"{type(exc).__name__}: {exc}"[:200]}
    result = {
        "generated_at": datetime.now(UTC).isoformat(),
        "generated_by": "python -m eval.retrieval.snapshot_eval",
        "snapshot": {"path": "data/snapshots/cards.jsonl", "sha256": file_sha256(SNAPSHOT)},
        "queries_sha256": file_sha256(QUERIES),
        "gate": {"config": "hashed+bm25+lexical", "metric": "recall_at_5", "tolerance": TOLERANCE},
        "configs": cfgs,
    }
    BASELINE.parent.mkdir(parents=True, exist_ok=True)
    BASELINE.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({k: v for k, v in base.items() if k != "misses"}, indent=2))
    print("misses:", base["misses"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
