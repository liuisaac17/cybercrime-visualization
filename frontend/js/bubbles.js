// "The biggest breaches, year by year": a packed-bubble chart, one row per calendar year, area proportional to size.
// Data: GET /api/crime/bubbles (the largest records per year for one source). The Breaches tab mounts it as its first panel.
// The bubbles are not tab stops (there are hundreds); the panel's Table view is the keyboard and screen-reader equivalent.
const Bubbles = (() => {
  const { h, fmt, tip } = App;
  const NS = "http://www.w3.org/2000/svg";
  const PER_YEAR = 15;
  const SOURCES = [["hhs", "people affected (HHS health breaches)"], ["hibp", "accounts (Have I Been Pwned)"],
    ["wa", "Washington residents (WA Attorney General)"]];
  let uid = 0;

  const sv = (tag, attrs = {}, ...kids) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v);
    for (const c of kids.flat()) if (c) el.appendChild(c);
    return el;
  };
  // 192.7m, 2.7bn, 45k
  const compact = (n) => {
    const f = (v, d) => String(+v.toFixed(d));
    return n >= 1e9 ? `${f(n / 1e9, 1)}bn` : n >= 1e6 ? `${f(n / 1e6, 1)}m` : n >= 1e4 ? `${f(n / 1e3, 0)}k` : n >= 1e3 ? `${f(n / 1e3, 1)}k` : String(n);
  };
  const cssVar = (v) => Charts.css(String(v).replace(/^var\((.*)\)$/, "$1"));
  // The label colour on a bubble: ink or surface, whichever reads better; when neither reaches 4.5:1 (mid-tone fills),
  // pure black or white, which always does.
  function labelOn(fill) {
    const bg = cssVar(fill), ink = cssVar("--ink"), surf = cssVar("--surface");
    const best = Charts.contrast(ink, bg) >= Charts.contrast(surf, bg) ? ["var(--ink)", ink] : ["var(--surface)", surf];
    if (Charts.contrast(best[1], bg) >= 4.5) return best[0];
    return Charts.contrast("#ffffff", bg) >= Charts.contrast("#000000", bg) ? "#ffffff" : "#000000";
  }

  /**
   * @param {{el, body, note}} p  the panel from crime.js box()
   * @param {object} o  { source, includeFlagged, seriesFor(values) -> [{key,color}], people(n), notLoaded, onLoaded(data, take) }
   */
  function mount(p, o) {
    const id = `bub${++uid}`;
    const st = { source: SOURCES.some(([k]) => k === o.source) ? o.source : "hhs", data: null, seq: 0, W: 0, q: "", open: false,
      filt: { sector: new Set(), method: new Set() }, colors: new Map() };

    // ---- controls (built once)
    const sel = h("select", { id: `${id}-src`, onchange: () => {
      st.source = sel.value;
      App.setParam("bsrc", st.source === "hhs" ? null : st.source);
      load();
    } }, SOURCES.map(([k, text]) => h("option", { value: k, text, selected: k === st.source })));
    const sizePill = h("label", { class: "pill", for: `${id}-src` }, h("b", { text: "size:" }), sel);
    const badge = h("span", { class: "badge hidden", "aria-hidden": "true" });
    const badgeSr = h("span", { class: "sr-only" });
    const btn = h("button", { class: "pill", type: "button", "aria-expanded": "false", "aria-controls": `${id}-pop`, onclick: () => setOpen(!st.open, false) },
      h("b", { text: "filter" }), badge, badgeSr);
    const pop = h("div", { class: "bub-pop hidden", id: `${id}-pop`, role: "group", "aria-label": "Filter breaches" });
    const search = h("input", { class: "bub-search", type: "search", placeholder: "search…", autocomplete: "off",
      "aria-label": "Highlight breaches by organisation name", oninput: () => { st.q = search.value.trim().toLowerCase(); applySearch(true); } });
    const controls = h("div", { class: "bub-controls" }, sizePill, h("div", { class: "bub-filter" }, btn), pop, search);
    const meta = h("p", { class: "bub-meta" });
    const legend = h("ul", { class: "bub-legend", "aria-label": "Bubble colours: method" });
    const stage = h("div", { class: "bub-stage" });
    p.body.replaceChildren(h("div", { class: "bub" }, meta, controls, legend, stage));

    // ---- filter popover
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false, true); } };
    const onDoc = (e) => {
      if (!controls.isConnected) { cleanup(); return; }
      if (!controls.contains(e.target)) setOpen(false, true);
    };
    function cleanup() { document.removeEventListener("keydown", onKey, true); document.removeEventListener("mousedown", onDoc, true); }
    function setOpen(on, refocus) {
      st.open = on;
      pop.classList.toggle("hidden", !on);
      btn.setAttribute("aria-expanded", String(on));
      cleanup();
      if (on) { document.addEventListener("keydown", onKey, true); document.addEventListener("mousedown", onDoc, true); }
      else if (refocus) btn.focus();
    }
    const activeCount = () => st.filt.sector.size + st.filt.method.size;
    function paintBadge() {
      const n = activeCount();
      badge.textContent = n ? String(n) : "";
      badge.classList.toggle("hidden", !n);
      badgeSr.textContent = n ? ` (${n} active)` : "";
    }
    function buildPop(d) {
      const sets = [];
      for (const f of d.facets) {
        const set = st.filt[f.key];
        const list = h("div", { class: "bub-list" }, f.values.map((v) => {
          const input = h("input", { type: "checkbox", name: `${id}-${f.key}`, value: v,
            onchange: () => { if (input.checked) set.add(v); else set.delete(v); paintBadge(); draw(); announceShown(); } });
          input.style.setProperty("--dot", f.key === "method" ? st.colors.get(v) || "var(--ink)" : "var(--ink)");
          return h("label", {}, input, h("span", { text: v }));
        }));
        sets.push(h("fieldset", {}, h("legend", { text: f.label }), list));
      }
      const clear = h("button", { class: "linklike bub-foot", type: "button", text: "Clear filters", onclick: clearFilters });
      pop.replaceChildren(...sets, clear);
      paintBadge();
    }
    function clearFilters() {
      st.filt.sector.clear(); st.filt.method.clear();
      pop.querySelectorAll("input").forEach((i) => { i.checked = false; });
      paintBadge(); draw(); announceShown();
    }

    // ---- data
    const visible = (i) => (!st.filt.sector.size || st.filt.sector.has(i.sector)) && (!st.filt.method.size || st.filt.method.has(i.method));
    const facetLabel = (d, key) => (d.facets.find((f) => f.key === key) || {}).label || key;

    function summary(d) {
      const all = d.years.flatMap((y) => y.items);
      if (!all.length) return "";
      const n = d.years.reduce((a, y) => a + y.count, 0), total = d.years.reduce((a, y) => a + y.records, 0);
      const big = all.reduce((a, b) => (b.size > a.size ? b : a));
      return `${fmt.int(n)} breaches affecting ${o.people(total)} ${d.unit_short} dated in your window; the largest was ${big.name} (${compact(big.size)}).`;
    }

    async function load() {
      const my = ++st.seq;
      stage.replaceChildren(h("p", { class: "bub-msg", role: "status", text: "Loading…" }));
      let d;
      try {
        d = await App.api("/crime/bubbles", { ...App.win(), source: st.source, per_year: PER_YEAR,
          include_flagged: st.source === "hibp" && o.includeFlagged ? "true" : null });
      } catch (e) {
        if (e.name === "AbortError") return;
        if (my === st.seq) stage.replaceChildren(h("p", { class: "bub-msg", role: "alert", text: `The chart could not load: ${e.message}` }));
        return;
      }
      if (my !== st.seq) return;
      st.data = d;
      st.filt = { sector: new Set(), method: new Set() };
      const mf = d.facets.find((f) => f.key === "method");
      st.colors = new Map((mf ? o.seriesFor(mf.values) : []).map((s) => [s.key, s.color]));
      buildPop(d);
      meta.replaceChildren(d.updated ? h("i", { text: `Updated: ${fmt.date(d.updated)}` }) : "",
        d.loaded ? ` · the ${PER_YEAR} largest per year, bubble area proportional to size` : "");
      o.onLoaded && o.onLoaded(d, summary(d));
      draw();
    }

    // ---- drawing
    function message(...kids) { stage.replaceChildren(h("p", { class: "bub-msg" }, ...kids)); legend.replaceChildren(); }

    // One row per year. A record sits at its date within the calendar year (1 Jan at the left of the plot, 31 Dec at the
    // right); a force simulation (collision only keeps bubbles apart, x is pulled hard to the date) spreads the overlaps
    // vertically. Deterministic: fixed starting positions, no randomness, a fixed number of ticks.
    const MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
    const dayFrac = (date) => {
      const y = +date.slice(0, 4), t = Date.UTC(y, +date.slice(5, 7) - 1, +date.slice(8, 10));
      return (t - Date.UTC(y, 0, 1)) / (Date.UTC(y + 1, 0, 1) - Date.UTC(y, 0, 1) - 864e5);
    };
    function layout(years, W, band) {
      const narrow = W < 640, left = 72, plotW = Math.max(120, W - left - 8);
      const maxR = narrow ? Math.min(60, plotW / 4) : Math.min(90, plotW / 7);
      const x0 = left + maxR, x1 = Math.max(x0 + 40, W - 8 - maxR);
      const maxSize = d3.max(years, (y) => d3.max(y.shown, (i) => i.size));
      const rs = d3.scaleSqrt().domain([0, maxSize]).range([3, maxR]);
      let top = band;
      const rows = years.map((y) => {
        const nodes = y.shown.map((it, i) => {
          const tx = x0 + Math.min(1, Math.max(0, dayFrac(it.date))) * (x1 - x0);
          return { it, r: rs(it.size), tx, x: tx, y: ((i % 5) - 2) * 2 };
        });
        const sim = d3.forceSimulation(nodes).force("x", d3.forceX((d) => d.tx).strength(0.9)).force("y", d3.forceY(0).strength(0.08))
          .force("collide", d3.forceCollide((d) => d.r + 1.5).iterations(3)).stop();
        for (let t = 0; t < 300; t++) { sim.tick(); for (const n of nodes) n.x = Math.min(x1, Math.max(x0, n.x)); }
        const lo = d3.min(nodes, (n) => n.y - n.r), hi = d3.max(nodes, (n) => n.y + n.r);
        const hgt = Math.max(64, hi - lo + 24), row = { y, nodes, h: hgt, top, shift: top + hgt / 2 - (lo + hi) / 2 };
        top += hgt;
        return row;
      });
      return { rows, H: top + 4, x0, x1 };
    }

    function showTip(evt, it) {
      const d = st.data, ls = it.leak_site;
      const rows = [{ text: `${facetLabel(d, "sector")}: ${it.sector}` }, { text: `${facetLabel(d, "method")}: ${it.method}` }];
      if (it.detail) rows.push({ text: it.detail });
      if (ls) rows.push({ text: `Claimed on a leak site by ${ls.actor_name || ls.actor_id || "a group"}${ls.claim_date ? ` on ${fmt.date(ls.claim_date)}` : ""}: possibly the same organisation. A lead to check, not a confirmation.` });
      tip.show(evt, `${it.name}, ${fmt.date(it.date)}`, `${fmt.int(it.size)} ${d.unit}`, rows);
    }

    // the name on up to two lines (broken at a space, the last line shortened), then the size below
    function nameLines(name, maxChars, lines) {
      if (name.length <= maxChars) return [name];
      const cut = (s) => (s.length > maxChars ? `${s.slice(0, Math.max(1, maxChars - 1)).trimEnd()}…` : s);
      if (lines < 2) return [cut(name)];
      const words = name.split(" ");
      let first = "";
      while (words.length && (first ? `${first} ${words[0]}` : words[0]).length <= maxChars) first = first ? `${first} ${words.shift()}` : words.shift();
      return first && words.length ? [first, cut(words.join(" "))] : [cut(name)];
    }

    function draw() {
      const d = st.data;
      if (!d) return;
      if (!d.loaded) { message(o.notLoaded); return; }
      if (!d.years.length) {
        message("No breaches in this window. ", h("button", { class: "linklike", type: "button", text: "See every year",
          onclick: () => { const m = App.meta; if (m) App.setWindow(m.first, m.last); } }));
        return;
      }
      const years = d.years.map((y) => ({ ...y, shown: y.items.filter(visible) })).filter((y) => y.shown.length);
      if (!years.length) {
        message("No breaches match these filters. ", h("button", { class: "linklike", type: "button", text: "Clear filters", onclick: clearFilters }));
        return;
      }
      const W = Math.floor(stage.clientWidth);
      if (W < 50) return;                      // hidden (the Table view is showing): the resize observer redraws when it is back
      st.W = W;
      const anyLeak = years.some((y) => y.shown.some((i) => i.leak_site));
      const band = W >= 640 && anyLeak ? 84 : 26;    // the month axis; wide enough below the sticker, which sits in it
      const { rows, H, x0, x1 } = layout(years, W, band);
      const svg = sv("svg", { class: "bub-svg", viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img",
        "aria-label": `Bubble chart of the ${PER_YEAR} largest breaches per year, ${years.length > 1 ? `${years[0].year} to ${years[years.length - 1].year}` : years[0].year}, sized by ${d.unit}.` });
      const mx = (day) => x0 + (day / 365) * (x1 - x0);       // a month start in a 365-day year
      const starts = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334, 365];
      for (let m = 0; m < 12; m++) {
        svg.appendChild(sv("line", { class: "mgrid", x1: mx(starts[m]), x2: mx(starts[m]), y1: band - 14, y2: H }));
        svg.appendChild(sv("text", { class: "mtext", x: (mx(starts[m]) + mx(starts[m + 1])) / 2, y: band - 3, "text-anchor": "middle" })).textContent = MONTHS[m];
      }
      svg.appendChild(sv("line", { class: "spine", x1: 30, x2: 30, y1: band - 14, y2: H }));
      const used = new Set();
      for (const r of rows) {
        const cy = r.top + r.h / 2;
        svg.appendChild(sv("rect", { class: "ypill", x: 4, y: cy - 13, width: 52, height: 26, rx: 6 }));
        svg.appendChild(sv("text", { class: "ytext", x: 30, y: cy + 5, "text-anchor": "middle" })).textContent = String(r.y.year);
        for (const c of r.nodes) {
          const it = c.it, x = c.x, y = c.y + r.shift, color = st.colors.get(it.method) || "var(--k-report)";
          used.add(it.method);
          const g = sv("g", { class: `bubble${it.leak_site ? " ring" : ""}`, "data-name": it.name.toLowerCase() });
          const circ = sv("circle", { cx: x.toFixed(1), cy: y.toFixed(1), r: c.r.toFixed(1) });
          circ.style.fill = color;
          g.appendChild(circ);
          if (c.r >= 26) {
            const fs = c.r >= 60 ? 14 : c.r >= 40 ? 13 : 12, fill = labelOn(color);
            const max = Math.floor((c.r * 1.7) / (fs * 0.56));
            const lines = max >= 4 ? nameLines(it.name, max, c.r >= 40 ? 2 : 1) : [];
            const lh = fs * 1.1, total = lines.length * lh + 12, y0 = y - total / 2 + fs * 0.85;
            lines.forEach((ln, i) => {
              const t = sv("text", { x: x.toFixed(1), y: (y0 + i * lh).toFixed(1), "text-anchor": "middle", "font-size": fs });
              t.textContent = ln; t.style.fill = fill; g.appendChild(t);
            });
            const t2 = sv("text", { x: x.toFixed(1), y: (y0 + lines.length * lh + (lines.length ? 2 : 6)).toFixed(1), "text-anchor": "middle", "font-size": 11 });
            t2.textContent = compact(it.size); t2.style.fill = fill; g.appendChild(t2);
          }
          g.addEventListener("mousemove", (e) => showTip(e, it));
          g.addEventListener("mouseleave", () => tip.hide());
          if (it.leak_site && it.leak_site.actor_id) g.addEventListener("click", () => { tip.hide(); location.hash = App.href("actors", it.leak_site.actor_id); });
          svg.appendChild(g);
        }
      }
      stage.replaceChildren(...(anyLeak ? [h("div", { class: "bub-sticker", text: "ringed: also on a leak site" })] : []), svg);
      const mf = d.facets.find((f) => f.key === "method");
      legend.replaceChildren(...((mf && mf.values) || []).filter((v) => used.has(v)).map((v) => h("li", {},
        h("span", { class: "swatch", "aria-hidden": "true", style: { background: st.colors.get(v) || "var(--k-report)" } }), v)));
      applySearch(false);
    }

    // ---- search: bubbles whose name does not contain the text fade; the count is announced (debounced)
    let searchT = null, shownCount = 0;
    function applySearch(announce) {
      let n = 0;
      stage.querySelectorAll(".bubble").forEach((g) => {
        const hit = !st.q || g.getAttribute("data-name").includes(st.q);
        g.classList.toggle("dim", !hit);
        if (hit) n++;
      });
      shownCount = n;
      if (announce) {
        clearTimeout(searchT);
        searchT = setTimeout(() => App.announce(st.q ? `${fmt.plural(n, "breach", "breaches")} match` : "Search cleared."), 250);
      }
    }
    function announceShown() {
      const n = stage.querySelectorAll(".bubble").length;
      App.announce(`${fmt.plural(n, "breach", "breaches")} shown.`);
    }

    // re-lay out when the panel's width changes
    const ro = new ResizeObserver((entries) => {
      if (!stage.isConnected) { ro.disconnect(); cleanup(); return; }
      const w = Math.floor(entries[0].contentRect.width);
      if (w > 0 && w !== st.W && st.data) draw();
    });
    ro.observe(stage);

    load();

    return {
      load,
      // the chart's table twin: what the chart shows right now (filters applied)
      table() {
        const d = st.data, rows = [];
        for (const y of (d && d.years) || []) for (const it of y.items) {
          if (!visible(it)) continue;
          const ls = it.leak_site;
          rows.push({ year: y.year, name: it.name, date: it.date, size: it.size, method: it.method, sector: it.sector,
            leak: ls ? (ls.actor_name || ls.actor_id || "yes") : "", actor_id: ls ? ls.actor_id : null, claim_date: ls ? ls.claim_date : null });
        }
        const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1);
        return { rows, initialSort: { key: "size", dir: -1 }, caption: `The largest breaches per year, sized by ${d ? d.unit : "size"}`,
          columns: [{ key: "year", label: "Year" }, { key: "name", label: "Name" }, { key: "date", label: "Date", fmt: fmt.date, cls: "nowrap" },
            { key: "size", label: cap(d ? d.unit : "Size"), align: "r", fmt: fmt.int },
            { key: "method", label: cap(d ? facetLabel(d, "method") : "method") }, { key: "sector", label: cap(d ? facetLabel(d, "sector") : "sector") },
            { key: "leak", label: "Possibly on a leak site", render: (r) => (r.leak ? h("span", {}, r.actor_id ? h("a", { href: App.href("actors", r.actor_id), text: r.leak }) : r.leak,
              r.claim_date ? ` (claimed ${fmt.date(r.claim_date)}, possibly the same organisation)` : " (possibly the same organisation)") : "") }] };
      },
    };
  }

  return { mount, compact, SOURCES };
})();
