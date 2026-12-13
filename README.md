# Kinokalender Berlin

Collects the programmes of a few Berlin cinemas and concert listings into one
calendar webpage and subscribable `.ics` feeds. Each listing page is read by Claude
(an AI model), so it doesn't matter that every site formats its programme differently.

Current sources (edit `sources.yaml` to add more): Kino Arsenal, Zeughauskino,
Kino Krokodil, fsk Kino, Lichtblick-Kino, and the echtzeitmusik concert calendar
(many venues; the next 4 weeks).

## How it works

```
sources.yaml ─► headless browser ─► page text ─► Claude ─► checks in code ─► data/events.json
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

Add a block to `sources.yaml`:

```yaml
  - id: babylon
    name: Babylon
    url: https://babylonberlin.eu/programm
    address: Rosa-Luxemburg-Str. 30, 10178 Berlin
    color: "#0f766e"
    load_more: Mehr laden          # only if the page has such a button
    hints: >                       # optional: anything odd about the page
      Screenings are grouped under date headings.
```

For a calendar that lists events at many venues (like echtzeitmusik), add
`multi_venue: true` so each event keeps its own venue and address. For pages that
list months ahead, `days_ahead: 28` keeps the AI work (and cost) small.

Then run `python -m kinokalender --only babylon -v` and check the events on the page.
If something comes out wrong (a missing year, a series name in the title, closure
notices showing up as events), explain it in `hints`. That's usually enough to fix it.

## Settings

| What | Where |
|---|---|
| How often it runs | `cron` in `.github/workflows/update.yml` |
| AI model | env var `KINOKALENDER_MODEL` (default `claude-haiku-5-5`; try `claude-sonnet-5-5` if extraction is sloppy) |
| Default length when no runtime is listed | `default_duration_minutes` in `sources.yaml` |
| Page title | add `title: ...` at the top of `sources.yaml` |
| How long past events stay | `keep_days` in `kinokalender/store.py` |

## Files

```
sources.yaml              the list of sources
kinokalender/fetch.py     headless browser, "load more" clicking
kinokalender/textify.py   HTML → compact text
kinokalender/extract.py   Claude call + date/time/link validation
kinokalender/store.py     merging with previous runs
kinokalender/ics.py       .ics feeds
site/index.html           the calendar page (FullCalendar)
data/                     saved state (events + page fingerprints), committed by the workflow
tests/                    offline tests: python -m pytest
```
