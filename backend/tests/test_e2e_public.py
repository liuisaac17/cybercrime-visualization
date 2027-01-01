"""The published copy in a real browser: a public build of the bundled database, served with PUBLIC_MODE=1.

Every page loads with no script error and no refused request (the server refuses query parameters it does not know, so a
page that sends one would show up here), and nothing asks for or offers a watchlist. Needs what test_e2e.py needs.
E2E_PUBLIC_DIR: use a folder scripts/build_public.py has already written instead of building one.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from test_e2e import BUNDLED, CRIME_TABS, PAGES, _open, _until, browser, pw  # noqa: F401
from test_public_mode import server_env, start_server, stop

ROOT = Path(__file__).resolve().parents[2]
WIN = "?start=2025-11-28&end=2026-11-27"


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    ready = os.environ.get("E2E_PUBLIC_DIR")
    if ready:
        db = Path(ready) / "cti-public.sqlite"
    else:
        if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
            pytest.skip("db/cti.sqlite not available")
        tmp = tmp_path_factory.mktemp("e2e-public")
        shutil.copy(BUNDLED, tmp / "source.sqlite")                  # a copy: not even the -shm file in db/ is touched
        p = subprocess.run([sys.executable, str(ROOT / "scripts" / "build_public.py"), "--db", str(tmp / "source.sqlite"),
                            "--out", str(tmp / "out")], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=600, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        assert p.returncode == 0, p.stdout + p.stderr
        db = tmp / "out" / "cti-public.sqlite"
    env = server_env(db, REFRESH_STATUS_PATH=str(tmp_path_factory.mktemp("status") / "none.json"))
    proc, url = start_server(env)
    try:
        yield url
    finally:
        stop(proc)


def watch(page):
    seen = {"errors": [], "refused": [], "watchlist": []}
    page.on("console", lambda m: seen["errors"].append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: seen["errors"].append(str(e)))
    page.on("response", lambda r: seen["refused"].append(f"{r.status} {r.url}") if r.status >= 400 else None)
    page.on("request", lambda r: seen["watchlist"].append(r.url) if "watchlist" in r.url and "/api/" in r.url else None)
    return seen


def check(page, seen, where):
    assert not seen["errors"] and not seen["refused"] and not seen["watchlist"], (where, seen)
    main = page.inner_text("#main")
    assert "could not load" not in main and "Nothing here." not in main, (where, main[:300])
    assert page.locator('a[href*="watchlist"]').count() == 0, where
    assert page.locator('a[href="/docs"]').count() == 0, where
    text = page.inner_text("body")
    for false in ("start.bat", "refresh.bat", "local server", "Live refresh", "Neo4j isn", "NEO4J_URI"):
        assert false not in text, (where, false)
    assert "Watchlist" not in text, where


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 375, "height": 812}], ids=["desktop", "phone"])
def test_every_public_page(site, browser, viewport):  # noqa: F811
    story = httpx.get(f"{site}/api/news/stories", params={"limit": 1}).json()["rows"][0]["id"]
    actor = httpx.get(f"{site}/api/actors/top", params={"limit": 1}).json()[0]["id"]
    targets = ([f"#/{p}{WIN}" for p in PAGES if p != "watchlist"] + [f"#/crime/{t}{WIN}" for t in CRIME_TABS if t] +
               [f"#/actors/{actor}{WIN}", f"#/news/{story}{WIN}", f"#/crime/breaches{WIN}&flagged=1&bsrc=hibp",
                f"#/timeline{WIN}&actor={actor}", f"#/compare{WIN}&a={actor}&b={actor}", f"#/overview{WIN}&sector=healthcare"])
    ctx = browser.new_context(viewport=viewport)
    page = ctx.new_page()
    seen = watch(page)
    for target in targets:
        _open(page, f"{site}/{target}")
        check(page, seen, target)
        assert page.evaluate("document.documentElement.scrollWidth") <= viewport["width"] + 1, f"{target} overflows sideways"
    assert page.get_attribute("html", "data-public") == "1" and "published copy" in page.inner_text("#fresh-text")
    ctx.close()


def test_using_the_pages_sends_nothing_the_server_refuses(site, browser):  # noqa: F811
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    seen = watch(page)
    _open(page, f"{site}/#/watchlist{WIN}")                                   # an old link: the Overview
    assert "#/overview" in page.url and page.locator("#hero .hero-num").count() == 1
    assert page.locator("#main").get_by_role("button", name="Watch ", exact=False).count() == 0
    page.locator("#main").get_by_role("switch", name="Count bulk dumps").click()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.fill("#find", "lockbit")
    page.wait_for_selector("#find-results [role=option]")
    page.click("#bell")
    assert page.locator("#notify-panel").is_visible()
    page.keyboard.press("Escape")
    for target in (f"#/news{WIN}&view=articles", f"#/news{WIN}&q=ransomware&sort=recent", f"#/graph{WIN}&node={'cve:CVE-2023-4966'}",
                   f"#/compare{WIN}&mode=windows", f"#/actors{WIN}", f"#/crime{WIN}"):
        _open(page, f"{site}/{target}")
        check(page, seen, target)
    _open(page, f"{site}/#/sources{WIN}")
    check(page, seen, "sources")
    text = page.inner_text("#main")
    assert "This is a published copy, built" in text and "Eight pages" not in text
    page.locator("#main .linklike").first.click()                              # a summary with what was read out of it
    _until(lambda: page.locator("#dlg").is_visible(), 15)
    assert not seen["errors"] and not seen["refused"], seen
    ctx.close()
