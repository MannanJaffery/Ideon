"""Unit tests for the budget gate arithmetic (limits, estimates, approval payload, limit extension)."""

from __future__ import annotations

import pytest

from services.orchestrator.src import budget
from services.orchestrator.src.budget import Estimate
from services.orchestrator.src.config import OrchestratorSettings
from services.orchestrator.src.models import Call
from services.orchestrator.src.state import RunState


def cfg(**kw: float) -> OrchestratorSettings:
    return OrchestratorSettings(
        max_cost_usd=kw.get("cost", 0.25),
        max_tokens=int(kw.get("tokens", 60000)),
        max_pages=int(kw.get("pages", 20)),
        max_steps=int(kw.get("steps", 80)),
        page_cost_usd=kw.get("page_cost", 0.0),
    )


def run_state(settings: OrchestratorSettings, **spent: float) -> RunState:
    run = RunState(run_id="r", workflow="validate", user_id="u")
    run.limits = settings.limits()
    run.budget_usd = run.limits["cost_usd"]
    run.cost_usd = spent.get("cost", 0.0)
    run.tokens_in = int(spent.get("tokens_in", 0))
    run.tokens_out = int(spent.get("tokens_out", 0))
    run.pages = int(spent.get("pages", 0))
    run.steps_executed = int(spent.get("steps", 0))
    return run


def test_within_budget_when_nothing_would_cross_a_limit() -> None:
    settings = cfg()
    assert (
        budget.exceeded(run_state(settings), Estimate(tokens_in=1000, tokens_out=500, pages=5), settings)
        == []
    )


@pytest.mark.parametrize(
    ("settings_kw", "spent", "est", "needle"),
    [
        ({"cost": 0.001}, {}, Estimate(tokens_in=5400, tokens_out=900), "cost"),
        ({"tokens": 1000}, {"tokens_in": 800}, Estimate(tokens_in=300, tokens_out=100), "tokens"),
        ({"pages": 10}, {"pages": 8}, Estimate(pages=5), "pages"),
        ({"steps": 3}, {"steps": 3}, Estimate(), "steps"),
    ],
)
def test_each_limit_triggers_independently(
    settings_kw: dict[str, float], spent: dict[str, float], est: Estimate, needle: str
) -> None:
    settings = cfg(**settings_kw)
    reasons = budget.exceeded(run_state(settings, **spent), est, settings)
    assert len(reasons) == 1 and needle in reasons[0]


def test_limits_are_inclusive_a_step_that_lands_exactly_on_the_cap_is_allowed() -> None:
    settings = cfg(pages=10, tokens=1500, steps=4)
    run = run_state(settings, pages=5, tokens_in=1000, steps=3)
    assert budget.exceeded(run, Estimate(pages=5, tokens_in=300, tokens_out=200), settings) == []
    assert budget.exceeded(run, Estimate(pages=6), settings) != []


def test_estimate_cost_uses_the_price_table_and_page_cost() -> None:
    settings = cfg(page_cost=0.01)
    est = Estimate(tokens_in=1_000_000, tokens_out=1_000_000, pages=10, model="llama-3.3-70b-versatile")
    assert budget.estimate_cost(settings, est) == pytest.approx(0.59 + 0.79 + 0.10)
    free = Estimate(tokens_in=10**6, model="ideator-offline")
    assert budget.estimate_cost(settings, free) == 0.0


def test_call_cost_prefers_per_model_usage_over_aggregate_tokens() -> None:
    settings = cfg()
    call = Call(
        "llm_call",
        "a",
        "m",
        model="llama-3.3-70b-versatile",
        tokens_in=5,
        tokens_out=5,  # ignored: usage_models is authoritative
        usage_models={"llama-3.1-8b-instant": {"tokens_in": 1_000_000, "tokens_out": 0}},
    )
    assert budget.call_cost(settings, call) == pytest.approx(0.05)
    assert budget.call_cost(settings, Call("tool_call", "scout", "m", pages=3)) == 0.0


def test_pending_approval_payload_names_the_action_and_the_estimate() -> None:
    settings = cfg(pages=5)
    run = run_state(settings)
    est = budget.ESTIMATES["scouting"]
    reasons = budget.exceeded(run, est, settings)
    pending = budget.pending_approval(run, "idea:x:scouting", est, reasons, settings)
    assert pending["action"] == "deep_search" and pending["step"] == "idea:x:scouting"
    assert pending["estimated_pages"] == 24 and "pages" in pending["reason"]
    scorers = budget.pending_approval(run, "scorers", budget.ESTIMATES["scorers"], ["cost"], settings)
    assert scorers["action"] == "scorers" and scorers["estimated_tokens"] == 6300


def test_extend_limits_raises_only_what_the_approved_step_needs() -> None:
    settings = cfg(cost=0.01, tokens=2000, pages=10, steps=5)
    run = run_state(settings, cost=0.009, tokens_in=1500, pages=9, steps=4)
    est = Estimate(tokens_in=2000, tokens_out=500, pages=5)
    assert budget.exceeded(run, est, settings)
    budget.extend_limits(run, est, settings)
    assert run.limits["pages"] == 14 and run.limits["tokens"] == 4000 and run.limits["steps"] == 5
    assert run.limits["cost_usd"] >= 0.009 and run.budget_usd == run.limits["cost_usd"]
    assert budget.exceeded(run, est, settings) == []  # now the approved step fits
    bigger = Estimate(tokens_in=5000)
    assert budget.exceeded(run, bigger, settings)  # but the approval does not cover other spend


def test_limits_fall_back_to_settings_for_legacy_runs_without_stored_limits() -> None:
    settings = cfg(pages=7)
    run = RunState(run_id="r", workflow="validate", user_id="u")
    assert budget.limits_of(run, settings)["pages"] == 7
