"""Per-user (or per-IP) fixed-window rate limiting: Redis-backed with in-memory fallback."""

from __future__ import annotations

import time
from collections import defaultdict

from .redis_util import RedisHandle


class RateLimiter:
    def __init__(self, redis_handle: RedisHandle | None = None, window_seconds: int = 60) -> None:
        self._redis = redis_handle
        self.window = window_seconds
        self._memory: dict[str, list[float]] = defaultdict(list)

    def check(self, key: str, limit: int) -> tuple[bool, int]:
        """Record one hit for ``key``. Returns (allowed, retry_after_seconds)."""
        client = self._redis.get() if self._redis else None
        if client is not None:
            try:
                bucket = int(time.time() // self.window)
                redis_key = f"ideon:rl:{key}:{bucket}"
                count = int(client.incr(redis_key))  # type: ignore[arg-type]
                if count == 1:
                    client.expire(redis_key, self.window + 1)
                if count > limit:
                    return False, self.window - int(time.time() % self.window)
                return True, 0
            except Exception:
                if self._redis:
                    self._redis.mark_failed()
        return self._check_memory(key, limit)

    def _check_memory(self, key: str, limit: int) -> tuple[bool, int]:
        now = time.time()
        recent = [ts for ts in self._memory[key] if now - ts < self.window]
        if len(recent) >= limit:
            self._memory[key] = recent
            return False, max(1, int(self.window - (now - recent[0])))
        recent.append(now)
        self._memory[key] = recent
        return True, 0
