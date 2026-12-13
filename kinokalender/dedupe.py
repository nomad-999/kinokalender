"""Merge the same event listed by more than one source.

Calendars like echtzeitmusik and field notes list many of the same concerts,
and venues with their own source (e.g. KM28) appear in them too. Two events
count as the same when they come from different sources, are on the same day at
the same venue, and start at most 90 minutes apart (one listing may give the
doors time, the other the start).

The kept event is the venue's own source if there is one, otherwise the first
source in alphabetical order. Missing details are filled in from the other
listings, and `also_listed_by` names them.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timedelta

WINDOW = timedelta(minutes=90)
# Words that say nothing about which venue it is.
FILLER = {"berlin", "the", "der", "die", "das", "im", "am", "in", "an", "e", "v", "ev", "und", "and"}


def _tokens(name: str | None) -> set[str]:
    if not name:
        return set()
    t = name.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):  # Kühlspot = Kuehlspot
        t = t.replace(a, b)
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return {w for w in re.findall(r"[a-z0-9]+", t) if w not in FILLER}


def same_venue(a: str | None, b: str | None) -> bool:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    if ta <= tb or tb <= ta:  # "exploratorium" vs "exploratorium berlin"
        return True
    # Mostly the same words. Stricter than half, so that "Kuppelhalle silent green"
    # and "Betonhalle silent green" (two halls, same building) stay apart.
    return len(ta & tb) / len(ta | tb) > 0.6


def similar_titles(a: str, b: str) -> bool:
    """'R25 Xmas Special' ~ 'R25 Xmas Special with Kazuhisa Uchihashi'."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    return ta <= tb or tb <= ta or len(ta & tb) / len(ta | tb) > 0.6


def venue_of(ev: dict, sources: dict[str, dict]) -> str | None:
    return ev.get("venue") or (sources.get(ev["source"]) or {}).get("name")


def merge_duplicates(events: list[dict], sources: dict[str, dict]) -> list[dict]:
    order = list(sources)  # alphabetical, from the sources/ folder

    def rank(ev):  # lower is better
        src = sources.get(ev["source"], {})
        return (1 if src.get("multi_venue") else 0, order.index(ev["source"]) if ev["source"] in order else 99)

    groups: list[list[dict]] = []
    by_day: dict[str, list[list[dict]]] = {}
    for ev in sorted(events, key=lambda e: e["start"]):
        start = datetime.fromisoformat(ev["start"])
        venue = venue_of(ev, sources)
        match = None
        for group in by_day.get(ev["start"][:10], []):
            first = group[0]
            if ev["source"] in {g["source"] for g in group}:
                continue  # never merge two events of the same source
            if abs(datetime.fromisoformat(first["start"]) - start) <= WINDOW and \
                    same_venue(venue, venue_of(first, sources)):
                match = group
                break
        if match is None:
            match = [ev]
            groups.append(match)
            by_day.setdefault(ev["start"][:10], []).append(match)
        else:
            match.append(ev)

    out = []
    for group in groups:
        if len(group) == 1:
            out.append(group[0])
            continue
        group.sort(key=rank)
        best = dict(group[0])
        others = group[1:]
        for other in others:  # fill gaps from the other listings
            for key in ("description", "note", "address", "ticket_url", "series", "director"):
                if not best.get(key) and other.get(key):
                    best[key] = other[key]
            src_page = (sources.get(best["source"]) or {}).get("url")
            if best.get("url") in (None, src_page) and other.get("url"):
                best["url"] = other["url"]
        best["also_listed_by"] = [o["source"] for o in others]
        out.append(best)
    return sorted(out, key=lambda e: (e["start"], e["source"], e["title"]))
