"""Rubric loading and the shared scoring prompt (used by the scorer service, dataset builder and eval)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DIMENSIONS = ("demand_pain", "competition", "differentiation", "feasibility", "risk", "learning")
OUTPUT_SPEC = (
    '{"score": <0-5 in 0.5 steps>, "confidence": <0-1>, '
    '"evidence_ids": [<ids from EVIDENCE>], "reason": "<one sentence>"}'
)


def _candidate_dirs() -> list[Path]:
    here = Path(__file__).resolve()
    dirs = [Path(p) for p in [os.getenv("RUBRICS_DIR", "")] if p]
    dirs += [here.parents[1] / "rubrics", here.parents[3] / "rubrics", Path("rubrics")]
    return dirs


@lru_cache(maxsize=16)
def load_rubric(dimension: str) -> dict[str, Any]:
    """Load ``rubrics/<dimension>.yaml``; raises FileNotFoundError if no rubrics directory has it."""
    for d in _candidate_dirs():
        path = d / f"{dimension}.yaml"
        if path.exists():
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            return dict(data)
    raise FileNotFoundError(f"rubric for {dimension} not found in {[str(d) for d in _candidate_dirs()]}")


def anchors_text(dimension: str) -> str:
    anchors: dict[Any, str] = load_rubric(dimension).get("anchors", {})
    return "\n".join(f"{k}: {v}" for k, v in sorted(anchors.items(), key=lambda kv: -float(kv[0])))


def rubric_tag(dimension: str, rubric_version: str = "v3") -> str:
    return f"{dimension}@{rubric_version}"


def system_prompt(dimension: str, rubric_version: str = "v3") -> str:
    return (
        f"You are a strict scoring model for student startup ideas. Score the idea on {dimension} "
        f"(0-5, half-point steps) using rubric {rubric_tag(dimension, rubric_version)}.\n"
        f"Rubric anchors:\n{anchors_text(dimension)}\n"
        "Use ONLY the evidence given and cite evidence ids that appear in it. "
        f"Reply with JSON only: {OUTPUT_SPEC}"
    )


def user_prompt(
    idea_text: str,
    evidence: list[tuple[str, str, str]],
    features: dict[str, Any] | None = None,
    max_quote: int = 220,
) -> str:
    """``evidence`` is a list of (evidence_id, source, quote)."""
    lines = [f"IDEA: {idea_text.strip()[:600]}"]
    if features:
        lines.append("FEATURES: " + ", ".join(f"{k}={v}" for k, v in sorted(features.items())))
    lines.append("EVIDENCE:")
    for ev_id, source, quote in evidence:
        lines.append(f"[{ev_id}] ({source}) {' '.join(quote.split())[:max_quote]}")
    return "\n".join(lines)


def build_messages(
    dimension: str,
    idea_text: str,
    evidence: list[tuple[str, str, str]],
    features: dict[str, Any] | None = None,
    rubric_version: str = "v3",
) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": system_prompt(dimension, rubric_version)},
        {"role": "user", "content": user_prompt(idea_text, evidence, features)},
    ]
