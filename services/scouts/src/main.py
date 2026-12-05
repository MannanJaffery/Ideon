"""FastAPI & CLI entrypoint for M4 Scout Agents."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .common import PAGE_BUDGET, RUN_ID
from .connectors import SOURCE_ALIASES, SOURCE_PRIORITY, run_sources
from .ingest import notify_agentops, post_to_kb

app = FastAPI(title="Ideon M4 Scout Agents", version="0.2.0")
DEFAULT_PAGE_BUDGET = 300


class ScoutRequest(BaseModel):
    sources: list[str] = Field(default_factory=lambda: list(SOURCE_PRIORITY))
    query: str = ""
    limit: int = Field(default=20, ge=1, le=1000)
    ingest: bool = True


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "scouts"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


async def execute_run(
    sources: list[str],
    query: str = "",
    limit: int = 20,
    ingest: bool = True,
    run_id: str | None = None,
    page_budget: int = DEFAULT_PAGE_BUDGET,
    **kwargs: Any,
) -> dict[str, Any]:
    """Scout -> ingest into KB -> notify AgentOps. One failing source never fails the run."""
    run_id = run_id or f"scout_{uuid.uuid4().hex[:10]}"
    RUN_ID.set(run_id)
    PAGE_BUDGET.set(page_budget)
    cards, report = await run_sources(sources, query=query, limit=limit, **kwargs)
    errors = {s: r["error"] for s, r in report.items() if r["error"]}

    ingested = dropped = 0
    kb_total: int | None = None
    if ingest and cards:
        kb = await post_to_kb(cards, run_id)
        ingested, dropped = kb["added"], kb["dropped"]
        kb_total = kb["total_cards"] or None
        if kb["errors"]:
            errors["kb_ingest"] = "; ".join(kb["errors"])[:500]
        await notify_agentops(
            {
                "run_id": run_id,
                "sources": sources,
                "fetched": len(cards),
                "ingested": ingested,
                "dropped": dropped,
                "kb_total_cards": kb_total,
                "errors": errors,
            }
        )
    return {
        "run_id": run_id,
        "fetched": len(cards),
        "ingested": ingested,
        "dropped": dropped,
        "sources": report,
        "errors": errors,
    }


@app.post("/scout")
async def trigger_scout(req: ScoutRequest) -> dict[str, Any]:
    result = await execute_run(req.sources, query=req.query, limit=req.limit, ingest=req.ingest)
    if result["fetched"] == 0 and result["errors"]:
        raise HTTPException(status_code=502, detail=result["errors"])
    return result


def main_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ideon M4 Scout CLI (fetch via M5, ingest into KB)")
    parser.add_argument(
        "--source",
        default="hn",
        help=f"One of {sorted(set(SOURCE_ALIASES))} or 'all' (default: hn)",
    )
    parser.add_argument("--query", default="", help="Optional search query or comma-separated subreddits")
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--page-budget", type=int, default=DEFAULT_PAGE_BUDGET)
    parser.add_argument("--dry-run", action="store_true", help="Fetch only; do not POST to the KB")
    args = parser.parse_args(argv)

    sources = list(SOURCE_PRIORITY) if args.source == "all" else [args.source]
    result = asyncio.run(
        execute_run(
            sources,
            query=args.query,
            limit=args.limit,
            ingest=not args.dry_run,
            run_id=args.run_id,
            page_budget=args.page_budget,
        )
    )
    print(json.dumps(result, indent=2, default=str))
    all_failed = result["fetched"] == 0 and bool(result["errors"])
    kb_failed = "kb_ingest" in result["errors"]
    return 1 if (all_failed or kb_failed) else 0


if __name__ == "__main__":
    sys.exit(main_cli())
