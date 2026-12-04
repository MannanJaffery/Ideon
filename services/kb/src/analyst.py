"""M7 Niche & Trend Analyst: clusters cards into niches, computes trends and gaps."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .store import KnowledgeBaseStore


def analyze_niches(store: KnowledgeBaseStore) -> list[dict[str, Any]]:
    """Group cards by niche tag, compute monthly time series, trend slope, and gaps."""
    by_niche: dict[str, list[Any]] = defaultdict(list)
    for card in store.cards.values():
        tags = card.niche_tags or ["general"]
        for tag in tags:
            by_niche[tag.lower()].append(card)

    niches: list[dict[str, Any]] = []
    for name, cards in sorted(by_niche.items(), key=lambda x: len(x[1]), reverse=True):
        monthly: dict[str, int] = defaultdict(int)
        gaps: list[dict[str, str]] = []
        for c in cards:
            month = (c.published_at or c.fetched_at or "2026-01")[:7]
            monthly[month] += 1
            if c.problem:
                gaps.append({"card_id": c.id, "evidence_id": f"{c.id}#c0", "problem": c.problem[:180]})

        months_sorted = sorted(monthly.items())
        slope = 0.0
        if len(months_sorted) >= 2:
            slope = round((months_sorted[-1][1] - months_sorted[0][1]) / max(1, len(months_sorted) - 1), 2)

        status = "rising" if slope > 0.2 else ("saturated" if len(cards) > 50 and slope <= 0 else "flat")
        niches.append(
            {
                "name": name,
                "size": len(cards),
                "trend_slope": slope,
                "trend_status": status,
                "monthly_series": [{"month": m, "mentions": cnt} for m, cnt in months_sorted],
                "gaps": gaps[:5],
            }
        )
    return niches
