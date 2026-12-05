"""Best-effort Redis connection helper (the gateway degrades to in-memory state when Redis is down)."""

from __future__ import annotations

import logging
import time

import redis

logger = logging.getLogger("ideon.gateway.redis")

_RETRY_AFTER_SECONDS = 15.0


class RedisHandle:
    """Lazily connects, remembers failures for a short while, never raises to callers."""

    def __init__(self, url: str) -> None:
        self.url = url
        self._client: redis.Redis | None = None
        self._failed_at: float | None = None

    def get(self) -> redis.Redis | None:
        if self._client is not None:
            return self._client
        if self._failed_at is not None and time.monotonic() - self._failed_at < _RETRY_AFTER_SECONDS:
            return None
        try:
            client = redis.from_url(
                self.url, decode_responses=True, socket_connect_timeout=0.5, socket_timeout=0.5
            )
            client.ping()
            self._client = client
            self._failed_at = None
        except Exception as exc:
            logger.info("redis unavailable (%s); using in-memory fallback", exc)
            self._client = None
            self._failed_at = time.monotonic()
        return self._client

    def mark_failed(self) -> None:
        self._client = None
        self._failed_at = time.monotonic()
