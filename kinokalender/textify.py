"""Turn a page's HTML into compact markdown for the AI: less noise, fewer tokens."""
from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from markdownify import markdownify

DROP_TAGS = ["script", "style", "noscript", "svg", "img", "picture", "iframe",
             "video", "form", "header", "footer", "nav", "template"]
NOISE = re.compile(r"cookie|consent|newsletter|banner|modal|social", re.I)


def html_to_text(html: str, base_url: str) -> str:
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(DROP_TAGS):
        tag.decompose()
    for tag in soup.select("[role=dialog], [aria-modal=true]"):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.decomposed or tag.attrs is None:  # already removed with a parent
            continue
        ident = " ".join([tag.get("id") or "", *(tag.get("class") or [])])
        if ident and NOISE.search(ident) and tag.name not in ("html", "body", "main"):
            tag.decompose()

    # Absolute links, so event and ticket URLs survive.
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            a.unwrap()
        else:
            a["href"] = urljoin(base_url, href)

    root = soup.find("main") or soup.body or soup
    if root is not soup and len(root.get_text(strip=True)) < 200:
        root = soup.body or soup

    md = markdownify(str(root), heading_style="ATX", strip=["span"])
    md = re.sub(r"\[\s*\]\([^)]*\)", "", md)           # empty links
    md = re.sub(r"[ \t ]+", " ", md)
    md = re.sub(r" *\n *", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip()


def chunk_text(text: str, max_chars: int = 30_000, overlap_lines: int = 40) -> list[str]:
    """Split long pages on line boundaries. Chunks overlap so that a date heading
    at the end of one chunk is still visible at the start of the next."""
    if len(text) <= max_chars:
        return [text]
    lines = text.split("\n")
    chunks, start = [], 0
    while start < len(lines):
        size, end = 0, start
        while end < len(lines) and size + len(lines[end]) + 1 <= max_chars:
            size += len(lines[end]) + 1
            end += 1
        end = max(end, start + 1)
        chunks.append("\n".join(lines[start:end]))
        if end >= len(lines):
            break
        start = max(end - overlap_lines, start + 1)
    return chunks
