"""Last-resort build-hours heuristic used by the orchestrator when the Agents estimator is unreachable.

This is a transparent rule-based estimate (never presented as a model): MVP hours grow with the number of
distinct components the idea text mentions.
"""

from __future__ import annotations

from typing import Any

COMPONENT_CUES: dict[str, tuple[str, ...]] = {
    "frontend": ("web app", "dashboard", "website", "frontend", "react", "ui "),
    "backend": ("api", "backend", "server", "service"),
    "data": ("database", "scrap", "crawl", "pipeline", "etl", "dataset"),
    "ml": ("machine learning", " ml ", "model", "llm", "gpt", "classif", "predict", "recommend", "nlp"),
    "mobile": ("mobile", "android", "ios"),
    "integrations": ("integrat", "slack", "github", "plugin", "extension", "oauth"),
    "realtime": ("real-time", "realtime", "stream", "websocket"),
    "hardware": ("hardware", "iot", "sensor", "robot"),
}
EXTRA_HOURS = {"ml": 40.0, "mobile": 30.0, "hardware": 60.0}


def heuristic_estimate(idea_text: str, scope_factor: float = 1.0) -> dict[str, Any]:
    text = f" {idea_text.lower()} "
    components = [name for name, cues in COMPONENT_CUES.items() if any(cue in text for cue in cues)]
    hours = (30.0 + 20.0 * len(components) + sum(EXTRA_HOURS.get(c, 0.0) for c in components)) * scope_factor
    words = len(idea_text.split())
    return {
        "estimated_hours": round(hours, 1),
        "low": round(hours * 0.7, 1),
        "high": round(hours * 1.6, 1),
        "method": "heuristic-v1",
        "confidence": "low" if (not components or words < 12) else "medium",
        "components": components,
        "scope_factor": scope_factor,
        "rationale": (
            f"30h base + 20h per component ({', '.join(components) or 'none detected'}) "
            "+ extras for ml/mobile/hardware"
            + (f", scaled x{scope_factor} for the student's scope answer." if scope_factor != 1.0 else ".")
        ),
    }
