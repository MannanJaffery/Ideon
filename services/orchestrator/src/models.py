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
    error: str | None = None
    payload: dict[str, Any] | None = None
    # Per-model token usage reported by a service (model -> {"tokens_in": n, "tokens_out": n}).
    usage_models: dict[str, dict[str, int]] = field(default_factory=dict)


@dataclass
class StepResult:
    output: dict[str, Any]
    calls: list[Call] = field(default_factory=list)


class StepFailure(Exception):
    """A critical step failed after retries; the run is marked failed."""


class InputBlocked(StepFailure):
    """The input guardrail blocked user-authored text (prompt-injection attempt)."""


class RunCancelled(Exception):
    """Raised inside a workflow when cancellation was requested."""


class WaitApproval(Exception):
    """The next step would exceed a run budget; the run pauses until a human approves or declines."""

    def __init__(self, step: str, pending: dict[str, Any]) -> None:
        super().__init__(pending.get("reason", "approval required"))
        self.step = step
        self.pending = pending


class WaitClarification(Exception):
    """An unknown that could change the verdict needs a human answer before the run can continue."""

    def __init__(self, question: dict[str, Any]) -> None:
        super().__init__(question.get("question", "clarification required"))
        self.question = question
