"""v21 charts and tables: roving tabindex, narrow panel heads, hbar labels, CSV dashes, axis size, bubble ticks, flows labels.
Each file starts its own server (fixtures from test_e2e)."""
from __future__ import annotations

from pathlib import Path

import pytest

from test_e2e import AXE_TAGS, _open, _until, base_url, browser  # noqa: F401

pytest.importorskip("playwright.sync_api")
WIN = "?start=2025-11-28&end=2026-11-27"
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"

# a sandbox box on the page, so the shared chart functions can be called with synthetic data (the data stays inside the test)
MAKE_BOX = """(w) => { const d = document.createElement('div'); d.id = 'v21-box'; d.style.cssText = `width:${w}px;position:relative;`;
    document.body.prepend(d); return true; }"""


def _page(browser, base_url, path="overview", w=1440, h=900):
    ctx = browser.new_context(viewport={"width": w, "height": h})
    page = ctx.new_page()
    _open(page, f"{base_url}/#/{path}{WIN}")
    return ctx, page


def test_time_chart_is_one_tab_stop_and_arrows_move(base_url, browser):
    ctx, page = _page(browser, base_url)
    n = page.evaluate("""() => { const s = [...document.querySelectorAll('#main .chart svg')].find(x => x.querySelector('rect.hit'));
        s.id = 'v21-chart'; return s.querySelectorAll('rect.hit').length; }""")
    assert n > 10
    stops = lambda: page.evaluate("() => document.querySelectorAll('#v21-chart rect.hit[tabindex=\"0\"]').length")
    assert stops() == 1, "the whole chart is one tab stop"
    assert page.evaluate("() => document.querySelector('#v21-chart rect.hit[tabindex=\"0\"]') === [...document.querySelectorAll('#v21-chart rect.hit')].pop()"), "the latest column is the stop"
    page.evaluate("() => document.querySelector('#v21-chart rect.hit[tabindex=\"0\"]').focus()")
    idx = lambda: page.evaluate("() => [...document.querySelectorAll('#v21-chart rect.hit')].indexOf(document.activeElement)")
    assert idx() == n - 1
    page.keyboard.press("ArrowLeft")
    assert idx() == n - 2 and stops() == 1
    assert page.locator(".tip").first.is_visible() or page.evaluate("() => !!document.querySelector('.tip')")   # the focused column shows its tooltip
    page.keyboard.press("Home")
    assert idx() == 0
    page.keyboard.press("ArrowRight")
    assert idx() == 1
    page.keyboard.press("End")
    assert idx() == n - 1 and stops() == 1
    page.keyboard.press("ArrowRight")
    assert idx() == n - 1, "stops at the end"
    # every column keeps its accessible name
    assert page.evaluate("() => [...document.querySelectorAll('#v21-chart rect.hit')].every(r => (r.getAttribute('aria-label') || '').length > 5)")
    assert "Left and Right" in page.evaluate("() => document.querySelector('#v21-chart').getAttribute('aria-label')")
    ctx.close()


def test_enter_still_narrows_the_window_from_a_focused_column(base_url, browser):
    ctx, page = _page(browser, base_url)
    label = page.evaluate("""() => { const s = [...document.querySelectorAll('#main .chart svg')].find(x => x.querySelector('rect.hit[role=button]'));
        if (!s) return null; s.id = 'v21-chart'; const h = s.querySelector('rect.hit[tabindex="0"]'); h.focus(); return h.getAttribute('aria-label'); }""")
    if label is None:
        pytest.skip("no clickable time chart on Overview")
    assert "Press Enter" in label
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("Enter")
    _until(lambda: "start=" in page.url and "start=2025-11-28" not in page.url or "end=" in page.url and "end=2026-11-27" not in page.url, 5)
    ctx.close()


def test_stack_bars_and_flows_are_one_tab_stop(base_url, browser):
    ctx, page = _page(browser, base_url)
    page.evaluate(MAKE_BOX, 700)
    res = page.evaluate("""() => {
      const el = document.getElementById('v21-box');
      const series = [{key: 'a', label: 'A', color: '#444'}, {key: 'b', label: 'B', color: '#888'}];
      const bk = ['2026-01', '2026-02', '2026-03', '2026-04'].map((t, i) => ({t, by_type: {a: i + 1, b: 2}}));
      const s = document.createElement('div'); el.appendChild(s);
      Charts.stackBars(s, bk, {series, granularity: 'month'});
      const f = document.createElement('div'); el.appendChild(f);
      Charts.flows(f, {loaded: true, families: [{key: 'x', label: 'X', usd: 60, payments: 3}, {key: 'y', label: 'Y', usd: 40, payments: 2}],
        years: [{year: 2024, usd: 70, payments: 3}, {year: 2025, usd: 30, payments: 2}],
        links: [{family: 'x', year: 2024, usd: 40, payments: 2}, {family: 'x', year: 2025, usd: 20, payments: 1}, {family: 'y', year: 2024, usd: 30, payments: 1}, {family: 'y', year: 2025, usd: 10, payments: 1}]});
      const stops = (sel, root) => root.querySelectorAll(sel + '[tabindex="0"]').length;
      return {stack: [stops('rect.hit', s), s.querySelectorAll('rect.hit').length], flow: [stops('path.rib', f), f.querySelectorAll('path.rib').length]};
    }""")
    assert res["stack"] == [1, 4] and res["flow"] == [1, 4], res
    ctx.close()


def test_csv_dashes_export_empty(base_url, browser):
    ctx, page = _page(browser, base_url)
    out = page.evaluate("""() => Charts.toCSV(
        [{key: 'a', label: 'A'}, {key: 'b', label: 'B', render: (r) => r.b}, {key: 'c', label: 'C', render: (r) => { const s = document.createElement('i'); s.textContent = r.c; return s; }}],
        [{a: '\\u2014', b: '\\u2013', c: '\\u2014'}, {a: 'x \\u2014 y', b: '-', c: 'ok'}])""")
    lines = out.split("\r\n")
    assert lines[1] == ",,"
    assert lines[2] == "x — y,'-,ok"
    ctx.close()


def test_hbar_labels_wrap_to_two_lines_and_keep_160px(base_url, browser):
    ctx, page = _page(browser, base_url, w=900)
    page.evaluate(MAKE_BOX, 380)
    res = page.evaluate("""() => {
      const el = document.getElementById('v21-box');
      Charts.hbars(el, [{name: 'Transportation and logistics and related freight services across many regions', value: 50}, {name: 'Health', value: 30}]);
      const a = el.querySelector('.hbar .l'), cs = getComputedStyle(a);
      return {w: a.getBoundingClientRect().width, clamp: cs.webkitLineClamp || cs.lineClamp, ws: cs.whiteSpace, lines: Math.round(a.getBoundingClientRect().height / parseFloat(cs.lineHeight)), title: a.title};
    }""")
    assert res["w"] >= 159, res
    assert res["clamp"] == "2" and res["ws"] == "normal", res
    assert res["lines"] <= 2 and res["title"].startswith("Transportation"), res
    ctx.close()


def test_narrow_panel_drops_the_controls_below_the_title(base_url, browser):
    ctx, page = _page(browser, base_url)
    page.evaluate(MAKE_BOX, 380)
    page.evaluate("""() => { Charts.panel(document.getElementById('v21-box'), {title: 'A long title for a small panel that would squeeze', span: 4, table: () => ({columns: [{key: 'a', label: 'A'}], rows: [{a: 1}]})});
      Charts.panel(document.getElementById('v21-box'), {title: 'Wide enough', span: 12, table: () => ({columns: [{key: 'a', label: 'A'}], rows: [{a: 1}]})}); }""")
    box = page.locator("#v21-box")
    _until(lambda: box.locator("section.panel.narrow").count() == 2, 3)          # both are 380px wide here
    head = box.locator("section.panel").first.locator(".panel-head")
    h2 = head.locator("h2").bounding_box()
    seg = head.locator(".seg-view").bounding_box()
    assert seg["y"] >= h2["y"] + h2["height"] - 1, (h2, seg)
    assert head.locator("h2 .chev").count() == 1
    page.evaluate("() => { document.getElementById('v21-box').style.width = '900px'; }")
    _until(lambda: box.locator("section.panel.narrow").count() == 0, 3)
    h2 = head.locator("h2").bounding_box()
    seg = head.locator(".seg-view").bounding_box()
    assert seg["y"] < h2["y"] + h2["height"], "side by side again when the panel is wide"
    ctx.close()


def test_edge_fade_needs_more_than_8px_of_overflow(base_url, browser):
    ctx, page = _page(browser, base_url)
    page.evaluate(MAKE_BOX, 300)
    res = page.evaluate("""async () => {
      const el = document.getElementById('v21-box');
      const t = Charts.renderTable(el, {columns: [{key: 'a', label: 'A'}], rows: [{a: 1}]});
      const wrap = t.closest('.tablewrap'); t.style.minWidth = '305px'; wrap.style.overflowX = 'auto';
      wrap.classList.add('more-right');
      await new Promise((r) => setTimeout(r, 50));
      const small = wrap.classList.contains('more-right');
      t.style.minWidth = '360px';
      wrap.classList.add('more-right');
      await new Promise((r) => setTimeout(r, 50));
      return {small, big: wrap.classList.contains('more-right')};
    }""")
    assert res == {"small": False, "big": True}, res
    ctx.close()


def test_axis_text_is_12px_and_empty_bars_draw_no_axis(base_url, browser):
    ctx, page = _page(browser, base_url)
    page.evaluate(MAKE_BOX, 700)
    res = page.evaluate("""() => {
      const el = document.getElementById('v21-box');
      const a = document.createElement('div'); el.appendChild(a);
      Charts.timeBars(a, ['2026-01', '2026-02', '2026-03'].map((t, i) => ({t, claims: i + 3})), {granularity: 'month'});
      const sizes = [...a.querySelectorAll('svg text')].map((x) => parseFloat(getComputedStyle(x).fontSize));
      const b = document.createElement('div'); el.appendChild(b);
      Charts.timeBars(b, ['2026-01', '2026-02'].map((t) => ({t, claims: 0})), {granularity: 'month'});
      return {min: Math.min(...sizes), n: sizes.length, svg: !!b.querySelector('svg'), text: b.textContent};
    }""")
    assert res["n"] > 0 and res["min"] >= 12, res
    assert res["svg"] is False and res["text"] == "Zero in every period of this window.", res
    ctx.close()


def test_flows_label_every_node_of_one_percent_or_more(base_url, browser):
    ctx, page = _page(browser, base_url)
    page.evaluate(MAKE_BOX, 900)
    res = page.evaluate("""() => {
      const el = document.getElementById('v21-box');
      const fams = [], links = [];
      const usd = [3000, 1500, 900, 600, 400, 300, 200, 150, 120, 100, 80, 60, 45, 30, 20, 10];       // the last ones are under 1%
      const total = usd.reduce((a, b) => a + b, 0);
      usd.forEach((u, i) => { fams.push({key: 'f' + i, label: 'Family ' + i, usd: u, payments: 2}); links.push({family: 'f' + i, year: 2024 + (i % 2), usd: u, payments: 2}); });
      const years = [2024, 2025].map((y) => ({year: y, usd: links.filter((l) => l.year === y).reduce((a, l) => a + l.usd, 0), payments: 2}));
      Charts.flows(el, {loaded: true, families: fams, years, links});
      const labels = [...el.querySelectorAll('svg.flows text')].map((t) => t.textContent);
      const want = usd.filter((u) => u / total >= 0.01).length + years.length;
      const nodes = [...el.querySelectorAll('svg.flows g:last-of-type rect')];
      const labelled = fams.map((f, i) => ({share: usd[i] / total, h: nodes[i].getBoundingClientRect().height}));
      return {labels: labels.length, want, minLabelledH: Math.min(...labelled.filter((x) => x.share >= 0.01).map((x) => x.h)),
              vb: el.querySelector('svg.flows').getAttribute('viewBox')};
    }""")
    assert res["labels"] == res["want"], res
    assert res["minLabelledH"] >= 11.5, res


def test_bubble_month_ticks_three_letters_then_quarters(base_url, browser):
    ctx, page = _page(browser, base_url, path="crime/breaches", w=1440)
    page.wait_for_selector(".bub-svg .mtext", timeout=20_000)
    wide = page.evaluate("() => [...document.querySelectorAll('.bub-svg .mtext')].map((t) => t.textContent)")
    assert wide[:3] == ["Jan", "Feb", "Mar"] and len(wide) == 12, wide
    page.set_viewport_size({"width": 375, "height": 812})
    _until(lambda: page.evaluate("() => [...document.querySelectorAll('.bub-svg .mtext')].map((t) => t.textContent).join()") == "Q1,Q2,Q3,Q4", 8)
    ctx.close()


def test_owned_files_have_no_tabular_nums():
    for name in ["js/charts.js", "app.css", "insights.css", "lifelines.css", "reactor.css", "export.css", "js/bubbles.js", "js/lifelines.js"]:
        assert "tabular-nums" not in (FRONTEND / name).read_text(encoding="utf-8"), name


def test_chart_pages_are_axe_clean(base_url, browser):
    axe_mod = pytest.importorskip("axe_playwright_python.sync_playwright")
    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, bypass_csp=True)
    page = ctx.new_page()
    for path in ("overview", "crime/crypto", "crime/breaches"):
        _open(page, f"{base_url}/#/{path}{WIN}")
        bad = [(v["id"], [n["target"] for n in v["nodes"]][:3]) for v in axe_mod.Axe().run(page, options=AXE_TAGS).response["violations"]
               if v["impact"] in ("serious", "critical")]
        assert not bad, (path, bad)
    ctx.close()
