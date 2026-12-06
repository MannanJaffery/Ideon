"""Agents test fixtures: no real network or API keys, scripted Groq responses."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from ideon_schemas import EvidenceItem, GoalType, StudentProfile

from services.agents.src import llm

PROFILE = StudentProfile(
    user_id="u_1", skills=["python", "react"], hours_per_week=10, weeks_available=10, goal=GoalType.PORTFOLIO
)


def evidence(n: int = 4) -> list[EvidenceItem]:
    quotes = [
        "CI logs are noisy and slow to inspect for small teams.",
        "Flaky tests waste hours; teams wish for an alternative to the existing tool.",
        "Manual triage of build failures is tedious and frustrating.",
        "Open source alternative already exists for log summaries but is hard to configure.",
    ]
    return [
        EvidenceItem(
            evidence_id=f"card_{i}#c0",
            card_id=f"card_{i}",
            quote=quotes[i % len(quotes)],
            source=("github", "hackernews")[i % 2],
            url=f"https://example.com/{i}",
        )
        for i in range(n)
    ]


def completion(content: Any, tokens_in: int = 500, tokens_out: int = 200) -> httpx.Response:
    text = content if isinstance(content, str) else json.dumps(content)
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": text}}],
            "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out},
        },
    )


class GroqMock:
    """Scripted chat-completions endpoint; records every request body."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.headers: list[httpx.Headers] = []
        self.responder: Callable[[dict[str, Any]], httpx.Response] = lambda body: completion({})

    def handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        self.headers.append(request.headers)
        return self.responder(body)

    def agent_of(self, body: dict[str, Any]) -> str:
        system = body["messages"][0]["content"]
        for name in ("Ideator", "Gap Analyst", "Skeptic"):
            if f"You are the {name} agent" in system:
                return name
        return "unknown"


@pytest.fixture(autouse=True)
def _no_real_key(monkeypatch: pytest.MonkeyPatch) -> None:
    llm.clear_cache()
    monkeypatch.setenv("LLM_CACHE", "0")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)


@pytest.fixture()
def groq(monkeypatch: pytest.MonkeyPatch) -> GroqMock:
    mock = GroqMock()
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")

    def client(timeout: float = 45.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(mock.handle))

    monkeypatch.setattr(llm, "http_client", client)
    return mock
