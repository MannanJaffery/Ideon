"""Goal -> dimension weights (mirrors the verdict engine config in rubrics/scoring_config.yaml)."""

from __future__ import annotations

from typing import Any

import yaml

from .assets import assets_root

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


def weights_for_goal(goal: str) -> tuple[dict[str, float], str]:
    """Return (weights, source). Reads rubrics/scoring_config.yaml when present, else built-in defaults."""
    root = assets_root()
    path = root / "rubrics" / "scoring_config.yaml"
    if path.exists():
        raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        table = raw.get("weights") or {}
        if goal in table:
            return {k: float(v) for k, v in table[goal].items()}, "rubrics/scoring_config.yaml"
    return dict(DEFAULT_WEIGHTS[goal]), "defaults"
