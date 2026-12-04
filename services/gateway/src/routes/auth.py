"""Authentication routes (/auth/register, /auth/login)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..services.auth_service import login_user, register_user

router = APIRouter(prefix="/auth", tags=["auth"])


class AuthRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)


class AuthResponse(BaseModel):
    user_id: str
    access_token: str
    token_type: str = "bearer"


@router.post("/register", response_model=AuthResponse)
def register(req: AuthRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user_id, token = register_user(db, req.email, req.password)
    return AuthResponse(user_id=user_id, access_token=token)


@router.post("/login", response_model=AuthResponse)
def login(req: AuthRequest, db: Session = Depends(get_db)) -> AuthResponse:
    user_id, token = login_user(db, req.email, req.password)
    return AuthResponse(user_id=user_id, access_token=token)
