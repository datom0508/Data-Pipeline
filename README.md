# Support Knowledge Base Pipeline & AI Assistant

A lightweight Python pipeline that scrapes support articles via the Zendesk Help Center API, normalizes them into clean Markdown, programmatically embeds them into a Google Gemini File Search Store (Vector Store), and queries a grounded support assistant.

## Project Structure

```text
.
├── main.py                             # Daily job entry point (scrape -> delta-sync -> exit 0)
├── Dockerfile                          # Container image for one-shot daily execution
├── .github/workflows/daily_sync.yml    # Scheduled daily GitHub Actions job (Docker)
├── src/
│   ├── scraper.py                      # Fetch 40 published articles via Zendesk API
│   ├── converter.py                    # Clean HTML & convert to clean Markdown
│   ├── uploader.py                     # Stateless delta-sync to Gemini File Search Store
│   └── assistant.py                    # Query grounded Gemini assistant with verbatim prompt
├── data/articles/                      # Generated clean Markdown files
├── requirements.txt
└── .env.sample
```

## Setup

1. Create and activate a virtual environment, then install dependencies:
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .\.venv\Scripts\Activate.ps1
   # macOS/Linux:
   # source .venv/bin/activate

   pip install -r requirements.txt
   ```
2. Configure environment variables (never commit `.env`):
   ```bash
   cp .env.sample .env
   ```
   Fill in your `GEMINI_API_KEY` from [Google AI Studio](https://aistudio.google.com/apikey).

## How to Run Locally

```bash
# Run full scrape + delta-sync job once
python main.py

# Or run each step individually:
python src/scraper.py
python src/uploader.py

# Run sanity check "How do I add a YouTube video?"
python src/assistant.py

# Optional: ask a custom question or start interactive mode
python src/assistant.py "How do I use Trash to restore deleted content?"
python src/assistant.py --interactive
```

### Run with Docker

```bash
docker build -t kb-sync .
docker run --rm -e API_KEY="your_gemini_api_key" kb-sync main.py
```

## Chunking Strategy

- **Method**: Gemini File Search `white_space_config` (`max_tokens_per_chunk=400`, `max_overlap_tokens=40`).
- **Why**: Help-center guides consist of short, step-by-step instructions. A 400-word chunk keeps individual procedures intact for accurate semantic retrieval, while a 40-word (10%) overlap preserves continuity across chunk boundaries without excessive duplication. Each file begins with its `# Title` and `Article URL:` metadata so retrieved chunks reliably include citation links.

## Results Achieved

- **Part 1**: Scraped **40** published articles via Zendesk API into `data/articles/<title>.md`, preserving headings, code blocks, and relative links while stripping nav, ads, scripts, and boilerplate HTML.


![Scrape 40 articles from Optisign](docs/scrape.png)


- **Part 2**: Programmatically created/reused a persistent Gemini File Search Store (`google-genai` SDK), embedded all 40 `.md` files with file/chunk count logging, and verified grounded responses with `Article URL:` citations.

![Uploading md files to Gemini File Search Store](docs/upload-1.png)


![Uploading md files to Gemini File Search Store](docs/upload-2.png)

### Assistant Sanity Check Screenshot

Sample query: *"How do I add a YouTube video?"*

![Assistant Sanity Check](docs/assistant_sanity_check.png)

## Daily Job & Logs

- **Part 3 (Delta Sync & Daily Deployment)**: `main.py` re-scrapes all 40 articles, compares each article's SHA-256 `content_hash` against `custom_metadata` stored on Gemini File Search Store documents (fully stateless across container runs), uploads only `added`/`updated` deltas, skips unchanged files (`skipped`), writes `data/last_run.json`, and exits `0`.
- **Schedule**: Runs once per day via GitHub Actions (`cron: "0 0 * * *"` — 00:00 UTC) using the repository `Dockerfile`.
- **Job Logs & Last Run Artifact**: [Daily Knowledge Base Sync — GitHub Actions Logs](https://github.com/datom0508/Data-Pipeline/actions/workflows/daily_sync.yml) (each run displays `added` / `updated` / `skipped` counts in the Step Summary and attaches `daily-sync-last-run` containing `last_run.json`).

