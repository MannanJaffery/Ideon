"""Shared plumbing for M4 scouts: M5 client with backoff, per-source throttling, text helpers, tagging."""

from __future__ import annotations

import asyncio
import contextvars
import hashlib
import html
import os
import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

import httpx

TOOL_LAYER_URL = os.getenv("TOOL_LAYER_URL", "http://tool-layer:8002")

# One run (CLI invocation / API call) shares an id + page budget so M5 can enforce a per-run page cap.
RUN_ID: contextvars.ContextVar[str | None] = contextvars.ContextVar("scout_run_id", default=None)
PAGE_BUDGET: contextvars.ContextVar[int | None] = contextvars.ContextVar("scout_page_budget", default=None)


class FetchError(Exception):
    """A fetch through M5 failed (upstream status >= 400, budget exhausted, or M5 error)."""

    def __init__(self, message: str, status: int = 0, retriable: bool = False) -> None:
        super().__init__(message)
        self.status = status
        self.retriable = retriable


@dataclass(frozen=True)
class SourcePolicy:
    min_interval: float  # seconds between calls to this source
    retries: int = 3


SOURCE_POLICY: dict[str, SourcePolicy] = {
    "yc": SourcePolicy(0.7),
    "hackernews": SourcePolicy(0.2),
    "github": SourcePolicy(2.1),  # search API: 30 req/min
    "producthunt": SourcePolicy(1.0),
    "reddit": SourcePolicy(1.2),
}
_last_call: dict[str, float] = {}
_locks: dict[str, asyncio.Lock] = {}


def _scale() -> float:
    return float(os.getenv("SCOUT_THROTTLE_SCALE", "1.0"))


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


async def throttle(source: str) -> None:
    """Enforce the per-source minimum interval (rate limit)."""
    interval = SOURCE_POLICY.get(source, SourcePolicy(0.5)).min_interval * _scale()
    if interval <= 0:
        return
    lock = _locks.setdefault(source, asyncio.Lock())
    async with lock:
        wait = _last_call.get(source, 0.0) + interval - time.monotonic()
        if wait > 0:
            await _sleep(wait)
        _last_call[source] = time.monotonic()


def _backoff_delay(attempt: int, retry_after: float | None) -> float:
    base = float(os.getenv("SCOUT_BACKOFF_BASE", "1.5"))
    delay = retry_after if retry_after is not None else base * (2**attempt)
    return min(delay, 45.0) if base > 0 else 0.0


async def _fetch_via_m5(
    client: httpx.AsyncClient,
    url: str,
    headers: dict[str, str] | None = None,
    *,
    method: str = "GET",
    body: str | None = None,
    source: str = "",
    cache_ttl: int | None = None,
) -> str:
    """Fetch ``url`` through the M5 Tool Layer with throttling, retries and exponential backoff."""
    policy = SOURCE_POLICY.get(source, SourcePolicy(0.5))
    m5_headers: dict[str, str] = {}
    run_id, budget = RUN_ID.get(), PAGE_BUDGET.get()
    if run_id:
        m5_headers["X-Ideon-Run-Id"] = run_id
    if budget:
        m5_headers["X-Ideon-Page-Budget"] = str(budget)
    payload: dict[str, object] = {"url": url, "headers": headers or {}, "method": method}
    if body is not None:
        payload["body"] = body
    if cache_ttl is not None:
        payload["cache_ttl"] = cache_ttl

    last: FetchError | None = None
    for attempt in range(policy.retries + 1):
        if source:
            await throttle(source)
        try:
            resp = await client.post(
                f"{TOOL_LAYER_URL}/fetch", json=payload, headers=m5_headers, timeout=45.0
            )
        except httpx.TransportError as exc:
            last = FetchError(f"M5 unreachable: {exc}", 0, True)
            await _sleep(_backoff_delay(attempt, None))
            continue
        if resp.status_code == 429:
            detail = _detail(resp)
            if "budget" in detail.lower():
                raise FetchError(detail, 429, retriable=False)
            retry_after = _retry_after(resp)
            last = FetchError(detail or "M5 rate limited", 429, True)
            await _sleep(_backoff_delay(attempt, retry_after))
            continue
        if resp.status_code >= 500:
            last = FetchError(f"M5 error {resp.status_code}: {_detail(resp)}", resp.status_code, True)
            await _sleep(_backoff_delay(attempt, None))
            continue
        if resp.status_code >= 400:
            raise FetchError(f"M5 refused ({resp.status_code}): {_detail(resp)}", resp.status_code)
        data = resp.json()
        status = int(data.get("status_code", 200))
        if status == 200:
            return str(data["content"])
        if status in {403, 429} or status >= 500:
            last = FetchError(f"upstream {status} for {url}", status, True)
            await _sleep(_backoff_delay(attempt, None))
            continue
        raise FetchError(f"upstream {status} for {url}", status)
    assert last is not None
    raise last


def _detail(resp: httpx.Response) -> str:
    try:
        return str(resp.json().get("detail", ""))
    except Exception:
        return resp.text[:200]


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return float(resp.headers.get("Retry-After", ""))
    except ValueError:
        return None


# ----------------------------------------------------------------------------- text helpers
def card_id(source: str, url: str) -> str:
    digest = hashlib.sha256(f"{source}:{url}".encode()).hexdigest()[:8]
    return f"card_{digest}"


def clean_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = re.sub(r"<\s*(p|br|li|div)[^>]*>", " ", raw, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(html.unescape(text).split())


def clip(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def strip_query(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


COMPLAINT = re.compile(
    r"\b(annoying|frustrat\w*|painful|hate|wish|struggl\w*|tedious|slow|broken|can'?t|cannot|missing|lack\w*|"
    r"no way to|need(s)? a|looking for|there'?s no|terrible|nightmare|headache|hard to|difficult|waste|"
    r"manual\w*|expensive|unreliable|buggy|doesn'?t work|too (much|many|long))\b",
    re.IGNORECASE,
)


def pain_points(texts: list[str], max_items: int = 3, max_len: int = 220) -> list[str]:
    """Pick complaint-bearing sentences from comment/issue bodies; fall back to the first sentence."""
    out: list[str] = []
    for text in texts:
        sentences = re.split(r"(?<=[.!?])\s+", clean_html(text))
        hit = next((s for s in sentences if len(s) >= 25 and COMPLAINT.search(s)), None)
        if hit is None and sentences and len(sentences[0]) >= 25:
            hit = sentences[0]
        if hit:
            out.append(clip(hit, max_len))
        if len(out) >= max_items:
            break
    return out


TAG_VOCAB: dict[str, str] = {
    "kubernetes": r"kubernetes|k8s|helm|kubectl",
    "devops": r"devops|ci/cd|\bci\b|terraform|ansible|deploy|observability|monitoring",
    "ai": r"\bai\b|\bllm\b|gpt|machine learning|neural|agent|rag\b|embedding|transformer|diffusion",
    "devtools": r"developer tool|devtool|cli\b|sdk\b|\bide\b|debugg|linter|compiler|code review|git\b",
    "security": r"security|vulnerab|auth\b|encrypt|privacy|malware|pentest|\bsso\b",
    "database": r"database|postgres|sqlite|mysql|sql\b|redis|vector db|orm\b",
    "web": r"frontend|react|javascript|typescript|css|browser|web app|website|webassembly",
    "mobile": r"\bios\b|android|mobile app|swift|flutter",
    "fintech": r"fintech|payment|invoice|banking|accounting|tax\b|stripe|crypto|bitcoin|trading",
    "health": r"health|medical|fitness|mental|clinic|wellness|therapy|nutrition",
    "education": r"education|learning|student|course|school|tutor|teach|study|flashcard",
    "productivity": r"productivity|notes?\b|calendar|todo|task manager|workflow|automation|obsidian",
    "saas": r"saas|b2b|subscription|crm\b|dashboard|analytics|churn",
    "data": r"data pipeline|etl\b|dataset|scraping|spreadsheet|csv|analytics|visualization",
    "games": r"\bgame\b|gaming|unity|godot|minecraft",
    "social": r"social network|community|chat app|messaging|forum|newsletter",
    "ecommerce": r"e-?commerce|shopify|marketplace|retail|inventory",
    "hardware": r"hardware|robot|iot\b|arduino|raspberry|sensor|drone",
    "media": r"video|podcast|audio|music|youtube|image editing|photo",
    "climate": r"climate|energy|solar|carbon|sustainab",
    "legal": r"legal|contract|compliance|gdpr|regulat",
    "hiring": r"hiring|recruit|resume|job search|career|interview",
    "open-source": r"open[- ]source|self-hosted|foss|mit license",
}
_TAG_RES = {tag: re.compile(rx, re.IGNORECASE) for tag, rx in TAG_VOCAB.items()}


def infer_tags(text: str, limit: int = 4) -> list[str]:
    scored = [(len(rx.findall(text)), tag) for tag, rx in _TAG_RES.items()]
    return [tag for n, tag in sorted(scored, key=lambda x: (-x[0], x[1])) if n > 0][:limit]
