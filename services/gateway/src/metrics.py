"""Process-local counters rendered on the gateway /metrics endpoint (Prometheus text format)."""

from __future__ import annotations

from collections import Counter

COUNTERS: Counter[str] = Counter()

HELP = {
    "requests_total": "HTTP requests handled (excluding health probes)",
    "rate_limited_total": "Requests rejected with 429",
    "persisted_verdicts_total": "Verdict versions stored in history",
    "validate_cache_hits_total": "Validate requests answered from the versioned cache",
    "validate_cache_misses_total": "Validate requests that started a run",
}


def inc(name: str, amount: int = 1) -> None:
    COUNTERS[name] += amount


def render(extra: dict[str, int | float] | None = None) -> str:
    lines: list[str] = []
    for name, help_text in HELP.items():
        lines += [
            f"# HELP ideon_gateway_{name} {help_text}",
            f"# TYPE ideon_gateway_{name} counter",
            f"ideon_gateway_{name} {COUNTERS.get(name, 0)}",
        ]
    for name, value in (extra or {}).items():
        lines += [f"# TYPE {name} counter", f"{name} {value}"]
    return "\n".join(lines) + "\n"
