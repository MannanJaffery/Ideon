"""Orchestrator-facing internal routes (shared-secret protected, not part of the public contract)."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..services.persistence import cache_validate_result, persist_result

router = APIRouter(prefix="/internal", tags=["internal"], include_in_schema=False)


def require_internal_token(x_internal_token: str | None = Header(default=None)) -> None:
    if not x_internal_token or not hmac.compare_digest(x_internal_token, settings.internal_token):
        raise HTTPException(status_code=401, detail="Invalid internal token")


class PersistRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=64)
    title: str = Field(..., min_length=1, max_length=255)
    idea_text: str = Field(..., min_length=1, max_length=20000)
    source: str = Field(default="own", pattern="^(own|generated)$")
    result: dict[str, Any]
    change: str | None = Field(default=None, max_length=500)
    cache: bool = False


@router.post("/persist", dependencies=[Depends(require_internal_token)])
async def persist(req: PersistRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Store a finished verdict (validate, discover idea, what-if or challenge version) in history."""
    try:
        stored = persist_result(db, req.user_id, req.title, req.idea_text, req.source, req.result, req.change)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid verdict payload: {exc}") from exc
    if req.cache:
        await cache_validate_result(db, req.user_id, req.idea_text, stored)
    return {"idea_id": stored["idea_id"], "version": stored["version"]}
