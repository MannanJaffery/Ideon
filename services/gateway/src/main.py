"""FastAPI entrypoint for M1 API Gateway & M2 Persistence."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import jwt
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from . import metrics
from .config import settings
from .db import init_db
from .ratelimit import RateLimiter
from .redis_util import RedisHandle
from .routes import auth, health, ideas, internal, profile, runs


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    init_db()  # Postgres: alembic upgrade head; SQLite: create_all
    yield


app = FastAPI(title="Ideon M1 Gateway & M2 Persistence", version="0.2.0", lifespan=lifespan)

app.state.rate_limiter = RateLimiter(RedisHandle(settings.redis_url))
_EXEMPT_PATHS = {"/health", "/ready", "/metrics"}
_AUTH_PATHS = {"/auth/login", "/auth/register"}


def _rate_limit_key(request: Request) -> tuple[str, int]:
    """Per-user key when a valid JWT is presented, per-IP otherwise; stricter limit on auth endpoints."""
    ip = request.client.host if request.client else "unknown"
    if request.url.path in _AUTH_PATHS:
        return f"auth:{ip}", settings.auth_rate_limit_rpm
    token = request.query_params.get("token")
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:]
    if token:
        try:
            payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
            return f"user:{payload['sub']}", settings.rate_limit_rpm
        except Exception:
            pass
    return f"ip:{ip}", settings.rate_limit_rpm


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next: Any) -> Response:
    if (
        request.url.path in _EXEMPT_PATHS
        or request.method == "OPTIONS"
        or request.url.path.startswith("/internal")
    ):
        return await call_next(request)  # type: ignore[no-any-return]
    metrics.inc("requests_total")
    key, limit = _rate_limit_key(request)
    limiter: RateLimiter = request.app.state.rate_limiter
    allowed, retry_after = limiter.check(key, limit)
    if not allowed:
        metrics.inc("rate_limited_total")
        return Response(
            content='{"detail":"Rate limit exceeded"}',
            status_code=429,
            media_type="application/json",
            headers={"Retry-After": str(retry_after)},
        )
    return await call_next(request)  # type: ignore[no-any-return]


# Added last so CORS wraps everything (including 429 responses emitted by the rate limiter).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(runs.router)
app.include_router(ideas.router)
app.include_router(internal.router)
