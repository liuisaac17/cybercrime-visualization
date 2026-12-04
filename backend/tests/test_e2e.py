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
    _serve(page, {"items": [ALPHA, BRAVO, CHARLIE]})
    _open(page, f"{base_url}/#/overview{WIN}")
    _strip(page)
    assert page.locator("#promo .promo-pager").is_visible()                 # the "What's new" strip with its pager
    audit("overview, what's new strip with pager")
    _open(page, f"{base_url}/#/crime/breaches{ALLW}")
    page.wait_for_selector(".bub-svg .bubble circle")
    audit("crime/breaches")
    page.locator(".bub-controls button.pill").click()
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
    assert page.locator(".find-key").is_visible()
    page.focus('nav.pages a[data-page="news"]')
    page.keyboard.press("/")
    assert _focused_id(page) == "find"
    assert not page.locator(".find-key").is_visible()          # the hint goes away once you are in the box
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
    page.press("#find", "Enter")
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
    page.evaluate("window.scrollTo(0, 1600)")
    page.wait_for_selector("#ctxbar.show")
    assert page.is_visible("#ctxbar")
    assert page.inner_text("#ctx-page") == "Overview"
    assert "28 Nov 2025" in page.inner_text("#ctx-win") and "365 days" in page.inner_text("#ctx-win")
    assert re.search(r"Section \d+ of \d+", page.inner_text("#ctx-k")), page.inner_text("#ctxbar")
    assert page.evaluate("document.documentElement.style.scrollPaddingTop") == "52px"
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
    assert "x" in snap(".xgrid") and "mandatory" in snap(".xgrid")
    assert "x" in snap("nav.pages")
    assert "x" in snap("#presets")
    # the explore cards are a carousel: one card at 82% width, the next one peeking in
    w = page.eval_on_selector(".xgrid > li", "e => e.getBoundingClientRect().width")
    assert 0.72 * 375 < w < 0.84 * 375, w                               # 82% of the row, so the next card shows
    assert page.eval_on_selector(".xgrid", "e => e.scrollWidth > e.clientWidth")
    assert page.eval_on_selector(".xgrid", "e => e.classList.contains('more-right')")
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
    page.locator(".bub-controls button.pill").click()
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
    page.get_by_role("button", name="90 days").click()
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
    page.get_by_role("button", name="90 days").click()
    _until(lambda: "start=2026-08-" in page.url)
    page.wait_for_selector('#main[aria-busy="false"] > *')
    assert page.get_attribute("[data-key='kpi-claims']", "data-num") != before
    page.wait_for_timeout(700)                                             # the glide and the count-up are over: real text again
    shown = page.inner_text("[data-key='kpi-claims']").replace(",", "")
    assert shown == page.get_attribute("[data-key='kpi-claims']", "data-num")
    page.close()


def test_directional_page_entrance(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)               # a failure fails fast; nothing here may hang
    _open(page, f"{base_url}/#/news{WIN}")
    _open(page, f"{base_url}/#/crime{WIN}")
    assert page.get_attribute("#main", "data-dir") == "below"          # lower in the sidebar: in from below
    _open(page, f"{base_url}/#/crime/breaches{WIN}")
    assert page.get_attribute("#main", "data-dir") == "right"          # the next sub-tab: in from the right
    _open(page, f"{base_url}/#/crime/complaints{WIN}")
    assert page.get_attribute("#main", "data-dir") == "left"
    _open(page, f"{base_url}/#/news{WIN}")
    assert page.get_attribute("#main", "data-dir") == "above"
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
        for v in axe.run(page, options=opts).response["violations"]:
            found.setdefault(f"{label}: {v['id']}", [n["target"] for n in v["nodes"]][:3])
    _open(page, f"{base_url}/#/overview{WIN}")
    page.evaluate("window.scrollTo(0, 1600)")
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
    page.press("#find", "Enter")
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
    page.route("**/api/overview**", lambda route: (page.wait_for_timeout(1400), route.continue_()))
    page.get_by_role("button", name="90 days").click()
    page.wait_for_selector("#work .work-card.strip")
    text = page.inner_text("#work")
    assert re.search(r"Loading Overview · Answers received \d+ of \d+", text), text
    assert page.locator("#work .skel").count() == 0
    assert page.evaluate("getComputedStyle(document.getElementById('main')).visibility") == "visible"      # dimmed, not hidden
    box = page.locator("#work .work-card").bounding_box()
    first = page.evaluate("(() => { const r = document.querySelector('#main > *').getBoundingClientRect(); return r.top; })()")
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
    pill = page.locator(".bub-controls button.pill")
    page.locator(".bub-controls").evaluate("e => e.closest('.panel').scrollIntoView({block: 'start'})")     # the Claims panel at the top
    page.wait_for_timeout(300)
    pill.click()
    assert pill.get_attribute("aria-expanded") == "true"
    assert page.locator(".bub-pop fieldset").count() == 4
    assert page.get_by_role("button", name="Clear filters").first.is_visible()
    box = page.get_by_role("button", name="Clear filters").first.bounding_box()
    assert box and box["y"] + box["height"] <= 900, box                      # in view in a 1280x900 window, not far below the fold
    assert page.locator(".bub-pop legend").all_inner_texts() == ["group", "country", "sector", "seen by"]
    group = page.locator(".bub-pop fieldset").nth(0)
    first = group.locator("label").first
    name = re.sub(r"\s*\([\d,]+\)\s*$", "", first.inner_text().strip())
    group.locator("input[type=checkbox]").first.check()
    _until(lambda: "group=" in page.url, 10)
    assert page.locator(".bub-controls .badge").inner_text() == "1"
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
    assert page.evaluate("document.activeElement.textContent.includes('filter')")
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_selector(".bub-controls button.pill")
    assert page.locator(".bub-controls .badge").inner_text() == "1"
    page.locator(".bub-controls button.pill").click()
    assert page.locator(".bub-pop fieldset").nth(0).locator("input[type=checkbox]:checked").count() == 1
    # an old link that sets one country shows up as a ticked box
    _open(page, f"{base_url}/#/overview?start=2025-11-28&end=2026-11-27&country=DE")
    page.wait_for_selector(".bub-controls button.pill")
    page.locator(".bub-controls button.pill").click()
    assert page.locator('.bub-pop input[name$="-country"][value="DE"]').is_checked()
    assert not errors, errors
    page.close()


def test_news_filter_feeds_forward_then_applies(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/news{WIN}")
    pill = page.locator(".filters button.pill")
    pill.click()
    assert page.locator(".bub-pop fieldset").count() == 3
    assert page.locator(".bub-pop legend").all_inner_texts() == ["source", "category", "group"]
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
    assert listed() == n and "Show" not in (page.locator(".filters .pill").inner_text() or "")
    page.close()


def test_actors_filter_by_kind_in_the_browser(base_url, browser):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    page.set_default_timeout(15_000)
    _open(page, f"{base_url}/#/actors{WIN}")
    page.wait_for_selector("#main .scroll tbody tr")
    before = page.locator(".claims-status").inner_text()
    assert re.match(r"Showing [\d,]+ of [\d,]+ actors", before), before
    page.locator(".bub-controls button.pill").click()
    assert page.locator(".bub-pop legend").all_inner_texts() == ["kind", "activity", "evidence"]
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
    for here in ("overview", "news", "crime"):
        _open(page, f"{base_url}/#/{here}{WIN}")
        page.wait_for_selector("#explore .xcard")
        cards = page.locator("#explore a.xcard")
        assert cards.count() == 3
        for i in range(3):
            card = cards.nth(i)
            pg = card.get_attribute("data-page")
            seen.add(pg)
            svg = card.locator("svg[aria-hidden='true']")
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
        for v in axe.run(page, options=opts).response["violations"]:
            found.setdefault(f"{label}: {v['id']}", [n["target"] for n in v["nodes"]][:3])
    _open(page, f"{base_url}/#/overview{WIN}")
    page.locator(".bub-controls button.pill").scroll_into_view_if_needed()
    page.locator(".bub-controls button.pill").click()
    audit("overview, claims filter open")
    _open(page, f"{base_url}/#/news{WIN}")
    page.locator(".filters button.pill").click()
    audit("news, filter open")
    _open(page, f"{base_url}/#/actors{WIN}")
    page.locator(".bub-controls button.pill").click()
    audit("actors, filter open")
    ctx.close()
    assert not found, found
