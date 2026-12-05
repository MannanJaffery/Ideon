"""Durable orchestrator state: Redis when reachable, atomic JSON files under STATE_DIR otherwise.

Keys: run state (by run_id), idea snapshots (by user_id + idea_id) and the step cache (by input hash).
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

import redis

logger = logging.getLogger("ideon.orchestrator.store")

_SAFE = re.compile(r"[^A-Za-z0-9_.@-]")
_RETRY_AFTER = 15.0


def _safe(name: str) -> str:
    return _SAFE.sub("_", name)[:160]


class StateStore:
    def __init__(self, state_dir: str | Path, redis_url: str | None = None) -> None:
        self.dir = Path(state_dir)
        self.redis_url = redis_url
        self._redis: redis.Redis | None = None
        self._redis_failed_at: float | None = None
        for sub in ("runs", "snapshots", "stepcache", "recordings"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)

    # ----- backend selection ---------------------------------------------------------------------
    def _client(self) -> redis.Redis | None:
        if not self.redis_url:
            return None
        if self._redis is not None:
            return self._redis
        if self._redis_failed_at and time.monotonic() - self._redis_failed_at < _RETRY_AFTER:
            return None
        try:
            client = redis.from_url(
                self.redis_url, decode_responses=True, socket_connect_timeout=0.3, socket_timeout=0.5
            )
            client.ping()
            self._redis = client
            self._redis_failed_at = None
        except Exception:
            self._redis = None
            self._redis_failed_at = time.monotonic()
        return self._redis

    @property
    def backend(self) -> str:
        return "redis" if self._client() is not None else "file"

    def _redis_failed(self) -> None:
        self._redis = None
        self._redis_failed_at = time.monotonic()

    # ----- generic key/value ---------------------------------------------------------------------
    def _write_file(self, kind: str, name: str, value: dict[str, Any]) -> None:
        path = self.dir / kind / f"{_safe(name)}.json"
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(value, fh)
            os.replace(tmp, path)
        except Exception:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise

    def _read_file(self, kind: str, name: str) -> dict[str, Any] | None:
        path = self.dir / kind / f"{_safe(name)}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("corrupt state file %s ignored", path)
            return None
        return data if isinstance(data, dict) else None

    def _put(self, kind: str, name: str, value: dict[str, Any], ttl: int | None = None) -> None:
        client = self._client()
        if client is not None:
            try:
                key = f"ideon:{kind}:{name}"
                raw = json.dumps(value)
                if ttl:
                    client.setex(key, ttl, raw)
                else:
                    client.set(key, raw)
                return
            except Exception:
                self._redis_failed()
        self._write_file(kind, name, value)

    def _get(self, kind: str, name: str) -> dict[str, Any] | None:
        client = self._client()
        if client is not None:
            try:
                raw = client.get(f"ideon:{kind}:{name}")
                if raw is not None:
                    data = json.loads(str(raw))
                    return data if isinstance(data, dict) else None
            except Exception:
                self._redis_failed()
        return self._read_file(kind, name)

    # ----- runs ----------------------------------------------------------------------------------
    def save_run(self, run: dict[str, Any]) -> None:
        self._put("runs", run["run_id"], run)
        # Always keep a file copy of runs so they can be listed after a restart even if Redis was flushed.
        if self._client() is not None:
            self._write_file("runs", run["run_id"], run)

    def load_run(self, run_id: str) -> dict[str, Any] | None:
        return self._get("runs", run_id)

    def list_runs(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for path in sorted((self.dir / "runs").glob("*.json")):
            data = self._read_file("runs", path.stem)
            if data:
                out.append(data)
        return out

    # ----- recordings (exact downstream exchanges of a run, for replay) ------------------------------
    def save_recording(self, run_id: str, recording: dict[str, Any]) -> None:
        self._write_file("recordings", run_id, recording)

    def load_recording(self, run_id: str) -> dict[str, Any] | None:
        return self._read_file("recordings", run_id)

    # ----- snapshots (keyed by user + idea) -------------------------------------------------------
    @staticmethod
    def _snap_name(user_id: str, idea_id: str) -> str:
        return f"{_safe(user_id)}__{_safe(idea_id)}"

    def save_snapshot(self, user_id: str, idea_id: str, snapshot: dict[str, Any]) -> None:
        self._put("snapshots", self._snap_name(user_id, idea_id), snapshot)
        if self._client() is not None:
            self._write_file("snapshots", self._snap_name(user_id, idea_id), snapshot)

    def load_snapshot(self, user_id: str, idea_id: str) -> dict[str, Any] | None:
        return self._get("snapshots", self._snap_name(user_id, idea_id))

    # ----- step cache ----------------------------------------------------------------------------
    def cache_get(self, key: str) -> dict[str, Any] | None:
        entry = self._get("stepcache", key)
        if entry is None:
            return None
        expires_at = entry.get("_expires_at")
        if expires_at is not None and float(expires_at) <= time.time():
            return None  # expired (the file backend has no native TTL, so it is enforced here)
        return {k: v for k, v in entry.items() if k != "_expires_at"}

    def cache_set(self, key: str, value: dict[str, Any], ttl: int = 7 * 24 * 3600) -> None:
        entry = {**value, "_expires_at": time.time() + ttl}
        self._put("stepcache", key, entry, ttl=max(1, ttl))
        if self._client() is not None:
            self._write_file("stepcache", key, entry)
