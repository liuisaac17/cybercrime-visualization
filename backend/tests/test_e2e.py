"""Browser smoke tests and the accessibility audit: every page loads in a real browser with no script errors, and
axe-core finds no WCAG violations, at desktop and phone width.

Needs the dev tools (pip install -r requirements-dev.txt; python -m playwright install chromium) and the bundled
database; skipped otherwise. A server is started on a copy of the database, so nothing here writes to db/cti.sqlite.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

pw = pytest.importorskip("playwright.sync_api")
BACKEND = Path(__file__).resolve().parents[1]
BUNDLED = BACKEND.parent / "db" / "cti.sqlite"
PAGES = ["overview", "news", "watchlist", "timeline", "graph", "actors", "crime", "sources"]
CRIME_TABS = ["", "complaints", "breaches", "phishing", "attacks", "crypto", "matches", "sources"]


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
        pytest.skip("db/cti.sqlite not available")
    tmp = tmp_path_factory.mktemp("e2e")
    db = tmp / "cti.sqlite"
    shutil.copy(BUNDLED, db)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db.as_posix()}", "NEWS_BOOTSTRAP": "0",
           "REFRESH_STATUS_PATH": str(tmp / "refresh-status.json")}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=BACKEND, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(120):
            try:
                if httpx.get(f"{url}/api/meta", timeout=2).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        else:
            pytest.fail("the dashboard server did not start")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=20)


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as e:                       # browser not installed: python -m playwright install chromium
            pytest.skip(f"Chromium not available: {e}")
        yield b
        b.close()


def _targets(base_url):
    w = "?start=2025-11-28&end=2026-11-27"
    story = httpx.get(f"{base_url}/api/news/stories", params={"limit": 1}).json()["rows"][0]["id"]
    actor = httpx.get(f"{base_url}/api/actors/top", params={"limit": 1}).json()[0]["id"]
    return ([f"#/{p}{w}" for p in PAGES] + [f"#/crime/{t}{w}" for t in CRIME_TABS if t] + [f"#/actors/{actor}{w}", f"#/news/{story}{w}"]
            + [f"#/actors/{_crime_actor(base_url)}{w}"])


def _crime_actor(base_url):
    """An actor whose profile has the crime-statistics sections (a sanction or an official-record match), else the top one."""
    for table, col in (("sanctions", "actor_id"), ("matches", "actor_id")):
        rows = httpx.get(f"{base_url}/api/crime/{table}", params={"start": "2000-01-01", "end": "2030-01-01"}).json().get("rows", [])
        for r in rows:
            if r.get(col):
                return r[col]
    return httpx.get(f"{base_url}/api/actors/top", params={"limit": 1}).json()[0]["id"]


def _open(page, url):
    # selectors and Python-side polling only: the page's Content-Security-Policy (kept on here) refuses eval, which
    # string-based wait_for_function uses
    page.goto(url)
    page.wait_for_selector('#main[aria-busy="false"] > *', timeout=30_000)
    page.wait_for_timeout(300)                     # charts draw after the data arrives


def _until(fn, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        if fn():
            return
        time.sleep(0.2)
    raise AssertionError("condition not met in time")


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 375, "height": 812}], ids=["desktop", "phone"])
def test_every_page_loads_without_errors(base_url, browser, viewport):
    ctx = browser.new_context(viewport=viewport)
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    for target in _targets(base_url):
        _open(page, f"{base_url}/{target}")
        text = page.inner_text("#main")
        assert "could not load" not in text and "Nothing here." not in text, f"{target}: {text[:200]}"
        assert page.evaluate("document.documentElement.scrollWidth") <= viewport["width"] + 1, f"{target} overflows sideways"
    assert not errors, errors
    ctx.close()


def test_time_window_and_bulk_switch_work(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview?start=2025-11-28&end=2026-11-27")
    claims = page.inner_text(".facts b")
    page.get_by_role("button", name="Leave them out").click()
    page.wait_for_selector("#bulk-note")
    _until(lambda: page.inner_text(".facts b") != claims)
    page.get_by_role("button", name="Count them again").first.click()
    _until(lambda: page.inner_text(".facts b") == claims)
    page.get_by_role("button", name="90 days").click()
    _until(lambda: "start=2026-08-" in page.url)
    page.close()


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, {"width": 375, "height": 812}], ids=["desktop", "phone"])
def test_no_accessibility_violations(base_url, browser, viewport):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    # the page's Content-Security-Policy would (rightly) refuse the injected audit script
    ctx = browser.new_context(viewport=viewport, bypass_csp=True)
    page = ctx.new_page()
    axe = axe_mod.Axe()
    found = {}
    for target in _targets(base_url):
        _open(page, f"{base_url}/{target}")
        res = axe.run(page, options={"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}})
        for v in res.response["violations"]:
            found.setdefault(f"{target}: {v['id']} ({v['impact']})", [n["target"] for n in v["nodes"]][:3])
    ctx.close()
    assert not found, found


def test_a_story_opens_what_was_extracted(base_url, browser):
    """The News story page opens the extraction viewer defined in sources.js (the scripts share one global scope);
    ESLint can't see across files, so this checks it works in the page."""
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    story = httpx.get(f"{base_url}/api/news/stories", params={"limit": 1}).json()["rows"][0]["id"]
    _open(page, f"{base_url}/#/news/{story}")
    page.get_by_role("button", name="Show what was extracted from").first.click()
    page.wait_for_selector("#dlg[open] #dlg-title", timeout=15_000)
    assert page.inner_text("#dlg-title") and not errors, errors
    page.close()


def test_crime_statistics_page_strip_and_actor_sections(base_url, browser):
    """The Crime statistics tabs draw their panels, the Overview shows the 'Beyond leak sites' strip, and an actor with
    a sanction or an official-record match shows those sections."""
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    w = "?start=2025-11-28&end=2026-11-27"
    _open(page, f"{base_url}/#/overview{w}")
    assert "Beyond leak sites" in page.inner_text("#main")
    for tab in CRIME_TABS:
        _open(page, f"{base_url}/#/crime/{tab}{w}")
        assert page.locator("nav.subnav a[aria-current='page']").count() == 1, tab
        assert page.locator("#main section.panel").count() >= 1, tab
        assert tab in ("sources",) or page.locator(".takeaway, .callout").count() >= 1, tab
    _open(page, f"{base_url}/#/actors/{_crime_actor(base_url)}?start=2000-01-01&end=2030-01-01")
    text = page.inner_text("#main")
    assert "Sanctions (US Treasury OFAC)" in text or "Official breach records that may match" in text or "Crypto hacks (DeFiLlama)" in text
    assert not errors, errors
    page.close()


NAV_LABELS = {"overview": "Overview", "news": "News & clusters", "watchlist": "Watchlist", "timeline": "Timeline", "graph": "Graph",
              "actors": "Actors", "crime": "Crime statistics", "sources": "Sources & pipeline"}


def test_sidebar_links_carry_a_decorative_icon(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    _open(page, f"{base_url}/#/overview?start=2025-11-28&end=2026-11-27")
    symbols = set(page.eval_on_selector_all("svg.sprite symbol", "els => els.map(e => e.id)"))
    for key, label in NAV_LABELS.items():
        link = page.locator(f'nav.pages a[data-page="{key}"]')
        icons = link.locator('svg.ico[aria-hidden="true"]')
        assert link.locator("svg").count() == 1 and icons.count() == 1, key
        href = icons.locator("use").get_attribute("href")
        assert href.startswith("#") and href[1:] in symbols, (key, href)
        assert page.locator("nav.pages").get_by_role("link", name=label, exact=True).count() == 1, label
        box = icons.bounding_box()
        assert round(box["width"]) == 18 and round(box["height"]) == 18, (key, box)
    page.close()


# ---------------------------------------------------------------- v8: footer, promo strip, "More to explore", bubble chart
WIN = "?start=2025-11-28&end=2026-11-27"
ALLW = "?start=2020-01-12&end=2026-11-27"
LAB_HOST = "https://techforhumanitylab.clahs.vt.edu/"


def test_site_footer(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.get_by_role("contentinfo").count() == 1
    heads = page.locator("footer.site-foot h2").all_inner_texts()
    assert heads == ["Our mission", "Dashboard", "The lab", "Our picks", "Get in touch"], heads
    assert page.locator('footer.site-foot a[href="mailto:abrantly@vt.edu"]').count() == 1
    ext = page.locator("footer.site-foot a[href^='http']")
    assert ext.count() >= 10
    for i in range(ext.count()):
        a = ext.nth(i)
        assert a.get_attribute("target") == "_blank" and "noopener" in a.get_attribute("rel"), a.get_attribute("href")
        assert a.get_attribute("aria-label").endswith("(opens in a new tab)")
    assert page.locator(f'footer.site-foot a[href="{LAB_HOST}"]').count() >= 2
    import datetime
    assert page.inner_text("#foot-year") == str(datetime.date.today().year)
    page.close()


def test_promo_strip_shows_hides_and_remembers_dismissal(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.locator("#promo").is_visible()
    assert "start=2025-11-28" in page.locator("#promo a.promo-cta").get_attribute("href")
    _open(page, f"{base_url}/#/crime/breaches{WIN}")
    page.reload()
    page.wait_for_selector("#main section.panel")
    assert not page.locator("#promo").is_visible()
    _open(page, f"{base_url}/#/overview{WIN}")
    page.get_by_role("button", name="Dismiss this announcement").click()
    assert not page.locator("#promo").is_visible()
    page.reload()
    page.wait_for_selector("#explore .xcard")
    assert not page.locator("#promo").is_visible()
    ctx.close()


def test_more_to_explore_cards(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    for here, want in (("overview", ["news", "actors", "crime"]), ("crime", ["actors", "overview", "sources"])):
        _open(page, f"{base_url}/#/{here}{WIN}")
        page.wait_for_selector("#explore .xcard")
        cards = page.locator("#explore a.xcard")
        assert cards.count() == 3
        hrefs = [cards.nth(i).get_attribute("href") for i in range(3)]
        assert hrefs == [f"#/{p}?start=2025-11-28&end=2026-11-27" for p in want], hrefs
        assert page.locator("#explore svg[aria-hidden='true']").count() == 3
    page.close()


def test_bubble_chart_source_filter_and_escape(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _open(page, f"{base_url}/#/crime/breaches{ALLW}")
    page.wait_for_selector(".bub-svg .bubble circle")
    n_hhs = page.locator(".bub-svg .bubble circle").count()
    assert n_hhs > 20 and page.locator('.bub-svg[role="img"]').count() == 1
    title = page.inner_text("section.panel .source")
    hhs_first = page.locator(".bub-svg .bubble").first.get_attribute("data-name")
    page.select_option(".bub-controls select", "hibp")
    _until(lambda: page.inner_text("section.panel .source") != title)
    first = page.locator(".bub-svg .bubble").first
    _until(lambda: page.locator(".bub-svg .bubble").count() and first.get_attribute("data-name") != hhs_first)
    page.select_option(".bub-controls select", "hhs")
    _until(lambda: page.locator(".bub-svg .bubble circle").count() == n_hhs)
    btn = page.locator(".bub-controls button.pill")
    btn.click()
    assert btn.get_attribute("aria-expanded") == "true"
    assert page.locator(".bub-pop fieldset").count() == 2
    page.keyboard.press("Escape")
    assert btn.get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement.textContent.includes('filter')")
    btn.click()
    page.locator(".bub-pop fieldset").nth(1).locator("input").first.check()
    _until(lambda: page.locator(".bub-svg .bubble circle").count() < n_hhs)
    page.get_by_role("button", name="Clear filters").click()
    _until(lambda: page.locator(".bub-svg .bubble circle").count() == n_hhs)
    page.locator(".bub-search").fill("zzzz-no-such-org")
    _until(lambda: page.locator(".bub-svg .bubble.dim").count() == n_hhs)
    assert not errors, errors
    page.close()


def test_new_surfaces_have_no_accessibility_violations(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    axe = axe_mod.Axe()
    opts = {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}}
    found = {}

    def audit(label):
        for v in axe.run(page, options=opts).response["violations"]:
            found.setdefault(f"{label}: {v['id']}", [n["target"] for n in v["nodes"]][:3])
    _open(page, f"{base_url}/#/overview{WIN}")
    audit("overview")
    _open(page, f"{base_url}/#/crime/breaches{ALLW}")
    page.wait_for_selector(".bub-svg .bubble circle")
    audit("crime/breaches")
    page.locator(".bub-controls button.pill").click()
    audit("crime/breaches, filter open")
    ctx.close()
    assert not found, found
