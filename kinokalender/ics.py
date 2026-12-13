"""Write iCalendar (.ics) feeds that Google/Apple/Outlook calendars can subscribe to."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from icalendar import Calendar, Event


def _description(ev: dict) -> str:
    parts = []
    if ev.get("cancelled"):
        parts.append("CANCELLED")
    if ev.get("description"):
        parts.append(ev["description"])
    if ev.get("series"):
        parts.append(f"Series: {ev['series']}")
    credit = ", ".join(x for x in (ev.get("director"), ev.get("country_year")) if x)
    if credit:
        parts.append(credit)
    if ev.get("language_version"):
        parts.append(ev["language_version"])
    if ev.get("note"):
        parts.append(ev["note"])
    if ev.get("url"):
        parts.append(f"Info: {ev['url']}")
    if ev.get("ticket_url"):
        parts.append(f"Tickets: {ev['ticket_url']}")
    return "\n".join(parts)


def build_calendar(events: list[dict], sources: dict[str, dict], name: str,
                   now: datetime | None = None) -> bytes:
    now = now or datetime.now(timezone.utc)
    cal = Calendar()
    cal.add("prodid", "-//kinokalender//EN")
    cal.add("version", "2.0")
    cal.add("calscale", "GREGORIAN")
    cal.add("method", "PUBLISH")
    cal.add("x-wr-calname", name)
    cal.add("x-wr-timezone", "Europe/Berlin")
    cal.add("refresh-interval", timedelta(hours=6), parameters={"VALUE": "DURATION"})
    cal.add("x-published-ttl", "PT6H")

    for ev in events:
        src = sources.get(ev["source"], {})
        e = Event()
        e.add("uid", ev["uid"])
        e.add("dtstamp", now)
        start = datetime.fromisoformat(ev["start"])
        end = datetime.fromisoformat(ev["end"])
        if ev.get("all_day"):
            e.add("dtstart", start.date())
            e.add("dtend", end.date())
        else:  # stored in UTC: unambiguous in every calendar app
            e.add("dtstart", start.astimezone(timezone.utc))
            e.add("dtend", end.astimezone(timezone.utc))
        source_name = src.get("name", ev["source"])
        venue = ev.get("venue") or source_name
        address = ev.get("address") if ev.get("venue") else src.get("address")
        prefix = "CANCELLED: " if ev.get("cancelled") else ""
        e.add("summary", f"{prefix}{ev['title']} · {venue}")
        e.add("location", ", ".join(x for x in (venue, address) if x))
        description = _description(ev)
        if ev.get("venue"):
            description += f"\nvia {source_name}"
        e.add("description", description)
        if ev.get("cancelled"):
            e.add("status", "CANCELLED")
        if ev.get("url"):
            e.add("url", ev["url"])
        e.add("categories", [source_name])
        cal.add_component(e)
    return cal.to_ical()
