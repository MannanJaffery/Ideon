"""Bulk ingestion: page through the scout sources via M5 until >= N cards from >= 3 sources are collected.

Usage (M5 must be running; KB optional)::

    python -m jobs.ingest.bulk_ingest --target 1500 --out data/snapshots/cards.jsonl
    python -m jobs.ingest.bulk_ingest --restore data/snapshots/cards.jsonl --kb-url http://localhost:8003

The run is idempotent: existing snapshot cards are loaded first, new cards are merged by card id and
normalised URL, and re-running adds zero duplicates. Credentials (GITHUB_TOKEN, PRODUCT_HUNT_*) are read
from the environment only and never written anywhere. Emails are redacted from exported text.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ideon_schemas import IdeaCard

from services.kb.src.db import normalize_url
from services.scouts.src.common import PAGE_BUDGET, RUN_ID
from services.scouts.src.connectors import run_scout
from services.scouts.src.ingest import post_to_kb

DEFAULT_OUT = Path("data/snapshots/cards.jsonl")
MANIFEST_NAME = "manifest.json"
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
LICENSE_NOTES = {
    "hackernews": "Hacker News stories via the public HN Algolia/Firebase APIs (titles, public text, urls).",
    "github": "Public repository/issue metadata via the GitHub REST API (descriptions, topics, issue text).",
    "producthunt": "Product Hunt public launch data via the official GraphQL API (names, taglines).",
    "yc": "Public Y Combinator company pages (one-liners/descriptions) fetched via M5, robots enforced.",
    "reddit": "Public subreddit posts (only if OAuth credentials were available).",
}
GITHUB_TOPICS = [
    "ai", "llm", "developer-tools", "cli", "saas", "productivity", "education", "fintech", "healthcare",
    "security", "data-science", "automation", "kubernetes", "game-development", "mobile", "web",
    "open-source", "chatbot", "nocode", "analytics",
]  # fmt: skip
GITHUB_ISSUE_QUERIES = [
    "is:issue is:open comments:>20 reactions:>10 label:bug",
    "is:issue is:open comments:>15 reactions:>8 label:enhancement",
    "is:issue is:open comments:>25 reactions:>10 label:performance",
    "is:issue is:open comments:>15 reactions:>8 label:documentation",
    "is:issue is:open comments:>20 reactions:>10 label:feature-request",
]


def redact(text: str) -> str:
    return EMAIL_RE.sub("[email]", text)


def clean_card(card: IdeaCard) -> IdeaCard:
    return card.model_copy(
        update={
            "name": redact(card.name),
            "summary": redact(card.summary),
            "problem": redact(card.problem),
            "customer": redact(card.customer),
            "text": redact(card.text),
        }
    )


# ----------------------------------------------------------------------------- snapshot io
def load_snapshot(path: Path) -> list[IdeaCard]:
    """Read a cards.jsonl snapshot (offline restore); blank/invalid lines are skipped."""
    if not path.exists():
        return []
    cards: list[IdeaCard] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            cards.append(IdeaCard.model_validate_json(line))
        except ValueError:
            continue
    return cards


def write_snapshot(path: Path, cards: list[IdeaCard]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        json.dumps(clean_card(c).model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
        for c in sorted(cards, key=lambda c: c.id)
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


async def restore_snapshot(path: Path, kb_url: str, run_id: str = "snapshot_restore") -> dict[str, Any]:
    """Load a snapshot and POST it to a running KB (idempotent)."""
    cards = load_snapshot(path)
    result = await post_to_kb(cards, run_id, base_url=kb_url, batch_size=200)
    return {"snapshot_cards": len(cards), **result}


def restore_into_store(store: Any, path: Path, run_id: str = "snapshot_restore") -> dict[str, int]:
    """Offline restore straight into a ``KnowledgeBaseStore`` (no HTTP)."""
    out: dict[str, int] = store.ingest_cards(load_snapshot(path), run_id=run_id)
    return out


# ----------------------------------------------------------------------------- collection
@dataclass
class Collection:
    cards: dict[str, IdeaCard] = field(default_factory=dict)
    urls: dict[str, str] = field(default_factory=dict)

    def add(self, card: IdeaCard) -> bool:
        norm = normalize_url(card.url)
        if card.id in self.cards or norm in self.urls:
            return False
        self.cards[card.id] = card
        self.urls[norm] = card.id
        return True

    def by_source(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for c in self.cards.values():
            out[c.source] = out.get(c.source, 0) + 1
        return dict(sorted(out.items()))


Batch = Callable[[], Awaitable[list[IdeaCard]]]


@dataclass
class Feed:
    """A paged source: each ``next`` call returns one batch, ``None`` when exhausted."""

    name: str
    steps: list[Batch]
    errors: list[str] = field(default_factory=list)
    cursor: int = 0

    async def next(self) -> list[IdeaCard] | None:
        if self.cursor >= len(self.steps):
            return None
        step = self.steps[self.cursor]
        self.cursor += 1
        try:
            return await step()
        except Exception as exc:
            self.errors.append(f"{type(exc).__name__}: {exc}"[:300])
            return []


def _epoch(date_iso: str) -> int | None:
    try:
        return int(datetime.fromisoformat(date_iso).replace(tzinfo=UTC).timestamp())
    except ValueError:
        return None


def build_feeds(scale: float = 1.0) -> list[Feed]:
    """Interleavable feeds covering YC, HN (Show+Ask), GitHub (repos+issues), Product Hunt and Reddit."""

    def n(x: int) -> int:
        return max(5, int(x * scale))

    gh_steps: list[Batch] = [
        _step("github", f"topic:{t} created:>2024-06-01 stars:>25", n(100), with_issues=0)
        for t in GITHUB_TOPICS
    ]
    gh_issue_steps: list[Batch] = [_step("github-issues", q, n(100)) for q in GITHUB_ISSUE_QUERIES]

    hn_state: dict[str, Any] = {"show_before": None, "ask_before": None}

    def hn_step(source: str, key: str, limit: int, min_points: int) -> Batch:
        async def run() -> list[IdeaCard]:
            cards = await run_scout(
                source, limit=limit, before=hn_state[key], min_points=min_points, with_comments=0
            )
            dates = [c.published_at for c in cards if c.published_at]
            if dates:
                oldest = _epoch(min(dates))
                hn_state[key] = oldest
            return cards

        return run

    hn_steps: list[Batch] = [hn_step("hn", "show_before", n(400), 4) for _ in range(5)]
    ask_steps: list[Batch] = [hn_step("hn-ask", "ask_before", n(250), 5) for _ in range(2)]

    now = datetime.now(UTC)
    ph_steps: list[Batch] = []
    for m in range(12):
        end = now - timedelta(days=30 * m)
        start = end - timedelta(days=30)
        ph_steps.append(
            _step(
                "producthunt",
                "",
                n(60),
                posted_after=start.strftime("%Y-%m-%dT00:00:00Z"),
                posted_before=end.strftime("%Y-%m-%dT00:00:00Z"),
            )
        )

    yc_steps: list[Batch] = [_step("yc", "", n(100), offset=i * n(100)) for i in range(5)]
    reddit_steps: list[Batch] = [_step("reddit", "", n(200))]

    return [
        Feed("github", gh_steps),
        Feed("hackernews", hn_steps),
        Feed("producthunt", ph_steps),
        Feed("yc", yc_steps),
        Feed("github-issues", gh_issue_steps),
        Feed("hn-ask", ask_steps),
        Feed("reddit", reddit_steps),
    ]


def _step(source: str, query: str, limit: int, **kwargs: Any) -> Batch:
    async def run() -> list[IdeaCard]:
        return await run_scout(source, query=query, limit=limit, **kwargs)

    return run


async def bulk_ingest(
    out: Path = DEFAULT_OUT,
    target: int = 1500,
    min_sources: int = 3,
    kb_url: str | None = None,
    feeds: list[Feed] | None = None,
    page_budget: int = 2500,
    run_id: str | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Collect cards round-robin from all feeds, ingest into the KB (optional) and write the snapshot."""
    run_id = run_id or f"bulk_{uuid.uuid4().hex[:8]}"
    RUN_ID.set(run_id)
    PAGE_BUDGET.set(page_budget)
    coll = Collection()
    for card in load_snapshot(out):
        coll.add(card)
    before = len(coll.cards)
    log(f"loaded {before} cards from existing snapshot")

    active = list(feeds if feeds is not None else build_feeds())
    all_feeds = list(active)
    kb_added = kb_dropped = 0
    kb_errors: list[str] = []
    fresh = 0
    done = False
    while active and not done:
        for feed in list(active):
            batch = await feed.next()
            if batch is None:
                active.remove(feed)
                continue
            new = [c for c in batch if coll.add(c)]
            fresh += len(new)
            log(f"[{feed.name}] +{len(new)} new of {len(batch)} (total {len(coll.cards)})")
            if kb_url and batch:
                res = await post_to_kb(batch, run_id, base_url=kb_url)
                kb_added += res["added"]
                kb_dropped += res["dropped"]
                kb_errors.extend(res["errors"])
            if len(coll.cards) >= target and len(coll.by_source()) >= min_sources:
                done = True
                break
        write_snapshot(out, list(coll.cards.values()))  # checkpoint after each round

    write_snapshot(out, list(coll.cards.values()))
    manifest = {
        "run_id": run_id,
        "generated_at": datetime.now(UTC).isoformat(),
        "total_cards": len(coll.cards),
        "new_cards_this_run": fresh,
        "by_source": coll.by_source(),
        "sources_covered": len(coll.by_source()),
        "feed_errors": {f.name: f.errors for f in all_feeds if f.errors},
        "kb": {"url_used": bool(kb_url), "added": kb_added, "dropped": kb_dropped, "errors": kb_errors},
        "licensing_notes": {s: LICENSE_NOTES.get(s, "") for s in coll.by_source()},
        "pii": "emails redacted; no author handles stored; no credentials stored",
    }
    (out.parent / MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    log(json.dumps({k: manifest[k] for k in ("total_cards", "new_cards_this_run", "by_source")}))
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bulk-ingest idea cards via M5/scouts and snapshot them")
    parser.add_argument("--target", type=int, default=1500, help="Stop once this many unique cards exist")
    parser.add_argument("--min-sources", type=int, default=3)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--kb-url", default=None, help="Also POST cards to this KB (e.g. http://localhost:8003)"
    )
    parser.add_argument("--scale", type=float, default=1.0, help="Scale per-step page sizes (tests/smoke)")
    parser.add_argument("--page-budget", type=int, default=2500)
    parser.add_argument("--feeds", default="", help="Comma-separated feed names to run (default: all)")
    parser.add_argument(
        "--restore", type=Path, default=None, help="Restore a snapshot into --kb-url and exit"
    )
    args = parser.parse_args(argv)

    if args.restore:
        if not args.kb_url:
            parser.error("--restore needs --kb-url")
        print(json.dumps(asyncio.run(restore_snapshot(args.restore, args.kb_url)), indent=2))
        return 0
    feeds = build_feeds(args.scale)
    if args.feeds:
        wanted = {f.strip() for f in args.feeds.split(",") if f.strip()}
        feeds = [f for f in feeds if f.name in wanted]
    manifest = asyncio.run(
        bulk_ingest(
            out=args.out,
            target=args.target,
            min_sources=args.min_sources,
            kb_url=args.kb_url,
            feeds=feeds,
            page_budget=args.page_budget,
        )
    )
    ok = manifest["total_cards"] >= args.target and manifest["sources_covered"] >= args.min_sources
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
