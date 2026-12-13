"""A short check report after every run: data/report.md, and on the run's page
in GitHub Actions (the "Summary" tab).

It lists, per source, what happened this run and when it last worked, and flags
things worth a look: suspicious titles, several events of one source at the same
time and place, events merged across sources, sources that stopped updating.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta
from pathlib import Path

from .dedupe import merge_duplicates

ODD_TITLE = re.compile(r"unknown|unbekannt|untitled|ohne titel|\?\?|^\W*$", re.I)
STALE_AFTER = timedelta(days=3)


def build(events: list[dict], sources: dict[str, dict], run_status: dict[str, str], now: datetime) -> str:
    upcoming = [e for e in events if datetime.fromisoformat(e["end"]) >= now]
    lines = [f"# Calendar check, {now:%d %b %Y %H:%M}", ""]

    # --- per source ---------------------------------------------------------
    lines += ["| Source | This run | Upcoming | Last confirmed |", "|---|---|---:|---|"]
    problems = []
    for sid, src in sources.items():
        mine = [e for e in upcoming if e["source"] == sid]
        last = max((e.get("seen", "") for e in events if e["source"] == sid), default="")
        status = run_status.get(sid, "not run")
        flag = ""
        if status.startswith(("FAILED", "no events")) or "DROPPED" in status:
            flag = "⚠️ "
            problems.append(f"**{src['name']}**: {status}. What the AI read is in `data/pages/{sid}.md`.")
        last_dt = datetime.fromisoformat(last) if last else None
        if last_dt and last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=now.tzinfo)
        if last_dt and now - last_dt > STALE_AFTER:
            flag = "⚠️ "
            problems.append(f"**{src['name']}** hasn't been confirmed since {last[:16].replace('T', ' ')}.")
        lines.append(f"| {flag}{src['name']} | {status} | {len(mine)} | {last[:16].replace('T', ' ') or '–'} |")
    lines.append("")

    # --- things to look at --------------------------------------------------
    odd = [e for e in upcoming if ODD_TITLE.search(e["title"]) or len(e["title"]) < 3]
    for e in odd:
        problems.append(f"Odd title: “{e['title']}” ({sources.get(e['source'], {}).get('name', e['source'])}, "
                        f"{e['start'][:16].replace('T', ' ')})")

    same_time: dict[tuple, list[dict]] = {}
    for e in upcoming:
        same_time.setdefault((e["source"], e["start"], (e.get("venue") or "").lower()), []).append(e)
    clusters = [g for g in same_time.values() if len(g) > 1]

    merged = [e for e in merge_duplicates(upcoming, sources) if e.get("also_listed_by")]

    if problems:
        lines += ["## Needs a look", ""] + [f"- {p}" for p in problems] + [""]
    else:
        lines += ["No problems found.", ""]

    if clusters:
        lines += ["## Same source, same time and place",
                  "Fine for cinemas with several screens; otherwise possibly a duplicate.", ""]
        for g in clusters[:30]:
            name = sources.get(g[0]["source"], {}).get("name", g[0]["source"])
            lines.append(f"- {g[0]['start'][:16].replace('T', ' ')} {name}: "
                         + " / ".join(f"“{e['title']}”" for e in g))
        lines.append("")

    if merged:
        lines += [f"## Merged across sources ({len(merged)})", ""]
        for e in merged[:30]:
            others = ", ".join(sources.get(s, {}).get("name", s) for s in e["also_listed_by"])
            lines.append(f"- {e['start'][:16].replace('T', ' ')} “{e['title']}” "
                         f"({sources.get(e['source'], {}).get('name', e['source'])}; also {others})")
        lines.append("")

    cancelled = sum(1 for e in upcoming if e.get("cancelled"))
    if cancelled:
        lines += [f"{cancelled} upcoming event(s) are marked as cancelled.", ""]
    return "\n".join(lines)


def write(text: str, data_dir: Path) -> None:
    (data_dir / "report.md").write_text(text, encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")  # shown on the run's page in GitHub
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")
