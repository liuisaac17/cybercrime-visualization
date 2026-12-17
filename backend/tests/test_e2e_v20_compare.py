"""v20: the Compare page (two groups, two windows) and the Glossary page, in a real browser.

Each file starts its own server through the fixtures imported from test_e2e.
"""
import pytest

from test_e2e import base_url, browser, _open, _until, AXE_TAGS  # noqa: F401

WIN = "?start=2025-11-28&end=2026-11-27"
B_WIN = "&b_start=2024-11-28&b_end=2025-11-27"


def _page(browser, width=1440, height=900):
    ctx = browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.set_default_timeout(20_000)
    return ctx, page


def test_two_groups_render_both_columns_and_paired_bars(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}")
    page.wait_for_selector(".cmp-card")
    assert page.locator(".cmp-card").count() == 2
    names = page.locator(".cmp-card h2 a").all_inner_texts()
    assert len(names) == 2 and names[0] != names[1]
    for card in page.locator(".cmp-card").all():
        text = card.inner_text()
        assert "Claims in this window" in text and "Active over all data" in text
    # paired bars: an A bar and a B bar in each period, in two different fills
    assert page.locator(".cmp-chart svg rect.mk").count() >= 2
    fills = set(page.locator(".cmp-chart svg rect.mk").evaluate_all("els => els.map(e => e.getAttribute('fill'))"))
    assert fills == {"var(--k-actor)", "var(--ink-2)"}
    # the same data as a table, with a CSV button beside it
    sec = page.locator("section.panel", has=page.get_by_role("heading", name="Claims over time"))
    sec.get_by_role("button", name="Table: Claims over time").click()
    assert sec.locator("table th").count() == 3
    assert sec.get_by_role("button", name="Download Claims over time as CSV").count() == 1
    # two bar lists per heading
    assert page.get_by_role("heading", name=f"Top sectors, {names[0]}").count() == 1
    assert page.get_by_role("heading", name=f"Top sectors, {names[1]}").count() == 1
    assert page.get_by_role("heading", name="Claimed by both").count() == 1
    assert page.evaluate("document.documentElement.scrollWidth") <= 1441
    ctx.close()


def test_swap_exchanges_the_two_groups(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}")
    page.wait_for_selector(".cmp-card")
    a, b = page.locator("#cmp-a").input_value(), page.locator("#cmp-b").input_value()
    assert a != b
    page.get_by_role("button", name="Swap").click()
    _until(lambda: page.locator("#cmp-a").input_value() == b and page.locator("#cmp-b").input_value() == a)
    assert "a=" in page.url and "b=" in page.url
    # v21: the pickers are typed inputs over a datalist; a typed name changes the group and keeps the page working
    other = next(o for o in page.locator("#cmp-names option").evaluate_all("els => els.map(e => e.value)") if o not in (a, b))
    page.locator("#cmp-b").fill(other)
    page.locator("#cmp-b").dispatch_event("change")
    _until(lambda: page.locator("#cmp-b").input_value() == other)
    page.wait_for_selector(".cmp-card")
    assert page.locator(".cmp-card").count() == 2
    ctx.close()


def test_the_same_group_twice_asks_for_two_different_ones(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}&a=actor:qilin&b=actor:qilin")
    page.wait_for_selector(".cmp-msg")
    assert "Pick two different groups." in page.locator(".cmp-msg").inner_text()
    assert page.locator("#cmp-a").count() == 1 and page.locator("#cmp-b").count() == 1      # the pickers stay
    assert page.locator(".cmp-card").count() == 0
    ctx.close()


def test_two_windows_show_both_summaries(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}&mode=windows{B_WIN}")
    page.wait_for_selector(".cmp-card")
    cards = page.locator(".cmp-card")
    assert cards.count() == 2
    assert "28 Nov 2025" in cards.nth(0).inner_text() and "27 Nov 2026" in cards.nth(0).inner_text()
    assert "28 Nov 2024" in cards.nth(1).inner_text() and "27 Nov 2025" in cards.nth(1).inner_text()
    assert "Claims per day" in cards.nth(0).inner_text()
    assert page.locator("#cmp-bs").input_value() == "2024-11-28" and page.locator("#cmp-be").input_value() == "2025-11-27"
    for title in ("Groups", "Sectors", "Countries"):
        assert page.get_by_role("heading", name=title, exact=True).count() == 1
    assert page.locator(".cmp-pairs .pair").count() > 0
    # either a percentage or the reason there is none
    line = page.locator(".cmp-compar").inner_text()
    assert line.startswith("No percentage change is shown:") or "percentage changes are shown" in line
    sec = page.locator("section.panel", has=page.get_by_role("heading", name="Groups", exact=True))
    sec.get_by_role("button", name="Table: Groups").click()
    assert [t.strip().rstrip("\u25b2\u25bc").strip() for t in sec.locator("table th").all_inner_texts()] == ["Group", "A (28 Nov 2025 to 27 Nov 2026)", "B (the year before, 28 Nov 2024 to 27 Nov 2025)", "Change"]
    page.get_by_role("heading", name="New in A").wait_for()
    page.get_by_role("heading", name="Gone since B").wait_for()
    ctx.close()


def test_window_b_dates_validate_and_a_year_earlier_works(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}&mode=windows&b_start=2023-01-01&b_end=2023-06-30")
    page.wait_for_selector(".cmp-card")
    page.locator("#cmp-be").fill("2022-01-01")                       # before its own start: said so, nothing reloads
    page.locator("#cmp-be").dispatch_event("change")
    assert "before the start date" in page.locator("#cmp-err").inner_text()
    page.get_by_role("button", name="Use the same period a year earlier").click()
    _until(lambda: page.locator("#cmp-bs").input_value() == "2024-11-28" and page.locator("#cmp-be").input_value() == "2025-11-27")
    assert "b_start=2024-11-28" in page.url
    ctx.close()


def test_default_window_b_is_the_period_before(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}&mode=windows")
    page.wait_for_selector(".cmp-card")
    assert page.locator("#cmp-be").input_value() == "2025-11-27"      # the day before A starts
    ctx.close()


def test_glossary_filter_narrows_the_list_and_term_targets_an_entry(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/glossary{WIN}")
    total = page.locator(".gl-item dt").count()
    assert total >= 38
    assert page.locator("section.window").is_hidden()                  # no time window here
    page.get_by_label("Filter terms").fill("exploit")
    visible = page.locator(".gl-item:not([hidden]) dt").count()
    assert 0 < visible < total
    assert page.locator("#term-kev").is_visible() and page.locator("#term-epss").is_visible()
    page.get_by_label("Filter terms").fill("zzzzqq")
    assert page.locator(".gl-item:not([hidden])").count() == 0 and page.locator("#gl-none").is_visible()
    # a link to one term
    _open(page, f"{base_url}/#/glossary{WIN}&term=kev")
    assert page.locator("#term-kev").count() == 1
    _until(lambda: page.locator(".gl-item.gl-target #term-kev").count() == 1)
    assert page.evaluate("getComputedStyle(document.querySelector('.gl-item.gl-target')).outlineWidth") == "2px"
    assert page.evaluate("document.activeElement && document.activeElement.id") == "term-kev"
    # alphabetical
    names = [t.lower() for t in page.locator(".gl-item dt").all_inner_texts()]
    assert names == sorted(names)
    ctx.close()


def test_global_search_offers_the_glossary_term(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.locator("#find").fill("epss")
    opt = page.locator("#find-results [role='option']", has_text="Glossary: EPSS")
    opt.wait_for()
    assert opt.get_attribute("href").startswith("#/glossary") and "term=epss" in opt.get_attribute("href")
    opt.click()
    page.wait_for_selector("#term-epss")
    assert page.locator("#main h1").inner_text() == "Glossary"
    ctx.close()


@pytest.mark.parametrize("width,height", [(1440, 900), (375, 812)], ids=["desktop", "phone"])
@pytest.mark.parametrize("route", ["compare", "compare-windows", "glossary"])
def test_compare_and_glossary_have_no_accessibility_violations(base_url, browser, route, width, height):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx, page = _page(browser, width, height)
    url = {"compare": f"#/compare{WIN}", "compare-windows": f"#/compare{WIN}&mode=windows{B_WIN}", "glossary": f"#/glossary{WIN}&term=kev"}[route]
    _open(page, f"{base_url}/{url}")
    if route != "glossary":
        page.wait_for_selector(".cmp-card")
    page.wait_for_timeout(500)
    assert page.evaluate("document.documentElement.scrollWidth") <= width + 1
    res = axe_mod.Axe().run(page, options=AXE_TAGS)
    assert not res.response["violations"], [(v["id"], [n["target"] for n in v["nodes"]][:3]) for v in res.response["violations"]]
    ctx.close()
