"""Tests for M4 Scout connectors (mocking M5 /fetch)."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from services.scouts.src.connectors import run_scout


@pytest.mark.asyncio
async def test_scout_hackernews_via_m5() -> None:
    async def fake_fetch(_client: Any, url: str, headers: dict[str, str] | None = None) -> str:
        if "showstories.json" in url:
            return json.dumps([101])
        return json.dumps({"id": 101, "title": "Show HN: Local K8s linter", "text": "Finds Policy bugs"})

    with patch("services.scouts.src.connectors._fetch_via_m5", new=AsyncMock(side_effect=fake_fetch)):
        cards = await run_scout("hn", limit=1)
    assert len(cards) == 1
    assert cards[0].source == "hackernews"
    assert "Local K8s linter" in cards[0].name


@pytest.mark.asyncio
async def test_scout_github_via_m5() -> None:
    payload = {
        "items": [
            {
                "full_name": "acme/ideon-cli",
                "html_url": "https://github.com/acme/ideon-cli",
                "description": "CLI for idea validation",
                "topics": ["devtools", "cli"],
                "created_at": "2026-01-15T00:00:00Z",
            }
        ]
    }
    with patch(
        "services.scouts.src.connectors._fetch_via_m5",
        new=AsyncMock(return_value=json.dumps(payload)),
    ):
        cards = await run_scout("github", limit=1)
    assert len(cards) == 1
    assert cards[0].source == "github"
    assert "devtools" in cards[0].niche_tags
