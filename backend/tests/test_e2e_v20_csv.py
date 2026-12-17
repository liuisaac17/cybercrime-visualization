"""v20 CSV export: the CSV button on a panel's table, and Charts.toCSV. Each file starts its own server (fixtures from test_e2e)."""
from __future__ import annotations

import re

import pytest

from test_e2e import AXE_TAGS, _open, _until, base_url, browser  # noqa: F401

pytest.importorskip("playwright.sync_api")
WIN = "?start=2025-11-28&end=2026-11-27"


def test_overview_csv_download(base_url, browser):
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    panel = page.locator("section.panel", has=page.get_by_role("heading", name="Most active groups"))
    button = panel.get_by_role("button", name="Download Most active groups as CSV")
    assert button.count() == 1 and button.inner_text() == "CSV"
    # it is a plain button, not a part of the Chart | Table control
    assert button.evaluate("b => !b.closest('.seg')")
    with page.expect_download() as dl:
        button.click()
    d = dl.value
    assert re.fullmatch(r"cybercrime-overview-most-active-groups-2025-11-28-to-2026-11-27\.csv", d.suggested_filename), d.suggested_filename
    raw = open(d.path(), "rb").read()
    assert raw.startswith(b"\xef\xbb\xbf"), "UTF-8 byte order mark"
    text = raw.decode("utf-8-sig")
    assert "\r\n" in text and text.endswith("\r\n")
    lines = text.split("\r\n")[:-1]
    assert lines[0] == "Group,Claims,Previous period,Share,First in window,Last"
    assert len(lines) > 1
    first = lines[1].split(",")
    assert re.fullmatch(r"\d+", first[1]), f"claims should be a plain number: {first}"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", first[-2]), f"dates stay ISO: {first}"
    ctx.close()


def test_to_csv_escaping(base_url, browser):
    ctx = browser.new_context()
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    out = page.evaluate("""() => Charts.toCSV(
        [{key: 'a', label: 'Text'}, {key: 'n', label: 'Number'}, {key: 'r', label: 'Shown', render: (r) => { const s = document.createElement('b'); s.textContent = r.a + '!'; return s; }}],
        [{a: '=1+1', n: 1234.5}, {a: 'a,b', n: -3}, {a: 'he said "x"', n: null}, {a: '-3', n: 0}, {a: '@x', n: 2}, {a: 'two\\nlines', n: 3}])""")
    lines = out.split("\r\n")
    assert lines[0] == "Text,Number,Shown"
    assert lines[1] == "'=1+1,1234.5,'=1+1!"
    assert lines[2] == '"a,b",-3,"a,b!"'
    assert lines[3] == '"he said ""x""",,"he said ""x""!"'
    assert lines[4] == "'-3,0,'-3!"
    assert lines[5] == "'@x,2,'@x!"
    assert lines[6] == '"two\nlines",3,"two\nlines!"'
    assert out.endswith("\r\n")
    ctx.close()


def test_overview_with_csv_button_is_axe_clean(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.locator(".csv-btn").count() >= 1
    bad = [(v["id"], [n["target"] for n in v["nodes"]][:3]) for v in axe_mod.Axe().run(page, options=AXE_TAGS).response["violations"]
           if v["impact"] in ("serious", "critical")]
    ctx.close()
    assert not bad, bad
