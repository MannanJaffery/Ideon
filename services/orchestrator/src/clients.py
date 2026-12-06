"""HTTP helpers for downstream services (single seam that tests replace with a mock transport)."""

from __future__ import annotations

import copy
import time
from contextvars import ContextVar, Token
from dataclasses import dataclass, field
from typing import Any

import httpx

from .retry import RetryableStatus, ServiceError


@dataclass
class Recording:
    """Every successful downstream exchange of one run (+ step-cache hits), kept for exact replay."""

    exchanges: list[dict[str, Any]] = field(default_factory=list)
    cache_hits: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"exchanges": self.exchanges, "cache_hits": self.cache_hits}

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Recording:
        data = data or {}
        return cls(list(data.get("exchanges", [])), list(data.get("cache_hits", [])))


_recording: ContextVar[Recording | None] = ContextVar("ideon_recording", default=None)


def set_recording(rec: Recording) -> Token[Recording | None]:
    return _recording.set(rec)


def reset_recording(token: Token[Recording | None]) -> None:
    _recording.reset(token)


def current_recording() -> Recording | None:
    return _recording.get()


def new_client(timeout: float = 15.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


async def request_json(
    method: str,
    url: str,
    *,
    json: Any = None,
    timeout: float = 15.0,
    headers: dict[str, str] | None = None,
) -> tuple[Any, int]:
    """Call a service and return (parsed_json, latency_ms).

    Transport errors, timeouts and 5xx/429 raise (retryable) exceptions; other 4xx raise ServiceError.
    """
    t0 = time.perf_counter()
    recording = _recording.get()
    try:
        async with new_client(timeout) as client:
            resp = await client.request(method, url, json=json, headers=headers)
    except httpx.HTTPError as exc:
        if recording is not None:
            recording.exchanges.append(
                {
                    "method": method,
                    "url": url,
                    "request": copy.deepcopy(json),
                    "error": type(exc).__name__,
                    "latency_ms": 0,
                }
            )
        raise
    latency_ms = int((time.perf_counter() - t0) * 1000)
    if recording is not None and resp.status_code >= 400:
        recording.exchanges.append(
            {
                "method": method,
                "url": url,
                "request": copy.deepcopy(json),
                "status": resp.status_code,
                "response": resp.text[:500],
                "latency_ms": latency_ms,
            }
        )
    if resp.status_code >= 500 or resp.status_code == 429:
        raise RetryableStatus(resp.status_code, resp.text)
    if resp.status_code >= 400:
        raise ServiceError(f"HTTP {resp.status_code} from {url}: {resp.text[:200]}", status=resp.status_code)
    try:
        data = resp.json()
    except ValueError as exc:
        raise ServiceError(f"Invalid JSON from {url}") from exc
    if recording is not None:
        recording.exchanges.append(
            {
                "method": method,
                "url": url,
                "request": copy.deepcopy(json),
                "response": copy.deepcopy(data),
                "latency_ms": latency_ms,
            }
        )
    return data, latency_ms
