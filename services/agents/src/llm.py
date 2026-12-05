"""Shared Groq LLM client: JSON-schema validated output, one retry, token/latency accounting.

The API key is read from ``GROQ_API_KEY`` at call time and never logged. Without a key (or when the model
output stays invalid) callers fall back to clearly-marked deterministic ``*-offline`` agents.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

logger = logging.getLogger("ideon.agents.llm")

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "llama-3.3-70b-versatile"
OFFLINE_MODEL = "heuristic-offline"

STATS: dict[str, int] = {
    "llm_calls": 0,
    "llm_retries": 0,
    "llm_invalid_output": 0,
    "fallbacks": 0,
    "tokens_in": 0,
    "tokens_out": 0,
}


class LLMUnavailable(Exception):
    """No API key, network failure or provider error: the caller must use its offline fallback."""


class LLMOutputInvalid(Exception):
    """The model answered but never produced schema-valid JSON (after the single retry)."""


@dataclass
class AgentCall:
    """Measured record of one agent invocation (LLM or deterministic fallback)."""

    agent: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    retries: int = 0
    fallback: bool = False
    offline: bool = False
    error: str | None = None
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class UsageMeter:
    """Accumulates calls of one request and renders the ``usage`` block the orchestrator prices."""

    calls: list[AgentCall] = field(default_factory=list)

    def add(self, call: AgentCall) -> None:
        self.calls.append(call)

    def usage(self) -> dict[str, Any]:
        models: dict[str, dict[str, int]] = {}
        for c in self.calls:
            if c.offline or not (c.tokens_in or c.tokens_out):
                continue
            bucket = models.setdefault(c.model, {"tokens_in": 0, "tokens_out": 0})
            bucket["tokens_in"] += c.tokens_in
            bucket["tokens_out"] += c.tokens_out
        return {
            "tokens_in": sum(m["tokens_in"] for m in models.values()),
            "tokens_out": sum(m["tokens_out"] for m in models.values()),
            "models": models,
            "fallbacks": sum(1 for c in self.calls if c.fallback),
        }


def http_client(timeout: float = 45.0) -> httpx.AsyncClient:
    """Single seam for tests (mock transport)."""
    return httpx.AsyncClient(timeout=timeout)


def api_key() -> str:
    return os.getenv("GROQ_API_KEY", "")


def model_name() -> str:
    return os.getenv("GROQ_MODEL", DEFAULT_MODEL)


def base_url() -> str:
    return os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")


def llm_available() -> bool:
    return bool(api_key())


async def chat_json(
    *,
    agent: str,
    system: str,
    user: str,
    model_cls: type[T],
    max_tokens: int = 1500,
    temperature: float = 0.2,
) -> tuple[T, AgentCall]:
    """Ask the model for JSON matching ``model_cls``; retry once on invalid output.

    Raises LLMUnavailable (no key / transport / provider error) or LLMOutputInvalid.
    """
    key = api_key()
    if not key:
        raise LLMUnavailable("GROQ_API_KEY is not set")
    model = model_name()
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    call = AgentCall(agent=agent, model=model)
    t0 = time.perf_counter()
    last_error = ""
    for attempt in range(2):
        STATS["llm_calls"] += 1
        try:
            async with http_client() as client:
                resp = await client.post(
                    f"{base_url()}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={
                        "model": model,
                        "messages": messages,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                        "response_format": {"type": "json_object"},
                    },
                )
        except httpx.HTTPError as exc:
            call.latency_ms = int((time.perf_counter() - t0) * 1000)
            raise LLMUnavailable(f"{type(exc).__name__}: {exc}") from exc
        if resp.status_code != 200:
            call.latency_ms = int((time.perf_counter() - t0) * 1000)
            raise LLMUnavailable(f"provider HTTP {resp.status_code}")
        body = resp.json()
        usage = body.get("usage") or {}
        call.tokens_in += int(usage.get("prompt_tokens", 0))
        call.tokens_out += int(usage.get("completion_tokens", 0))
        STATS["tokens_in"] += int(usage.get("prompt_tokens", 0))
        STATS["tokens_out"] += int(usage.get("completion_tokens", 0))
        content = ""
        try:
            content = body["choices"][0]["message"]["content"]
            parsed = model_cls.model_validate(json.loads(content))
        except (KeyError, IndexError, ValueError, ValidationError) as exc:
            last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            STATS["llm_invalid_output"] += 1
            if attempt == 0:
                STATS["llm_retries"] += 1
                call.retries = 1
                messages = [
                    *messages,
                    {"role": "assistant", "content": content[:2000]},
                    {
                        "role": "user",
                        "content": (
                            "Your previous reply was not valid JSON for the required schema "
                            f"({last_error}). Reply again with valid JSON only."
                        ),
                    },
                ]
                continue
            call.latency_ms = int((time.perf_counter() - t0) * 1000)
            call.error = last_error
            raise LLMOutputInvalid(last_error) from exc
        call.latency_ms = int((time.perf_counter() - t0) * 1000)
        return parsed, call
    raise LLMOutputInvalid(last_error)  # pragma: no cover - loop always returns or raises
