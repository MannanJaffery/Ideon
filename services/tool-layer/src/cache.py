"""TTL response cache for M5: Redis when REDIS_URL is set and reachable, otherwise in-process memory."""

from __future__ import annotations

import json
import logging
import os
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any, Protocol

log = logging.getLogger("tool-layer.cache")

DEFAULT_TTL_SECONDS = int(os.getenv("M5_CACHE_TTL_SECONDS", "900"))
MAX_MEMORY_ENTRIES = int(os.getenv("M5_CACHE_MAX_ENTRIES", "2000"))


class Cache(Protocol):
    backend: str

    def get(self, key: str) -> dict[str, Any] | None: ...

    def set(self, key: str, value: dict[str, Any], ttl: int | None = None) -> None: ...

    def clear(self) -> None: ...

    def __len__(self) -> int: ...


class MemoryTTLCache:
    """Bounded LRU dict with per-entry expiry."""

    backend = "memory"

    def __init__(
        self, default_ttl: int = DEFAULT_TTL_SECONDS, clock: Callable[[], float] = time.time
    ) -> None:
        self.default_ttl = default_ttl
        self._clock = clock
        self._data: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

    def get(self, key: str) -> dict[str, Any] | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires <= self._clock():
            self._data.pop(key, None)
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: dict[str, Any], ttl: int | None = None) -> None:
        self._data[key] = (self._clock() + (self.default_ttl if ttl is None else ttl), value)
        self._data.move_to_end(key)
        while len(self._data) > MAX_MEMORY_ENTRIES:
            self._data.popitem(last=False)

    def clear(self) -> None:
        self._data.clear()

    def __len__(self) -> int:
        return len(self._data)


class RedisTTLCache:
    backend = "redis"
    PREFIX = "ideon:m5:"

    def __init__(self, url: str, default_ttl: int = DEFAULT_TTL_SECONDS) -> None:
        import redis

        self.default_ttl = default_ttl
        self._r = redis.Redis.from_url(url, socket_connect_timeout=1.0, socket_timeout=2.0)
        self._r.ping()  # raises if unreachable

    def get(self, key: str) -> dict[str, Any] | None:
        try:
            raw = self._r.get(self.PREFIX + key)
        except Exception:
            return None
        if raw is None:
            return None
        loaded: dict[str, Any] = json.loads(str(raw) if not isinstance(raw, bytes | str) else raw)
        return loaded

    def set(self, key: str, value: dict[str, Any], ttl: int | None = None) -> None:
        try:
            self._r.set(self.PREFIX + key, json.dumps(value), ex=self.default_ttl if ttl is None else ttl)
        except Exception as exc:  # cache must never break fetching
            log.warning("redis cache write failed: %s", exc)

    def clear(self) -> None:
        for k in self._r.scan_iter(self.PREFIX + "*"):
            self._r.delete(k)

    def __len__(self) -> int:
        return sum(1 for _ in self._r.scan_iter(self.PREFIX + "*"))


def build_cache() -> Cache:
    url = os.getenv("REDIS_URL", "")
    if url:
        try:
            return RedisTTLCache(url)
        except Exception as exc:
            log.warning("REDIS_URL set but unreachable (%s); using in-memory TTL cache", exc)
    return MemoryTTLCache()
