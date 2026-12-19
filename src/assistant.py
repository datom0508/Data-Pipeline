from __future__ import annotations

import argparse
import os
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

try:
    from src.uploader import (
        DEFAULT_STORE_DISPLAY_NAME,
        get_gemini_client,
    )
except ImportError:
    from uploader import (
        DEFAULT_STORE_DISPLAY_NAME,
        get_gemini_client,
    )

DEFAULT_MODEL = "gemini-2.5-flash"
SANITY_CHECK_QUESTION = "How do I add a YouTube video?"

# Verbatim system prompt required by the take-home specification.
SYSTEM_PROMPT = (
    "You are OptiBot, the customer-support bot for OptiSigns.com.\n"
    "• Tone: helpful, factual, concise.\n"
    "• Only answer using the uploaded docs.\n"
    "• Max 5 bullet points; else link to the doc.\n"
    '• Cite up to 3 "Article URL:" lines per reply.'
)


def find_store_name(
    client: genai.Client,
    display_name: str = DEFAULT_STORE_DISPLAY_NAME,
) -> str:
    """Find the resource name of an existing File Search Store by display_name."""
    for store in client.file_search_stores.list():
        if getattr(store, "display_name", None) == display_name:
            return store.name
    raise LookupError(
        f"File Search Store with display_name={display_name!r} not found. "
        "Run `python src/uploader.py` first to create the store and upload articles."
    )


def _extract_grounding_sources(response: Any) -> list[str]:
    """Extract retrieved document titles from Gemini grounding metadata."""
    sources: list[str] = []
    candidates = getattr(response, "candidates", None) or []
    for candidate in candidates:
        metadata = getattr(candidate, "grounding_metadata", None)
        if not metadata:
            continue
        chunks = getattr(metadata, "grounding_chunks", None) or []
        for chunk in chunks:
            ctx = getattr(chunk, "retrieved_context", None)
            if ctx:
                title = getattr(ctx, "title", None) or getattr(ctx, "uri", None)
                if title and title not in sources:
                    sources.append(title)
    return sources


def ask_assistant(
    question: str,
    model: str | None = None,
    store_name: str | None = None,
    store_display_name: str | None = None,
    temperature: float = 0.1,
) -> dict[str, Any]:
    """Ask OptiBot a question grounded strictly on the uploaded File Search Store."""
    load_dotenv()
    client = get_gemini_client()

    model_name = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
    display_name = (
        store_display_name
        or os.getenv("FILE_SEARCH_STORE_DISPLAY_NAME")
        or DEFAULT_STORE_DISPLAY_NAME
    )
    resolved_store_name = store_name or find_store_name(client, display_name)

    response = client.models.generate_content(
        model=model_name,
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            tools=[
                types.Tool(
                    file_search=types.FileSearch(
                        file_search_store_names=[resolved_store_name]
                    )
                )
            ],
            temperature=temperature,
        ),
    )

    answer = (getattr(response, "text", None) or "").strip()
    sources = _extract_grounding_sources(response)

    return {
        "question": question,
        "answer": answer,
        "model": model_name,
        "store_name": resolved_store_name,
        "grounding_sources": sources,
    }


def _print_result(result: dict[str, Any]) -> None:
    print(f"\nModel : {result['model']}")
    print(f"Store : {result['store_name']}")
    print(f"Q     : {result['question']}")
    print("\n--- OptiBot Reply ---")
    print(result["answer"])
    if result["grounding_sources"]:
        print("\n--- Retrieved Sources ---")
        for src in result["grounding_sources"]:
            print(f"  - {src}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ask OptiBot questions grounded on the Gemini File Search Store."
    )
    parser.add_argument(
        "question",
        nargs="?",
        default=SANITY_CHECK_QUESTION,
        help=f'Question to ask (default: "{SANITY_CHECK_QUESTION}")',
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"Gemini model name (default: GEMINI_MODEL env or {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--store",
        default=None,
        help="Explicit File Search Store resource name (fileSearchStores/...)",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="Start an interactive Q&A loop in the terminal.",
    )
    args = parser.parse_args()

    if args.interactive:
        print("OptiBot interactive mode (type 'exit' or 'quit' to stop).")
        while True:
            try:
                user_q = input("\nYou: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nBye!")
                break
            if not user_q or user_q.lower() in {"exit", "quit"}:
                break
            result = ask_assistant(
                question=user_q,
                model=args.model,
                store_name=args.store,
            )
            _print_result(result)
    else:
        result = ask_assistant(
            question=args.question,
            model=args.model,
            store_name=args.store,
        )
        _print_result(result)


if __name__ == "__main__":
    main()
