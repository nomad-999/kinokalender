# Kinokalender Berlin

Collects the programmes of a few Berlin cinemas and concert listings into one
calendar webpage and subscribable `.ics` feeds. Each listing page is read by Claude
(an AI model), so it doesn't matter that every site formats its programme differently.

Current sources (one file each in `sources/`): Kino Arsenal, Zeughauskino,
Kino Krokodil, fsk Kino, Lichtblick-Kino, and the echtzeitmusik concert calendar
(many venues; the next 4 weeks).

## How it works

```
sources/*.yaml ► headless browser ─► page text ─► Claude ─► checks in code ─► data/events.json
                (clicks "load more")   (changed?)  (JSON)    (year, weekday,    │
                                                              24:00, links)     ▼
                                                    site/index.html + events.json
                                                    site/calendar.ics + site/ics/<cinema>.ics
```

* **Only changed pages cost money.** Each page's text is fingerprinted; if it hasn't
  changed since the last run, the previous result is reused.
* **Dates are checked in code.** Listings rarely print the year. The model picks one,
  then the code checks it against the printed weekday (e.g. "Sa 09.01." → 2027) and
  fixes it if needed. "24:00" becomes midnight of the next day.
* **Past screenings stay in your calendar** for 60 days. Upcoming ones are replaced
  on every run, so cancelled or moved screenings disappear.
* **Cancelled events stay visible**, crossed out on the page and marked as cancelled
  in calendar apps, instead of silently disappearing.
* **A broken source doesn't wipe its events.** If a site is down or redesigned and
  returns nothing, the old events are kept and the run log shows `FAILED`.

## Checking the results

After every run, a short **check report** appears on the run's page in GitHub
(Actions → the run → **Summary**) and is saved as `data/report.md`. It shows, per
source, what happened this run, how many upcoming events there are and when the
source was last confirmed, and it flags things worth a look:

- sources that failed, found nothing, or haven't been confirmed for 3 days
- suspicious titles ("Unknown", "??")
- several events of one source at the same time and place (fine for cinemas with
  two screens, otherwise maybe a duplicate)
- events merged because several sources list them

The exact text the AI read for each source is in `data/pages/<id>.md`, which is the
first place to look when a source gives wrong results.

How stale data is avoided:

- each successful read of a source **replaces all its events from today on**
- past events are kept as history; if a past slot has events from different runs,
  only the most recent reading is kept
- placeholder titles like "Unknown" are rejected
- the same event read twice (long pages are read in overlapping parts) is kept once
- the same event listed by several sources is shown once ("Listed by: …")

## Setup (GitHub, free hosting)

1. Create a new GitHub repository and push this folder to it (branch `main`).
2. Get an API key at <https://console.anthropic.com> and add it to the repo:
   **Settings → Secrets and variables → Actions → New repository secret**,
   name `ANTHROPIC_API_KEY`.
3. **Settings → Pages → Build and deployment → Source: GitHub Actions.**
4. **Actions → Update calendar → Run workflow.** After a few minutes the page is live at
   `https://<your-user>.github.io/<repo>/`.

After that it runs on its own twice a day. Share the page link with your friends; the
**Subscribe / .ics** button gives each person a link for the whole calendar or a
single cinema.

> A public repository makes the page and feeds visible to anyone with the link.
> That's usually fine for public cinema programmes. GitHub Pages from a private
> repository needs a paid GitHub plan.

## Running it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
export ANTHROPIC_API_KEY=sk-ant-...

python -m kinokalender                    # scrape everything, build site/
python -m kinokalender --only arsenal -v  # one source, verbose
python -m kinokalender --force            # ignore the "page unchanged" cache
python -m kinokalender --save-html html-debug   # keep the downloaded HTML for debugging
python -m http.server -d site 8000        # view at http://localhost:8000
```

## Adding a source

Each venue or programme is **one file** in the `sources/` folder. To add one, copy
`sources/_template.yaml` to a new file such as `sources/babylon.yaml`, fill it in,
and add it to the repository. On GitHub: open the `sources` folder → **Add file →
Create new file** (or **Upload files**). The file name becomes the source's id, so
use lowercase letters, digits and `-`.

A minimal source:

```yaml
name: Babylon
url: https://babylonberlin.eu/programm
address: Rosa-Luxemburg-Str. 30, 10178 Berlin
hints: >
  Screenings are grouped under date headings.
```

Optional settings, for pages that need them (all explained in `_template.yaml`):

| Setting | For pages that… |
|---|---|
| `load_more: <button text>` | only show everything after clicking a "load more" button |
| `expand: <CSS selector>` | hide details in fold-out sections (see `km28.yaml`) |
| `days_ahead: 28` | list months ahead (keeps the AI work and cost small) |
| `multi_venue: true` | list events at many venues (see `echtzeitmusik.yaml`) |
| `exclude_venues: [...]` | (multi-venue) include a venue that has its own source |
| `hints: >` | have anything odd; describe it in plain words |

If something comes out wrong (a missing year, a series name in the title, closure
notices showing up as events), describe it in `hints`. That's usually enough.

**Removing or pausing a source:** delete its file, or rename it to start with `_`
(e.g. `_babylon.yaml`). Its events disappear from the page and feeds on the next run.
A file with a mistake in it is skipped (the run log says which and why) and doesn't
stop the other sources.

Locally you can test a new source on its own: `python -m kinokalender --only babylon -v`.

## Settings

| What | Where |
|---|---|
| How often it runs | `cron` in `.github/workflows/update.yml` |
| AI model | env var `KINOKALENDER_MODEL` (default `claude-haiku-5-5`; try `claude-sonnet-5-5` if extraction is sloppy) |
| Default length when no runtime is listed | `default_duration_minutes` in `config.yaml` |
| Page title | `title` in `config.yaml` |
| How long past events stay | `keep_days` in `kinokalender/store.py` |

## Files

```
config.yaml               global settings (title, timezone)
sources/                  one file per venue/programme (+ _template.yaml)
kinokalender/config.py    reads config.yaml and sources/
kinokalender/fetch.py     headless browser, "load more" clicking
kinokalender/textify.py   HTML → compact text
kinokalender/extract.py   Claude call + date/time/link validation
kinokalender/store.py     merging with previous runs
kinokalender/ics.py       .ics feeds
site/index.html           the calendar page (FullCalendar)
data/                     saved state (events + page fingerprints), committed by the workflow
tests/                    offline tests: python -m pytest
```
