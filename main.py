"""Daily job entry point: re-scrape articles and delta-sync to Gemini File Search Store."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from src.scraper import DEFAULT_OUTPUT_DIR, scrape_and_save
from src.uploader import sync_articles_to_store

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 40
DEFAULT_ARTIFACT_PATH = Path("data/last_run.json")


def _write_run_artifact(artifact_path: Path, report: dict[str, Any]) -> None:
    """Persist the latest run summary as JSON for logs/artifacts."""
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    logger.info("Saved run summary artifact to %s.", artifact_path.resolve())


def run_daily_job(
    limit: int = DEFAULT_LIMIT,
    output_dir: Path | str = DEFAULT_OUTPUT_DIR,
    store_display_name: str | None = None,
    artifact_path: Path | str = DEFAULT_ARTIFACT_PATH,
) -> dict[str, Any]:
    """Execute one full scrape -> delta-sync cycle and return the run summary."""
    load_dotenv()
    started_at = datetime.now(timezone.utc)
    t0 = time.monotonic()

    logger.info("=== Starting daily KB sync job (limit=%d) ===", limit)

    # 1. Re-scrape articles and write clean Markdown files
    saved_records = scrape_and_save(limit=limit, output_dir=output_dir)

    # 2. Detect new/updated/unchanged articles and upload only the delta
    sync_summary = sync_articles_to_store(
        article_records=saved_records,
        store_display_name=store_display_name,
    )

    duration_seconds = round(time.monotonic() - t0, 2)
    finished_at = datetime.now(timezone.utc)

    report: dict[str, Any] = {
        "status": "success" if sync_summary["failed"] == 0 else "partial_failure",
        "started_at": started_at.isoformat(),
        "finished_at": finished_at.isoformat(),
        "duration_seconds": duration_seconds,
        "articles_scraped": len(saved_records),
        "store_name": sync_summary["store_name"],
        "display_name": sync_summary["display_name"],
        "added": sync_summary["added"],
        "updated": sync_summary["updated"],
        "skipped": sync_summary["skipped"],
        "failed": sync_summary["failed"],
        "files_uploaded": sync_summary["files_uploaded"],
        "chunks_embedded": sync_summary["chunks_embedded"],
        "chunking_config": sync_summary["chunking_config"],
    }

    _write_run_artifact(Path(artifact_path), report)

    logger.info(
        "=== Daily job finished (%s) in %.2fs | added=%d updated=%d skipped=%d failed=%d chunks=~%d ===",
        report["status"],
        duration_seconds,
        report["added"],
        report["updated"],
        report["skipped"],
        report["failed"],
        report["chunks_embedded"],
    )
    return report


def _parse_args() -> argparse.Namespace:
    default_limit = int(os.getenv("SCRAPE_LIMIT", str(DEFAULT_LIMIT)))
    default_out = os.getenv("ARTICLES_DIR", str(DEFAULT_OUTPUT_DIR))
    default_artifact = os.getenv("ARTIFACT_PATH", str(DEFAULT_ARTIFACT_PATH))

    parser = argparse.ArgumentParser(
        description="Run one scrape + delta-sync cycle to Gemini File Search Store."
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=default_limit,
        help=f"Maximum number of articles to scrape (default: {default_limit})",
    )
    parser.add_argument(
        "--output-dir",
        default=default_out,
        help=f"Directory to write scraped Markdown files (default: {default_out})",
    )
    parser.add_argument(
        "--store-name",
        default=None,
        help="Override FILE_SEARCH_STORE_DISPLAY_NAME for the Gemini File Search Store.",
    )
    parser.add_argument(
        "--artifact-path",
        default=default_artifact,
        help=f"Path to write the JSON run summary artifact (default: {default_artifact})",
    )
    return parser.parse_args()


def main() -> int:
    load_dotenv()
    args = _parse_args()
    try:
        report = run_daily_job(
            limit=args.limit,
            output_dir=args.output_dir,
            store_display_name=args.store_name,
            artifact_path=args.artifact_path,
        )
    except Exception:  # noqa: BLE001
        logger.exception("Daily job failed with an unhandled error.")
        return 1

    print("\n=== Daily Job Summary ===")
    print(f"Status          : {report['status']}")
    print(f"Store Name      : {report['store_name']} ({report['display_name']})")
    print(f"Articles Scraped: {report['articles_scraped']}")
    print(f"Added           : {report['added']}")
    print(f"Updated         : {report['updated']}")
    print(f"Skipped         : {report['skipped']}")
    print(f"Failed          : {report['failed']}")
    print(f"Chunks Embedded : ~{report['chunks_embedded']}")
    print(f"Duration        : {report['duration_seconds']}s")
    print(f"Artifact        : {args.artifact_path}")

    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
