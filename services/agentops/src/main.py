"""M13 AgenticOps: trace collector, drift reports, evaluation summary, and /metrics."""

from __future__ import annotations

import os
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Response
from ideon_schemas import TraceRecord
from pydantic import BaseModel

TRACE_DIR = Path(os.getenv("TRACE_DIR", "traces"))
app = FastAPI(title="Ideon M13 AgenticOps", version="0.1.0")

_traces: dict[str, list[TraceRecord]] = defaultdict(list)
_drift_reports: list[dict[str, Any]] = []


class DriftInput(BaseModel):
    total_cards: int
    stale_cards: int
    niches_covered: int
    verdict_counts: dict[str, int]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "agentops"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


@app.post("/trace")
def write_trace(record: TraceRecord) -> dict[str, str]:
    _traces[record.run_id].append(record)
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    trace_file = TRACE_DIR / f"{record.run_id}.jsonl"
    with trace_file.open("a", encoding="utf-8") as f:
        f.write(record.model_dump_json() + "\n")
    return {"status": "recorded", "run_id": record.run_id}


@app.get("/runs/{run_id}/trace", response_model=list[TraceRecord])
def read_trace(run_id: str) -> list[TraceRecord]:
    if run_id in _traces:
        return _traces[run_id]
    trace_file = TRACE_DIR / f"{run_id}.jsonl"
    if not trace_file.exists():
        raise HTTPException(status_code=404, detail="Trace not found")
    return [
        TraceRecord.model_validate_json(line)
        for line in trace_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


@app.post("/drift")
def compute_drift(inp: DriftInput) -> dict[str, Any]:
    freshness = round(1.0 - (inp.stale_cards / max(1, inp.total_cards)), 3)
    total_verdicts = max(1, sum(inp.verdict_counts.values()))
    distribution = {k: round(v / total_verdicts, 3) for k, v in inp.verdict_counts.items()}
    report = {
        "total_cards": inp.total_cards,
        "freshness_ratio": freshness,
        "niches_covered": inp.niches_covered,
        "verdict_distribution": distribution,
        "alert": freshness < 0.7 or inp.niches_covered < 3,
    }
    _drift_reports.append(report)
    return report


@app.get("/dashboard")
def get_dashboard() -> dict[str, Any]:
    all_records = [r for recs in _traces.values() for r in recs]
    total_runs = len(_traces)
    total_cost = round(sum(r.cost_usd for r in all_records), 6)
    avg_latency = round(sum(r.latency_ms for r in all_records) / max(1, len(all_records)), 1)
    cache_hits = sum(1 for r in all_records if r.cache_hit)
    errors = sum(1 for r in all_records if r.error)

    by_agent: dict[str, list[int]] = defaultdict(list)
    for r in all_records:
        by_agent[r.agent].append(r.latency_ms)

    return {
        "total_runs": total_runs,
        "total_steps": len(all_records),
        "cost_per_verdict_usd": round(total_cost / max(1, total_runs), 6),
        "avg_latency_ms": avg_latency,
        "cache_hit_rate": round(cache_hits / max(1, len(all_records)), 3),
        "errors": errors,
        "agent_avg_latency_ms": {a: round(sum(vals) / len(vals), 1) for a, vals in by_agent.items()},
        "latest_drift": _drift_reports[-1] if _drift_reports else None,
    }


@app.get("/metrics")
def metrics() -> Response:
    dash = get_dashboard()
    lines = [
        f"ideon_agentops_runs_total {dash['total_runs']}",
        f"ideon_agentops_cost_per_verdict_usd {dash['cost_per_verdict_usd']}",
        f"ideon_agentops_avg_latency_ms {dash['avg_latency_ms']}",
        f"ideon_agentops_cache_hit_rate {dash['cache_hit_rate']}",
        f"ideon_agentops_errors_total {dash['errors']}",
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")
