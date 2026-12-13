"""Run the whole pipeline:  python -m kinokalender [options]"""
from __future__ import annotations

import argparse
import hashlib
import logging
import sys
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config as configmod
from . import report
from .dedupe import merge_duplicates
from .ics import build_calendar
from .store import load_json, looks_broken, merge, save_json
from .textify import html_to_text

ROOT = Path(__file__).resolve().parent.parent
# Bump when the way pages are read changes: every page is then read fresh once.
EXTRACT_VERSION = "4"
log = logging.getLogger("kinokalender")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Scrape event sources into a calendar.")
    ap.add_argument("--root", type=Path, default=ROOT, help="folder with config.yaml and sources/")
    ap.add_argument("--data", type=Path, default=ROOT / "data", help="state folder")
    ap.add_argument("--site", type=Path, default=ROOT / "site", help="output folder")
    ap.add_argument("--only", nargs="*", help="only these source ids")
    ap.add_argument("--force", action="store_true", help="re-run the AI even if a page is unchanged")
    ap.add_argument("--html-dir", type=Path, help="read <id>.html from here instead of downloading")
    ap.add_argument("--save-html", type=Path, help="also save downloaded HTML here (for debugging)")
    ap.add_argument("--today", type=date.fromisoformat, help="pretend today is this date (testing)")
    ap.add_argument("--build-only", action="store_true", help="skip scraping; rebuild outputs from stored events")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")

    config, all_sources = configmod.load(args.root)
    log.info("%d sources: %s", len(all_sources), ", ".join(s["id"] for s in all_sources))
    tz = ZoneInfo(config.get("timezone", "Europe/Berlin"))
    default_minutes = int(config.get("default_duration_minutes", 120))
    sources = [s for s in all_sources if not args.only or s["id"] in args.only]
    sources_by_id = {s["id"]: s for s in all_sources}

    now = datetime.now(tz)
    if args.today:
        now = datetime(args.today.year, args.today.month, args.today.day, 12, tzinfo=tz)
    today = now.date()

    events_path = args.data / "events.json"
    cache_path = args.data / "cache.json"
    stored = load_json(events_path, [])
    cache = load_json(cache_path, {})
    fresh_by_source: dict[str, list[dict]] = {}
    failures = []
    run_status: dict[str, str] = {}

    if not args.build_only:
        from .extract import Extractor
        extractor = Extractor()
        context_cm = None
        context = None
        try:
            for src in sources:
                log.info("%s", src["name"])
                urls = configmod.source_urls(src, today)
                try:
                    texts = []
                    for i, url in enumerate(urls):
                        suffix = f"-{i}" if len(urls) > 1 else ""
                        if args.html_dir:
                            html = (args.html_dir / f"{src['id']}{suffix}.html").read_text(encoding="utf-8")
                        else:
                            if context is None:
                                from .fetch import browser_session
                                context_cm = browser_session(str(tz))
                                context = context_cm.__enter__()
                            from .fetch import fetch_html
                            html = fetch_html(context, url, src.get("load_more"), src.get("max_clicks", 20),
                                              expand=src.get("expand"))
                            if args.save_html:
                                args.save_html.mkdir(parents=True, exist_ok=True)
                                (args.save_html / f"{src['id']}{suffix}.html").write_text(html, encoding="utf-8")
                        texts.append((url, html_to_text(html, url)))

                    # Keep the exact text the AI reads, for checking results: data/pages/<id>.md
                    pages_dir = args.data / "pages"
                    pages_dir.mkdir(parents=True, exist_ok=True)
                    (pages_dir / f"{src['id']}.md").write_text(
                        "\n\n".join(f"<!-- {u} -->\n{t}" for u, t in texts), encoding="utf-8")

                    digest = hashlib.sha256(
                        (EXTRACT_VERSION + repr(src) + "".join(t for _, t in texts)
                         # a date window ("days_ahead") moves daily, so such sources are read fresh each day
                         + (today.isoformat() if src.get("days_ahead") else "")).encode()).hexdigest()
                    cached = cache.get(src["id"])
                    if cached and cached.get("events") and cached.get("hash") == digest and not args.force:
                        log.info("  page unchanged, reusing %d events", len(cached["events"]))
                        events = cached["events"]
                        run_status[src["id"]] = f"page unchanged, {len(events)} events"
                    else:
                        events = []
                        for url, text in texts:
                            log.info("  %d characters of text -> AI", len(text))
                            events += extractor.extract(text, src, url, today, tz, default_minutes)
                        run_status[src["id"]] = f"read, {len(events)} events"
                        if events:  # an empty result is retried next run instead of cached
                            cache[src["id"]] = {"hash": digest, "updated": now.isoformat(), "events": events}
                        else:
                            cache.pop(src["id"], None)
                    log.info("  %d events", len(events))
                    if not events:
                        run_status[src["id"]] = "no events found"
                        log.warning("  NO EVENTS found for %s - see data/pages/%s.md for what the AI read",
                                    src["name"], src["id"])

                    before = sum(1 for e in stored if e["source"] == src["id"]
                                 and datetime.fromisoformat(e["start"]) >= now)
                    after = sum(1 for e in events if datetime.fromisoformat(e["start"]) >= now)
                    if before >= 4 and after < before / 2:
                        run_status[src["id"]] += f", DROPPED from {before} to {after} upcoming"
                        log.warning("  upcoming events dropped from %d to %d - check data/pages/%s.md",
                                    before, after, src["id"])
                    if looks_broken(src["id"], events, stored, now):
                        raise RuntimeError("no events found, but upcoming ones were known; keeping old data")
                    fresh_by_source[src["id"]] = events
                except Exception as exc:  # one broken source must not stop the others
                    log.error("  FAILED: %s", exc)
                    failures.append(src["id"])
                    run_status[src["id"]] = f"FAILED: {str(exc)[:120]}"
        finally:
            if context_cm is not None:
                context_cm.__exit__(None, None, None)

        stored = merge(stored, fresh_by_source, now)
        save_json(events_path, stored)
        save_json(cache_path, cache)

    write_outputs(stored, config, sources_by_id, args.site, now)
    if not args.build_only:
        text = report.build([e for e in stored if e["source"] in sources_by_id], sources_by_id, run_status, now)
        report.write(text, args.data)
        for line in text.splitlines():
            if line.startswith("- "):
                log.warning("check: %s", line[2:])
    log.info("done: %d events in total%s", len(stored),
             f"; failed: {', '.join(failures)}" if failures else "")
    return 1 if failures and len(failures) == len(sources) else 0


def write_outputs(events, config, sources_by_id, site: Path, now) -> None:
    site.mkdir(parents=True, exist_ok=True)
    (site / "ics").mkdir(exist_ok=True)
    # Sources whose file was removed (or is broken) drop out of the page and feeds;
    # their history stays in data/ in case the file comes back.
    events = [e for e in events if e["source"] in sources_by_id]
    events = merge_duplicates(events, sources_by_id)
    for old in (site / "ics").glob("*.ics"):
        if old.stem not in sources_by_id:
            old.unlink()
    title = config.get("title", "Kinokalender Berlin")
    (site / "calendar.ics").write_bytes(build_calendar(events, sources_by_id, title))
    for sid, src in sources_by_id.items():
        own = [e for e in events if e["source"] == sid or sid in e.get("also_listed_by", [])]
        (site / "ics" / f"{sid}.ics").write_bytes(
            build_calendar(own, sources_by_id, f"{src['name']} ({title})"))
    save_json(site / "events.json", {
        "title": title,
        "generated": now.isoformat(timespec="minutes"),
        "sources": [{k: s.get(k) for k in ("id", "name", "address", "color")}
                    | {"page": configmod.source_urls(s, now.date())[0]}
                    for s in sources_by_id.values()],
        "events": events,
    })


if __name__ == "__main__":
    sys.exit(main())
