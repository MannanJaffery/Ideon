"""C21: dataset builder uses real KB evidence ids, splits by idea, never sets human_checked itself."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

import pytest
from ideon_schemas import IdeaCard

from jobs.finetune import build_dataset as bd
from jobs.ingest.bulk_ingest import write_snapshot

TOPICS = [
    "kubernetes policy",
    "invoice freelancer",
    "recipe planner",
    "podcast notes",
    "resume tailor",
    "chess",
]


def _snapshot(path: Path) -> list[IdeaCard]:
    cards: list[IdeaCard] = []
    for src in bd.SOURCES:
        for i in range(24):
            topic = TOPICS[i % len(TOPICS)]
            cards.append(
                IdeaCard(
                    id=f"card_{src}_{i}",
                    name=f"{topic.title()} helper {src} {i}",
                    summary=f"A tool about {topic} for students number {i} on {src}",
                    problem=f"people hate manual {topic} work",
                    source=src,
                    url=f"https://example.com/{src}/{i}",
                    niche_tags=[topic.split()[0]],
                    published_at=f"2026-0{1 + i % 6}-10",
                    text=f"{topic} automation. "
                    + f"Detailed description of {topic} workflows and pain. " * 6,
                )
            )
    write_snapshot(path, cards)
    return cards


def _fake_label(self: bd.GroqLabeller, messages: list[dict[str, str]]) -> dict[str, Any] | None:
    first_id = messages[1]["content"].split("[")[1].split("]")[0]
    return {"score": 3.5, "confidence": 0.7, "evidence_ids": [first_id, "bogus#c9"], "reason": "draft"}


def test_build_dataset_with_labels(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snap = tmp_path / "cards.jsonl"
    _snapshot(snap)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(bd.GroqLabeller, "label", _fake_label)
    out = tmp_path / "data"
    info = bd.build_dataset(out, n_ideas=20, snapshot=snap, log=lambda _m: None)

    train = [json.loads(x) for x in (out / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    test = [json.loads(x) for x in (out / "test.jsonl").read_text(encoding="utf-8").splitlines()]
    assert info["rows_total"] == len(train) + len(test) == 20 * 6
    assert {r["idea_id"] for r in train}.isdisjoint({r["idea_id"] for r in test})  # split by idea
    assert 0.15 <= len({r["idea_id"] for r in test}) / 20 <= 0.25
    snapshot_ids = {c.id for c in bd.load_snapshot(snap)}
    for r in train + test:
        ev_ids = {e["evidence_id"] for e in r["evidence"]}
        assert r["label"]["evidence_ids"] and set(r["label"]["evidence_ids"]) <= ev_ids
        assert all(e["card_id"] in snapshot_ids and "#c" in e["evidence_id"] for e in r["evidence"])
        assert r["source_card_id"] not in {e["card_id"] for e in r["evidence"]}
        assert r["human_checked"] is False and r["label_source"].startswith("groq:")
        assert r["messages"][-1]["role"] == "assistant"
        assert "Rubric anchors" in r["messages"][0]["content"]
    assert info["human_checked_rows"] == 0 and info["label_model"]

    with (out / "review_checklist.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == len(test) and all(r["human_checked"] == "" and r["human_score"] == "" for r in rows)


def test_build_without_groq_leaves_label_null(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    snap = tmp_path / "cards.jsonl"
    _snapshot(snap)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    info = bd.build_dataset(tmp_path / "d", n_ideas=10, snapshot=snap, use_groq=False, log=lambda _m: None)
    rows = [json.loads(x) for x in (tmp_path / "d" / "train.jsonl").read_text(encoding="utf-8").splitlines()]
    assert info["unlabelled_rows"] == info["rows_total"] and info["label_model"] is None
    assert all(r["label"] is None and r["messages"][-1]["role"] == "user" for r in rows)


def test_apply_review_only_flags_rows_the_human_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snap = tmp_path / "cards.jsonl"
    _snapshot(snap)
    monkeypatch.setenv("GROQ_API_KEY", "test")
    monkeypatch.setattr(bd.GroqLabeller, "label", _fake_label)
    out = tmp_path / "data"
    bd.build_dataset(out, n_ideas=10, snapshot=snap, log=lambda _m: None)
    assert bd.apply_review(out)["human_checked"] == 0  # untouched checklist -> nothing flagged

    with (out / "review_checklist.csv").open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames or []
        rows = list(reader)
    rows[0].update(human_score="4.5", human_checked="yes")
    rows[1].update(human_score="", human_checked="yes")  # no score -> ignored
    rows[2].update(human_score="2", human_checked="")  # not confirmed -> ignored
    with (out / "review_checklist.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    res = bd.apply_review(out)
    assert res["human_checked"] == 1
    test = [json.loads(x) for x in (out / "test.jsonl").read_text(encoding="utf-8").splitlines()]
    flagged = [r for r in test if r["human_checked"]]
    assert len(flagged) == 1 and flagged[0]["label"]["score"] == 4.5 and flagged[0]["label_source"] == "human"


def test_groq_labeller_cache_roundtrip(tmp_path: Path) -> None:
    cache = tmp_path / "c.jsonl"
    lab = bd.GroqLabeller(cache, api_key=None, model="m")
    msgs = [{"role": "user", "content": "x"}]
    assert lab.label(msgs) is None  # no key, empty cache
    lab.cache[lab.key(msgs)] = {"score": 3}
    cache.write_text(json.dumps({"key": lab.key(msgs), "response": {"score": 3}}) + "\n", encoding="utf-8")
    again = bd.GroqLabeller(cache, api_key=None, model="m")
    assert again.label(msgs) == {"score": 3} and again.cache_hits == 1


def test_validate_label_rules() -> None:
    ids = {"a#c0", "b#c1"}
    assert bd.validate_label({"score": 3.7, "evidence_ids": ["a#c0", "x#c1"]}, ids) == {
        "score": 3.5,
        "confidence": 0.6,
        "evidence_ids": ["a#c0"],
        "reason": "No reason given.",
    }
    assert bd.validate_label({"score": 9, "evidence_ids": ["a#c0"]}, ids) is None
    assert bd.validate_label({"score": 3, "evidence_ids": ["zzz#c0"]}, ids) is None
    assert bd.validate_label(None, ids) is None
