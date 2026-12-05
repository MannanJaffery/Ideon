"""M13 replay CLI: re-execute a stored run through the real pipeline with recorded tool/LLM outputs.

The orchestrator records every downstream exchange of a run (KB, agents, scorers, history, ...). Replay builds
a fresh engine, replaces the HTTP layer with a transport that answers from that recording (no network, no
model), runs the same workflow functions, and recomputes the verdict with the *current* deterministic M11
engine. The resulting verdict is diffed against the recorded one; any difference exits non-zero, which makes
replay a regression check for thresholds, weights, gate logic and pipeline wiring.

    PYTHONPATH=".;schemas" python -m services.agentops.src.replay RUN_ID [--state-dir DIR] [--json]

Exit codes: 0 identical, 1 mismatch/divergence, 2 run or recording not found.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import httpx

DIFF_KEYS = (
    "verdict",
    "score",
    "confidence",
    "stability",
    "gates",
    "weights",
    "thresholds",
    "weakest_dimension",
    "what_would_make_go",
    "sensitivity",
    "reason",
)
RESULT_KEYS = ("estimated_hours", "risk_blocker", "duplicate_product")
PASSTHROUGH_PATHS = ("/trace", "/budget")


class ReplayError(Exception):
    """The run or its recording is missing."""


@dataclass
class ReplayReport:
    run_id: str
    workflow: str
    recorded_status: str
    replayed_status: str
    exchanges_recorded: int
    exchanges_used: int
    diffs: list[dict[str, Any]] = field(default_factory=list)
    divergences: list[str] = field(default_factory=list)
    replay_error: str | None = None

    @property
    def matched(self) -> bool:
        return (
            not self.diffs
            and not self.divergences
            and self.recorded_status == self.replayed_status
            and self.replay_error is None
        )

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "matched": self.matched}


VOLATILE_KEYS = frozenset({"retrieved_at"})  # stamped by schema defaults at validation time


def _strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in VOLATILE_KEYS}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def canon(value: Any) -> str:
    """Canonical JSON used to compare requests/results (wall-clock stamps are ignored)."""
    return json.dumps(_strip(value), sort_keys=True, default=str)


def run_current_verdict_engine(body: dict[str, Any]) -> dict[str, Any]:
    """The real deterministic M11 engine (no model, no network) with the current configuration."""
    from ideon_schemas import DimensionScore, StudentProfile

    from services.verdict.src.config import load_config
    from services.verdict.src.engine import VerdictInput, evaluate_verdict

    inp = VerdictInput(
        idea_id=body["idea_id"],
        run_id=body["run_id"],
        version=body["version"],
        profile=StudentProfile.model_validate(body["profile"]),
        scores=[DimensionScore.model_validate(s) for s in body["scores"]],
        n_sources=body["n_sources"],
        n_platforms=body["n_platforms"],
        estimated_hours=body["estimated_hours"],
        risk_blocker=body.get("risk_blocker"),
        duplicate_product=body.get("duplicate_product"),
        accepted_objections=body.get("accepted_objections", []),
    )
    return evaluate_verdict(inp, load_config()).model_dump(mode="json")  # type: ignore[no-any-return]


class ReplayTransport:
    """httpx handler answering from a run's recording. Verdict requests go to the real M11 engine."""

    def __init__(self, exchanges: list[dict[str, Any]]) -> None:
        self.pending: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for ex in exchanges:
            self.pending[(ex["method"], httpx.URL(ex["url"]).path)].append(ex)
        self.total = len(exchanges)
        self.used = 0
        self.divergences: list[str] = []

    def _take(self, method: str, path: str, body: Any) -> dict[str, Any] | None:
        queue = self.pending.get((method, path), [])
        wanted = canon(body)
        for i, ex in enumerate(queue):
            if canon(ex["request"]) == wanted:
                self.used += 1
                return queue.pop(i)
        if queue:
            self.divergences.append(f"{method} {path}: request differs from the recorded one")
            self.used += 1
            return queue.pop(0)
        return None

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if path.startswith(PASSTHROUGH_PATHS):
            return httpx.Response(200, json={"status": "replayed"})
        body: Any = json.loads(request.content) if request.content else None
        exchange = self._take(method, path, body)
        if exchange is None:
            self.divergences.append(f"{method} {path}: no recorded response (call not made originally)")
            raise httpx.ConnectError(f"replay: nothing recorded for {method} {path}")
        if exchange.get("error"):  # the original call failed at transport level: fail the same way
            raise httpx.ConnectError(f"replay of recorded {exchange['error']}")
        if exchange.get("status", 200) >= 400:  # the original call returned an error status
            return httpx.Response(int(exchange["status"]), text=str(exchange.get("response", "")))
        if (method, path) == ("POST", "/verdict"):
            return httpx.Response(200, json=run_current_verdict_engine(body))
        return httpx.Response(200, json=exchange["response"])


def _verdict_view(verdict: dict[str, Any]) -> dict[str, Any]:
    view = {k: verdict.get(k) for k in DIFF_KEYS}
    view["dimension_scores"] = {
        s["dimension"]: [s.get("score"), s.get("confidence"), s.get("abstained")]
        for s in verdict.get("scores", [])
    }
    return view


def result_views(result: dict[str, Any] | None, workflow: str) -> dict[str, dict[str, Any]]:
    """Comparable slices of a run result: one entry for validate, one per ranked idea for discover."""
    if not result:
        return {}
    if workflow == "validate":
        return {"validate": {**_verdict_view(result), **{k: result.get(k) for k in RESULT_KEYS}}}
    views = {
        f"idea {i['idea_id']}": {**_verdict_view(i["verdict"]), "estimated_hours": i.get("estimated_hours")}
        for i in result.get("ideas", [])
    }
    views["ranking"] = {"ids": [i["idea_id"] for i in result.get("ideas", [])]}
    return views


def diff_results(
    recorded: dict[str, Any] | None, replayed: dict[str, Any] | None, workflow: str
) -> list[dict[str, Any]]:
    old, new = result_views(recorded, workflow), result_views(replayed, workflow)
    diffs: list[dict[str, Any]] = []
    for key in sorted(set(old) | set(new)):
        a, b = old.get(key), new.get(key)
        if a is None or b is None:
            diffs.append(
                {"where": key, "field": "(missing)", "recorded": a is not None, "replayed": b is not None}
            )
            continue
        for field_name in sorted(set(a) | set(b)):
            if canon(a.get(field_name)) != canon(b.get(field_name)):
                diffs.append(
                    {
                        "where": key,
                        "field": field_name,
                        "recorded": a.get(field_name),
                        "replayed": b.get(field_name),
                    }
                )
    return diffs


async def replay_run(
    run: dict[str, Any], recording: dict[str, Any], *, workdir: Path | None = None
) -> ReplayReport:
    """Re-run ``run`` with the recorded exchanges and compare the outcome with the recorded result."""
    from services.orchestrator.src import clients
    from services.orchestrator.src.config import OrchestratorSettings
    from services.orchestrator.src.engine import Engine
    from services.orchestrator.src.pipeline import WORKFLOWS
    from services.orchestrator.src.store import StateStore

    transport = ReplayTransport(list(recording.get("exchanges", [])))
    own_tmp = tempfile.TemporaryDirectory() if workdir is None else None
    state_dir = workdir or Path(own_tmp.name if own_tmp else tempfile.gettempdir())
    cfg = OrchestratorSettings(
        state_dir=str(state_dir),
        max_cost_usd=1e9,
        max_tokens=10**9,
        max_pages=10**9,
        max_steps=10**9,
        retry_base_delay=0.0,
    )
    store = StateStore(state_dir, None)
    for hit in recording.get("cache_hits", []):  # steps originally answered from the step cache
        store.cache_set(hit["key"], {"output": hit["output"]})
    engine = Engine(store, cfg, WORKFLOWS)

    original_client = clients.new_client
    clients.new_client = lambda timeout=15.0: httpx.AsyncClient(  # type: ignore[assignment]
        transport=httpx.MockTransport(transport), timeout=timeout
    )
    try:
        replayed = engine.new_run(run["run_id"], run["workflow"], run["user_id"], run["request"])
        replayed.answers = list(run.get("answers", []))
        await engine.execute(replayed)
        await engine.drain()
    finally:
        clients.new_client = original_client
        if own_tmp is not None:
            own_tmp.cleanup()

    return ReplayReport(
        run_id=run["run_id"],
        workflow=run["workflow"],
        recorded_status=run["status"],
        replayed_status=replayed.status.value,
        exchanges_recorded=transport.total,
        exchanges_used=transport.used,
        diffs=diff_results(run.get("result"), replayed.result, run["workflow"]),
        divergences=transport.divergences,
        replay_error=replayed.error,
    )


def load_recorded_run(state_dir: Path, run_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    from services.orchestrator.src.store import StateStore

    store = StateStore(state_dir, None)
    run = store.load_run(run_id)
    if run is None:
        raise ReplayError(f"run {run_id} not found in {state_dir}")
    recording = store.load_recording(run_id)
    if recording is None:
        raise ReplayError(f"run {run_id} has no recording (it predates replay support)")
    return run, recording


def default_state_dir() -> Path:
    return Path(os.getenv("STATE_DIR", os.path.join(tempfile.gettempdir(), "ideon_state")))


def render(report: ReplayReport) -> str:
    lines = [
        f"Replay of {report.run_id} ({report.workflow}): "
        f"{report.exchanges_used}/{report.exchanges_recorded} recorded exchanges used, "
        f"status {report.recorded_status} -> {report.replayed_status}",
    ]
    if report.replay_error:
        lines.append(f"  replay error: {report.replay_error}")
    lines += [f"  divergence: {d}" for d in report.divergences]
    for d in report.diffs:
        lines.append(
            f"  DIFF {d['where']}.{d['field']}: recorded={d.get('recorded')!r} replayed={d.get('replayed')!r}"
        )
    lines.append("MATCH: the replayed verdict is identical" if report.matched else "MISMATCH")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay a recorded Ideon run (no network, no model)")
    parser.add_argument("run_id")
    parser.add_argument("--state-dir", type=Path, default=None, help="orchestrator STATE_DIR")
    parser.add_argument("--json", action="store_true", help="print the report as JSON")
    args = parser.parse_args(argv)
    try:
        run, recording = load_recorded_run(args.state_dir or default_state_dir(), args.run_id)
    except ReplayError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    report = asyncio.run(replay_run(run, recording))
    print(json.dumps(report.to_dict(), indent=2) if args.json else render(report))
    return 0 if report.matched else 1


if __name__ == "__main__":
    raise SystemExit(main())
