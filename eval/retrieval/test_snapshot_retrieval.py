"""Retrieval quality gate on the REAL snapshot: Recall@5 must not fall below baseline - 0.02."""

from __future__ import annotations

import json

import pytest

from eval.retrieval.snapshot_eval import (
    BASELINE,
    SNAPSHOT,
    TOLERANCE,
    build_store,
    evaluate,
    load_queries,
)
from jobs.ingest.bulk_ingest import load_snapshot

pytestmark = pytest.mark.skipif(not SNAPSHOT.exists(), reason="data/snapshots/cards.jsonl not present")


def test_queries_are_hand_written_and_expected_cards_exist() -> None:
    queries = load_queries()
    assert len(queries) >= 20
    ids = {c.id for c in load_snapshot(SNAPSHOT)}
    urls = {c.url for c in load_snapshot(SNAPSHOT)}
    for q in queries:
        assert q["query"].strip() and q["expected_card_ids"], q
        assert set(q["expected_card_ids"]) <= ids, f"unknown card id in {q['query']!r}"
        assert set(q.get("expected_urls", [])) <= urls, f"unknown url in {q['query']!r}"


def test_snapshot_has_at_least_1500_cards_from_3_sources() -> None:
    cards = load_snapshot(SNAPSHOT)
    assert len(cards) >= 1500
    assert len({c.source for c in cards}) >= 3


def test_snapshot_recall_at_5_gate() -> None:
    assert BASELINE.exists(), "run `python -m eval.retrieval.snapshot_eval` to create the baseline"
    baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
    gate = baseline["gate"]
    floor = baseline["configs"][gate["config"]][gate["metric"]] - TOLERANCE
    measured = evaluate(build_store(), load_queries())
    assert measured["recall_at_5"] >= floor, (
        f"Recall@5 {measured['recall_at_5']:.3f} fell below baseline-0.02 ({floor:.3f}); "
        f"misses={measured['misses']}"
    )
