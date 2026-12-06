"""C3: state machine transitions, durable store (file backend), retry/backoff."""

from __future__ import annotations

import itertools
from pathlib import Path

import httpx
import pytest

from services.orchestrator.src.retry import (
    RetryableStatus,
    ServiceError,
    backoff_delay,
    retry_async,
)
from services.orchestrator.src.state import (
    ALLOWED_TRANSITIONS,
    TERMINAL_STATUSES,
    InvalidTransition,
    RunState,
    RunStatus,
)
from services.orchestrator.src.store import StateStore


def _run(status: RunStatus = RunStatus.RUNNING) -> RunState:
    run = RunState(run_id="r1", workflow="validate", user_id="u1")
    run.status = status
    return run


@pytest.mark.parametrize(("src", "dst"), list(itertools.product(list(RunStatus), list(RunStatus))))
def test_every_transition_pair_matches_the_table(src: RunStatus, dst: RunStatus) -> None:
    run = _run(src)
    if dst in ALLOWED_TRANSITIONS[src]:
        run.transition(dst)
        assert run.status == dst
    else:
        with pytest.raises(InvalidTransition):
            run.transition(dst)
        assert run.status == src


def test_terminal_states_have_no_exits_and_set_finished_at() -> None:
    for status in TERMINAL_STATUSES:
        assert ALLOWED_TRANSITIONS[status] == frozenset()
    run = _run()
    assert run.finished_at is None
    run.transition(RunStatus.COMPLETED)
    assert run.finished_at is not None and run.is_terminal


def test_leaving_a_waiting_state_clears_pending_payloads() -> None:
    run = _run()
    run.transition(RunStatus.WAITING_APPROVAL)
    run.pending_approval = {"action": "deep_search", "estimated_cost_usd": 0.1, "reason": "x"}
    run.transition(RunStatus.RUNNING)
    assert run.pending_approval is None
    run.transition(RunStatus.WAITING_CLARIFICATION)
    run.clarifying_question = {"question_id": "q1", "question": "?", "why": "w"}
    run.transition(RunStatus.CANCELLED)
    assert run.clarifying_question is None


def test_events_are_sequenced_and_stamped_with_cost_totals() -> None:
    run = _run()
    run.budget_usd = 0.25
    run.cost_usd = 0.01
    first = run.add_event("stage", "go", stage="intake")
    second = run.add_event("tool_call", "kb", tool="kb.search", latency_ms=12)
    assert (first["seq"], second["seq"]) == (1, 2)
    assert second["total_cost_usd"] == 0.01 and second["budget_usd"] == 0.25
    assert "agent" not in first  # None fields are omitted
    with pytest.raises(ValueError):
        run.add_event("bogus", "x")


def test_run_state_roundtrip_and_public_view_hides_internals() -> None:
    run = _run()
    run.step_outputs["evidence"] = {"n_sources": 3}
    run.add_event("stage", "go")
    restored = RunState.from_dict(run.to_dict())
    assert restored.step_outputs == {"evidence": {"n_sources": 3}} and restored.status == RunStatus.RUNNING
    view = run.public_view()
    assert "step_outputs" not in view and "request" not in view and view["status"] == "running"


def test_file_store_roundtrip_and_user_scoped_snapshots(tmp_path: Path) -> None:
    store = StateStore(tmp_path, redis_url=None)
    assert store.backend == "file"
    run = _run()
    store.save_run(run.to_dict())
    assert store.load_run("r1")["run_id"] == "r1"  # type: ignore[index]
    assert store.load_run("missing") is None
    assert [r["run_id"] for r in store.list_runs()] == ["r1"]

    store.save_snapshot("alice", "idea_1", {"title": "A"})
    store.save_snapshot("bob", "idea_1", {"title": "B"})
    assert store.load_snapshot("alice", "idea_1") == {"title": "A"}
    assert store.load_snapshot("bob", "idea_1") == {"title": "B"}
    assert store.load_snapshot("carol", "idea_1") is None
    # path-traversal style identifiers cannot escape the state dir
    store.save_snapshot("../evil", "../../idea", {"x": 1})
    assert not list(tmp_path.parent.glob("*idea*.json"))
    assert store.load_snapshot("../evil", "../../idea") == {"x": 1}


def test_store_survives_new_instance_and_ignores_corrupt_files(tmp_path: Path) -> None:
    StateStore(tmp_path, None).save_run(_run().to_dict())
    again = StateStore(tmp_path, None)
    assert again.load_run("r1") is not None
    (tmp_path / "runs" / "r1.json").write_text("{not json", encoding="utf-8")
    assert again.load_run("r1") is None


def test_backoff_delay_is_exponential() -> None:
    assert backoff_delay(1, 0.5, 2.0, jitter=0) == 0.5
    assert backoff_delay(2, 0.5, 2.0, jitter=0) == 1.0
    assert backoff_delay(3, 0.5, 2.0, jitter=0) == 2.0
    assert backoff_delay(1, 0.0, 2.0) == 0.0


async def test_retry_succeeds_after_transient_failures_and_sleeps_exponentially() -> None:
    attempts = {"n": 0}
    slept: list[float] = []

    async def flaky() -> str:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise httpx.ConnectError("boom")
        return "ok"

    async def fake_sleep(d: float) -> None:
        slept.append(d)

    value, retries = await retry_async(flaky, attempts=4, base_delay=1.0, factor=2.0, sleep=fake_sleep)
    assert (value, retries) == ("ok", 2)
    assert len(slept) == 2 and 1.0 <= slept[0] < 1.2 and 2.0 <= slept[1] < 2.4


async def test_retry_exhaustion_and_non_transient_errors() -> None:
    calls = {"n": 0}

    async def always_503() -> None:
        calls["n"] += 1
        raise RetryableStatus(503, "unavailable")

    async def nosleep(_: float) -> None:
        return None

    with pytest.raises(ServiceError) as exc:
        await retry_async(always_503, attempts=3, base_delay=0.0, sleep=nosleep)
    assert calls["n"] == 3 and exc.value.attempts == 3

    calls["n"] = 0

    async def bad_request() -> None:
        calls["n"] += 1
        raise ServiceError("HTTP 422", status=422)

    with pytest.raises(ServiceError):
        await retry_async(bad_request, attempts=3, base_delay=0.0, sleep=nosleep)
    assert calls["n"] == 1  # 4xx is never retried
