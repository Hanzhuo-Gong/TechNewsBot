"""News retrieval, normalization and candidate filtering."""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from urllib.parse import urlparse, urlsplit, urlunsplit, parse_qsl, urlencode
import httpx
from typing import Any

logger = logging.getLogger(__name__)
Article = dict[str, Any]
CANDIDATE_LIMIT = 50  # Articles retrieved per topic
NEWS_DAYS = 7  # how many days back to search for articles

HN_TOP_URL = "https://hacker-news.firebaseio.com/v0/topstories.json"
HN_ITEM_URL = "https://hacker-news.firebaseio.com/v0/item/{}.json"
HN_SEARCH_URL = "https://hn.algolia.com/api/v1/search_by_date"

# Filter the search results to exclude retail product pages, which are often not relevant to tech news.
RETAIL_URL_RULES = {
    "amazon.com": ["/dp/", "/gp/product/"],
    "ebay.com": ["/itm/"],
    "walmart.com": ["/ip/"],
    "bestbuy.com": ["/site/"],
    "target.com": ["/p/"],
    "etsy.com": ["/listing/"],
    "newegg.com": ["/p/"],
    "aliexpress.com": ["/item/"],
    "costco.com": [".product."],
}


async def get_top_news(client: httpx.AsyncClient) -> list[Article]:
    """Fetch general top stories from Hacker News."""

    response = await client.get(HN_TOP_URL)
    response.raise_for_status()

    story_ids = response.json()
    if not isinstance(story_ids, list):
        raise ValueError("Invalid top stories response")
    story_ids = story_ids[:CANDIDATE_LIMIT]
    semaphore = asyncio.Semaphore(8)

    async def fetch_story(story_id: int) -> dict | None:
        async with semaphore:
            try:
                result = await client.get(HN_ITEM_URL.format(story_id))
                result.raise_for_status()
                return result.json()
            except (httpx.HTTPError, ValueError):
                logger.warning("hn_item_failed", extra={"story_id": story_id})
                return None

    stories = await asyncio.gather(*(fetch_story(story_id) for story_id in story_ids))
    articles = []

    for story_id, story in zip(story_ids, stories):

        if (
            not isinstance(story, dict)
            or not isinstance(story.get("title"), str)
            or not story["title"].strip()
            or story.get("deleted")
            or story.get("dead")
        ):
            continue
        try:
            published = datetime.fromtimestamp(story["time"], timezone.utc).isoformat()
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue

        articles.append(
            {
                "id": str(story_id),
                "title": story["title"],
                "url": story.get("url")
                or (f"https://news.ycombinator.com/item?id={story_id}"),
                "published": published,
                "story_text": story.get("text") or "",
                "points": story.get("score") or 0,
                "num_comments": story.get("descendants") or 0,
            }
        )

    return articles


async def search_topic(client: httpx.AsyncClient, topic: str) -> list[Article]:
    cutoff_date = datetime.now(timezone.utc) - timedelta(days=NEWS_DAYS)
    cutoff_timestamp = int(cutoff_date.timestamp())

    # Remove unnecessary whitespace.
    topic = " ".join(topic.split())

    # Choose the search strategy.
    if len(topic.split()) == 1:
        search_query = f'"{topic}"'
    else:
        search_query = topic

    params = {
        "query": search_query,
        "tags": "story",
        "hitsPerPage": CANDIDATE_LIMIT,
        "numericFilters": f"created_at_i>={cutoff_timestamp}",
    }

    response = await client.get(HN_SEARCH_URL, params=params)
    response.raise_for_status()

    articles = []

    data = response.json()
    if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
        raise ValueError("Invalid search response")
    for story in data["hits"]:
        if (
            not isinstance(story, dict)
            or not isinstance(story.get("title"), str)
            or not story["title"].strip()
            or not story.get("objectID")
        ):
            continue

        story_id = story["objectID"]

        articles.append(
            {
                "id": story_id,
                "title": story["title"],
                "url": story.get("url")
                or f"https://news.ycombinator.com/item?id={story_id}",
                "published": story.get("created_at"),
                "story_text": story.get("story_text") or "",
                "points": story.get("points") or 0,
                "num_comments": story.get("num_comments") or 0,
            }
        )

    return articles


def merge_articles(results: list[list[Article]]) -> list[Article]:
    """Remove duplicates and balance results across topics."""

    seen_ids = set()
    seen_titles = set()
    seen_urls = set()
    merged = []

    for group in zip_longest(*results):
        for article in group:
            if article is None:
                continue

            article_id = str(article["id"])

            normalized_title = " ".join(article["title"].lower().split())

            try:
                normalized_url = canonical_url(article["url"])
            except (ValueError, TypeError):
                continue
            if (
                article_id in seen_ids
                or normalized_title in seen_titles
                or normalized_url in seen_urls
            ):
                continue

            seen_urls.add(normalized_url)
            seen_ids.add(article_id)
            seen_titles.add(normalized_title)

            merged.append(article)

    return merged


def is_retail_listing(url: str) -> bool:
    """Determine whether a URL is a known retail listing."""

    parsed_url = urlparse(url)

    domain = (parsed_url.hostname or "").lower()
    path = parsed_url.path.lower()

    for retail_domain, patterns in RETAIL_URL_RULES.items():

        if domain == retail_domain or domain.endswith("." + retail_domain):
            if any(pattern in path for pattern in patterns):
                return True

    return False


def filter_candidates(articles: list[Article]) -> list[Article]:
    """Remove unwanted articles before AI evaluation."""

    filtered = []

    for article in articles:

        try:
            if not isinstance(article.get("published"), str):
                continue
            published = datetime.fromisoformat(
                article["published"].replace("Z", "+00:00")
            )
            age = datetime.now(timezone.utc) - published
            if age < timedelta(0) or age > timedelta(days=NEWS_DAYS):
                continue
            parsed = urlsplit(article["url"])
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
        except (ValueError, TypeError, KeyError):
            continue
        if is_retail_listing(article["url"]):
            continue

        filtered.append(article)

    return merge_articles([filtered])


def canonical_url(url: str) -> str:
    """Collapse fragments, tracking parameters, and HTTP/HTTPS variants."""
    parsed = urlsplit(url)
    query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}
    ]
    host = (parsed.hostname or "").lower().removeprefix("www.")
    port = parsed.port
    if port and port not in {80, 443}:
        host += f":{port}"
    return urlunsplit(
        ("https", host, parsed.path.rstrip("/"), urlencode(sorted(query)), "")
    )
