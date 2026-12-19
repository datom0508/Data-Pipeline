from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup, Comment, Tag
from markdownify import markdownify as md

NOISE_TAGS = frozenset(
    {
        "script",
        "style",
        "noscript",
        "nav",
        "footer",
        "aside",
        "header",
        "form",
        "button",
        "iframe",
        "svg",
    }
)

# Match common navigation/ad/banner tokens without false positives like "padding" or "download".
NOISE_ATTR_PATTERN = re.compile(
    r"(?:^|[\s_-])"
    r"(nav|navbar|footer|sidebar|ad|ads|advert|advertisement|promo|breadcrumb|breadcrumbs|cookie|social-share|share-buttons)"
    r"(?:$|[\s_-])",
    re.IGNORECASE,
)

CODE_LANG_PATTERN = re.compile(r"(?:language|lang)-([a-zA-Z0-9_+-]+)")


def _is_noise_element(tag: Tag) -> bool:
    """Return True if a tag looks like navigation, ad, or boilerplate chrome."""
    if tag.name in ("html", "body", "[document]"):
        return False

    attrs = getattr(tag, "attrs", None) or {}
    role = str(attrs.get("role", "")).lower()
    if role in {"navigation", "banner", "contentinfo", "complementary"}:
        return True

    classes = attrs.get("class") or []
    class_str = " ".join(classes) if isinstance(classes, list) else str(classes)
    el_id = str(attrs.get("id", ""))

    return bool(
        (class_str and NOISE_ATTR_PATTERN.search(class_str))
        or (el_id and NOISE_ATTR_PATTERN.search(el_id))
    )


def _detect_code_language(el: Tag) -> str:
    """Extract code block language from <pre> or nested <code> class names."""
    candidates: list[Tag] = [el]
    code_child = el.find("code")
    if isinstance(code_child, Tag):
        candidates.append(code_child)

    for node in candidates:
        classes = node.get("class") or []
        class_str = " ".join(classes) if isinstance(classes, list) else str(classes)
        match = CODE_LANG_PATTERN.search(class_str)
        if match:
            return match.group(1).lower()
    return ""


def clean_html(html: str) -> str:
    """Remove nav/ads/scripts and normalize HTML while keeping content structure."""
    soup = BeautifulSoup(html or "", "html.parser")

    # Remove HTML comments
    for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
        comment.extract()

    # Remove unwanted noise tags
    for tag in soup.find_all(NOISE_TAGS):
        tag.decompose()

    # Remove elements whose role/class/id indicate nav, ads, or sidebars
    for tag in list(soup.find_all(True)):
        if tag.parent is None:
            continue
        if _is_noise_element(tag):
            tag.decompose()

    # Sanitize links while preserving relative links
    for link in soup.find_all("a"):
        href = (link.get("href") or "").strip()
        if not href or href.lower().startswith("javascript:"):
            link.unwrap()
        else:
            link["href"] = href

    # Remove empty spacer paragraphs that have no media
    for p in soup.find_all("p"):
        if not p.find(["img", "pre", "code", "table"]) and not p.get_text(strip=True):
            p.decompose()

    return str(soup)


def _normalize_markdown(markdown_text: str) -> str:
    """Normalize whitespace and blank lines without mangling fenced code blocks."""
    text = markdown_text.replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ")

    cleaned_lines: list[str] = []
    in_code_block = False
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            cleaned_lines.append(line.rstrip())
        elif in_code_block:
            cleaned_lines.append(line.rstrip())
        else:
            cleaned_lines.append(line.rstrip())

    normalized = "\n".join(cleaned_lines)
    # Collapse 3 or more consecutive newlines into a single blank line
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def html_to_markdown(html: str) -> str:
    """Convert raw article HTML into clean Markdown.

    Preserves headings (ATX # style), relative links, and fenced code blocks,
    while stripping navigation, ads, scripts, and excessive whitespace.
    """
    cleaned = clean_html(html)
    raw_md = md(
        cleaned,
        heading_style="ATX",
        bullets="-",
        code_language_callback=_detect_code_language,
    )
    return _normalize_markdown(raw_md)


def article_to_markdown(article: dict[str, Any]) -> str:
    """Render a scraped Zendesk article dict as a complete Markdown document.

    Includes Title, Article URL (for RAG citations), and Updated At metadata.
    """
    title = (article.get("title") or "Untitled Article").strip()
    html_url = (article.get("html_url") or "").strip()
    updated_at = (article.get("updated_at") or "").strip()
    body_md = html_to_markdown(article.get("body") or "")

    header_lines = [f"# {title}", ""]
    if html_url:
        header_lines.append(f"Article URL: {html_url}")
    if updated_at:
        header_lines.append(f"Updated At: {updated_at}")

    header_lines.extend(["", "---", ""])
    document = "\n".join(header_lines) + body_md
    return document.rstrip() + "\n"


if __name__ == "__main__":
    sample_article = {
        "title": "Sample OptiSigns Guide",
        "html_url": "https://support.optisigns.com/hc/en-us/articles/12345-Sample",
        "updated_at": "2026-12-01T00:00:00Z",
        "body": """
            <nav class="navbar"><a href="/home">Home</a></nav>
            <div class="ad-banner">Buy now!</div>
            <script>alert('tracking');</script>
            <h2>Overview</h2>
            <p>Read the <a href="/hc/en-us/articles/360051014713">YouTube guide</a>.</p>
            <pre><code class="language-json">{"app": "youtube", "autoplay": true}</code></pre>
            <p>&nbsp;</p>
            <footer>Copyright OptiSigns</footer>
        """,
    }
    print(article_to_markdown(sample_article))
