"""FastAPI entrypoint for M1 API Gateway & M2 Persistence."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from .config import settings
from .routes import auth, health, ideas, profile, runs

app = FastAPI(title="Ideon M1 Gateway & M2 Persistence", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_request_window: dict[str, list[float]] = defaultdict(list)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next: Any) -> Response:
    if request.url.path in {"/health", "/ready", "/metrics"}:
        return await call_next(request)  # type: ignore[no-any-return]
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()
    recent = [ts for ts in _request_window[client_ip] if now - ts < 60.0]
    if len(recent) >= settings.rate_limit_rpm:
        return Response(
            content='{"detail":"Rate limit exceeded"}',
            status_code=429,
            media_type="application/json",
        )
    recent.append(now)
    _request_window[client_ip] = recent
    return await call_next(request)  # type: ignore[no-any-return]


app.include_router(health.router)
app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(runs.router)
app.include_router(ideas.router)
