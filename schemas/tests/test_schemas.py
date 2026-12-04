"""Tests for centralized Ideon Pydantic schemas."""

from ideon_schemas import (
    DimensionName,
    DimensionScore,
    EvidenceItem,
    GateStatus,
    GoalType,
    HardGates,
    IdeaCard,
    SensitivityResult,
    StabilityLabel,
    StudentProfile,
    TraceKind,
    TraceRecord,
    VerdictLabel,
    VerdictResult,
)


def test_student_profile_hours() -> None:
    profile = StudentProfile(
        user_id="u_12",
        skills=["python", "react"],
        hours_per_week=10,
        weeks_available=12,
        team_size=2,
        goal=GoalType.PORTFOLIO,
    )
    assert profile.total_available_hours == 240.0


def test_idea_card_and_evidence() -> None:
    card = IdeaCard(
        id="card_8f21",
        name="ExampleApp",
        summary="One line on what it does",
        source="hackernews",
        url="https://news.ycombinator.com/item?id=1",
        text="Export is slow for large datasets.",
    )
    ev = EvidenceItem(
        evidence_id="card_8f21#c2",
        card_id=card.id,
        quote="Export is slow",
        source="hackernews",
        url=card.url,
    )
    assert ev.card_id == "card_8f21"


def test_verdict_result_roundtrip() -> None:
    score = DimensionScore(
        dimension=DimensionName.DEMAND_PAIN,
        score=3.5,
        confidence=0.7,
        evidence_ids=["card_8f21#c2"],
        reason="Recurring complaint in card_8f21#c2",
        rubric_version="demand_pain@v3",
        model="scorer-lora@v2",
    )
    verdict = VerdictResult(
        idea_id="idea_5",
        version=1,
        run_id="run_90",
        verdict=VerdictLabel.GO,
        stability=StabilityLabel.STABLE,
        score=73.5,
        confidence=0.74,
        gates=HardGates(
            evidence=GateStatus.PASS,
            feasibility=GateStatus.PASS,
            risk=GateStatus.PASS,
            duplicate=GateStatus.PASS,
        ),
        weights={
            "demand_pain": 15,
            "competition": 15,
            "differentiation": 15,
            "feasibility": 25,
            "risk": 10,
            "learning": 20,
        },
        thresholds={"T_go": 70, "T_no": 50, "floor": 1.5},
        scores=[score],
        sensitivity=SensitivityResult(runs=14, flipped=0),
    )
    payload = verdict.model_dump_json()
    restored = VerdictResult.model_validate_json(payload)
    assert restored.verdict == VerdictLabel.GO


def test_trace_record() -> None:
    trace = TraceRecord(
        run_id="run_90",
        step_id=1,
        agent="demand_scorer",
        kind=TraceKind.LLM_CALL,
        tokens_in=500,
        tokens_out=120,
        cost_usd=0.0002,
        latency_ms=450,
    )
    assert trace.cache_hit is False
