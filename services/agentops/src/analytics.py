"""Dashboard numbers, budget tracking and Prometheus rendering computed from stored traces."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from ideon_schemas import TraceRecord

CACHEABLE_AGENTS = frozenset(
    {"kb_retriever", "estimator", "estimator-offline", "validation_scorers", "risk_scan"}
)
VERDICT_LABELS = ("GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE")


def is_fallback(r: TraceRecord) -> bool:
    return r.agent.endswith("-offline") or bool(r.model and r.model.endswith("offline"))


def _input(r: TraceRecord) -> dict[str, Any]:
    return r.input if isinstance(r.input, dict) else {}


def blocked_injections(records: list[TraceRecord]) -> int:
    return sum(int(_input(r).get("blocked_injections", 0)) for r in records if r.agent == "input_rail")


def approvals(records: list[TraceRecord]) -> int:
    return sum(1 for r in records if r.agent == "approval_gate" and r.tool == "approval.requested")


def verdict_counts(records: list[TraceRecord]) -> dict[str, int]:
    counts = Counter(
        str(_input(r).get("verdict"))
        for r in records
        if r.agent == "verdict_engine" and _input(r).get("verdict")
    )
    return {label: counts.get(label, 0) for label in VERDICT_LABELS if counts.get(label, 0)}


def cache_hit_rate(records: list[TraceRecord]) -> float:
    cacheable = [r for r in records if r.agent in CACHEABLE_AGENTS]
    if not cacheable:
        return 0.0
    return round(sum(1 for r in cacheable if r.cache_hit) / len(cacheable), 3)


def dashboard(
    records: list[TraceRecord], run_count: int, latest_drift: dict[str, Any] | None
) -> dict[str, Any]:
    total_cost = sum(r.cost_usd for r in records)
    verdicts = sum(verdict_counts(records).values())
    timed = [r for r in records if r.latency_ms > 0]
    by_agent: dict[str, list[int]] = defaultdict(list)
    for r in timed:
        by_agent[r.agent].append(r.latency_ms)
    return {
        "total_runs": run_count,
        "total_steps": len(records),
        "cost_per_verdict_usd": round(total_cost / max(1, verdicts), 6),
        "total_cost_usd": round(total_cost, 6),
        "tokens_in": sum(r.tokens_in for r in records),
        "tokens_out": sum(r.tokens_out for r in records),
        "avg_latency_ms": round(sum(r.latency_ms for r in timed) / max(1, len(timed)), 1),
        "cache_hit_rate": cache_hit_rate(records),
        "errors": sum(1 for r in records if r.error and r.error != "blocked_injection"),
        "fallbacks": sum(1 for r in records if is_fallback(r)),
        "approvals": approvals(records),
        "blocked_injections": blocked_injections(records),
        "verdicts": verdict_counts(records),
        "agent_avg_latency_ms": {a: round(sum(v) / len(v), 1) for a, v in sorted(by_agent.items())},
        "latest_drift": latest_drift,
    }


def run_budget(records: list[TraceRecord], limits: dict[str, float] | None) -> dict[str, Any]:
    """Spend of one run (from its traces) against its registered limits."""
    spent = {
        "cost_usd": round(sum(r.cost_usd for r in records), 6),
        "tokens": sum(r.tokens_in + r.tokens_out for r in records),
        "steps": len(records),
    }
    exceeded: list[str] = []
    if limits:
        if spent["cost_usd"] > limits.get("cost_usd", float("inf")):
            exceeded.append("cost_usd")
        if spent["tokens"] > limits.get("tokens", float("inf")):
            exceeded.append("tokens")
        if spent["steps"] > limits.get("steps", float("inf")):
            exceeded.append("steps")
    return {
        "limits": limits,
        "spent": spent,
        "exceeded": exceeded,
        "status": "exceeded" if exceeded else "ok",
        "approvals": approvals(records),
    }


def _gauge(lines: list[str], name: str, help_text: str, value: float | int, kind: str = "gauge") -> None:
    lines.extend([f"# HELP {name} {help_text}", f"# TYPE {name} {kind}", f"{name} {value}"])


def prometheus(dash: dict[str, Any], budgets_exceeded: int) -> str:
    lines: list[str] = []
    _gauge(lines, "ideon_agentops_runs_total", "Runs with at least one trace", dash["total_runs"], "counter")
    _gauge(lines, "ideon_agentops_steps_total", "Trace records received", dash["total_steps"], "counter")
    _gauge(
        lines,
        "ideon_agentops_cost_usd_total",
        "Measured LLM/page cost in USD",
        dash["total_cost_usd"],
        "counter",
    )
    _gauge(
        lines,
        "ideon_agentops_cost_per_verdict_usd",
        "Cost per delivered verdict",
        dash["cost_per_verdict_usd"],
    )
    _gauge(lines, "ideon_agentops_tokens_in_total", "Prompt tokens", dash["tokens_in"], "counter")
    _gauge(lines, "ideon_agentops_tokens_out_total", "Completion tokens", dash["tokens_out"], "counter")
    _gauge(lines, "ideon_agentops_avg_latency_ms", "Mean step latency", dash["avg_latency_ms"])
    _gauge(lines, "ideon_agentops_cache_hit_rate", "Step cache hit rate", dash["cache_hit_rate"])
    _gauge(lines, "ideon_agentops_errors_total", "Traces with an error", dash["errors"], "counter")
    _gauge(
        lines,
        "ideon_agentops_fallbacks_total",
        "Deterministic *-offline fallbacks used",
        dash["fallbacks"],
        "counter",
    )
    _gauge(
        lines, "ideon_agentops_approvals_total", "Budget approvals requested", dash["approvals"], "counter"
    )
    _gauge(
        lines,
        "ideon_agentops_blocked_injections_total",
        "Prompt-injection fragments blocked or removed",
        dash["blocked_injections"],
        "counter",
    )
    _gauge(lines, "ideon_agentops_budgets_exceeded", "Runs over their registered budget", budgets_exceeded)
    lines.extend(
        [
            "# HELP ideon_agentops_agent_avg_latency_ms Mean latency per agent",
            "# TYPE ideon_agentops_agent_avg_latency_ms gauge",
        ]
    )
    for agent, ms in dash["agent_avg_latency_ms"].items():
        lines.append(f'ideon_agentops_agent_avg_latency_ms{{agent="{agent}"}} {ms}')
    lines.extend(
        [
            "# HELP ideon_agentops_verdicts_total Verdicts by label",
            "# TYPE ideon_agentops_verdicts_total counter",
        ]
    )
    for label in VERDICT_LABELS:
        lines.append(f'ideon_agentops_verdicts_total{{verdict="{label}"}} {dash["verdicts"].get(label, 0)}')
    drift = dash.get("latest_drift")
    if drift:
        if drift.get("freshness_ratio") is not None:
            _gauge(
                lines, "ideon_agentops_drift_freshness_ratio", "KB freshness ratio", drift["freshness_ratio"]
            )
        _gauge(lines, "ideon_agentops_drift_niches_covered", "Niches covered", drift.get("niches_covered", 0))
        _gauge(
            lines,
            "ideon_agentops_drift_verdict_shift",
            "Verdict distribution shift since the previous drift report",
            drift.get("verdict_shift", 0.0),
        )
        _gauge(
            lines,
            "ideon_agentops_drift_alert",
            "1 when the latest drift report alerts",
            int(drift.get("alert", False)),
        )
    return "\n".join(lines) + "\n"
