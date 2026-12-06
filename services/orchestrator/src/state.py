"""Run state machine: RunStatus, allowed transitions, RunState (serialisable) and event helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class RunStatus(StrEnum):
    RUNNING = "running"
    WAITING_CLARIFICATION = "waiting_clarification"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    FAILED = "failed"
    DECLINED = "declined"
    CANCELLED = "cancelled"


TERMINAL_STATUSES = frozenset(
    {RunStatus.COMPLETED, RunStatus.FAILED, RunStatus.DECLINED, RunStatus.CANCELLED}
)

ALLOWED_TRANSITIONS: dict[RunStatus, frozenset[RunStatus]] = {
    RunStatus.RUNNING: frozenset(
        {
            RunStatus.WAITING_CLARIFICATION,
            RunStatus.WAITING_APPROVAL,
            RunStatus.COMPLETED,
            RunStatus.FAILED,
            RunStatus.CANCELLED,
        }
    ),
    RunStatus.WAITING_CLARIFICATION: frozenset({RunStatus.RUNNING, RunStatus.CANCELLED, RunStatus.FAILED}),
    RunStatus.WAITING_APPROVAL: frozenset(
        {RunStatus.RUNNING, RunStatus.DECLINED, RunStatus.CANCELLED, RunStatus.FAILED}
    ),
    RunStatus.COMPLETED: frozenset(),
    RunStatus.FAILED: frozenset(),
    RunStatus.DECLINED: frozenset(),
    RunStatus.CANCELLED: frozenset(),
}

EVENT_TYPES = (
    "stage",
    "tool_call",
    "llm_call",
    "decision",
    "clarify",
    "approval",
    "result",
    "error",
    "done",
)


class InvalidTransition(Exception):
    """Raised when a status change is not allowed by ALLOWED_TRANSITIONS."""

    def __init__(self, current: RunStatus, target: RunStatus) -> None:
        super().__init__(f"Invalid run transition {current.value} -> {target.value}")
        self.current = current
        self.target = target


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class RunState:
    run_id: str
    workflow: str
    user_id: str
    status: RunStatus = RunStatus.RUNNING
    budget_usd: float = 0.25
    cost_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    pages: int = 0
    steps_executed: int = 0
    started_at: str = field(default_factory=now_iso)
    finished_at: str | None = None
    events: list[dict[str, Any]] = field(default_factory=list)
    pending_approval: dict[str, Any] | None = None
    clarifying_question: dict[str, Any] | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    # Inputs of the run (request payload) and persisted step outputs (survive restarts, enable resume).
    request: dict[str, Any] = field(default_factory=dict)
    step_outputs: dict[str, Any] = field(default_factory=dict)
    step_keys: dict[str, str] = field(default_factory=dict)
    approved_steps: list[str] = field(default_factory=list)
    answers: list[dict[str, str]] = field(default_factory=list)
    limits: dict[str, float] = field(default_factory=dict)
    cancel_requested: bool = False

    # ----- state machine -------------------------------------------------------------------------
    def can_transition(self, target: RunStatus) -> bool:
        return target in ALLOWED_TRANSITIONS[self.status]

    def transition(self, target: RunStatus) -> None:
        if not self.can_transition(target):
            raise InvalidTransition(self.status, target)
        self.status = target
        if target in TERMINAL_STATUSES:
            self.finished_at = now_iso()
        if target != RunStatus.WAITING_APPROVAL:
            self.pending_approval = None
        if target != RunStatus.WAITING_CLARIFICATION:
            self.clarifying_question = None

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    # ----- events --------------------------------------------------------------------------------
    def add_event(self, type_: str, message: str, **fields: Any) -> dict[str, Any]:
        """Append an event (seq starts at 1). Cost totals are stamped on every event."""
        if type_ not in EVENT_TYPES:
            raise ValueError(f"unknown event type {type_}")
        event: dict[str, Any] = {
            "seq": len(self.events) + 1,
            "ts": now_iso(),
            "type": type_,
            "message": message,
        }
        event.update({k: v for k, v in fields.items() if v is not None})
        event["total_cost_usd"] = round(self.cost_usd, 6)
        event["budget_usd"] = round(self.budget_usd, 6)
        self.events.append(event)
        return event

    # ----- serialisation -------------------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "workflow": self.workflow,
            "user_id": self.user_id,
            "status": self.status.value,
            "budget_usd": self.budget_usd,
            "cost_usd": self.cost_usd,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "pages": self.pages,
            "steps_executed": self.steps_executed,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "events": self.events,
            "pending_approval": self.pending_approval,
            "clarifying_question": self.clarifying_question,
            "result": self.result,
            "error": self.error,
            "request": self.request,
            "step_outputs": self.step_outputs,
            "step_keys": self.step_keys,
            "approved_steps": self.approved_steps,
            "answers": self.answers,
            "limits": self.limits,
            "cancel_requested": self.cancel_requested,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunState:
        data = dict(data)
        data["status"] = RunStatus(data["status"])
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known})

    def public_view(self) -> dict[str, Any]:
        """The ``Run`` object of the API contract (no internal fields)."""
        view: dict[str, Any] = {
            "run_id": self.run_id,
            "workflow": self.workflow,
            "status": self.status.value,
            "cost_usd": round(self.cost_usd, 6),
            "budget_usd": round(self.budget_usd, 6),
            "started_at": self.started_at,
            "events": self.events,
        }
        if self.finished_at:
            view["finished_at"] = self.finished_at
        if self.pending_approval:
            view["pending_approval"] = self.pending_approval
        if self.clarifying_question:
            view["clarifying_question"] = self.clarifying_question
        if self.result is not None:
            view["result"] = self.result
        if self.error:
            view["error"] = self.error
        return view
