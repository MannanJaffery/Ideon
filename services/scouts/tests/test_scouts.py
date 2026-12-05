"""Tests for M4 Scout connectors (mocking M5 /fetch)."""

# ruff: noqa: E501  (inline API payload fixtures)

from __future__ import annotations

import html
import json
from collections.abc import Callable
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest

from services.scouts.src.common import FetchError
from services.scouts.src.connectors import parse_yc_company_page, run_scout, run_sources

PATCH = "services.scouts.src.connectors._fetch_via_m5"


def router(routes: dict[str, Any]) -> AsyncMock:
    """Fake M5: the first route whose key is a substring of the URL wins (value may be callable/exception)."""

    async def fake(_client: Any, url: str, headers: dict[str, str] | None = None, **kw: Any) -> str:
        for key, value in routes.items():
            if key in url:
                if isinstance(value, Exception):
                    raise value
                out = value(url, kw) if callable(value) else value
                return out if isinstance(out, str) else json.dumps(out)
        raise FetchError(f"no route for {url}", 404)

    return AsyncMock(side_effect=fake)


HN_HITS = {
    "nbPages": 1,
    "hits": [
        {
            "objectID": "101",
            "title": "Show HN: Local K8s linter",
            "url": "https://example.com/k8s-linter",
            "story_text": "<p>Finds NetworkPolicy bugs before deploy.</p>",
            "points": 42,
            "num_comments": 12,
            "created_at": "2026-03-04T10:00:00Z",
        }
    ],
}
HN_ITEM = {
    "children": [
        {"text": "<p>Debugging egress policies in kubernetes is painful and takes me hours every week.</p>"},
        {"text": "short"},
    ]
}


@pytest.mark.asyncio
async def test_hackernews_algolia_with_comment_pain_points() -> None:
    fake = router({"search_by_date": HN_HITS, "/items/101": HN_ITEM})
    with patch(PATCH, new=fake):
        cards = await run_scout("hn", limit=1)
    assert len(cards) == 1
    card = cards[0]
    assert card.source == "hackernews" and card.url == "https://news.ycombinator.com/item?id=101"
    assert card.name == "Local K8s linter" and card.published_at == "2026-03-04"
    assert "painful" in card.problem and "kubernetes" in card.niche_tags
    assert "NetworkPolicy" in card.text and "https://example.com/k8s-linter" in card.text


@pytest.mark.asyncio
async def test_hackernews_falls_back_to_firebase() -> None:
    fake = router(
        {
            "hn.algolia.com": FetchError("algolia down", 503),
            "showstories.json": [7],
            "item/7.json": {
                "id": 7,
                "title": "Show HN: Tiny tool",
                "text": "does things",
                "time": 1770000000,
            },
        }
    )
    with patch(PATCH, new=fake):
        cards = await run_scout("hackernews", limit=1)
    assert [c.name for c in cards] == ["Tiny tool"] and cards[0].published_at.startswith("2026")


@pytest.mark.asyncio
async def test_ask_hn_uses_story_text_as_problem() -> None:
    hits = {"nbPages": 1, "hits": [{"objectID": "5", "title": "Ask HN: How do you track invoices?",
                                    "story_text": "I hate manual invoice tracking as a freelancer.",
                                    "points": 30, "num_comments": 0, "created_at": "2026-01-02T00:00:00Z"}]}  # fmt: skip
    with patch(PATCH, new=router({"search_by_date": hits})):
        cards = await run_scout("hn-ask", limit=1)
    assert "hate manual invoice" in cards[0].problem and "askhn" in cards[0].niche_tags


@pytest.mark.asyncio
async def test_github_repos_with_issue_text() -> None:
    repos = {
        "items": [
            {
                "full_name": "acme/ideon-cli",
                "html_url": "https://github.com/acme/ideon-cli",
                "description": "CLI for idea validation",
                "topics": ["devtools", "cli"],
                "created_at": "2026-01-15T00:00:00Z",
                "stargazers_count": 321,
                "open_issues_count": 4,
                "language": "Python",
            }
        ]
    }
    issues = [
        {
            "title": "Export is too slow",
            "body": "Exporting large reports is slow and the UI freezes for minutes.",
        },
        {"title": "PR: fix", "body": "x", "pull_request": {}},
    ]
    fake = router({"search/repositories": repos, "/issues?": issues})
    with patch(PATCH, new=fake):
        cards = await run_scout("github", limit=1, with_issues=1)
    c = cards[0]
    assert c.source == "github" and "devtools" in c.niche_tags and c.stage == "launched"
    assert "Export is too slow" in c.text and "slow" in c.problem and "321 stars" in c.text


@pytest.mark.asyncio
async def test_github_issues_as_pain_point_cards() -> None:
    payload = {
        "items": [
            {
                "title": "Memory leak when streaming csv",
                "html_url": "https://github.com/pandas-dev/pandas/issues/1",
                "body": "Loading a big csv blows memory. Very frustrating for data teams.",
                "comments": 30,
                "labels": [{"name": "Performance"}],
                "created_at": "2025-11-01T00:00:00Z",
            }
        ]
    }
    with patch(PATCH, new=router({"search/issues": payload})):
        cards = await run_scout("github-issues", limit=1)
    assert cards[0].url.endswith("/issues/1") and "performance" in cards[0].niche_tags
    assert "frustrating" in cards[0].problem


def _yc_page(company: dict[str, Any]) -> str:
    blob = html.escape(json.dumps({"props": {"company": company}}), quote=True)
    return f'<html><div id="app" data-page="{blob}"></div></html>'


@pytest.mark.asyncio
async def test_yc_sitemap_and_company_pages() -> None:
    sitemap = (
        "<urlset><url><loc>https://www.ycombinator.com/companies/industry/aiops</loc></url>"
        "<url><loc>https://www.ycombinator.com/companies/airbnb</loc></url>"
        "<url><loc>https://www.ycombinator.com/companies/broken</loc></url></urlset>"
    )
    company = {
        "name": "Airbnb", "slug": "airbnb", "batch": "W09", "batch_name": "Winter 2009",
        "one_liner": "Book accommodations around the world.", "long_description": "Founded in 2008.",
        "tags": ["Marketplace", "Travel"], "ycdc_status": "Public", "team_size": 6132,
        "location": "San Francisco", "ycdc_url": "https://www.ycombinator.com/companies/airbnb",
    }  # fmt: skip
    fake = router(
        {
            "companies/sitemap": sitemap,
            "companies/airbnb": _yc_page(company),
            "companies/broken": "<html>no data</html>",
        }
    )
    with patch(PATCH, new=fake):
        cards = await run_scout("yc", limit=5)
    assert len(cards) == 1
    c = cards[0]
    assert c.summary == "Book accommodations around the world." and "Founded in 2008" in c.text
    assert c.published_at == "2009-01-01" and "marketplace" in c.niche_tags and c.stage == "public"
    assert parse_yc_company_page("<html></html>") is None


PH_PAYLOAD = {
    "data": {
        "posts": {
            "pageInfo": {"hasNextPage": False, "endCursor": None},
            "nodes": [
                {
                    "id": "1", "name": "Alsona", "tagline": "AI agents for sales", "description": "Finds signals.",
                    "url": "https://www.producthunt.com/products/alsona?utm_campaign=x", "votesCount": 120,
                    "commentsCount": 9, "createdAt": "2026-11-02T00:00:00Z",
                    "topics": {"nodes": [{"name": "Sales"}]},
                }
            ],
        }
    }
}  # fmt: skip


@pytest.mark.asyncio
async def test_producthunt_official_api_with_client_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PRODUCT_HUNT_API_KEY", "k")
    monkeypatch.setenv("PRODUCT_HUNT_API_SECRET", "s")
    seen: list[tuple[str, str | None]] = []

    def graphql(url: str, kw: dict[str, Any]) -> Any:
        seen.append((kw.get("method", "GET"), kw.get("body")))
        return PH_PAYLOAD

    fake = router({"oauth/token": {"access_token": "tok"}, "graphql": graphql})
    with patch(PATCH, new=fake):
        cards = await run_scout("producthunt", limit=1)
    assert cards[0].url == "https://www.producthunt.com/products/alsona" and "sales" in cards[0].niche_tags
    assert seen and seen[0][0] == "POST" and "postedAfter" in (seen[0][1] or "")


@pytest.mark.asyncio
async def test_producthunt_rss_fallback_without_credentials() -> None:
    atom = (
        '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry>'
        "<title>Cool App</title><link rel='alternate' href='https://www.producthunt.com/products/cool?x=1'/>"
        "<published>2026-12-01T00:00:00-08:00</published><content type='html'>&lt;p&gt;Does cool things&lt;/p&gt;"
        "</content></entry></feed>"
    )
    with patch(PATCH, new=router({"producthunt.com/feed": atom})):
        cards = await run_scout("producthunt", limit=3)
    assert cards[0].name == "Cool App" and "Does cool things" in cards[0].text
    assert cards[0].url == "https://www.producthunt.com/products/cool"


def _reddit_listing(title: str) -> dict[str, Any]:
    return {
        "data": {
            "after": None,
            "children": [
                {"data": {"title": title, "permalink": f"/r/x/{title}/", "selftext": "I wish there was a tool.",
                          "score": 10, "num_comments": 3, "created_utc": 1767225600}},
                {"data": {"title": "nsfw", "permalink": "/r/x/n/", "over_18": True}},
            ],
        }
    }  # fmt: skip


@pytest.mark.asyncio
async def test_reddit_oauth_when_keys_present(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REDDIT_CLIENT_ID", "id")
    monkeypatch.setenv("REDDIT_CLIENT_SECRET", "secret")
    fake = router({"access_token": {"access_token": "rtok"}, "oauth.reddit.com": _reddit_listing("a")})
    with patch(PATCH, new=fake):
        cards = await run_scout("reddit", query="startups", limit=5)
    assert [c.name for c in cards] == ["a"]
    called = [c.args[1] for c in fake.await_args_list]
    assert any("oauth.reddit.com/r/startups/top?" in u for u in called)
    assert fake.await_args_list[-1].kwargs.get("source") == "reddit"


@pytest.mark.asyncio
async def test_reddit_json_fallback_and_subreddit_failure_isolation() -> None:
    fake = router({"/r/bad/": FetchError("upstream 403", 403), "/r/good/top.json": _reddit_listing("ok")})
    with patch(PATCH, new=fake):
        cards = await run_scout("reddit", query="bad,good", limit=10)
    assert len(cards) == 1 and cards[0].source == "reddit" and cards[0].published_at == "2026-01-01"
    with patch(PATCH, new=router({"reddit.com": FetchError("upstream 403", 403)})), pytest.raises(FetchError):
        await run_scout("reddit", query="bad", limit=3)


@pytest.mark.asyncio
async def test_run_sources_isolates_failures() -> None:
    routes: dict[str, Any] = {
        "search/repositories": {"items": [{"full_name": "a/b", "html_url": "https://github.com/a/b",
                                           "description": "d", "topics": ["x"], "stargazers_count": 1}]},
        "companies/sitemap": FetchError("yc down", 503),
        "hn.algolia.com": FetchError("hn down", 503),
        "showstories": FetchError("hn down", 503),
    }  # fmt: skip
    with patch(PATCH, new=router(routes)):
        cards, report = await run_sources(["yc", "hn", "github"], limit=1)
    assert [c.source for c in cards] == ["github"]
    assert report["github"]["error"] is None and "FetchError" in report["yc"]["error"]
    assert report["hn"]["fetched"] == 0 and report["hn"]["error"]


@pytest.mark.asyncio
async def test_unsupported_source() -> None:
    with pytest.raises(ValueError):
        await run_scout("myspace")


def test_tag_inference_and_pain_points() -> None:
    from services.scouts.src.common import infer_tags, pain_points

    assert "kubernetes" in infer_tags("A kubernetes helm chart linter")
    texts = ["<p>I hate how slow the build is. Anyway.</p>", "Nothing relevant here at all really."]
    got = pain_points(texts)
    assert got[0].startswith("I hate how slow")
    _: Callable[..., Any] = pain_points
