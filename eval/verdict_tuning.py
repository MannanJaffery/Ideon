"""M11 Verdict Engine tuning & before/after confusion matrix on a labelled set (Guide Section 10)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Any

from ideon_schemas import DimensionName, DimensionScore, GoalType, StudentProfile

from services.verdict.src.config import VerdictConfig
from services.verdict.src.engine import VerdictInput, evaluate_verdict


def _make_item(
    idea_id: str,
    human_label: str,
    scores_dict: dict[DimensionName, float],
    n_sources: int = 5,
    n_platforms: int = 2,
    est_hours: float = 80.0,
) -> tuple[str, VerdictInput]:
    profile = StudentProfile(
        user_id="tune_u",
        skills=["python", "react"],
        hours_per_week=10,
        weeks_available=12,
        team_size=2,
        goal=GoalType.PORTFOLIO,
    )
    scores = [
        DimensionScore(
            dimension=d,
            score=val,
            confidence=0.85,
            evidence_ids=["card_1#c0"],
            reason="Labelled tuning example",
            rubric_version=f"{d.value}@v3",
            model="human-labelled",
        )
        for d, val in scores_dict.items()
    ]
    return human_label, VerdictInput(
        idea_id=idea_id,
        run_id=f"tune_{idea_id}",
        version=1,
        profile=profile,
        scores=scores,
        n_sources=n_sources,
        n_platforms=n_platforms,
        estimated_hours=est_hours,
    )


LABELLED_SET = [
    _make_item("L1", "GO", dict.fromkeys(DimensionName, 4.2)),
    _make_item("L2", "GO", dict.fromkeys(DimensionName, 3.8)),
    _make_item("L3", "PIVOT", {**dict.fromkeys(DimensionName, 3.5), DimensionName.COMPETITION: 1.5}),
    _make_item("L4", "PIVOT", {**dict.fromkeys(DimensionName, 3.3), DimensionName.DIFFERENTIATION: 2.0}),
    _make_item("L5", "NO-GO", {**dict.fromkeys(DimensionName, 2.2), DimensionName.RISK: 1.2}),
    _make_item("L6", "NO-GO", dict.fromkeys(DimensionName, 2.0)),
    _make_item("L7", "INSUFFICIENT_EVIDENCE", dict.fromkeys(DimensionName, 4.0), n_sources=2, n_platforms=1),
    _make_item("L8", "NO-GO", dict.fromkeys(DimensionName, 4.0), est_hours=300.0),
]


def run_confusion(cfg: VerdictConfig) -> dict[str, Any]:
    matrix: Counter[tuple[str, str]] = Counter()
    false_go_on_nogo = 0
    correct = 0
    for human, inp in LABELLED_SET:
        pred = evaluate_verdict(inp, cfg).verdict.value
        matrix[(human, pred)] += 1
        if pred == human:
            correct += 1
        if human == "NO-GO" and pred == "GO":
            false_go_on_nogo += 1
    return {
        "accuracy": round(correct / len(LABELLED_SET), 3),
        "false_go_on_nogo": false_go_on_nogo,
        "matrix": {f"{h}->{p}": c for (h, p), c in matrix.items()},
    }


if __name__ == "__main__":
    baseline = run_confusion(VerdictConfig(t_go=65.0, t_no=45.0, floor=1.0))
    tuned = run_confusion(VerdictConfig(t_go=70.0, t_no=50.0, floor=1.5))
    out = {"before": baseline, "after": tuned}
    Path("eval/results/verdict_tuning.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))
