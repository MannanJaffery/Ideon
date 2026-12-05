"""Run engine: state transitions, durable state, step execution with timeouts/retries, cancellation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any

from ideon_schemas import TraceKind, TraceRecord

from . import budget, clients
from .config import OrchestratorSettings, settings
from .models import Call, RunCancelled, StepFailure, StepResult, WaitApproval, WaitClarification
from .retry import ServiceError, retry_async
from .state import TERMINAL_STATUSES, InvalidTransition, RunState, RunStatus
from .store import StateStore

logger = logging.getLogger("ideon.orchestrator")

Workflow = Callable[["Engine", RunState], Awaitable[None]]

_TRACE_KIND = {
    "tool_call": TraceKind.TOOL_CALL,
    "llm_call": TraceKind.LLM_CALL,
    "decision": TraceKind.DECISION,
}


class Engine:
    def __init__(
        self,
        store: StateStore,
        cfg: OrchestratorSettings | None = None,
        workflows: Mapping[str, Workflow] | None = None,
    ) -> None:
        self.store = store
        self.cfg = cfg or settings
        self.workflows: Mapping[str, Workflow] = workflows or {}
        self.runs: dict[str, RunState] = {}
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self._bundle: tuple[float, str] | None = None

    # ----- registry & persistence ----------------------------------------------------------------
    def new_run(self, run_id: str, workflow: str, user_id: str, request: dict[str, Any]) -> RunState:
        run = RunState(run_id=run_id, workflow=workflow, user_id=user_id, request=request)
        run.limits = self.cfg.limits()
        run.budget_usd = run.limits["cost_usd"]
        self._spawn(self._post_agentops(f"/budget/{run_id}", run.limits))
        self.runs[run_id] = run
        self.save(run)
        return run

    def get(self, run_id: str) -> RunState | None:
        run = self.runs.get(run_id)
        if run is None:
            data = self.store.load_run(run_id)
            if data is None:
                return None
            run = RunState.from_dict(data)
            self.runs[run_id] = run
        return run

    def save(self, run: RunState) -> None:
        try:
            self.store.save_run(run.to_dict())
        except Exception:
            logger.exception("failed to persist run %s", run.run_id)

    # ----- events & traces -----------------------------------------------------------------------
    def emit(self, run: RunState, type_: str, message: str, **fields: Any) -> dict[str, Any]:
        """Append an event and push it to every live subscriber (SSE) immediately."""
        event = run.add_event(type_, message, **fields)
        for queue in self._subscribers.get(run.run_id, []):
            queue.put_nowait(event)
        return event

    @staticmethod
    def format_sse(event: dict[str, Any]) -> str:
        return "id: " + str(event["seq"]) + "\ndata: " + json.dumps(event) + "\n\n"

    async def event_stream(
        self, run: RunState, last_event_id: int = 0, heartbeat: float | None = None
    ) -> AsyncIterator[str]:
        """Replay stored events, then stream live ones; heartbeat comments keep the connection open.

        Subscribes before reading the stored events and de-duplicates by ``seq`` so nothing is lost or
        repeated. Ends after the ``done`` event.
        """
        interval = heartbeat if heartbeat is not None else self.cfg.heartbeat_seconds
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.setdefault(run.run_id, []).append(queue)
        sent = last_event_id
        try:
            for event in list(run.events):
                if event["seq"] > sent:
                    sent = event["seq"]
                    yield self.format_sse(event)
                if event["type"] == "done":
                    return
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=interval)
                except TimeoutError:
                    if run.is_terminal and not self._has_pending(queue):
                        return
                    yield ": heartbeat\n\n"
                    continue
                if event["seq"] <= sent:
                    continue
                sent = event["seq"]
                yield self.format_sse(event)
                if event["type"] == "done":
                    return
        finally:
            subs = self._subscribers.get(run.run_id, [])
            if queue in subs:
                subs.remove(queue)
            if not subs:
                self._subscribers.pop(run.run_id, None)

    @staticmethod
    def _has_pending(queue: asyncio.Queue[dict[str, Any]]) -> bool:
        return not queue.empty()

    def _spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def drain(self) -> None:
        """Wait for in-flight background work (trace delivery); used by tests and graceful shutdown."""
        if self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)

    async def _post_agentops(self, path: str, payload: dict[str, Any]) -> None:
        try:
            async with clients.new_client(2.0) as client:
                await client.post(f"{self.cfg.agentops_url}{path}", json=payload)
        except Exception:
            logger.debug("agentops post %s failed", path)

    async def prompt_bundle(self) -> str:
        """Hash of the prompt bundle from the AgentOps registry (cached 60s); recorded in versions.prompts."""
        now = time.monotonic()
        if self._bundle is not None and now - self._bundle[0] < 60.0:
            recording = clients.current_recording()
            if recording is not None:  # keep every run's recording self-contained for replay
                recording.exchanges.append(
                    {
                        "method": "GET",
                        "url": f"{self.cfg.agentops_url}/registry",
                        "request": None,
                        "response": {"bundle": {"prompts": self._bundle[1]}},
                        "latency_ms": 0,
                    }
                )
            return self._bundle[1]
        value = "unversioned"
        try:
            data, _ = await clients.request_json("GET", f"{self.cfg.agentops_url}/registry", timeout=2.0)
            value = str(data["bundle"]["prompts"])
        except Exception:
            logger.debug("prompt registry unavailable")
        self._bundle = (now, value)
        return value

    async def stamp_versions(self, verdict: dict[str, Any]) -> dict[str, Any]:
        verdict["versions"] = {**verdict.get("versions", {}), "prompts": await self.prompt_bundle()}
        return verdict

    async def _send_trace(self, record: TraceRecord) -> None:
        try:
            async with clients.new_client(2.0) as client:
                await client.post(f"{self.cfg.agentops_url}/trace", json=record.model_dump(mode="json"))
        except Exception:
            logger.debug("trace delivery failed for %s", record.run_id)

    def trace(
        self,
        run: RunState,
        event: dict[str, Any],
        kind: str,
        *,
        agent: str,
        retries: int = 0,
        error: str | None = None,
        tool: str | None = None,
    ) -> None:
        record = TraceRecord(
            run_id=run.run_id,
            step_id=int(event["seq"]),
            agent=agent,
            kind=_TRACE_KIND.get(kind, TraceKind.DECISION),
            tool=tool or event.get("tool"),
            input=event.get("payload")
            if len(json.dumps(event.get("payload") or {}, default=str)) < 1500
            else "",
            output=str(event.get("message", ""))[:300],
            tokens_in=int(event.get("tokens_in") or 0),
            tokens_out=int(event.get("tokens_out") or 0),
            cost_usd=float(event.get("cost_usd") or 0.0),
            latency_ms=int(event.get("latency_ms") or 0),
            retries=retries,
            model=event.get("model"),
            cache_hit=bool(event.get("cache_hit")),
            error=error,
        )
        self._spawn(self._send_trace(record))

    def cost_for(self, call: Call) -> float:
        return budget.call_cost(self.cfg, call)

    def record_call(
        self, run: RunState, stage: str, call: Call, retries: int = 0, error: str | None = None
    ) -> dict[str, Any]:
        cost = self.cost_for(call)
        run.cost_usd = round(run.cost_usd + cost, 6)
        run.tokens_in += call.tokens_in
        run.tokens_out += call.tokens_out
        run.pages += call.pages
        if call.error:
            error = call.error
        event = self.emit(
            run,
            "error" if call.error else call.kind,
            call.message,
            stage=call.stage or stage,
            agent=call.agent,
            tool=call.tool,
            model=call.model,
            tokens_in=call.tokens_in or None,
            tokens_out=call.tokens_out or None,
            latency_ms=call.latency_ms,
            cost_usd=round(cost, 6),
            cache_hit=True if call.cache_hit else None,
            payload=call.payload,
        )
        self.trace(run, event, call.kind, agent=call.agent, retries=retries, error=error)
        return event

    # ----- state transitions ---------------------------------------------------------------------
    def set_status(self, run: RunState, target: RunStatus) -> None:
        run.transition(target)
        self.save(run)

    def finish(self, run: RunState, status: RunStatus, *, error: str | None = None) -> None:
        """Move a run to a terminal status, emit the closing ``done`` event and persist."""
        if run.is_terminal:
            return
        if error:
            run.error = error
            self.emit(run, "error", error)
        run.transition(status)
        self.emit(run, "done", f"Run {status.value}", payload={"status": status.value})
        self.save(run)

    def check_cancel(self, run: RunState) -> None:
        if run.cancel_requested:
            raise RunCancelled()

    # ----- step execution ------------------------------------------------------------------------
    async def step(
        self,
        run: RunState,
        name: str,
        stage: str,
        agent: str,
        fn: Callable[[], Awaitable[StepResult]],
        *,
        on_fail: str = "fail",
        default: dict[str, Any] | None = None,
        timeout: float | None = None,
        inputs: dict[str, Any] | None = None,
        cacheable: bool = False,
    ) -> dict[str, Any]:
        """Run one named step: skip if already done, apply timeout + retries, record calls, persist output.

        With ``inputs`` the step is identified by a hash of them: unchanged inputs mean the stored output is
        still valid (the step is skipped), changed inputs re-run just this step, and ``cacheable`` steps
        reuse a previously computed output for identical inputs (the step cache).
        """
        key = self.step_key(name, inputs) if inputs is not None else None
        if name in run.step_outputs and (key is None or run.step_keys.get(name, key) == key):
            return run.step_outputs[name]  # type: ignore[no-any-return]
        self.check_cancel(run)
        if key is not None and cacheable:
            hit = self.store.cache_get(key)
            if hit is not None:
                run.step_outputs[name] = hit["output"]
                run.step_keys[name] = key
                recording = clients.current_recording()
                if recording is not None:
                    recording.cache_hits.append({"name": name, "key": key, "output": hit["output"]})
                event = self.emit(
                    run,
                    "decision",
                    f"Reused cached {stage} result (inputs unchanged)",
                    stage=stage,
                    agent=agent,
                    cache_hit=True,
                    latency_ms=0,
                )
                self.trace(run, event, "decision", agent=agent)
                self.save(run)
                return hit["output"]  # type: ignore[no-any-return]
        est = budget.ESTIMATES.get(name.split(":")[-1])
        if est is not None and name not in run.approved_steps:
            reasons = budget.exceeded(run, est, self.cfg)
            if reasons:
                raise WaitApproval(name, budget.pending_approval(run, name, est, reasons, self.cfg))
        self.emit(run, "stage", f"Starting {stage}", stage=stage, agent=agent)
        limit = timeout if timeout is not None else self.cfg.timeout_for(name)

        async def attempt() -> StepResult:
            return await asyncio.wait_for(fn(), timeout=limit)

        async def on_retry(n: int, exc: BaseException, delay: float) -> None:
            msg = f"{agent}: attempt {n} failed ({type(exc).__name__}: {exc}); retrying in {delay:.1f}s"
            event = self.emit(run, "tool_call", msg, stage=stage, agent=agent, latency_ms=0)
            self.trace(run, event, "tool_call", agent=agent, retries=n, error=str(exc)[:200])

        try:
            result, retries = await retry_async(
                attempt,
                attempts=self.cfg.retry_attempts,
                base_delay=self.cfg.retry_base_delay,
                factor=self.cfg.retry_factor,
                on_retry=on_retry,
            )
        except ServiceError as exc:
            event = self.emit(run, "error", f"{agent} failed: {exc}", stage=stage, agent=agent)
            self.trace(run, event, "decision", agent=agent, retries=exc.attempts - 1, error=str(exc)[:200])
            if on_fail == "continue":
                run.step_outputs[name] = {**(default or {}), "error": str(exc)}
                if key is not None:
                    run.step_keys[name] = key
                run.steps_executed += 1
                self.save(run)
                return run.step_outputs[name]  # type: ignore[no-any-return]
            raise StepFailure(f"Step '{name}' failed: {exc}") from exc

        for call in result.calls:
            self.record_call(run, stage, call, retries=retries)
        run.step_outputs[name] = result.output
        run.steps_executed += 1
        if key is not None:
            run.step_keys[name] = key
            if cacheable and "error" not in result.output:
                ttl = self.cfg.cache_ttls.get(name.split(":")[-1], 3600)
                self.store.cache_set(key, {"output": result.output}, ttl=ttl)
        self.save(run)
        return result.output

    def step_key(self, name: str, inputs: dict[str, Any]) -> str:
        blob = json.dumps([name.split(":")[-1], inputs, self.cfg.cache_salt], sort_keys=True, default=str)
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()

    # ----- execution -----------------------------------------------------------------------------
    async def execute(self, run: RunState) -> None:
        """Drive the run's workflow until it completes, fails, is cancelled or pauses."""
        workflow = self.workflows[run.workflow]
        recording = clients.Recording.from_dict(self.store.load_recording(run.run_id))
        token = clients.set_recording(recording)
        try:
            await workflow(self, run)
        except RunCancelled:
            self._finish_cancelled(run)
        except WaitClarification as ask:
            run.clarifying_question = ask.question
            self.emit(run, "clarify", ask.question["question"], payload=ask.question)
            self.set_status(run, RunStatus.WAITING_CLARIFICATION)
        except WaitApproval as pause:
            run.pending_approval = pause.pending
            event = self.emit(
                run, "approval", pause.pending["reason"], payload=pause.pending, agent="approval_gate"
            )
            self.trace(run, event, "decision", agent="approval_gate", tool="approval.requested")
            self.set_status(run, RunStatus.WAITING_APPROVAL)
        except asyncio.CancelledError:
            if run.cancel_requested:
                self._finish_cancelled(run)
            else:
                self.finish(run, RunStatus.FAILED, error="Run interrupted")
                raise
        except StepFailure as exc:
            self.finish(run, RunStatus.FAILED, error=str(exc))
        except InvalidTransition as exc:
            logger.warning("invalid transition in %s: %s", run.run_id, exc)
        except Exception as exc:
            logger.exception("run %s crashed", run.run_id)
            self.finish(run, RunStatus.FAILED, error=f"Internal error: {type(exc).__name__}: {exc}")
        finally:
            clients.reset_recording(token)
            try:
                self.store.save_recording(run.run_id, recording.to_dict())
            except Exception:
                logger.exception("failed to persist recording for %s", run.run_id)
            self.tasks.pop(run.run_id, None)
            self.save(run)

    def _finish_cancelled(self, run: RunState) -> None:
        if not run.is_terminal:
            self.finish(run, RunStatus.CANCELLED)

    def launch(self, run: RunState) -> asyncio.Task[None]:
        task = asyncio.ensure_future(self.execute(run))
        self.tasks[run.run_id] = task
        return task

    def approve(self, run: RunState, approved: bool) -> RunState:
        """Resolve a pending approval: approved resumes only remaining steps; declined ends the run."""
        if run.status != RunStatus.WAITING_APPROVAL or run.pending_approval is None:
            raise InvalidTransition(run.status, RunStatus.RUNNING)
        pending = run.pending_approval
        if not approved:
            event = self.emit(
                run,
                "decision",
                f"Approval declined for {pending['action']}; ending run",
                agent="approval_gate",
            )
            self.trace(run, event, "decision", agent="approval_gate", tool="approval.declined")
            self.finish(run, RunStatus.DECLINED)
            return run
        step = str(pending["step"])
        est = budget.ESTIMATES.get(step.split(":")[-1], budget.Estimate())
        run.approved_steps.append(step)
        budget.extend_limits(run, est, self.cfg)
        event = self.emit(
            run,
            "decision",
            f"Approved {pending['action']}; budget raised to ${run.budget_usd:.4f}",
            agent="approval_gate",
        )
        self.trace(run, event, "decision", agent="approval_gate", tool="approval.approved")
        self.set_status(run, RunStatus.RUNNING)
        self.launch(run)
        return run

    def answer(self, run: RunState, text: str) -> RunState:
        """Merge the student's answer into the run context and resume; only affected steps re-run."""
        if run.status != RunStatus.WAITING_CLARIFICATION or run.clarifying_question is None:
            raise InvalidTransition(run.status, RunStatus.RUNNING)
        question = run.clarifying_question
        run.answers.append({"question_id": question["question_id"], "answer": text})
        self.emit(
            run, "decision", f"Answer received for '{question['question_id']}'; re-running affected steps"
        )
        self.set_status(run, RunStatus.RUNNING)
        self.launch(run)
        return run

    async def cancel(self, run_id: str) -> RunState | None:
        run = self.get(run_id)
        if run is None or run.is_terminal:
            return run
        run.cancel_requested = True
        task = self.tasks.get(run_id)
        if task is not None and not task.done() and run.status == RunStatus.RUNNING:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self._finish_cancelled(run)
        self.save(run)
        return run

    async def recover(self) -> int:
        """After a restart, resume runs that were mid-flight (completed steps are skipped)."""
        resumed = 0
        for data in self.store.list_runs():
            if data.get("status") != RunStatus.RUNNING.value:
                continue
            run = self.get(data["run_id"])
            if run is None or run.status in TERMINAL_STATUSES:
                continue
            self.emit(run, "decision", "Orchestrator restarted; resuming from last completed step")
            self.launch(run)
            resumed += 1
        return resumed
