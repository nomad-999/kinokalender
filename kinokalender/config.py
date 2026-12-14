"""Load settings and sources.

Layout:
    config.yaml            global settings (title, timezone, default duration)
    sources/<id>.yaml      one file per venue/programme; the file name is the id

Adding a venue = adding one file to sources/. Files starting with "_" (like
_template.yaml) are ignored, so you can park a source by renaming it to _name.yaml.
"""
from __future__ import annotations

import logging
import re
from datetime import date
from pathlib import Path

import yaml

log = logging.getLogger(__name__)

DEFAULTS = {"title": "Kinokalender Berlin", "timezone": "Europe/Berlin", "default_duration_minutes": 120}
PALETTE = ["#c2410c", "#0284c7", "#15803d", "#7c3aed", "#be185d", "#4d7c78", "#ca8a04",
           "#0f766e", "#9333ea", "#b91c1c", "#1d4ed8", "#65a30d"]


def _check(src: dict, origin: str) -> str | None:
    if not isinstance(src, dict):
        return "not a list of settings"
    for key in ("name", "url"):
        if not src.get(key):
            return f"missing '{key}'"
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", str(src.get("id", ""))):
        return f"id {src.get('id')!r} should be lowercase letters, digits, - or _"
    return None


def load(root: Path) -> tuple[dict, list[dict]]:
    """Return (settings, sources). Broken source files are skipped with an error
    in the log, so one typo can't stop the whole calendar."""
    settings = dict(DEFAULTS)
    sources: list[dict] = []

    config_file = root / "config.yaml"
    if config_file.exists():
        settings.update(yaml.safe_load(config_file.read_text(encoding="utf-8")) or {})

    src_dir = root / "sources"
    if src_dir.is_dir():
        for path in sorted(src_dir.glob("*.y*ml")):
            if path.name.startswith("_"):
                continue
            try:
                src = yaml.safe_load(path.read_text(encoding="utf-8"))
            except yaml.YAMLError as exc:
                log.error("sources/%s: not valid YAML, skipped (%s)", path.name, str(exc).splitlines()[0])
                continue
            if isinstance(src, dict):
                src.setdefault("id", path.stem.lower())
            sources.append((src, f"sources/{path.name}"))

    result, seen = [], {}
    for src, origin in sources:
        problem = _check(src, origin)
        if problem:
            log.error("%s: %s, skipped", origin, problem)
            continue
        if src["id"] in seen:  # e.g. babylon.yaml and babylon.yml
            log.error("%s: id %r already used by %s, skipped", origin, src["id"], seen[src["id"]])
            continue
        seen[src["id"]] = origin
        result.append(src)

    for i, src in enumerate(result):
        src.setdefault("color", PALETTE[i % len(PALETTE)])
    return settings, result


# Date codes allowed in a source URL: %Y (2027), %y (27), %m (01), %d (01).
# "%d" followed by a hex digit is percent-encoding (%D0...), not a date code.
DATE_CODE = re.compile(r"%(?:[Yym]|d(?![0-9A-Fa-f]))")


def source_urls(src: dict, today: date) -> list[str]:
    """The page(s) to read for a source. A URL containing date codes like
    %d.%m.%Y is filled in for the 1st of this month and, with `months: N`,
    the following months too (for calendars that show one month per page)."""
    urls = src["url"] if isinstance(src["url"], list) else [src["url"]]
    months = int(src.get("months", 1))
    out = []
    for url in urls:
        if not DATE_CODE.search(url):
            out.append(url)
            continue
        y, m = today.year, today.month
        for _ in range(max(months, 1)):
            first = date(y, m, 1)
            # Only the date codes are filled in, so percent-encoded parts of a
            # URL (%20, %C3%BC) stay as they are.
            out.append(DATE_CODE.sub(lambda c: first.strftime(c.group(0)), url))
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out
