"""Additional M11 edge tests: exact thresholds, floor, sensitivity, gate precedence, abstention, challenge."""

from __future__ import annotations

import pytest
from ideon_schemas import (
    DimensionName,
    DimensionScore,
    GoalType,
    StabilityLabel,
    StudentProfile,
    VerdictLabel,
)

from services.verdict.src.config import DEFAULT_WEIGHTS, VerdictConfig
from services.verdict.src.engine import (
    VerdictInput,
    _redistribute_weights,
    evaluate_verdict,
)

D = DimensionName
PROFILE = StudentProfile(
    user_id="u",
    skills=["python"],
    hours_per_week=10,
    weeks_available=12,
    team_size=2,
    goal=GoalType.PORTFOLIO,
)  # 240 available hours; portfolio weights 15/15/15/25/10/20


def scores(values: dict[DimensionName, float] | float, conf: float = 0.8) -> list[DimensionScore]:
    vals: dict[DimensionName, float] = (
        {d: values for d in DimensionName} if isinstance(values, float) else values
    )
    return [
        DimensionScore(
            dimension=d,
            score=v,
            confidence=conf,
            evidence_ids=["card_1#c0"],
            reason="grounded",
            rubric_version=f"{d.value}@v3",
            model="scorer-test",
        )
        for d, v in vals.items()
    ]


def run(
    vals: dict[DimensionName, float] | float,
    cfg: VerdictConfig | None = None,
    *,
    conf: float = 0.8,
    n_sources: int = 5,
    n_platforms: int = 2,
    hours: float = 100.0,
    **extra: object,
):  # type: ignore[no-untyped-def]
    inp = VerdictInput(
        idea_id="idea",
        run_id="run",
        version=1,
        profile=PROFILE,
        scores=scores(vals, conf),
        n_sources=n_sources,
        n_platforms=n_platforms,
        estimated_hours=hours,
        **extra,  # type: ignore[arg-type]
    )
    return evaluate_verdict(inp, cfg or VerdictConfig())


def with_one(base: float, dim: DimensionName, value: float) -> dict[DimensionName, float]:
    return {**dict.fromkeys(DimensionName, base), dim: value}


# ------------------------------------------------------------------ exact thresholds
def test_score_exactly_on_t_go_is_go_and_just_above_the_threshold_is_pivot() -> None:
    res = run(3.5)  # portfolio: sum(weights) * 3.5 / 5 = exactly 70.0
    assert res.score == 70.0 and res.verdict == VerdictLabel.GO
    assert run(3.5, VerdictConfig(t_go=70.01)).verdict == VerdictLabel.PIVOT
    below = run(with_one(3.5, D.LEARNING, 3.45))  # 69.8
    assert below.score == 69.8 and below.verdict == VerdictLabel.PIVOT


def test_score_exactly_on_t_no_is_pivot_and_just_below_is_no_go() -> None:
    res = run(2.5)  # exactly 50.0
    assert res.score == 50.0 and res.verdict == VerdictLabel.PIVOT
    assert run(2.5, VerdictConfig(t_no=50.01)).verdict == VerdictLabel.NO_GO
    assert run(with_one(2.5, D.LEARNING, 2.45)).verdict == VerdictLabel.NO_GO  # 49.8


def test_thresholds_are_echoed_and_weights_always_sum_to_100() -> None:
    cfg = VerdictConfig(t_go=75.0, t_no=45.0, floor=2.0)
    res = run(4.0, cfg)
    assert res.thresholds == {"T_go": 75.0, "T_no": 45.0, "floor": 2.0}
    for goal, weights in DEFAULT_WEIGHTS.items():
        assert sum(weights.values()) == 100.0, goal


# ------------------------------------------------------------------ floor
def test_floor_is_a_strict_less_than_on_the_first_five_dimensions_only() -> None:
    at_floor = run(with_one(4.8, D.RISK, 1.5))
    assert at_floor.score >= 70 and at_floor.verdict == VerdictLabel.GO  # 1.5 is not below 1.5
    breach = run(with_one(4.8, D.RISK, 1.49))
    assert breach.verdict == VerdictLabel.PIVOT and breach.weakest_dimension == "risk"
    learning = run(with_one(4.8, D.LEARNING, 0.0))  # the sixth dimension has no floor
    assert learning.verdict == VerdictLabel.GO
    assert run(with_one(4.8, D.COMPETITION, 1.0), VerdictConfig(floor=0.5)).verdict == VerdictLabel.GO


# ------------------------------------------------------------------ sensitivity
def test_sensitivity_runs_fourteen_perturbations_and_reproduces_the_worked_example_flip() -> None:
    vals = {
        D.DEMAND_PAIN: 3.5,
        D.COMPETITION: 2.0,
        D.DIFFERENTIATION: 3.0,
        D.FEASIBILITY: 4.0,
        D.RISK: 3.5,
        D.LEARNING: 4.5,
    }
    res = run(vals)
    assert res.score == 70.5 and res.verdict == VerdictLabel.GO
    assert res.stability == StabilityLabel.BORDERLINE and res.sensitivity.runs == 14
    flips = " | ".join(res.sensitivity.flip_details)
    assert "weight(feasibility) -20% -> PIVOT (score=69.9)" in flips  # step 2 of the Section 5.4 example
    assert res.sensitivity.flipped == len(res.sensitivity.flip_details)


def test_a_verdict_far_from_every_boundary_is_stable_and_proposes_nothing() -> None:
    res = run(4.8)
    assert res.stability == StabilityLabel.STABLE and res.sensitivity.flipped == 0
    assert res.what_would_make_go == [] and res.verdict == VerdictLabel.GO


def test_least_confident_dimension_is_the_one_perturbed_by_one_point() -> None:
    sc = scores(3.5)
    sc[2] = sc[2].model_copy(update={"confidence": 0.55})  # differentiation: the least confident
    inp = VerdictInput(
        idea_id="i", run_id="r", version=1, profile=PROFILE, scores=sc,
        n_sources=5, n_platforms=2, estimated_hours=100,
    )  # fmt: skip
    res = evaluate_verdict(inp, VerdictConfig())
    assert any(d.startswith("score(differentiation) -1") for d in res.sensitivity.flip_details)
    assert not any(d.startswith("score(demand_pain)") for d in res.sensitivity.flip_details)


def test_weight_redistribution_preserves_the_total() -> None:
    w = DEFAULT_WEIGHTS["portfolio"]
    for dim in w:
        for pct in (0.2, -0.2):
            out = _redistribute_weights(w, dim, pct)
            assert sum(out.values()) == pytest.approx(100.0)
            assert out[dim] == pytest.approx(w[dim] * (1 + pct))
