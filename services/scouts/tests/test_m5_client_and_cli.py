"""M5 client backoff/budget behaviour and CLI -> KB ingest -> AgentOps notification."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from services.scouts.src import common, ingest
from services.scouts.src import main as scouts_main
from services.scouts.src.common import PAGE_BUDGET, RUN_ID, FetchError, _fetch_via_m5


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _ok(content: str, status: int = 200) -> httpx.Response:
    return httpx.Response(200, json={"status_code": status, "content": content})


@pytest.mark.asyncio
async def test_m5_client_retries_rate_limit_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"detail": "Rate limit exceeded for api.github.com"})
        if calls["n"] == 2:
            return _ok("rate limited upstream", status=429)
        return _ok("payload")

    async with _client(handler) as client:
        assert await _fetch_via_m5(client, "https://api.github.com/x", source="github") == "payload"
    assert calls["n"] == 3


@pytest.mark.asyncio
async def test_m5_client_gives_up_and_budget_is_not_retried() -> None:
    n = {"c": 0}

    def always_503(request: httpx.Request) -> httpx.Response:
        n["c"] += 1
        return httpx.Response(503, json={"detail": "down"})

    async with _client(always_503) as client:
        with pytest.raises(FetchError):
            await _fetch_via_m5(client, "https://api.github.com/x", source="github")
    assert n["c"] == 4  # initial try + 3 retries

    n["c"] = 0

    def budget(request: httpx.Request) -> httpx.Response:
        n["c"] += 1
        return httpx.Response(429, json={"detail": "Page budget exceeded for run 'r' (5/5)"})

    async with _client(budget) as client:
        with pytest.raises(FetchError, match="budget"):
            await _fetch_via_m5(client, "https://api.github.com/x", source="github")
    assert n["c"] == 1


@pytest.mark.asyncio
async def test_m5_client_non_retriable_status_and_run_headers() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["headers"] = dict(request.headers)
        seen["body"] = json.loads(request.content)
        return _ok("gone", status=404)

    RUN_ID.set("run_x")
    PAGE_BUDGET.set(7)
    async with _client(handler) as client:
        with pytest.raises(FetchError) as exc:
            await _fetch_via_m5(client, "https://api.github.com/x", source="github", method="POST", body="{}")
    assert exc.value.status == 404
    assert seen["headers"]["x-ideon-run-id"] == "run_x" and seen["headers"]["x-ideon-page-budget"] == "7"
    assert seen["body"]["method"] == "POST" and seen["body"]["body"] == "{}"


@pytest.mark.asyncio
async def test_throttle_enforces_min_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCOUT_THROTTLE_SCALE", "1")
    slept: list[float] = []

    async def fake_sleep(s: float) -> None:
        slept.append(s)

    monkeypatch.setattr(common, "_sleep", fake_sleep)
    common._last_call.pop("yc", None)
    await common.throttle("yc")
    await common.throttle("yc")
    assert len(slept) == 1 and 0 < slept[0] <= common.SOURCE_POLICY["yc"].min_interval + 1e-6


def _mock_kb(responses: list[httpx.Response], received: list[Any]) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        received.append((request.url.path, json.loads(request.content)))
        return responses.pop(0) if len(responses) > 1 else responses[0]

    real = httpx.AsyncClient

    def factory(*a: Any, **kw: Any) -> httpx.AsyncClient:
        return real(transport=httpx.MockTransport(handler))

    return factory


@pytest.mark.asyncio
async def test_post_to_kb_batches_and_notify_is_best_effort(monkeypatch: pytest.MonkeyPatch) -> None:
    from ideon_schemas import IdeaCard

    cards = [
        IdeaCard(id=f"c{i}", name="n", summary="s", source="github", url=f"https://x.com/{i}", text="t")
        for i in range(5)
    ]
    received: list[Any] = []
    ok = httpx.Response(200, json={"added": 2, "dropped": 0, "total_cards": 10})
    monkeypatch.setattr(ingest.httpx, "AsyncClient", _mock_kb([ok], received))
    out = await ingest.post_to_kb(cards, "run1", base_url="http://kb", batch_size=2)
    assert out["added"] == 6 and out["errors"] == [] and len(received) == 3
    assert received[0][0] == "/ingest" and received[0][1]["run_id"] == "run1"
    assert await ingest.notify_agentops({"run_id": "run1"}, base_url="http://agentops") is True
    assert received[-1][0] == "/ingest-complete" and received[-1][1]["run_id"] == "run1"

    def boom(*a: Any, **kw: Any) -> Any:
        raise httpx.ConnectError("agentops down")

    monkeypatch.setattr(ingest.httpx, "AsyncClient", boom)
    assert await ingest.notify_agentops({"run_id": "x"}, base_url="http://nowhere") is False


def test_cli_posts_to_kb_and_notifies_agentops(capsys: pytest.CaptureFixture[str]) -> None:
    from ideon_schemas import IdeaCard

    card = IdeaCard(id="c1", name="n", summary="s", source="hackernews", url="https://x.com/1", text="t")
    kb = AsyncMock(return_value={"added": 1, "dropped": 0, "total_cards": 1, "errors": []})
    notify = AsyncMock(return_value=True)
    sources = AsyncMock(return_value=([card], {"hackernews": {"fetched": 1, "error": None}}))
    with (
        patch.object(scouts_main, "run_sources", sources),
        patch.object(scouts_main, "post_to_kb", kb),
        patch.object(scouts_main, "notify_agentops", notify),
    ):
        code = scouts_main.main_cli(["--source", "hn", "--limit", "5", "--run-id", "r9"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ingested"] == 1 and out["run_id"] == "r9"
    kb.assert_awaited_once()
    assert kb.await_args is not None and kb.await_args.args[1] == "r9"
    notify.assert_awaited_once()


def test_cli_dry_run_and_failure_exit_codes() -> None:
    kb = AsyncMock()
    failing = AsyncMock(return_value=([], {"yc": {"fetched": 0, "error": "FetchError: down"}}))
    with patch.object(scouts_main, "run_sources", failing), patch.object(scouts_main, "post_to_kb", kb):
        assert scouts_main.main_cli(["--source", "yc", "--dry-run"]) == 1
    kb.assert_not_awaited()


def test_scout_endpoint_isolates_sources_and_502_when_all_fail() -> None:
    client = TestClient(scouts_main.app)
    failing = AsyncMock(return_value=([], {"yc": {"fetched": 0, "error": "boom"}}))
    with patch.object(scouts_main, "run_sources", failing):
        resp = client.post("/scout", json={"sources": ["yc"], "ingest": False})
    assert resp.status_code == 502
