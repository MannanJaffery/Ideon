"""Persistence + cache helpers shared by the public routes and the orchestrator-facing internal routes."""

from __future__ import annotations

from typing import Any

from ideon_schemas import VerdictResult
from sqlalchemy.orm import Session

from .. import metrics
from ..cache import cache
from ..repositories.idea_repo import IdeaRepository
from ..repositories.user_repo import UserRepository
from .versions import fetch_version_bundle


async def verdict_cache_key(user_id: str, idea_text: str, profile_version: int) -> str:
    """Cache key from the real profile version plus the live engine/rubric/prompt bundle versions."""
    bundle = await fetch_version_bundle()
    return cache.build_verdict_key(
        idea_text,
        profile_version,
        bundle.rubrics,
        bundle.engine,
        user_id=user_id,
        prompt_version=bundle.prompts,
    )


def persist_result(
    db: Session,
    user_id: str,
    title: str,
    idea_text: str,
    source: str,
    result: dict[str, Any],
    change: str | None = None,
) -> dict[str, Any]:
    """Store a (Validate)Result as a new idea version. Returns ``result`` with the stored version."""
    verdict = VerdictResult.model_validate(result)
    version = IdeaRepository(db).save_idea_verdict(
        user_id=user_id,
        title=title,
        idea_text=idea_text,
        source=source,
        verdict=verdict,
        change=change,
    )
    metrics.inc("persisted_verdicts_total")
    return {**result, "version": version}


async def cache_validate_result(db: Session, user_id: str, idea_text: str, result: dict[str, Any]) -> None:
    profile = UserRepository(db).get_profile(user_id)
    if profile is None:
        return
    key = await verdict_cache_key(user_id, idea_text, profile.profile_version)
    cache.set_json(key, result)
