"""v21 agent 4: Overview, Actors, Compare, Watchlist and Glossary fixes, in a real browser.

Every figure asserted is read from the API of the server the fixtures start (nothing is typed in from the data).
"""
from __future__ import annotations

import re

import httpx
import pytest

pytest.importorskip("playwright.sync_api")
from test_e2e import base_url, browser, _open, _until, AXE_TAGS  # noqa: F401,E402

WIN = "?start=2025-11-28&end=2026-11-27"
DATES = {"start": "2025-11-28", "end": "2026-11-27"}


def _page(browser, width=1440, height=900):
    ctx = browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.set_default_timeout(20_000)
    return ctx, page


def _num(text):
    return int(text.replace(",", ""))


# ---------------------------------------------------------------- glossary terms
def test_term_links_and_glossary_intro(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.wait_for_selector("#bluf-h")
    assert page.evaluate("App.term('kev', 'KEV').outerHTML") == '<a class="term" href="#/glossary?term=kev" title="What this means">KEV</a>'
    bluf = page.locator("#bluf-h a.term")
    assert bluf.get_attribute("href") == "#/glossary?term=bluf" and bluf.inner_text() == "Bottom line up front"
    assert page.get_by_role("heading", name="Bottom line up front").count() == 1
    tlp = page.locator(".tlp a.term")
    assert tlp.get_attribute("href") == "#/glossary?term=tlp" and tlp.inner_text() == "TLP:CLEAR"
    tlp.click()
    page.wait_for_selector(".gl-item.gl-target")
    assert page.locator(".gl-item.gl-target dt").inner_text() == "TLP"
    assert page.locator(".gl-intro").inner_text() == "Terms used on this dashboard. Linked words on other pages open their entry here."
    ctx.close()


def test_actor_profile_links_kev_epss_and_ioc_to_the_glossary(base_url, browser):
    ctx, page = _page(browser)
    actor = next(r["id"] for r in httpx.get(f"{base_url}/api/actors/top", params={**DATES, "limit": 30}).json()
                 if httpx.get(f"{base_url}/api/actors/{r['id']}", params=DATES).json()["cves"])
    _open(page, f"{base_url}/#/actors/{actor}{WIN}")
    page.get_by_role("heading", name="Vulnerabilities exploited").wait_for()
    hrefs = set(page.locator("main a.term").evaluate_all("els => els.map(e => e.getAttribute('href'))"))
    assert {"#/glossary?term=kev", "#/glossary?term=epss", "#/glossary?term=ioc"} <= hrefs, hrefs
    ctx.close()


# ---------------------------------------------------------------- overview claims, Watch, layout
def _claims_panel(page):
    return page.locator("section.panel", has=page.get_by_role("heading", name="Claims", exact=True))


def test_claims_status_says_filters_apply_to_the_table_only_and_watch_prefills(base_url, browser):
    ctx, page = _page(browser)
    ov = httpx.get(f"{base_url}/api/countries", params=DATES).json()["rows"][0]
    _open(page, f"{base_url}/#/overview{WIN}&country={ov['a2']}")
    panel = _claims_panel(page)
    panel.locator("tbody tr").first.wait_for()
    assert "Filters apply to the claims table only." in panel.locator(".claims-status").inner_text()
    assert page.locator(".claims-status", has_text="Country:").count() == 1                 # sentence-case group label
    first = panel.locator("tbody tr").first
    victim = first.locator("td").nth(1).inner_text().strip()
    btn = first.get_by_role("button", name=re.compile(r"^Watch \S"))
    assert btn.get_attribute("aria-label").startswith("Watch ") and victim.split(" ")[0] in btn.get_attribute("aria-label")
    # the CSV of the table has no Watch column
    assert panel.get_by_role("button", name="Download Claims as CSV").count() == 1
    name = btn.get_attribute("aria-label")[len("Watch "):]
    before = httpx.get(f"{base_url}/api/watchlist").json()["terms"]
    btn.click()
    page.wait_for_selector("#wl-term")
    assert "term=" in page.url and page.locator("#wl-term").input_value() == name
    # the focus lands on the Watch button once the term has been checked (or on the field if it is already watched); nothing is submitted
    _until(lambda: page.evaluate("document.activeElement.type") == "submit" or page.evaluate("document.activeElement.id") == "wl-term", 10)
    assert httpx.get(f"{base_url}/api/watchlist").json()["terms"] == before
    ctx.close()


def test_watch_buttons_are_gone_when_victim_names_are_hidden(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.evaluate("localStorage.setItem('victim-names', 'hide')")
    page.reload()
    panel = _claims_panel(page)
    panel.locator("tbody tr").first.wait_for()
    assert panel.get_by_role("button", name=re.compile(r"^Watch \S")).count() == 0
    assert "Watch" not in panel.locator("thead").inner_text()
    ctx.close()


def test_overview_grid_has_no_large_empty_block(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/overview{WIN}")
    page.get_by_role("heading", name="Most active groups").wait_for()
    page.wait_for_timeout(800)
    gaps = page.evaluate("""() => { const items = [...document.querySelectorAll('main .grid > section.panel')].map(e => e.getBoundingClientRect()).filter(r => r.height > 0);
      const out = []; for (const r of items) { const rowBottom = Math.max(...items.filter(o => Math.abs(o.top - r.top) < 3).map(o => o.bottom)); out.push(rowBottom - r.bottom); }
      return out; }""")
    assert max(gaps) <= 120, gaps
    ctx.close()


# ---------------------------------------------------------------- actors list
def test_actors_list_starts_with_active_actors_and_pages(base_url, browser):
    ctx, page = _page(browser)
    api = httpx.get(f"{base_url}/api/actors", params=DATES).json()
    active = sum(1 for r in api["rows"] if r["claims"] > 0)
    _open(page, f"{base_url}/#/actors{WIN}")
    page.wait_for_selector("#main .scroll tbody tr")
    status = page.locator(".claims-status").inner_text()
    assert f"Showing {active:,} of {api['total']:,} actors" in status and "Show all" in status, status
    rows = page.locator("#main .act-rows tbody tr")
    assert rows.count() == active and page.locator("#main .act-rows tbody tr:visible").count() == 50
    # one tab stop per row: the name link; the row itself is not focusable
    assert page.locator("#main .act-rows tbody tr[tabindex]").count() == 0
    assert page.locator("#main .act-rows th").all_inner_texts().count("Needs review") == 1 and "Check" not in page.locator("#main .act-rows thead").inner_text()
    assert "Dot:" in page.locator(".act-key").inner_text()
    page.get_by_role("button", name="Show 50 more").click()
    assert page.locator("#main .act-rows tbody tr:visible").count() == min(100, active)
    page.get_by_role("button", name=re.compile(r"^Show all [\d,]+$")).click()
    assert page.locator("#main .act-rows tbody tr:visible").count() == active
    # Show all (the list) adds the actors without claims in the window
    page.locator(".claims-status").get_by_role("button", name="Show all").click()
    _until(lambda: f"Showing {api['total']:,} of {api['total']:,} actors" in page.locator(".claims-status").inner_text(), 10)
    assert "all=1" in page.url
    ctx.close()


def test_actors_count_explanation_matches_the_pipeline_figure(base_url, browser):
    ctx, page = _page(browser)
    total = httpx.get(f"{base_url}/api/actors", params=DATES).json()["total"]
    stage = next((r for r in httpx.get(f"{base_url}/api/pipeline").json() if r["stage"] == "resolve-actors"), None)
    _open(page, f"{base_url}/#/actors{WIN}")
    page.wait_for_selector(".act-count")
    text = page.locator(".act-count").inner_text()
    assert text.startswith(f"{total:,} actors after entity resolution.")
    if stage and stage["stats"]["actors"] != total:
        assert f"The Sources page counts {stage['stats']['actors']:,}" in text and "malware" in text
    ctx.close()


def test_actors_sort_orders_every_match_not_only_the_listed_page(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/actors{WIN}&all=1")
    page.wait_for_selector("#main .act-rows tbody tr")
    page.locator("#main .act-rows thead button", has_text="Actor").click()
    names = page.locator("#main .act-rows tbody tr:visible td:first-child").all_inner_texts()
    assert len(names) == 50
    allnames = page.locator("#main .act-rows tbody tr td:first-child").all_inner_texts()
    key = lambda t: t.strip().lower()
    assert [key(n) for n in names] == [key(n) for n in sorted(allnames, key=key, reverse=False)][:50] or [key(n) for n in names] == [key(n) for n in sorted(allnames, key=key, reverse=True)][:50]
    ctx.close()


# ---------------------------------------------------------------- actor profile
def test_profile_status_chip_sector_caption_and_found_dialog(base_url, browser):
    ctx, page = _page(browser)
    top = httpx.get(f"{base_url}/api/actors/top", params={**DATES, "limit": 1}).json()[0]["id"]
    sec = httpx.get(f"{base_url}/api/sectors", params={**DATES, "actor": top}).json()
    _open(page, f"{base_url}/#/actors/{top}{WIN}")
    chip = page.locator(".profile-title .ll-chip")
    chip.wait_for()
    assert chip.inner_text() in ("New", "Active", "Quiet", "Gone")
    assert page.locator(".facts dt", has_text="last claim").count() == 1
    panel = page.locator("section.panel", has=page.get_by_role("heading", name="Victim sectors"))
    assert f"Where the sector is known ({sec['with_sector']:,} of {sec['total']:,} claims)." in panel.inner_text()
    btn = page.get_by_role("button", name=re.compile(r"^What was found in "))
    if btn.count():
        assert page.get_by_role("button", name=re.compile(r"^Extraction")).count() == 0
        btn.first.click()
        page.wait_for_selector("#dlg[open]")
        body = page.locator("#dlg-body").inner_text()
        assert "actor:" not in body and re.search(r"^Actor: \S", body, re.M), body
    ctx.close()


def _ransom_actor(base_url):
    for r in httpx.get(f"{base_url}/api/actors", params=DATES).json()["rows"]:
        a = httpx.get(f"{base_url}/api/actors/{r['id']}", params=DATES).json()
        if len(a["wallets"]) > 12 and (a.get("crime") or {}).get("payments_by_year"):
            return a
    pytest.skip("no actor with more than 12 wallets and a payment history in this database")


def test_ransom_lead_wallets_panel_and_empty_claims_chart(base_url, browser):
    a = _ransom_actor(base_url)
    pby = a["crime"]["payments_by_year"]
    n, usd = sum(y["payments"] for y in pby), sum(y["usd"] for y in pby)
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/actors/{a['id']}{WIN}")
    lead = page.locator(".ransom-lead")
    lead.wait_for()
    text = lead.inner_text()
    assert f"in {n:,} payments to {len(a['wallets']):,} wallets, {pby[0]['year']}\u2013{pby[-1]['year']} (a floor: reported wallets only)." in text, text
    m = re.match(r"\$([\d.]+) (million|billion)", text)
    assert m, text
    assert abs(float(m.group(1)) * (1e6 if m.group(2) == "million" else 1e9) - usd) <= usd * 0.01
    panel = page.locator("section.panel", has=page.get_by_role("heading", name="Wallets and payments"))
    assert "span-12" in panel.get_attribute("class")
    assert panel.locator("tbody tr:visible").count() == 10 and panel.locator("tbody tr").count() == len(a["wallets"])
    link = panel.locator("tbody tr a.wa").first
    full = link.get_attribute("title")
    assert full.startswith(("bc1", "1", "3", "0x")) and link.inner_text().replace("\n", "") == full
    assert len(full) > 20
    # the wallets panel sits below the payments chart
    ypay = page.get_by_role("heading", name="Ransom payments by year").bounding_box()["y"]
    assert panel.bounding_box()["y"] > ypay
    panel.get_by_role("button", name=f"Show all {len(a['wallets']):,}").click()
    assert panel.locator("tbody tr:visible").count() == len(a["wallets"])
    if a["claims"] == 0:                                                                       # the window holds none of its claims
        assert page.get_by_role("heading", name="Claims over time").count() == 0
        assert "fall outside the window" in page.locator("main .callout").first.inner_text()
    ctx.close()


# ---------------------------------------------------------------- compare
def test_group_cards_say_who_grew_and_pickers_are_typed(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}")
    page.wait_for_selector(".cmp-card")
    a, b = page.locator("#cmp-a").input_value(), page.locator("#cmp-b").input_value()
    d = httpx.get(f"{base_url}/api/insights/compare", params={**DATES, "a": a_id(page, "cmp-a"), "b": a_id(page, "cmp-b")}).json()
    for card, g in zip(page.locator(".cmp-card").all(), d["groups"]):
        p = g["prior"]
        text = card.inner_text()
        assert f"Previous {p['days']:,} days" in text
        assert f"{p['claims']:,} to {g['claims']:,}" in text
        if p["change"] is not None:
            assert f"{'+' if p['change'] > 0 else ''}{round(p['change'] * 100)}%" in text
    # every actor is listed, the ones without claims in the window marked
    opts = page.locator("#cmp-names option").evaluate_all("els => els.map(e => [e.value, e.label])")
    actors = [r for r in httpx.get(f"{base_url}/api/actors", params=DATES).json()["rows"] if r["kind"] != "malware"]
    assert len(opts) == len(actors)
    assert sum(1 for _, label in opts if label == "no claims in this window") == sum(1 for r in actors if r["claims"] == 0) > 0
    # a name that is not a group is refused under the field
    page.locator("#cmp-b").fill("Not a real group")
    page.locator("#cmp-b").dispatch_event("change")
    assert page.locator("#cmp-b").get_attribute("aria-invalid") == "true"
    assert "There is no group called Not a real group" in page.locator("#cmp-b-err").inner_text()
    assert page.locator("#cmp-b").get_attribute("aria-describedby") == "cmp-b-err"
    # a zero-claim group can be picked and compared
    quiet = next(r for r in actors if r["claims"] == 0)
    page.locator("#cmp-b").fill(quiet["name"])
    page.locator("#cmp-b").dispatch_event("change")
    _until(lambda: page.locator(".cmp-card").count() == 2 and quiet["name"] in page.locator(".cmp-card").nth(1).inner_text(), 10)
    ctx.close()


def a_id(page, field):
    """The actor id behind a picker's text: the page keeps it in the address."""
    key = "a" if field == "cmp-a" else "b"
    m = re.search(rf"[?&]{key}=([^&]+)", page.url)
    if m:
        from urllib.parse import unquote
        return unquote(m.group(1))
    name = page.locator(f"#{field}").input_value()
    return next(r["id"] for r in httpx.get(page.url.split("#")[0] + "api/actors").json()["rows"] if r["name"] == name)


def test_compare_prior_in_the_api(base_url):
    r = httpx.get(f"{base_url}/api/insights/compare", params={**DATES, "a": "actor:qilin", "b": "actor:akira"}).json()
    for g in r["groups"]:
        p = g["prior"]
        assert p["start"] == "2024-11-28" and p["end"] == "2025-11-27" and p["days"] == 365
        assert isinstance(p["claims"], int) and p["comparable"] in (True, False)
        if p["change"] is not None:
            assert p["comparable"] and p["claims"] >= 20 and abs(p["change"] - (g["claims"] - p["claims"]) / p["claims"]) < 1e-3
    # no earlier period in the data: no prior
    early = httpx.get(f"{base_url}/api/insights/compare", params={"start": "2000-01-01", "end": "2000-12-31", "a": "actor:qilin", "b": "actor:akira"}).json()
    assert all(g["prior"] is None for g in early["groups"])


def test_two_windows_name_their_periods_and_print_the_change(base_url, browser):
    ctx, page = _page(browser)
    _open(page, f"{base_url}/#/compare{WIN}&mode=windows&b_start=2024-11-28&b_end=2025-11-27")
    page.wait_for_selector(".cmp-pairs")
    key = page.locator(".cmp-key").first.inner_text()
    assert "A: 28 Nov 2025 to 27 Nov 2026" in key and "B: the year before, 28 Nov 2024 to 27 Nov 2025" in key
    d = httpx.get(f"{base_url}/api/insights/compare-windows", params={**DATES, "b_start": "2024-11-28", "b_end": "2025-11-27"}).json()
    shown = [t for t in page.locator(".cmp-pairs .ch").all_inner_texts() if t]
    want = [r for r in d["groups"] if r["change"] is not None]
    if d["comparable"] and want:
        assert shown and f"{'+' if want[0]['change'] > 0 else ''}{round(want[0]['change'] * 100)}%" in shown
    else:
        assert shown == []
    ctx.close()


# ---------------------------------------------------------------- axe
@pytest.mark.parametrize("path", ["actors", "compare", "glossary"])
def test_new_markup_passes_axe(base_url, browser, path):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    _open(page, f"{base_url}/#/{path}{WIN}")
    page.wait_for_timeout(600)
    res = axe_mod.Axe().run(page, context="main", options=AXE_TAGS)
    assert not res.response["violations"], [(v["id"], [n["target"] for n in v["nodes"]][:3]) for v in res.response["violations"]]
    ctx.close()


def test_profile_kev_header_and_epss_not_loaded_wording(base_url, browser):
    ctx, page = _page(browser)
    actor = next(r["id"] for r in httpx.get(f"{base_url}/api/actors/top", params={**DATES, "limit": 30}).json()
                 if httpx.get(f"{base_url}/api/actors/{r['id']}", params=DATES).json()["cves"])
    _open(page, f"{base_url}/#/actors/{actor}{WIN}")
    panel = page.locator("section.panel", has=page.get_by_role("heading", name="Vulnerabilities exploited"))
    panel.locator("th").first.wait_for()
    heads = panel.locator("thead").inner_text()
    assert "Known ransomware use" in heads and "CISA ransomware flag" not in heads and "Exploit probability (EPSS)" in heads
    assert "Known" not in " ".join(panel.locator("tbody td .tag").all_inner_texts()).replace("Not known", "")
    # EPSS dataset not loaded: the column goes and one line says so
    page.route("**/api/crime/exploited**", lambda r: r.fulfill(json={"loaded": {"cisa-kev": True}, "epss": None, "by_year": [], "by_month": [], "recent": [], "top_vendors": [], "top_vendors_all": [], "sources": [], "caveats": [], "window": {}, "fetch_hint": None}))
    page.route(f"**/api/actors/{actor}?**", lambda r: r.fulfill(json={**r.fetch().json(), "cves": [{**c, "epss": None, "epss_percentile": None} for c in r.fetch().json()["cves"]]}))
    page.reload()
    panel = page.locator("section.panel", has=page.get_by_role("heading", name="Vulnerabilities exploited"))
    panel.locator("th").first.wait_for()
    assert "Exploit probability" not in panel.locator("thead").inner_text() and "not scored" not in panel.inner_text()
    assert "Exploit probabilities (EPSS) are not in this build; see Sources & pipeline." in panel.inner_text()
    ctx.close()
