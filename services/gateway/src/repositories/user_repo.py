"""Repository layer for users and student profiles (M2)."""

from __future__ import annotations

from typing import cast

from ideon_schemas import ComputeTier, GoalType, StudentProfile
from sqlalchemy.orm import Session

from ..db import ProfileRow, UserRow


class UserRepository:
    def __init__(self, db: Session) -> None:
        self.db = db

    def get_by_email(self, email: str) -> UserRow | None:
        return cast(UserRow | None, self.db.query(UserRow).filter(UserRow.email == email).first())

    def get_by_id(self, user_id: str) -> UserRow | None:
        return cast(UserRow | None, self.db.query(UserRow).filter(UserRow.id == user_id).first())

    def create_user(self, user_id: str, email: str, password_hash: str) -> UserRow:
        user = UserRow(id=user_id, email=email, password_hash=password_hash)
        profile = ProfileRow(user_id=user_id)
        self.db.add(user)
        self.db.flush()  # parent first: no ORM relationship orders the inserts
        self.db.add(profile)
        self.db.commit()
        self.db.refresh(user)
        return user

    def get_profile(self, user_id: str) -> StudentProfile | None:
        row = self.db.query(ProfileRow).filter(ProfileRow.user_id == user_id).first()
        if row is None:
            return None
        return StudentProfile(
            user_id=row.user_id,
            skills=row.skills,
            hours_per_week=row.hours_per_week,
            weeks_available=row.weeks_available,
            team_size=row.team_size,
            compute=ComputeTier(row.compute),
            goal=GoalType(row.goal),
            interests=row.interests,
            profile_version=row.profile_version,
        )

    def upsert_profile(self, profile: StudentProfile) -> StudentProfile:
        row = self.db.query(ProfileRow).filter(ProfileRow.user_id == profile.user_id).first()
        if row is None:
            row = ProfileRow(user_id=profile.user_id, profile_version=1)
            self.db.add(row)
        else:
            row.profile_version += 1

        row.skills = profile.skills
        row.hours_per_week = profile.hours_per_week
        row.weeks_available = profile.weeks_available
        row.team_size = profile.team_size
        row.compute = profile.compute.value
        row.goal = profile.goal.value
        row.interests = profile.interests
        self.db.commit()
        self.db.refresh(row)
        return self.get_profile(profile.user_id)  # type: ignore[return-value]
