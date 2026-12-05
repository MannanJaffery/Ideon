"""C7: M9 scorer groups (parallel), computed features, abstention instead of invented scores."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from ideon_schemas import DimensionName, EvidenceItem, GoalType, StudentProfile

from services.agents.src import scoring
from services.agents.src.features import (
    competitors,
    compute_features,
    skill_match,
    trend_growth,
)
from services.agents.src.main import app

from .conftest import PROFILE, evidence

NICHES = [
    {"name": "devtools", "size": 20, "trend_slope": 1.5, "trend_status": "rising"},
    {"name": "fintech", "size": 9, "trend_slope": -0.2, "trend_status": "flat"},
]
IDEA = "A devtools dashboard in react and python that summarises noisy CI logs for student teams."


# ------------------------------------------------------------------ features
def test_features_are_computed_from_evidence_niches_and_profile() -> None:
    feats = compute_features(
        idea_text=IDEA, profile=PROFILE, evidence=evidence(), estimated_hours=50.0, niches=NICHES
    )
    demand = feats["demand_pain"]
    assert demand["n_sources"] == 4 and demand["n_platforms"] == 2
    assert demand["complaint_count"] == 4  # all four quotes contain complaint cues
    assert demand["trend_growth"] == 1.5 and demand["trend_status"] == "rising"  # 'devtools' in idea text
    comp = feats["competition_differentiation"]
    assert int(comp["competitor_count"]) >= 2  # two quotes talk about alternatives/open source/existing tools
    feasibility = feats["feasibility"]
    assert feasibility["hours_ratio"] == 0.5 and feasibility["available_hours"] == 100.0
    assert feasibility["skill_match"] == 1.0  # react + python both in the profile
    assert feats["risk"]["risk_flag_count"] == 0
    assert feats["learning"]["skill_gap_count"] == 0


def test_skill_match_trend_and_risk_edge_cases() -> None:
    match, required, missing = skill_match("A kubernetes operator written in rust with python glue", PROFILE)
    assert required == ["python", "rust", "kubernetes"] or set(required) == {"python", "rust", "kubernetes"}
    assert set(missing) == {"rust", "kubernetes"} and match == pytest.approx(0.33, abs=0.01)
    assert skill_match("A tool for people", PROFILE)[0] == 0.5  # nothing detectable -> neutral
    assert trend_growth("unrelated text", [], NICHES) == (0.0, "unmatched")
    assert trend_growth("fintech app", [], NICHES) == (-0.2, "flat")

    risky = compute_features(
        idea_text="Scrape personal data from social media and process payment details",
        profile=PROFILE,
        evidence=evidence(),
        estimated_hours=40,
        niches=[],
    )
    assert int(risky["risk"]["risk_flag_count"]) >= 3 and "scrape" in str(risky["risk"]["risk_terms"])
    assert risky["demand_pain"]["trend_growth"] == 0.0


def test_competitor_names_come_from_incumbent_evidence_only() -> None:
    ev = [
        EvidenceItem(
            evidence_id="c1#c0",
            card_id="c1",
            quote="Teams switched to Datadog, an existing tool that already covers log search.",
            source="hackernews",
            url="https://x/1",
        ),
        EvidenceItem(
            evidence_id="c2#c0",
            card_id="c2",
            quote="Nobody uses Jenkins plugins for this because the UI is slow.",
            source="reddit",
            url="https://x/2",
        ),
    ]
    count, names = competitors(ev)
    assert names == ["Datadog"] and count == 1  # Jenkins is not in an incumbent/alternative context


def test_profile_with_missing_skills_raises_learning_gap() -> None:
    profile = StudentProfile(
        user_id="u", skills=["python"], hours_per_week=5, weeks_available=4, goal=GoalType.COURSE_PROJECT
    )
    feats = compute_features(
        idea_text="A pytorch and kubernetes thing",
        profile=profile,
        evidence=[],
        estimated_hours=500,
        niches=[],
    )
    assert feats["learning"]["skill_gap_count"] == 2
    assert feats["feasibility"]["hours_ratio"] == 25.0  # 500h / (5*4*1)


# ------------------------------------------------------------------ scorer groups
class ScorerMock:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.in_flight = 0
        self.max_in_flight = 0
        self.behaviour: dict[str, Any] = {}

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/niches":
            return httpx.Response(200, json=NICHES)
        body = json.loads(request.content)
        self.requests.append(body)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(0.05)  # lets parallel groups overlap
            dim = body["dimension"]
            special = self.behaviour.get(dim)
            if callable(special):
                return special(body)  # type: ignore[no-any-return]
            ids = [e["evidence_id"] for e in body["evidence"][:2]]
            return httpx.Response(
                200,
                json={
                    "dimension": dim,
                    "score": 4.0,
                    "confidence": 0.8,
                    "evidence_ids": ids,
                    "features": body["features"],
                    "reason": f"grounded in {ids}",
                    "rubric_version": body["rubric_version"],
                    "model": "scorer-test@1",
                },
            )
        finally:
            self.in_flight -= 1


@pytest.fixture()
def scorer(monkeypatch: pytest.MonkeyPatch) -> ScorerMock:
    mock = ScorerMock()

    def client(timeout: float = 15.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(mock.handle))

    monkeypatch.setattr(scoring, "scorer_client", client)
    return mock


async def run_all(**overrides: Any) -> dict[str, Any]:
    args: dict[str, Any] = {
        "idea_text": IDEA,
        "profile": PROFILE,
        "evidence": evidence(),
        "estimated_hours": 50.0,
        "niches": NICHES,
    }
    args.update(overrides)
    return await scoring.score_all(**args)


async def test_all_six_dimensions_scored_by_five_groups_in_parallel(scorer: ScorerMock) -> None:
    out = await run_all()
    scores = out["scores"]
    assert [s["dimension"] for s in scores] == [d.value for d in DimensionName]
    assert all(not s["abstained"] and s["evidence_ids"] for s in scores)
    assert scorer.max_in_flight >= 5  # demand, competition+differentiation, feasibility, risk, learning
    assert len(scorer.requests) == 6 and out["errors"] == []
    by_dim = {r["dimension"]: r for r in scorer.requests}
    assert by_dim["demand_pain"]["features"]["trend_growth"] == 1.5
    assert "complaint_count" in by_dim["demand_pain"]["features"]
    assert "competitor_count" in by_dim["competition"]["features"]
    assert by_dim["differentiation"]["features"] == by_dim["competition"]["features"]
    assert by_dim["feasibility"]["features"]["hours_ratio"] == 0.5
    assert "skill_match" in by_dim["feasibility"]["features"]
    assert "risk_flag_count" in by_dim["risk"]["features"]
    assert "skill_gap_count" in by_dim["learning"]["features"]
    assert by_dim["demand_pain"]["rubric_version"] == "v3"  # read from rubrics/demand_pain.yaml
    assert set(out["features"]) == set(scoring.GROUPS)
    assert {c["agent"] for c in out["calls"]} == {f"scorer.{d.value}" for d in DimensionName}


async def test_scorer_failure_abstains_with_confidence_zero_not_a_constant(scorer: ScorerMock) -> None:
    scorer.behaviour["risk"] = lambda body: httpx.Response(500, json={"detail": "model down"})
    out = await run_all()

    risk = next(s for s in out["scores"] if s["dimension"] == "risk")
    assert risk["abstained"] is True and risk["confidence"] == 0.0 and risk["score"] == 0.0
    assert risk["evidence_ids"] == [] and risk["model"] == "scorer-unavailable"
    assert "scorer HTTP 500" in risk["reason"]
    assert out["errors"] == [{"dimension": "scorer.risk", "error": "scorer HTTP 500"}]
    failed = next(c for c in out["calls"] if c["agent"] == "scorer.risk")
    assert failed["error"] == "scorer HTTP 500"
    assert sum(1 for s in out["scores"] if s["abstained"]) == 1  # other dimensions unaffected
    assert not any(s["score"] == 3.5 for s in out["scores"])
    assert len([r for r in scorer.requests if r["dimension"] == "risk"]) == 2  # 5xx retried once


async def test_scorer_client_errors_are_not_retried_and_transport_errors_abstain(
    scorer: ScorerMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    scorer.behaviour["learning"] = lambda body: httpx.Response(422, json={"detail": "bad"})
    out = await run_all()
    assert len([r for r in scorer.requests if r["dimension"] == "learning"]) == 1

    def exploding(timeout: float = 15.0) -> httpx.AsyncClient:
        def boom(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("refused")

        return httpx.AsyncClient(transport=httpx.MockTransport(boom))

    monkeypatch.setattr(scoring, "scorer_client", exploding)
    down = await run_all(niches=[])
    assert all(s["abstained"] and s["confidence"] == 0.0 for s in down["scores"])
    assert len(down["errors"]) == 6 and "ConnectError" in down["errors"][0]["error"]
    assert out["errors"][0]["error"] == "scorer HTTP 422"


async def test_scores_without_real_citations_abstain_and_fabricated_ids_are_removed(
    scorer: ScorerMock,
) -> None:
    def invented(body: dict[str, Any]) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "dimension": body["dimension"],
                "score": 4.5,
                "confidence": 0.9,
                "evidence_ids": ["card_999#c0"],
                "features": {},
                "reason": "looks great",
                "rubric_version": body["rubric_version"],
                "model": "scorer-test@1",
            },
        )

    def mixed(body: dict[str, Any]) -> httpx.Response:
        resp = invented(body).json()
        resp["evidence_ids"] = ["card_999#c0", "card_1#c0"]
        return httpx.Response(200, json=resp)

    scorer.behaviour["demand_pain"] = invented
    scorer.behaviour["competition"] = mixed
    out = await run_all()
    demand = next(s for s in out["scores"] if s["dimension"] == "demand_pain")
    assert demand["abstained"] and demand["confidence"] == 0.0 and "no real evidence ids" in demand["reason"]
    competition = next(s for s in out["scores"] if s["dimension"] == "competition")
    assert competition["evidence_ids"] == ["card_1#c0"] and not competition["abstained"]


async def test_no_evidence_means_every_dimension_abstains_without_calling_the_scorer(
    scorer: ScorerMock,
) -> None:
    out = await run_all(evidence=[])
    assert scorer.requests == []
    assert all(s["abstained"] and s["confidence"] == 0.0 and s["evidence_ids"] == [] for s in out["scores"])
    assert out["errors"] == []  # abstaining for lack of evidence is not an error


async def test_niches_are_fetched_from_the_kb_when_not_supplied(scorer: ScorerMock) -> None:
    out = await run_all(niches=None)
    assert out["features"]["demand_pain"]["trend_growth"] == 1.5


def test_score_all_endpoint_shape(monkeypatch: pytest.MonkeyPatch, scorer: ScorerMock) -> None:
    client = TestClient(app)
    resp = client.post(
        "/score-all",
        json={
            "idea_text": IDEA,
            "profile": PROFILE.model_dump(mode="json"),
            "evidence": [e.model_dump(mode="json") for e in evidence()],
            "estimated_hours": 50,
            "niches": NICHES,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert set(data) == {"scores", "features", "calls", "errors", "usage"}
    assert len(data["scores"]) == 6
    assert client.post("/score-all", json={"idea_text": IDEA}).status_code == 422


async def test_dimension_subset_scores_only_the_affected_groups(scorer: ScorerMock) -> None:
    out = await run_all(dimensions=[DimensionName.RISK])
    assert [s["dimension"] for s in out["scores"]] == ["risk"]
    assert [r["dimension"] for r in scorer.requests] == ["risk"]

    scorer.requests.clear()
    pair = await run_all(dimensions=[DimensionName.DIFFERENTIATION])  # shares a group with competition
    assert [s["dimension"] for s in pair["scores"]] == ["competition", "differentiation"]
    assert sorted(r["dimension"] for r in scorer.requests) == ["competition", "differentiation"]
