"""Small value types shared by the engine and the pipeline steps."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Call:
    """One measured downstream interaction (tool, LLM or decision) inside a step."""

    kind: str  # "tool_call" | "llm_call" | "decision"
    agent: str
    message: str
    tool: str | None = None
    model: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    pages: int = 0
    cache_hit: bool = False
    stage: str | None = None  # overrides the step stage for this call (e.g. "stability")
    fallback: bool = False
    payload: dict[str, Any] | None = None


@dataclass
class StepResult:
    output: dict[str, Any]
    calls: list[Call] = field(default_factory=list)


class StepFailure(Exception):
    """A critical step failed after retries; the run is marked failed."""


class RunCancelled(Exception):
    """Raised inside a workflow when cancellation was requested."""
