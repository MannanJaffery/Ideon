"""Authentication & JWT service (M1)."""

from __future__ import annotations

import hashlib
import hmac
import os
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..repositories.user_repo import UserRepository

security = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"{salt}${dk}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, dk_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hmac.compare_digest(candidate, dk_hex)


def create_access_token(user_id: str, email: str) -> str:
    exp = datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes)
    payload = {"sub": user_id, "email": email, "exp": exp}
    return str(jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm))


def _user_from_token(token: str | None, db: Session) -> str:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
        user_id = str(payload["sub"])
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token"
        ) from exc

    if UserRepository(db).get_by_id(user_id) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
    return user_id


def get_current_user_id(
    creds: HTTPAuthorizationCredentials | None = Depends(security),
    db: Session = Depends(get_db),
) -> str:
    """Authenticate via ``Authorization: Bearer <jwt>``."""
    return _user_from_token(creds.credentials if creds else None, db)


def get_stream_user_id(
    creds: HTTPAuthorizationCredentials | None = Depends(security),
    token: str | None = Query(default=None, description="JWT for EventSource (cannot set headers)"),
    db: Session = Depends(get_db),
) -> str:
    """Authenticate via bearer header or ``?token=`` (used only by the SSE endpoint)."""
    return _user_from_token(creds.credentials if creds else token, db)


def register_user(db: Session, email: str, password: str) -> tuple[str, str]:
    repo = UserRepository(db)
    if repo.get_by_email(email) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")
    user_id = f"u_{uuid.uuid4().hex[:8]}"
    repo.create_user(user_id=user_id, email=email, password_hash=hash_password(password))
    return user_id, create_access_token(user_id, email)


def login_user(db: Session, email: str, password: str) -> tuple[str, str]:
    repo = UserRepository(db)
    user = repo.get_by_email(email)
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
    return user.id, create_access_token(user.id, user.email)
