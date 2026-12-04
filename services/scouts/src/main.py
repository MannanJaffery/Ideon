"""FastAPI & CLI entrypoint for M4 Scout Agents."""

from __future__ import annotations

import argparse
import asyncio
import os
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .connectors import SOURCE_PRIORITY, run_scout

KB_URL = os.getenv("KB_URL", "http://kb:8003")
app = FastAPI(title="Ideon M4 Scout Agents", version="0.1.0")


class ScoutRequest(BaseModel):
    sources: list[str] = Field(default_factory=lambda: list(SOURCE_PRIORITY))
    query: str = ""
    limit: int = Field(default=20, ge=1, le=100)
    ingest: bool = True


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "scouts"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


@app.post("/scout")
async def trigger_scout(req: ScoutRequest) -> dict[str, Any]:
    all_cards = []
    errors: dict[str, str] = {}
    for src in req.sources:
        try:
            cards = await run_scout(src, query=req.query, limit=req.limit)
            all_cards.extend(cards)
        except Exception as exc:
            errors[src] = str(exc)

    ingested = 0
    if req.ingest and all_cards:
        async with httpx.AsyncClient(timeout=20.0) as client:
            try:
                resp = await client.post(
                    f"{KB_URL}/ingest",
                    json={"cards": [c.model_dump(mode="json") for c in all_cards]},
                )
                if resp.status_code == 200:
                    ingested = resp.json().get("added", 0)
            except Exception as exc:
                errors["kb_ingest"] = str(exc)

    if not all_cards and errors:
        raise HTTPException(status_code=502, detail=errors)
    return {"fetched": len(all_cards), "ingested": ingested, "errors": errors}


def main_cli() -> None:
    parser = argparse.ArgumentParser(description="Ideon M4 Scout CLI")
    parser.add_argument("--source", default="hn", help="Source: yc, hn, github, producthunt, reddit")
    parser.add_argument("--query", default="", help="Optional query or subreddit")
    parser.add_argument("--limit", type=int, default=30)
    args = parser.parse_args()

    cards = asyncio.run(run_scout(args.source, query=args.query, limit=args.limit))
    print(f"Scouted {len(cards)} cards from {args.source}")


if __name__ == "__main__":
    main_cli()
