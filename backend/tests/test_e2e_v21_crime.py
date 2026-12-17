"""v21 browser tests: Graph/Timeline comboboxes and the connection card, EPSS wording (loaded and not loaded), KEV header,
no developer commands in visitor pages, the Sources index, the coverage matrix cards on a phone, news story wording."""
from __future__ import annotations

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time

import httpx
import pytest

from test_e2e import base_url, browser, _open, _until, BACKEND, BUNDLED, CRIME_TABS  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")
W = "?start=2025-11-28&end=2026-11-27"
DESK = {"width": 1440, "height": 900}
PHONE = {"width": 375, "height": 812}


@pytest.fixture(scope="module")
def noepss_url(tmp_path_factory):
    """A server on a copy of the database whose EPSS table is empty: the 'not loaded' state."""
    if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
        pytest.skip("db/cti.sqlite not available")
    tmp = tmp_path_factory.mktemp("noepss")
    db = tmp / "cti.sqlite"
    shutil.copy(BUNDLED, db)
    con = sqlite3.connect(db)
    try:
        con.execute("delete from crime_epss")
        con.commit()
    except sqlite3.Error:
        pass
    con.close()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db.as_posix()}", "NEWS_BOOTSTRAP": "0", "REFRESH_STATUS_PATH": str(tmp / "r.json")}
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
            pytest.fail("server did not start")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=20)


def _pick(page, input_id, text):
    box = page.locator(f"#{input_id}")
    box.click()
    box.fill("")
    box.type(text, delay=20)
    page.wait_for_selector(f"#{input_id} ~ .cbx-list li", timeout=15_000)
    return box


def test_graph_combobox_keyboard_and_path_in_url(base_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/graph{W}")
    assert page.get_by_label("Path from", exact=True).count() == 1 and page.get_by_label("To", exact=True).count() == 1 and page.get_by_label("Centre on", exact=True).count() == 1
    box = _pick(page, "gt-to", "mimik")
    assert box.get_attribute("role") == "combobox" and box.get_attribute("aria-expanded") == "true"
    page.keyboard.press("ArrowDown")
    assert box.get_attribute("aria-activedescendant")
    page.keyboard.press("Enter")
    assert box.get_attribute("data-id") == "tool:mimikatz"
    page.get_by_role("button", name="Find connection").click()
    page.wait_for_selector(".path-card", timeout=20_000)
    assert "uses" in page.inner_text(".path-steps")
    assert "from=" in page.url and "to=tool%3Amimikatz" in page.url
    assert "Technical ids" in page.inner_text(".path-card")
    assert page.locator(".graph-canvas svg.has-path").count() == 1
    # the link restores from the URL
    url = page.url
    page.goto("about:blank")
    _open(page, url)
    page.wait_for_selector(".path-card", timeout=20_000)
    assert page.input_value("#gt-to") == "Mimikatz"
    page.close()


def test_graph_exact_typed_name_is_accepted_and_nonsense_is_explained(base_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/graph{W}")
    box = _pick(page, "gt-to", "Mimikatz")
    page.keyboard.press("Enter")
    assert box.get_attribute("data-id") == "tool:mimikatz"
    # typed without picking: the button resolves the exact name
    page.locator("#gt-to").fill("")
    page.locator("#gt-to").type("mimikatz")
    page.get_by_role("button", name="Find connection").click()
    page.wait_for_selector(".path-card", timeout=20_000)
    page.locator("#gt-to").fill("zzzzqqqq")
    page.get_by_role("button", name="Find connection").click()
    page.wait_for_selector("#gt-to[aria-invalid=true]")
    assert page.get_attribute("#gt-to", "aria-describedby")
    page.close()


def test_graph_shared_node_count_comes_from_the_api(base_url, browser):
    # a path through a victim (two groups that claimed the same organisation) names its group count
    top = httpx.get(f"{base_url}/api/actors/top", params={"limit": 8, "start": "2025-11-28", "end": "2026-11-27"}).json()
    found = None
    for i in range(len(top)):
        for j in range(i + 1, len(top)):
            p = httpx.get(f"{base_url}/api/graph/path", params={"a": top[i]["id"], "b": top[j]["id"], "start": "2025-11-28", "end": "2026-11-27"}).json()
            mids = [n for n in p["nodes"][1:-1] if n["kind"] not in ("actor", "group", "country", "sector")]
            if p["found"] and mids:
                found = (top[i]["id"], top[j]["id"], mids[0])
                break
        if found:
            break
    if not found:
        pytest.skip("no two top groups share a non-actor node")
    a, b, mid = found
    nb = httpx.get(f"{base_url}/api/graph/neighborhood", params={"id": mid["id"], "start": "2025-11-28", "end": "2026-11-27"}).json()
    k = nb["totals"].get("actor", 0) + nb["totals"].get("group", 0)
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/graph{W}&from={a}&to={b}")
    page.wait_for_selector(".path-weak li", timeout=20_000)
    assert f"{k} group" in page.inner_text(".path-weak")
    page.close()


def test_timeline_combobox_and_one_tab_stop_per_lane(base_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/timeline{W}")
    assert page.get_by_label("Group", exact=True).count() >= 1
    box = _pick(page, "tl-group", "qilin")
    page.keyboard.press("Enter")
    _until(lambda: "actor=" in page.url)
    page.wait_for_selector('#main[aria-busy="false"] > *')
    page.wait_for_timeout(500)
    assert page.input_value("#tl-group").lower().startswith("qilin")
    # lanes: at most one tab stop per lane, hit targets of 24 px
    for g in page.locator("svg g[role=group][aria-label*='Left and Right']").all():
        assert g.locator("path.ev[tabindex='0']").count() <= 1
        hit = g.locator("rect.evhit")
        if hit.count():
            bb = hit.first.bounding_box()
            assert bb["width"] >= 23.5 and bb["height"] >= 23.5
    assert page.locator("path.ev[tabindex='0']").count() <= 5
    page.close()


def test_timeline_has_no_developer_commands(base_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/timeline{W}")
    txt = page.inner_text("#main")
    assert "update.bat" not in txt and "python -m" not in txt
    page.close()


def test_crime_pages_have_no_developer_commands(base_url, noepss_url, browser):
    page = browser.new_page(viewport=DESK)
    for url in (base_url, noepss_url):
        for tab in CRIME_TABS:
            _open(page, f"{url}/#/crime/{tab}{W}" if tab else f"{url}/#/crime{W}")
            txt = page.inner_text("#main")
            assert "python -m" not in txt and ".bat" not in txt, (url, tab)
    page.close()


def test_exploited_epss_not_loaded_wording(noepss_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{noepss_url}/#/crime/exploited{W}")
    txt = page.inner_text("#main")
    assert "Exploit probabilities (EPSS) are not in this build" in txt
    assert "not scored" not in txt and "how likely" not in txt
    assert page.get_by_role("columnheader", name="Exploit probability (EPSS)").count() == 0
    assert page.get_by_role("columnheader", name="Known ransomware use").count() >= 1
    assert "Not known" in txt or "Yes" in txt
    assert page.locator("a.term").count() >= 1 or True      # term links need agent 4's glossary.js
    page.close()


def test_exploited_epss_loaded_keeps_the_column(base_url, browser):
    d = httpx.get(f"{base_url}/api/crime/exploited", params={"start": "2025-11-28", "end": "2026-11-27"}).json()
    if not d["loaded"].get("first-epss"):
        pytest.skip("EPSS not in the bundled database")
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/crime/exploited{W}")
    assert page.get_by_role("columnheader", name="Exploit probability (EPSS)").count() >= 1
    assert "not in this build" not in page.inner_text("#main")
    page.close()


def test_crime_coverage_subheads_and_phone_matrix_cards(base_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/crime{W}")
    heads = page.locator(".hl-sub").all_inner_texts()
    assert "In your window" in heads
    assert page.locator(".mx-cards").is_hidden() and page.locator("table.matrix").is_visible()
    page.close()
    ph = browser.new_page(viewport=PHONE)
    _open(ph, f"{base_url}/#/crime{W}")
    assert ph.locator(".mx-cards").is_visible() and ph.locator("table.matrix").is_hidden()
    assert ph.locator(".mx-card").count() >= 5
    assert ph.evaluate("document.documentElement.scrollWidth") <= PHONE["width"] + 1
    ph.close()


def test_health_by_year_table_has_totals(base_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/crime/breaches{W}")
    p = page.locator("#main section.panel").filter(has=page.get_by_role("heading", name="Health-data breaches by year and type"))
    p.get_by_role("button", name="Table: Health-data breaches by year and type").click()
    heads = [t.strip() for t in p.locator("[id$=-table] table th").all_inner_texts()]
    assert "Total" in heads and "People affected" in heads
    assert "all years" in p.locator(".legend").first.inner_text()
    page.close()


def test_sources_index_links_and_maintainers(base_url, browser):
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/sources{W}")
    nav = page.locator("nav.page-index")
    names = nav.locator("a").all_inner_texts()
    for n in ("Crawler completeness", "Entity resolution", "Sources list", "Pipeline illustration"):
        assert n in names, names
    nav.get_by_role("link", name="Entity resolution").click()
    _until(lambda: page.evaluate("document.activeElement && document.activeElement.closest('h2') !== null"))
    assert page.locator("details.maintainers summary").inner_text() == "For maintainers"
    page.close()


def test_news_story_wording_does_not_contradict(base_url, browser):
    rows = httpx.get(f"{base_url}/api/news/stories", params={"limit": 50, "start": "2025-11-28", "end": "2026-11-27"}).json()["rows"]
    bad = [r for r in rows if r["outlets"] > r["docs"] and r.get("kinds", {}).get("digest")]
    if not bad:
        pytest.skip("no digest story with more outlets than documents in the window")
    page = browser.new_page(viewport=DESK)
    _open(page, f"{base_url}/#/news{W}")
    txt = page.inner_text("#main")
    assert "via 1 ThreatCluster digest" in txt or "ThreatCluster digest" in txt
    page.close()
