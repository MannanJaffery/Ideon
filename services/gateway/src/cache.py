"""Versioned Redis cache for M2 (with in-memory fallback when Redis is unreachable)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .config import settings
from .redis_util import RedisHandle


class VersionedCache:
    """Caches verdicts keyed by user, idea text, profile version and the rubric/prompt/engine versions."""

    def __init__(self, redis_url: str | None = None) -> None:
        self.hits = 0
        self.misses = 0
        self._memory: dict[str, str] = {}
        self._redis = RedisHandle(redis_url or settings.redis_url)

    @staticmethod
    def build_verdict_key(
        idea_text: str,
        profile_version: int,
        rubric_version: str,
        engine_version: str,
        *,
        user_id: str = "",
        prompt_version: str = "",
    ) -> str:
        idea_hash = hashlib.sha256(idea_text.strip().lower().encode("utf-8")).hexdigest()[:16]
        return (
            f"verdict:{user_id or '-'}:{idea_hash}:pv{profile_version}:rv{rubric_version}"
            f":pr{prompt_version or '-'}:ev{engine_version}"
        )

    def get_json(self, key: str) -> tuple[dict[str, Any] | None, bool]:
        raw: str | None = None
        client = self._redis.get()
        if client is not None:
            try:
                raw = client.get(key)  # type: ignore[assignment]
            except Exception:
                self._redis.mark_failed()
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
        client = self._redis.get()
        if client is not None:
            try:
                client.setex(key, ttl_seconds, raw)
            except Exception:
                self._redis.mark_failed()


cache = VersionedCache()
