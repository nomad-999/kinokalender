"""Use Claude to turn a page's text into structured events, then validate them in code.

The model only reads the page; dates, years, times and links are checked
and fixed afterwards in plain Python, so one odd answer can't break the calendar.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from .textify import chunk_text

log = logging.getLogger(__name__)

DEFAULT_MODEL = os.environ.get("KINOKALENDER_MODEL", "claude-haiku-5-5")
PAST_DAYS = 45          # past events on a page are still read, back to this many days
CHUNK_CHARS = 20_000   # page text per AI call
MAX_SPLITS = 4         # how often a piece may be halved when the answer is too long

TOOL = {
    "name": "save_events",
    "description": "Save every dated event/screening found on the page.",
    "input_schema": {
        "type": "object",
        "properties": {
            "events": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Film or event title only, without the series name or language tag."},
                        "date": {"type": "string", "description": "YYYY-MM-DD"},
                        "weekday_on_page": {"type": ["string", "null"], "description": "Weekday exactly as printed for this date (e.g. 'So', 'Sun', 'Sonntag'), or null."},
                        "time": {"type": ["string", "null"], "description": "Start time HH:MM, 24h, exactly as printed (keep '24:00'). Null if no time."},
                        "end_time": {"type": ["string", "null"], "description": "End time HH:MM if printed, else null."},
                        "duration_minutes": {"type": ["integer", "null"], "description": "Runtime in minutes if printed, else null."},
                        "series": {"type": ["string", "null"], "description": "Film series / programme strand, if any."},
                        "director": {"type": ["string", "null"]},
                        "country_year": {"type": ["string", "null"], "description": "e.g. 'France 1964'"},
                        "language_version": {"type": ["string", "null"], "description": "e.g. 'OmU', 'OV', 'Original version with English subtitles'"},
                        "note": {"type": ["string", "null"], "description": "Guests, Q&A, introductions, doors/start times, price. Short."},
                        "description": {"type": ["string", "null"], "description": "For concerts/performances: the line-up or a 1-2 sentence summary, max ~300 characters. Null for films."},
                        "venue": {"type": ["string", "null"], "description": "Venue name, only if the page lists events at many different venues."},
                        "address": {"type": ["string", "null"], "description": "Venue street address, only if printed with the event."},
                        "cancelled": {"type": "boolean", "description": "True if the page says this event is cancelled/abgesagt/entfällt."},
                        "url": {"type": ["string", "null"], "description": "Link to the event/film detail page."},
                        "ticket_url": {"type": ["string", "null"]},
                    },
                    "required": ["title", "date", "time"],
                },
            }
        },
        "required": ["events"],
    },
}

SYSTEM = """You extract screenings/events from the text of an event-listing web page.

Rules:
- Return one entry per individual screening/occurrence (a film shown 3 times = 3 entries).
- Only include entries that have a concrete date on the page. Skip undated overviews,
  navigation, "coming soon" teasers without dates, and closure notices
  ("Betriebsferien", "keine Vorstellung", "geschlossen").
- Dates on the page often have no year. Pick the year so the date is the nearest one
  on or after roughly a week before TODAY (lists that run past December continue into
  the next year).
- When a date appears only once above several times, it applies to all following
  times until the next date.
- Events marked as cancelled: still include them, with cancelled = true.
- Copy times exactly as printed, converted to HH:MM ("18.30 Uhr" -> "18:30"; keep "24:00").
- Keep titles in their original language; don't translate or embellish anything.
- If an entry has no visible title, skip it. Never write placeholders like "Unknown".
- Leave out fields the page doesn't state (don't write them as null): answers must stay short.
  Never invent links.
"""

WEEKDAYS = {  # first two letters -> Python weekday()
    "mo": 0, "di": 1, "tu": 1, "mi": 2, "we": 2, "do": 3, "th": 3,
    "fr": 4, "sa": 5, "so": 6, "su": 6,
}


def _norm_title(title: str) -> str:
    t = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def make_uid(source_id: str, start_iso: str, title: str) -> str:
    h = hashlib.sha1(f"{source_id}|{start_iso}|{_norm_title(title)}".encode()).hexdigest()
    return f"{h[:20]}@kinokalender"


def _fix_date(d: date, today: date, weekday_text: str | None, after_midnight: bool) -> date | None:
    """Check the model's date. The year is often missing on pages, so the year may
    be corrected; the printed weekday must match the date. Returns None when the
    weekday contradicts the date in every plausible year: then the model has put
    the event on the wrong day and it is better left out than shown wrongly."""
    candidates = [d]
    for delta in (1, -1):
        try:
            candidates.append(d.replace(year=d.year + delta))
        except ValueError:  # 29 Feb
            pass
    lo, hi = today - timedelta(days=PAST_DAYS), today + timedelta(days=400)
    plausible = [c for c in candidates if lo <= c <= hi]
    wd = WEEKDAYS.get((weekday_text or "").strip().lower()[:2])
    if wd is not None:
        def fits(c):  # "Sa 24:00" is Sunday 00:00: the printed weekday is the day before
            return c.weekday() == wd or (after_midnight and (c - timedelta(days=1)).weekday() == wd)
        matching = [c for c in plausible if fits(c)]
        if matching:
            return matching[0]
        if plausible:
            return None
    if plausible:
        return plausible[0]
    return min(candidates, key=lambda c: abs((c - today).days))


def _parse_hm(s: str | None) -> tuple[int, int] | None:
    if not s:
        return None
    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})", s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return (h, mi) if 0 <= h <= 24 and 0 <= mi < 60 else None


def _clean(s) -> str | None:
    if s is None:
        return None
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s or None


PLACEHOLDER_TITLE = re.compile(
    r"^(unknown|untitled|unbekannt\w*|ohne titel|kein titel|no title|n/?a|title|titel)"
    r"( (film|titel|title|event|veranstaltung))?$", re.I)


def normalize(raw: dict, source: dict, page_url: str, today: date, tz: ZoneInfo,
              default_minutes: int) -> dict | None:
    title = _clean(raw.get("title"))
    if not title or PLACEHOLDER_TITLE.match(title.strip(" .")):
        return None  # the model couldn't see a title; a made-up one is worse than none
    try:
        d = date.fromisoformat(str(raw.get("date"))[:10])
    except ValueError:
        log.warning("  skipping %r: bad date %r", title, raw.get("date"))
        return None
    hm = _parse_hm(raw.get("time"))
    after_midnight = bool(hm) and hm[0] in (0, 24) and hm[1] == 0
    fixed = _fix_date(d, today, raw.get("weekday_on_page"), after_midnight)
    if fixed is None:
        log.warning("  skipping %r: %s is not a %s", title, d.isoformat(), raw.get("weekday_on_page"))
        return None
    d = fixed

    all_day = hm is None
    if all_day:
        start = datetime(d.year, d.month, d.day, tzinfo=tz)
        end = start + timedelta(days=1)
    else:
        h, mi = hm
        start = datetime(d.year, d.month, d.day, tzinfo=tz) + timedelta(hours=h, minutes=mi)
        end = None
        ehm = _parse_hm(raw.get("end_time"))
        if ehm:
            end = datetime(start.year, start.month, start.day, tzinfo=tz) + timedelta(hours=ehm[0], minutes=ehm[1])
            if end <= start:
                end += timedelta(days=1)
        if end is None:
            dur = raw.get("duration_minutes")
            dur = dur if isinstance(dur, int) and 5 <= dur <= 900 else default_minutes
            end = start + timedelta(minutes=dur)

    def link(u):
        u = _clean(u)
        if not u:
            return None
        u = urljoin(page_url, u)
        return u if u.startswith(("http://", "https://")) else None

    if start.date() < today - timedelta(days=PAST_DAYS):
        return None
    days_ahead = source.get("days_ahead")
    if days_ahead and start.date() > today + timedelta(days=int(days_ahead)):
        return None

    multi = bool(source.get("multi_venue"))
    venue = _clean(raw.get("venue")) if multi else None
    if venue:
        excluded = [_norm_title(v) for v in source.get("exclude_venues") or []]
        nv = _norm_title(venue)
        if any(x and (x == nv or x in nv.split() or nv.startswith(x + " ")) for x in excluded):
            return None  # this venue has its own source; avoid duplicates
    description = _clean(raw.get("description"))
    if description and len(description) > 400:
        description = description[:397].rsplit(" ", 1)[0] + "…"

    start_iso = start.isoformat()
    # For multi-venue calendars the venue is part of the identity of an event.
    uid_title = f"{title}|{_norm_title(venue)}" if venue else title
    return {
        "uid": make_uid(source["id"], start_iso, uid_title),
        "source": source["id"],
        "title": title,
        "start": start_iso,
        "end": end.isoformat(),
        "all_day": all_day,
        "series": _clean(raw.get("series")),
        "director": _clean(raw.get("director")),
        "country_year": _clean(raw.get("country_year")),
        "language_version": _clean(raw.get("language_version")),
        "note": _clean(raw.get("note")),
        "description": description,
        "venue": venue,
        "address": _clean(raw.get("address")) if multi else None,
        "cancelled": raw.get("cancelled") is True,
        "url": link(raw.get("url")) or page_url,
        "ticket_url": link(raw.get("ticket_url")),
    }


class Extractor:
    def __init__(self, model: str = DEFAULT_MODEL):
        self.model = model
        self._client = None

    def call_model(self, user_prompt: str) -> list[dict]:
        """Ask Claude for the events in one piece of page text. Sets
        self.truncated when the answer hit the output limit."""
        if self._client is None:
            import anthropic
            self._client = anthropic.Anthropic(max_retries=4)
        msg = self._client.messages.create(
            model=self.model,
            max_tokens=16_000,
            system=SYSTEM,
            tools=[TOOL],
            tool_choice={"type": "tool", "name": TOOL["name"]},
            messages=[{"role": "user", "content": user_prompt}],
        )
        self.truncated = msg.stop_reason == "max_tokens"
        for block in msg.content:
            if block.type == "tool_use" and isinstance(block.input, dict):
                return list(block.input.get("events") or [])
        return []

    def _prompt(self, chunk: str, source: dict, page_url: str, today: date, partial: bool) -> str:
        return (
            f"TODAY: {today.isoformat()} ({today.strftime('%A')})\n"
            f"Venue: {source['name']}\nPage: {page_url}\n"
            + ("This page lists events at MANY different venues: fill venue and address for each.\n"
               if source.get("multi_venue") else "")
            + (f"Only include events up to {(today + timedelta(days=int(source['days_ahead']))).isoformat()}; "
               "skip everything later.\n" if source.get("days_ahead") else "")
            + (f"Notes about this page: {source['hints'].strip()}\n" if source.get("hints") else "")
            + ("(This is one part of a longer page; parts overlap. Skip any entries that come BEFORE "
               "the first date shown in this part: their date is not visible here and they are read "
               "in the previous part. Also skip an entry cut off at the very end.)\n" if partial else "")
            + f"\n<page>\n{chunk}\n</page>"
        )

    def _extract_piece(self, chunk: str, source: dict, page_url: str, today: date,
                       partial: bool, depth: int = 0) -> list[dict]:
        self.truncated = False
        raws = self.call_model(self._prompt(chunk, source, page_url, today, partial))
        if getattr(self, "truncated", False):
            if depth < MAX_SPLITS and len(chunk) > 500:
                # Too many events for one answer: split this piece in half and ask again.
                halves = chunk_text(chunk, max_chars=len(chunk) // 2 + 1, overlap_lines=15)
                log.info("  answer too long; splitting %d characters into %d parts", len(chunk), len(halves))
                out = []
                for half in halves:
                    out += self._extract_piece(half, source, page_url, today, True, depth + 1)
                return out
            log.warning("  model output was cut off; some events may be missing")
        return raws

    def extract(self, text: str, source: dict, page_url: str, today: date,
                tz: ZoneInfo, default_minutes: int) -> list[dict]:
        from .dedupe import similar_titles
        events: dict[str, dict] = {}
        chunks = chunk_text(text, max_chars=CHUNK_CHARS)
        for chunk in chunks:
            for raw in self._extract_piece(chunk, source, page_url, today, len(chunks) > 1):
                ev = normalize(raw, source, page_url, today, tz, default_minutes)
                if not ev or ev["uid"] in events:
                    continue
                # The same entry read twice in overlapping parts, worded slightly
                # differently: keep the more detailed title.
                twin = next((e for e in events.values() if e["start"] == ev["start"]
                             and (e.get("venue") or "") == (ev.get("venue") or "")
                             and similar_titles(e["title"], ev["title"])), None)
                if twin:
                    if len(ev["title"]) > len(twin["title"]):
                        del events[twin["uid"]]
                        events[ev["uid"]] = {**ev, **{k: v for k, v in twin.items() if v and not ev.get(k)}}
                    continue
                events[ev["uid"]] = ev
        return sorted(events.values(), key=lambda e: e["start"])
