"""Versioned Redis cache for M2 (with in-memory fallback for local tests)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

import redis

from .config import settings


class VersionedCache:
    """Caches verdicts and retrieval results using profile & rubric versions in the key."""

    def __init__(self, redis_url: str | None = None) -> None:
        self.hits = 0
        self.misses = 0
        self._memory: dict[str, str] = {}
        self._client: redis.Redis | None = None
        url = redis_url or settings.redis_url
        try:
            client = redis.from_url(url, decode_responses=True, socket_connect_timeout=0.5)
            client.ping()
            self._client = client
        except Exception:
            self._client = None

    @staticmethod
    def build_verdict_key(
        idea_text: str, profile_version: int, rubric_version: str, engine_version: str
    ) -> str:
        idea_hash = hashlib.sha256(idea_text.strip().lower().encode("utf-8")).hexdigest()[:16]
        return f"verdict:{idea_hash}:pv{profile_version}:rv{rubric_version}:ev{engine_version}"

    def get_json(self, key: str) -> tuple[dict[str, Any] | None, bool]:
        raw: str | None = None
        if self._client is not None:
            try:
                raw = self._client.get(key)  # type: ignore[assignment]
            except Exception:
                raw = self._memory.get(key)
        else:
            raw = self._memory.get(key)

        if raw is not None:
            self.hits += 1
            return json.loads(raw), True
        self.misses += 1
        return None, False

    def set_json(self, key: str, value: dict[str, Any], ttl_seconds: int = 3600) -> None:
        raw = json.dumps(value)
        self._memory[key] = raw
        if self._client is not None:
            try:
                self._client.setex(key, ttl_seconds, raw)
            except Exception:
                pass


cache = VersionedCache()
