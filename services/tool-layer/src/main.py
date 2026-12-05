"""M5 Tool Layer: domain allow-list, rate limits, per-run page budget, robots.txt, TTL cache, sanitiser."""

from __future__ import annotations

import hashlib
import os
import time
from collections import OrderedDict, defaultdict
from typing import Any
from urllib.parse import urlparse

import httpx
from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

from .cache import Cache, build_cache
from .robots import RobotsRules
from .sanitiser import sanitise_text

ALLOWED_DOMAINS: set[str] = {
    "www.ycombinator.com",
    "api.ycombinator.com",
    "hacker-news.firebaseio.com",
    "hn.algolia.com",  # official HN search API (paging + comment trees); no robots.txt, API host
    "api.github.com",
    "www.producthunt.com",
    "api.producthunt.com",
    "www.reddit.com",
    "oauth.reddit.com",
}

# Documented JSON/GraphQL API hosts: robots.txt is not meaningful for them, but they are still allow-listed,
# rate limited and budgeted. Every other allowed host (www.*) has its robots.txt enforced.
API_HOSTS_NO_ROBOTS = {
    "hacker-news.firebaseio.com",
    "hn.algolia.com",
    "api.github.com",
    "api.producthunt.com",
    "oauth.reddit.com",
}

USER_AGENT = os.getenv("USER_AGENT", "IdeonScout/1.0 (+https://github.com/MannanJaffery/Ideon)")
DEFAULT_RPM = {
    "hacker-news.firebaseio.com": 300,
    "hn.algolia.com": 120,
    "api.github.com": 60,
    "www.ycombinator.com": 60,
    "api.producthunt.com": 60,
    "www.producthunt.com": 30,
    "www.reddit.com": 30,
    "oauth.reddit.com": 60,
}
GLOBAL_RPM_OVERRIDE = os.getenv("TOOL_LAYER_RPM_PER_DOMAIN")
FALLBACK_RPM = 30
DEFAULT_PAGE_BUDGET = int(os.getenv("MAX_PAGES_PER_RUN", "500"))
MAX_TRACKED_RUNS = 2000

RUN_ID_HEADER = "X-Ideon-Run-Id"
BUDGET_HEADER = "X-Ideon-Page-Budget"

app = FastAPI(title="Ideon M5 Tool Layer", version="0.2.0")

_now = time.time
_domain_calls: dict[str, list[float]] = defaultdict(list)
_cache: Cache = build_cache()
_run_pages: OrderedDict[str, int] = OrderedDict()
_robots_cache: dict[str, RobotsRules | None] = {}
_metrics = {
    "requests": 0,
    "cache_hits": 0,
    "blocked_domains": 0,
    "blocked_injections": 0,
    "budget_exceeded": 0,
    "rate_limited": 0,
    "upstream_fetches": 0,
}


class FetchRequest(BaseModel):
    url: str = Field(..., min_length=8)
    headers: dict[str, str] = Field(default_factory=dict)
    bypass_cache: bool = False
    method: str = Field(default="GET", pattern="^(GET|POST)$")
    body: str | None = None
    cache_ttl: int | None = Field(default=None, ge=0, le=86400)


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


def _rpm_for(domain: str) -> int:
    if GLOBAL_RPM_OVERRIDE:
        return int(GLOBAL_RPM_OVERRIDE)
    return DEFAULT_RPM.get(domain, FALLBACK_RPM)


def _check_rate_limit(domain: str) -> None:
    now = _now()
    recent = [ts for ts in _domain_calls[domain] if now - ts < 60.0]
    if len(recent) >= _rpm_for(domain):
        _metrics["rate_limited"] += 1
        wait = max(1, int(60 - (now - recent[0])) + 1)
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded for {domain}",
            headers={"Retry-After": str(wait)},
        )
    recent.append(now)
    _domain_calls[domain] = recent


def _cache_key(req: FetchRequest) -> str:
    raw = f"{req.method}\n{req.url}\n{req.body or ''}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _check_budget(run_id: str, budget: int) -> None:
    used = _run_pages.get(run_id, 0)
    if used >= budget:
        _metrics["budget_exceeded"] += 1
        raise HTTPException(
            status_code=429,
            detail=f"Page budget exceeded for run '{run_id}' ({used}/{budget})",
            headers={"X-Ideon-Pages-Used": str(used), BUDGET_HEADER: str(budget)},
        )


def _charge_budget(run_id: str) -> int:
    """Count one upstream page against the run's budget; return pages used afterwards."""
    used = _run_pages.get(run_id, 0) + 1
    _run_pages[run_id] = used
    _run_pages.move_to_end(run_id)
    while len(_run_pages) > MAX_TRACKED_RUNS:
        _run_pages.popitem(last=False)
    return used


async def _check_robots(client: httpx.AsyncClient, url: str, domain: str) -> bool:
    if domain in API_HOSTS_NO_ROBOTS:
        return True
    if domain not in _robots_cache:
        robots_url = f"https://{domain}/robots.txt"
        try:
            resp = await client.get(robots_url, headers={"User-Agent": USER_AGENT}, timeout=5.0)
            if resp.status_code == 200:
                _robots_cache[domain] = RobotsRules(resp.text, USER_AGENT)
            else:
                _robots_cache[domain] = None
        except Exception:
            _robots_cache[domain] = None
    cached_rp = _robots_cache[domain]
    if cached_rp is None:
        return True
    return cached_rp.can_fetch(url)


async def _upstream(req: FetchRequest, domain: str) -> tuple[int, str]:
    """Perform the real HTTP request (robots enforced). Patched in tests."""
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        if not await _check_robots(client, req.url, domain):
            raise HTTPException(status_code=403, detail=f"Blocked by robots.txt on {domain}")
        req_headers = {"User-Agent": USER_AGENT, **req.headers}
        try:
            resp = await client.request(req.method, req.url, headers=req_headers, content=req.body)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"Upstream fetch error: {exc}") from exc
    return resp.status_code, resp.text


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
        f"ideon_tool_upstream_fetches_total {_metrics['upstream_fetches']}",
        f"ideon_tool_blocked_domains_total {_metrics['blocked_domains']}",
        f"ideon_tool_budget_exceeded_total {_metrics['budget_exceeded']}",
        f"ideon_tool_rate_limited_total {_metrics['rate_limited']}",
        f"ideon_blocked_injections_total {_metrics['blocked_injections']}",
        f'ideon_tool_cache_backend{{backend="{_cache.backend}"}} 1',
    ]
    return Response(content="\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")


@app.post("/fetch", response_model=FetchResponse)
async def fetch_url(
    req: FetchRequest,
    response: Response,
    x_ideon_run_id: str | None = Header(default=None),
    x_ideon_page_budget: int | None = Header(default=None, ge=1, le=100000),
) -> FetchResponse:
    _metrics["requests"] += 1
    domain = _check_domain(req.url)
    run_id = x_ideon_run_id
    budget = x_ideon_page_budget or DEFAULT_PAGE_BUDGET
    cacheable = req.method == "GET" and not req.bypass_cache

    key = _cache_key(req)
    if cacheable:
        hit = _cache.get(key)
        if hit is not None:
            _metrics["cache_hits"] += 1
            if run_id:
                response.headers["X-Ideon-Pages-Used"] = str(_run_pages.get(run_id, 0))
                response.headers[BUDGET_HEADER] = str(budget)
            return FetchResponse(**hit, cache_hit=True)

    if run_id:
        _check_budget(run_id, budget)
    _check_rate_limit(domain)
    if run_id:
        response.headers["X-Ideon-Pages-Used"] = str(_charge_budget(run_id))
        response.headers[BUDGET_HEADER] = str(budget)
    _metrics["upstream_fetches"] += 1
    status, text = await _upstream(req, domain)

    cleaned, stripped = sanitise_text(text)
    _metrics["blocked_injections"] += stripped

    payload: dict[str, Any] = {
        "url": req.url,
        "domain": domain,
        "status_code": status,
        "content": cleaned,
        "injections_stripped": stripped,
        "untrusted_data": True,
    }
    if status == 200 and req.method == "GET" and req.cache_ttl != 0:
        _cache.set(key, payload, ttl=req.cache_ttl)

    return FetchResponse(**payload, cache_hit=False)
