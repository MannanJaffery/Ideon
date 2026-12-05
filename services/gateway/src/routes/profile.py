"""Student profile routes (GET, PUT /profile, GET /profile/weights)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from ideon_schemas import ComputeTier, GoalType, StudentProfile
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..repositories.user_repo import UserRepository
from ..services.auth_service import get_current_user_id
from ..services.validation import clean_list
from ..services.weights import weights_for_goal

router = APIRouter(tags=["profile"])


class ProfileUpdateRequest(BaseModel):
    skills: list[str] = Field(default_factory=list, max_length=60)
    hours_per_week: float = Field(..., gt=0, le=168)
    weeks_available: int = Field(..., gt=0, le=104)
    team_size: int = Field(default=1, ge=1, le=20)
    compute: ComputeTier = ComputeTier.LAPTOP
    goal: GoalType = GoalType.PORTFOLIO
    interests: list[str] = Field(default_factory=list, max_length=60)

    @field_validator("skills", "interests")
    @classmethod
    def _clean(cls, v: list[str]) -> list[str]:
        return clean_list(v)


@router.get("/profile", response_model=StudentProfile)
def get_profile(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> StudentProfile:
    profile = UserRepository(db).get_profile(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    return profile


@router.put("/profile", response_model=StudentProfile)
def update_profile(
    req: ProfileUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> StudentProfile:
    profile = StudentProfile(
        user_id=user_id,
        skills=req.skills,
        hours_per_week=req.hours_per_week,
        weeks_available=req.weeks_available,
        team_size=req.team_size,
        compute=req.compute,
        goal=req.goal,
        interests=req.interests,
    )
    return UserRepository(db).upsert_profile(profile)


@router.get("/profile/weights")
def get_profile_weights(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dimension weights the verdict engine will apply for this user's goal."""
    profile = UserRepository(db).get_profile(user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    weights, source = weights_for_goal(profile.goal.value)
    return {"goal": profile.goal.value, "weights": weights, "source": source}
