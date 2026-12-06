"""M10t: build the (idea, evidence, dimension) scoring dataset from the REAL KB snapshot.

* Ideas are derived from real snapshot cards (stratified over sources); evidence is retrieved from the KB
  built from the same snapshot (the idea's own card excluded), so every cited evidence id exists.
* Draft labels come from Groq using the real rubric anchors (cached on disk so re-runs work offline).
  Without a key/cache rows are written with ``label: null`` (see notebooks/label_with_groq.ipynb).
* Split is 80/20 BY IDEA. ``review_checklist.csv`` lists the test rows for a human to verify;
  ``human_checked`` is NEVER set by this script - only ``--apply-review`` copies it from the checklist
  the human filled in.

    python -m jobs.finetune.build_dataset            # build (uses GROQ_API_KEY if set)
    python -m jobs.finetune.build_dataset --no-groq  # offline: cache only, else label=null
    python -m jobs.finetune.build_dataset --apply-review
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from ideon_schemas import IdeaCard

from jobs.ingest.bulk_ingest import load_snapshot
from services.kb.src.analyst import analyze_niches
from services.kb.src.embeddings import HashedEmbedder
from services.kb.src.store import KnowledgeBaseStore
from services.scorer.src.rubrics import DIMENSIONS, build_messages, rubric_tag

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = Path(__file__).resolve().parent / "data"
SNAPSHOT = ROOT / "data" / "snapshots" / "cards.jsonl"
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
SEED = 20260101
DEFAULT_LABEL_MODEL = "openai/gpt-oss-120b"  # llama-3.3-70b-versatile is no longer served by Groq
SOURCES = ["yc", "producthunt", "hackernews", "github"]
PROFILES = [
    {"name": "solo-laptop", "hours_per_week": 8, "weeks_available": 10, "team_size": 1},
    {"name": "pair-semester", "hours_per_week": 10, "weeks_available": 14, "team_size": 2},
    {"name": "team-capstone", "hours_per_week": 12, "weeks_available": 16, "team_size": 3},
    {"name": "weekend-hacker", "hours_per_week": 6, "weeks_available": 6, "team_size": 1},
]
CHECKLIST_COLUMNS = [
    "idea_id", "dimension", "idea_text", "evidence", "draft_score", "draft_confidence", "draft_reason",
    "human_score", "human_checked", "notes",
]  # fmt: skip


@dataclass
class Idea:
    idea_id: str
    card: IdeaCard
    text: str
    profile: dict[str, Any]
    estimated_hours: float


def select_ideas(cards: list[IdeaCard], n_ideas: int, seed: int = SEED) -> list[Idea]:
    """Stratified, seeded sample of real cards with enough text to be a meaningful idea."""
    rng = random.Random(seed)
    by_source: dict[str, list[IdeaCard]] = {s: [] for s in SOURCES}
    for c in sorted(cards, key=lambda c: c.id):
        is_issue = "github-issue" in c.niche_tags  # bug reports are evidence, not product ideas
        if len(c.text) >= 160 and len(c.summary) >= 20 and c.source in by_source and not is_issue:
            by_source[c.source].append(c)
    for pool in by_source.values():
        rng.shuffle(pool)
    picked: list[IdeaCard] = []
    per = -(-n_ideas // len(SOURCES))
    for s in SOURCES:
        picked.extend(by_source[s][:per])
    picked = picked[:n_ideas]
    rng.shuffle(picked)
    ideas: list[Idea] = []
    for i, c in enumerate(picked, start=1):
        profile = PROFILES[rng.randrange(len(PROFILES))]
        hours = round(rng.choice([30, 50, 80, 120, 180, 260, 400]) * rng.uniform(0.8, 1.25))
        text = re.sub(r"\s+", " ", f"{c.name}: {c.summary}")[:300]
        ideas.append(Idea(f"idea_{i:03d}", c, text, profile, float(hours)))
    return ideas


def evidence_for(store: KnowledgeBaseStore, idea: Idea, k: int = 5) -> list[dict[str, str]]:
    hits = [h for h in store.search(idea.text, top_k=k * 3) if h.card_id != idea.card.id]
    return [
        {"evidence_id": h.evidence_id, "card_id": h.card_id, "source": h.source, "quote": h.quote}
        for h in hits[:k]
    ]


def idea_features(
    idea: Idea, evidence: list[dict[str, str]], trend_growth: float
) -> dict[str, float | int | str | bool]:
    available = idea.profile["hours_per_week"] * idea.profile["weeks_available"] * idea.profile["team_size"]
    return {
        "n_sources": len({e["card_id"] for e in evidence}),
        "n_platforms": len({e["source"] for e in evidence}),
        "hours_ratio": round(idea.estimated_hours / max(1, available), 2),
        "trend_growth": round(trend_growth, 2),
    }


# ----------------------------------------------------------------------------- Groq labelling
def _parse_duration(text: str) -> float | None:
    """Parse '7.5s', '1m26.4s' or '12' (seconds) as used by Groq rate-limit headers."""
    m = re.fullmatch(r"(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s?)?", text.strip())
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 60 + float(m.group(2) or 0)


class GroqLabeller:
    """Draft labeller with an on-disk cache keyed by (model, messages)."""

    def __init__(self, cache_path: Path, api_key: str | None, model: str, min_interval: float = 1.0) -> None:
        self.cache_path = cache_path
        self.api_key = api_key
        self.model = model
        self.min_interval = min_interval
        self._last = 0.0
        self.cache: dict[str, dict[str, Any]] = {}
        self.calls = 0
        self.cache_hits = 0
        if cache_path.exists():
            text = cache_path.read_text(encoding="utf-8", errors="replace").replace(chr(0), "")
            for line in text.splitlines():
                if not line.strip():
                    continue
                try:  # a crashed run can leave a torn trailing line
                    rec = json.loads(line)
                    self.cache[rec["key"]] = rec["response"]
                except (ValueError, KeyError):
                    continue

    def key(self, messages: list[dict[str, str]]) -> str:
        return hashlib.sha256(json.dumps([self.model, messages], sort_keys=True).encode()).hexdigest()

    @staticmethod
    def _respect_token_budget(headers: Any) -> None:
        """Sleep until the per-minute token budget refills when it is nearly exhausted."""
        try:
            remaining = int(headers.get("x-ratelimit-remaining-tokens", "99999"))
        except ValueError:
            return
        if remaining < 2500:
            time.sleep(
                min(60.0, (_parse_duration(headers.get("x-ratelimit-reset-tokens", "")) or 10.0) + 0.5)
            )

    def label(self, messages: list[dict[str, str]]) -> dict[str, Any] | None:
        key = self.key(messages)
        if key in self.cache:
            self.cache_hits += 1
            return self.cache[key]
        if not self.api_key:
            return None
        for attempt in range(5):
            wait = self._last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            body: dict[str, Any] = {
                "model": self.model,
                "messages": messages,
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
                "max_completion_tokens": 700,
            }
            if self.model.startswith("openai/gpt-oss"):
                body["reasoning_effort"] = "low"
            try:
                resp = httpx.post(
                    GROQ_URL,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json=body,
                    timeout=90.0,
                )
                if resp.status_code == 429:
                    time.sleep(
                        min(
                            90.0, _parse_duration(resp.headers.get("retry-after", "")) or 10.0 * (attempt + 1)
                        )
                    )
                    continue
                resp.raise_for_status()
                parsed: dict[str, Any] = json.loads(resp.json()["choices"][0]["message"]["content"])
                self._respect_token_budget(resp.headers)
            except (httpx.HTTPError, ValueError, KeyError):
                time.sleep(3 * (attempt + 1))
                continue
            self.calls += 1
            self.cache[key] = parsed
            with self.cache_path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps({"key": key, "response": parsed}) + "\n")
            return parsed
        return None


def validate_label(raw: dict[str, Any] | None, evidence_ids: set[str]) -> dict[str, Any] | None:
    """Return a clean {score, confidence, evidence_ids, reason} or None if unusable."""
    if not raw:
        return None
    try:
        score = float(raw["score"])
        cited = [str(i) for i in raw.get("evidence_ids", []) if str(i) in evidence_ids]
    except (KeyError, TypeError, ValueError):
        return None
    if not (0.0 <= score <= 5.0) or not cited:
        return None
    return {
        "score": round(score * 2) / 2,
        "confidence": round(min(1.0, max(0.0, float(raw.get("confidence", 0.6)))), 2),
        "evidence_ids": list(dict.fromkeys(cited)),
        "reason": str(raw.get("reason", ""))[:400] or "No reason given.",
    }


# ----------------------------------------------------------------------------- build
def build_rows(
    ideas: list[Idea],
    store: KnowledgeBaseStore,
    labeller: GroqLabeller,
    trend_by_card: dict[str, float],
    log: Any = print,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    rows: list[dict[str, Any]] = []
    stats = {"labelled": 0, "unlabelled": 0, "dropped_invalid": 0}
    for n, idea in enumerate(ideas, start=1):
        evidence = evidence_for(store, idea)
        if len(evidence) < 2:
            continue
        ev_ids = {e["evidence_id"] for e in evidence}
        features = idea_features(idea, evidence, trend_by_card.get(idea.card.id, 0.0))
        ev_tuples = [(e["evidence_id"], e["source"], e["quote"]) for e in evidence]
        for dim in DIMENSIONS:
            messages = build_messages(dim, idea.text, ev_tuples, features)
            raw = labeller.label(messages)
            label = validate_label(raw, ev_ids)
            if raw is not None and label is None:
                stats["dropped_invalid"] += 1
                continue
            row: dict[str, Any] = {
                "idea_id": idea.idea_id,
                "dimension": dim,
                "rubric": rubric_tag(dim),
                "idea_text": idea.text,
                "source_card_id": idea.card.id,
                "features": features,
                "profile": idea.profile["name"],
                "evidence": evidence,
                "label": label,
                "label_source": f"groq:{labeller.model}" if label else "unlabelled",
                "human_checked": False,
                "messages": [*messages],
            }
            if label:
                answer = {k: label[k] for k in ("score", "confidence", "evidence_ids", "reason")}
                row["messages"].append({"role": "assistant", "content": json.dumps(answer)})
                stats["labelled"] += 1
            else:
                stats["unlabelled"] += 1
            rows.append(row)
        if n % 10 == 0:
            log(f"  {n}/{len(ideas)} ideas (groq calls={labeller.calls}, cache hits={labeller.cache_hits})")
    return rows, stats


def split_by_idea(
    rows: list[dict[str, Any]], seed: int = SEED
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """80/20 split BY IDEA (all dimensions of an idea stay together)."""
    ids = sorted({r["idea_id"] for r in rows})
    rng = random.Random(seed)
    rng.shuffle(ids)
    n_test = max(1, round(len(ids) * 0.2))
    test_ids = set(ids[:n_test])
    train = [dict(r, split="train") for r in rows if r["idea_id"] not in test_ids]
    test = [dict(r, split="test") for r in rows if r["idea_id"] in test_ids]
    return train, test


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    body = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + ("\n" if rows else "")
    path.write_text(body, encoding="utf-8", newline="\n")


def write_checklist(path: Path, test_rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CHECKLIST_COLUMNS)
        w.writeheader()
        for r in test_rows:
            label = r["label"] or {}
            quotes = " || ".join(f"[{e['evidence_id']}] {e['quote'][:240]}" for e in r["evidence"])
            w.writerow(
                {
                    "idea_id": r["idea_id"],
                    "dimension": r["dimension"],
                    "idea_text": r["idea_text"],
                    "evidence": quotes,
                    "draft_score": label.get("score", ""),
                    "draft_confidence": label.get("confidence", ""),
                    "draft_reason": label.get("reason", ""),
                    "human_score": "",
                    "human_checked": "",
                    "notes": "",
                }
            )


def apply_review(data_dir: Path = DATA_DIR) -> dict[str, int]:
    """Copy human_score / human_checked from the human-filled checklist into test.jsonl.

    A row is marked human_checked ONLY when the checklist row has human_checked in {true,yes,1,y} AND a
    numeric human_score. Nothing else ever sets the flag.
    """
    test_path, csv_path = data_dir / "test.jsonl", data_dir / "review_checklist.csv"
    rows = [json.loads(line) for line in test_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    reviews: dict[tuple[str, str], dict[str, str]] = {}
    with csv_path.open(encoding="utf-8", newline="") as fh:
        for rec in csv.DictReader(fh):
            if rec["human_checked"].strip().lower() in {"true", "yes", "1", "y"}:
                try:
                    float(rec["human_score"])
                except ValueError:
                    continue
                reviews[(rec["idea_id"], rec["dimension"])] = rec
    applied = 0
    for r in rows:
        review = reviews.get((r["idea_id"], r["dimension"]))
        if review is None:
            continue
        score = round(float(review["human_score"]) * 2) / 2
        default_ids = [e["evidence_id"] for e in r["evidence"][:2]]
        base: dict[str, Any] = r["label"] or {"confidence": 0.8, "evidence_ids": default_ids}
        r["label"] = {
            **base,
            "score": score,
            "reason": review.get("notes") or base.get("reason", "human-checked"),
        }
        r["human_checked"] = True
        r["label_source"] = "human"
        applied += 1
    write_jsonl(test_path, rows)
    return {
        "rows": len(rows),
        "human_checked": sum(1 for r in rows if r["human_checked"]),
        "applied": applied,
    }


def build_dataset(
    output_dir: Path = DATA_DIR,
    n_ideas: int = 100,
    snapshot: Path = SNAPSHOT,
    use_groq: bool = True,
    log: Any = print,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    cards = load_snapshot(snapshot)
    if not cards:
        raise SystemExit(f"snapshot {snapshot} missing/empty; run jobs/ingest/bulk_ingest.py first")
    store = KnowledgeBaseStore(database_url="sqlite://", embedder=HashedEmbedder())
    store.ingest_cards(cards, run_id="dataset_build")
    niches = {n["name"]: n["trend_slope"] for n in analyze_niches(store)}
    trend_by_card = {cid: niches.get(name or "", 0.0) for cid, name in store.card_niche.items()}

    api_key = os.getenv("GROQ_API_KEY") if use_groq else None
    model = os.getenv("LABEL_MODEL", DEFAULT_LABEL_MODEL)
    labeller = GroqLabeller(output_dir / "groq_cache.jsonl", api_key, model)
    ideas = select_ideas(cards, n_ideas)
    log(f"building rows: {len(ideas)} ideas, {len(cards)} snapshot cards, groq={'on' if api_key else 'off'}")
    rows, stats = build_rows(ideas, store, labeller, trend_by_card, log=log)
    train, test = split_by_idea(rows)
    write_jsonl(output_dir / "train.jsonl", train)
    write_jsonl(output_dir / "test.jsonl", test)
    write_checklist(output_dir / "review_checklist.csv", test)

    info = {
        "generated_at": datetime.now(UTC).isoformat(),
        "snapshot_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "snapshot_cards": len(cards),
        "ideas": len({r["idea_id"] for r in rows}),
        "rows_total": len(rows),
        "train_rows": len(train),
        "test_rows": len(test),
        "train_ideas": len({r["idea_id"] for r in train}),
        "test_ideas": len({r["idea_id"] for r in test}),
        "split": f"80/20 by idea_id, seed {SEED}",
        "label_model": model if any(r["label"] for r in rows) else None,
        "labelled_rows": stats["labelled"],
        "unlabelled_rows": stats["unlabelled"],
        "dropped_invalid_labels": stats["dropped_invalid"],
        "groq_calls": labeller.calls,
        "groq_cache_hits": labeller.cache_hits,
        "human_checked_rows": 0,
        "notes": [
            "Ideas are real snapshot cards restated as student ideas; evidence is retrieved from the same "
            "snapshot (own card excluded) so every evidence id exists in the KB.",
            "Student profile and estimated hours per idea are SYNTHETIC (seeded) and only drive hours_ratio.",
            "Labels are DRAFTS from a hosted LLM using the rubric anchors; test rows are NOT human-checked "
            "until a human fills review_checklist.csv and runs --apply-review.",
        ],
    }
    card_path = output_dir / "dataset_card.json"
    card_path.write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8", newline="\n")
    log(json.dumps({k: v for k, v in info.items() if k != "notes"}, indent=2))
    return info


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ideas", type=int, default=100)
    p.add_argument("--out", type=Path, default=DATA_DIR)
    p.add_argument("--snapshot", type=Path, default=SNAPSHOT)
    p.add_argument("--no-groq", action="store_true", help="do not call Groq (cache only)")
    p.add_argument("--apply-review", action="store_true", help="copy human review from review_checklist.csv")
    args = p.parse_args(argv)
    if args.apply_review:
        print(json.dumps(apply_review(args.out), indent=2))
        return 0
    build_dataset(args.out, args.ideas, args.snapshot, use_groq=not args.no_groq)
    return 0


if __name__ == "__main__":
    sys.exit(main())
