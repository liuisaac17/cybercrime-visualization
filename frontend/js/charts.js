// Shared chart pieces. Thin marks, hairline grid, one hue per job; every chart has a hover layer
// and a table twin (the "Table" toggle), so no value is only reachable by hovering or by pointer.
const Charts = (() => {
  const { h, fmt, tip } = App;
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const SEQ = () => [1, 2, 3, 4, 5, 6].map((i) => css(`--seq-${i}`));
  let seq = 0;

  // WCAG relative luminance, so a label on a coloured cell always takes the colour (ink or surface) that reads better.
  function luminance(hex) {
    const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
    if (!m) return 0.5;
    const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  }
  const contrast = (a, b) => { const x = luminance(a), y = luminance(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const textOn = (bg) => (contrast(css("--ink"), bg) >= contrast(css("--surface"), bg) ? "var(--ink)" : "var(--surface)");

  // ---------- panel: a collapsible box with a chart/table toggle
  // Each panel is a disclosure (WAI-ARIA APG pattern): the title is a button with aria-expanded that
  // shows or hides everything below the header. Collapsed content stays in the layout at zero height
  // (not display:none), so charts drawn while collapsed still measure the panel's real width.
  // The open/closed choice is remembered per page and title, across re-renders and reloads.
  const OPEN_KEY = "panels-open";
  const openState = (() => {
    try { return JSON.parse(localStorage.getItem(OPEN_KEY) || "{}") || {}; } catch (e) { return {}; }
  })();
  const saveOpen = () => { try { localStorage.setItem(OPEN_KEY, JSON.stringify(openState)); } catch (e) { /* storage blocked */ } };

  /**
   * Add a panel to `parent`.
   * @param {object} o
   * @param {string} [o.title]  heading; also the key for remembering open/closed
   * @param {string} [o.note]   explanatory text, hidden with the body when collapsed
   * @param {number} [o.span=12] grid columns out of 12
   * @param {Function} [o.table] returns {columns, rows} for the Table view
   * @param {boolean} [o.flat]   no box styling
   * @param {boolean} [o.open=true] default state when the viewer hasn't chosen one
   * @param {boolean} [o.collapsible=true] false for a fixed panel (also forced when there is no title)
   * @returns {{el: HTMLElement, body: HTMLElement, note: HTMLElement, setOpen: (open: boolean, remember?: boolean) => void}}
   */
  function panel(parent, { title, note, span = 12, table, flat, open = true, collapsible = true }) {
    const id = `panel-${++seq}`;
    const body = h("div", { class: "chart", id: `${id}-chart` });
    const tableBox = h("div", { class: "hidden scroll", id: `${id}-table` });
    const noteEl = h("p", { class: "note", id: `${id}-note` });
    if (note) noteEl.textContent = note;
    let showing = "chart";
    // v14: "Chart | Table" is a choice between two views, so a two-segment control (never a switch)
    const setView = (next, focus) => {
      showing = next;
      segs.forEach(([k, b]) => b.setAttribute("aria-pressed", String(k === showing)));
      body.classList.toggle("hidden", showing === "table");
      tableBox.classList.toggle("hidden", showing === "chart");
      if (showing === "table") { tableBox.replaceChildren(); renderTable(tableBox, table()); }
      App.announce(`${title || "Chart"} shown as ${showing}.`);
    };
    const segs = table ? [["chart", "Chart"], ["table", "Table"]].map(([k, text]) => [k, h("button", { type: "button", text, "aria-pressed": String(k === "chart"),
      "aria-label": `${text}: ${title || "this chart"}`, "aria-controls": `${id}-table ${id}-chart`,
      onclick: () => { if (showing !== k) setView(k); } })]) : [];
    const toggle = table ? h("div", { class: "seg seg-view", role: "group", "aria-label": `View of ${title || "this chart"}` }, ...segs.map((s) => s[1])) : null;

    const canCollapse = collapsible && !!title;
    const key = `${App.state.page}:${title}`;
    let isOpen = canCollapse && key in openState ? !!openState[key] : true;
    if (canCollapse && !(key in openState)) isOpen = open;
    const bodyId = `${id}-body`;
    const inner = h("div", { class: "panel-inner" }, noteEl, body, tableBox);
    const region = h("div", { class: "panel-body", id: bodyId }, inner);
    const heading = !title ? null : canCollapse
      ? h("h2", { id: `${id}-h` }, h("button", { class: "disclose", type: "button", "aria-expanded": String(isOpen), "aria-controls": bodyId,
          onclick: () => setOpen(!isOpen, true) },
          h("span", { class: "chev", "aria-hidden": "true" }),
          h("span", { text: title })))
      : h("h2", { text: title, id: `${id}-h` });
    const el = h("section", { class: `panel span-${span}${flat ? " flat" : ""}${canCollapse ? " collapsible" : ""}`,
      "aria-labelledby": title ? `${id}-h` : null },
      h("div", { class: "panel-head" }, h("div", { class: "grow" }, heading), toggle), region);
    // chevron: static markup parsed as SVG (h() makes HTML-namespace elements), inherits currentColor
    const chev = el.querySelector(".chev");
    if (chev) chev.innerHTML = '<svg width="12" height="12" viewBox="0 0 12 12"><path d="M3 4.5 6 7.5 9 4.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';

    function setOpen(next, remember = false) {
      if (!canCollapse) return;
      isOpen = !!next;
      el.classList.toggle("collapsed", !isOpen);
      el.querySelector(".disclose").setAttribute("aria-expanded", String(isOpen));
      if (remember) { openState[key] = isOpen; saveOpen(); }
    }
    el.classList.toggle("collapsed", !isOpen);
    parent.appendChild(el);
    return { el, body, note: noteEl, setOpen };
  }

  // ---------- table
  function renderTable(el, { columns, rows, onRow, sortable = true, initialSort, caption }) {
    let sortKey = initialSort?.key, dir = initialSort?.dir || -1;
    const tbl = h("table");
    if (caption) tbl.appendChild(h("caption", { class: "sr-only", text: caption }));
    const draw = () => {
      const sorted = sortKey ? [...rows].sort((a, b) => {
        const x = a[sortKey], y = b[sortKey];
        return (typeof x === "number" && typeof y === "number" ? x - y : String(x ?? "").localeCompare(String(y ?? ""))) * dir;
      }) : rows;
      const thead = h("thead", {}, h("tr", {}, columns.map((c) => {
        const label = sortable ? h("button", { type: "button", onclick: () => { dir = sortKey === c.key ? -dir : -1; sortKey = c.key; draw(); } },
          c.label, sortKey === c.key ? h("span", { "aria-hidden": "true", text: dir > 0 ? " ▲" : " ▼" }) : null) : c.label;
        return h("th", { class: c.align === "r" ? "r" : null, scope: "col",
          "aria-sort": sortKey === c.key ? (dir > 0 ? "ascending" : "descending") : null }, label);
      })));
      const tbody = h("tbody", {}, sorted.map((r) => h("tr", { class: onRow ? "click" : null, onclick: onRow ? () => onRow(r) : null,
        tabindex: onRow ? 0 : null, onkeydown: onRow ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onRow(r); } } : null },
        columns.map((c) => {
          const v = c.render ? c.render(r) : c.fmt ? c.fmt(r[c.key]) : r[c.key];
          return h("td", { class: c.align === "r" ? "r" : c.cls || null }, v instanceof Node ? v : (v ?? "—"));
        }))));
      tbl.replaceChildren(...[tbl.querySelector("caption"), thead, tbody].filter(Boolean));
    };
    draw();
    const wrap = h("div", { class: "tablewrap" }, tbl);       // scrolls sideways on narrow screens
    el.appendChild(wrap);
    if (!el.closest(".scroll")) App.scrollable(wrap, caption || "Table");
    return tbl;
  }

  // v13: charts appear already drawn. reveal() stays exported as a no-op so existing callers do not break.
  function reveal() {}

  // ---------- v17 OODA ghost: a readout that follows the pointer over a time chart (and the hero ribbon, hero.js) with a short
  // spring lag, plus a 1px crosshair on the bar under the pointer. It is a view of what the chart's tooltip, its aria-labels and its
  // table already say, so it is aria-hidden. Mouse and pen follow; touch shows on tap and stays put. When Effects are off or motion
  // is reduced it snaps to the pointer with no lag. The only rAF runs while the spring settles.
  const ooda = (() => {
    const K = 0.18, DAMP = 0.75;                       // stiffness and damping per frame
    let box = null, cross = null, vis = false, raf = 0, hideT = 0, host = null;
    const p = { x: 0, y: 0, vx: 0, vy: 0 }, t = { x: 0, y: 0 };
    const animOn = () => App.motion.ok() && !(App.fx && typeof App.fx.on === "function" && !App.fx.on());
    function ensure() {
      if (box) return;
      box = document.createElement("div");
      box.className = "ooda-ghost"; box.setAttribute("aria-hidden", "true");
      Object.assign(box.style, { position: "fixed", left: "0", top: "0", zIndex: "60", pointerEvents: "none", display: "none", whiteSpace: "nowrap",
        font: "13px/1.35 var(--sans, system-ui, sans-serif)", color: "#FFF5F5", background: "rgba(17,20,24,.92)", borderRadius: "8px", padding: "5px 10px",
        boxShadow: "0 0 0 1px rgba(255,245,245,.28), 0 4px 14px rgba(0,0,0,.28)", willChange: "transform" });   // no tabular-nums: it spaces out punctuation in this font
      cross = document.createElement("div");
      cross.className = "ooda-cross"; cross.setAttribute("aria-hidden", "true");
      Object.assign(cross.style, { position: "fixed", left: "0", top: "0", width: "1px", zIndex: "59", pointerEvents: "none", display: "none" });
      document.body.append(cross, box);
      addEventListener("scroll", hide, { passive: true });
    }
    const paint = () => { box.style.transform = `translate3d(${p.x.toFixed(1)}px,${p.y.toFixed(1)}px,0)`; };
    function step() {
      raf = 0;
      p.vx = (p.vx + (t.x - p.x) * K) * DAMP; p.vy = (p.vy + (t.y - p.y) * K) * DAMP;
      p.x += p.vx; p.y += p.vy;
      if (Math.abs(t.x - p.x) > 0.25 || Math.abs(t.y - p.y) > 0.25 || Math.abs(p.vx) > 0.25 || Math.abs(p.vy) > 0.25) raf = requestAnimationFrame(step);
      else { p.x = t.x; p.y = t.y; p.vx = p.vy = 0; }
      paint();
    }
    function hide() {
      clearTimeout(hideT);
      if (raf) { cancelAnimationFrame(raf); raf = 0; }
      vis = false; host = null;
      if (box) { box.style.display = "none"; cross.style.display = "none"; }
    }
    // info: { text, cx (crosshair x, client px), top, bottom (crosshair span), bounds: DOMRect the readout stays inside, tone: "light" | "dark" }
    function show(info, evt, snap) {
      ensure();
      box.textContent = info.text;
      box.style.display = "block";
      const w = box.offsetWidth, hh = box.offsetHeight, b = info.bounds;
      const px = evt.clientX, py = evt.clientY;
      let tx = px - w - 12;                                        // left of the pointer, so the chart's own tooltip (right of it) stays clear
      if (tx < b.left + 4) tx = px + 14;                           // no room on the left: flip to the right
      let ty = py - hh - 12;
      if (ty < b.top + 2) ty = py + 18;                            // no room above: flip below
      t.x = Math.max(b.left + 4, Math.min(b.right - w - 4, tx));
      t.y = Math.max(b.top + 2, Math.min(b.bottom - hh - 2, ty));
      cross.style.background = info.tone === "dark" ? "rgba(255,245,245,.85)" : "rgba(17,20,24,.6)";
      cross.style.left = `${Math.round(info.cx)}px`; cross.style.top = `${Math.round(info.top)}px`; cross.style.height = `${Math.max(0, Math.round(info.bottom - info.top))}px`;
      cross.style.display = "block";
      if (!vis || snap || !animOn()) {
        if (raf) { cancelAnimationFrame(raf); raf = 0; }
        p.x = t.x; p.y = t.y; p.vx = p.vy = 0; paint();
      } else if (!raf) raf = requestAnimationFrame(step);
      vis = true;
    }
    // attach(el, lookup): lookup(evt) returns an info object, or null when the pointer is not over a readable spot
    function attach(el, lookup) {
      el.addEventListener("pointermove", (evt) => {
        if (evt.pointerType === "touch") return;
        const info = lookup(evt);
        if (info) { host = el; show(info, evt, false); } else if (vis && host === el) hide();
      });
      el.addEventListener("pointerleave", (evt) => { if (evt.pointerType !== "touch" && host === el) hide(); });
      el.addEventListener("pointerdown", (evt) => {
        if (evt.pointerType !== "touch") return;
        const info = lookup(evt);
        if (!info) { hide(); return; }
        host = el; show(info, evt, true);
        clearTimeout(hideT); hideT = setTimeout(hide, 2500);
      });
    }
    App.onRender(hide);
    return { attach, hide };
  })();
  App.ooda = ooda;

  // ---------- bars over time
  // granularity: day | week | month | year. valueFmt / tickFmt format the values in tooltips and on the axis (dollars, compact
  // numbers); the default is a plain count. A year bucket's t is "2024".
  function timeBars(el, buckets, { granularity, events = [], height = 220, end, color = "var(--ink-2)", label = "claims",
                                   bySource = false, onPick, runs = [], valueFmt = fmt.int, tickFmt = fmt.int } = {}) {
    el.replaceChildren();
    if (!buckets.length) { el.appendChild(h("p", { class: "empty", text: "No data in this window." })); return; }
    const W = el.clientWidth || 600;
    const M = { t: 22, r: 8, b: 26, l: 44 };
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${height}`).attr("role", "group")
      .attr("aria-label", `${label} per ${granularity}. Each bar can be reached with Tab; the Table button lists every value.`);
    const x = d3.scaleBand(buckets.map((b) => b.t), [M.l, W - M.r]).paddingInner(buckets.length > 80 ? 0.12 : 0.22);
    const max = d3.max(buckets, (b) => b.claims) || 1;
    const y = d3.scaleLinear([0, max], [height - M.b, M.t]).nice(4);
    const g = svg.append("g").attr("class", "grid");
    for (const t of y.ticks(4).filter(Number.isInteger)) {
      g.append("line").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(t)).attr("y2", y(t));
      svg.append("text").attr("x", M.l - 6).attr("y", y(t) + 4).attr("text-anchor", "end").attr("class", "tick-label")
        .attr("fill", "var(--muted)").attr("font-size", 11).attr("font-family", "var(--sans)").text(tickFmt(t));
    }
    svg.append("line").attr("class", "zero").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(0)).attr("y2", y(0));
    const bucketEnd = (t) => {
      if (t.length === 4) return `${t}-12-31`;
      const d = new Date(t + (t.length === 7 ? "-01" : "") + "T00:00:00Z");
      if (granularity === "month") d.setUTCMonth(d.getUTCMonth() + 1); else d.setUTCDate(d.getUTCDate() + (granularity === "week" ? 7 : 1));
      return new Date(d - 864e5).toISOString().slice(0, 10);
    };
    const partial = (b) => end && bucketEnd(b.t) > end;
    const bw = x.bandwidth();
    // periods in which no crawler recorded anything: missing data, drawn as such rather than as a zero bar
    svg.append("g").attr("class", "nodata").selectAll("rect").data(buckets.filter((b) => b.no_data)).join("rect")
      .attr("x", (b) => x(b.t)).attr("width", bw).attr("y", M.t).attr("height", height - M.t - M.b);
    svg.append("g").selectAll("rect").data(buckets).join("rect")
      .attr("x", (b) => x(b.t)).attr("y", (b) => y(b.claims)).attr("width", bw).attr("height", (b) => Math.max(0, y(0) - y(b.claims)))
      .attr("class", "mk").attr("fill", color).attr("fill-opacity", (b) => (partial(b) ? 0.45 : 1));
    // where one crawler stops or another starts inside the window: the counts on either side come from different
    // sources, so a step there is not (only) a change in criminal activity
    const t0 = buckets[0].t, t1 = end || bucketEnd(buckets[buckets.length - 1].t);
    const marks = [];
    for (const r of runs) {
      if (r.starts ?? r.from > t0) marks.push({ d: r.from, text: `${r.crawler} starts` });
      if (r.stops ?? r.to < t1) marks.push({ d: r.to, text: `${r.crawler} stops` });
    }
    marks.sort((a, b) => (a.d < b.d ? -1 : 1));
    const merged = [];
    for (const m of marks) {                     // a hand-over within a fortnight is one mark
      const last = merged[merged.length - 1];
      if (last && (Date.parse(m.d) - Date.parse(last.d)) / 864e5 <= 14) last.text += `, ${m.text}`;
      else merged.push({ ...m });
    }
    const cg = svg.append("g").attr("class", "crawler-change");
    for (const m of merged) {
      const b = buckets.find((bk) => m.d >= bk.t && m.d <= bucketEnd(bk.t));
      if (!b) continue;
      const cx = x(b.t) + bw / 2;
      cg.append("line").attr("x1", cx).attr("x2", cx).attr("y1", M.t).attr("y2", height - M.b);
      const tx = cg.append("text").attr("y", M.t + 12).text(m.text);
      const w = tx.node().getComputedTextLength();
      tx.attr("x", cx + 4 + w > W - M.r ? cx - 4 - w : cx + 4);
    }
    // labels: ~8 across
    const every = Math.ceil(buckets.length / Math.max(2, Math.floor(W / 90)));
    const lab = (t) => granularity === "year" ? t : granularity === "month" ? fmt.month(t) : fmt.date(t).replace(/ \d{4}$/, "");
    svg.append("g").selectAll("text").data(buckets.filter((b, i) => i % every === 0)).join("text")
      .attr("x", (b) => x(b.t) + bw / 2).attr("y", height - 8).attr("text-anchor", "middle").attr("fill", "var(--muted)")
      .attr("font-size", 11).attr("font-family", "var(--sans)").text((b) => lab(b.t));
    // reference events
    const evg = svg.append("g");
    events.forEach((e) => {
      const t = buckets.find((b) => e.date >= b.t && e.date <= bucketEnd(b.t));
      if (!t) return;
      const ex = x(t.t) + bw / 2;
      evg.append("line").attr("x1", ex).attr("x2", ex).attr("y1", M.t - 6).attr("y2", height - M.b).attr("stroke", "var(--ink)").attr("stroke-width", 1);
      const tx = evg.append("text").attr("y", M.t - 10).attr("font-size", 11.5).attr("fill", "var(--ink)").text(e.label);
      const w = tx.node().getComputedTextLength();
      tx.attr("x", ex + 4 + w > W - M.r ? ex - 4 - w : ex + 4);
    });
    // hover/focus layer: the whole column is the target, and it carries its value for keyboard users
    const span = (b) => granularity === "year" ? b.t : granularity === "day" ? fmt.date(b.t) : granularity === "month" ? fmt.month(b.t) : `Week of ${fmt.date(b.t)}`;
    const shown = (b) => `${valueFmt(b.claims)}${label ? " " + label : ""}`;
    svg.append("g").selectAll("rect").data(buckets).join("rect").attr("class", "hit")
      .attr("x", (b) => x(b.t) - (x.step() - bw) / 2).attr("width", x.step()).attr("y", M.t).attr("height", height - M.t - M.b)
      .attr("fill", "transparent").attr("tabindex", buckets.length < 120 ? 0 : null)
      .attr("role", onPick ? "button" : "img")
      .attr("aria-label", (b) => `${span(b)}: ${b.no_data ? "no data (no crawler recorded anything)" : shown(b)}${onPick ? ". Press Enter to narrow the window to it" : ""}`)
      .style("cursor", onPick ? "pointer" : null)
      .on("pointerenter focus", (evt, b) => {
        const rows = [];
        if (bySource && b.by_source) for (const [k, v] of Object.entries(b.by_source)) if (v) rows.push({ text: `${fmt.int(v)} posts seen by ${k}` });
        if (partial(b)) rows.push({ text: "Partial: the window ends inside this period" });
        if (b.no_data) rows.push({ text: "No crawler recorded anything: missing data, not a quiet spell" });
        tip.show(evt, span(b), b.no_data ? "No data" : shown(b), rows);
        d3.select(evt.currentTarget).attr("fill", "var(--well)").attr("fill-opacity", 0.5);
      })
      .on("pointerleave blur", (evt) => { tip.hide(); d3.select(evt.currentTarget).attr("fill", "transparent"); })
      .on("click", (evt, b) => onPick && onPick(b.t, bucketEnd(b.t)))
      .on("keydown", (evt, b) => { if (onPick && (evt.key === "Enter" || evt.key === " ")) { evt.preventDefault(); onPick(b.t, bucketEnd(b.t)); } });
    // v17: the OODA ghost. The bucket is the hit column under the pointer, so the readout always agrees with the tooltip.
    const lead = granularity === "day" ? "Day of " : granularity === "week" ? "Week of " : granularity === "month" ? "Month of " : "";
    const when = (b) => granularity === "year" ? b.t : granularity === "month" ? fmt.month(b.t) : fmt.date(b.t);
    const svgNode = svg.node();
    ooda.attach(svgNode, (evt) => {
      const n = evt.target, b = n && n.classList && n.classList.contains("hit") ? n.__data__ : null;
      if (!b) return null;
      const r = n.getBoundingClientRect(), sr = svgNode.getBoundingClientRect();
      return { text: `${lead}${when(b)}: ${b.no_data ? "no data" : shown(b)}${partial(b) ? " (partial period)" : ""}`,
        cx: r.left + r.width / 2, top: sr.top + (M.t / height) * sr.height, bottom: sr.top + ((height - M.b) / height) * sr.height, bounds: sr, tone: "light" };
    });
    reveal(el, "v", label);
  }

  // ---------- stacked bars over time: one colour per series (fixed order, never by rank), a legend with totals above,
  // a 2px surface gap between segments, and a hover/focus target per column that lists every series.
  function stackBars(el, buckets, { series, granularity, end, height = 220, label = "documents", onPick, by = "source type" } = {}) {
    el.replaceChildren();
    const total = (b) => series.reduce((a, s) => a + (b.by_type[s.key] || 0), 0);
    const sums = Object.fromEntries(series.map((s) => [s.key, buckets.reduce((a, b) => a + (b.by_type[s.key] || 0), 0)]));
    el.appendChild(h("ul", { class: "legend", "aria-label": "Series" }, series.filter((s) => sums[s.key]).map((s) =>
      h("li", {}, h("span", { class: "swatch", "aria-hidden": "true", style: { background: s.color } }), `${s.label} (${fmt.int(sums[s.key])})`))));
    if (!buckets.length || !buckets.some(total)) { el.appendChild(h("p", { class: "empty", text: `No ${label} in this window.` })); return; }
    const W = el.clientWidth || 600;
    const M = { t: 12, r: 8, b: 26, l: 44 };
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${height}`).attr("role", "group")
      .attr("aria-label", `${label} per ${granularity}, by ${by}. Each column can be reached with Tab; the Table button lists every value.`);
    const x = d3.scaleBand(buckets.map((b) => b.t), [M.l, W - M.r]).paddingInner(buckets.length > 80 ? 0.1 : 0.2);
    const y = d3.scaleLinear([0, d3.max(buckets, total) || 1], [height - M.b, M.t]).nice(4);
    const g = svg.append("g").attr("class", "grid");
    for (const t of y.ticks(4).filter(Number.isInteger)) {
      g.append("line").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(t)).attr("y2", y(t));
      svg.append("text").attr("x", M.l - 6).attr("y", y(t) + 4).attr("text-anchor", "end").attr("fill", "var(--muted)")
        .attr("font-size", 11).attr("font-family", "var(--sans)").text(fmt.int(t));
    }
    const bw = x.bandwidth();
    const segs = [];
    for (const b of buckets) {
      let acc = 0;
      for (const s of series) {
        const v = b.by_type[s.key] || 0;
        if (v) segs.push({ b, s, y0: acc, y1: acc + v });
        acc += v;
      }
    }
    svg.append("g").selectAll("rect").data(segs).join("rect")
      .attr("x", (d) => x(d.b.t)).attr("width", bw).attr("y", (d) => y(d.y1)).attr("height", (d) => Math.max(0, y(d.y0) - y(d.y1)))
      .attr("class", "mk").attr("fill", (d) => d.s.color).attr("stroke", "var(--surface)").attr("stroke-width", bw > 6 ? 1 : 0.5);
    svg.append("line").attr("class", "zero").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(0)).attr("y2", y(0));
    const every = Math.ceil(buckets.length / Math.max(2, Math.floor(W / 90)));
    const lab = (t) => granularity === "year" ? t : granularity === "month" ? fmt.month(t) : fmt.date(t).replace(/ \d{4}$/, "");
    svg.append("g").selectAll("text").data(buckets.filter((b, i) => i % every === 0)).join("text")
      .attr("x", (b) => x(b.t) + bw / 2).attr("y", height - 8).attr("text-anchor", "middle").attr("fill", "var(--muted)")
      .attr("font-size", 11).attr("font-family", "var(--sans)").text((b) => lab(b.t));
    const span = (b) => granularity === "year" ? b.t : granularity === "day" ? fmt.date(b.t) : granularity === "month" ? fmt.month(b.t) : `Week of ${fmt.date(b.t)}`;
    const bucketEnd = (t) => {
      if (t.length === 4) return `${t}-12-31`;
      const d = new Date(t + (t.length === 7 ? "-01" : "") + "T00:00:00Z");
      if (granularity === "month") d.setUTCMonth(d.getUTCMonth() + 1); else d.setUTCDate(d.getUTCDate() + (granularity === "week" ? 7 : 1));
      return new Date(d - 864e5).toISOString().slice(0, 10);
    };
    svg.append("g").selectAll("rect").data(buckets).join("rect").attr("class", "hit")
      .attr("x", (b) => x(b.t) - (x.step() - bw) / 2).attr("width", x.step()).attr("y", M.t).attr("height", height - M.t - M.b)
      .attr("fill", "transparent").attr("tabindex", buckets.length < 120 ? 0 : null).attr("role", onPick ? "button" : "img")
      .attr("aria-label", (b) => `${span(b)}: ${fmt.int(total(b))} ${label}; ${series.filter((s) => b.by_type[s.key]).map((s) => `${fmt.int(b.by_type[s.key])} ${s.label}`).join(", ")}${onPick ? ". Press Enter to narrow the window to it" : ""}`)
      .style("cursor", onPick ? "pointer" : null)
      .on("pointerenter focus", (evt, b) => {
        tip.show(evt, span(b), `${fmt.int(total(b))} ${label}`, [...series].reverse().filter((s) => b.by_type[s.key])
          .map((s) => ({ color: s.color, text: `${fmt.int(b.by_type[s.key])} ${s.label}` })));
        d3.select(evt.currentTarget).attr("fill", "var(--ink)").attr("fill-opacity", 0.06);
      })
      .on("pointerleave blur", (evt) => { tip.hide(); d3.select(evt.currentTarget).attr("fill", "transparent"); })
      .on("click", (evt, b) => onPick && onPick(b.t, bucketEnd(b.t)))
      .on("keydown", (evt, b) => { if (onPick && (evt.key === "Enter" || evt.key === " ")) { evt.preventDefault(); onPick(b.t, bucketEnd(b.t)); } });
    reveal(el, "v", `stack ${label}`);
  }

  // ---------- horizontal bars (HTML: wraps and reads well at any width)
  // Rows are keyed (data-key) so that when the same chart is drawn again for another window or filter, each row's name, bar and
  // number glides from where it was (App.motion.flip) instead of blinking out and back in: the bar grows from its left edge
  // (data-flip="width") and the number counts from the old value to the new (data-num).
  function hbars(el, rows, { kind, href, sub, max } = {}) {
    el.replaceChildren();
    if (!rows.length) { el.appendChild(h("p", { class: "empty", text: "Nothing in this window." })); return; }
    const m = max || d3.max(rows, (r) => r.value) || 1;
    const scope = el.closest("section.panel")?.querySelector("h2")?.textContent?.trim() || kind || "bars";
    const grid = h("div", { class: "hbar" });
    for (const r of rows) {
      const k = `${scope}|${r.name}`;
      const name = href ? h("a", { href: href(r), title: r.name, text: r.name, "data-key": `${k}|n` }) : h("span", { class: "l", title: r.name, text: r.name, "data-key": `${k}|n` });
      grid.append(name,
        h("div", { class: "track", role: "img", "aria-label": `${r.name}: ${fmt.int(r.value)}` },
          h("div", { class: `fill ${kind || ""}`, "data-key": `${k}|f`, "data-flip": "width", style: { width: `${Math.max(0.5, (r.value / m) * 100)}%` } })),
        h("div", { class: "v" }, h("span", { "data-key": `${k}|v`, "data-num": r.value, "data-fmt": "int", text: fmt.int(r.value) }), sub ? sub(r) : null));
    }
    el.appendChild(grid);
    reveal(el, "h", kind || "bars");
  }

  // ---------- heatmap: rows x columns, one sequential hue; the number is printed in every cell wide enough
  function heat(el, { columns, rows }, { onRow, label = "claims" } = {}) {
    el.replaceChildren();
    if (!rows.length) { el.appendChild(h("p", { class: "empty", text: "Nothing in this window." })); return; }
    const W = el.clientWidth || 600;
    const rowH = 26, top = 22;
    const labW = Math.min(170, W * 0.28);
    const H = top + rows.length * rowH + 4;
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "group").attr("aria-label", `${label} by actor and period`);
    const x = d3.scaleBand(columns, [labW, W]).paddingInner(0.08);
    const max = d3.max(rows, (r) => d3.max(r.cells)) || 1;
    const ramp = SEQ();
    const color = d3.scaleQuantize([1, max], ramp);
    const step = Math.max(1, Math.ceil(columns.length / Math.floor((W - labW) / 54)));
    svg.append("g").selectAll("text").data(columns.filter((c, i) => i % step === 0)).join("text")
      .attr("x", (c) => x(c) + x.bandwidth() / 2).attr("y", 13).attr("text-anchor", "middle").attr("font-size", 11).attr("font-family", "var(--sans)")
      .attr("fill", "var(--muted)").text((c) => c);
    rows.forEach((r, i) => {
      const yy = top + i * rowH;
      const gl = svg.append("text").attr("x", labW - 8).attr("y", yy + rowH / 2 + 4).attr("text-anchor", "end").attr("font-size", 12.5)
        .attr("fill", onRow ? "var(--link)" : "var(--ink)").attr("text-decoration", onRow ? "underline" : null)
        .style("cursor", onRow ? "pointer" : null).text(r.name);
      if (onRow) gl.attr("tabindex", 0).attr("role", "link").attr("aria-label", `${r.name}, open profile`)
        .on("click", () => onRow(r)).on("keydown", (evt) => { if (evt.key === "Enter") onRow(r); });
      r.cells.forEach((v, j) => {
        const fill = v ? color(v) : "var(--well)";
        svg.append("rect").attr("x", x(columns[j])).attr("y", yy + 2).attr("width", x.bandwidth()).attr("height", rowH - 4)
          .attr("fill", fill).attr("stroke", "var(--grid)").attr("stroke-width", 1)
          .on("pointerenter", (evt) => tip.show(evt, `${r.name}, ${columns[j]}`, `${fmt.int(v)} ${label}`))
          .on("pointerleave", tip.hide);
        if (x.bandwidth() > 34 && v) {
          svg.append("text").attr("x", x(columns[j]) + x.bandwidth() / 2).attr("y", yy + rowH / 2 + 4).attr("text-anchor", "middle")
            .attr("font-size", 11).attr("font-family", "var(--sans)").attr("pointer-events", "none")
            .attr("fill", textOn(fill)).text(fmt.int(v));
        }
      });
    });
    const sc = h("div", { class: "scale" }, h("span", { text: "Fewer" }),
      h("span", { class: "ramp", "aria-hidden": "true" }, ramp.map((c) => h("span", { style: { background: c } }))), h("span", { text: `More (max ${fmt.int(max)})` }));
    el.appendChild(sc);
  }

  // ---------- world map. Countries with no claims are hatched, so "none" is a pattern, not a paler colour.
  let world = null;
  async function worldMap(el, rows, { label = "claims", onPick, by = "victim country" } = {}) {
    el.replaceChildren();
    world = world || await fetch("vendor/countries-110m.json").then((r) => r.json());
    const W = el.clientWidth || 600, H = Math.round(W * 0.5);
    const feats = topojson.feature(world, world.objects.countries).features.filter((f) => f.id !== "010");
    const proj = d3.geoNaturalEarth1().fitSize([W, H], { type: "FeatureCollection", features: feats });
    const path = d3.geoPath(proj);
    const byNum = new Map(rows.map((r) => [String(r.num).padStart(3, "0"), r]));
    const max = d3.max(rows, (r) => r.claims) || 1;
    const ramp = SEQ();
    // Fixed, log-spaced bins with round edges (1-4, 5-24, ...), so a colour means an amount: the quantile scale this
    // replaces coloured countries by rank, and the US (40% of victims) looked the same as a country with 1/20 of it.
    const nice = (v) => { const p = 10 ** Math.floor(Math.log10(v)); const m = v / p; return (m < 1.5 ? 1 : m < 3.5 ? 2.5 : m < 7.5 ? 5 : 10) * p; };
    const edges = [];
    for (let i = 1; i < ramp.length; i++) {
      const e = Math.round(nice(10 ** (Math.log10(max) * i / ramp.length)));
      if (e > 1 && e <= max && (!edges.length || e > edges[edges.length - 1])) edges.push(e);
    }
    const bins = ramp.slice(ramp.length - edges.length - 1);           // the darkest colours for the top bins
    const thr = d3.scaleThreshold(edges, bins);
    const color = (lg) => thr(Math.round(10 ** lg - 1));
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "img").attr("aria-label", `${label} by ${by}`);
    const pid = `hatch-${++seq}`;
    svg.append("defs").append("pattern").attr("id", pid).attr("width", 6).attr("height", 6).attr("patternUnits", "userSpaceOnUse")
      .attr("patternTransform", "rotate(45)").call((p) => {
        p.append("rect").attr("width", 6).attr("height", 6).attr("fill", "var(--well)");
        p.append("line").attr("x1", 0).attr("y1", 0).attr("x2", 0).attr("y2", 6).attr("stroke", "var(--rule)").attr("stroke-width", 1.5);
      });
    svg.append("g").selectAll("path").data(feats).join("path").attr("d", path)
      .attr("fill", (f) => (byNum.get(f.id) ? color(Math.log10(byNum.get(f.id).claims + 1)) : `url(#${pid})`))
      .attr("stroke", "var(--surface)").attr("stroke-width", 0.6)
      .style("cursor", (f) => (onPick && byNum.get(f.id) ? "pointer" : null))
      .on("pointerenter", (evt, f) => {
        const r = byNum.get(f.id);
        tip.show(evt, r ? r.name : f.properties.name, r ? `${fmt.int(r.claims)} ${label}` : `No ${label} recorded`);
        d3.select(evt.currentTarget).attr("stroke", "var(--ink)").attr("stroke-width", 1.2).raise();
      })
      .on("pointerleave", (evt) => { tip.hide(); d3.select(evt.currentTarget).attr("stroke", "var(--surface)").attr("stroke-width", 0.6); })
      .on("click", (evt, f) => { const r = byNum.get(f.id); if (r && onPick) onPick(r); });
    const ranges = bins.map((c, i) => {
      const lo = i === 0 ? 1 : edges[i - 1], hi = i < edges.length ? edges[i] - 1 : max;
      return [c, lo === hi ? fmt.int(lo) : `${fmt.int(lo)}–${fmt.int(hi)}`];
    });
    el.appendChild(h("div", { class: "scale binned", role: "list", "aria-label": `Colour key, ${label} per country` },
      ...ranges.map(([c, t]) => h("span", { role: "listitem" }, h("span", { class: "swatch", "aria-hidden": "true", style: { background: c } }), t)),
      h("span", { role: "listitem" }, h("span", { class: "swatch", "aria-hidden": "true", style: { background: "repeating-linear-gradient(45deg, var(--well) 0 2px, var(--rule) 2px 3px)" } }), "none recorded")));
  }

  return { panel, renderTable, reveal, timeBars, stackBars, hbars, heat, worldMap, css, textOn, contrast };
})();
