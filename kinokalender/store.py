"""Keep a running list of events between runs.

Source pages only show upcoming screenings. If we simply rewrote the calendar
from each scrape, past screenings would vanish from people's calendars. Instead:
  * future events of a source are replaced by its latest scrape (so cancelled or
    moved screenings disappear),
  * past events are kept for `keep_days`,
  * if a source fails or suddenly returns nothing, its old events are kept.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def merge(stored: list[dict], fresh_by_source: dict[str, list[dict]], now: datetime,
          keep_days: int = 60) -> list[dict]:
    cutoff = now - timedelta(days=keep_days)
    out: dict[str, dict] = {}
    for ev in stored:
        start = datetime.fromisoformat(ev["start"])
        if start < cutoff:
            continue
        fresh = fresh_by_source.get(ev["source"])
        if fresh is not None and datetime.fromisoformat(ev["end"]) > now:
            continue  # upcoming: replaced by the fresh scrape
        out[ev["uid"]] = ev
    for events in fresh_by_source.values():
        for ev in events:
            if datetime.fromisoformat(ev["start"]) >= cutoff:
                out[ev["uid"]] = ev
    return sorted(out.values(), key=lambda e: (e["start"], e["source"], e["title"]))


def looks_broken(source_id: str, fresh: list[dict], stored: list[dict], now: datetime) -> bool:
    """A scrape that returns nothing while we still know upcoming events is
    more likely a site change or outage than a cancelled programme."""
    if fresh:
        return False
    upcoming = [e for e in stored if e["source"] == source_id
                and datetime.fromisoformat(e["start"]) > now + timedelta(days=1)]
    return len(upcoming) > 0
