"""Scout test isolation: no real sleeping, no credentials leaking in from the environment."""

from __future__ import annotations

import pytest

from services.scouts.src import connectors


@pytest.fixture(autouse=True)
def _scout_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCOUT_THROTTLE_SCALE", "0")
    monkeypatch.setenv("SCOUT_BACKOFF_BASE", "0")
    for var in (
        "GITHUB_TOKEN",
        "PRODUCT_HUNT_TOKEN",
        "PRODUCT_HUNT_API_KEY",
        "PRODUCT_HUNT_API_SECRET",
        "REDDIT_CLIENT_ID",
        "REDDIT_CLIENT_SECRET",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(connectors, "_ph_token", None)
    monkeypatch.setattr(connectors, "_reddit_token", None)
