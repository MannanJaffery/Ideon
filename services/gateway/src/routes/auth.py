"""Authentication routes (/auth/register, /auth/login, /auth/me)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from ..db import get_db
from ..repositories.user_repo import UserRepository
from ..services.auth_service import get_current_user_id, login_user, register_user
from ..services.validation import EMAIL_RX


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        email = v.strip().lower()
        if not EMAIL_RX.match(email):
            raise ValueError("invalid email address")
        return email


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return v.strip().lower()


class AuthResponse(BaseModel):
    user_id: str
    access_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    user_id: str
    email: str


router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse)
def register(req: RegisterRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user_id, token = register_user(db, req.email, req.password)
    return AuthResponse(user_id=user_id, access_token=token)


@router.post("/login", response_model=AuthResponse)
def login(req: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user_id, token = login_user(db, req.email, req.password)
    return AuthResponse(user_id=user_id, access_token=token)


@router.get("/me", response_model=MeResponse)
def me(user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)) -> MeResponse:
    user = UserRepository(db).get_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="User not found")
    return MeResponse(user_id=user.id, email=user.email)
