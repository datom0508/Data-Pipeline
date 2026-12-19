# Support Knowledge Base Pipeline & AI Assistant

A lightweight Python pipeline that scrapes support articles via the Zendesk Help Center API, normalizes them into clean Markdown, programmatically embeds them into a Google Gemini File Search Store (Vector Store), and queries a grounded support assistant.

## Project Structure

```text
.
├── src/
│   ├── scraper.py      # Fetch 40 published articles
│   ├── converter.py    # Clean HTML & convert to clean Markdown
│   ├── uploader.py     # Upload Markdown files to Gemini File Search Store
│   └── assistant.py    # Query grounded Gemini assistant with verbatim system prompt
├── data/articles/      # Generated clean Markdown files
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
# Scrape 40 articles (including YouTube guides) & convert to Markdown
python src/scraper.py

# Programmatically upload & embed Markdown files into Gemini File Search Store
python src/uploader.py

# Run sanity check ("How do I add a YouTube video?")
python src/assistant.py

# Optional: ask a custom question or start interactive mode
python src/assistant.py "How do I use Trash to restore deleted content?"
python src/assistant.py --interactive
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

## Daily Job Logs

