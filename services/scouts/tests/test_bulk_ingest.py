"""C19: bulk ingestion is idempotent, snapshots round-trip, restore works offline."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from ideon_schemas import IdeaCard

from jobs.ingest.bulk_ingest import (
    Feed,
    bulk_ingest,
    clean_card,
    load_snapshot,
    restore_into_store,
    write_snapshot,
)
from services.kb.src.embeddings import HashedEmbedder
from services.kb.src.store import KnowledgeBaseStore


def _card(source: str, i: int, text: str = "some text") -> IdeaCard:
    return IdeaCard(
        id=f"card_{source}_{i}",
        name=f"{source} item {i}",
        summary=f"summary {i}",
        source=source,
        url=f"https://example.com/{source}/{i}",
        text=text,
    )


def _feeds() -> list[Feed]:
    def step(source: str, start: int, count: int) -> Any:
        async def run() -> list[IdeaCard]:
            return [_card(source, i) for i in range(start, start + count)]

        return run

    return [
        Feed("github", [step("github", 0, 40), step("github", 40, 40)]),
        Feed("hackernews", [step("hackernews", 0, 40)]),
        Feed("yc", [step("yc", 0, 40)]),
        Feed("reddit", []),
    ]


@pytest.mark.asyncio
async def test_bulk_ingest_reaches_target_and_is_idempotent(tmp_path: Path) -> None:
    out = tmp_path / "cards.jsonl"
    first = await bulk_ingest(out=out, target=100, feeds=_feeds(), log=lambda _m: None)
    assert first["total_cards"] >= 100 and first["sources_covered"] >= 3
    lines_before = out.read_text(encoding="utf-8").splitlines()
    assert len(lines_before) == first["total_cards"]

    second = await bulk_ingest(out=out, target=100, feeds=_feeds(), log=lambda _m: None)
    assert second["new_cards_this_run"] == 0
    assert out.read_text(encoding="utf-8").splitlines() == lines_before  # byte-identical, no duplicates
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["total_cards"] == first["total_cards"] and "licensing_notes" in manifest


@pytest.mark.asyncio
async def test_url_duplicates_across_sources_are_dropped(tmp_path: Path) -> None:
    dup = _card("github", 1).model_copy(
        update={"id": "card_other", "url": "https://www.example.com/github/1/"}
    )

    async def batch() -> list[IdeaCard]:
        return [_card("github", 1), dup]

    out = tmp_path / "c.jsonl"
    res = await bulk_ingest(out=out, target=1, min_sources=1, feeds=[Feed("x", [batch])], log=lambda _m: None)
    assert res["total_cards"] == 1


@pytest.mark.asyncio
async def test_failing_feed_is_isolated_and_reported(tmp_path: Path) -> None:
    async def boom() -> list[IdeaCard]:
        raise RuntimeError("source down")

    async def ok() -> list[IdeaCard]:
        return [_card("github", i) for i in range(5)]

    feeds = [Feed("reddit", [boom]), Feed("github", [ok])]
    res = await bulk_ingest(
        out=tmp_path / "c.jsonl", target=5, min_sources=1, feeds=feeds, log=lambda _m: None
    )
    assert res["total_cards"] == 5 and "reddit" in res["feed_errors"]


def test_snapshot_roundtrip_redacts_emails_and_restores_offline(tmp_path: Path) -> None:
    out = tmp_path / "cards.jsonl"
    cards = [_card("github", i, text=f"contact me at person{i}@example.com for details") for i in range(5)]
    write_snapshot(out, cards)
    raw = out.read_text(encoding="utf-8")
    assert "@example.com" not in raw and "[email]" in raw
    loaded = load_snapshot(out)
    assert [c.id for c in loaded] == sorted(c.id for c in cards)
    assert clean_card(cards[0]).text.count("[email]") == 1

    store = KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder())
    assert restore_into_store(store, out)["added"] == 5
    assert restore_into_store(store, out)["added"] == 0  # restore twice -> still idempotent
    assert store.stats()["total_cards"] == 5
