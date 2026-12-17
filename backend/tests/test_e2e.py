"""Browser smoke tests and the accessibility audit: every page loads in a real browser with no script errors, and
axe-core finds no WCAG violations, at desktop and phone width.

Needs the dev tools (pip install -r requirements-dev.txt; python -m playwright install chromium) and the bundled
database; skipped otherwise. A server is started on a copy of the database, so nothing here writes to db/cti.sqlite.
"""
from __future__ import annotations

import os
import re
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
BUNDLED = Path(os.environ.get("E2E_DB") or BACKEND.parent / "db" / "cti.sqlite")   # E2E_DB: test against another copy (e.g. the published one CI uses)
PAGES = ["overview", "news", "watchlist", "timeline", "graph", "actors", "crime", "sources", "compare", "glossary"]
CRIME_TABS = ["", "complaints", "breaches", "phishing", "attacks", "crypto", "exploited", "matches", "sources"]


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
    # the loading dim stays at least 500 ms once shown (workcard.js), so on a slow runner it can outlast aria-busy
    _until(lambda: not page.evaluate("() => document.body.classList.contains('loading') || !!document.querySelector('#main.stale')"), 10)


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
    num = lambda: page.get_attribute("#hero .hero-num", "data-num")
    claims = num()
    sw = page.locator("#main").get_by_role("switch", name="Count bulk dumps")      # v14: an on/off switch, on = counted
    assert sw.get_attribute("aria-checked") == "true"
    sw.click()
    page.wait_for_selector("#bulk-note")
    _until(lambda: num() != claims)
    sw = page.locator("#main").get_by_role("switch", name="Count bulk dumps")
    _until(lambda: sw.get_attribute("aria-checked") == "false")
    sw.click()
    _until(lambda: num() == claims)
    page.locator("#presets").get_by_role("button", name="90 days").click()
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
        assert round(box["width"]) == 20 and round(box["height"]) == 20, (key, box)          # v14: 20px rail icons
    page.close()


# ---------------------------------------------------------------- v8: footer, promo strip, "More to explore", bubble chart
WIN = "?start=2025-11-28&end=2026-11-27"
ALLW = "?start=2020-01-12&end=2026-11-27"
LAB_HOST = "https://techforhumanitylab.clahs.vt.edu/"


def test_site_footer(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.get_by_role("contentinfo").count() == 1
    heads = page.locator("footer.site-foot h2").all_text_contents()          # the headings are shown in capitals (CSS), the text is not
    assert heads == ["Our mission", "Dashboard", "The lab", "Our picks", "Get in touch"], heads
    assert page.locator('footer.site-foot a[href="mailto:abrantly@vt.edu"]').count() == 1
    assert page.locator('footer.site-foot a[href*="page_id=277"], footer.site-foot a[href*="page_id=269"]').count() == 0
    lab = page.locator("footer.site-foot .foot-col").nth(2).locator("a").all_inner_texts()
    assert lab == ["Lab home", "Our team", "Blog"], lab
    ext = page.locator("footer.site-foot a[href^='http']")
    assert ext.count() >= 9                         # two lab links (Research, Datasets) were removed in v11
    for i in range(ext.count()):
        a = ext.nth(i)
        assert a.get_attribute("target") == "_blank" and "noopener" in a.get_attribute("rel"), a.get_attribute("href")
        assert a.get_attribute("aria-label").endswith("(opens in a new tab)")
    assert page.locator(f'footer.site-foot a[href="{LAB_HOST}"]').count() >= 2
    import datetime
    assert page.inner_text("#foot-year") == str(datetime.date.today().year)
    page.close()


def _item(i, text, route, kind="top-story", cta="Read the coverage", lead="In the news:"):
    return {"id": f"{kind}:{i}", "kind": kind, "priority": 100 - i if isinstance(i, int) else 50, "lead": lead, "text": text, "cta": cta,
            "route": {"page": route[0], "rest": route[1], "params": route[2] if len(route) > 2 else {}}, "date": "2026-11-27"}


ALPHA = _item(1, "Alpha story, 5 outlets.", ("news", "story:alpha"))
BRAVO = _item(2, "Bravo story, 4 outlets.", ("crime", "breaches"), cta="Open Bravo")
CHARLIE = _item(3, "Charlie story, 3 outlets.", ("sources", ""), cta="Open Charlie")


def _serve(page, state):
    """Answer /api/whatsnew from `state["items"]`; the requests are recorded in state["urls"]."""
    def handler(route):
        state.setdefault("urls", []).append(route.request.url)
        route.fulfill(json={"data_version": state.get("version", "v1"), "as_of": "2026-11-27", "items": state["items"]})
    page.route("**/api/whatsnew**", handler)


def _strip(page):
    page.wait_for_selector("#promo:not(.hidden) .promo-cta", timeout=15_000)
    return page.locator("#promo")


def test_whatsnew_strip_pages_dismisses_and_remembers(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    state = {"items": [ALPHA, BRAVO, CHARLIE]}
    _serve(page, state)
    _open(page, f"{base_url}/#/overview{WIN}")
    strip = _strip(page)
    assert strip.get_attribute("role") == "region" and strip.get_attribute("aria-label") == "What's new"
    assert "Alpha story" in strip.inner_text() and strip.locator(".promo-count").inner_text() == "1 of 3"
    assert strip.locator(".promo-count").get_attribute("aria-live") == "off"
    assert "start=2025-11-28" in strip.locator("a.promo-cta").get_attribute("href")        # keeps the window
    assert strip.locator("a.promo-cta").get_attribute("href").startswith("#/news/story:alpha")
    for name in ("Previous news item", "Next news item", "Dismiss this item"):
        box = strip.get_by_role("button", name=name).bounding_box()
        assert round(box["width"]) >= 32 and round(box["height"]) >= 32, name
    strip.get_by_role("button", name="Next news item").click()
    assert "Bravo story" in strip.inner_text() and strip.locator(".promo-count").inner_text() == "2 of 3"
    strip.get_by_role("button", name="Dismiss this item").click()
    page.get_by_role("button", name="Acknowledge").click()
    assert "Charlie story" in strip.inner_text() and strip.locator(".promo-count").inner_text() == "2 of 2"
    assert page.evaluate("document.activeElement.className") == "promo-cta"                # focus moved to the next item
    page.reload()
    _open(page, f"{base_url}/#/overview{WIN}")
    strip = _strip(page)
    assert "Alpha story" in strip.inner_text() and strip.locator(".promo-count").inner_text() == "1 of 2"
    strip.get_by_role("button", name="Next news item").click()
    assert "Charlie story" in strip.inner_text() and "Bravo" not in strip.inner_text()
    stored = page.evaluate("localStorage.getItem('whatsnew-dismissed')")
    assert stored == '["%s"]' % BRAVO["id"], stored
    ctx.close()


def test_whatsnew_dismissing_the_last_item_hides_the_strip_and_keeps_focus_on_the_page(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    _serve(page, {"items": [ALPHA]})
    _open(page, f"{base_url}/#/overview{WIN}")
    strip = _strip(page)
    assert strip.locator(".promo-pager").is_hidden()                      # one item: no pager
    strip.get_by_role("button", name="Dismiss this item").click()
    page.get_by_role("button", name="Acknowledge").click()
    assert not page.locator("#promo").is_visible()
    assert page.evaluate("document.activeElement.id") == "main"
    ctx.close()


def test_whatsnew_old_dismissal_key_still_counts(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    ctx.add_init_script("localStorage.setItem('promo-dismissed', 'bubbles-2026-12')")
    page = ctx.new_page()
    feature = _item("bubbles-2026-12", "Breaches, year by year.", ("crime", "breaches"), kind="feature", cta="Find out more", lead="New!")
    _serve(page, {"items": [feature]})
    _open(page, f"{base_url}/#/overview{WIN}")
    page.wait_for_timeout(800)
    assert not page.locator("#promo").is_visible()
    ctx.close()


def test_whatsnew_strip_hides_on_the_shown_items_page(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    _serve(page, {"items": [BRAVO, CHARLIE]})
    _open(page, f"{base_url}/#/overview{WIN}")
    _strip(page)
    page.evaluate("location.hash = '#/crime/breaches%s'" % WIN)
    page.wait_for_selector("#promo.hidden", state="attached", timeout=15_000)
    assert not page.locator("#promo").is_visible()
    page.evaluate("location.hash = '#/overview%s'" % WIN)
    _strip(page)
    ctx.close()


def test_whatsnew_live_change_morphs_announces_and_only_on_new_data(base_url, browser):
    for motion in ("no-preference", "reduce"):
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, reduced_motion=motion)
        page = ctx.new_page()
        state = {"items": [ALPHA]}
        _serve(page, state)
        _open(page, f"{base_url}/#/overview{WIN}")
        strip = _strip(page)
        n = len(state["urls"])
        assert n == 1                                                      # one fetch at boot, nothing polls
        assert "What's new" not in page.inner_text("#live")                # the first load is not announced
        fresh = _item(9, "Fresh story, 12 outlets.", ("actors", ""), cta="Open the actors", lead="Rising:")
        state["items"] = [fresh, ALPHA]
        state["version"] = "v2"
        page.evaluate("App.Promo.refresh({live: true})")
        _until(lambda: "Fresh story" in strip.inner_text() and strip.locator(".promo-count").inner_text() == "1 of 2", timeout=10)
        assert len(state["urls"]) == n + 1
        _until(lambda: "What's new: Rising: Fresh story" in page.inner_text("#live"), timeout=10)
        assert strip.locator("a.promo-cta").inner_text() == "Open the actors"
        page.evaluate("document.getElementById('live').textContent = ''")
        page.evaluate("App.Promo.refresh({live: true})")                  # the same answer again: nothing to announce
        page.wait_for_timeout(500)
        assert page.inner_text("#live") == ""
        ctx.close()


def test_whatsnew_refetches_when_new_data_is_applied_not_before(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    page.clock.install()
    state = {"items": [ALPHA]}
    _serve(page, state)

    def meta(route):                                   # the real metadata, but "newer data" once state["newer"] is set
        j = route.fetch().json()
        if state.get("newer"):
            j["data_version"] += "|newer"
            j["claims"] += 5
        route.fulfill(json=j)
    page.route("**/api/meta", meta)
    _open(page, f"{base_url}/#/overview{WIN}")
    strip = _strip(page)
    assert len(state["urls"]) == 1
    state["newer"] = True
    state["items"] = [_item(7, "Newer story, 8 outlets.", ("actors", ""), cta="Open the actors"), ALPHA]
    page.clock.fast_forward(61_000)                    # the dashboard's own 60-second look at /api/meta
    page.wait_for_selector("#notice:not(.hidden)", timeout=15_000)
    page.wait_for_timeout(400)
    assert len(state["urls"]) == 1 and "Alpha story" in strip.inner_text()          # notice shown, nothing applied yet
    page.click("#notice-apply")
    _until(lambda: "Newer story" in strip.inner_text(), timeout=10)
    assert len(state["urls"]) == 2
    ctx.close()


def test_whatsnew_on_the_real_database(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    r = httpx.get(f"{base_url}/api/whatsnew", timeout=60)
    assert r.status_code == 200
    api = r.json()
    assert set(api) == {"data_version", "as_of", "items"}
    since = httpx.get(f"{base_url}/api/whatsnew", params={"since": "2026-11-20T00:00:00Z"}, timeout=60).json()
    assert since["items"][0]["kind"] == "claims-since-visit", since["items"]
    items = since["items"]
    assert items and all(i["kind"] in {"claims-since-visit", "top-story", "surge", "big-breach", "feature"} for i in items)
    _open(page, f"{base_url}/#/overview{WIN}")
    if api["items"]:
        strip = _strip(page)
        assert api["items"][0]["lead"] in strip.inner_text()
    ok_pages = set(PAGES)
    for i in items:                                                        # every call to action is a real in-app route
        rt = i["route"]
        assert rt["page"] in ok_pages, i
        href = f"#/{rt['page']}{'/' + rt['rest'] if rt['rest'] else ''}?" + "&".join(f"{k}={v}" for k, v in {**{"start": "2025-11-28", "end": "2026-11-27"}, **rt["params"]}.items())
        _open(page, f"{base_url}/{href}")
        text = page.inner_text("#main")
        assert "could not load" not in text and "Nothing here." not in text, (href, text[:200])
    page.wait_for_timeout(300)
    assert not errors, errors
    ctx.close()


def test_whatsnew_strip_fits_a_320px_screen(base_url, browser):
    ctx = browser.new_context(viewport={"width": 320, "height": 700})
    page = ctx.new_page()
    long = _item(1, "A very long story title that keeps going and going, well past what fits on one line of a small phone, " * 2, ("news", "story:alpha"))
    _serve(page, {"items": [long, BRAVO, CHARLIE]})
    _open(page, f"{base_url}/#/overview{WIN}")
    strip = _strip(page)
    assert page.evaluate("document.documentElement.scrollWidth") <= 321
    t, pg = strip.locator(".promo-main").bounding_box(), strip.locator(".promo-pager").bounding_box()
    assert pg["y"] >= t["y"] + t["height"] - 1                            # the pager is on its own line, under the text
    assert pg["x"] >= 0 and pg["x"] + pg["width"] <= 320
    ctx.close()


def test_more_to_explore_cards(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    for here, want in (("overview", ["news", "actors", "crime"]), ("crime", ["actors", "overview", "sources"])):
        _open(page, f"{base_url}/#/{here}{WIN}")
        page.wait_for_selector("#explore .xcard")
        cards = page.locator("#explore a.xcard")                # v15: three separate rounded cards again (the user's choice)
        assert cards.count() == 3
        assert page.locator("#explore .xrow, #explore .xlist").count() == 0
        hrefs = [cards.nth(i).get_attribute("href") for i in range(3)]
        assert hrefs == [f"#/{p}?start=2025-11-28&end=2026-11-27" for p in want], hrefs
        assert page.locator("#explore .xthumb svg[aria-hidden='true']").count() == 3           # one thumbnail per card (v17 adds effect glyphs)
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
    btn = page.locator(".bub-controls button.filter-btn")
    btn.click()
    assert btn.get_attribute("aria-expanded") == "true"
    assert page.locator(".bub-pop fieldset").count() == 2
    page.keyboard.press("Escape")
    assert btn.get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement.textContent.includes('Filter')")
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
        # the loading dim stays at least 500 ms once shown (workcard.js), so on a slow runner it can outlast aria-busy: wait it out
        _until(lambda: not page.evaluate("document.body.classList.contains('loading') || !!document.querySelector('#main.stale')"), 10)
        for v in axe.run(page, options=opts).response["violations"]:
            found.setdefault(f"{label}: {v['id']}", [n["target"] for n in v["nodes"]][:3])
    _serve(page, {"items": [ALPHA, BRAVO, CHARLIE]})
    _open(page, f"{base_url}/#/overview{WIN}")
    _strip(page)
    assert page.locator("#promo .promo-pager").is_visible()                 # the "What's new" strip with its pager
    audit("overview, what's new strip with pager")
    _open(page, f"{base_url}/#/crime/breaches{ALLW}")
    page.wait_for_selector(".bub-svg .bubble circle")
    audit("crime/breaches")
    page.locator(".bub-controls button.filter-btn").click()
    audit("crime/breaches, filter open")
    ctx.close()
    assert not found, found


# ---------------------------------------------------------------- v9: motion and UX principles (docs/motion-ux.md)
def _focused_id(page):
    return page.evaluate("document.activeElement && document.activeElement.id")


def test_search_shortcuts_escape_and_recent(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.locator(".find-key").count() == 0                # v15: no visible "/" hint; the shortcut itself stays
    assert page.get_attribute("#find", "aria-keyshortcuts") == "/"
    page.focus('nav.pages a[data-page="news"]')
    page.keyboard.press("/")
    assert _focused_id(page) == "find"
    assert page.input_value("#find") == ""                      # the "/" itself was not typed
    page.keyboard.press("Escape")
    assert page.evaluate("document.activeElement.getAttribute('data-page')") == "news"      # focus is back where it was
    page.keyboard.press("Control+k")
    assert _focused_id(page) == "find"
    page.keyboard.press("Escape")
    assert _focused_id(page) != "find"
    # typing "/" inside a field types it; the shortcut is ignored there
    page.focus("#d-start")
    page.keyboard.press("/")
    assert _focused_id(page) == "d-start"
    # nothing to recall yet: a few things to try, built from the data
    page.focus("#find")
    page.wait_for_selector("#find-results .try button")
    assert page.locator("#find-results .grp").first.inner_text() == "Try"
    assert page.locator("#find-results .try button").count() >= 2
    # run one search, leave, come back: it is listed under Recent
    page.fill("#find", "lockbit")
    page.wait_for_selector('#find-results [role="option"]:not(.sug)')
    page.press("#find", "Enter")                 # v21: Enter opens the first result (the LockBit profile)
    page.wait_for_selector('#main[aria-busy="false"] h1')
    _open(page, f"{base_url}/#/overview?start=2025-11-28&end=2026-11-27")   # back where the audit started (the strip sits above the presets)
    page.focus("#find")
    page.fill("#find", "")
    page.wait_for_selector("#find-results .grp")
    assert page.locator("#find-results .grp").first.inner_text() == "Recent"
    assert "lockbit" in page.locator("#find-results [role='option']").first.inner_text().lower()
    assert page.get_by_role("option", name="Clear recent searches").count() == 1
    stored = page.evaluate("JSON.parse(localStorage.getItem('search-recent')).length")
    assert 1 <= stored <= 6
    page.get_by_role("option", name="Clear recent searches").click()
    assert page.evaluate("JSON.parse(localStorage.getItem('search-recent')).length") == 0
    ctx.close()


@pytest.mark.parametrize("typed, said", [("hxxp://example[.]com", "Searching for http://example.com"),
                                         ("user[at]acme[.]com", "Searching for user@acme.com"),
                                         ("cve 2024 3400", "Searching for CVE-2024-3400")])
def test_search_says_what_it_searched_for(base_url, browser, typed, said):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/overview{WIN}")
    page.fill("#find", typed)
    page.wait_for_selector("#find-results .grp.norm")
    assert page.inner_text("#find-results .grp").strip() == said
    page.fill("#find", "lockbit")
    _until(lambda: page.locator("#find-results .grp.norm").count() == 0)   # nothing was changed, so nothing is claimed
    assert page.locator('#find-results [role="option"]').count() > 0
    page.fill("#find", "look at example.com")                           # a bare "at" is the analyst's own word: never rewritten
    page.wait_for_selector('#find-results .grp:has-text("Nothing matches"), #find-results [role="option"]')
    assert page.locator("#find-results .grp.norm").count() == 0
    page.close()


def test_work_card_only_for_slow_pages(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    page.add_init_script("""window.__work = 0;
      new MutationObserver(() => { const w = document.getElementById('work'); if (w && !w.classList.contains('hidden')) window.__work++; })
        .observe(document, { subtree: true, attributes: true, childList: true });""")
    _open(page, f"{base_url}/#/watchlist{WIN}")
    _open(page, f"{base_url}/#/sources{WIN}")
    page.evaluate("window.__work = 0")
    _open(page, f"{base_url}/#/watchlist{WIN}")                            # warm and quick: no card, no matter what
    assert page.evaluate("window.__work") == 0
    # a slow server: the card appears after a second, says what is really happening, and goes when the page is drawn
    page.route("**/api/crime/**", lambda route: (page.wait_for_timeout(1300), route.continue_()))   # a pause that does not block the browser
    page.goto(f"{base_url}/#/crime/complaints{WIN}")
    page.wait_for_selector("#work:not(.hidden) .work-card", timeout=15_000)
    text = page.inner_text("#work")
    assert "Loading Crime statistics" in text and "Asking the local server" in text and "Drawing the charts" in text
    import re
    assert re.search(r"Answers received: \d+ of \d+", text), text
    assert re.search(r"Charging \d+%", text), text                                  # v16: the power-core readout (the honest share)
    assert page.locator("#work svg.reactor").count() >= 1
    assert page.get_attribute("#work", "role") == "status"
    assert page.evaluate("getComputedStyle(document.getElementById('main')).visibility") == "hidden"     # the old page is gone, not behind the card
    assert page.locator("#work .skel").count() >= 1
    page.wait_for_selector("#work.hidden", state="attached", timeout=30_000)
    assert page.evaluate("getComputedStyle(document.getElementById('main')).visibility") == "visible"
    page.wait_for_selector('#main[aria-busy="false"] .panel')
    ctx.close()


def test_sticky_context_bar(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/overview{WIN}")
    assert not page.locator("#ctxbar.show").count()
    page.evaluate("window.scrollTo(0, document.querySelector('section.window').getBoundingClientRect().bottom + scrollY + 300)")   # just past the time window (v16: the hero is taller)
    page.wait_for_selector("#ctxbar.show")
    assert page.is_visible("#ctxbar")
    assert page.inner_text("#ctx-page") == "Overview"
    assert "28 Nov 2025" in page.inner_text("#ctx-win") and "365 days" in page.inner_text("#ctx-win")
    assert page.inner_text("#ctx-sec").strip(), page.inner_text("#ctxbar")
    assert not re.search(r"Section \d+ of \d+", page.inner_text("#ctxbar")), page.inner_text("#ctxbar")
    assert "\u00b7" not in page.inner_text("#ctxbar")
    assert page.evaluate("document.documentElement.style.scrollPaddingTop") == "62px"    # v14: the floating glass capsule, 10px down
    assert float(page.evaluate("getComputedStyle(document.getElementById('ctx-fill')).width.replace('px','')")) > 0
    page.click("#ctx-change")
    assert _focused_id(page) == "d-start"
    _until(lambda: not page.locator("#ctxbar.show").count())
    assert page.evaluate("document.documentElement.style.scrollPaddingTop") == ""
    page.close()


def test_narrow_screens_snap_horizontal_rows(base_url, browser):
    ctx = browser.new_context(viewport={"width": 375, "height": 812})
    page = ctx.new_page()
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/overview{WIN}")
    page.wait_for_selector("#explore .xcard")
    snap = lambda sel: page.eval_on_selector(sel, "e => getComputedStyle(e).scrollSnapType")
    assert "x" in snap("nav.pages")
    assert "x" in snap("#presets")
    # the explore cards stack on a phone: each the full width, one under the other, the thumbnail on top; no carousel
    w = page.eval_on_selector(".xgrid > li", "e => [e.getBoundingClientRect().width, e.parentElement.clientWidth]")
    assert w[0] >= w[1] - 1, w
    assert page.eval_on_selector(".xgrid", "e => e.scrollWidth <= e.clientWidth")
    stacked = page.eval_on_selector(".xgrid", "e => { const [a, b] = e.querySelectorAll(':scope > li'); return b.getBoundingClientRect().top >= a.getBoundingClientRect().bottom; }")
    on_top = page.eval_on_selector(".xcard", "e => e.querySelector('.xthumb').getBoundingClientRect().bottom <= e.querySelector('.xbody').getBoundingClientRect().top + 1")
    assert stacked and on_top
    _open(page, f"{base_url}/#/crime/crypto{WIN}")
    assert "x" in snap(".subnav")
    # the active sub-tab was scrolled into view (the row only, not the page)
    box = page.eval_on_selector('.subnav a[aria-current="page"]', "e => { const r = e.getBoundingClientRect(); return [r.left, r.right]; }")
    assert box[0] >= 0 and box[1] <= 376, box
    ctx.close()


def test_bubble_filter_shows_counts_and_disables_empty_options(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/crime/breaches{ALLW}")
    page.wait_for_selector(".bub-svg .bubble circle")
    page.locator(".bub-controls button.filter-btn").click()
    assert page.get_by_role("button", name="Clear filters").is_disabled()
    labels = page.locator(".bub-pop label").all_inner_texts()
    assert labels and all(re.search(r"\(\d+\)$", t.strip()) for t in labels), labels
    sectors = page.locator(".bub-pop fieldset").nth(0).locator("input")
    found = False
    for i in range(sectors.count()):
        sectors.nth(i).check()
        off = page.locator(".bub-pop fieldset").nth(1).locator("input:disabled")
        if off.count():
            found = True
            lab = off.first.locator("xpath=ancestor::label")
            assert lab.inner_text().strip().endswith("(0)") and "off" in lab.get_attribute("class")
            break
        sectors.nth(i).uncheck()
    assert found, "no sector excludes any method: nothing to disable"
    assert page.get_by_role("button", name="Clear filters").is_enabled()
    assert page.locator(".bub-svg .bubble circle").count() > 0            # the chart can never be emptied by a filter
    page.close()


def test_watchlist_add_refuses_a_term_already_watched(base_url, browser):
    t = httpx.post(f"{base_url}/api/watchlist", json={"term": "Acme Poka Yoke", "kind": "name"}).json()
    try:
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        _open(page, f"{base_url}/#/watchlist{WIN}")
        assert page.is_disabled('form[aria-label="Add to the watchlist"] button[type=submit]')
        page.fill("#wl-term", "a")
        assert page.inner_text("#wl-hint") == "Type at least two characters."
        page.fill("#wl-term", "  acme   POKA yoke ")
        _until(lambda: "Already on your watchlist" in page.inner_text("#wl-hint"))
        assert page.is_disabled('form[aria-label="Add to the watchlist"] button[type=submit]')
        assert "wl-hint" in page.get_attribute("#wl-term", "aria-describedby")
        page.fill("#wl-term", "Another Org")
        _until(lambda: page.is_enabled('form[aria-label="Add to the watchlist"] button[type=submit]'))
        page.select_option("#wl-kind", "domain")
        page.fill("#wl-term", "hxxps://Example[.]org/page")
        _until(lambda: "Will be watched as example.org" in page.inner_text("#wl-hint"))
        page.close()
    finally:
        httpx.request("DELETE", f"{base_url}/api/watchlist/{t['id']}")


def test_reduced_motion_means_no_animation_at_all(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/overview{WIN}")
    page.locator("#presets").get_by_role("button", name="90 days").click()
    _until(lambda: "start=2026-08-" in page.url)
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_timeout(500)
    assert page.evaluate("document.getAnimations().length") == 0
    assert page.evaluate("document.querySelector('#main').classList.contains('enter')") is False
    ctx.close()


def test_window_change_morphs_the_same_elements(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.locator("[data-key^='kpi-claims'][data-num]").count() == 1
    assert page.locator(".hbar [data-key]").count() > 10
    before = page.get_attribute("[data-key='kpi-claims']", "data-num")
    page.locator("#presets").get_by_role("button", name="90 days").click()
    _until(lambda: "start=2026-08-" in page.url)
    page.wait_for_selector('#main[aria-busy="false"] > *')
    _until(lambda: page.get_attribute("[data-key='kpi-claims']", "data-num") != before, 10)   # the re-render starts a beat after the URL changes
    page.wait_for_selector('#main[aria-busy="false"] > *')
    # the hero's count lands on the new figure (480ms; polled, so a slow machine does not fail it)
    _until(lambda: page.inner_text("[data-key='kpi-claims']").replace(",", "") == page.get_attribute("[data-key='kpi-claims']", "data-num"), 5)
    page.close()


def test_pages_swap_without_an_entrance_animation(base_url, browser):
    # v13: motion is kept for the Overview hero; other pages appear drawn, with no fade, slide or scroll reveal
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/news{WIN}")
    for target in ("crime", "crime/breaches", "news", "actors"):
        page.goto(f"{base_url}/#/{target}{WIN}")
        page.wait_for_selector('#main[aria-busy="false"] > *', timeout=30_000)
        page.wait_for_timeout(100)
        assert page.get_attribute("#main", "data-dir") is None, target
        assert page.evaluate("document.querySelector('#main').classList.contains('enter')") is False, target
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(150)
        assert page.evaluate("document.getAnimations().filter(a => a.effect && a.effect.target && a.effect.target.closest && a.effect.target.closest('#main')).length") == 0, target
    page.close()


def test_dates_in_the_address_are_read_liberally(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    page.goto(f"{base_url}/#/overview?start=2025-1-5&end=2025/12/9")
    page.wait_for_selector('#main[aria-busy="false"] > *', timeout=30_000)
    _until(lambda: "start=2025-01-05" in page.url and "end=2025-12-09" in page.url)
    assert page.input_value("#d-start") == "2025-01-05"
    page.close()


def test_motion_surfaces_have_no_accessibility_violations(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    axe = axe_mod.Axe()
    opts = {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}}
    found = {}

    def audit(label):
        # the loading dim stays at least 500 ms once shown (workcard.js), so on a slow runner it can outlast aria-busy: wait it out
        _until(lambda: not page.evaluate("document.body.classList.contains('loading') || !!document.querySelector('#main.stale')"), 10)
        for v in axe.run(page, options=opts).response["violations"]:
            found.setdefault(f"{label}: {v['id']}", [n["target"] for n in v["nodes"]][:3])
    _open(page, f"{base_url}/#/overview{WIN}")
    page.evaluate("window.scrollTo(0, document.querySelector('section.window').getBoundingClientRect().bottom + scrollY + 300)")   # just past the time window (v16: the hero is taller)
    page.wait_for_selector("#ctxbar.show")
    page.wait_for_timeout(400)
    audit("overview, context bar showing")
    page.evaluate("window.scrollTo(0, 0)")
    page.fill("#find", "")
    page.focus("#find")
    page.wait_for_selector("#find-results .grp")
    audit("search, empty list")
    page.fill("#find", "lockbit")
    page.wait_for_selector('#find-results [role="option"]:not(.sug)')
    page.press("#find", "Enter")                 # v21: Enter opens the first result (the LockBit profile)
    page.wait_for_selector('#main[aria-busy="false"] h1')
    _open(page, f"{base_url}/#/overview?start=2025-11-28&end=2026-11-27")   # back where the audit started (the strip sits above the presets)
    page.focus("#find")
    page.fill("#find", "")
    page.wait_for_selector("#find-results .grp")
    assert page.locator("#find-results .grp").first.inner_text() == "Recent"
    audit("search, Recent list open")
    page.fill("#find", "cve 2024 3400")
    page.wait_for_selector("#find-results .grp.norm")
    audit("search, normalised")
    ctx.close()
    assert not found, found


def test_an_empty_window_offers_the_datasets_last_twelve_months(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/crime/complaints{WIN}")
    btn = page.get_by_role("button", name=re.compile(r"Show its last 12 months \(to ")).first
    assert btn.count() == 1
    btn.click()
    _until(lambda: "start=2024-" in page.url and "end=2025-" in page.url)
    q = dict(p.split("=") for p in page.url.split("?")[1].split("&"))
    import datetime
    d0, d1 = (datetime.date.fromisoformat(q[k]) for k in ("start", "end"))
    assert (d1 - d0).days in (364, 365), q                     # the last year of that dataset, ending where it ends
    page.close()


def test_work_card_is_a_one_line_strip_for_the_same_page(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.route("**/api/overview**", lambda route: (page.wait_for_timeout(2600), route.continue_()))   # the strip stays up ~1.6 s
    page.locator("#presets").get_by_role("button", name="90 days").click()
    page.wait_for_selector("#work .work-card.strip")
    # measure at once, in one step: a slow CI machine can spend the strip's whole life on the checks below
    box, first = page.evaluate("""(() => { const c = document.querySelector('#work .work-card').getBoundingClientRect();
        const r = document.querySelector('#main > *').getBoundingClientRect(); return [{y: c.top, height: c.height}, r.top]; })()""")
    text = page.inner_text("#work")
    assert re.search(r"Loading Overview\. Answers received: \d+ of \d+", text), text
    assert page.locator("#work .skel").count() == 0
    assert page.evaluate("getComputedStyle(document.getElementById('main')).visibility") == "visible"      # dimmed, not hidden
    assert box["y"] + box["height"] <= first + 0.5, (box, first)                                           # it covers nothing
    page.wait_for_selector("#work.hidden", state="attached")
    ctx.close()


# ---------------------------------------------------------------- v11: the filter popover on Claims, News and Actors; footer; thumbnails
def _count_in(text):
    m = re.search(r"\(([\d,]+)\)\s*$", text.strip())
    return int(m.group(1).replace(",", "")) if m else None


def test_claims_filter_applies_at_once_and_survives_reload(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    _open(page, f"{base_url}/#/overview{WIN}")
    pill = page.locator(".bub-controls button.filter-btn")
    page.locator(".bub-controls").evaluate("e => e.closest('.panel').scrollIntoView({block: 'start'})")     # the Claims panel at the top
    page.wait_for_timeout(300)
    pill.click()
    assert pill.get_attribute("aria-expanded") == "true"
    assert page.locator(".bub-pop fieldset").count() == 4
    assert page.get_by_role("button", name="Clear filters").first.is_visible()
    box = page.get_by_role("button", name="Clear filters").first.bounding_box()
    assert box and box["y"] + box["height"] <= 900, box                      # in view in a 1280x900 window, not far below the fold
    assert page.locator(".bub-pop legend").all_inner_texts() == ["Group", "Country", "Sector", "Seen by"]
    group = page.locator(".bub-pop fieldset").nth(0)
    first = group.locator("label").first
    name = re.sub(r"\s*\([\d,]+\)\s*$", "", first.inner_text().strip())
    group.locator("input[type=checkbox]").first.check()
    _until(lambda: "group=" in page.url, 10)
    _until(lambda: pill.inner_text().strip() == "Filters (1)", 10)
    _until(lambda: page.locator("#main .scroll tbody tr").count() > 0, 10)

    def rows_all_match():
        cells = page.locator("#main .scroll tbody tr td:nth-child(3)").all_inner_texts()
        return bool(cells) and all(c.strip() == name for c in cells)
    _until(rows_all_match, 10)
    assert "Showing" in page.locator(".claims-status").inner_text() and name in page.locator(".claims-status").inner_text()
    # an option the ticks leave nothing for is disabled, not hidden
    assert page.locator(".bub-pop input:disabled").count() >= 1
    page.keyboard.press("Escape")
    assert pill.get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement.textContent.includes('Filter')")
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_selector(".bub-controls button.filter-btn")
    _until(lambda: page.locator(".bub-controls button.filter-btn").inner_text().strip() == "Filters (1)", 10)
    page.locator(".bub-controls button.filter-btn").click()
    assert page.locator(".bub-pop fieldset").nth(0).locator("input[type=checkbox]:checked").count() == 1
    # an old link that sets one country shows up as a ticked box
    _open(page, f"{base_url}/#/overview?start=2025-11-28&end=2026-11-27&country=DE")
    page.wait_for_selector(".bub-controls button.filter-btn")
    page.locator(".bub-controls button.filter-btn").click()
    assert page.locator('.bub-pop input[name$="-country"][value="DE"]').is_checked()
    assert not errors, errors
    page.close()


def test_news_filter_feeds_forward_then_applies(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/news{WIN}")
    pill = page.locator(".filters button.filter-btn")
    pill.click()
    assert page.locator(".bub-pop fieldset").count() == 3
    assert page.locator(".bub-pop legend").all_inner_texts() == ["Source", "Category", "Group"]
    show = page.locator(".bub-pop .bub-actions .btn")
    start = show.inner_text()
    cat = page.locator(".bub-pop fieldset").nth(1).locator("label").last
    cat.locator("input[type=checkbox]").check()
    _until(lambda: show.inner_text() != start, 10)
    n = int(re.search(r"Show ([\d,]+) stor", show.inner_text()).group(1).replace(",", ""))
    # long lists hide their unticked zero-count options: nothing visible in the group facet reads (0)
    visible = page.locator(".bub-pop fieldset").nth(2).locator("label:visible").all_inner_texts()
    assert visible and not [t for t in visible if re.search(r"\(0\)\s*$", t)], visible
    assert page.locator(".bub-pop fieldset").nth(2).locator("input.bub-find, .bub-find").count() == 1
    assert "category=" not in page.url                                      # ticking does not apply: the popover stays open
    assert pill.get_attribute("aria-expanded") == "true"
    show.click()
    _until(lambda: "category=" in page.url, 10)
    page.wait_for_selector('#main[aria-busy="false"] > *')
    def listed():
        m = re.match(r"^([\d,]+) stor", page.locator("#main .tablebar .muted").first.inner_text() or "")
        return int(m.group(1).replace(",", "")) if m else None
    _until(lambda: listed() == n, 15)                       # the page re-renders with the ticks applied: the list's count is N
    assert listed() == n and "Show" not in (page.locator(".filters .filter-btn").inner_text() or "")
    page.close()


def test_actors_filter_by_kind_in_the_browser(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/actors{WIN}&all=1")              # v21: the list defaults to actors with claims in the window
    page.wait_for_selector("#main .scroll tbody tr")
    before = page.locator(".claims-status").inner_text()
    assert re.match(r"Showing [\d,]+ of [\d,]+ actors", before), before
    page.locator(".bub-controls button.filter-btn").click()
    assert page.locator(".bub-pop legend").all_inner_texts() == ["Kind", "Activity", "Evidence"]
    page.locator('.bub-pop input[value="threat-group"]').check()
    _until(lambda: page.locator(".claims-status").inner_text() != before, 10)
    rows = page.locator("#main .scroll tbody tr")
    assert rows.count() > 0 and page.locator("#main .scroll tbody tr .kind.group").count() == rows.count()
    shown = int(re.match(r"Showing ([\d,]+) of", page.locator(".claims-status").inner_text()).group(1).replace(",", ""))
    assert shown == rows.count()
    assert "kind=threat-group" in page.url
    page.close()


def test_footer_is_virginia_tech_maroon_and_passes_axe(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, bypass_csp=True)
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    page.locator("footer.site-foot").scroll_into_view_if_needed()
    assert page.evaluate("getComputedStyle(document.querySelector('footer.site-foot')).backgroundColor") == "rgb(134, 31, 65)"
    assert page.evaluate("getComputedStyle(document.querySelector('footer.site-foot')).borderTopColor") == "rgb(229, 117, 31)"
    assert page.locator('footer.site-foot a[href*="page_id=277"], footer.site-foot a[href*="page_id=269"]').count() == 0
    res = axe_mod.Axe().run(page, context="footer.site-foot", options={"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}})
    assert not res.response["violations"], [(v["id"], [n["target"] for n in v["nodes"]][:3]) for v in res.response["violations"]]
    ctx.close()


def test_every_explore_thumbnail_shows_its_page_icon_and_no_text(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    page.set_default_timeout(15_000)
    seen = set()
    for here in ("overview", "news", "crime", "actors", "sources"):       # v20: Actors and Sources lead to Compare and Glossary
        _open(page, f"{base_url}/#/{here}{WIN}")
        page.wait_for_selector("#explore .xcard")
        cards = page.locator("#explore a.xcard")
        assert cards.count() == 3
        for i in range(3):
            card = cards.nth(i)
            pg = card.get_attribute("data-page")
            seen.add(pg)
            svg = card.locator(".xthumb svg[aria-hidden='true']")
            assert svg.count() == 1 and svg.get_attribute("viewBox") == "0 0 360 120" and svg.get_attribute("preserveAspectRatio") == "xMidYMid meet"
            assert f"#i-{pg}" in svg.locator("use").evaluate_all("els => els.map(e => e.getAttribute('href'))")
            assert svg.locator("text").count() == 0
    assert seen == set(PAGES), seen
    page.close()


def test_filter_popovers_have_no_accessibility_violations(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    axe = axe_mod.Axe()
    opts = {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}}
    found = {}

    def audit(label):
        # the loading dim stays at least 500 ms once shown (workcard.js), so on a slow runner it can outlast aria-busy: wait it out
        _until(lambda: not page.evaluate("document.body.classList.contains('loading') || !!document.querySelector('#main.stale')"), 10)
        for v in axe.run(page, options=opts).response["violations"]:
            found.setdefault(f"{label}: {v['id']}", [n["target"] for n in v["nodes"]][:3])
    _open(page, f"{base_url}/#/overview{WIN}")
    page.locator(".bub-controls button.filter-btn").scroll_into_view_if_needed()
    page.locator(".bub-controls button.filter-btn").click()
    audit("overview, claims filter open")
    _open(page, f"{base_url}/#/news{WIN}")
    page.locator(".filters button.filter-btn").click()
    audit("news, filter open")
    _open(page, f"{base_url}/#/actors{WIN}")
    page.locator(".bub-controls button.filter-btn").click()
    audit("actors, filter open")
    ctx.close()
    assert not found, found

# ---------------------------------------------------------------- v12 "unslop": no eyebrows, loud primary buttons, orange pill, owl, demos
ORANGE = "rgb(229, 117, 31)"          # the footer's VT orange rule
CRIMSON = "rgb(220, 38, 38)"           # v14: --cta, Crimson Rose #DC2626
ROSE_100 = "rgb(254, 226, 226)"
AXE_TAGS = {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]}}


def test_no_eyebrows_or_uppercase(base_url, browser):
    actor = httpx.get(f"{base_url}/api/actors/top", params={"limit": 1}).json()[0]["id"]
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    js = """() => [...document.querySelectorAll('main *, .window *, footer *')].filter(el =>
        el.offsetParent !== null && [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())
        && getComputedStyle(el).textTransform === 'uppercase').map(el => el.tagName + '.' + el.className + ': ' + el.textContent.trim().slice(0, 40))"""
    for target in ("overview", "news", "graph", "crime", "actors", f"actors/{actor}"):
        _open(page, f"{base_url}/#/{target}{WIN}")
        assert page.locator(".eyebrow").count() == 0, target
        if target == "overview":                                     # the hero's h1 is the page's only h1
            assert page.locator("#hero h1").count() == 1 and page.locator("main h1").count() == 0, target
        else:
            assert page.locator("main h1").count() >= 1, target
        assert page.evaluate(js) == [], target
    assert page.locator("a.backlink").inner_text() == "All actors"
    page.close()


def test_primary_buttons_stand_out(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/graph{WIN}")
    btn = page.get_by_role("button", name="Find connection")
    css = btn.evaluate("el => { const c = getComputedStyle(el); return { bg: c.backgroundColor, ink: c.color, r: parseFloat(c.borderTopLeftRadius), bw: c.borderTopWidth }; }")
    assert css["bg"] == CRIMSON and css["ink"] == "rgb(255, 255, 255)", css
    assert css["r"] >= 16 and css["bw"] in ("0px", "0"), css            # a rounded pill, no v12 ink border
    assert btn.bounding_box()["height"] >= 40
    page.close()


def test_sidebar_active_pill(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    page.wait_for_timeout(700)                                       # the indicator slides in
    link = page.locator('nav.pages a[aria-current="page"]').bounding_box()
    ind = page.locator("nav.pages .nav-ind")
    box = ind.bounding_box()
    assert abs(box["width"] - link["width"]) <= 1 and abs(box["height"] - link["height"]) <= 1, (box, link)
    assert ind.evaluate("el => getComputedStyle(el).backgroundColor") == ROSE_100
    page.set_viewport_size({"width": 800, "height": 900})
    page.wait_for_timeout(900)                                       # the resize handler re-places it after 200 ms
    link = page.locator('nav.pages a[aria-current="page"]').bounding_box()
    box = page.locator("nav.pages .nav-ind").bounding_box()
    assert abs(box["height"] - link["height"]) <= 2 and abs(box["width"] - link["width"]) <= 2, (box, link)   # a segmented pill
    page.close()


def test_pixel_field_in_the_footer_corner(base_url, browser):
    # v15: an abstract pixel field in the footer's own colours (no character), static, never behind text
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    svg = page.locator('footer .pixel-pal[aria-hidden="true"] svg[shape-rendering="crispEdges"]')
    assert svg.count() == 1
    assert svg.locator("rect").count() >= 40
    fills = set(svg.locator("rect").evaluate_all("els => els.map(e => (e.getAttribute('fill') || getComputedStyle(e).fill).toLowerCase())"))
    allowed = {"#861f41", "#9e2a50", "#b8436a", "#f2d4dd", "#f7b27a", "#e5751f", "#6b1834"}
    assert fills and fills <= allowed | {f for f in fills if f.startswith("rgb")} and fills & allowed, fills
    first = svg.inner_html()
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    assert page.locator("footer .pixel-pal svg").inner_html() == first                      # seeded: the same every load
    overlap = page.evaluate("""(() => { const f = document.querySelector('.pixel-pal svg').getBoundingClientRect();
        const hits = [], w = document.createTreeWalker(document.querySelector('.foot-base'), NodeFilter.SHOW_TEXT);
        for (let n; (n = w.nextNode());) {                                   // the text itself, not its (full-width) block box
          if (!n.textContent.trim() || n.parentElement.closest('.pixel-pal')) continue;
          const rg = document.createRange(); rg.selectNodeContents(n);
          for (const r of rg.getClientRects()) if (!(r.right <= f.left || r.left >= f.right || r.bottom <= f.top || r.top >= f.bottom)) hits.push(n.textContent.trim().slice(0, 30));
        }
        return hits; })()""")
    assert overlap == [], overlap
    assert svg.evaluate("el => el.tabIndex < 0 && !el.querySelector('a, button, [tabindex]')")
    page.locator("footer.site-foot").scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    assert page.evaluate("document.getAnimations().filter(a => a.effect && a.effect.target && a.effect.target.closest && a.effect.target.closest('.pixel-pal')).length") == 0
    ctx.close()


def test_search_hint_and_timebar_demo(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    find = page.locator("#find")
    assert find.get_attribute("placeholder") == "Search, e.g. Qilin or CVE-2024-21762"
    page.wait_for_timeout(1500)                                      # v13: a static hint, no typewriter
    assert find.get_attribute("placeholder") == "Search, e.g. Qilin or CVE-2024-21762"
    assert find.input_value() == ""
    page.locator("section.window").scroll_into_view_if_needed()    # under the hero the timebar starts below the fold; the tip waits for it
    tip = page.locator(".tb-tip")
    tip.wait_for(state="visible", timeout=10_000)
    close = tip.get_by_role("button", name=re.compile("dismiss", re.I))
    assert close.count() == 1
    close.click()
    _until(lambda: page.locator(".tb-tip").count() == 0, 5)
    assert page.evaluate("localStorage.getItem('alive-timebar-demo')") == "1"
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_timeout(2500)                                      # the tip would appear 1.2 s after render
    assert page.locator(".tb-tip").count() == 0
    ctx.close()


def test_restyled_pages_have_no_serious_accessibility_violations(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    axe = axe_mod.Axe()
    bad = {}
    for target in ("overview", "graph", "crime"):
        _open(page, f"{base_url}/#/{target}{WIN}")
        for v in axe.run(page, options=AXE_TAGS).response["violations"]:
            if v["impact"] in ("serious", "critical"):
                bad[f"{target}: {v['id']}"] = [n["target"] for n in v["nodes"]][:3]
    ctx.close()
    assert not bad, bad


def test_whatsnew_x_asks_first_cancel_and_escape_keep_the_item(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    _serve(page, {"items": [BRAVO, CHARLIE]})
    _open(page, f"{base_url}/#/overview{WIN}")
    strip = _strip(page)
    x = strip.get_by_role("button", name="Dismiss this item")
    dlg = page.locator("dialog.promo-confirm")
    for how in ("cancel", "escape"):
        x.click()
        assert dlg.is_visible()
        assert page.evaluate("document.activeElement.textContent") == "Cancel"       # the safe choice has focus
        assert dlg.get_attribute("aria-labelledby") and dlg.get_attribute("aria-describedby")
        assert dlg.evaluate("d => document.getElementById(d.getAttribute('aria-labelledby')).textContent") == "Hide this item?"
        assert "News & clusters" in dlg.evaluate("d => document.getElementById(d.getAttribute('aria-describedby')).textContent")
        if how == "cancel":
            dlg.get_by_role("button", name="Cancel").click()
        else:
            page.keyboard.press("Escape")
        assert not dlg.is_visible()
        assert "Bravo story" in strip.inner_text() and strip.locator(".promo-count").inner_text() == "1 of 2"
        assert page.evaluate("document.activeElement.className") == "promo-x"          # focus is back on the x
    assert page.evaluate("localStorage.getItem('whatsnew-dismissed')") is None
    x.click()
    dlg.get_by_role("button", name="Acknowledge").click()
    assert "Charlie story" in strip.inner_text() and "Bravo" not in strip.inner_text()
    ctx.close()


def test_whatsnew_news_page_shows_everything_and_cannot_be_closed(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    _serve(page, {"items": [BRAVO, CHARLIE]})
    _open(page, f"{base_url}/#/overview{WIN}")
    strip = _strip(page)
    strip.get_by_role("button", name="Dismiss this item").click()
    page.get_by_role("button", name="Acknowledge").click()
    assert "Charlie story" in strip.inner_text() and "Bravo" not in strip.inner_text()
    assert page.evaluate("localStorage.getItem('whatsnew-dismissed')") == '["%s"]' % BRAVO["id"]
    page.evaluate(f"location.hash = '#/news{WIN}'")
    page.wait_for_selector('#main[aria-busy="false"] > *')
    strip = _strip(page)
    _until(lambda: strip.locator(".promo-count").inner_text() == "2 of 2", 10)         # the hidden item is back here (Charlie stays on show)
    assert not strip.get_by_role("button", name="Dismiss this item").is_visible()
    strip.get_by_role("button", name="Next news item").click()                          # the pager still works
    assert strip.locator(".promo-count").inner_text() == "1 of 2" and "Bravo story" in strip.inner_text()
    page.evaluate(f"location.hash = '#/overview{WIN}'")
    page.wait_for_selector('#main[aria-busy="false"] > *')
    _until(lambda: "Bravo story" not in strip.inner_text(), 10)
    assert strip.get_by_role("button", name="Dismiss this item").is_visible()
    ctx.close()


# ---------------------------------------------------------------- v13: monumental Overview hero; the last AI-slop tells
def test_overview_hero(base_url, browser):
    ov = httpx.get(f"{base_url}/api/overview", params={"start": "2025-11-28", "end": "2026-11-27"}).json()
    for vp in ({"width": 1440, "height": 900}, {"width": 375, "height": 812}):
        page = browser.new_page(viewport=vp)
        _open(page, f"{base_url}/#/overview{WIN}")
        hero = page.locator("#hero")
        assert hero.is_visible()
        _until(lambda: page.inner_text("#hero .hero-num").strip() == f"{ov['claims']:,}", 5)    # the count-up has landed
        assert page.locator("#hero .hero-spec").count() == 4
        assert page.locator("#hero .hero-spec dd").first.inner_text().strip() == f"{ov['actors']:,}"
        assert page.locator("#hero svg.hero-obj[aria-hidden='true']").count() == 1
        dock = page.locator("#hero .hero-dock[role='group']")
        assert dock.locator("button").all_inner_texts() == ["30 days", "90 days", "12 months", "All", "Custom dates"]
        # v16: the number fills the width unless its height cap binds (it sits under the illustration now); never wider
        w = page.evaluate("""(() => { const h = document.getElementById('hero'), s = getComputedStyle(h);
            const inner = h.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight);
            return [document.querySelector('#hero .hero-num').getBoundingClientRect().width, inner]; })()""")
        assert 0.5 * w[1] <= w[0] <= w[1] + 3, w
        # the ribbon sits under the digits: it starts at the content edge and spans the number's ink width (--ink-w)
        rib = page.evaluate("""(() => { const h = document.getElementById('hero'), s = getComputedStyle(h), r = h.querySelector('.hero-obj').getBoundingClientRect();
            const ink = parseFloat(getComputedStyle(h.querySelector('.hero-h')).getPropertyValue('--ink-w'));
            return [r.left - h.getBoundingClientRect().left - parseFloat(s.paddingLeft), r.width, ink]; })()""")
        assert abs(rib[0]) <= 2 and abs(rib[1] - rib[2]) <= 2, rib
        # v16: the illustration sits above the number, with one link per crime icon (eight on desktop, four on a phone)
        art, nb0 = page.locator("#hero .hero-art").bounding_box(), page.locator("#hero .hero-num").bounding_box()
        assert art["y"] + art["height"] <= nb0["y"] + 1, (art, nb0)
        links = page.locator("#hero a.hero-art-link")
        assert links.count() == (8 if vp["width"] >= 900 else 4)
        assert all(links.nth(i).get_attribute("aria-label") for i in range(links.count()))
        assert any((links.nth(i).get_attribute("href") or "").startswith("#/crime/breaches") for i in range(links.count()))
        # v15: the ribbon sits below the number, never over the digits; four corner icons; the latest bar is gold
        nb, ob = page.locator("#hero .hero-num").bounding_box(), page.locator("#hero .hero-obj").bounding_box()
        assert ob["y"] >= nb["y"] + nb["height"] - 1, (nb, ob)
        assert page.locator("#hero .hero-spec dt svg").count() == 4
        assert "#FBBF24" in page.locator("#hero .hero-obj").inner_html().upper()
        if vp["width"] >= 900:
            tops = {round(b["y"]) for b in (page.locator("#hero .hero-dock button").nth(i).bounding_box() for i in range(5))}
            assert len(tops) == 1, tops
        # the dock never sits over the number or the ribbon
        boxes = [page.locator(s).bounding_box() for s in ("#hero .hero-dock", "#hero .hero-num", "#hero .hero-obj")]
        d = boxes[0]
        for b in boxes[1:]:
            assert d["y"] >= b["y"] + b["height"] or d["y"] + d["height"] <= b["y"] or d["x"] >= b["x"] + b["width"] or d["x"] + d["width"] <= b["x"], (d, b)
        assert page.evaluate("document.documentElement.scrollWidth") <= vp["width"] + 1
        page.locator("#hero .hero-dock").get_by_role("button", name="90 days").click()
        _until(lambda: "start=2026-08-" in page.url)
        _until(lambda: page.get_attribute("#hero .hero-dock button[aria-pressed='true']", "aria-pressed") == "true"
               and page.inner_text("#hero .hero-dock button[aria-pressed='true']") == "90 days", 10)
        _open(page, f"{base_url}/#/news{WIN}")
        assert not page.locator("#hero").is_visible()
        page.close()


def test_hero_motion_stops_and_respects_reduced_motion(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.evaluate("document.getAnimations().length") == 0
    assert page.inner_text("#hero .hero-num").replace(",", "") == page.get_attribute("#hero .hero-num", "data-num")
    ctx.close()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    page.wait_for_timeout(1500)                                      # the one hero moment lasts under 1.2 s, then all is still
    assert page.evaluate("document.getAnimations().filter(a => a.playState === 'running').length") == 0
    page.close()


def test_no_slop_tells_on_any_page(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(15_000)
    js = r"""() => {
        const own = (el) => [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
        const vis = (el) => el.getClientRects().length > 0;
        const all = [...document.querySelectorAll('body *')].filter(vis);
        return {
            dots: (document.body.innerText.match(/\u00b7/g) || []).length,
            italic: all.filter(el => own(el) && getComputedStyle(el).fontStyle === 'italic').map(el => el.tagName + ': ' + el.textContent.trim().slice(0, 40)),
            stripes: all.filter(el => !el.closest('[aria-hidden="true"]')).filter(el => { const s = getComputedStyle(el); return parseFloat(s.borderLeftWidth) >= 2 && parseFloat(s.borderRightWidth) === 0
                && parseFloat(s.borderTopWidth) === 0 && s.borderLeftColor !== 'rgba(0, 0, 0, 0)'; }).map(el => el.tagName + '.' + el.className),
            sections: /Section \d+ of \d+/.test(document.body.innerText),
            dot: document.querySelectorAll('#fresh .dot').length,
        };
    }"""
    for target in _targets(base_url):
        _open(page, f"{base_url}/{target}")
        r = page.evaluate(js)
        assert r == {"dots": 0, "italic": [], "stripes": [], "sections": False, "dot": 0}, (target, r)
    page.close()


# ---------------------------------------------------------------- v14: Apple-style sidebar, notifications, the switch, Crimson Rose
def test_sidebar_collapses_to_icons_and_remembers(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/overview{WIN}")
    tog = page.locator("#side-toggle")
    assert tog.get_attribute("aria-expanded") == "true"
    tog.click()
    _until(lambda: page.evaluate("document.documentElement.classList.contains('sb-collapsed')"), 5)
    assert tog.get_attribute("aria-expanded") == "false" and "Expand" in tog.get_attribute("aria-label")
    assert page.evaluate("localStorage.getItem('sidebar-collapsed')") == "1"
    _until(lambda: abs(page.locator(".sidebar").bounding_box()["width"] - 72) <= 2, 5)
    assert page.locator("nav.pages").get_by_role("link", name="Overview").count() == 1    # labels stay the accessible names
    crime = page.locator('nav.pages a[data-page="crime"]')
    graph = page.locator('nav.pages a[data-page="graph"]')
    graph.hover()
    tip = page.locator("#side-tip[role='tooltip']")
    tip.wait_for(state="visible")
    assert "Graph" in tip.inner_text()
    tb, cb = tip.bounding_box(), graph.bounding_box()
    assert tb["x"] >= cb["x"] + cb["width"]                                            # to the right of the rail
    crime.hover()                                                                      # hover: its tooltip, like every icon
    _until(lambda: "Crime statistics" in tip.inner_text(), 5)
    menu = page.locator("#crime-menu[role='menu']")
    page.wait_for_timeout(400)
    assert not menu.is_visible()
    crime.click()                                                                      # click: the rail menu, focus inside
    menu.wait_for(state="visible")
    assert menu.locator(".side-menu-h").inner_text().strip() == "Crime statistics"
    assert menu.locator(".side-menu-h").evaluate("e => getComputedStyle(e).textTransform") != "uppercase"
    assert page.evaluate("document.activeElement.getAttribute('role')") == "menuitem"
    cb = crime.bounding_box()
    assert menu.get_by_role("menuitem").count() >= 6 and menu.bounding_box()["x"] >= cb["x"] + cb["width"]
    page.keyboard.press("Escape")
    menu.wait_for(state="hidden")
    assert page.evaluate("document.activeElement.dataset.page") == "crime"
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    assert page.evaluate("document.documentElement.classList.contains('sb-collapsed')")                  # remembered
    page.locator("#side-toggle").click()
    _until(lambda: not page.evaluate("document.documentElement.classList.contains('sb-collapsed')"), 5)
    assert page.evaluate("localStorage.getItem('sidebar-collapsed')") in (None, "0")
    _open(page, f"{base_url}/#/crime/breaches{WIN}")
    assert page.get_attribute("#crime-disc", "aria-expanded") == "true"                 # the disclosure opens on a crime page
    assert page.locator('nav.pages a.nsub[aria-current="true"]').inner_text().strip() == "Breaches"
    page.close()


def test_bell_counts_only_what_is_new_since_you_looked(base_url, browser):
    # v15: a first visit takes what is already in the feed as seen (the badge starts at 0); later arrivals count; an item the
    # strip has shown (2 s in view), or that was dismissed there, is read in the bell too
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    state = {"items": [ALPHA, BRAVO, CHARLIE]}
    _serve(page, state)
    _open(page, f"{base_url}/#/overview{WIN}")
    bell, badge = page.locator("#bell"), page.locator("#bell-badge")
    _strip(page)
    page.wait_for_timeout(1500)
    assert not badge.is_visible() and bell.get_attribute("aria-label") == "Notifications"             # a baseline, not "3 unread"
    page.evaluate("window.scrollTo(0, 2000)")                                                       # the strip out of view
    page.wait_for_timeout(300)
    fresh = _item(0, "Fresh story, 9 outlets.", ("news", "story:fresh"))
    state["items"] = [fresh, ALPHA, BRAVO, CHARLIE]
    page.evaluate("App.Promo.refresh({live: true})")
    _until(lambda: badge.is_visible() and badge.inner_text().strip() == "1", 10)
    assert bell.get_attribute("aria-label") == "Notifications, 1 unread"
    page.wait_for_timeout(2500)
    assert badge.inner_text().strip() == "1"                                                        # not seen while out of view
    page.evaluate("window.scrollTo(0, 0)")
    _until(lambda: not badge.is_visible(), 8)                                                       # 2 s in the strip: read
    second = _item(-1, "Second story, 7 outlets.", ("news", "story:second"))
    state["items"] = [second, fresh, ALPHA, BRAVO, CHARLIE]
    page.evaluate("App.Promo.refresh({live: true})")
    _until(lambda: "Second story" in page.inner_text("#promo"), 10)
    page.locator("#promo .promo-x").click()                                                          # dismissed at once: read too
    page.get_by_role("button", name="Acknowledge").click()
    _until(lambda: not badge.is_visible(), 5)
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_timeout(1500)
    assert not badge.is_visible()
    bell.click()
    panel = page.locator("#notify-panel")
    panel.wait_for(state="visible")
    assert panel.locator(".np-item").count() >= 5 and panel.locator(".np-dot:not(.read)").count() == 0   # every item kept, all read
    ctx.close()


def test_notifications_bell_badge_panel_and_read_state(base_url, browser):
    # a returning visitor (a read list exists): everything they have not read counts
    ctx = browser.new_context(viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    page.add_init_script("if (!localStorage.getItem('notify-read')) localStorage.setItem('notify-read', '[]')")   # seen the site before
    _serve(page, {"items": [ALPHA, BRAVO, CHARLIE]})
    _open(page, f"{base_url}/#/overview{WIN}")
    bell, badge = page.locator("#bell"), page.locator("#bell-badge")
    _until(lambda: badge.is_visible() and int(badge.inner_text().replace("+", "")) >= 2, 10)   # the strip's own item may already be read
    assert re.fullmatch(r"Notifications, \d+ unread", bell.get_attribute("aria-label"))
    assert badge.evaluate("el => getComputedStyle(el).backgroundColor") == CRIMSON
    bell.click()
    panel = page.locator("#notify-panel")
    panel.wait_for(state="visible")
    assert bell.get_attribute("aria-expanded") == "true"
    assert panel.locator(".np-item").count() >= 3
    assert "Alpha story" in panel.inner_text()
    page.keyboard.press("Escape")
    panel.wait_for(state="hidden")
    assert page.evaluate("document.activeElement.id") == "bell"
    bell.click()
    panel.get_by_role("button", name="Mark all as read").click()
    _until(lambda: not badge.is_visible(), 5)
    assert bell.get_attribute("aria-label") == "Notifications"
    page.mouse.click(700, 600)                                                           # outside: closes
    panel.wait_for(state="hidden")
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_timeout(800)
    assert not badge.is_visible()                                                        # read state survives a reload
    ctx.close()


def test_switches_are_real_switches(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/overview{WIN}")
    sw = page.get_by_role("switch", name="Time bar")
    assert sw.get_attribute("aria-checked") == "true" and page.locator("section.window.folded").count() == 0
    sw.focus()
    page.keyboard.press("Space")
    _until(lambda: page.get_by_role("switch", name="Time bar").get_attribute("aria-checked") == "false", 5)
    assert page.locator("section.window.folded").count() == 1
    page.get_by_role("switch", name="Time bar").click()
    _until(lambda: page.locator("section.window.folded").count() == 0, 5)
    # the icon morph: x when off, a check when on; the knob sits at the right when on
    look = page.get_by_role("switch", name="Time bar").evaluate("""el => { const k = el.querySelector('.switch-knob').getBoundingClientRect(), r = el.getBoundingClientRect();
        return { right: k.left - r.left > r.width / 3, bg: getComputedStyle(el).backgroundColor, w: r.width, h: r.height }; }""")
    assert look["right"] and look["bg"] == CRIMSON and look["w"] >= 44 and look["h"] >= 24, look
    assert page.evaluate("document.getAnimations().length") == 0                       # reduced motion: no spin, no slide
    _open(page, f"{base_url}/#/crime/breaches{ALLW}")
    assert page.get_by_role("switch", name="Include fabricated and spam-list breaches").count() == 1
    ctx.close()


def test_crimson_hero_and_rounded_boxes(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    hero = page.locator("#hero").evaluate("""el => { const c = getComputedStyle(el), n = getComputedStyle(el.querySelector('.hero-num'));
        return { r: parseFloat(c.borderTopLeftRadius), bg: c.backgroundImage, num: n.color }; }""")
    gl = page.evaluate("document.getElementById('hero').classList.contains('has-gl')")      # with WebGL the canvas paints the light
    assert hero["r"] >= 20 and (gl or "linear-gradient" in hero["bg"]) and "radial" not in hero["bg"] and hero["num"] == "rgb(255, 245, 245)", hero
    assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(255, 245, 245)"
    radii = page.evaluate("[...document.querySelectorAll('#main section.panel')].map(p => parseFloat(getComputedStyle(p).borderTopLeftRadius))")
    assert radii and all(r >= 14 for r in radii), radii
    page.close()


def test_v14_surfaces_have_no_serious_accessibility_violations(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    axe = axe_mod.Axe()
    bad = {}

    def audit(label):
        for v in axe.run(page, options=AXE_TAGS).response["violations"]:
            if v["impact"] in ("serious", "critical"):
                bad[f"{label}: {v['id']}"] = [n["target"] for n in v["nodes"]][:3]
    _serve(page, {"items": [ALPHA, BRAVO]})
    _open(page, f"{base_url}/#/overview{WIN}")
    page.locator("#bell").click()
    page.locator("#notify-panel").wait_for(state="visible")
    audit("overview, notifications open")
    page.keyboard.press("Escape")
    page.locator("#side-toggle").click()
    page.wait_for_timeout(400)
    page.locator('nav.pages a[data-page="crime"]').click()
    page.locator("#crime-menu").wait_for(state="visible")
    audit("collapsed rail, crime menu open")
    page.keyboard.press("Escape")
    _open(page, f"{base_url}/#/crime/breaches{ALLW}")
    audit("crime/breaches, collapsed rail")
    ctx.close()
    assert not bad, bad


def test_liquid_glass_and_its_solid_fallbacks(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/overview{WIN}")
    look = """(() => { const q = (s) => { const c = getComputedStyle(document.querySelector(s)); return [c.backgroundColor, c.backdropFilter, c.borderTopColor]; };
        return { rail: q('.sidebar'), ctx: q('#ctxbar'), dock: q('.hero-dock'), bell: q('#bell') }; })()"""
    glass = page.evaluate(look)
    gl = page.evaluate("document.getElementById('hero').classList.contains('has-gl')")
    for k, (bg, bf, _) in glass.items():
        if k == "dock" and gl:
            continue                                                                       # v16: WebGL draws the dock's glass
        assert "blur" in bf, (k, glass)                                                   # glass: blurred, see-through
    cdp = ctx.new_cdp_session(page)
    for feature, value in (("prefers-reduced-transparency", "reduce"), ("prefers-contrast", "more")):
        cdp.send("Emulation.setEmulatedMedia", {"features": [{"name": feature, "value": value}]})
        page.wait_for_timeout(200)
        solid = page.evaluate(look)
        assert solid["rail"][0] == "rgb(17, 20, 24)" and solid["rail"][1] == "none", (feature, solid)
        assert solid["ctx"][0] == "rgb(255, 255, 255)" and solid["ctx"][1] == "none", (feature, solid)
        assert solid["dock"][0] == "rgb(127, 29, 29)" and solid["dock"][1] == "none", (feature, solid)
        if value == "more":
            assert solid["rail"][2] == "rgb(255, 255, 255)", solid                       # high contrast adds edges
    cdp.send("Emulation.setEmulatedMedia", {"features": []})
    ctx.close()



# ---------------------------------------------------------------- v15: the Bottom line box, switches that dim when off
def test_bottom_line_box(base_url, browser):
    w = {"start": "2025-11-28", "end": "2026-11-27"}
    ov = httpx.get(f"{base_url}/api/overview", params=w).json()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    box = page.locator("section.bluf")
    assert box.locator("h2").inner_text().strip() == "Bottom line up front"                      # v17: the IC form
    text = box.inner_text()
    assert f"{ov['claims']:,}" in text and ov["top_actor"]["name"] in text, text
    assert "not confirmed breaches" in text
    order = page.evaluate("""(() => { const b = document.querySelector('section.bluf'), n = document.querySelector('#main .callout[role=note]');
        return !n || !!(b.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING); })()""")
    assert order                                                                   # the bottom line comes before the notes
    assert parseFloat_ok(page.evaluate("getComputedStyle(document.querySelector('section.bluf')).borderTopLeftRadius"))
    page.close()


def parseFloat_ok(v):
    return float(v.replace("px", "") or 0) >= 14


def test_switches_dim_when_off(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    sw = page.get_by_role("switch", name="Time bar")
    row = page.locator(".switch-row", has=sw)
    op = lambda: float(sw.evaluate("e => getComputedStyle(e).opacity"))
    assert row.get_attribute("data-on") == "true" and op() == 1
    sw.click()
    _until(lambda: page.locator(".switch-row", has=page.get_by_role("switch", name="Time bar")).get_attribute("data-on") == "false", 5)
    sw = page.get_by_role("switch", name="Time bar")
    assert 0.4 < float(sw.evaluate("e => getComputedStyle(e).opacity")) < 0.8                 # dimmed, still visible
    page.get_by_role("switch", name="Time bar").click()
    _until(lambda: float(page.get_by_role("switch", name="Time bar").evaluate("e => getComputedStyle(e).opacity")) == 1, 5)
    ctx.close()



# ---------------------------------------------------------------- v16: data notes as bullets, the rail mark, the data charge, WebGL glass
def test_data_notes_are_complete_bullets(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    notes = page.locator(".data-notes")
    # v21: three key bullets stay visible; the full notes sit in a <details> that is closed by default
    assert notes.locator("ul.data-key li").count() == 3 and notes.locator("ul.data-key").is_visible()
    assert notes.locator("details.data-notes-box").get_attribute("open") is None
    assert [t.strip() for t in notes.locator("h2").all_text_contents()] == ["About the data", "Machine access"]
    items = notes.locator("li").all_text_contents()
    assert len(items) >= 12 and all(t.strip().endswith(".") for t in items), items           # complete sentences
    text = " ".join(items)
    for must in ("claim made by a criminal group", "floor", "not legal, insurance or investment advice", "never visits leak sites"):
        assert must in text, must
    assert notes.locator('a[href="/taxii2/"]').count() == 1 and notes.locator('a[href="/docs"]').count() == 1
    page.close()


def test_rail_mark_and_data_charge(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    ctx.add_init_script("localStorage.setItem('sidebar-collapsed', '1')")
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    mark = page.locator("a.mark")
    assert "CV" not in mark.inner_text() and mark.locator("svg").count() >= 1
    assert mark.locator("svg").first.evaluate("e => !!e.closest('[aria-hidden=\"true\"]')")                     # the glyph is decorative
    assert page.locator("nav.pages, .sidebar").first.get_by_role("link", name=re.compile("^Cybercrime Visualization")).count() >= 1
    charge = page.locator("#side-charge button.charge")             # v21: a button with a popover
    assert re.match(r"Data charge \d+%", charge.get_attribute("aria-label")), charge.get_attribute("aria-label")
    assert page.evaluate("document.getElementById('side-charge').nextElementSibling.id") == "fresh"
    ctx.close()


GL_ARGS = ["--use-gl=swiftshader", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]


def test_webgl_liquid_glass_and_fallbacks(base_url, browser):
    if True:                                                                               # a second browser from the same Playwright
        try:
            b = browser.browser_type.launch(args=GL_ARGS)
        except Exception as e:
            pytest.skip(f"Chromium with WebGL not available: {e}")
        ctx = b.new_context(viewport={"width": 1440, "height": 900})
        ctx.add_init_script("window.__glassSoft = true; window.__raf = 0; const _r = window.requestAnimationFrame; "
                            "window.requestAnimationFrame = (f) => { window.__raf++; return _r(f); };")
        page = ctx.new_page()
        _open(page, f"{base_url}/#/overview{WIN}")
        _until(lambda: page.evaluate("document.getElementById('hero').classList.contains('has-gl')"), 10)
        canvas = page.locator("#hero > canvas.hero-gl")
        assert canvas.count() == 1 and canvas.get_attribute("aria-hidden") == "true"
        assert page.evaluate("document.querySelector('#hero').firstElementChild.matches('canvas.hero-gl')")
        assert page.evaluate("getComputedStyle(document.querySelector('canvas.hero-gl')).pointerEvents") == "none"
        probe = page.evaluate("App.glass._probe()")
        assert probe["worst"] >= 4.5, probe                                                   # dock text stays readable on the lens
        page.wait_for_timeout(1500)
        page.evaluate("window.__raf = 0")
        page.wait_for_timeout(2000)
        assert page.evaluate("window.__raf") <= 2                                             # no loop while idle
        cdp = ctx.new_cdp_session(page)
        cdp.send("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-transparency", "value": "reduce"}]})
        _until(lambda: page.locator("canvas.hero-gl").count() == 0, 5)                         # back to the CSS glass
        assert not page.evaluate("document.getElementById('hero').classList.contains('has-gl')")
        ctx.close()
        b.close()



# ---------------------------------------------------------------- v17: the IC BLUF, Effects switch, Breach, OODA ghost, pour, buttons
def test_bluf_in_the_intelligence_community_form(base_url, browser):
    def conf(w):
        ov = httpx.get(f"{base_url}/api/overview", params=w).json()
        p = ov.get("prior") or {}
        if not ov.get("prior") or not p.get("comparable"):
            return "Low"
        two, ctry = (ov.get("seen_by_2plus_sources") or 0) / ov["claims"], (ov.get("with_country") or 0) / ov["claims"]
        return "High" if two >= 0.3 and ctry >= 0.6 else "Moderate"
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    for w, q in (({"start": "2025-11-28", "end": "2026-11-27"}, WIN), ({"start": "2026-08-30", "end": "2026-11-27"}, "?start=2026-08-30&end=2026-11-27")):
        _open(page, f"{base_url}/#/overview{q}")
        box = page.locator("section.bluf")
        _until(lambda: page.locator(".fx-decrypt-ov").count() == 0, 3)              # the Decrypt overlay (a hidden copy) has finished
        assert box.locator(".tlp").inner_text().strip() == "TLP:CLEAR"
        assert box.locator(".bluf-asof time").get_attribute("datetime") == w["end"]
        assert box.locator(".bluf-text").inner_text().strip().startswith("BLUF:")
        keys = [t.strip().rstrip(":") for t in box.locator(".bluf-points li .bluf-k").all_inner_texts()]
        assert keys[:3] == ["Trend", "Actors", "Targeting"], keys
        want = conf(w)
        assert box.locator(".bluf-conf").inner_text().strip().startswith(f"Confidence: {want}."), (w, want)
        assert not page.evaluate("[...document.querySelectorAll('section.bluf *')].some(e => getComputedStyle(e).textTransform === 'uppercase')")
    page.close()


def test_effects_switch_and_breach_transition(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    sw = page.locator("#fx-toggle").get_by_role("switch", name="Effects")
    assert sw.get_attribute("aria-checked") == "true"
    card = page.locator("#explore a.xcard").first
    card.scroll_into_view_if_needed()
    want = card.get_attribute("href").split("?")[0]
    seen = []
    page.on("console", lambda m: None)
    card.click()
    _until(lambda: page.locator(".fx-shatter").count() > 0 or want in page.url, 3)
    if page.locator(".fx-shatter").count():
        seen.append(True)
        assert page.evaluate("[...document.querySelectorAll('.fx-shard')].every(s => s.inert && s.closest('[aria-hidden=\"true\"]'))")
        ids = page.evaluate("(() => { const a = [...document.querySelectorAll('[id]')].map(e => e.id); return a.length - new Set(a).size; })()")
        assert ids == 0
    assert seen, "the card click did not shatter"
    _until(lambda: want in page.url, 3)
    _until(lambda: page.locator(".fx-shatter").count() == 0, 3)                       # nothing left behind
    # Effects off: plain navigation, remembered
    _open(page, f"{base_url}/#/overview{WIN}")
    page.locator("#fx-toggle").get_by_role("switch", name="Effects").click()
    assert page.evaluate("localStorage.getItem('fx')") == "0"
    card = page.locator("#explore a.xcard").first
    card.scroll_into_view_if_needed()
    card.click()
    page.wait_for_timeout(120)
    assert page.locator(".fx-shatter").count() == 0
    ctx.close()
    rm = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
    p2 = rm.new_page()
    _open(p2, f"{base_url}/#/overview{WIN}")
    assert p2.locator("#fx-toggle").get_by_role("switch", name="Effects").get_attribute("aria-checked") == "false"
    rm.close()


def test_ooda_ghost_readout_matches_the_bar(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    hit = page.locator("#main .chart .hit").nth(20)
    hit.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    hb = hit.bounding_box()
    page.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2)
    ghost = page.locator(".ooda-ghost")
    _until(lambda: ghost.is_visible() and ghost.inner_text().strip() != "", 3)
    assert ghost.get_attribute("aria-hidden") == "true"
    text = ghost.inner_text().strip()
    assert re.match(r"(Day|Week|Month) of .+: [\d,]+ ", text) or "no data" in text, text
    num = re.search(r": ([\d,]+) ", text)
    if num:
        assert num.group(1) in (hit.get_attribute("aria-label") or ""), (text, hit.get_attribute("aria-label"))
    page.close()


def test_pour_fill_and_buttons_keep_names(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    page.evaluate("window.scrollTo(0, document.querySelector('section.window').getBoundingClientRect().bottom + scrollY + 300)")
    page.wait_for_selector("#ctxbar.show")
    page.wait_for_timeout(1500)                                                       # the wave settles
    assert page.locator("#ctxbar .ctx-pour #ctx-fill").count() == 1
    assert float(page.evaluate("getComputedStyle(document.getElementById('ctx-fill')).width.replace('px','')")) > 0
    assert page.evaluate("document.getElementById('hero').style.clipPath") in ("", "none")  # flat at rest
    # buttons: decorative parts are hidden from assistive tech and the label appears once
    _open(page, f"{base_url}/#/graph{WIN}")
    btn = page.get_by_role("button", name="Find connection")
    assert btn.count() == 1
    assert btn.evaluate("e => e.textContent.trim()") == "Find connection"
    assert btn.evaluate("e => [...e.children].filter(c => !c.matches('.fxb-in')).every(c => c.getAttribute('aria-hidden') === 'true')")
    page.close()


def test_sound_effects_one_per_gesture_and_a_switch(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    sw = page.locator("#sound-toggle").get_by_role("switch", name="Sound")
    assert sw.get_attribute("aria-checked") == "false"                                # v20: sound is off until the reader turns it on
    sw.click()
    assert page.evaluate("localStorage.getItem('sound')") == "1" and page.evaluate("App.sound.on()")
    log = lambda: page.evaluate("App.sound._log.slice()")
    page.wait_for_timeout(500)                       # the switch's own "on" sound settles first (it can land late on a slow runner)
    page.evaluate("App.sound._log.length = 0")
    page.locator('nav.pages a[data-page="news"]').click()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_timeout(150)
    assert log() == ["slide"], log()                                                  # one sound per gesture
    page.evaluate("App.sound._log.length = 0")
    page.locator("#bell").click()
    page.wait_for_timeout(150)
    assert log() == ["popup"], log()
    page.keyboard.press("Escape")
    page.wait_for_timeout(500)                                                        # outside the 300 ms window of the last real key
    page.evaluate("App.sound._log.length = 0")
    page.evaluate("document.querySelector('#bell').click()")                          # untrusted: silent
    page.wait_for_timeout(150)
    assert log() == [], log()
    page.keyboard.press("Escape")
    sw.click()
    assert page.evaluate("localStorage.getItem('sound')") == "0" and not page.evaluate("App.sound.on()")
    page.evaluate("App.sound._log.length = 0")
    page.locator('nav.pages a[data-page="overview"]').click()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_timeout(150)
    assert log() == [], log()                                                         # Sound off: silence
    assert page.evaluate("document.documentElement.scrollWidth") <= 1441
    ctx.close()



# ---------------------------------------------------------------- v18: sidebar keyboard (Ctrl+B, arrow keys)
def test_sidebar_ctrl_b_and_arrow_keys(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/overview{WIN}")
    coll = lambda: page.evaluate("document.documentElement.classList.contains('sb-collapsed')")
    assert "Control+B" in (page.get_attribute("#side-toggle", "aria-keyshortcuts") or "")
    page.locator('nav.pages a[data-page="overview"]').focus()
    page.keyboard.press("Control+b")
    _until(coll, 5)
    page.keyboard.press("Control+b")
    _until(lambda: not coll(), 5)
    page.focus("#find")
    page.keyboard.press("Control+b")
    page.wait_for_timeout(300)
    assert not coll()                                                                  # ignored while typing
    page.locator('nav.pages a[data-page="overview"]').focus()
    page.keyboard.press("ArrowDown")
    assert page.evaluate("document.activeElement.dataset.page") == "news"
    page.keyboard.press("End")
    last = page.evaluate("document.activeElement.dataset.page")
    page.keyboard.press("Home")
    assert page.evaluate("document.activeElement.dataset.page") == "overview" and last != "overview"
    page.locator('nav.pages a[data-page="crime"]').focus()
    page.keyboard.press("ArrowRight")
    assert page.get_attribute("#crime-disc", "aria-expanded") == "true"
    assert page.evaluate("document.activeElement.classList.contains('nsub')")
    page.keyboard.press("ArrowLeft")
    assert page.get_attribute("#crime-disc", "aria-expanded") == "false"
    assert page.evaluate("document.activeElement.dataset.page") == "crime"
    page.close()


# ---------------------------------------------------------------- v18: the exploded pipeline view on Sources & pipeline
def test_sources_exploded_view(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/sources{WIN}")
    sec = page.locator("section.exploded")
    assert sec.count() == 1
    assert page.locator("section.window").is_hidden()                                 # Sources takes no time window
    assert sec.locator(".xp-stage").get_attribute("aria-hidden") == "true"
    labels = sec.locator("ol.xp-labels > li")
    assert labels.count() == 6                                                         # v18 round 2: a cover over five plates
    heads = [t.strip() for t in sec.locator("ol.xp-labels > li h3").all_inner_texts()]
    for want in ("Security, access and licences", "Dashboard and API", "Knowledge graph", "STIX 2.1 standardizer", "Sources", "Infrastructure"):
        assert any(want in t for t in heads), (want, heads)
    assert not heads[0].startswith("0")                                                # the cover is not "layer 0"
    for i in range(6):
        n = labels.nth(i).locator("button[aria-expanded]").count()
        assert 3 <= n <= 4, (i, n)
    meta = httpx.get(f"{base_url}/api/meta").json()
    assert f"{meta['claims']:,}" in labels.nth(1).inner_text()                       # real figures, not placeholders
    btn = labels.nth(1).locator("button[aria-expanded]").first
    panel = page.locator("#" + btn.get_attribute("aria-controls"))
    assert btn.get_attribute("aria-expanded") == "false" and panel.is_hidden()
    btn.click()
    assert btn.get_attribute("aria-expanded") == "true" and panel.is_visible()
    btn.click()
    assert btn.get_attribute("aria-expanded") == "false" and panel.is_hidden()
    stripes = page.evaluate("""[...document.querySelectorAll('section.exploded *')].filter(e => parseFloat(getComputedStyle(e).borderLeftWidth) >= 2
        && getComputedStyle(e).borderLeftStyle !== 'none' && !e.closest('[aria-hidden="true"]')).length""")
    assert stripes == 0                                                                # no coloured left stripes
    bad = page.evaluate("""[...document.querySelectorAll('section.exploded *')].filter(e => { const s = getComputedStyle(e);
        return s.textTransform === 'uppercase' || parseFloat(s.letterSpacing) > 0.5; }).map(e => e.className).slice(0, 5)""")
    assert bad == [], bad
    assert page.locator("#layers-detail").count() == 0                                # the detail now lives in the disclosures
    top = sec.bounding_box()["y"]
    assert top < 900, top                                                              # the stage is in view when the page opens
    page.close()
    phone = browser.new_page(viewport={"width": 375, "height": 812})
    _open(phone, f"{base_url}/#/sources{WIN}")
    assert phone.locator("section.exploded .xp-stage").is_hidden() and phone.locator("section.exploded .xp-card").first.is_visible()
    assert phone.evaluate("document.documentElement.scrollWidth") <= 376
    phone.close()


# ---------------------------------------------------------------- v19: surging now, claimed more than once, lifelines
def test_surging_and_repeat_panels_match_the_api(base_url, browser):
    w = {"start": "2025-11-28", "end": "2026-11-27"}
    surge = httpx.get(f"{base_url}/api/insights/surge", params=w).json()
    rep = httpx.get(f"{base_url}/api/insights/repeat-victims", params={**w, "limit": 50}).json()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/overview{WIN}")
    cols = page.locator(".surge-col")
    assert cols.count() == 3
    names = page.locator(".surge-col").first.locator(".surge-name").all_inner_texts()
    want = [r.get("label") or r["key"] for r in surge["rows"]["actor"]]
    assert sorted(n.strip() for n in names) == sorted(want), (names, want)
    for r in surge["rows"]["actor"]:
        if r["ratio"] is None:                                                         # no baseline: new or returning, never "x inf"
            row = page.locator(".surge-col").first.locator("li", has_text=r.get("label") or r["key"])
            assert "none in the 12 weeks before" in row.inner_text()
    take = page.locator(".repeat-take").inner_text()
    assert f"{rep['total']:,}" in take and "two or more groups" in take
    page.close()


def test_insights_panels_fail_soft(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.route("**/api/insights/**", lambda route: route.fulfill(status=500, body="boom"))
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.locator(".surge-col").count() == 0 and page.locator("#hero .hero-num").count() == 1
    _open(page, f"{base_url}/#/actors{WIN}")
    assert page.locator(".ll-list").count() == 0 and page.locator("#main").inner_text().strip()
    page.close()


def test_lifelines_panel(base_url, browser):
    data = httpx.get(f"{base_url}/api/insights/lifelines", params={"limit": 40}).json()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/actors{WIN}")
    rows = page.locator(".ll-list > li")
    assert rows.count() == len(data["rows"]) == 40
    quiet = sum(1 for r in data["rows"] if r["status"] == "quiet")
    page.locator('[data-ll="quiet"]').click()
    _until(lambda: page.locator(".ll-list > li:visible").count() == quiet, 5)
    page.locator('[data-ll="all"]').click()
    first = rows.first.locator("a").first
    first.hover()
    text = page.locator(".ll-readout").inner_text()
    assert re.search(r": [\d,]+ claims, first ", text) and " ," not in text and " ." not in text, text   # reads as prose
    assert "rebrand" not in page.locator("#main").inner_text().lower().replace("not a confirmed rebrand", "")
    page.close()


# ---------------------------------------------------------------- v19: EPSS, CISA advisories, California notices (verified open data)
def test_new_open_datasets_on_screen(base_url, browser):
    ex = httpx.get(f"{base_url}/api/crime/exploited", params={"start": "2025-11-28", "end": "2026-11-27"}).json()
    adv = httpx.get(f"{base_url}/api/crime/advisories", params={"start": "2000-01-01", "end": "2030-01-01"}).json()
    br = httpx.get(f"{base_url}/api/crime/breaches", params={"start": "2025-11-28", "end": "2026-11-27"}).json()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.set_default_timeout(15_000)
    if ex.get("epss"):
        _open(page, f"{base_url}/#/crime/exploited{WIN}")
        text = page.locator("#main").inner_text()
        assert "Exploit probability (EPSS)" in text and "EPSS by FIRST" in text and ex["epss"]["model_version"] in text
        assert page.locator('#main a[href="https://www.first.org/epss"]').count() >= 1
    linked = [r for r in adv.get("rows", []) if r.get("actor_ids")]
    if linked:
        r = linked[0]
        _open(page, f"{base_url}/#/actors/{r['actor_ids'][0]}{WIN}")
        assert r["code"] in page.locator("#main").inner_text()
    if br.get("ca", {}).get("total"):
        _open(page, f"{base_url}/#/crime/breaches{WIN}")
        assert "California" in page.locator("#main").inner_text()
    page.close()
