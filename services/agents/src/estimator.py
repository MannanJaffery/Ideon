"""Build-hours estimator: LLM with a written rubric, sanity-bounded by a transparent rule-based heuristic.

Without a model (or after invalid output) the heuristic itself is returned as ``estimator-offline`` and is
labelled ``method: heuristic-v1`` - it is never presented as an LLM judgement.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from ideon_schemas import StudentProfile
from pydantic import BaseModel, Field

from . import llm
from .generators import _offline_call, system_prompt
from .llm import AgentCall, LLMOutputInvalid, LLMUnavailable
from .rails import sanitize_untrusted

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
MIN_HOURS, MAX_HOURS = 8.0, 1500.0
LOWER_FACTOR, UPPER_FACTOR = 0.4, 3.0  # LLM estimate must stay within [0.4x, 3x] of the heuristic


class EstimateOut(BaseModel):
    estimated_hours: float = Field(..., gt=0, le=10000)
    low: float = Field(..., gt=0, le=10000)
    high: float = Field(..., gt=0, le=10000)
    components: list[str] = Field(default_factory=list, max_length=12)
    confidence: Literal["low", "medium", "high"] = "medium"
    rationale: str = Field(..., min_length=5, max_length=500)


def heuristic_estimate(idea_text: str, scope_factor: float = 1.0) -> dict[str, Any]:
    text = f" {idea_text.lower()} "
    components = [name for name, cues in COMPONENT_CUES.items() if any(cue in text for cue in cues)]
    base = 30.0 + 20.0 * len(components) + sum(EXTRA_HOURS.get(c, 0.0) for c in components)
    hours = base * scope_factor
    words = len(idea_text.split())
    return {
        "estimated_hours": round(hours, 1),
        "low": round(hours * 0.7, 1),
        "high": round(hours * 1.6, 1),
        "method": "heuristic-v1",
        "confidence": "low" if (not components or words < 12) else "medium",
        "components": components,
        "scope_factor": scope_factor,
        "sanity_adjusted": False,
        "rationale": (
            f"30h base + 20h per component ({', '.join(components) or 'none detected'}) "
            "+ extras for ml/mobile/hardware"
            + (f", scaled x{scope_factor} for the student's scope answer." if scope_factor != 1.0 else ".")
        ),
    }


def apply_sanity_bounds(out: EstimateOut, heuristic_hours: float) -> tuple[dict[str, Any], bool]:
    """Clamp an LLM estimate to absolute bounds and [0.4x, 3x] of the heuristic -> (values, adjusted)."""
    lower = max(MIN_HOURS, LOWER_FACTOR * heuristic_hours)
    upper = min(MAX_HOURS, max(UPPER_FACTOR * heuristic_hours, heuristic_hours + 60.0))
    hours = min(max(out.estimated_hours, lower), upper)
    adjusted = abs(hours - out.estimated_hours) > 1e-9
    low = min(max(out.low, MIN_HOURS), hours)
    high = max(min(out.high, MAX_HOURS), hours)
    return {"estimated_hours": round(hours, 1), "low": round(low, 1), "high": round(high, 1)}, adjusted


async def run_estimator(
    idea_text: str, profile: StudentProfile, scope_factor: float = 1.0
) -> tuple[dict[str, Any], AgentCall]:
    clean_idea, _ = sanitize_untrusted(idea_text)
    heuristic = heuristic_estimate(clean_idea, scope_factor)
    payload = {
        "idea": clean_idea,
        "student_profile": {
            "skills": [sanitize_untrusted(s)[0] for s in profile.skills],
            "total_available_hours": profile.total_available_hours,
            "compute": profile.compute.value,
        },
    }
    reason = ""
    try:
        out, call = await llm.chat_json(
            agent="estimator",
            system=system_prompt("estimator_v1", EstimateOut),
            user=json.dumps(payload),
            model_cls=EstimateOut,
            max_tokens=500,
            temperature=0.1,
        )
        values, adjusted = apply_sanity_bounds(out, heuristic["estimated_hours"])
        estimate = {
            **values,
            "method": f"llm:{call.model}",
            "confidence": out.confidence,
            "components": out.components,
            "scope_factor": scope_factor,
            "sanity_adjusted": adjusted,
            "rationale": out.rationale + (" (clamped to sanity bounds)" if adjusted else ""),
            "heuristic_hours": heuristic["estimated_hours"],
        }
        call.message = f"Estimated {estimate['estimated_hours']:.0f}h ({estimate['method']})"
        return estimate, call
    except LLMUnavailable as exc:
        reason = str(exc)
    except LLMOutputInvalid as exc:
        reason = f"invalid model output: {exc}"
    llm.STATS["fallbacks"] += 1
    call = _offline_call(
        "estimator", reason, f"Heuristic estimate {heuristic['estimated_hours']:.0f}h (no LLM)", fallback=True
    )
    return heuristic, call
