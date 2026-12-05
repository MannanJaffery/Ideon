"""Deliver scouted cards to the KB (M6 /ingest) and notify AgentOps (best effort)."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any

import httpx
from ideon_schemas import IdeaCard


def kb_url() -> str:
    return os.getenv("KB_URL", "http://kb:8003")


def agentops_url() -> str:
    return os.getenv("AGENTOPS_URL", "http://agentops:8007")


async def post_to_kb(
    cards: list[IdeaCard], run_id: str, base_url: str | None = None, batch_size: int = 100
) -> dict[str, Any]:
    """POST cards to KB /ingest in batches; returns aggregate counts and any batch errors."""
    url = (base_url or kb_url()).rstrip("/")
    added = dropped = total = 0
    errors: list[str] = []
    async with httpx.AsyncClient(timeout=60.0) as client:
        for start in range(0, len(cards), batch_size):
            batch = cards[start : start + batch_size]
            try:
                resp = await client.post(
                    f"{url}/ingest",
                    json={"cards": [c.model_dump(mode="json") for c in batch], "run_id": run_id},
                )
                resp.raise_for_status()
                body = resp.json()
                added += int(body.get("added", 0))
                dropped += int(body.get("dropped", 0))
                total = int(body.get("total_cards", total))
            except Exception as exc:
                errors.append(f"batch {start // batch_size}: {type(exc).__name__}: {exc}")
    return {"added": added, "dropped": dropped, "total_cards": total, "errors": errors}


async def notify_agentops(payload: dict[str, Any], base_url: str | None = None) -> bool:
    """POST {AGENTOPS_URL}/ingest-complete. Never raises: AgentOps being down must not fail a scout run."""
    url = (base_url or agentops_url()).rstrip("/")
    body = {"finished_at": datetime.now(UTC).isoformat(), **payload}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(f"{url}/ingest-complete", json=body)
            return resp.status_code < 300
    except Exception:
        return False
