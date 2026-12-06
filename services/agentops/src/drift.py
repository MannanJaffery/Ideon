"""Drift reports: KB freshness/coverage and verdict-distribution shift, manual or triggered by ingestion."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from .analytics import VERDICT_LABELS

KB_URL_ENV = "KB_URL"
FRESHNESS_ALERT = float(os.getenv("DRIFT_MIN_FRESHNESS", "0.7"))
MIN_NICHES_ALERT = int(os.getenv("DRIFT_MIN_NICHES", "3"))
SHIFT_ALERT = float(os.getenv("DRIFT_MAX_VERDICT_SHIFT", "0.3"))


def kb_client(timeout: float = 8.0) -> httpx.AsyncClient:
    """Single seam for tests (mock transport)."""
    return httpx.AsyncClient(timeout=timeout)


def distribution(counts: dict[str, int]) -> dict[str, float]:
    total = sum(counts.values())
    if not total:
        return {}
    return {label: round(counts.get(label, 0) / total, 3) for label in VERDICT_LABELS}


def total_variation(p: dict[str, float], q: dict[str, float]) -> float:
    """0.5 * sum |p - q| over verdict labels: 0 = identical, 1 = disjoint."""
    if not p or not q:
        return 0.0
    return round(0.5 * sum(abs(p.get(k, 0.0) - q.get(k, 0.0)) for k in VERDICT_LABELS), 3)


def build_report(
    *,
    trigger: str,
    total_cards: int,
    niches_covered: int,
    freshness_ratio: float | None,
    verdict_counts_total: dict[str, int],
    previous: dict[str, Any] | None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare the current KB/verdict state with the previous report.

    The verdict shift compares the labels issued since the previous report with the cumulative distribution
    before it (0 when either side is empty).
    """
    prev_counts: dict[str, int] = (previous or {}).get("verdict_counts", {})
    window = {k: max(0, verdict_counts_total.get(k, 0) - prev_counts.get(k, 0)) for k in VERDICT_LABELS}
    shift = total_variation(distribution(prev_counts), distribution(window))
    reasons: list[str] = []
    if freshness_ratio is not None and freshness_ratio < FRESHNESS_ALERT:
        reasons.append(f"freshness {freshness_ratio:.2f} < {FRESHNESS_ALERT:.2f}")
    if niches_covered < MIN_NICHES_ALERT:
        reasons.append(f"only {niches_covered} niches covered (< {MIN_NICHES_ALERT})")
    if shift > SHIFT_ALERT:
        reasons.append(f"verdict distribution shifted by {shift:.2f} (> {SHIFT_ALERT:.2f})")
    report: dict[str, Any] = {
        "trigger": trigger,
        "total_cards": total_cards,
        "niches_covered": niches_covered,
        "freshness_ratio": freshness_ratio,
        "verdict_counts": verdict_counts_total,
        "verdict_distribution": distribution(verdict_counts_total),
        "verdict_shift": shift,
        "alert": bool(reasons),
        "alert_reasons": reasons,
    }
    if previous:
        report["delta"] = {
            "cards": total_cards - int(previous.get("total_cards", 0)),
            "niches": niches_covered - int(previous.get("niches_covered", 0)),
            "freshness": (
                round(freshness_ratio - float(previous["freshness_ratio"]), 3)
                if freshness_ratio is not None and previous.get("freshness_ratio") is not None
                else None
            ),
        }
    if extra:
        report.update(extra)
    return report


async def snapshot_kb(kb_url: str) -> dict[str, Any]:
    """Current KB numbers from its /stats and /niches endpoints (missing fields stay None)."""
    stats: dict[str, Any] = {}
    niches: list[Any] = []
    async with kb_client() as client:
        stats_resp = await client.get(f"{kb_url}/stats")
        stats_resp.raise_for_status()
        stats = stats_resp.json()
        try:
            niche_resp = await client.get(f"{kb_url}/niches")
            if niche_resp.status_code == 200:
                niches = niche_resp.json()
        except httpx.HTTPError:
            pass
    covered = stats.get("niches_covered")
    return {
        "total_cards": int(stats.get("total_cards", 0)),
        "niches_covered": int(covered) if covered is not None else len(niches),
        "freshness_ratio": stats.get("freshness_ratio"),
        "last_ingest_at": stats.get("last_ingest_at"),
    }


def persist_report(trace_dir: Path, report: dict[str, Any]) -> None:
    try:
        trace_dir.mkdir(parents=True, exist_ok=True)
        with (trace_dir / "drift.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(report) + "\n")
    except OSError:
        pass


def load_reports(trace_dir: Path, limit: int = 50) -> list[dict[str, Any]]:
    path = trace_dir / "drift.jsonl"
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out
