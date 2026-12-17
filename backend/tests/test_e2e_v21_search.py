"""v21 (agent 1): header search Enter and ranking, Back undoes a committed filter, unknown routes say "Nothing here.",
filter popover focus, sentence-case labels and the "Filters (n)" pill."""
from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api")
from test_e2e import base_url, browser, _open, _until, AXE_TAGS  # noqa: F401,E402

WIN = "?start=2025-11-28&end=2026-11-27"


def _url(page):
    """The address after the page has had a moment to run (time.sleep alone does not let Playwright see a pushState)."""
    page.wait_for_timeout(150)
    return page.evaluate("location.href")


def _page(browser, w=1280, h=900):
    p = browser.new_page(viewport={"width": w, "height": h})
    p.set_default_timeout(45_000)
    return p


def test_enter_without_a_highlighted_option_opens_the_best_result(base_url, browser):
    page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.fill("#find", "qilin")
    page.press("#find", "Enter")                       # no arrow key: Enter still opens the actor, not the 7th row
    _until(lambda: "#/actors/" in _url(page) and "qilin" in _url(page).lower(), 45)


def test_lockbit3_finds_lockbit_30_and_exact_actor_is_first(base_url, browser):
    page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.fill("#find", "lockbit3")
    page.wait_for_selector('#find-results [role="option"]:has-text("LockBit 3.0")')
    assert "LockBit 3.0" in page.locator('#find-results [role="option"]').first.inner_text()
    page.fill("#find", "qilin")
    _until(lambda: "Qilin" in page.locator('#find-results [role="option"]').first.inner_text()
           and "Ransomware actor" in page.locator('#find-results [role="option"]').first.inner_text(), 10)


def test_victim_typed_in_full_lists_its_claims(base_url, browser):
    page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.fill("#find", "Wolters Kluwer")
    page.wait_for_selector("#find-results .grp:has-text('Leak-site claims')")
    assert page.locator("#find-results [role='option']:has-text('Wolters Kluwer')").count() >= 1


def test_back_undoes_a_claims_filter(base_url, browser):
    page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    before = page.url
    pill = page.locator(".bub-controls button.filter-btn")
    page.locator(".bub-controls").evaluate("e => e.closest('.panel').scrollIntoView({block: 'start'})")
    pill.click()
    page.locator(".bub-pop fieldset").nth(0).locator("input[type=checkbox]").first.check()
    _until(lambda: "group=" in _url(page), 10)
    page.go_back()
    _until(lambda: _url(page) == before, 10)
    page.wait_for_selector('#main[aria-busy="false"] > *')
    assert page.locator(".bub-controls button.filter-btn").inner_text().strip() == "Filter"
    assert "overview" in page.url                      # Back stayed on the site


def test_unknown_page_and_crime_tab_say_nothing_here_with_links(base_url, browser):
    page = _page(browser)
    for hash_ in ("#/foo", "#/crime/nonsense"):
        _open(page, f"{base_url}/{hash_}{WIN}")
        assert page.locator("#main h1").inner_text() == "Nothing here."
        for name in ("Overview", "Actors", "Crime statistics", "Sources & pipeline"):
            assert page.locator("#main nav a", has_text=name).count() == 1, (hash_, name)
        assert page.get_by_role("button", name="Go back").count() == 1
    page.get_by_role("button", name="Go back").click()          # no history to go back to: Overview, or back where we were
    _until(lambda: "nonsense" not in _url(page) or page.locator("#main h1").inner_text() != "Nothing here.", 10)


def test_missing_actor_offers_the_parent_list(base_url, browser):
    page = _page(browser)
    _open(page, f"{base_url}/#/actors/actor:does-not-exist{WIN}")
    assert page.locator("#main h1").inner_text() == "Nothing here."
    assert page.locator("#main nav a", has_text="All actors").count() == 1
    assert page.get_by_role("button", name="Go back").count() == 1


def test_known_pages_still_render(base_url, browser):
    page = _page(browser)
    _open(page, f"{base_url}/#/crime/breaches{WIN}")
    assert page.locator("#main h1").inner_text() != "Nothing here."


def test_filter_popover_focus_labels_and_pill(base_url, browser):
    page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    pill = page.locator(".bub-controls button.filter-btn")
    page.locator(".bub-controls").evaluate("e => e.closest('.panel').scrollIntoView({block: 'start'})")
    pill.click()
    assert page.evaluate("document.activeElement.type") == "checkbox"                # focus is inside the popover
    assert page.evaluate("!!document.activeElement.closest('.bub-pop')")
    legends = page.locator(".bub-pop legend").all_inner_texts()
    assert legends and all(t[:1].isupper() for t in legends), legends
    page.locator(".bub-pop fieldset").nth(0).locator("input[type=checkbox]").first.check()
    _until(lambda: pill.inner_text().strip() == "Filters (1)", 10)
    assert pill.evaluate("e => getComputedStyle(e).whiteSpace") == "nowrap"
    assert page.locator(".bub-pop input[type=checkbox]").first.evaluate("e => parseFloat(getComputedStyle(e).borderRadius)") < 8
    page.keyboard.press("Escape")
    assert pill.get_attribute("aria-expanded") == "false"
    assert page.evaluate("document.activeElement.classList.contains('filter-btn')")   # Escape returns focus to the pill
