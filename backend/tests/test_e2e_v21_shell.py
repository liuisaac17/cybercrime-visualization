"""v21 shell: opaque context bar with a correct section name, "On this page" menu, What's new strip only on Overview and News,
phone header (collapsed window card, Display menu), freshness line, data charge popover, data notes box, hero caption on the first screen."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_e2e import base_url, browser, _open, _until, AXE_TAGS  # noqa: F401,E402

WIN = "?start=2025-11-28&end=2026-11-27"
PHONE = {"width": 375, "height": 812}


def _scroll_past_window(page):
    page.evaluate("window.scrollTo(0, document.querySelector('section.window').getBoundingClientRect().bottom + scrollY + 300)")
    page.wait_for_selector("#ctxbar.show")


def test_context_bar_is_opaque_with_a_band_and_a_section_name(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    _scroll_past_window(page)
    bg = page.evaluate("getComputedStyle(document.getElementById('ctxbar')).backgroundColor")
    alpha = float(bg.split(",")[3].strip(" )")) if bg.startswith("rgba") else 1.0
    assert alpha >= 0.96, bg
    assert float(page.evaluate("document.querySelector('.ctx-pour').getBoundingClientRect().height")) <= 4.5
    assert page.inner_text("#ctx-sec").strip()
    assert ", " in page.inner_text("#ctx-win") and " ," not in page.inner_text("#ctx-win")
    assert page.evaluate("getComputedStyle(document.getElementById('ctx-win')).fontVariantNumeric") == "normal"
    page.close()


def test_on_this_page_jumps_and_focuses_the_heading(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    _scroll_past_window(page)
    btn = page.locator("#ctx-menu-btn")
    assert btn.is_visible() and btn.get_attribute("aria-expanded") == "false"
    btn.press("Enter")
    assert btn.get_attribute("aria-expanded") == "true"
    items = page.locator("#ctx-menu-list [role=menuitem]")
    assert items.count() >= 4
    page.keyboard.press("ArrowDown")
    title = page.evaluate("document.activeElement.textContent")
    page.keyboard.press("Escape")
    assert btn.get_attribute("aria-expanded") == "false" and page.evaluate("document.activeElement.id") == "ctx-menu-btn"
    btn.click()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.tagName") == "H2"
    assert title.strip()
    page.close()


def test_strip_only_on_overview_and_news(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/actors{WIN}")
    page.wait_for_timeout(1500)
    assert not page.locator("#promo").is_visible()
    page.close()


def test_phone_window_card_and_display_menu(base_url, browser):
    ctx = browser.new_context(viewport=PHONE)
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    assert "28 Nov 2025 to 27 Nov 2026, 365 days" in page.inner_text("#window-phone-line")
    assert not page.locator("#presets").is_visible()
    page.click("#window-change")
    assert page.locator("#presets").is_visible() and page.get_attribute("#window-change", "aria-expanded") == "true"
    assert page.get_attribute("#find", "placeholder") == "Search"
    assert not page.locator("#fx-switch").is_visible()
    page.click("#display-btn")
    for name in ("Effects", "Sound", "Victim names"):
        assert page.get_by_role("switch", name=name).is_visible()
        assert page.locator(".display-panel .switch-label", has_text=name).is_visible()
    page.keyboard.press("Escape")
    assert not page.locator("#fx-switch").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth") <= 376
    ctx.close()


def test_freshness_line_data_charge_and_notes(base_url, browser):
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    _open(page, f"{base_url}/#/overview{WIN}")
    assert page.inner_text("#presets-note").startswith("Presets count back from the newest data, ")
    charge = page.locator("#side-charge button.charge")
    charge.focus()
    page.keyboard.press("Tab")
    page.keyboard.press("Shift+Tab")
    page.wait_for_selector(".charge-pop.show")
    assert "Data charge" in page.inner_text(".charge-pop")
    page.keyboard.press("Escape")
    assert not page.locator(".charge-pop.show").count()
    box = page.locator("details.data-notes-box")
    assert box.get_attribute("open") is None
    assert page.locator(".data-key li").count() == 3 and page.locator(".data-key li").first.is_visible()
    assert not page.locator("#dn-data").is_visible()
    box.locator("summary").click()
    assert page.locator("#dn-data").is_visible()
    page.close()


@pytest.mark.parametrize("viewport", [{"width": 1440, "height": 900}, PHONE], ids=["desktop", "phone"])
def test_hero_caption_on_the_first_screen(base_url, browser, viewport):
    ctx = browser.new_context(viewport=viewport)
    page = ctx.new_page()
    _open(page, f"{base_url}/#/overview{WIN}")
    page.wait_for_timeout(800)
    r = page.evaluate("(() => { const a = document.querySelector('.hero-line').getBoundingClientRect(), n = document.querySelector('.hero-num').getBoundingClientRect(), o = document.querySelector('.hero-obj').getBoundingClientRect(); return [a.bottom, a.top - n.bottom, o.top - a.bottom]; })()")
    assert r[0] <= viewport["height"], r
    assert r[2] >= 0, r                                # the ribbon is under the caption
    ctx.close()
