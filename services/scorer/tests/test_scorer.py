"""Tests for M10 Scoring Model service."""

from __future__ import annotations

from fastapi.testclient import TestClient

from services.scorer.src.main import app

client = TestClient(app)


def test_scorer_with_evidence() -> None:
    resp = client.post(
        "/score",
        json={
            "dimension": "demand_pain",
            "rubric_version": "v3",
            "idea_text": "Kubernetes NetworkPolicy visualizer",
            "evidence": [
                {
                    "evidence_id": "card_1#c0",
                    "card_id": "card_1",
                    "quote": "Debugging egress NetworkPolicies is painful.",
                    "source": "hackernews",
                    "url": "https://news.ycombinator.com/item?id=1",
                }
            ],
            "features": {"n_sources": 1},
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["abstained"] is False
    assert data["evidence_ids"] == ["card_1#c0"]


def test_scorer_abstains_without_evidence() -> None:
    resp = client.post(
        "/score",
        json={
            "dimension": "demand_pain",
            "rubric_version": "v3",
            "idea_text": "No evidence idea",
            "evidence": [],
        },
    )
    assert resp.status_code == 200
    assert resp.json()["abstained"] is True
