"""Orchestrator (M3) configuration. Read from the environment; mutable so tests can override."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


def _timeouts() -> dict[str, float]:
    """Per-step wall-clock timeouts in seconds (STEP_TIMEOUTS_JSON overrides individual entries)."""
    base = {
        "intake": 10.0,
        "niche_analysis": 20.0,
        "evidence": 30.0,
        "scouting": 60.0,
        "estimate": 30.0,
        "scorers": 90.0,
        "verdict": 20.0,
        "persist": 15.0,
        "ideation": 180.0,
    }
    base.update({k: float(v) for k, v in json.loads(_env("STEP_TIMEOUTS_JSON", "{}")).items()})
    return base


def _prices() -> dict[str, tuple[float, float]]:
    """USD per 1M (input, output) tokens. MODEL_PRICES_JSON={"model": [in, out]} overrides/extends."""
    table: dict[str, tuple[float, float]] = {
        "llama-3.3-70b-versatile": (0.59, 0.79),
        "llama-3.1-8b-instant": (0.05, 0.08),
        "default": (0.59, 0.79),
    }
    for model, pair in json.loads(_env("MODEL_PRICES_JSON", "{}")).items():
        table[model] = (float(pair[0]), float(pair[1]))
    return table


@dataclass
class OrchestratorSettings:
    kb_url: str = field(default_factory=lambda: _env("KB_URL", "http://localhost:8003"))
    tool_layer_url: str = field(default_factory=lambda: _env("TOOL_LAYER_URL", "http://localhost:8002"))
    agents_url: str = field(default_factory=lambda: _env("AGENTS_URL", "http://localhost:8004"))
    verdict_url: str = field(default_factory=lambda: _env("VERDICT_URL", "http://localhost:8006"))
    agentops_url: str = field(default_factory=lambda: _env("AGENTOPS_URL", "http://localhost:8007"))
    scouts_url: str = field(default_factory=lambda: _env("SCOUTS_URL", "http://localhost:8008"))
    gateway_url: str = field(default_factory=lambda: _env("GATEWAY_URL", "http://localhost:8000"))
    internal_token: str = field(default_factory=lambda: _env("INTERNAL_TOKEN", "dev-internal-token"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL", "redis://localhost:6379/0"))
    state_dir: str = field(
        default_factory=lambda: _env("STATE_DIR", os.path.join(tempfile.gettempdir(), "ideon_state"))
    )
    # Per-run budgets (a step whose estimated spend would cross a limit needs human approval).
    max_cost_usd: float = field(
        default_factory=lambda: _float("MAX_COST_USD", _float("MAX_COST_USD_PER_RUN", 0.25))
    )
    max_tokens: int = field(default_factory=lambda: _int("MAX_TOKENS", 60000))
    max_pages: int = field(default_factory=lambda: _int("MAX_PAGES", 20))
    max_steps: int = field(default_factory=lambda: _int("MAX_STEPS", 80))
    page_cost_usd: float = field(default_factory=lambda: _float("PAGE_COST_USD", 0.0))
    model_prices: dict[str, tuple[float, float]] = field(default_factory=_prices)
    cache_salt: str = field(default_factory=lambda: _env("STEP_CACHE_SALT", ""))
    cache_ttls: dict[str, int] = field(
        default_factory=lambda: {"evidence": 900, "estimate": 21600, "scorers": 21600}
    )
    heartbeat_seconds: float = field(default_factory=lambda: _float("SSE_HEARTBEAT_SECONDS", 15.0))
    step_timeouts: dict[str, float] = field(default_factory=_timeouts)
    default_step_timeout: float = field(default_factory=lambda: _float("STEP_TIMEOUT_DEFAULT", 60.0))
    retry_attempts: int = field(default_factory=lambda: _int("RETRY_ATTEMPTS", 3))
    retry_base_delay: float = field(default_factory=lambda: _float("RETRY_BASE_DELAY", 0.4))
    retry_factor: float = field(default_factory=lambda: _float("RETRY_FACTOR", 2.0))

    def price_for(self, model: str | None) -> tuple[float, float]:
        """(input, output) USD per 1M tokens. Local/offline components cost nothing."""
        if not model:
            return self.model_prices["default"]
        name = model.removeprefix("groq/")
        if name in self.model_prices:
            return self.model_prices[name]
        if "offline" in name or name.startswith(("local", "scorer-lora", "heuristic")):
            return (0.0, 0.0)
        return self.model_prices["default"]

    def limits(self) -> dict[str, float]:
        return {
            "cost_usd": self.max_cost_usd,
            "tokens": float(self.max_tokens),
            "pages": float(self.max_pages),
            "steps": float(self.max_steps),
        }

    def timeout_for(self, step: str) -> float:
        key = step.split(":")[-1]
        return self.step_timeouts.get(key, self.default_step_timeout)


settings = OrchestratorSettings()
