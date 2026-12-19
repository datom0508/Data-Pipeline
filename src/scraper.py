from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

import requests

try:
    from src.converter import article_to_markdown
except ImportError:
    from converter import article_to_markdown

BASE_URL = "https://support.optisigns.com/api/v2/help_center"
DEFAULT_LOCALE = "en-us"
DEFAULT_TIMEOUT = 20
DEFAULT_OUTPUT_DIR = Path("data/articles")
MAX_FILENAME_LEN = 120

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


def slugify_title(title: str, fallback_id: int | str | None = None) -> str:
    """Convert an article title into a clean, cross-platform filename slug."""
    normalized = unicodedata.normalize("NFKD", title or "")
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", ascii_text).strip("-").lower()
    if len(slug) > MAX_FILENAME_LEN:
        slug = slug[:MAX_FILENAME_LEN].rstrip("-")
    if not slug:
        return f"article-{fallback_id}" if fallback_id is not None else "untitled"
    return slug


def save_articles_to_markdown(
    articles: list[dict[str, Any]],
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
) -> list[dict[str, Any]]:
    """Convert fetched articles to Markdown and save each as <title>.md."""
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    saved_records: list[dict[str, Any]] = []
    used_slugs: set[str] = set()

    for article in articles:
        base_slug = slugify_title(article.get("title", ""), fallback_id=article.get("id"))
        slug = base_slug
        if slug in used_slugs:
            slug = f"{base_slug}-{article['id']}"
        used_slugs.add(slug)

        markdown_content = article_to_markdown(article)
        content_hash = hashlib.sha256(markdown_content.encode("utf-8")).hexdigest()

        file_path = out_path / f"{slug}.md"
        file_path.write_text(markdown_content, encoding="utf-8")

        saved_records.append(
            {
                "id": article["id"],
                "title": article["title"],
                "slug": slug,
                "filename": file_path.name,
                "path": str(file_path),
                "html_url": article["html_url"],
                "updated_at": article.get("updated_at"),
                "content_hash": content_hash,
            }
        )

    logger.info("Saved %d Markdown files to %s.", len(saved_records), out_path.resolve())
    return saved_records


def scrape_and_save(
    limit: int = 40,
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
) -> list[dict[str, Any]]:
    """Fetch articles from Zendesk API and save them as Markdown files."""
    articles = fetch_articles(limit=limit)
    return save_articles_to_markdown(articles, output_dir=output_dir)


if __name__ == "__main__":
    saved = scrape_and_save(limit=40)
    print(f"\nSaved {len(saved)} Markdown files to {DEFAULT_OUTPUT_DIR}:")

    youtube_files = [r for r in saved if "youtube" in r["title"].lower()]
    print(f"YouTube-related files ({len(youtube_files)}):")
    for rec in youtube_files:
        print(f"  - {rec['filename']} -> {rec['html_url']}")

    print("\nSample (first 5 files):")
    for idx, rec in enumerate(saved[:5], start=1):
        print(f"  {idx}. {rec['filename']} (id={rec['id']}, updated={rec['updated_at']})")
