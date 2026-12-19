"""Programmatically upload Markdown articles to a Gemini File Search Store."""

from __future__ import annotations

import logging
import math
import os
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


def get_gemini_client() -> genai.Client:
    """Create a Gemini API client using GEMINI_API_KEY from env."""
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError(
            "Missing API key. Set GEMINI_API_KEY in your .env file or environment."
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


def upload_file_to_store(
    client: genai.Client,
    store_name: str,
    file_path: Path,
    max_tokens_per_chunk: int = MAX_TOKENS_PER_CHUNK,
    max_overlap_tokens: int = MAX_OVERLAP_TOKENS,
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

    operation = client.file_search_stores.upload_to_file_search_store(
        file=str(file_path),
        file_search_store_name=store_name,
        config={
            "display_name": file_path.name,
            "mime_type": "text/markdown",
            "chunking_config": {
                "white_space_config": {
                    "max_tokens_per_chunk": max_tokens_per_chunk,
                    "max_overlap_tokens": max_overlap_tokens,
                }
            },
        },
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


def upload_directory(
    articles_dir: Path | str = DEFAULT_ARTICLES_DIR,
    store_display_name: str | None = None,
    max_tokens_per_chunk: int = MAX_TOKENS_PER_CHUNK,
    max_overlap_tokens: int = MAX_OVERLAP_TOKENS,
) -> dict[str, Any]:
    """Upload all Markdown files in `articles_dir` to Gemini File Search Store."""
    load_dotenv()
    dir_path = Path(articles_dir)
    md_files = sorted(dir_path.glob("*.md"))
    if not md_files:
        raise FileNotFoundError(f"No .md files found in {dir_path.resolve()}")

    display_name = (
        store_display_name
        or os.getenv("FILE_SEARCH_STORE_DISPLAY_NAME")
        or DEFAULT_STORE_DISPLAY_NAME
    )

    client = get_gemini_client()
    store = get_or_create_store(client, display_name=display_name)

    files_uploaded = 0
    files_failed = 0
    total_chunks = 0

    logger.info(
        "Uploading %d Markdown files to %s (max_tokens_per_chunk=%d, max_overlap_tokens=%d)...",
        len(md_files),
        store.name,
        max_tokens_per_chunk,
        max_overlap_tokens,
    )

    for idx, md_file in enumerate(md_files, start=1):
        try:
            chunks = upload_file_to_store(
                client=client,
                store_name=store.name,
                file_path=md_file,
                max_tokens_per_chunk=max_tokens_per_chunk,
                max_overlap_tokens=max_overlap_tokens,
            )
            files_uploaded += 1
            total_chunks += chunks
            logger.info(
                "[%d/%d] Embedded %s (~%d chunks)",
                idx,
                len(md_files),
                md_file.name,
                chunks,
            )
        except Exception as exc:  # noqa: BLE001
            files_failed += 1
            logger.error(
                "[%d/%d] Failed to upload %s: %s",
                idx,
                len(md_files),
                md_file.name,
                exc,
            )

    summary = {
        "store_name": store.name,
        "display_name": display_name,
        "files_uploaded": files_uploaded,
        "files_failed": files_failed,
        "chunks_embedded": total_chunks,
        "chunking_config": {
            "max_tokens_per_chunk": max_tokens_per_chunk,
            "max_overlap_tokens": max_overlap_tokens,
        },
    }
    logger.info(
        "Upload complete: %d files embedded, %d failed, ~%d total chunks embedded in %s.",
        files_uploaded,
        files_failed,
        total_chunks,
        store.name,
    )
    return summary


if __name__ == "__main__":
    result = upload_directory()
    print("\n=== Vector Store Upload Summary ===")
    print(f"Store Name      : {result['store_name']}")
    print(f"Display Name    : {result['display_name']}")
    print(f"Files Embedded  : {result['files_uploaded']}")
    print(f"Files Failed    : {result['files_failed']}")
    print(f"Chunks Embedded : ~{result['chunks_embedded']}")
    print(
        "Chunking Config : "
        f"max_tokens_per_chunk={result['chunking_config']['max_tokens_per_chunk']}, "
        f"max_overlap_tokens={result['chunking_config']['max_overlap_tokens']}"
    )
