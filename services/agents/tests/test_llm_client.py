"""Shared LLM client: reasoning-model quirks, 429 backoff, model fallback, cache, accounting."""

from __future__ import annotations

import httpx
import pytest
from pydantic import BaseModel

from services.agents.src import llm

from .conftest import GroqMock, completion


class Out(BaseModel):
    answer: str


async def _ask() -> tuple[Out, llm.AgentCall]:
    return await llm.chat_json(agent="t", system="s", user="u", model_cls=Out, max_tokens=50)


async def test_defaults_low_reasoning_generous_tokens_and_usage(groq: GroqMock) -> None:
    groq.responder = lambda body: completion({"answer": "ok"}, 321, 77)
    out, call = await _ask()
    body = groq.requests[0]
    assert out.answer == "ok" and call.model == "openai/gpt-oss-120b"
    assert body["reasoning_effort"] == "low" and body["max_tokens"] >= 1500
    assert (call.tokens_in, call.tokens_out) == (321, 77)


async def test_json_validate_failed_retries_without_response_format(groq: GroqMock) -> None:
    def respond(body: dict) -> httpx.Response:
        if "response_format" in body:
            return httpx.Response(400, json={"error": {"code": "json_validate_failed"}})
        return completion('Sure! Here it is:\n```json\n{"answer": "extracted"}\n```')

    groq.responder = respond
    out, _ = await _ask()
    assert out.answer == "extracted" and "response_format" not in groq.requests[-1]


async def test_reasoning_effort_rejected_is_omitted(groq: GroqMock) -> None:
    def respond(body: dict) -> httpx.Response:
        if "reasoning_effort" in body:
            return httpx.Response(400, json={"error": {"message": "unsupported reasoning_effort"}})
        return completion({"answer": "x"})

    groq.responder = respond
    assert (await _ask())[0].answer == "x"


async def test_429_honours_retry_after(groq: GroqMock, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(s: float) -> None:
        sleeps.append(s)

    monkeypatch.setattr(llm.asyncio, "sleep", fake_sleep)
    calls = {"n": 0}

    def respond(body: dict) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "3"}, json={})
        return completion({"answer": "after wait"})

    groq.responder = respond
    assert (await _ask())[0].answer == "after wait" and sleeps == [3.0]


async def test_falls_back_to_second_model_on_provider_error(groq: GroqMock) -> None:
    groq.responder = lambda body: (
        httpx.Response(404, json={"error": "model_not_found"})
        if body["model"] == "openai/gpt-oss-120b"
        else completion({"answer": "small"})
    )
    out, call = await _ask()
    assert out.answer == "small" and call.model == "openai/gpt-oss-20b"


async def test_identical_calls_are_cached(groq: GroqMock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_CACHE", "1")
    groq.responder = lambda body: completion({"answer": "once"})
    await _ask()
    out, _ = await _ask()
    assert out.answer == "once" and len(groq.requests) == 1


async def test_total_failure_raises_unavailable(groq: GroqMock) -> None:
    groq.responder = lambda body: httpx.Response(500, json={})
    with pytest.raises(llm.LLMUnavailable):
        await _ask()


async def test_long_retry_after_does_not_block_and_cools_model_down(groq: GroqMock) -> None:
    llm._COOLDOWN.clear()
    groq.responder = lambda body: (
        httpx.Response(429, headers={"retry-after": "252"}, json={"error": "TPD"})
        if body["model"] == "openai/gpt-oss-120b"
        else completion({"answer": "20b"})
    )
    out, call = await _ask()
    assert out.answer == "20b" and call.model == "openai/gpt-oss-20b"
    n = len(groq.requests)
    await _ask()  # the exhausted model is skipped while cooling down
    assert all(r["model"] == "openai/gpt-oss-20b" for r in groq.requests[n:])
    llm._COOLDOWN.clear()
