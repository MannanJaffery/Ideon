"""Configuration loader for M11 Verdict Engine (YAML + ConfigMap env overrides)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_WEIGHTS: dict[str, dict[str, float]] = {
    "startup": {
        "demand_pain": 25.0,
        "competition": 20.0,
        "differentiation": 20.0,
        "feasibility": 15.0,
        "risk": 15.0,
        "learning": 5.0,
    },
    "portfolio": {
        "demand_pain": 15.0,
        "competition": 15.0,
        "differentiation": 15.0,
        "feasibility": 25.0,
        "risk": 10.0,
        "learning": 20.0,
    },
    "course_project": {
        "demand_pain": 10.0,
        "competition": 10.0,
        "differentiation": 15.0,
        "feasibility": 35.0,
        "risk": 10.0,
        "learning": 20.0,
    },
}


@dataclass(frozen=True)
class VerdictConfig:
    t_go: float = 70.0
    t_no: float = 50.0
    floor: float = 1.5
    min_confidence: float = 0.5
    min_evidence_sources: int = 3
    min_evidence_platforms: int = 2
    weight_delta_pct: float = 0.20
    score_delta: float = 1.0
    challenge_penalty: float = 0.5
    challenge_max_penalty: float = 1.0
    challenge_conf_penalty: float = 0.1
    engine_version: str = "m11@v1"
    rubric_bundle_version: str = "r1"
    profile_weights_version: str = "w1"
    weights_by_goal: dict[str, dict[str, float]] | None = None


def load_config(config_path: Path | None = None) -> VerdictConfig:
    path = config_path or Path(__file__).resolve().parents[3] / "rubrics" / "scoring_config.yaml"
    raw: dict[str, Any] = {}
    if path.exists():
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    thresholds = raw.get("thresholds", {})
    sensitivity = raw.get("sensitivity", {})
    challenge = raw.get("challenge", {})
    weights = raw.get("weights", DEFAULT_WEIGHTS)

    return VerdictConfig(
        t_go=float(os.getenv("T_GO", thresholds.get("T_go", 70.0))),
        t_no=float(os.getenv("T_NO", thresholds.get("T_no", 50.0))),
        floor=float(os.getenv("FLOOR", thresholds.get("floor", 1.5))),
        min_confidence=float(os.getenv("MIN_CONFIDENCE", thresholds.get("min_confidence", 0.5))),
        min_evidence_sources=int(
            os.getenv("MIN_EVIDENCE_SOURCES", thresholds.get("min_evidence_sources", 3))
        ),
        min_evidence_platforms=int(
            os.getenv("MIN_EVIDENCE_PLATFORMS", thresholds.get("min_evidence_platforms", 2))
        ),
        weight_delta_pct=float(sensitivity.get("weight_delta_pct", 0.20)),
        score_delta=float(sensitivity.get("score_delta", 1.0)),
        challenge_penalty=float(challenge.get("penalty_per_objection", 0.5)),
        challenge_max_penalty=float(challenge.get("max_penalty_per_dimension", 1.0)),
        challenge_conf_penalty=float(challenge.get("confidence_penalty", 0.1)),
        engine_version=os.getenv("ENGINE_VERSION", "m11@v1"),
        rubric_bundle_version=os.getenv("RUBRIC_BUNDLE_VERSION", "r1"),
        profile_weights_version=os.getenv("PROFILE_WEIGHTS_VERSION", "w1"),
        weights_by_goal=weights,
    )
