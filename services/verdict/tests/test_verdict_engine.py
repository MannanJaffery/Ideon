"""Unit tests for M11 Verdict Engine (gates, thresholds, sensitivity, challenge, what-if)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from ideon_schemas import (
    DimensionName,
    DimensionScore,
    GateStatus,
    GoalType,
    StabilityLabel,
    StudentProfile,
    VerdictLabel,
)

from services.verdict.src.config import VerdictConfig
from services.verdict.src.engine import VerdictInput, evaluate_verdict
from services.verdict.src.main import app


def _make_profile(
    goal: GoalType = GoalType.PORTFOLIO, hours: float = 10.0, weeks: int = 12
) -> StudentProfile:
    return StudentProfile(
        user_id="u_12",
        skills=["python", "react"],
        hours_per_week=hours,
        weeks_available=weeks,
        team_size=2,
        goal=goal,
    )


def _make_scores(vals: dict[DimensionName, float], conf: float = 0.8) -> list[DimensionScore]:
    return [
        DimensionScore(
            dimension=dim,
            score=val,
            confidence=conf,
            evidence_ids=["card_1#c0"],
            reason=f"Evidence for {dim.value}",
            rubric_version=f"{dim.value}@v3",
            model="scorer-lora@v2",
        )
        for dim, val in vals.items()
    ]


def test_section_5_4_worked_example() -> None:
    """Verify the exact worked example from Project.pdf Section 5.4."""
    scores = _make_scores(
        {
            DimensionName.DEMAND_PAIN: 3.5,
            DimensionName.COMPETITION: 2.0,
            DimensionName.DIFFERENTIATION: 3.0,
            DimensionName.FEASIBILITY: 4.0,
            DimensionName.RISK: 3.5,
            DimensionName.LEARNING: 4.5,
        },
        conf=0.8,
    )
    inp = VerdictInput(
        idea_id="idea_5",
        run_id="run_90",
        version=1,
        profile=_make_profile(GoalType.PORTFOLIO),
        scores=scores,
        n_sources=5,
        n_platforms=2,
        estimated_hours=120.0,
    )
    res = evaluate_verdict(inp, VerdictConfig())
    assert res.score == 70.5
    assert res.verdict == VerdictLabel.GO
    assert res.stability == StabilityLabel.BORDERLINE
    assert res.sensitivity.runs == 14
    assert res.sensitivity.flipped > 0
    assert any(p.dimension == DimensionName.COMPETITION for p in res.what_would_make_go)


def test_evidence_gate_failure() -> None:
    scores = _make_scores(dict.fromkeys(DimensionName, 4.5))
    inp = VerdictInput(
        idea_id="idea_1",
        run_id="run_1",
        version=1,
        profile=_make_profile(),
        scores=scores,
        n_sources=2,
        n_platforms=1,
        estimated_hours=40.0,
    )
    res = evaluate_verdict(inp, VerdictConfig())
    assert res.gates.evidence == GateStatus.FAIL
    assert res.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE


def test_feasibility_gate_failure() -> None:
    scores = _make_scores(dict.fromkeys(DimensionName, 4.5))
    inp = VerdictInput(
        idea_id="idea_2",
        run_id="run_2",
        version=1,
        profile=_make_profile(hours=5.0, weeks=4),
        scores=scores,
        n_sources=4,
        n_platforms=2,
        estimated_hours=200.0,
    )
    res = evaluate_verdict(inp, VerdictConfig())
    assert res.gates.feasibility == GateStatus.FAIL
    assert res.verdict == VerdictLabel.NO_GO


def test_duplicate_gate_respects_differentiation_threshold() -> None:
    low_diff = _make_scores({**dict.fromkeys(DimensionName, 4.0), DimensionName.DIFFERENTIATION: 2.5})
    inp_fail = VerdictInput(
        idea_id="idea_3",
        run_id="run_3",
        version=1,
        profile=_make_profile(),
        scores=low_diff,
        n_sources=4,
        n_platforms=2,
        estimated_hours=40.0,
        duplicate_product="NotionClone",
    )
    assert evaluate_verdict(inp_fail, VerdictConfig()).verdict == VerdictLabel.NO_GO

    high_diff = _make_scores({**dict.fromkeys(DimensionName, 4.0), DimensionName.DIFFERENTIATION: 3.0})
    inp_pass = VerdictInput(
        idea_id="idea_3",
        run_id="run_3",
        version=1,
        profile=_make_profile(),
        scores=high_diff,
        n_sources=4,
        n_platforms=2,
        estimated_hours=40.0,
        duplicate_product="NotionClone",
    )
    assert evaluate_verdict(inp_pass, VerdictConfig()).gates.duplicate == GateStatus.PASS


def test_floor_breach_triggers_pivot() -> None:
    scores = _make_scores({**dict.fromkeys(DimensionName, 4.8), DimensionName.RISK: 1.0})
    inp = VerdictInput(
        idea_id="idea_4",
        run_id="run_4",
        version=1,
        profile=_make_profile(),
        scores=scores,
        n_sources=5,
        n_platforms=3,
        estimated_hours=40.0,
    )
    res = evaluate_verdict(inp, VerdictConfig())
    assert res.score >= 70.0
    assert res.verdict == VerdictLabel.PIVOT
    assert res.weakest_dimension == "risk"


def test_low_confidence_abstains() -> None:
    scores = _make_scores(dict.fromkeys(DimensionName, 4.0), conf=0.2)
    inp = VerdictInput(
        idea_id="idea_6",
        run_id="run_6",
        version=1,
        profile=_make_profile(),
        scores=scores,
        n_sources=3,
        n_platforms=2,
        estimated_hours=40.0,
    )
    res = evaluate_verdict(inp, VerdictConfig())
    assert res.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE


def test_challenge_penalty_capped_at_one() -> None:
    scores = _make_scores(dict.fromkeys(DimensionName, 4.0), conf=0.8)
    inp = VerdictInput(
        idea_id="idea_7",
        run_id="run_7",
        version=1,
        profile=_make_profile(),
        scores=scores,
        n_sources=5,
        n_platforms=2,
        estimated_hours=40.0,
        accepted_objections=["competition", "competition", "competition"],
    )
    res = evaluate_verdict(inp, VerdictConfig())
    comp = next(s for s in res.scores if s.dimension == DimensionName.COMPETITION)
    assert comp.score == 3.0
    assert comp.confidence == 0.5


def test_verdict_fastapi_endpoints() -> None:
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert client.get("/ready").status_code == 200
    payload = {
        "idea_id": "idea_api",
        "run_id": "run_api",
        "profile": _make_profile().model_dump(),
        "scores": [s.model_dump() for s in _make_scores(dict.fromkeys(DimensionName, 4.2))],
        "n_sources": 5,
        "n_platforms": 2,
        "estimated_hours": 50.0,
    }
    resp = client.post("/verdict", json=payload)
    assert resp.status_code == 200
    assert resp.json()["verdict"] == "GO"
