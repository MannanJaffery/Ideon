"""Configuration for M1 Gateway & M2 Persistence."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class GatewaySettings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./ideon_gateway.db")
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-secret-change-in-production-32chars")
    jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))
    orchestrator_url: str = os.getenv("ORCHESTRATOR_URL", "http://orchestrator:8001")
    verdict_url: str = os.getenv("VERDICT_URL", "http://verdict:8006")
    agentops_url: str = os.getenv("AGENTOPS_URL", "http://agentops:8007")
    rate_limit_rpm: int = int(os.getenv("GATEWAY_RATE_LIMIT_RPM", "120"))


settings = GatewaySettings()
