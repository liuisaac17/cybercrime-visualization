"""v20 browser tests for the Overview's "When claims appear" calendar and "Sectors by country" matrix, and the Crime
statistics "Where ransom payments went" flow chart. Each file starts its own server (fixtures come from test_e2e)."""
from __future__ import annotations

import re

import httpx
import pytest

from test_e2e import base_url, browser, _open, _until, AXE_TAGS  # noqa: F401

pw = pytest.importorskip("playwright.sync_api")
W = "?start=2025-11-28&end=2026-11-27"
SIZES = [{"width": 1440, "height": 900}, {"width": 375, "height": 812}]
IDS = ["desktop", "phone"]


def _panel(page, title):
    return page.locator("#main section.panel").filter(has=page.get_by_role("heading", name=title, exact=True))


def _matrix_needs_data(base_url):
    d = httpx.get(f"{base_url}/api/insights/matrix", params={"start": "2025-11-28", "end": "2026-11-27", "rows": 12, "cols": 10}).json()
    if not d["with_both"]:
        pytest.skip("no claim with both a sector and a country in the window")
    return d


def test_overview_calendar_panel_renders(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    _open(page, f"{base_url}/#/overview{W}")
    p = _panel(page, "When claims appear")
    assert p.count() == 1
    api = httpx.get(f"{base_url}/api/insights/calendar", params={"start": "2025-11-28", "end": "2026-11-27"}).json()
    svg = p.locator("svg[aria-label*='weekday']")
    assert svg.count() >= 1, "the calendar SVG should carry a summary label that names the busiest weekday"
    take = p.locator(".pat-take").inner_text()
    assert take.startswith("Weekends carried "), take
    assert f"{api['weekend_share'] * 100:.1f}%" in take          # every figure in the sentence is the server's
    assert re.search(r"The busiest weekday was \w+day, \d+\.\d a day; the quietest was \w+day, \d+\.\d\.", take), take
    assert p.locator(".hbar .track").count() == 7                       # the weekday profile
    # the Table twin lists weekdays then holidays under one set of columns
    p.get_by_role("button", name="Table: When claims appear").click()
    heads = [t.strip() for t in p.locator("[id$=-table] table th").all_inner_texts()]
    assert heads[:2] == ["Kind", "Day"] and "Mean or usual" in heads, heads
    kinds = p.locator("[id$=-table] table tbody tr td:first-child").all_inner_texts()
    assert kinds[:7] == ["Weekday"] * 7 and (not api["holidays"] or "Holiday" in kinds)
    assert not errors, errors
    page.close()


def test_overview_matrix_links_filter_the_claims_list(base_url, browser):
    _matrix_needs_data(base_url)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{W}")
    p = _panel(page, "Sectors by country")
    assert p.count() == 1
    assert "is the largest pairing" in p.locator(".pat-take").inner_text()
    link = p.locator("table.matrix td a").first
    href = link.get_attribute("href")
    assert "sector=" in href and "country=" in href, href
    link.click()
    _until(lambda: "sector=" in page.url and "country=" in page.url)
    status = page.locator(".claims-status")
    _until(lambda: "sector:" in status.inner_text().lower() and "country:" in status.inner_text().lower())
    page.close()


def test_overview_matrix_table_twin_is_long_form(base_url, browser):
    _matrix_needs_data(base_url)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{W}")
    p = _panel(page, "Sectors by country")
    p.get_by_role("button", name="Table: Sectors by country").click()
    heads = [t.strip() for t in p.locator("[id$=-table] table th").all_inner_texts()]
    assert [x.split("\n")[0].replace(" ▼", "").replace(" ▲", "") for x in heads] == ["Sector", "Country", "Claims", "Share of sector"], heads
    page.close()


def test_crypto_tab_shows_where_ransom_payments_went(base_url, browser):
    d = httpx.get(f"{base_url}/api/crime/payment-flows").json()
    if not d["loaded"]:
        pytest.skip("no ransom payments loaded")
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    _open(page, f"{base_url}/#/crime/crypto{W}")
    p = _panel(page, "Where ransom payments went")
    assert p.count() == 1
    note = p.locator(".takeaway").inner_text()
    assert "payments from" in note and "went to wallets with no family label" in note and "largest labelled family" in note, note
    assert p.locator("svg path").count() >= 1, "ribbons"
    p.get_by_role("button", name="Table: Where ransom payments went").click()
    heads = [t.split("\n")[0].replace(" ▼", "").replace(" ▲", "").strip() for t in p.locator("[id$=-table] table th").all_inner_texts()]
    assert heads == ["Family", "Year", "Payments", "USD"], heads
    assert p.locator("[id$=-table] table tbody tr").count() == len(d["links"])
    assert not errors, errors
    page.close()


@pytest.mark.parametrize("viewport", SIZES, ids=IDS)
def test_new_panels_have_no_sideways_overflow_or_axe_violations(base_url, browser, viewport):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport=viewport, bypass_csp=True)
    page = ctx.new_page()
    axe = axe_mod.Axe()
    found = {}
    for target in (f"#/overview{W}", f"#/crime/crypto{W}"):
        _open(page, f"{base_url}/{target}")
        assert page.evaluate("document.documentElement.scrollWidth") <= viewport["width"] + 1, f"{target} overflows sideways"
        res = axe.run(page, options=AXE_TAGS)
        for v in res.response["violations"]:
            found.setdefault(f"{target}: {v['id']} ({v['impact']})", [n["target"] for n in v["nodes"]][:3])
    ctx.close()
    assert not found, found
