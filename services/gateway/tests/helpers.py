"""Test helpers shared by gateway tests."""

from __future__ import annotations

from typing import Any

import jwt
from ideon_schemas import (
    DimensionName,
    DimensionScore,
    GateStatus,
    HardGates,
    SensitivityResult,
    StabilityLabel,
    VerdictLabel,
    VerdictResult,
)

from services.gateway.src.config import settings

WEIGHTS = {
    "demand_pain": 25,
    "competition": 20,
    "differentiation": 20,
    "feasibility": 15,
    "risk": 15,
    "learning": 5,
}


def make_verdict(
    idea_id: str,
    version: int = 1,
    run_id: str = "run_1",
    score: float = 76.0,
    dim_scores: dict[str, float] | None = None,
) -> VerdictResult:
    dim_scores = dim_scores or {d.value: 4.0 for d in DimensionName}
    return VerdictResult(
        idea_id=idea_id,
        version=version,
        run_id=run_id,
        verdict=VerdictLabel.GO,
        stability=StabilityLabel.STABLE,
        score=score,
        confidence=0.8,
        gates=HardGates(
            evidence=GateStatus.PASS,
            feasibility=GateStatus.PASS,
            risk=GateStatus.PASS,
            duplicate=GateStatus.PASS,
        ),
        weights={k: float(v) for k, v in WEIGHTS.items()},
        thresholds={"T_go": 70, "T_no": 50, "floor": 1.5},
        scores=[
            DimensionScore(
                dimension=DimensionName(name),
                score=val,
                confidence=0.8,
                evidence_ids=["card_1#c0"],
                reason="ok",
                rubric_version=f"{name}@v3",
                model="scorer-lora@v2",
            )
            for name, val in dim_scores.items()
        ],
        sensitivity=SensitivityResult(runs=14, flipped=0),
        versions={"engine": "m11@v1", "rubrics": "r1", "profile_weights": "w1"},
    )


def user_id_from_headers(headers: dict[str, str]) -> str:
    token = headers["Authorization"].split()[1]
    payload: dict[str, Any] = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    return str(payload["sub"])
