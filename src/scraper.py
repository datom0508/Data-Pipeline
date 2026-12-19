from __future__ import annotations

import logging
from typing import Any

import requests

BASE_URL = "https://support.optisigns.com/api/v2/help_center"
DEFAULT_LOCALE = "en-us"
DEFAULT_TIMEOUT = 20

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)


def _is_valid_article(article: dict[str, Any]) -> bool:
    if article.get("draft"):
        return False
    body = article.get("body")
    if not body or not str(body).strip():
        return False
    if not article.get("id") or not article.get("html_url"):
        return False
    return True


def _extract_article_fields(article: dict[str, Any]) -> dict[str, Any]:
    # Keep only the fields needed.
    return {
        "id": article["id"],
        "title": (article.get("title") or "").strip(),
        "html_url": article["html_url"],
        "updated_at": article.get("updated_at"),
        "created_at": article.get("created_at"),
        "section_id": article.get("section_id"),
        "body": article["body"],
    }


def _create_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(
        {
            "User-Agent": "Scraper",
            "Accept": "application/json",
        }
    )
    return session


def search_articles(
    session: requests.Session,
    query: str,
    locale: str = DEFAULT_LOCALE,
    max_results: int = 5,
) -> list[dict[str, Any]]:
    # Search Zendesk Help Center articles matching a query.
    url = f"{BASE_URL}/articles/search.json"
    params = {
        "query": query,
        "locale": locale,
        "per_page": max_results,
    }
    logger.info("Searching Zendesk API...")
    response = session.get(url, params=params, timeout=DEFAULT_TIMEOUT)
    response.raise_for_status()
    data = response.json()

    results: list[dict[str, Any]] = []
    for raw in data.get("results", []):
        if _is_valid_article(raw):
            results.append(_extract_article_fields(raw))
        if len(results) >= max_results:
            break
    return results


def fetch_articles(
    limit: int = 40,
    locale: str = DEFAULT_LOCALE,
    required_queries: tuple[str, ...] = ("YouTube",),
    max_per_query: int = 3,
) -> list[dict[str, Any]]:
    """Fetch up to `limit` published articles from Zendesk Help Center API.

    Ensures articles matching `required_queries` (e.g., YouTube guide) are
    included first, then paginates through the general articles endpoint
    until `limit` unique articles are collected.
    """
    session = _create_session()
    articles: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    # Fetch required youtube articles first
    for query in required_queries:
        if len(articles) >= limit:
            break
        matches = search_articles(
            session=session,
            query=query,
            locale=locale,
            max_results=max_per_query,
        )
        for item in matches:
            if item["id"] not in seen_ids and len(articles) < limit:
                seen_ids.add(item["id"])
                articles.append(item)
                logger.info(
                    "Added required article [%s]: %s",
                    item["id"],
                    item["title"],
                )

    # Paginate through all published articles until reaching 40 articles limit
    next_url: str | None = f"{BASE_URL}/{locale}/articles.json?per_page=100"
    page = 1
    while next_url and len(articles) < limit:
        logger.info("Fetching articles page %d...", page)
        response = session.get(next_url, timeout=DEFAULT_TIMEOUT)
        response.raise_for_status()
        data = response.json()

        for raw in data.get("articles", []):
            if len(articles) >= limit:
                break
            if not _is_valid_article(raw):
                continue
            article_id = raw["id"]
            if article_id in seen_ids:
                continue
            seen_ids.add(article_id)
            articles.append(_extract_article_fields(raw))

        next_url = data.get("next_page")
        page += 1

    logger.info("Fetched %d published articles in total.", len(articles))
    return articles


if __name__ == "__main__":
    fetched = fetch_articles(limit=40)
    print(f"\nTotal articles fetched: {len(fetched)}")
    youtube_articles = [
        a for a in fetched if "youtube" in a["title"].lower()
    ]
    print(f"YouTube-related articles ({len(youtube_articles)}):")
    for yt in youtube_articles:
        print(f"  - [{yt['id']}] {yt['title']} -> {yt['html_url']}")

    print("\nSample (first 5 articles):")
    for idx, art in enumerate(fetched[:5], start=1):
        print(
            f"  {idx}. [{art['id']}] {art['title']} "
            f"(updated: {art['updated_at']}, html_len: {len(art['body'])})"
        )
