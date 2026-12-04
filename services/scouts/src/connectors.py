"""M4 Scout connectors: YC directory, Hacker News, GitHub, Product Hunt, Reddit.

All external HTTP requests route strictly through M5 Tool Layer (/fetch).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

import httpx
from ideon_schemas import IdeaCard

TOOL_LAYER_URL = os.getenv("TOOL_LAYER_URL", "http://tool-layer:8002")
SOURCE_PRIORITY = ["yc", "hackernews", "github", "producthunt", "reddit"]


def _card_id(source: str, url: str) -> str:
    digest = hashlib.sha256(f"{source}:{url}".encode()).hexdigest()[:8]
    return f"card_{digest}"


async def _fetch_via_m5(client: httpx.AsyncClient, url: str, headers: dict[str, str] | None = None) -> str:
    resp = await client.post(
        f"{TOOL_LAYER_URL}/fetch",
        json={"url": url, "headers": headers or {}},
        timeout=20.0,
    )
    resp.raise_for_status()
    return str(resp.json()["content"])


async def scout_hackernews(client: httpx.AsyncClient, limit: int = 30) -> list[IdeaCard]:
    raw_ids = await _fetch_via_m5(client, "https://hacker-news.firebaseio.com/v0/showstories.json")
    story_ids: list[int] = json.loads(raw_ids)[:limit]
    cards: list[IdeaCard] = []
    for sid in story_ids:
        try:
            raw_item = await _fetch_via_m5(client, f"https://hacker-news.firebaseio.com/v0/item/{sid}.json")
            item: dict[str, Any] = json.loads(raw_item)
            title = item.get("title") or ""
            url = item.get("url") or f"https://news.ycombinator.com/item?id={sid}"
            text = re.sub(r"<[^>]+>", " ", item.get("text") or title).strip()
            if not title:
                continue
            cards.append(
                IdeaCard(
                    id=_card_id("hackernews", url),
                    name=title[:120],
                    summary=title[:200],
                    problem=text[:400],
                    niche_tags=["hackernews", "showhn"],
                    source="hackernews",
                    url=url,
                    text=f"{title}. {text}".strip(),
                )
            )
        except Exception:
            continue
    return cards


async def scout_github(
    client: httpx.AsyncClient, query: str = "stars:>200", limit: int = 20
) -> list[IdeaCard]:
    url = f"https://api.github.com/search/repositories?q={query}&sort=stars&order=desc&per_page={limit}"
    headers: dict[str, str] = {"Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    raw = await _fetch_via_m5(client, url, headers=headers)
    data = json.loads(raw)
    cards: list[IdeaCard] = []
    for repo in data.get("items", [])[:limit]:
        html_url = repo.get("html_url", "")
        name = repo.get("full_name", "unknown")
        desc = repo.get("description") or name
        topics = repo.get("topics") or ["github"]
        cards.append(
            IdeaCard(
                id=_card_id("github", html_url),
                name=name,
                summary=desc[:200],
                niche_tags=topics[:5],
                source="github",
                url=html_url,
                published_at=(repo.get("created_at") or "")[:10],
                text=f"{name}: {desc}. Topics: {', '.join(topics)}",
            )
        )
    return cards


async def scout_yc(client: httpx.AsyncClient, limit: int = 20) -> list[IdeaCard]:
    raw = await _fetch_via_m5(client, "https://www.ycombinator.com/companies")
    titles = re.findall(r'"name"\s*:\s*"([^"]{2,80})"', raw)
    cards: list[IdeaCard] = []
    seen: set[str] = set()
    for name in titles:
        if name in seen:
            continue
        seen.add(name)
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        url = f"https://www.ycombinator.com/companies/{slug}"
        cards.append(
            IdeaCard(
                id=_card_id("yc", url),
                name=name,
                summary=f"YC company: {name}",
                niche_tags=["yc", "startup"],
                stage="launched",
                source="yc",
                url=url,
                text=f"Y Combinator directory company: {name}",
            )
        )
        if len(cards) >= limit:
            break
    return cards


async def scout_reddit(
    client: httpx.AsyncClient, subreddit: str = "SideProject", limit: int = 20
) -> list[IdeaCard]:
    url = f"https://www.reddit.com/r/{subreddit}/top.json?limit={limit}&t=month"
    raw = await _fetch_via_m5(client, url)
    data = json.loads(raw)
    cards: list[IdeaCard] = []
    for child in data.get("data", {}).get("children", [])[:limit]:
        post = child.get("data", {})
        title = post.get("title", "")
        permalink = f"https://www.reddit.com{post.get('permalink', '')}"
        selftext = (post.get("selftext") or "")[:800]
        if not title:
            continue
        cards.append(
            IdeaCard(
                id=_card_id("reddit", permalink),
                name=title[:120],
                summary=title[:200],
                problem=selftext[:400],
                niche_tags=["reddit", subreddit.lower()],
                source="reddit",
                url=permalink,
                text=f"{title}. {selftext}".strip(),
            )
        )
    return cards


async def scout_producthunt(client: httpx.AsyncClient, limit: int = 20) -> list[IdeaCard]:
    raw = await _fetch_via_m5(client, "https://www.producthunt.com/feed")
    items = re.findall(r"<title><!\[CDATA\[(.*?)\]\]></title>.*?<link>(.*?)</link>", raw, re.DOTALL)
    cards: list[IdeaCard] = []
    for title, link in items[:limit]:
        if "Product Hunt" in title:
            continue
        cards.append(
            IdeaCard(
                id=_card_id("producthunt", link.strip()),
                name=title.strip()[:120],
                summary=title.strip()[:200],
                niche_tags=["producthunt", "launch"],
                stage="launched",
                source="producthunt",
                url=link.strip(),
                text=f"Product Hunt launch: {title.strip()}",
            )
        )
    return cards


async def run_scout(source: str, query: str = "", limit: int = 20) -> list[IdeaCard]:
    async with httpx.AsyncClient() as client:
        if source == "yc":
            return await scout_yc(client, limit=limit)
        if source in {"hn", "hackernews"}:
            return await scout_hackernews(client, limit=limit)
        if source == "github":
            return await scout_github(client, query=query or "stars:>200", limit=limit)
        if source == "producthunt":
            return await scout_producthunt(client, limit=limit)
        if source == "reddit":
            return await scout_reddit(client, subreddit=query or "SideProject", limit=limit)
        raise ValueError(f"Unsupported scout source: {source}")
