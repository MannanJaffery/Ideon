"""HTTP helpers for downstream services (single seam that tests replace with a mock transport)."""

from __future__ import annotations

import time
from typing import Any

import httpx

from .retry import RetryableStatus, ServiceError


def new_client(timeout: float = 15.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=timeout)


async def request_json(method: str, url: str, *, json: Any = None, timeout: float = 15.0) -> tuple[Any, int]:
    """Call a service and return (parsed_json, latency_ms).

    Transport errors, timeouts and 5xx/429 raise (retryable) exceptions; other 4xx raise ServiceError.
    """
    t0 = time.perf_counter()
    async with new_client(timeout) as client:
        resp = await client.request(method, url, json=json)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    if resp.status_code >= 500 or resp.status_code == 429:
        raise RetryableStatus(resp.status_code, resp.text)
    if resp.status_code >= 400:
        raise ServiceError(f"HTTP {resp.status_code} from {url}: {resp.text[:200]}", status=resp.status_code)
    try:
        return resp.json(), latency_ms
    except ValueError as exc:
        raise ServiceError(f"Invalid JSON from {url}") from exc
