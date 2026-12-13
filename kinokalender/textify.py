"""Turn a page's HTML into compact markdown for the AI: less noise, fewer tokens."""
from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from markdownify import markdownify

# Never contain programme text: always safe to drop.
DROP_TAGS = ["script", "style", "noscript", "svg", "img", "picture", "iframe", "video",
             "template", "select", "input", "textarea"]
# Page furniture -- but only the site-wide kind. Inside a listing these same tags
# are used for real content (an <article><header> holding a film's title, a
# search <form> wrapping the results), so those are kept.
SITE_CHROME = ["header", "footer", "nav"]
CONTENT_PARENTS = ["article", "li", "main", "section", "form", "table"]
NOISE = re.compile(r"cookie|consent", re.I)
MAX_NOISE_CHARS = 2000  # a "cookie" box with more text than this is probably not one


def _small(tag) -> bool:
    return len(tag.get_text(" ", strip=True)) <= MAX_NOISE_CHARS


def html_to_text(html: str, base_url: str) -> str:
    soup = BeautifulSoup(html, "html.parser")

    for tag in soup(DROP_TAGS):
        tag.decompose()
    for tag in soup(SITE_CHROME):
        if not tag.decomposed and tag.find_parent(CONTENT_PARENTS) is None and _small(tag):
            tag.decompose()
    for tag in soup.select("[role=dialog], [aria-modal=true]"):
        if not tag.decomposed and _small(tag):
            tag.decompose()
    for tag in soup.find_all(True):
        if tag.decomposed or tag.attrs is None:  # already removed with a parent
            continue
        ident = " ".join([tag.get("id") or "", *(tag.get("class") or [])])
        if ident and NOISE.search(ident) and tag.name not in ("html", "body", "main") and _small(tag):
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
