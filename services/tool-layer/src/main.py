"""M5 Tool Layer: domain allow-list, rate limits, robots.txt, cache, and sanitiser."""

from __future__ import annotations

import os
import time
from collections import defaultdict
from typing import Any
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, Field

from .sanitiser import sanitise_text

ALLOWED_DOMAINS: set[str] = {
    "www.ycombinator.com",
    "api.ycombinator.com",
    "hacker-news.firebaseio.com",
    "api.github.com",
    "www.producthunt.com",
    "api.producthunt.com",
    "www.reddit.com",
    "oauth.reddit.com",
}

USER_AGENT = os.getenv("USER_AGENT", "IdeonScout/1.0 (+https://github.com/MannanJaffery/Ideon)")
RATE_LIMIT_PER_MIN = int(os.getenv("TOOL_LAYER_RPM_PER_DOMAIN", "30"))

app = FastAPI(title="Ideon M5 Tool Layer", version="0.1.0")

_domain_calls: dict[str, list[float]] = defaultdict(list)
_response_cache: dict[str, dict[str, Any]] = {}
_robots_cache: dict[str, RobotFileParser | None] = {}
_metrics = {"requests": 0, "cache_hits": 0, "blocked_domains": 0, "blocked_injections": 0}


class FetchRequest(BaseModel):
    url: str = Field(..., min_length=8)
    headers: dict[str, str] = Field(default_factory=dict)
    bypass_cache: bool = False


class FetchResponse(BaseModel):
    url: str
    domain: str
    status_code: int
    content: str
    cache_hit: bool
    injections_stripped: int
    untrusted_data: bool = True


def _check_domain(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid URL")
    domain = parsed.hostname or ""
    if domain not in ALLOWED_DOMAINS:
        _metrics["blocked_domains"] += 1
        raise HTTPException(status_code=403, detail=f"Domain '{domain}' is not on the M5 allow-list")
    return domain


def _check_rate_limit(domain: str) -> None:
    now = time.time()
    recent = [ts for ts in _domain_calls[domain] if now - ts < 60.0]
    if len(recent) >= RATE_LIMIT_PER_MIN:
        raise HTTPException(status_code=429, detail=f"Rate limit exceeded for {domain}")
    recent.append(now)
    _domain_calls[domain] = recent


async def _check_robots(client: httpx.AsyncClient, url: str, domain: str) -> bool:
    if domain in {"hacker-news.firebaseio.com", "api.github.com", "api.producthunt.com", "oauth.reddit.com"}:
        return True
    if domain not in _robots_cache:
        robots_url = f"https://{domain}/robots.txt"
        rp = RobotFileParser()
        try:
            resp = await client.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=5.0)
            if resp.status_code == 200:
                rp.parse(resp.text.splitlines())
                _robots_cache[domain] = rp
            else:
                _robots_cache[domain] = None
        except Exception:
            _robots_cache[domain] = None
    cached_rp = _robots_cache[domain]
    if cached_rp is None:
        return True
    return cached_rp.can_fetch(USER_AGENT, url)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "tool-layer"}


@app.get("/ready")
def ready() -> dict[str, str]:
    return {"status": "ready"}


@app.get("/metrics")
def metrics() -> Response:
    lines = [
        f"ideon_tool_fetch_requests_total {_metrics['requests']}",
        f"ideon_tool_cache_hits_total {_metrics['cache_hits']}",
        f"ideon_tool_blocked_domains_total {_metrics['blocked_domains']}",
        f"ideon_blocked_injections_total {_metrics['blocked_injections']}",
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.post("/fetch", response_model=FetchResponse)
async def fetch_url(req: FetchRequest) -> FetchResponse:
    _metrics["requests"] += 1
    domain = _check_domain(req.url)

    if not req.bypass_cache and req.url in _response_cache:
        _metrics["cache_hits"] += 1
        cached = _response_cache[req.url]
        return FetchResponse(**cached, cache_hit=True)

    _check_rate_limit(domain)

    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        allowed = await _check_robots(client, req.url, domain)
        if not allowed:
            raise HTTPException(status_code=403, detail=f"Blocked by robots.txt on {domain}")

        req_headers = {"User-Agent": USER_AGENT, **req.headers}
        try:
            resp = await client.get(req.url, headers=req_headers)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Upstream fetch error: {exc}") from exc

    cleaned, stripped = sanitise_text(resp.text)
    _metrics["blocked_injections"] += stripped

    payload = {
        "url": req.url,
        "domain": domain,
        "status_code": resp.status_code,
        "content": cleaned,
        "injections_stripped": stripped,
        "untrusted_data": True,
    }
    if resp.status_code == 200:
        _response_cache[req.url] = payload

    return FetchResponse(**payload, cache_hit=False)
