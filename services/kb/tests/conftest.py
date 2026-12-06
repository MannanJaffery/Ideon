"""KB test isolation: offline embedder, no Qdrant, throw-away data dir."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from services.kb.src import embeddings, main


@pytest.fixture(autouse=True)
def _isolated_kb_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("KB_EMBEDDER", "hashed")
    monkeypatch.setenv("KB_DATA_DIR", str(tmp_path / "kbdata"))
    monkeypatch.setenv("QDRANT_URL", "")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("KB_DATABASE_URL", raising=False)
    embeddings._cached = None
    main.set_store(None)
    yield
    main.set_store(None)
    embeddings._cached = None
