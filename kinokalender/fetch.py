"""Download source pages with a real (headless) browser.

A browser is used instead of plain HTTP because several sources only show their
full programme after clicking a "load more" button, and some build the page with
JavaScript.
"""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager

log = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36 kinokalender (private event aggregator)"
)


@contextmanager
def browser_session(timezone: str = "Europe/Berlin"):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        # CHROME_PATH lets you use an installed Chrome instead of Playwright's own.
        browser = p.chromium.launch(headless=True, executable_path=os.environ.get("CHROME_PATH") or None)
        context = browser.new_context(
            user_agent=USER_AGENT, locale="de-DE", timezone_id=timezone,
            viewport={"width": 1280, "height": 2000},
        )
        try:
            yield context
        finally:
            context.close()
            browser.close()


def _settle(page, ms: int = 1500) -> None:
    try:
        page.wait_for_load_state("networkidle", timeout=10_000)
    except Exception:
        pass
    page.wait_for_timeout(ms)


def fetch_html(context, url: str, load_more: str | None = None, max_clicks: int = 20,
               expand: str | None = None) -> str:
    page = context.new_page()
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        _settle(page)
        if expand:
            # Open folded sections (accordions) so their text is on the page.
            n = page.locator(expand).evaluate_all("els => { els.forEach(e => e.click()); return els.length; }")
            log.info("  expanded %d section(s)", n)
            _settle(page, 1000)
        if load_more:
            clicks = 0
            while clicks < max_clicks:
                button = page.locator("button, a, [role=button]", has_text=load_more)
                if button.count() == 0 or not button.first.is_visible():
                    break
                before = len(page.inner_text("body"))
                # A DOM click is not blocked by cookie banners covering the button.
                button.first.evaluate("el => el.click()")
                _settle(page)
                clicks += 1
                if len(page.inner_text("body")) <= before:
                    _settle(page, 2500)  # slow server: one more chance
                    if len(page.inner_text("body")) <= before:
                        break
            log.info("  clicked %r %d time(s)", load_more, clicks)
        return page.content()
    finally:
        page.close()
