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
      filt: { sector: new Set(), method: new Set() }, colors: new Map(),
      svg: null, scaffold: null, layer: null, sticker: null, nodes: new Map(), pos: new Map(), checks: [], clear: null, loadT: 0 };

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
    // Poka-yoke: each option shows how many breaches it would leave given the other filter, and one that would leave none is
    // disabled (unless it is already ticked, so it can be unticked): the filters can never produce an empty chart.
    function paintCounts() {
      const d = st.data;
      if (!d) return;
      const items = d.years.flatMap((y) => y.items);
      for (const c of st.checks) {
        const other = c.key === "sector" ? "method" : "sector";
        const n = items.filter((i) => i[c.key] === c.v && (!st.filt[other].size || st.filt[other].has(i[other]))).length;
        c.cnt.textContent = ` (${fmt.int(n)})`;
        const off = n === 0 && !c.input.checked;
        c.input.disabled = off;
        c.label.classList.toggle("off", off);
      }
      if (st.clear) st.clear.disabled = activeCount() === 0;
    }
    function buildPop(d) {
      const sets = [];
      st.checks = [];
      for (const f of d.facets) {
        const set = st.filt[f.key];
        const list = h("div", { class: "bub-list" }, f.values.map((v) => {
          const input = h("input", { type: "checkbox", name: `${id}-${f.key}`, value: v,
            onchange: () => { if (input.checked) set.add(v); else set.delete(v); paintBadge(); paintCounts(); draw(); announceShown(); } });
          input.style.setProperty("--dot", f.key === "method" ? st.colors.get(v) || "var(--ink)" : "var(--ink)");
          const cnt = h("span", { class: "n" });
          const label = h("label", {}, input, h("span", {}, h("span", { text: v }), cnt));
          st.checks.push({ key: f.key, v, input, label, cnt });
          return label;
        }));
        sets.push(h("fieldset", {}, h("legend", { text: f.label }), list));
      }
      st.clear = h("button", { class: "linklike bub-foot", type: "button", text: "Clear filters", onclick: clearFilters });
      pop.replaceChildren(...sets, st.clear);
      paintBadge();
      paintCounts();
    }
    function clearFilters() {
      st.filt.sector.clear(); st.filt.method.clear();
      pop.querySelectorAll("input").forEach((i) => { i.checked = false; });
      paintBadge(); paintCounts(); draw(); announceShown();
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
      // spinner delay: nothing is said about loading unless it takes more than 400ms; the chart already on screen stays and
      // dims (a source switch morphs into the new data), an empty stage says "Loading…"
      clearTimeout(st.loadT);
      st.loadT = setTimeout(() => {
        if (my !== st.seq) return;
        if (st.svg) stage.classList.add("loading");
        else stage.replaceChildren(h("p", { class: "bub-msg", role: "status", text: "Loading…" }));
      }, 400);
      let d;
      try {
        d = await App.api("/crime/bubbles", { ...App.win(), source: st.source, per_year: PER_YEAR,
          include_flagged: st.source === "hibp" && o.includeFlagged ? "true" : null });
      } catch (e) {
        clearTimeout(st.loadT);
        if (e.name === "AbortError") return;
        if (my === st.seq) { stage.classList.remove("loading"); forget(); stage.replaceChildren(h("p", { class: "bub-msg", role: "alert", text: `The chart could not load: ${e.message}` })); }
        return;
      }
      if (my !== st.seq) return;
      clearTimeout(st.loadT);
      stage.classList.remove("loading");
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
    // the chart's persistent pieces (svg, bubble nodes) are dropped when the stage shows a message instead
    function forget() { st.svg = st.scaffold = st.layer = st.sticker = null; st.nodes.clear(); }
    function message(...kids) { forget(); stage.replaceChildren(h("p", { class: "bub-msg" }, ...kids)); legend.replaceChildren(); }

    // One row per year. A record sits at its date within the calendar year (1 Jan at the left of the plot, 31 Dec at the
    // right); a force simulation (collision only keeps bubbles apart, x is pulled hard to the date) spreads the overlaps
    // vertically. Deterministic: fixed starting positions, no randomness, a fixed number of ticks.
    const MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
    const dayFrac = (date) => {
      const y = +date.slice(0, 4), t = Date.UTC(y, +date.slice(5, 7) - 1, +date.slice(8, 10));
      return (t - Date.UTC(y, 0, 1)) / (Date.UTC(y + 1, 0, 1) - Date.UTC(y, 0, 1) - 864e5);
    };
    function layout(years, W, band) {
      // object constancy: bubbles that were on screen start where they were, so a re-layout is a settling, not a scatter.
      // Positions come only from the data and the previous layout; there is no randomness.
      const narrow = W < 640, left = 72, plotW = Math.max(120, W - left - 8);
      const maxR = narrow ? Math.min(60, plotW / 4) : Math.min(90, plotW / 7);
      const x0 = left + maxR, x1 = Math.max(x0 + 40, W - 8 - maxR);
      const maxSize = d3.max(years, (y) => d3.max(y.shown, (i) => i.size));
      const rs = d3.scaleSqrt().domain([0, maxSize]).range([3, maxR]);
      let top = band;
      const rows = years.map((y) => {
        const nodes = y.shown.map((it, i) => {
          const tx = x0 + Math.min(1, Math.max(0, dayFrac(it.date))) * (x1 - x0);
          const was = st.pos.get(`${st.source}|${it.id}`);
          return { it, key: `${st.source}|${it.id}`, r: rs(it.size), tx, x: was ? was.x : tx, y: was ? was.y : ((i % 5) - 2) * 2 };
        });
        const sim = d3.forceSimulation(nodes).force("x", d3.forceX((d) => d.tx).strength(0.9)).force("y", d3.forceY(0).strength(0.08))
          .force("collide", d3.forceCollide((d) => d.r + 1.5).iterations(3)).stop();
        for (let t = 0; t < 300; t++) { sim.tick(); for (const n of nodes) n.x = Math.min(x1, Math.max(x0, n.x)); }
        const lo = d3.min(nodes, (n) => n.y - n.r), hi = d3.max(nodes, (n) => n.y + n.r);
        const hgt = Math.max(64, hi - lo + 24), row = { y, nodes, h: hgt, top, shift: top + hgt / 2 - (lo + hi) / 2 };
        top += hgt;
        return row;
      });
      st.pos = new Map(rows.flatMap((r) => r.nodes.map((c) => [c.key, { x: c.x, y: c.y }])));
      return { rows, H: top + 4, x0, x1 };
    }

    function showTip(evt, it) {
      const d = st.data, ls = it.leak_site;
      const rows = [{ text: `${facetLabel(d, "sector")}: ${it.sector}` }, { text: `${facetLabel(d, "method")}: ${it.method}` }];
      if (it.detail) rows.push({ text: it.detail });
      if (ls) rows.push({ text: `Claimed on a leak site by ${ls.actor_name || ls.actor_id || "a group"}${ls.claim_date ? ` on ${fmt.date(ls.claim_date)}` : ""}: possibly the same organisation. A lead to check, not a confirmation.` });
      if (ls && ls.actor_id) rows.push({ text: `Click to open ${ls.actor_name || ls.actor_id}` });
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

    // The chart is one persistent svg. Bubbles are a keyed join on the record's id: those that stay glide to their new place
    // (--dur-3), those that leave shrink away (--dur-1) and those that arrive grow from nothing (--dur-2). With reduced motion
    // everything jumps to its end state.
    function ensureSvg() {
      if (st.svg && st.svg.isConnected) return;
      st.svg = sv("svg", { class: "bub-svg", role: "img" });
      st.scaffold = sv("g");
      st.layer = sv("g");
      st.svg.append(st.scaffold, st.layer);
      st.nodes.clear();
      stage.replaceChildren(st.svg);
    }
    const ms = (t) => (App.motion.ok() ? t : 0);
    function labelsFor(c, fill) {
      const it = c.it, out = [];
      if (c.r < 26) return out;
      const fs = c.r >= 60 ? 14 : c.r >= 40 ? 13 : 12;
      const max = Math.floor((c.r * 1.7) / (fs * 0.56));
      const lines = max >= 4 ? nameLines(it.name, max, c.r >= 40 ? 2 : 1) : [];
      const lh = fs * 1.1, total = lines.length * lh + 12, y0 = -total / 2 + fs * 0.85;
      lines.forEach((ln, i) => {
        const t = sv("text", { x: 0, y: (y0 + i * lh).toFixed(1), "text-anchor": "middle", "font-size": fs });
        t.textContent = ln; t.style.fill = fill; out.push(t);
      });
      const t2 = sv("text", { x: 0, y: (y0 + lines.length * lh + (lines.length ? 2 : 6)).toFixed(1), "text-anchor": "middle", "font-size": 11 });
      t2.textContent = compact(it.size); t2.style.fill = fill; out.push(t2);
      return out;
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
      ensureSvg();
      const svg = st.svg;
      for (const [k, v] of Object.entries({ viewBox: `0 0 ${W} ${H}`, width: W, height: H,
        "aria-label": `Bubble chart of the ${PER_YEAR} largest breaches per year, ${years.length > 1 ? `${years[0].year} to ${years[years.length - 1].year}` : years[0].year}, sized by ${d.unit}.` })) svg.setAttribute(k, v);
      // the scaffold (month grid, year labels) is cheap and static: redrawn each time
      const sc = st.scaffold;
      sc.replaceChildren();
      const mx = (day) => x0 + (day / 365) * (x1 - x0);       // a month start in a 365-day year
      const starts = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334, 365];
      for (let m = 0; m < 12; m++) {
        sc.appendChild(sv("line", { class: "mgrid", x1: mx(starts[m]), x2: mx(starts[m]), y1: band - 14, y2: H }));
        sc.appendChild(sv("text", { class: "mtext", x: (mx(starts[m]) + mx(starts[m + 1])) / 2, y: band - 3, "text-anchor": "middle" })).textContent = MONTHS[m];
      }
      sc.appendChild(sv("line", { class: "spine", x1: 30, x2: 30, y1: band - 14, y2: H }));
      for (const r of rows) {
        const cy = r.top + r.h / 2;
        sc.appendChild(sv("rect", { class: "ypill", x: 4, y: cy - 13, width: 52, height: 26, rx: 6 }));
        sc.appendChild(sv("text", { class: "ytext", x: 30, y: cy + 5, "text-anchor": "middle" })).textContent = String(r.y.year);
      }
      // bubbles
      const used = new Set(), seen = new Set(), animate = App.motion.ok();
      for (const r of rows) {
        for (const c of r.nodes) {
          const it = c.it, x = c.x, y = c.y + r.shift, color = st.colors.get(it.method) || "var(--k-report)";
          used.add(it.method); seen.add(c.key);
          let b = st.nodes.get(c.key);
          const fresh = !b;
          if (fresh) {
            const g = sv("g", {});
            const circ = sv("circle", { r: animate ? 0 : c.r.toFixed(1) });
            g.appendChild(circ);
            b = { g, circ, it };
            g.addEventListener("mousemove", (e) => showTip(e, b.it));
            g.addEventListener("mouseleave", () => tip.hide());
            g.addEventListener("click", () => { const ls = b.it.leak_site; if (ls && ls.actor_id) { tip.hideNow(); location.hash = App.href("actors", ls.actor_id); } });
            g.setAttribute("transform", `translate(${x.toFixed(1)},${y.toFixed(1)})`);
            st.layer.appendChild(g);
            st.nodes.set(c.key, b);
          }
          b.it = it;
          const wasExiting = b.g.classList.contains("exiting");
          b.g.classList.remove("exiting");
          b.g.setAttribute("class", `bubble${it.leak_site ? " ring" : ""}`);
          b.g.setAttribute("data-name", it.name.toLowerCase());
          b.circ.style.fill = color;
          b.g.querySelectorAll("text").forEach((t) => t.remove());
          labelsFor(c, labelOn(color)).forEach((t) => b.g.appendChild(t));
          const to = `translate(${x.toFixed(1)},${y.toFixed(1)})`;
          if (!animate) {
            d3.select(b.g).interrupt().attr("transform", to);
            d3.select(b.circ).interrupt().attr("r", c.r.toFixed(1));
          } else if (fresh) {
            d3.select(b.circ).transition().duration(ms(App.motion.tokens.dur2)).ease(d3.easeCubicOut).attr("r", c.r.toFixed(1));
          } else {
            if (wasExiting) d3.select(b.circ).interrupt();
            d3.select(b.g).transition().duration(App.motion.tokens.dur3).ease(d3.easeCubicOut).attr("transform", to);
            d3.select(b.circ).transition().duration(App.motion.tokens.dur3).ease(d3.easeCubicOut).attr("r", c.r.toFixed(1));
          }
        }
      }
      for (const [key, b] of [...st.nodes]) {
        if (seen.has(key)) continue;
        st.nodes.delete(key);
        b.g.classList.add("exiting");
        b.g.querySelectorAll("text").forEach((t) => t.remove());
        if (!animate) { b.g.remove(); continue; }
        d3.select(b.circ).transition().duration(App.motion.tokens.dur1).ease(d3.easeCubicIn).attr("r", 0).on("end interrupt", () => { if (b.g.classList.contains("exiting")) b.g.remove(); });
      }
      // the sticker (ringed = also on a leak site) sits above the chart
      if (anyLeak && !st.sticker) { st.sticker = h("div", { class: "bub-sticker", text: "ringed: also on a leak site" }); stage.prepend(st.sticker); }
      else if (!anyLeak && st.sticker) { st.sticker.remove(); st.sticker = null; }
      const mf = d.facets.find((f) => f.key === "method");
      legend.replaceChildren(...((mf && mf.values) || []).filter((v) => used.has(v)).map((v) => h("li", {},
        h("span", { class: "swatch", "aria-hidden": "true", style: { background: st.colors.get(v) || "var(--k-report)" } }), v)));
      applySearch(false);
    }

    // ---- search: bubbles whose name does not contain the text fade; the count is announced (debounced)
    let searchT = null, shownCount = 0;
    function applySearch(announce) {
      let n = 0;
      stage.querySelectorAll(".bubble:not(.exiting)").forEach((g) => {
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
      const n = stage.querySelectorAll(".bubble:not(.exiting)").length;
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
