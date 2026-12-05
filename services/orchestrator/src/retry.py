"""Retries with exponential backoff for transient service failures."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Awaitable, Callable
from typing import TypeVar

import httpx

T = TypeVar("T")


class ServiceError(Exception):
    """A downstream call failed permanently (non-retryable status or retries exhausted)."""

    def __init__(self, message: str, *, status: int | None = None, attempts: int = 1) -> None:
        super().__init__(message)
        self.status = status
        self.attempts = attempts


class RetryableStatus(Exception):
    def __init__(self, status: int, body: str = "") -> None:
        super().__init__(f"HTTP {status}: {body[:120]}")
        self.status = status


TRANSIENT = (httpx.TransportError, httpx.TimeoutException, RetryableStatus, asyncio.TimeoutError)


def backoff_delay(attempt: int, base: float, factor: float, jitter: float = 0.1) -> float:
    """Delay before retry number ``attempt`` (1-based): base * factor^(attempt-1), plus small jitter."""
    delay = base * (factor ** (attempt - 1))
    return delay + (random.uniform(0, jitter * delay) if delay > 0 else 0.0)


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    attempts: int,
    base_delay: float,
    factor: float = 2.0,
    on_retry: Callable[[int, BaseException, float], Awaitable[None]] | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> tuple[T, int]:
    """Run ``fn`` up to ``attempts`` times; returns (value, retries_used) or raises ServiceError."""
    last: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            return await fn(), attempt - 1
        except TRANSIENT as exc:
            last = exc
            if attempt == attempts:
                break
            delay = backoff_delay(attempt, base_delay, factor)
            if on_retry is not None:
                await on_retry(attempt, exc, delay)
            await sleep(delay)
    raise ServiceError(f"{type(last).__name__}: {last}", attempts=attempts) from last
