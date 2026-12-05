"""M13 AgenticOps: trace collector, budget tracker, prompt/rubric registry, drift reports and /metrics."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Response
from ideon_schemas import TraceRecord
from pydantic import BaseModel, Field

from . import analytics, drift
from .registry import build_registry
from .store import TraceStore


class AgentOpsState:
    def __init__(self, trace_dir: Path | str | None = None) -> None:
        self.store = TraceStore(trace_dir)
        self.drift_reports: list[dict[str, Any]] = drift.load_reports(self.store.dir)
        self.budgets: dict[str, dict[str, float]] = {}

    @property
    def latest_drift(self) -> dict[str, Any] | None:
        return self.drift_reports[-1] if self.drift_reports else None


state = AgentOpsState()


def reset_state(trace_dir: Path | str | None = None) -> AgentOpsState:
    global state
    state = AgentOpsState(trace_dir)
    return state


def kb_url() -> str:
    return os.getenv("KB_URL", "http://kb:8003")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    state.store.load_from_disk()
    yield


app = FastAPI(title="Ideon M13 AgenticOps", version="0.2.0", lifespan=lifespan)


class DriftInput(BaseModel):
    total_cards: int = Field(..., ge=0)
    stale_cards: int = Field(..., ge=0)
    niches_covered: int = Field(..., ge=0)
    verdict_counts: dict[str, int] = Field(default_factory=dict)


class IngestComplete(BaseModel):
    """Webhook body sent by an ingestion run (all fields optional; KB /stats is the source of truth)."""

    run_id: str | None = None
    source: str | None = None
    added: int | None = None


class BudgetLimits(BaseModel):
    cost_usd: float = Field(..., ge=0)
    tokens: float = Field(..., ge=0)
    pages: float = Field(default=0, ge=0)
    steps: float = Field(..., ge=0)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "agentops"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


# ---------------------------------------------------------------------------------------- traces
@app.post("/trace")
def write_trace(record: TraceRecord) -> dict[str, str]:
    state.store.add(record)
    return {"status": "recorded", "run_id": record.run_id}


@app.get("/runs/{run_id}/trace", response_model=list[TraceRecord])
def read_trace(run_id: str) -> list[TraceRecord]:
    records = state.store.get(run_id)
    if records is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return records


# ---------------------------------------------------------------------------------------- budgets
@app.post("/budget/{run_id}")
def register_budget(run_id: str, limits: BudgetLimits) -> dict[str, Any]:
    state.budgets[run_id] = limits.model_dump()
    return {"run_id": run_id, "limits": state.budgets[run_id]}


@app.get("/budget/{run_id}")
def get_budget(run_id: str) -> dict[str, Any]:
    records = state.store.get(run_id)
    if records is None and run_id not in state.budgets:
        raise HTTPException(status_code=404, detail="Run not found")
    return {"run_id": run_id, **analytics.run_budget(records or [], state.budgets.get(run_id))}


@app.get("/budget")
def budget_summary() -> dict[str, Any]:
    runs = {
        run_id: analytics.run_budget(state.store.get(run_id) or [], state.budgets.get(run_id))
        for run_id in set(state.store.run_ids()) | set(state.budgets)
    }
    exceeded = [r for r, b in runs.items() if b["status"] == "exceeded"]
    return {
        "runs": len(runs),
        "total_cost_usd": round(sum(b["spent"]["cost_usd"] for b in runs.values()), 6),
        "exceeded": exceeded,
        "approvals": sum(b["approvals"] for b in runs.values()),
    }


# ---------------------------------------------------------------------------------------- registry
@app.get("/registry")
def registry() -> dict[str, Any]:
    """Name, version and sha256 of every prompt and rubric plus a bundle hash (cache/versions key)."""
    return build_registry()


# ---------------------------------------------------------------------------------------- drift
@app.post("/drift")
def compute_drift(inp: DriftInput) -> dict[str, Any]:
    """Manual drift report from numbers supplied by the caller."""
    freshness = round(1.0 - (inp.stale_cards / max(1, inp.total_cards)), 3)
    report = drift.build_report(
        trigger="manual",
        total_cards=inp.total_cards,
        niches_covered=inp.niches_covered,
        freshness_ratio=freshness,
        verdict_counts_total=inp.verdict_counts or analytics.verdict_counts(state.store.all_records()),
        previous=state.latest_drift,
    )
    state.drift_reports.append(report)
    drift.persist_report(state.store.dir, report)
    return report


@app.post("/ingest-complete")
async def ingest_complete(body: IngestComplete | None = None) -> dict[str, Any]:
    """Ingestion webhook: snapshot KB freshness/coverage and compare with the previous report."""
    try:
        kb = await drift.snapshot_kb(kb_url())
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail=f"KB stats unavailable: {exc}") from exc
    report = drift.build_report(
        trigger="ingest-complete",
        total_cards=kb["total_cards"],
        niches_covered=kb["niches_covered"],
        freshness_ratio=kb["freshness_ratio"],
        verdict_counts_total=analytics.verdict_counts(state.store.all_records()),
        previous=state.latest_drift,
        extra={
            "last_ingest_at": kb["last_ingest_at"],
            "ingest_run_id": body.run_id if body else None,
            "source": body.source if body else None,
        },
    )
    state.drift_reports.append(report)
    drift.persist_report(state.store.dir, report)
    return report


@app.get("/drift")
def drift_history(limit: int = 20) -> list[dict[str, Any]]:
    return state.drift_reports[-max(1, min(limit, 200)) :]


# ---------------------------------------------------------------------------------------- dashboard
def build_dashboard() -> dict[str, Any]:
    return analytics.dashboard(state.store.all_records(), len(state.store.run_ids()), state.latest_drift)


@app.get("/dashboard")
def get_dashboard() -> dict[str, Any]:
    return build_dashboard()


@app.get("/metrics")
def metrics() -> Response:
    exceeded = sum(
        1
        for run_id in set(state.store.run_ids()) | set(state.budgets)
        if analytics.run_budget(state.store.get(run_id) or [], state.budgets.get(run_id))["status"]
        == "exceeded"
    )
    return Response(
        content=analytics.prometheus(build_dashboard(), exceeded),
        media_type="text/plain; version=0.0.4",
    )
