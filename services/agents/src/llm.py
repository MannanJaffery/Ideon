"""Shared Groq LLM client: JSON-schema validated output, one retry, token/latency accounting.

The API key is read from ``GROQ_API_KEY`` at call time and never logged. Without a key (or when the model
output stays invalid) callers fall back to clearly-marked deterministic ``*-offline`` agents.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

logger = logging.getLogger("ideon.agents.llm")

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "openai/gpt-oss-120b"
FALLBACK_MODEL = "openai/gpt-oss-20b"
MAX_429_RETRIES = 3
MAX_RETRY_AFTER_S = 20.0
CACHE_MAX = 256
OFFLINE_MODEL = "heuristic-offline"

STATS: dict[str, int] = {
    "llm_calls": 0,
    "llm_retries": 0,
    "llm_invalid_output": 0,
    "fallbacks": 0,
    "tokens_in": 0,
    "tokens_out": 0,
    "rate_limited": 0,
    "model_fallbacks": 0,
    "cache_hits": 0,
}

_CACHE: dict[str, tuple[Any, dict[str, Any]]] = {}
_SEM: dict[int, asyncio.Semaphore] = {}
_COOLDOWN: dict[str, float] = {}  # model -> monotonic time until which it is rate limited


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


def fallback_model_name() -> str:
    return os.getenv("GROQ_FALLBACK_MODEL", FALLBACK_MODEL)


def _semaphore() -> asyncio.Semaphore:
    """Per-event-loop limit on parallel LLM calls (free tier is ~8000 TPM)."""
    loop_id = id(asyncio.get_running_loop())
    if loop_id not in _SEM:
        _SEM.clear()
        _SEM[loop_id] = asyncio.Semaphore(int(os.getenv("LLM_CONCURRENCY", "2")))
    return _SEM[loop_id]


def clear_cache() -> None:
    _CACHE.clear()


def extract_json_object(text: str) -> Any:
    """Parse a JSON object from raw text, tolerating code fences and prose around it."""
    text = (text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    candidate = fence.group(1) if fence else None
    if candidate is None:
        brace = re.search(r"\{.*\}", text, re.DOTALL)
        candidate = brace.group(0) if brace else text
    return json.loads(candidate)


def _error_text(resp: httpx.Response) -> str:
    try:
        return json.dumps(resp.json())[:400]
    except ValueError:
        return resp.text[:400]


def _retry_after(resp: httpx.Response, attempt: int) -> float:
    try:
        wait = float(resp.headers.get("retry-after", ""))
    except ValueError:
        wait = 2.0 * (2**attempt)
    return max(0.0, wait)


async def _post(key: str, payload: dict[str, Any]) -> httpx.Response:
    """POST one completion; honours 429 Retry-After with bounded backoff."""
    resp: httpx.Response | None = None
    for attempt in range(MAX_429_RETRIES + 1):
        try:
            async with _semaphore(), http_client() as client:
                resp = await client.post(
                    f"{base_url()}/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise LLMUnavailable(f"{type(exc).__name__}: {exc}") from exc
        if resp.status_code != 429 or attempt == MAX_429_RETRIES:
            return resp
        STATS["rate_limited"] += 1
        wait = _retry_after(resp, attempt)
        if wait > MAX_RETRY_AFTER_S:  # e.g. daily quota: do not block, let the caller use another model
            _COOLDOWN[str(payload.get("model"))] = time.monotonic() + wait
            return resp
        await asyncio.sleep(wait)
    assert resp is not None  # pragma: no cover
    return resp


async def _complete(
    key: str, model: str, messages: list[dict[str, str]], max_tokens: int, temperature: float
) -> tuple[str, int, int]:
    """One logical completion on one model: reasoning_effort low, json mode, degrade on 400s."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    if model.startswith("openai/gpt-oss"):
        payload["reasoning_effort"] = "low"
    for _ in range(3):
        STATS["llm_calls"] += 1
        resp = await _post(key, payload)
        if resp.status_code == 200:
            body = resp.json()
            usage = body.get("usage") or {}
            content = (body.get("choices") or [{}])[0].get("message", {}).get("content") or ""
            return content, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        err = _error_text(resp)
        if resp.status_code == 400 and "reasoning_effort" in err and "reasoning_effort" in payload:
            payload.pop("reasoning_effort")
            continue
        if resp.status_code == 400 and "json_validate_failed" in err and "response_format" in payload:
            payload.pop("response_format")  # reasoning models: retry as plain text, extract JSON ourselves
            continue
        raise LLMUnavailable(f"provider HTTP {resp.status_code} ({model}): {err[:160]}")
    raise LLMUnavailable(f"provider rejected request ({model})")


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

    Tries the configured model, then ``FALLBACK_MODEL`` on provider errors. Identical calls are cached.
    Raises LLMUnavailable (no key / transport / provider error) or LLMOutputInvalid.
    """
    key = api_key()
    if not key:
        raise LLMUnavailable("GROQ_API_KEY is not set")
    max_tokens = max(max_tokens, 1500)  # reasoning models spend completion tokens thinking
    primary = model_name()
    cache_key = hashlib.sha256(
        json.dumps([primary, system, user, temperature, model_cls.__name__]).encode()
    ).hexdigest()
    use_cache = os.getenv("LLM_CACHE", "1") != "0"
    if use_cache and cache_key in _CACHE:
        STATS["cache_hits"] += 1
        cached, meta = _CACHE[cache_key]
        return cached.model_copy(deep=True), AgentCall(agent=agent, model=meta["model"], message="cache hit")
    models = [primary] + ([fallback_model_name()] if fallback_model_name() != primary else [])
    now = time.monotonic()
    ready = [m for m in models if _COOLDOWN.get(m, 0.0) <= now]
    models = ready or models  # every model cooling down: still try (the provider may have recovered)
    messages: list[dict[str, str]] = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    call = AgentCall(agent=agent, model=primary)
    t0 = time.perf_counter()
    last_error = ""
    provider_error: LLMUnavailable | None = None
    for mi, model in enumerate(models):
        call.model = model
        if mi:
            STATS["model_fallbacks"] += 1
        msgs = list(messages)
        for attempt in range(2):
            try:
                content, tin, tout = await _complete(key, model, msgs, max_tokens, temperature)
            except LLMUnavailable as exc:
                provider_error = exc
                break
            provider_error = None
            call.tokens_in += tin
            call.tokens_out += tout
            STATS["tokens_in"] += tin
            STATS["tokens_out"] += tout
            try:
                parsed = model_cls.model_validate(extract_json_object(content))
            except (ValueError, ValidationError) as exc:
                last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                STATS["llm_invalid_output"] += 1
                if attempt == 0:
                    STATS["llm_retries"] += 1
                    call.retries = 1
                    msgs = [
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
            else:
                call.latency_ms = int((time.perf_counter() - t0) * 1000)
                if use_cache and len(_CACHE) >= CACHE_MAX:
                    _CACHE.pop(next(iter(_CACHE)))
                if use_cache:
                    _CACHE[cache_key] = (parsed.model_copy(deep=True), {"model": model})
                return parsed, call
    call.latency_ms = int((time.perf_counter() - t0) * 1000)
    assert provider_error is not None
    raise provider_error
