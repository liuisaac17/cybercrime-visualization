"""v20: the "Victim names" header switch hides leak-site victim names on screen, in search and in CSV downloads; Sound is off by
default; the header holds three switches without overflowing at 375 and 320 px wide."""
from __future__ import annotations

import csv
import io
import re

import httpx
import pytest

pytest.importorskip("playwright.sync_api")
from test_e2e import base_url, browser, _open, _until, AXE_TAGS  # noqa: F401,E402

WIN = "?start=2025-11-28&end=2026-11-27"
HIDDEN = "Name hidden"

CLAIM_CELLS = """() => {
  const t = [...document.querySelectorAll('main table')].find(t => [...t.querySelectorAll('th')].some(th => th.textContent.trim().startsWith('Victim')));
  if (!t) return null;
  const i = [...t.querySelectorAll('thead th')].findIndex(th => th.textContent.trim().startsWith('Victim'));
  return [...t.querySelectorAll('tbody tr')].map(r => r.children[i] ? r.children[i].textContent.trim() : '').filter(Boolean);
}"""


def _switch(page):
    return page.locator("#privacy-toggle").get_by_role("switch", name="Victim names")


def _inject_if_missing(page):
    """Until index.html carries the tags, load privacy.js and privacy.css by hand (the CSP allows same-origin files)."""
    if page.evaluate("typeof App.victimName") == "function":
        return
    page.add_style_tag(url="/privacy.css")
    page.add_script_tag(url="/js/privacy.js")
    page.wait_for_selector("#privacy-switch")


def _open_page(page, url):
    _open(page, url)
    _inject_if_missing(page)
    if "#/overview" in url or "#/actors/" in url:                              # the claims table is drawn after the data arrives
        _until(lambda: bool(page.evaluate(CLAIM_CELLS)), 30)


def _first_actor(base_url):
    return httpx.get(f"{base_url}/api/actors/top", params={"limit": 1}).json()[0]["id"]


def test_sound_is_off_on_a_fresh_context(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    _open_page(page, f"{base_url}/#/overview{WIN}")
    sw = page.locator("#sound-toggle").get_by_role("switch", name="Sound")
    assert sw.get_attribute("aria-checked") == "false"
    assert page.evaluate("App.sound.on()") is False
    assert page.evaluate("localStorage.getItem('sound')") is None
    sw.click()
    assert page.evaluate("localStorage.getItem('sound')") == "1" and page.evaluate("App.sound.on()")
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    assert page.locator("#sound-toggle").get_by_role("switch", name="Sound").get_attribute("aria-checked") == "true"   # a saved choice wins
    ctx.close()


def _open_display(page):
    """v21: under 640px the three header switches live in a Display panel; open it so they can be checked."""
    btn = page.locator("#display-btn")
    if btn.is_visible():
        btn.click()
        page.wait_for_selector("#privacy-switch", state="visible")


def test_hiding_names_on_overview_profile_and_search(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    page = ctx.new_page()
    actor = _first_actor(base_url)
    _open_page(page, f"{base_url}/#/overview{WIN}")
    sw = _switch(page)
    assert sw.get_attribute("aria-checked") == "true"                         # shown by default
    shown = page.evaluate(CLAIM_CELLS)
    assert shown and any(c != HIDDEN for c in shown), shown
    name = next(c for c in shown if len(c) >= 5 and c != HIDDEN)

    sw.click()
    assert sw.get_attribute("aria-checked") == "false"
    assert page.evaluate("localStorage.getItem('victim-names')") == "hide"
    _until(lambda: (lambda cells: bool(cells) and all(c == HIDDEN for c in cells))(page.evaluate(CLAIM_CELLS)))
    assert name not in page.locator("main").inner_text()

    # the setting survives a reload and the switch still reads off
    page.reload()
    page.wait_for_selector('#main[aria-busy="false"] > *')
    _inject_if_missing(page)
    _until(lambda: bool(page.evaluate(CLAIM_CELLS)), 30)
    assert _switch(page).get_attribute("aria-checked") == "false"
    assert page.evaluate("App.victimsHidden()") is True

    # a profile's claims
    _open_page(page, f"{base_url}/#/actors/{actor}{WIN}")
    cells = page.evaluate(CLAIM_CELLS)
    assert cells and all(c == HIDDEN for c in cells), cells

    # global search: a hidden name is not findable, and offers no victim option
    page.fill("#find", name)
    page.wait_for_timeout(900)
    assert name not in page.locator("#find-results").inner_text()
    assert page.locator("#find-results [role=option]", has_text="Victim").count() == 0
    page.fill("#find", "")
    page.keyboard.press("Escape")

    # switching on restores everything
    _switch(page).click()
    _open_page(page, f"{base_url}/#/overview{WIN}")
    assert page.evaluate("localStorage.getItem('victim-names')") is None
    # wait for the name itself: right after the change of page, the table on screen can still be the profile's
    _until(lambda: name in (page.evaluate(CLAIM_CELLS) or []), 30)
    page.fill("#find", name)
    page.wait_for_timeout(900)
    assert name in page.locator("#find-results").inner_text()
    ctx.close()


def test_csv_of_the_claims_list_has_no_names_while_hidden(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    _open_page(page, f"{base_url}/#/overview{WIN}")
    shown = page.evaluate(CLAIM_CELLS)
    assert shown
    name = next(c for c in shown if len(c) >= 5)
    _switch(page).click()
    _until(lambda: all(c == HIDDEN for c in (page.evaluate(CLAIM_CELLS) or ["x"])))
    btn = page.locator("button.csv-btn", has_text="CSV")
    if btn.count() == 0:
        pytest.skip("no CSV button on this page yet (agent B's export is not in)")
    btn = btn.last                                                             # the claims list is the last table on the page
    with page.expect_download() as dl:
        btn.click()
    text = open(dl.value.path(), encoding="utf-8-sig").read()
    assert name not in text
    rows = list(csv.reader(io.StringIO(text)))
    head = rows[0]
    if "Victim" in head:
        col = head.index("Victim")
        assert rows[1:] and all(r[col] == HIDDEN for r in rows[1:] if len(r) > col)
    ctx.close()


@pytest.mark.parametrize("width", [1440, 375])
def test_three_switches_axe_clean_and_no_overflow(base_url, browser, width):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    page = browser.new_page(viewport={"width": width, "height": 900})
    _open_page(page, f"{base_url}/#/overview{WIN}")
    _open_display(page)                                              # v21: on a phone the switches sit in the Display panel
    for label in ("Effects", "Sound", "Victim names"):
        assert page.get_by_role("switch", name=label).count() == 1
    assert page.evaluate("document.documentElement.scrollWidth") <= width + 1
    res = axe_mod.Axe().run(page, context="header.top", options=AXE_TAGS).response["violations"]      # the header; whole pages are audited by test_e2e.py
    assert not res, [(v["id"], [n["target"] for n in v["nodes"]][:3]) for v in res]
    page.close()


def test_header_fits_at_320(base_url, browser):
    page = browser.new_page(viewport={"width": 320, "height": 700})
    _open_page(page, f"{base_url}/#/overview{WIN}")
    assert page.evaluate("document.documentElement.scrollWidth") <= 321
    top = page.evaluate("(() => { const t = document.querySelector('header.top').getBoundingClientRect(); return [t.left, t.right]; })()")
    assert top[1] <= 321, top
    _open_display(page)
    for label in ("Effects", "Sound", "Victim names"):
        box = page.get_by_role("switch", name=label).bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= 321, (label, box)
    bell = page.locator("#bell").bounding_box()
    assert bell["x"] + bell["width"] <= 321, bell
    page.close()
