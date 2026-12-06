"""More M11 edges: what-if proposals, gate precedence/boundaries, abstention, challenge, determinism."""

from __future__ import annotations

from typing import Any

import pytest
from ideon_schemas import (
    DimensionName,
    DimensionScore,
    GateStatus,
    StabilityLabel,
    VerdictLabel,
)

from services.verdict.src.config import DEFAULT_WEIGHTS, VerdictConfig
from services.verdict.src.engine import (
    VerdictInput,
    compute_confidence,
    compute_weighted_score,
    evaluate_verdict,
)

from .test_verdict_edges import PROFILE, run, scores, with_one

D = DimensionName


def test_every_what_would_make_go_proposal_really_produces_go_when_applied() -> None:
    base: dict[DimensionName, float] = {d: 3.2 for d in DimensionName}  # 64.0 -> PIVOT
    res = run(base)
    assert res.verdict == VerdictLabel.PIVOT and res.what_would_make_go
    for proposal in res.what_would_make_go:
        assert proposal.dimension is not None and proposal.new_verdict == VerdictLabel.GO
        changed = {**base, proposal.dimension: base[proposal.dimension] + proposal.delta}
        applied = run(changed)
        assert applied.verdict == VerdictLabel.GO and applied.score == proposal.new_score


# ------------------------------------------------------------------ gates
@pytest.mark.parametrize(
    ("kwargs", "expected_reason_key"),
    [
        ({"n_sources": 2, "hours": 9999.0, "risk_blocker": "GDPR", "duplicate_product": "X"}, "evidence"),
        ({"hours": 9999.0, "risk_blocker": "GDPR", "duplicate_product": "X"}, "feasibility"),
        ({"risk_blocker": "GDPR", "duplicate_product": "X"}, "risk"),
        ({"duplicate_product": "Datadog"}, "duplicate"),
    ],
)
def test_gate_precedence_evidence_then_feasibility_then_risk_then_duplicate(
    kwargs: dict[str, Any], expected_reason_key: str
) -> None:
    res = run(with_one(4.0, D.DIFFERENTIATION, 2.0), **kwargs)
    assert res.gates.failure_reasons.keys() >= {expected_reason_key}
    assert res.reason == res.gates.failure_reasons[expected_reason_key]
    expected = VerdictLabel.INSUFFICIENT_EVIDENCE if expected_reason_key == "evidence" else VerdictLabel.NO_GO
    assert res.verdict == expected
    assert res.stability == StabilityLabel.STABLE and res.what_would_make_go == []
    assert res.sensitivity.runs == 0  # gate-decided verdicts skip the sensitivity analysis


def test_feasibility_gate_boundary_is_strictly_greater_than_available_hours() -> None:
    assert run(4.0, hours=240.0).gates.feasibility == GateStatus.PASS  # exactly the available hours
    failed = run(4.0, hours=240.1)
    assert failed.gates.feasibility == GateStatus.FAIL and failed.verdict == VerdictLabel.NO_GO


def test_evidence_gate_needs_both_enough_sources_and_enough_platforms() -> None:
    assert run(4.0, n_sources=3, n_platforms=2).gates.evidence == GateStatus.PASS
    assert run(4.0, n_sources=2, n_platforms=2).gates.evidence == GateStatus.FAIL
    assert run(4.0, n_sources=9, n_platforms=1).gates.evidence == GateStatus.FAIL


def test_duplicate_gate_only_blocks_below_three_on_differentiation() -> None:
    at_three = run(with_one(4.0, D.DIFFERENTIATION, 3.0), duplicate_product="X")
    assert at_three.gates.duplicate == GateStatus.PASS
    blocked = run(with_one(4.0, D.DIFFERENTIATION, 2.99), duplicate_product="X")
    assert blocked.gates.duplicate == GateStatus.FAIL and "X" in blocked.reason
    no_product = run(with_one(4.0, D.DIFFERENTIATION, 1.0))
    assert no_product.gates.duplicate == GateStatus.PASS  # no named product, no duplicate gate


# ------------------------------------------------------------------ abstention
def test_confidence_formula_and_the_exact_abstention_boundary() -> None:
    sc = scores(4.0, conf=0.5)
    assert compute_confidence(sc, n_sources=5) == 0.65  # 0.7 * 0.5 + 0.3 * 1.0
    assert compute_confidence(sc, n_sources=0) == 0.35
    assert compute_confidence([], n_sources=5) == 0.0
    exactly = run(4.0, VerdictConfig(min_confidence=0.65), conf=0.5, n_sources=5)
    assert exactly.confidence == 0.65 and exactly.verdict == VerdictLabel.GO  # == minimum is not below it
    below = run(4.0, VerdictConfig(min_confidence=0.66), conf=0.5, n_sources=5)
    assert below.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE and "abstaining" in below.reason
    assert below.sensitivity.runs == 0 and below.what_would_make_go == []


def test_all_scorers_abstaining_gives_insufficient_evidence_not_a_guess() -> None:
    sc = [
        DimensionScore(
            dimension=d,
            score=0.0,
            confidence=0.0,
            evidence_ids=[],
            reason="Abstaining: no evidence",
            rubric_version=f"{d.value}@v3",
            model="scorer-unavailable",
            abstained=True,
        )
        for d in DimensionName
    ]
    inp = VerdictInput(
        idea_id="i",
        run_id="r",
        version=1,
        profile=PROFILE,
        scores=sc,
        n_sources=5,
        n_platforms=2,
        estimated_hours=100,
    )
    res = evaluate_verdict(inp, VerdictConfig())
    assert res.verdict == VerdictLabel.INSUFFICIENT_EVIDENCE and res.score == 0.0
    assert res.confidence == pytest.approx(0.3)  # only the source-count term remains


# ------------------------------------------------------------------ challenge
def test_challenge_penalties_confidence_and_cap_behaviour() -> None:
    base = run(4.0)
    one = run(4.0, accepted_objections=["risk"])
    risk = next(s for s in one.scores if s.dimension == D.RISK)
    assert risk.score == 3.5 and risk.confidence == 0.7  # -0.5 score, -0.1 confidence
    assert one.score < base.score

    capped = run(4.0, accepted_objections=["risk"] * 5)
    risk5 = next(s for s in capped.scores if s.dimension == D.RISK)
    assert risk5.score == 3.0  # at most -1.0 per dimension
    assert risk5.confidence == pytest.approx(0.3)  # confidence has no cap: 0.8 - 5 * 0.1
    others = [s.score for s in capped.scores if s.dimension != D.RISK]
    assert others == [4.0] * 5  # other dimensions untouched


def test_challenge_floors_at_zero_ignores_unknown_dimensions_and_can_flip_the_verdict() -> None:
    low = run(with_one(4.0, D.COMPETITION, 0.3), accepted_objections=["competition", "competition"])
    assert next(s.score for s in low.scores if s.dimension == D.COMPETITION) == 0.0
    ignored = run(4.0, accepted_objections=["not_a_dimension"])
    assert [s.score for s in ignored.scores] == [4.0] * 6

    borderline = run(3.5)  # exactly T_go
    assert borderline.verdict == VerdictLabel.GO
    flipped = run(3.5, accepted_objections=["demand_pain"])  # -0.5 on a 15-weight dimension -> 68.5
    assert flipped.score == 68.5 and flipped.verdict == VerdictLabel.PIVOT


def test_engine_is_deterministic_and_does_not_mutate_its_inputs() -> None:
    sc = scores(with_one(3.6, D.RISK, 2.0))
    snapshot = [s.model_dump() for s in sc]
    inp = VerdictInput(
        idea_id="i",
        run_id="r",
        version=1,
        profile=PROFILE,
        scores=sc,
        n_sources=4,
        n_platforms=2,
        estimated_hours=80,
        accepted_objections=["risk"],
    )
    first = evaluate_verdict(inp, VerdictConfig()).model_dump()
    second = evaluate_verdict(inp, VerdictConfig()).model_dump()
    assert first == second
    assert [s.model_dump() for s in sc] == snapshot  # objections are applied to copies


def test_weighted_score_helper_matches_the_formula() -> None:
    weights = DEFAULT_WEIGHTS["startup"]
    vals = {d.value: 4.0 for d in DimensionName}
    assert compute_weighted_score(vals, weights) == 80.0
    assert compute_weighted_score({}, weights) == 0.0


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Known M11 limitation: compute_what_would_make_go stops at the first GO step per dimension, so the "
        "Section 5.4 stable proposal (competition 2.0 -> 3.0 = 73.5) is never offered; it proposes the "
        "borderline +0.5 steps instead."
    ),
)
def test_worked_example_what_would_make_go_offers_the_stable_competition_proposal() -> None:
    vals = {
        D.DEMAND_PAIN: 3.5,
        D.COMPETITION: 2.0,
        D.DIFFERENTIATION: 3.0,
        D.FEASIBILITY: 4.0,
        D.RISK: 3.5,
        D.LEARNING: 4.5,
    }
    proposals = run(vals).what_would_make_go
    assert any(p.dimension == D.COMPETITION and p.new_score == 73.5 for p in proposals)
