"""Configuration for M1 Gateway & M2 Persistence.

All values are read from the environment when :class:`GatewaySettings` is instantiated. Defaults match the
local-dev ports used by ``scripts/start_local.ps1``; container deployments override them via env vars.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


@dataclass
class GatewaySettings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./ideon_gateway.db"))
    redis_url: str = field(default_factory=lambda: _env("REDIS_URL", "redis://localhost:6379/0"))
    jwt_secret: str = field(
        default_factory=lambda: _env("JWT_SECRET", "dev-secret-change-in-production-32chars")
    )
    jwt_algorithm: str = field(default_factory=lambda: _env("JWT_ALGORITHM", "HS256"))
    jwt_expire_minutes: int = field(default_factory=lambda: int(_env("JWT_EXPIRE_MINUTES", "1440")))
    orchestrator_url: str = field(default_factory=lambda: _env("ORCHESTRATOR_URL", "http://localhost:8001"))
    tool_layer_url: str = field(default_factory=lambda: _env("TOOL_LAYER_URL", "http://localhost:8002"))
    kb_url: str = field(default_factory=lambda: _env("KB_URL", "http://localhost:8003"))
    agents_url: str = field(default_factory=lambda: _env("AGENTS_URL", "http://localhost:8004"))
    scorer_url: str = field(default_factory=lambda: _env("SCORER_URL", "http://localhost:8005"))
    verdict_url: str = field(default_factory=lambda: _env("VERDICT_URL", "http://localhost:8006"))
    agentops_url: str = field(default_factory=lambda: _env("AGENTOPS_URL", "http://localhost:8007"))
    scouts_url: str = field(default_factory=lambda: _env("SCOUTS_URL", "http://localhost:8008"))
    rate_limit_rpm: int = field(default_factory=lambda: int(_env("GATEWAY_RATE_LIMIT_RPM", "120")))
    auth_rate_limit_rpm: int = field(default_factory=lambda: int(_env("GATEWAY_AUTH_RATE_LIMIT_RPM", "30")))
    # Shared secret used by the orchestrator when it reports finished runs back to the gateway.
    internal_token: str = field(default_factory=lambda: _env("INTERNAL_TOKEN", "dev-internal-token"))

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgres")

    def service_endpoints(self) -> dict[str, str]:
        return {
            "orchestrator": self.orchestrator_url,
            "tool-layer": self.tool_layer_url,
            "kb": self.kb_url,
            "agents": self.agents_url,
            "scorer": self.scorer_url,
            "verdict": self.verdict_url,
            "agentops": self.agentops_url,
            "scouts": self.scouts_url,
        }


settings = GatewaySettings()
