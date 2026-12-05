"""Per-run budgets: estimated spend of the next step vs MAX_COST/TOKENS/PAGES/STEPS limits."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import OrchestratorSettings
from .models import Call
from .state import RunState


@dataclass(frozen=True)
class Estimate:
    """A priori resource estimate for one step (documented rule-of-thumb prompt/page sizes)."""

    tokens_in: int = 0
    tokens_out: int = 0
    pages: int = 0
    model: str | None = None
    action: str | None = None  # label shown to the user (defaults to the step name)


# Typical sizes: one scorer call ~900 in / 150 out x 6 dimensions; the 3-round debate runs
# Ideator + Gap Analyst + Skeptic + Critic per round; scouting fetches ~8 pages per source x 3 sources.
ESTIMATES: dict[str, Estimate] = {
    "estimate": Estimate(tokens_in=900, tokens_out=250),
    "scorers": Estimate(tokens_in=5400, tokens_out=900),
    "ideation": Estimate(tokens_in=24000, tokens_out=6300),
    "scouting": Estimate(pages=24, action="deep_search"),
}


def call_cost(cfg: OrchestratorSettings, call: Call) -> float:
    """USD cost of a measured call from real token counts (per-model when reported) plus fetched pages."""
    cost = call.pages * cfg.page_cost_usd
    if call.usage_models:
        for model, use in call.usage_models.items():
            p_in, p_out = cfg.price_for(model)
            cost += (use.get("tokens_in", 0) * p_in + use.get("tokens_out", 0) * p_out) / 1_000_000
    elif call.tokens_in or call.tokens_out:
        p_in, p_out = cfg.price_for(call.model)
        cost += (call.tokens_in * p_in + call.tokens_out * p_out) / 1_000_000
    return cost


def estimate_cost(cfg: OrchestratorSettings, est: Estimate) -> float:
    p_in, p_out = cfg.price_for(est.model)
    return (est.tokens_in * p_in + est.tokens_out * p_out) / 1_000_000 + est.pages * cfg.page_cost_usd


def limits_of(run: RunState, cfg: OrchestratorSettings) -> dict[str, float]:
    return run.limits or cfg.limits()


def exceeded(run: RunState, est: Estimate, cfg: OrchestratorSettings) -> list[str]:
    """Which limits the step would cross if it spent its estimate (empty list = within budget)."""
    lim = limits_of(run, cfg)
    reasons: list[str] = []
    cost = estimate_cost(cfg, est)
    if run.cost_usd + cost > lim["cost_usd"] + 1e-12:
        reasons.append(f"cost ${run.cost_usd + cost:.4f} > ${lim['cost_usd']:.4f}")
    tokens = est.tokens_in + est.tokens_out
    if run.tokens_in + run.tokens_out + tokens > lim["tokens"]:
        reasons.append(f"tokens {run.tokens_in + run.tokens_out + tokens} > {int(lim['tokens'])}")
    if run.pages + est.pages > lim["pages"]:
        reasons.append(f"pages {run.pages + est.pages} > {int(lim['pages'])}")
    if run.steps_executed + 1 > lim["steps"]:
        reasons.append(f"steps {run.steps_executed + 1} > {int(lim['steps'])}")
    return reasons


def pending_approval(
    run: RunState, step: str, est: Estimate, reasons: list[str], cfg: OrchestratorSettings
) -> dict[str, Any]:
    return {
        "action": est.action or step.split(":")[-1],
        "step": step,
        "estimated_cost_usd": round(estimate_cost(cfg, est), 6),
        "estimated_tokens": est.tokens_in + est.tokens_out,
        "estimated_pages": est.pages,
        "reason": f"Step '{step}' would exceed the run budget ({'; '.join(reasons)}).",
    }


def extend_limits(run: RunState, est: Estimate, cfg: OrchestratorSettings) -> None:
    """Approval raises each limit just enough to cover the approved step's estimated spend."""
    lim = dict(limits_of(run, cfg))
    lim["cost_usd"] = max(lim["cost_usd"], run.cost_usd + estimate_cost(cfg, est))
    lim["tokens"] = max(lim["tokens"], float(run.tokens_in + run.tokens_out + est.tokens_in + est.tokens_out))
    lim["pages"] = max(lim["pages"], float(run.pages + est.pages))
    lim["steps"] = max(lim["steps"], float(run.steps_executed + 1))
    run.limits = lim
    run.budget_usd = lim["cost_usd"]
