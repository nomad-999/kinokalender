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
    """Combine saved events with this run's results.

    The page is the truth for every day it shows: for each source read
    successfully this run, its fresh results replace all of its saved events from
    today on, and on every earlier day that the fresh results include. Days the
    page no longer shows are kept as history.
    """
    cutoff = now - timedelta(days=keep_days)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    seen = now.isoformat(timespec="minutes")
    fresh_days = {sid: {e["start"][:10] for e in evs} for sid, evs in fresh_by_source.items()}
    out: dict[str, dict] = {}
    for ev in stored:
        start = datetime.fromisoformat(ev["start"])
        if start < cutoff:
            continue
        if ev["source"] in fresh_by_source and (start >= today or ev["start"][:10] in fresh_days[ev["source"]]):
            continue  # replaced by this run's results
        out[ev["uid"]] = ev
    for events in fresh_by_source.values():
        for ev in events:
            if datetime.fromisoformat(ev["start"]) >= cutoff:
                out[ev["uid"]] = dict(ev, seen=seen)
    events = drop_stale_history(list(out.values()))
    return sorted(events, key=lambda e: (e["start"], e["source"], e["title"]))


def drop_stale_history(events: list[dict]) -> list[dict]:
    """Past events: if one source has several events at the same time and venue
    that were last seen in DIFFERENT runs, only the most recently seen ones are
    real; the older ones are leftovers of an earlier, worse reading. (Several
    events seen in the same run are kept: cinemas often have two screens.)"""
    groups: dict[tuple, list[dict]] = {}
    for ev in events:
        groups.setdefault((ev["source"], ev["start"], (ev.get("venue") or "").lower()), []).append(ev)
    out = []
    for group in groups.values():
        latest = max(e.get("seen", "") for e in group)
        out += [e for e in group if e.get("seen", "") == latest]
    return out


def looks_broken(source_id: str, fresh: list[dict], stored: list[dict], now: datetime) -> bool:
    """A scrape that returns nothing while we still know upcoming events is
    more likely a site change or outage than a cancelled programme."""
    if fresh:
        return False
    upcoming = [e for e in stored if e["source"] == source_id
                and datetime.fromisoformat(e["start"]) > now + timedelta(days=1)]
    return len(upcoming) > 0
