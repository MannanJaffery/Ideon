"""Process-wide engine instance (replaceable in tests via ``set_engine``)."""

from __future__ import annotations

from .config import settings
from .engine import Engine
from .pipeline import WORKFLOWS
from .store import StateStore

_engine: Engine | None = None


def build_engine(state_dir: str | None = None, redis_url: str | None = None) -> Engine:
    store = StateStore(
        state_dir or settings.state_dir, redis_url if redis_url is not None else settings.redis_url
    )
    return Engine(store, settings, WORKFLOWS)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = build_engine()
    return _engine


def set_engine(engine: Engine | None) -> None:
    global _engine
    _engine = engine
