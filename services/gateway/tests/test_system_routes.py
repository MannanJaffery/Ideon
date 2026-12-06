"""C11: /system/* routes per contract (trace, prompts, status, agentops) and gateway /metrics."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
from fastapi.testclient import TestClient

from services.gateway.src.repositories.run_repo import RunRepository
from services.gateway.src.routes import health as health_routes

from .conftest import register
from .helpers import user_id_from_headers

TRACE = [
    {
        "run_id": "run_t",
        "step_id": 1,
        "agent": "ideator",
        "kind": "llm_call",
        "tokens_in": 1200,
        "tokens_out": 300,
        "cost_usd": 0.001,
        "latency_ms": 800,
    }
]
REGISTRY = {
    "prompts": [{"name": "ideator", "version": "v1", "sha": "abc123abc123", "sha256": "f" * 64, "file": "x"}],
    "rubrics": [{"name": "demand_pain", "version": "v3", "sha": "def456def456", "sha256": "e" * 64}],
    "bundle": {"prompts": "p", "rubrics": "r"},
}


def agentops(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/runs/run_t/trace":
        return httpx.Response(200, json=TRACE)
    if request.url.path.endswith("/trace"):
        return httpx.Response(404, json={"detail": "Trace not found"})
    if request.url.path == "/registry":
        return httpx.Response(200, json=REGISTRY)
    if request.url.path == "/dashboard":
        return httpx.Response(200, json={"total_runs": 3, "fallbacks": 1, "approvals": 2})
    return httpx.Response(200, json={"status": "ok"})


def test_run_trace_is_proxied_only_for_the_owner(client: TestClient, mock_http: Callable[..., Any]) -> None:
    mock_http(agentops, health_routes)
    alice = register(client, "alice@ideon.dev")
    bob = register(client, "bob@ideon.dev")
    session = client.app.state.session_factory()  # type: ignore[attr-defined]
    RunRepository(session).register("run_t", user_id_from_headers(alice), "validate")
    RunRepository(session).register("run_empty", user_id_from_headers(alice), "validate")
    session.close()

    assert client.get("/system/runs/run_t/trace").status_code == 401
    assert client.get("/system/runs/run_t/trace", headers=bob).status_code == 404  # not their run
    assert client.get("/system/runs/unknown/trace", headers=alice).status_code == 404
    ok = client.get("/system/runs/run_t/trace", headers=alice)
    assert ok.status_code == 200 and ok.json()[0]["tokens_in"] == 1200 and ok.json()[0]["cost_usd"] == 0.001
    assert client.get("/system/runs/run_empty/trace", headers=alice).status_code == 404


def test_run_trace_reports_502_when_agentops_is_down(
    client: TestClient, mock_http: Callable[..., Any]
) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    mock_http(down, health_routes)
    alice = register(client, "alice@ideon.dev")
    session = client.app.state.session_factory()  # type: ignore[attr-defined]
    RunRepository(session).register("run_t", user_id_from_headers(alice), "validate")
    session.close()
    assert client.get("/system/runs/run_t/trace", headers=alice).status_code == 502
    assert client.get("/system/prompts", headers=alice).status_code == 502


def test_prompts_route_returns_contract_shape(client: TestClient, mock_http: Callable[..., Any]) -> None:
    mock_http(agentops, health_routes)
    assert client.get("/system/prompts").status_code == 401
    headers = register(client, "alice@ideon.dev")
    data = client.get("/system/prompts", headers=headers).json()
    assert data == {
        "prompts": [{"name": "ideator", "version": "v1", "sha": "abc123abc123"}],
        "rubrics": [{"name": "demand_pain", "version": "v3", "sha": "def456def456"}],
    }


def test_agentops_route_passes_through_and_falls_back_with_full_contract_shape(
    client: TestClient, mock_http: Callable[..., Any]
) -> None:
    headers = register(client, "alice@ideon.dev")
    state = {"down": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if state["down"]:
            raise httpx.ConnectError("refused")
        return agentops(request)

    mock_http(handler, health_routes)
    assert client.get("/system/agentops", headers=headers).json()["approvals"] == 2

    state["down"] = True
    fallback = client.get("/system/agentops", headers=headers).json()
    for key in (
        "total_runs",
        "total_steps",
        "cost_per_verdict_usd",
        "avg_latency_ms",
        "cache_hit_rate",
        "errors",
        "fallbacks",
        "approvals",
        "blocked_injections",
        "agent_avg_latency_ms",
    ):
        assert key in fallback
    assert fallback["available"] is False


def test_status_probes_every_service_concurrently_and_reports_down_ones(
    client: TestClient, mock_http: Callable[..., Any]
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "kb":
            raise httpx.ConnectError("kb refused")
        if request.url.host == "scorer":
            return httpx.Response(503, json={})
        return httpx.Response(200, json={"status": "ok"})

    mock_http(handler, health_routes)
    data = client.get("/system/status").json()
    by_name = {s["name"]: s for s in data["services"]}
    assert set(by_name) == {
        "gateway",
        "orchestrator",
        "tool-layer",
        "kb",
        "agents",
        "scorer",
        "verdict",
        "agentops",
        "scouts",
    }
    assert by_name["kb"]["status"] == "down" and "kb refused" in by_name["kb"]["error"]
    assert by_name["scorer"]["status"] == "degraded" and by_name["agents"]["status"] == "ok"
    assert all("latency_ms" in s for s in data["services"]) and "cache_hits" in data


def test_gateway_metrics_expose_counters(client: TestClient) -> None:
    register(client, "alice@ideon.dev")
    text = client.get("/metrics").text
    for name in (
        "ideon_gateway_requests_total",
        "ideon_gateway_rate_limited_total",
        "ideon_gateway_persisted_verdicts_total",
        "ideon_gateway_validate_cache_hits_total",
        "ideon_cache_hits_total",
    ):
        assert f"# TYPE {name} counter" in text
    requests = next(ln for ln in text.splitlines() if ln.startswith("ideon_gateway_requests_total "))
    assert int(requests.split()[-1]) >= 1
