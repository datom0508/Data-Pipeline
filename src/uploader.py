"""Programmatically upload and delta-sync Markdown articles to a Gemini File Search Store."""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import time
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

DEFAULT_ARTICLES_DIR = Path("data/articles")
DEFAULT_STORE_DISPLAY_NAME = "optisigns-store"

# Chunking strategy: whitespace-based chunks with 10% overlap so multi-step
# support guides stay coherent across chunk boundaries.
MAX_TOKENS_PER_CHUNK = 400
MAX_OVERLAP_TOKENS = 40

UPDATED_AT_PATTERN = re.compile(r"^Updated At:\s*(.+)$", re.MULTILINE)


def get_gemini_client() -> genai.Client:
    """Create a Gemini API client using GEMINI_API_KEY (or API_KEY) from env."""
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("API_KEY")
    if not api_key:
        raise ValueError(
            "Missing API key. Set GEMINI_API_KEY (or API_KEY) in your .env file or environment."
        )
    return genai.Client(api_key=api_key)


def estimate_chunk_count(
    text: str,
    max_tokens: int = MAX_TOKENS_PER_CHUNK,
    overlap_tokens: int = MAX_OVERLAP_TOKENS,
) -> int:
    """Estimate number of chunks produced by white_space_config chunking."""
    token_count = len((text or "").split())
    if token_count == 0:
        return 0
    if token_count <= max_tokens:
        return 1
    step = max(1, max_tokens - overlap_tokens)
    return 1 + math.ceil((token_count - max_tokens) / step)


def compute_file_hash(file_path: Path) -> str:
    """Return SHA-256 hex digest of a UTF-8 Markdown file."""
    content = file_path.read_text(encoding="utf-8")
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def get_or_create_store(
    client: genai.Client,
    display_name: str = DEFAULT_STORE_DISPLAY_NAME,
) -> Any:
    """Return an existing File Search Store with `display_name`, or create one."""
    for store in client.file_search_stores.list():
        if getattr(store, "display_name", None) == display_name:
            logger.info(
                "Reusing existing File Search Store: %s (display_name=%s)",
                store.name,
                display_name,
            )
            return store

    store = client.file_search_stores.create(
        config={"display_name": display_name}
    )
    logger.info(
        "Created new File Search Store: %s (display_name=%s)",
        store.name,
        display_name,
    )
    return store


def _extract_custom_metadata(doc: Any) -> dict[str, str]:
    """Convert a Document's custom_metadata list into a {key: string_value} dict."""
    meta: dict[str, str] = {}
    for item in getattr(doc, "custom_metadata", None) or []:
        key = getattr(item, "key", None)
        if not key:
            continue
        str_val = getattr(item, "string_value", None)
        if str_val is not None:
            meta[key] = str_val
        elif getattr(item, "numeric_value", None) is not None:
            meta[key] = str(item.numeric_value)
    return meta


def _build_custom_metadata(
    content_hash: str,
    article_id: int | str | None = None,
    updated_at: str | None = None,
) -> list[dict[str, str]]:
    """Build custom_metadata entries stored alongside a Document for stateless delta sync."""
    entries: list[dict[str, str]] = [
        {"key": "content_hash", "string_value": content_hash},
    ]
    if article_id is not None and str(article_id).strip():
        entries.append({"key": "article_id", "string_value": str(article_id)})
    if updated_at:
        entries.append({"key": "updated_at", "string_value": str(updated_at)})
    return entries


def list_store_documents(client: genai.Client, store_name: str) -> list[dict[str, Any]]:
    """Fetch all existing Documents in a File Search Store along with their metadata."""
    docs: list[dict[str, Any]] = []
    for doc in client.file_search_stores.documents.list(parent=store_name):
        meta = _extract_custom_metadata(doc)
        docs.append(
            {
                "name": doc.name,
                "display_name": getattr(doc, "display_name", "") or "",
                "article_id": meta.get("article_id"),
                "content_hash": meta.get("content_hash"),
                "updated_at": meta.get("updated_at"),
            }
        )
    logger.info("Found %d existing documents in %s.", len(docs), store_name)
    return docs


def delete_store_document(client: genai.Client, document_name: str) -> None:
    """Force-delete a Document and all of its chunks from a File Search Store."""
    client.file_search_stores.documents.delete(
        name=document_name,
        config={"force": True},
    )


def upload_file_to_store(
    client: genai.Client,
    store_name: str,
    file_path: Path,
    max_tokens_per_chunk: int = MAX_TOKENS_PER_CHUNK,
    max_overlap_tokens: int = MAX_OVERLAP_TOKENS,
    custom_metadata: list[dict[str, str]] | None = None,
    poll_interval: float = 2.0,
    timeout_seconds: float = 180.0,
) -> int:
    """Upload a single Markdown file into a Gemini File Search Store and wait for indexing.

    Returns the estimated number of chunks embedded for this file.
    """
    text = file_path.read_text(encoding="utf-8")
    estimated_chunks = estimate_chunk_count(
        text,
        max_tokens=max_tokens_per_chunk,
        overlap_tokens=max_overlap_tokens,
    )

    upload_config: dict[str, Any] = {
        "display_name": file_path.name,
        "mime_type": "text/markdown",
        "chunking_config": {
            "white_space_config": {
                "max_tokens_per_chunk": max_tokens_per_chunk,
                "max_overlap_tokens": max_overlap_tokens,
            }
        },
    }
    if custom_metadata:
        upload_config["custom_metadata"] = custom_metadata

    operation = client.file_search_stores.upload_to_file_search_store(
        file=str(file_path),
        file_search_store_name=store_name,
        config=upload_config,
    )

    started = time.monotonic()
    while not operation.done:
        if time.monotonic() - started > timeout_seconds:
            raise TimeoutError(
                f"Timed out waiting for indexing of {file_path.name} after {timeout_seconds}s"
            )
        time.sleep(poll_interval)
        operation = client.operations.get(operation)

    if getattr(operation, "error", None):
        raise RuntimeError(
            f"Failed to index {file_path.name}: {operation.error}"
        )

    return estimated_chunks


def _find_matching_remote_docs(
    remote_docs: list[dict[str, Any]],
    article_id: int | str | None,
    filename: str,
) -> list[dict[str, Any]]:
    """Find all remote documents matching an article by article_id or display_name."""
    target_id = str(article_id) if article_id is not None else None
    matched: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    for doc in remote_docs:
        is_id_match = target_id is not None and doc.get("article_id") == target_id
        is_name_match = doc.get("display_name") == filename
        if (is_id_match or is_name_match) and doc["name"] not in seen_names:
            seen_names.add(doc["name"])
            matched.append(doc)
    return matched


def sync_articles_to_store(
    article_records: list[dict[str, Any]],
    store_display_name: str | None = None,
    max_tokens_per_chunk: int = MAX_TOKENS_PER_CHUNK,
    max_overlap_tokens: int = MAX_OVERLAP_TOKENS,
) -> dict[str, Any]:
    """Delta-sync scraped Markdown articles to Gemini File Search Store.

    Compares each article's content_hash against remote Document custom_metadata:
    - Not in store       -> added
    - Hash changed/unset -> updated
    - Hash matches       -> skipped
    """
    load_dotenv()
    if not article_records:
        raise ValueError("No article records provided for delta sync.")

    display_name = (
        store_display_name
        or os.getenv("FILE_SEARCH_STORE_DISPLAY_NAME")
        or DEFAULT_STORE_DISPLAY_NAME
    )

    client = get_gemini_client()
    store = get_or_create_store(client, display_name=display_name)
    remote_docs = list_store_documents(client, store.name)

    added = 0
    updated = 0
    skipped = 0
    failed = 0
    total_chunks = 0

    logger.info(
        "Delta-syncing %d articles to %s (max_tokens_per_chunk=%d, max_overlap_tokens=%d)...",
        len(article_records),
        store.name,
        max_tokens_per_chunk,
        max_overlap_tokens,
    )

    for idx, record in enumerate(article_records, start=1):
        file_path = Path(record["path"])
        filename = record.get("filename") or file_path.name
        article_id = record.get("id")
        updated_at = record.get("updated_at")
        content_hash = record.get("content_hash") or compute_file_hash(file_path)

        matched_docs = _find_matching_remote_docs(
            remote_docs=remote_docs,
            article_id=article_id,
            filename=filename,
        )

        # Skip when there is a single matching remote doc with identical content_hash
        if (
            len(matched_docs) == 1
            and matched_docs[0].get("content_hash") == content_hash
        ):
            skipped += 1
            logger.info("[%d/%d] SKIPPED %s (unchanged)", idx, len(article_records), filename)
            continue

        action = "updated" if matched_docs else "added"
        custom_meta = _build_custom_metadata(
            content_hash=content_hash,
            article_id=article_id,
            updated_at=updated_at,
        )

        try:
            # Remove outdated or duplicate remote versions before uploading the fresh one
            for old_doc in matched_docs:
                delete_store_document(client, old_doc["name"])
                logger.info(
                    "[%d/%d] Deleted stale remote doc %s for %s",
                    idx,
                    len(article_records),
                    old_doc["name"],
                    filename,
                )

            chunks = upload_file_to_store(
                client=client,
                store_name=store.name,
                file_path=file_path,
                max_tokens_per_chunk=max_tokens_per_chunk,
                max_overlap_tokens=max_overlap_tokens,
                custom_metadata=custom_meta,
            )
            total_chunks += chunks
            if action == "added":
                added += 1
            else:
                updated += 1
            logger.info(
                "[%d/%d] %s %s (~%d chunks)",
                idx,
                len(article_records),
                action.upper(),
                filename,
                chunks,
            )
        except Exception as exc:  # noqa: BLE001
            failed += 1
            logger.error(
                "[%d/%d] FAILED %s (%s): %s",
                idx,
                len(article_records),
                filename,
                action,
                exc,
            )

    summary = {
        "store_name": store.name,
        "display_name": display_name,
        "total_articles": len(article_records),
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "files_uploaded": added + updated,
        "chunks_embedded": total_chunks,
        "chunking_config": {
            "max_tokens_per_chunk": max_tokens_per_chunk,
            "max_overlap_tokens": max_overlap_tokens,
        },
    }
    logger.info(
        "Delta sync complete: added=%d, updated=%d, skipped=%d, failed=%d, chunks_embedded=~%d (%s).",
        added,
        updated,
        skipped,
        failed,
        total_chunks,
        store.name,
    )
    return summary


def upload_directory(
    articles_dir: Path | str = DEFAULT_ARTICLES_DIR,
    store_display_name: str | None = None,
    max_tokens_per_chunk: int = MAX_TOKENS_PER_CHUNK,
    max_overlap_tokens: int = MAX_OVERLAP_TOKENS,
) -> dict[str, Any]:
    """Delta-sync all Markdown files in `articles_dir` to Gemini File Search Store."""
    dir_path = Path(articles_dir)
    md_files = sorted(dir_path.glob("*.md"))
    if not md_files:
        raise FileNotFoundError(f"No .md files found in {dir_path.resolve()}")

    records: list[dict[str, Any]] = []
    for md_file in md_files:
        text = md_file.read_text(encoding="utf-8")
        match = UPDATED_AT_PATTERN.search(text)
        records.append(
            {
                "id": None,
                "filename": md_file.name,
                "path": str(md_file),
                "updated_at": match.group(1).strip() if match else None,
                "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            }
        )

    return sync_articles_to_store(
        article_records=records,
        store_display_name=store_display_name,
        max_tokens_per_chunk=max_tokens_per_chunk,
        max_overlap_tokens=max_overlap_tokens,
    )


if __name__ == "__main__":
    result = upload_directory()
    print("\n=== Vector Store Delta Sync Summary ===")
    print(f"Store Name      : {result['store_name']}")
    print(f"Display Name    : {result['display_name']}")
    print(f"Added           : {result['added']}")
    print(f"Updated         : {result['updated']}")
    print(f"Skipped         : {result['skipped']}")
    print(f"Failed          : {result['failed']}")
    print(f"Chunks Embedded : ~{result['chunks_embedded']}")
    print(
        "Chunking Config : "
        f"max_tokens_per_chunk={result['chunking_config']['max_tokens_per_chunk']}, "
        f"max_overlap_tokens={result['chunking_config']['max_overlap_tokens']}"
    )
