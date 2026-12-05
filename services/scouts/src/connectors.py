"""M4 Scout connectors: YC directory, Hacker News, GitHub, Product Hunt, Reddit.

All external HTTP requests route strictly through M5 Tool Layer (/fetch). Each connector turns raw API
payloads into rich ``IdeaCard`` objects (one-liner, description, pain points from comments/issues).
"""

from __future__ import annotations

import base64
import html
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote_plus

import httpx
from ideon_schemas import IdeaCard

from .common import (
    FetchError,
    _fetch_via_m5,
    card_id,
    clean_html,
    clip,
    infer_tags,
    pain_points,
    strip_query,
)

SOURCE_PRIORITY = ["yc", "hackernews", "github", "producthunt", "reddit"]
SOURCE_ALIASES = {
    "hn": "hackernews",
    "hackernews": "hackernews",
    "hn-ask": "hn-ask",
    "ask": "hn-ask",
    "github": "github",
    "gh": "github",
    "github-issues": "github-issues",
    "yc": "yc",
    "producthunt": "producthunt",
    "ph": "producthunt",
    "reddit": "reddit",
}
DEFAULT_SUBREDDITS = [
    "SideProject", "startups", "indiehackers", "SaaS", "AppIdeas", "webdev", "devops",
    "learnprogramming", "datascience", "cscareerquestions",
]  # fmt: skip
HN_ALGOLIA = "https://hn.algolia.com/api/v1"
HN_FIREBASE = "https://hacker-news.firebaseio.com/v0"
YC_SITEMAP = "https://www.ycombinator.com/companies/sitemap"
PH_GRAPHQL = "https://api.producthunt.com/v2/api/graphql"
PH_TOKEN_URL = "https://api.producthunt.com/v2/oauth/token"
YC_LOC = re.compile(r"<loc>https://www\.ycombinator\.com/companies/([a-z0-9][a-z0-9-]*)</loc>")

_ph_token: str | None = None
_reddit_token: str | None = None


def _iso_from_epoch(ts: Any) -> str:
    try:
        return datetime.fromtimestamp(float(ts), UTC).isoformat()
    except (TypeError, ValueError):
        return ""


# ============================================================================= Hacker News
def _hn_card(hit: dict[str, Any], comments: list[str], kind: str) -> IdeaCard | None:
    title = (hit.get("title") or "").strip()
    sid = hit.get("objectID") or hit.get("id")
    if not title or not sid:
        return None
    discussion = f"https://news.ycombinator.com/item?id={sid}"
    body = clean_html(hit.get("story_text") or hit.get("text"))
    project_url = hit.get("url") or ""
    name = re.sub(r"^(show|ask|launch|tell)\s+hn:\s*", "", title, flags=re.IGNORECASE).strip()[:120]
    name = name or title
    pains = pain_points(comments)
    problem = clip(body, 400) if kind == "ask" else clip(" ".join(pains), 400)
    summary = clip(f"{name}. {body}" if body else name, 200)
    parts = [title + "."]
    if body:
        parts.append(body)
    if project_url:
        parts.append(f"Project: {project_url}.")
    if hit.get("points") is not None:
        parts.append(f"{hit.get('points')} points, {hit.get('num_comments') or 0} comments on Hacker News.")
    if pains:
        parts.append("Commenters say: " + " | ".join(pains))
    text = " ".join(parts)
    tags = ["hackernews", "askhn" if kind == "ask" else "showhn", *infer_tags(text)]
    return IdeaCard(
        id=card_id("hackernews", discussion),
        name=name,
        summary=summary,
        problem=problem,
        niche_tags=tags,
        source="hackernews",
        url=discussion,
        published_at=(hit.get("created_at") or "")[:10],
        text=text,
    )


async def _hn_comments(client: httpx.AsyncClient, sid: str, n: int = 3) -> list[str]:
    try:
        raw = await _fetch_via_m5(client, f"{HN_ALGOLIA}/items/{sid}", source="hackernews")
        tree = json.loads(raw)
    except (FetchError, httpx.HTTPError, ValueError):
        return []
    out: list[str] = []
    for child in tree.get("children") or []:
        text = clean_html(child.get("text"))
        if len(text) >= 40:
            out.append(text)
        if len(out) >= n:
            break
    return out


async def scout_hackernews(
    client: httpx.AsyncClient,
    limit: int = 30,
    kind: str = "show",
    before: int | None = None,
    min_points: int = 2,
    with_comments: int = 10,
) -> list[IdeaCard]:
    """Show HN / Ask HN stories (Algolia search, paged) with top comments as pain points.

    Falls back to the Firebase ``showstories`` feed if Algolia is unavailable.
    """
    tag = "ask_hn" if kind == "ask" else "show_hn"
    cards: list[IdeaCard] = []
    seen: set[str] = set()
    commented = 0
    try:
        page = 0
        while len(cards) < limit and page < 10:
            per_page = min(100, max(10, limit - len(cards)))
            filters = f"points>={min_points}" + (f",created_at_i<{before}" if before else "")
            url = (
                f"{HN_ALGOLIA}/search_by_date?tags={tag}&hitsPerPage={per_page}&page={page}"
                f"&numericFilters={quote_plus(filters)}"
            )
            data = json.loads(await _fetch_via_m5(client, url, source="hackernews"))
            hits = data.get("hits") or []
            if not hits:
                break
            for hit in hits:
                sid = str(hit.get("objectID"))
                if sid in seen:
                    continue
                seen.add(sid)
                comments: list[str] = []
                if commented < with_comments and (hit.get("num_comments") or 0) >= 3:
                    comments = await _hn_comments(client, sid)
                    commented += 1
                card = _hn_card(hit, comments, kind)
                if card:
                    cards.append(card)
                if len(cards) >= limit:
                    break
            page += 1
            if page >= int(data.get("nbPages", page + 1)):
                break
        if cards:
            return cards
    except (FetchError, httpx.HTTPError, ValueError):
        if cards:
            return cards
        if kind == "ask":
            raise
    if kind == "ask":
        return cards
    return await _hn_firebase(client, limit)


async def _hn_firebase(client: httpx.AsyncClient, limit: int) -> list[IdeaCard]:
    raw_ids = await _fetch_via_m5(client, f"{HN_FIREBASE}/showstories.json", source="hackernews")
    story_ids: list[int] = json.loads(raw_ids)[:limit]
    cards: list[IdeaCard] = []
    for sid in story_ids:
        try:
            raw_item = await _fetch_via_m5(client, f"{HN_FIREBASE}/item/{sid}.json", source="hackernews")
            item: dict[str, Any] = json.loads(raw_item)
        except (FetchError, httpx.HTTPError, ValueError):
            continue
        hit = {
            "objectID": str(item.get("id", sid)),
            "title": item.get("title"),
            "url": item.get("url"),
            "story_text": item.get("text"),
            "points": item.get("score"),
            "num_comments": item.get("descendants"),
            "created_at": _iso_from_epoch(item.get("time")),
        }
        card = _hn_card(hit, [], "show")
        if card:
            cards.append(card)
    return cards


# ============================================================================= GitHub
def _gh_headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    token = os.getenv("GITHUB_TOKEN", "")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _repo_card(repo: dict[str, Any], issues: list[dict[str, Any]]) -> IdeaCard | None:
    html_url = repo.get("html_url") or ""
    name = repo.get("full_name") or ""
    if not html_url or not name:
        return None
    desc = clean_html(repo.get("description")) or name
    topics = [str(t) for t in (repo.get("topics") or [])]
    issue_lines = []
    for iss in issues[:4]:
        body = clip(clean_html(iss.get("body")), 200)
        title = str(iss.get("title", "")).strip()
        issue_lines.append(f"{title}: {body}" if body else title)
    meta = [
        f"{repo.get('stargazers_count', 0)} stars",
        f"{repo.get('open_issues_count', 0)} open issues",
        f"language {repo.get('language')}" if repo.get("language") else "",
    ]
    text = f"{name}: {desc}. " + (f"Topics: {', '.join(topics)}. " if topics else "")
    text += "; ".join(m for m in meta if m) + "."
    if issue_lines:
        text += " Open issues: " + " | ".join(issue_lines)
    issue_texts = [f"{i.get('title', '')}. {i.get('body') or ''}" for i in issues]
    problem = clip(" | ".join(pain_points(issue_texts)), 400)
    tags = [*topics[:5], *[t for t in infer_tags(text) if t not in topics]][:6] or ["github"]
    return IdeaCard(
        id=card_id("github", html_url),
        name=name,
        summary=clip(desc, 200),
        problem=problem,
        niche_tags=tags,
        stage="launched" if (repo.get("stargazers_count") or 0) >= 50 else "prototype",
        source="github",
        url=html_url,
        published_at=(repo.get("created_at") or "")[:10],
        text=text,
    )


async def scout_github(
    client: httpx.AsyncClient,
    query: str = "stars:>200",
    limit: int = 20,
    with_issues: int = 0,
    page_start: int = 1,
) -> list[IdeaCard]:
    cards: list[IdeaCard] = []
    page = page_start
    issues_left = with_issues
    while len(cards) < limit and page < page_start + 10:  # the search API serves at most 1000 results
        url = (
            f"https://api.github.com/search/repositories?q={quote_plus(query)}"
            f"&sort=stars&order=desc&per_page={min(100, limit - len(cards))}&page={page}"
        )
        data = json.loads(await _fetch_via_m5(client, url, headers=_gh_headers(), source="github"))
        items = data.get("items") or []
        if not items:
            break
        for repo in items:
            issues: list[dict[str, Any]] = []
            if issues_left > 0 and (repo.get("open_issues_count") or 0) > 0:
                issues_left -= 1
                issues = await _repo_issues(client, str(repo.get("full_name")))
            card = _repo_card(repo, issues)
            if card:
                cards.append(card)
            if len(cards) >= limit:
                break
        page += 1
    return cards


async def _repo_issues(client: httpx.AsyncClient, full_name: str) -> list[dict[str, Any]]:
    url = (
        f"https://api.github.com/repos/{full_name}/issues?state=open&sort=comments&direction=desc&per_page=5"
    )
    try:
        data = json.loads(await _fetch_via_m5(client, url, headers=_gh_headers(), source="github"))
    except (FetchError, httpx.HTTPError, ValueError):
        return []
    return [i for i in data if isinstance(i, dict) and "pull_request" not in i]


async def scout_github_issues(
    client: httpx.AsyncClient,
    query: str = "is:issue is:open comments:>15 reactions:>5",
    limit: int = 20,
    page_start: int = 1,
) -> list[IdeaCard]:
    """Highly-discussed open issues as pain-point cards (the issue text is the evidence)."""
    cards: list[IdeaCard] = []
    page = page_start
    while len(cards) < limit and page < page_start + 10:
        url = (
            f"https://api.github.com/search/issues?q={quote_plus(query)}"
            f"&sort=reactions&order=desc&per_page={min(100, limit - len(cards))}&page={page}"
        )
        data = json.loads(await _fetch_via_m5(client, url, headers=_gh_headers(), source="github"))
        items = data.get("items") or []
        if not items:
            break
        for iss in items:
            title = (iss.get("title") or "").strip()
            link = iss.get("html_url") or ""
            body = clean_html(iss.get("body"))
            if not title or not link:
                continue
            repo = link.split("/issues/")[0].replace("https://github.com/", "")
            labels = [str(lb.get("name", "")).lower() for lb in iss.get("labels") or [] if lb.get("name")]
            text = f"{title}. {clip(body, 900)} Issue in {repo} with {iss.get('comments', 0)} comments."
            cards.append(
                IdeaCard(
                    id=card_id("github", link),
                    name=clip(title, 120),
                    summary=clip(title, 200),
                    problem=clip(body or title, 400),
                    niche_tags=["github-issue", *labels[:3], *infer_tags(text, 2)],
                    source="github",
                    url=link,
                    published_at=(iss.get("created_at") or "")[:10],
                    text=text.strip(),
                )
            )
            if len(cards) >= limit:
                break
        page += 1
    return cards


# ============================================================================= Y Combinator
_YC_SEASON_MONTH = {"winter": "01", "spring": "03", "summer": "06", "fall": "09"}


def _yc_date(batch_name: str) -> str:
    m = re.match(r"(\w+)\s+(\d{4})", batch_name or "")
    if not m:
        return ""
    return f"{m.group(2)}-{_YC_SEASON_MONTH.get(m.group(1).lower(), '01')}-01"


def parse_yc_company_page(page_html: str) -> dict[str, Any] | None:
    m = re.search(r'data-page="([^"]+)"', page_html)
    if not m:
        return None
    try:
        company = json.loads(html.unescape(m.group(1)))["props"]["company"]
    except (ValueError, KeyError, TypeError):
        return None
    return company if isinstance(company, dict) else None


def _yc_card(company: dict[str, Any]) -> IdeaCard | None:
    name = (company.get("name") or "").strip()
    slug = company.get("slug") or ""
    if not name or not slug:
        return None
    url = company.get("ycdc_url") or f"https://www.ycombinator.com/companies/{slug}"
    one_liner = (company.get("one_liner") or "").strip()
    long_desc = clean_html(company.get("long_description"))
    tags = [str(t).lower() for t in (company.get("tags") or []) if isinstance(t, str)]
    batch = str(company.get("batch") or "")
    facts = [
        f"YC {company.get('batch_name')}" if company.get("batch_name") else "Y Combinator company",
        f"team of {company.get('team_size')}" if company.get("team_size") else "",
        f"based in {company.get('location')}" if company.get("location") else "",
        f"status {company.get('ycdc_status')}" if company.get("ycdc_status") else "",
    ]
    text = f"{name}: {one_liner} {long_desc} " + "; ".join(f for f in facts if f) + "."
    return IdeaCard(
        id=card_id("yc", url),
        name=name[:120],
        summary=clip(one_liner or long_desc or f"YC company {name}", 200),
        niche_tags=["yc", *([batch.lower()] if batch else []), *tags[:5]],
        stage=str(company.get("ycdc_status") or "launched").lower(),
        source="yc",
        url=url,
        published_at=_yc_date(str(company.get("batch_name") or "")),
        text=" ".join(text.split()),
    )


async def scout_yc(client: httpx.AsyncClient, limit: int = 20, offset: int = 0) -> list[IdeaCard]:
    """Official YC directory: company slugs from the public sitemap, details from each company page."""
    sitemap = await _fetch_via_m5(client, YC_SITEMAP, source="yc", cache_ttl=3600)
    slugs = list(dict.fromkeys(YC_LOC.findall(sitemap)))
    cards: list[IdeaCard] = []
    failures = 0
    for slug in slugs[offset:]:
        if len(cards) >= limit:
            break
        try:
            page = await _fetch_via_m5(client, f"https://www.ycombinator.com/companies/{slug}", source="yc")
        except FetchError as exc:
            failures += 1
            if "budget" in str(exc).lower():
                break
            if failures > 20 and not cards:
                raise
            continue
        company = parse_yc_company_page(page)
        card = _yc_card(company) if company else None
        if card:
            cards.append(card)
    return cards


# ============================================================================= Product Hunt
async def _ph_access_token(client: httpx.AsyncClient) -> str | None:
    global _ph_token
    token = os.getenv("PRODUCT_HUNT_TOKEN", "")
    if token:
        return token
    if _ph_token:
        return _ph_token
    key = os.getenv("PRODUCT_HUNT_API_KEY", "")
    secret = os.getenv("PRODUCT_HUNT_API_SECRET", "")
    if not (key and secret):
        return None
    raw = await _fetch_via_m5(
        client,
        PH_TOKEN_URL,
        headers={"Content-Type": "application/json"},
        method="POST",
        body=json.dumps({"client_id": key, "client_secret": secret, "grant_type": "client_credentials"}),
        source="producthunt",
    )
    _ph_token = str(json.loads(raw)["access_token"])
    return _ph_token


PH_QUERY = (
    "query($after:String,$first:Int,$postedAfter:DateTime,$postedBefore:DateTime){"
    "posts(first:$first,after:$after,order:VOTES,postedAfter:$postedAfter,postedBefore:$postedBefore){"
    "pageInfo{hasNextPage endCursor} nodes{id name tagline description url votesCount commentsCount "
    "createdAt topics(first:5){nodes{name}}}}}"
)


def _ph_card(node: dict[str, Any]) -> IdeaCard | None:
    name = (node.get("name") or "").strip()
    url = strip_query(node.get("url") or "")
    if not name or not url:
        return None
    tagline = (node.get("tagline") or "").strip()
    desc = clean_html(node.get("description"))
    topics = [str(t.get("name", "")).lower() for t in ((node.get("topics") or {}).get("nodes") or [])]
    votes, comments = node.get("votesCount", 0), node.get("commentsCount", 0)
    text = f"{name}: {tagline}. {desc} {votes} upvotes, {comments} comments."
    return IdeaCard(
        id=card_id("producthunt", url),
        name=name[:120],
        summary=clip(tagline or desc or name, 200),
        niche_tags=["producthunt", *[t for t in topics if t][:4], *infer_tags(text, 2)],
        stage="launched",
        source="producthunt",
        url=url,
        published_at=(node.get("createdAt") or "")[:10],
        text=" ".join(text.split()),
    )


async def _ph_graphql(
    client: httpx.AsyncClient, token: str, limit: int, posted_after: str | None, posted_before: str | None
) -> list[IdeaCard]:
    cards: list[IdeaCard] = []
    cursor: str | None = None
    while len(cards) < limit:
        variables = {
            "first": min(20, limit - len(cards)),
            "after": cursor,
            "postedAfter": posted_after,
            "postedBefore": posted_before,
        }
        raw = await _fetch_via_m5(
            client,
            PH_GRAPHQL,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            method="POST",
            body=json.dumps({"query": PH_QUERY, "variables": variables}),
            source="producthunt",
        )
        data = json.loads(raw)
        if data.get("errors") and not data.get("data"):
            raise FetchError(f"Product Hunt GraphQL error: {data['errors'][0].get('message', '')}")
        posts = (data.get("data") or {}).get("posts") or {}
        for node in posts.get("nodes") or []:
            card = _ph_card(node)
            if card:
                cards.append(card)
        page_info = posts.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
    return cards[:limit]


_ATOM = "{http://www.w3.org/2005/Atom}"


async def _ph_rss(client: httpx.AsyncClient, limit: int) -> list[IdeaCard]:
    raw = await _fetch_via_m5(client, "https://www.producthunt.com/feed", source="producthunt")
    root = ET.fromstring(raw)
    cards: list[IdeaCard] = []
    for entry in root.findall(f"{_ATOM}entry"):
        title = (entry.findtext(f"{_ATOM}title") or "").strip()
        link_el = entry.find(f"{_ATOM}link")
        link = strip_query(link_el.get("href", "")) if link_el is not None else ""
        content = clean_html(entry.findtext(f"{_ATOM}content"))
        if not title or not link:
            continue
        cards.append(
            IdeaCard(
                id=card_id("producthunt", link),
                name=title[:120],
                summary=clip(content or title, 200),
                niche_tags=["producthunt", *infer_tags(f"{title} {content}", 3)],
                stage="launched",
                source="producthunt",
                url=link,
                published_at=(entry.findtext(f"{_ATOM}published") or "")[:10],
                text=f"{title}. {content}".strip(),
            )
        )
        if len(cards) >= limit:
            break
    return cards


async def scout_producthunt(
    client: httpx.AsyncClient,
    limit: int = 20,
    posted_after: str | None = None,
    posted_before: str | None = None,
) -> list[IdeaCard]:
    """Official GraphQL API when a token / client credentials exist, else the Atom feed."""
    try:
        token = await _ph_access_token(client)
        if token:
            return await _ph_graphql(client, token, limit, posted_after, posted_before)
    except (FetchError, httpx.HTTPError, ValueError, KeyError):
        pass
    return await _ph_rss(client, limit)


# ============================================================================= Reddit
async def _reddit_oauth(client: httpx.AsyncClient) -> str | None:
    global _reddit_token
    cid, secret = os.getenv("REDDIT_CLIENT_ID", ""), os.getenv("REDDIT_CLIENT_SECRET", "")
    if not (cid and secret):
        return None
    if _reddit_token:
        return _reddit_token
    basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    raw = await _fetch_via_m5(
        client,
        "https://www.reddit.com/api/v1/access_token",
        headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
        body="grant_type=client_credentials",
        source="reddit",
    )
    _reddit_token = str(json.loads(raw)["access_token"])
    return _reddit_token


def _date_from_epoch(value: Any) -> str:
    iso = _iso_from_epoch(value)
    return iso[:10]


def _reddit_card(post: dict[str, Any], subreddit: str) -> IdeaCard | None:
    title = (post.get("title") or "").strip()
    if not title or post.get("over_18") or post.get("removed_by_category"):
        return None
    permalink = f"https://www.reddit.com{post.get('permalink', '')}"
    selftext = clean_html(post.get("selftext"))
    if selftext in {"[removed]", "[deleted]"}:
        selftext = ""
    stats = f"{post.get('score', 0)} upvotes, {post.get('num_comments', 0)} comments."
    text = f"{title}. {clip(selftext, 1500)} {stats}"
    return IdeaCard(
        id=card_id("reddit", permalink),
        name=clip(title, 120),
        summary=clip(title, 200),
        problem=clip(selftext, 400),
        niche_tags=["reddit", subreddit.lower(), *infer_tags(text, 2)],
        source="reddit",
        url=permalink,
        published_at=_date_from_epoch(post.get("created_utc")),
        text=" ".join(text.split()),
    )


async def scout_reddit(
    client: httpx.AsyncClient, subreddit: str = "", limit: int = 20, period: str = "month"
) -> list[IdeaCard]:
    """Top posts per subreddit (OAuth when REDDIT_CLIENT_ID/SECRET are set, else public .json)."""
    subs = [s.strip() for s in (subreddit or "").split(",") if s.strip()] or DEFAULT_SUBREDDITS
    per_sub = max(5, -(-limit // len(subs)))
    cards: list[IdeaCard] = []
    errors: list[Exception] = []
    token = await _reddit_oauth(client)
    for sub in subs:
        if len(cards) >= limit:
            break
        try:
            cards.extend(await _reddit_sub(client, sub, min(per_sub, limit - len(cards)), period, token))
        except (FetchError, httpx.HTTPError, ValueError) as exc:  # one subreddit failing is isolated
            errors.append(exc)
    if not cards and errors:
        raise errors[-1]
    return cards[:limit]


async def _reddit_sub(
    client: httpx.AsyncClient, sub: str, limit: int, period: str, token: str | None
) -> list[IdeaCard]:
    host, suffix = ("oauth.reddit.com", "") if token else ("www.reddit.com", ".json")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    out: list[IdeaCard] = []
    after = ""
    while len(out) < limit:
        url = f"https://{host}/r/{sub}/top{suffix}?limit={min(100, limit - len(out))}&t={period}"
        if after:
            url += f"&after={after}"
        data = json.loads(await _fetch_via_m5(client, url, headers=headers, source="reddit"))
        children = (data.get("data") or {}).get("children") or []
        for child in children:
            card = _reddit_card(child.get("data") or {}, sub)
            if card:
                out.append(card)
        after = (data.get("data") or {}).get("after") or ""
        if not after or not children:
            break
    return out[:limit]


# ============================================================================= dispatch
async def run_scout(source: str, query: str = "", limit: int = 20, **kwargs: Any) -> list[IdeaCard]:
    """Run a single source; raises on failure (callers isolate failures across sources)."""
    canonical = SOURCE_ALIASES.get(source.lower())
    if canonical is None:
        raise ValueError(f"Unsupported scout source: {source}")
    async with httpx.AsyncClient() as client:
        if canonical == "yc":
            return await scout_yc(client, limit=limit, offset=int(kwargs.get("offset", 0)))
        if canonical == "hackernews":
            return await scout_hackernews(
                client,
                limit=limit,
                kind="show",
                before=kwargs.get("before"),
                min_points=int(kwargs.get("min_points", 2)),
                with_comments=int(kwargs.get("with_comments", 10)),
            )
        if canonical == "hn-ask":
            return await scout_hackernews(
                client,
                limit=limit,
                kind="ask",
                before=kwargs.get("before"),
                min_points=int(kwargs.get("min_points", 2)),
                with_comments=0,
            )
        if canonical == "github":
            return await scout_github(
                client,
                query=query or "stars:>200",
                limit=limit,
                with_issues=int(kwargs.get("with_issues", 5)),
                page_start=int(kwargs.get("page_start", 1)),
            )
        if canonical == "github-issues":
            return await scout_github_issues(
                client,
                query=query or "is:issue is:open comments:>15 reactions:>5",
                limit=limit,
                page_start=int(kwargs.get("page_start", 1)),
            )
        if canonical == "producthunt":
            return await scout_producthunt(
                client,
                limit=limit,
                posted_after=kwargs.get("posted_after"),
                posted_before=kwargs.get("posted_before"),
            )
        return await scout_reddit(client, subreddit=query, limit=limit)


async def run_sources(
    sources: list[str], query: str = "", limit: int = 20, **kwargs: Any
) -> tuple[list[IdeaCard], dict[str, dict[str, Any]]]:
    """Run several sources with failure isolation; returns (cards, per-source report)."""
    cards: dict[str, IdeaCard] = {}
    report: dict[str, dict[str, Any]] = {}
    for src in sources:
        try:
            got = await run_scout(src, query=query, limit=limit, **kwargs)
            for c in got:
                cards.setdefault(c.id, c)
            report[src] = {"fetched": len(got), "error": None}
        except Exception as exc:
            report[src] = {"fetched": 0, "error": f"{type(exc).__name__}: {exc}"}
    return list(cards.values()), report
