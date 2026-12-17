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

  // ---------- v20 CSV export. toCSV is pure (RFC 4180, CRLF, no BOM); downloadCSV adds the BOM and starts the download.
  // A column with render() exports what it shows (its text), so a hidden victim name stays hidden; otherwise the raw
  // value (numbers unformatted, dates ISO). A text cell that a spreadsheet would read as a formula gets a leading '.
  const csvText = (t) => (/[",\r\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t);
  function csvCell(c, r) {
    let v;
    if (c.render) { const x = c.render(r); v = x instanceof Node ? x.textContent : x; } else v = r[c.key];
    if (v == null) return "";
    if (typeof v === "number") return Number.isFinite(v) ? String(v) : "";
    let t = String(v);
    if (t === "\u2014" || t === "\u2013") return "";                // a lone dash means "empty": the CSV leaves the cell empty
    if (/^[=+\-@\t\r]/.test(t)) t = "'" + t;
    return csvText(t);
  }
  function toCSV(columns, rows) {
    const head = columns.map((c) => csvText(String(c.label ?? c.key ?? "")));
    return [head, ...rows.map((r) => columns.map((c) => csvCell(c, r)))].map((l) => l.join(",")).join("\r\n") + "\r\n";
  }
  function downloadCSV(filename, columns, rows) {
    const blob = new Blob(["\uFEFF", toCSV(columns, rows)], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = h("a", { href: url, download: filename, class: "sr-only", tabindex: "-1", "aria-hidden": "true" });
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 4000);
    if (App.sound && typeof App.sound.play === "function") { try { App.sound.play("tick"); } catch (e) { /* sound is optional */ } }
    App.announce(`Downloaded ${filename}.`);
  }
  const slug = (t) => String(t || "table").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60).replace(/-+$/, "") || "table";
  const csvName = (title) => `cybercrime-${App.state.page}-${slug(title)}-${App.state.start}-to-${App.state.end}.csv`;
  const csvButton = (title, get) => h("button", { type: "button", class: "btn secondary small csv-btn", text: "CSV",
    "aria-label": `Download ${title || "this table"} as CSV`,
    onclick: () => { const t = get(); downloadCSV(csvName(title), t.columns, t.rows); } });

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
   * @param {Function} [o.table] returns {columns, rows} for the Table view; also adds a CSV button that exports the same table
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
      h("div", { class: "panel-head" }, h("div", { class: "grow" }, heading), toggle, table ? csvButton(title, table) : null), region);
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
    // v21: a panel narrower than 520px (set from its own width, not the window's) puts Chart | Table | CSV under the title
    if (table && typeof ResizeObserver === "function") {
      const ro = new ResizeObserver(() => {
        if (!el.isConnected) { ro.disconnect(); return; }
        const w = el.clientWidth;
        el.classList.toggle("narrow", w > 0 && w < 520);
      });
      ro.observe(el);
    }
    return { el, body, note: noteEl, setOpen };
  }

  // v21: core.js (watchEdges) adds the "more" fade classes whenever a box overflows by more than 2px, so a table that is 3px
  // too wide fades its last column for nothing. This keeps the fade for a real overflow only (more than 8px): whenever the
  // classes change on a box that overflows by 8px or less, they are taken off again.
  function edgeGuard(wrap) {
    if (typeof MutationObserver !== "function") return;
    let busy = false;
    const mo = new MutationObserver(() => {
      if (busy) return;
      if (!wrap.isConnected) { mo.disconnect(); return; }
      if (wrap.scrollWidth - wrap.clientWidth <= 8 && (wrap.classList.contains("more-left") || wrap.classList.contains("more-right"))) {
        busy = true; wrap.classList.remove("more-left", "more-right"); busy = false;
        mo.takeRecords();
      }
    });
    mo.observe(wrap, { attributes: true, attributeFilter: ["class"] });
  }

  // ---------- table
  function renderTable(el, { columns, rows, onRow, sortable = true, initialSort, caption, csv }) {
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
    if (csv) el.appendChild(h("div", { class: "table-tools" }, csvButton(csv, () => ({ columns, rows }))));   // exports exactly the rows passed in
    const wrap = h("div", { class: "tablewrap" }, tbl);       // scrolls sideways on narrow screens
    edgeGuard(wrap);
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
        boxShadow: "0 0 0 1px rgba(255,245,245,.28), 0 4px 14px rgba(0,0,0,.28)", willChange: "transform" });   // digits stay proportional: this font spaces out punctuation in a fixed-width figure setting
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

  // ---------- v21 roving tabindex: a chart with many marks is ONE tab stop (the latest mark, or the one last used). Arrow keys
  // move between marks, Home and End jump to the ends; Enter and Space keep whatever the mark already did, and the focused
  // mark shows its tooltip through its own focus handler. `nodes` are DOM elements in reading order.
  function roving(nodes, { prev = ["ArrowLeft"], next = ["ArrowRight"], start = nodes.length - 1 } = {}) {
    if (!nodes.length) return;
    let cur = Math.max(0, Math.min(nodes.length - 1, start));
    const go = (i) => { nodes[cur].setAttribute("tabindex", "-1"); cur = i; nodes[i].setAttribute("tabindex", "0"); nodes[i].focus(); };
    nodes.forEach((n, i) => {
      n.setAttribute("tabindex", i === cur ? "0" : "-1");
      n.addEventListener("focus", () => { if (i !== cur) { nodes[cur].setAttribute("tabindex", "-1"); cur = i; n.setAttribute("tabindex", "0"); } });
      n.addEventListener("keydown", (e) => {
        if (e.altKey || e.ctrlKey || e.metaKey) return;
        let to = -1;
        if (next.includes(e.key)) to = Math.min(nodes.length - 1, i + 1);
        else if (prev.includes(e.key)) to = Math.max(0, i - 1);
        else if (e.key === "Home") to = 0;
        else if (e.key === "End") to = nodes.length - 1;
        if (to < 0) return;
        e.preventDefault();
        if (to !== i) go(to);
      });
    });
  }
  const ARROWS = "The chart is one Tab stop: use the Left and Right arrow keys to move between columns, Home and End to jump to the first or last. The Table button lists every value.";

  // ---------- bars over time
  // granularity: day | week | month | year. valueFmt / tickFmt format the values in tooltips and on the axis (dollars, compact
  // numbers); the default is a plain count. A year bucket's t is "2024".
  function timeBars(el, buckets, { granularity, events = [], height = 220, end, color = "var(--ink-2)", label = "claims",
                                   bySource = false, onPick, runs = [], valueFmt = fmt.int, tickFmt = fmt.int } = {}) {
    el.replaceChildren();
    // v21: an all-zero series draws no bare 0 to 1 axis. Missing data and a real zero are different statements: a period no
    // crawler covered is "no data"; periods that were covered and counted nothing are zeros.
    if (!buckets.length || buckets.every((b) => b.no_data)) { el.appendChild(h("p", { class: "empty", text: "No data in this window." })); return; }
    if (!buckets.some((b) => b.claims > 0)) { el.appendChild(h("p", { class: "empty", text: "Zero in every period of this window." })); return; }
    const W = el.clientWidth || 600;
    const M = { t: 22, r: 8, b: 26, l: 44 };
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${height}`).attr("role", "group")
      .attr("aria-label", `${label} per ${granularity}. ${ARROWS}`);
    const x = d3.scaleBand(buckets.map((b) => b.t), [M.l, W - M.r]).paddingInner(buckets.length > 80 ? 0.12 : 0.22);
    const max = d3.max(buckets, (b) => b.claims) || 1;
    const y = d3.scaleLinear([0, max], [height - M.b, M.t]).nice(4);
    const g = svg.append("g").attr("class", "grid");
    for (const t of y.ticks(4).filter(Number.isInteger)) {
      g.append("line").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(t)).attr("y2", y(t));
      svg.append("text").attr("x", M.l - 6).attr("y", y(t) + 4).attr("text-anchor", "end").attr("class", "tick-label")
        .attr("fill", "var(--muted)").attr("font-size", 12).attr("font-family", "var(--sans)").text(tickFmt(t));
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
    const every = granularity === "year" ? Math.max(1, Math.ceil(40 / ((W - M.l - M.r) / buckets.length))) : Math.ceil(buckets.length / Math.max(2, Math.floor(W / 90)));   // v21: years every ~40px, counted back from the latest
    const lab = (t) => granularity === "year" ? t : granularity === "month" ? fmt.month(t) : fmt.date(t).replace(/ \d{4}$/, "");
    svg.append("g").selectAll("text").data(buckets.filter((b, i) => (granularity === "year" ? (buckets.length - 1 - i) : i) % every === 0)).join("text")
      .attr("x", (b) => x(b.t) + bw / 2).attr("y", height - 8).attr("text-anchor", "middle").attr("fill", "var(--muted)")
      .attr("font-size", 12).attr("font-family", "var(--sans)").text((b) => lab(b.t));
    // reference events
    const evg = svg.append("g");
    events.forEach((e) => {
      const t = buckets.find((b) => e.date >= b.t && e.date <= bucketEnd(b.t));
      if (!t) return;
      const ex = x(t.t) + bw / 2;
      evg.append("line").attr("x1", ex).attr("x2", ex).attr("y1", M.t - 6).attr("y2", height - M.b).attr("stroke", "var(--ink)").attr("stroke-width", 1);
      const tx = evg.append("text").attr("y", M.t - 10).attr("font-size", 12).attr("fill", "var(--ink)").text(e.label);
      const w = tx.node().getComputedTextLength();
      tx.attr("x", ex + 4 + w > W - M.r ? ex - 4 - w : ex + 4);
    });
    // hover/focus layer: the whole column is the target, and it carries its value for keyboard users
    const span = (b) => granularity === "year" ? b.t : granularity === "day" ? fmt.date(b.t) : granularity === "month" ? fmt.month(b.t) : `Week of ${fmt.date(b.t)}`;
    const shown = (b) => `${valueFmt(b.claims)}${label ? " " + label : ""}`;
    svg.append("g").selectAll("rect").data(buckets).join("rect").attr("class", "hit")
      .attr("x", (b) => x(b.t) - (x.step() - bw) / 2).attr("width", x.step()).attr("y", M.t).attr("height", height - M.t - M.b)
      .attr("fill", "transparent")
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
    roving(svg.selectAll("rect.hit").nodes());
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
      .attr("aria-label", `${label} per ${granularity}, by ${by}. ${ARROWS}`);
    const x = d3.scaleBand(buckets.map((b) => b.t), [M.l, W - M.r]).paddingInner(buckets.length > 80 ? 0.1 : 0.2);
    const y = d3.scaleLinear([0, d3.max(buckets, total) || 1], [height - M.b, M.t]).nice(4);
    const g = svg.append("g").attr("class", "grid");
    for (const t of y.ticks(4).filter(Number.isInteger)) {
      g.append("line").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(t)).attr("y2", y(t));
      svg.append("text").attr("x", M.l - 6).attr("y", y(t) + 4).attr("text-anchor", "end").attr("fill", "var(--muted)")
        .attr("font-size", 12).attr("font-family", "var(--sans)").text(fmt.int(t));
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
    const every = granularity === "year" ? Math.max(1, Math.ceil(40 / ((W - M.l - M.r) / buckets.length))) : Math.ceil(buckets.length / Math.max(2, Math.floor(W / 90)));   // v21: years every ~40px, counted back from the latest
    const lab = (t) => granularity === "year" ? t : granularity === "month" ? fmt.month(t) : fmt.date(t).replace(/ \d{4}$/, "");
    svg.append("g").selectAll("text").data(buckets.filter((b, i) => (granularity === "year" ? (buckets.length - 1 - i) : i) % every === 0)).join("text")
      .attr("x", (b) => x(b.t) + bw / 2).attr("y", height - 8).attr("text-anchor", "middle").attr("fill", "var(--muted)")
      .attr("font-size", 12).attr("font-family", "var(--sans)").text((b) => lab(b.t));
    const span = (b) => granularity === "year" ? b.t : granularity === "day" ? fmt.date(b.t) : granularity === "month" ? fmt.month(b.t) : `Week of ${fmt.date(b.t)}`;
    const bucketEnd = (t) => {
      if (t.length === 4) return `${t}-12-31`;
      const d = new Date(t + (t.length === 7 ? "-01" : "") + "T00:00:00Z");
      if (granularity === "month") d.setUTCMonth(d.getUTCMonth() + 1); else d.setUTCDate(d.getUTCDate() + (granularity === "week" ? 7 : 1));
      return new Date(d - 864e5).toISOString().slice(0, 10);
    };
    svg.append("g").selectAll("rect").data(buckets).join("rect").attr("class", "hit")
      .attr("x", (b) => x(b.t) - (x.step() - bw) / 2).attr("width", x.step()).attr("y", M.t).attr("height", height - M.t - M.b)
      .attr("fill", "transparent").attr("role", onPick ? "button" : "img")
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
    roving(svg.selectAll("rect.hit").nodes());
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
      .attr("x", (c) => x(c) + x.bandwidth() / 2).attr("y", 13).attr("text-anchor", "middle").attr("font-size", 12).attr("font-family", "var(--sans)")
      .attr("fill", "var(--muted)").text((c) => c);
    const rowLinks = [];
    rows.forEach((r, i) => {
      const yy = top + i * rowH;
      const gl = svg.append("text").attr("x", labW - 8).attr("y", yy + rowH / 2 + 4).attr("text-anchor", "end").attr("font-size", 12.5)
        .attr("fill", onRow ? "var(--link)" : "var(--ink)").attr("text-decoration", onRow ? "underline" : null)
        .style("cursor", onRow ? "pointer" : null).text(r.name);
      if (onRow) gl.attr("role", "link").attr("aria-label", `${r.name}, open profile`)
        .on("click", () => onRow(r)).on("keydown", (evt) => { if (evt.key === "Enter") onRow(r); });
      if (onRow) rowLinks.push(gl.node());
      r.cells.forEach((v, j) => {
        const fill = v ? color(v) : "var(--well)";
        svg.append("rect").attr("x", x(columns[j])).attr("y", yy + 2).attr("width", x.bandwidth()).attr("height", rowH - 4)
          .attr("fill", fill).attr("stroke", "var(--grid)").attr("stroke-width", 1)
          .on("pointerenter", (evt) => tip.show(evt, `${r.name}, ${columns[j]}`, `${fmt.int(v)} ${label}`))
          .on("pointerleave", tip.hide);
        if (x.bandwidth() > 34 && v) {
          svg.append("text").attr("x", x(columns[j]) + x.bandwidth() / 2).attr("y", yy + rowH / 2 + 4).attr("text-anchor", "middle")
            .attr("font-size", 12).attr("font-family", "var(--sans)").attr("pointer-events", "none")
            .attr("fill", textOn(fill)).text(fmt.int(v));
        }
      });
    });
    roving(rowLinks, { prev: ["ArrowUp"], next: ["ArrowDown"], start: 0 });          // the row names are one Tab stop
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

  // ---------- v20 posting calendar: one cell per day, a column per ISO week (Monday first), the --seq ramp on claims.
  // A day with no crawler data is hatched (missing, not zero); a holiday carries an ink outline. The Table twin lists the days.
  const DOW = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
  const HATCH = "repeating-linear-gradient(45deg, var(--well) 0 2px, var(--rule) 2px 3px)";
  function calendar(el, data, { onPick } = {}) {
    el.replaceChildren();
    const days = (data && data.days) || [];
    if (!days.length) { el.appendChild(h("p", { class: "empty", text: "Nothing in this window." })); return; }
    const parse = (d) => new Date(d + "T00:00:00Z");
    const dow0 = (parse(days[0].d).getUTCDay() + 6) % 7;
    const weeks = Math.floor((days.length - 1 + dow0) / 7) + 1;
    const holidays = new Map();
    for (const hd of data.holidays || []) holidays.set(hd.d, [...(holidays.get(hd.d) || []), hd.name]);
    const W = el.clientWidth || 600, GAP = 2, labW = 34, top = 18;
    const fit = Math.floor((W - labW) / weeks) - GAP;
    const cell = Math.max(9, Math.min(16, fit)), step = cell + GAP;
    const natural = labW + weeks * step;
    const scrolls = fit < 9;
    const H = top + 7 * step;
    const long = (d) => { const t = parse(d); return `${DOW[(t.getUTCDay() + 6) % 7]} ${t.getUTCDate()} ${MONTHS[t.getUTCMonth()]} ${t.getUTCFullYear()}`; };
    const claims = days.reduce((a, d) => a + (d.no_data ? 0 : d.claims), 0);
    const best = (data.weekday || []).reduce((a, w) => (!a || w.mean > a.mean ? w : a), null);
    const weekend = data.weekend_share == null ? "no claims to share out" : `weekends ${fmt.pct(data.weekend_share, 0)} of claims`;
    const label = `Posting calendar: ${fmt.int(days.length)} days, ${fmt.int(claims)} claims${best ? `; busiest weekday ${best.label} (${best.mean.toFixed(1)} a day)` : ""}; ${weekend}. The Table button lists every day.`;
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${scrolls ? natural : W} ${H}`).attr("role", "img").attr("aria-label", label)
      .attr("class", "cal").attr("width", scrolls ? natural : null).attr("height", scrolls ? H : null);
    const pid = `hatch-${++seq}`;
    svg.append("defs").append("pattern").attr("id", pid).attr("width", 6).attr("height", 6).attr("patternUnits", "userSpaceOnUse")
      .attr("patternTransform", "rotate(45)").call((p) => {
        p.append("rect").attr("width", 6).attr("height", 6).attr("fill", "var(--well)");
        p.append("line").attr("x1", 0).attr("y1", 0).attr("x2", 0).attr("y2", 6).attr("stroke", "var(--rule)").attr("stroke-width", 1.5);
      });
    const ramp = SEQ();
    const max = d3.max(days, (d) => (d.no_data ? 0 : d.claims)) || 1;
    const color = d3.scaleQuantize([1, Math.max(2, max)], ramp);
    [0, 2, 4].forEach((r) => svg.append("text").attr("x", labW - 6).attr("y", top + r * step + cell - 2).attr("text-anchor", "end")
      .attr("font-size", 12).attr("font-family", "var(--sans)").attr("fill", "var(--muted)").text(DOW[r].slice(0, 3)));
    // month labels above the first column of each month; a label that would touch the next one is dropped
    const marks = [];
    days.forEach((d, i) => {
      const col = Math.floor((i + dow0) / 7), m = d.d.slice(0, 7);
      if (!marks.length || marks[marks.length - 1].m !== m) marks.push({ m, col });
    });
    const yearOf = (m) => m.slice(0, 4);
    const shown = [];                       // a label that would run into the next month's is dropped in favour of the later one
    for (const mk of marks) {
      while (shown.length) {
        const last = shown[shown.length - 1], prev = shown[shown.length - 2];
        const wide = !prev || yearOf(prev.m) !== yearOf(last.m);
        if ((mk.col - last.col) * step < (wide ? 54 : 30)) shown.pop(); else break;
      }
      shown.push(mk);
    }
    svg.append("g").selectAll("text").data(shown).join("text").attr("x", (mk) => labW + mk.col * step).attr("y", 11)
      .attr("font-size", 12).attr("font-family", "var(--sans)").attr("fill", "var(--muted)")
      .text((mk, i) => MONTHS[+mk.m.slice(5) - 1].slice(0, 3) + (i === 0 || yearOf(mk.m) !== yearOf(shown[i - 1].m) ? ` ${yearOf(mk.m)}` : ""));
    svg.append("g").selectAll("rect").data(days.map((d, i) => ({ ...d, col: Math.floor((i + dow0) / 7), row: (i + dow0) % 7 }))).join("rect")
      .attr("x", (d) => labW + d.col * step).attr("y", (d) => top + d.row * step).attr("width", cell).attr("height", cell).attr("rx", 2)
      .attr("fill", (d) => (d.no_data ? `url(#${pid})` : d.claims ? color(d.claims) : "var(--well)"))
      .attr("stroke", (d) => (holidays.has(d.d) ? "var(--ink)" : "var(--grid)")).attr("stroke-width", (d) => (holidays.has(d.d) ? 1.5 : 0.5))
      .attr("class", (d) => (holidays.has(d.d) ? "day holiday" : "day"))
      .style("cursor", (d) => (onPick && !d.no_data ? "pointer" : null))
      .on("pointerenter", (evt, d) => {
        const rows = [];
        if (d.no_data) rows.push({ text: "No crawler data" });
        for (const n of holidays.get(d.d) || []) rows.push({ text: n });
        tip.show(evt, long(d.d), d.no_data ? "No data" : `${fmt.int(d.claims)} ${d.claims === 1 ? "claim" : "claims"}`, rows);
        if (holidays.has(d.d)) d3.select(evt.currentTarget).raise();
      })
      .on("pointerleave", tip.hide)
      .on("click", (evt, d) => { if (onPick && !d.no_data) onPick(d.d); });
    const sw = (style, cls) => h("span", { class: `swatch ${cls || ""}`, "aria-hidden": "true", style });
    const wrap = h("div", { class: scrolls ? "scroll cal-scroll" : "cal-wrap" });
    wrap.appendChild(svg.node());
    el.appendChild(wrap);
    if (scrolls) App.scrollable(wrap, "Posting calendar");
    el.appendChild(h("div", { class: "scale binned", role: "list", "aria-label": "Colour key, claims per day" },
      h("span", { role: "listitem" }, h("span", { class: "ramp", "aria-hidden": "true" }, [{ background: "var(--well)" }, ...ramp.map((c) => ({ background: c }))].map((st) => h("span", { style: st }))),
        `Fewer to more (max ${fmt.int(max)} a day)`),
      h("span", { role: "listitem" }, sw({ background: HATCH }), "No crawler data"),
      h("span", { role: "listitem" }, sw(null, "cal-holiday"), "Holiday")));
  }

  // ---------- v20 sector x country: a real table, each count a link to the claims behind it. Colour is a second cue only.
  function matrix(el, data, { href, label = "claims" } = {}) {
    el.replaceChildren();
    const rows = (data && data.rows) || [], cols = (data && data.cols) || [];
    if (!rows.length || !cols.length) { el.appendChild(h("p", { class: "empty", text: "Nothing in this window." })); return; }
    const cells = data.cells || [];
    // a count is printed on every cell, so only ramp steps that carry ink or surface text at 4.5:1 are used (the mid step does not)
    const ramp = SEQ().filter((c) => Math.max(contrast(css("--ink"), c), contrast(css("--surface"), c)) >= 4.5);
    let top = 0;
    for (const r of cells) for (const n of r) top = Math.max(top, n);
    const lo = Math.log10(2), hi = Math.max(lo + 0.001, Math.log10(top + 1));
    const color = d3.scaleQuantize([lo, hi], ramp);
    const tbl = h("table", { class: "matrix" });
    tbl.appendChild(h("caption", { class: "sr-only", text: `Sector by victim country, ${label} (each count opens the claims)` }));
    tbl.appendChild(h("thead", {}, h("tr", {}, h("th", { scope: "col", class: "corner", text: "Sector" }),
      ...cols.map((c) => h("th", { scope: "col", class: "r", title: c.name }, h("span", { text: c.name }))),
      h("th", { scope: "col", class: "r tot", text: "All countries" }))));
    const body = h("tbody");
    rows.forEach((r, i) => {
      const tr = h("tr", {}, h("th", { scope: "row", text: r.name }));
      cols.forEach((c, j) => {
        const n = (cells[i] && cells[i][j]) || 0;
        if (!n) { tr.appendChild(h("td", { class: "r zero" }, h("span", { text: "–", "aria-hidden": "true" }), h("span", { class: "sr-only", text: "0" }))); return; }
        const bg = color(Math.log10(n + 1));
        const share = r.total ? Math.round((n / r.total) * 100) : 0;
        const text = `${r.name}, ${c.name}: ${fmt.int(n)} ${label} (${share}% of the sector's). Opens the ${label}.`;
        const a = h("a", { href: href ? href(r, c) : "#", text: fmt.int(n), "aria-label": text, style: { background: bg, color: textOn(bg) } });
        const tipText = () => `${fmt.int(n)} ${label}, ${share}% of the sector's`;
        a.addEventListener("pointerenter", (evt) => tip.show(evt, `${r.name}, ${c.name}`, tipText()));
        a.addEventListener("focus", (evt) => tip.show(evt, `${r.name}, ${c.name}`, tipText()));
        a.addEventListener("pointerleave", tip.hide);
        a.addEventListener("blur", tip.hide);
        tr.appendChild(h("td", { class: "r" }, a));
      });
      tr.appendChild(h("td", { class: "r tot", text: fmt.int(r.total) }));
      body.appendChild(tr);
    });
    body.appendChild(h("tr", { class: "totals" }, h("th", { scope: "row", text: "All sectors" }),
      ...cols.map((c) => h("td", { class: "r tot", text: fmt.int(c.total) })), h("td", { class: "r tot", text: "" })));
    tbl.appendChild(body);
    const wrap = h("div", { class: "tablewrap matrix-wrap" }, tbl);
    edgeGuard(wrap);
    el.appendChild(wrap);
    if (!el.closest(".scroll")) App.scrollable(wrap, "Sector by country matrix");
    el.appendChild(h("div", { class: "scale" }, h("span", { text: "Fewer" }),
      h("span", { class: "ramp", "aria-hidden": "true" }, ramp.map((c) => h("span", { style: { background: c } }))), h("span", { text: `More (max ${fmt.int(top)})` })));
  }

  // ---------- v20 ransom payments: family -> year, a two-column Sankey drawn by hand (no library).
  const money = (n) => (n >= 1e9 ? `$${(n / 1e9).toFixed(n >= 1e10 ? 0 : 1)}B` : n >= 1e6 ? `$${(n / 1e6).toFixed(n >= 1e7 ? 0 : 1)}M` : n >= 1e3 ? `$${Math.round(n / 1e3)}K` : `$${Math.round(n)}`);
  function flows(el, data, { href } = {}) {
    el.replaceChildren();
    const fams = ((data && data.families) || []).filter((f) => f.usd > 0), years = (data && data.years) || [], links = ((data && data.links) || []).filter((l) => l.usd > 0);
    if (!data || !data.loaded || !fams.length || !years.length) { el.appendChild(h("p", { class: "empty", text: "No payment records are loaded." })); return; }
    const W = el.clientWidth || 700, small = W < 640, fs = 12;
    let height = Math.max(440, 22 * Math.max(fams.length, years.length));   // grows below until every node of 1% or more fits its label
    const labL = small ? Math.min(120, W * 0.3) : Math.min(240, W * 0.3), labR = small ? 36 : 96, NW = 10, GAP = 6, pad = 8;
    const xl = labL, xr = W - labR - NW;
    const famSum = new Map(fams.map((f) => [f.key, 0])), yearSum = new Map(years.map((y) => [y.year, 0]));
    const useLinks = links.filter((l) => famSum.has(l.family) && yearSum.has(l.year));
    for (const l of useLinks) { famSum.set(l.family, famSum.get(l.family) + l.usd); yearSum.set(l.year, yearSum.get(l.year) + l.usd); }
    const total = d3.sum([...famSum.values()]) || 1;
    // v21: every node of 1% or more of the total is labelled, so it is at least MINH tall; the chart grows until all of them fit
    const MINH = 12, SHARE = 0.01, labelled = (v) => v / total >= SHARE;
    const heightOf = (v, kk) => Math.max(v * kk, labelled(v) ? MINH : 0);
    const need = (vals, kk) => vals.reduce((a, v) => a + heightOf(v, kk), 0) + GAP * (vals.length - 1);
    let avail, k;
    for (let i = 0; i < 12; i++) {
      avail = height - 2 * pad;
      k = Math.min((avail - GAP * (fams.length - 1)) / total, (avail - GAP * (years.length - 1)) / total);
      const over = Math.max(need([...famSum.values()], k), need([...yearSum.values()], k)) - avail;
      if (over <= 0 || height >= 1600) break;
      height += Math.ceil(over) + 4;
    }
    const place = (items, sumOf, key) => {
      const used = items.reduce((a, it) => a + heightOf(sumOf(it), k), 0) + GAP * (items.length - 1);
      let y = pad + Math.max(0, (avail - used) / 2);
      const out = new Map();
      for (const it of items) { const hh = heightOf(sumOf(it), k); out.set(key(it), { y, h: hh, cur: y + (hh - sumOf(it) * k) / 2 }); y += hh + GAP; }   // ribbons sit centred in a node that was made taller
      return out;
    };
    const L = place(fams, (f) => famSum.get(f.key), (f) => f.key);
    const R = place(years, (y) => yearSum.get(y.year), (y) => y.year);
    const famOrder = new Map(fams.map((f, i) => [f.key, i]));
    const ordered = [...useLinks].sort((a, b) => a.year - b.year || famOrder.get(a.family) - famOrder.get(b.family));
    const byFamily = [...useLinks].sort((a, b) => famOrder.get(a.family) - famOrder.get(b.family) || a.year - b.year);
    const lp = new Map(), rp = new Map();
    for (const l of byFamily) { const n = L.get(l.family); lp.set(l, n.cur); n.cur += l.usd * k; }
    for (const l of ordered) { const n = R.get(l.year); rp.set(l, n.cur); n.cur += l.usd * k; }
    const famName = new Map(fams.map((f) => [f.key, f.label]));
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${height}`).attr("role", "group").attr("class", "flows")
      .attr("aria-label", "Ransom payments by family and year: each ribbon joins a family to a year in which its wallets were paid. The Table button lists every figure.");
    const focusable = useLinks.length <= 60;
    const baseOp = (l) => (l.family === "unlabeled" ? 0.22 : 0.28), hotOp = (l) => (l.family === "unlabeled" ? 0.5 : 0.6);
    const xm = (xl + NW + xr) / 2, x0 = xl + NW;
    svg.append("g").selectAll("path").data(useLinks).join("path").attr("class", "rib")
      .attr("d", (l) => { const a = lp.get(l), b = rp.get(l), t = l.usd * k;
        return `M${x0},${a}C${xm},${a} ${xm},${b} ${xr},${b}L${xr},${b + t}C${xm},${b + t} ${xm},${a + t} ${x0},${a + t}Z`; })
      .attr("fill", (l) => (l.family === "unlabeled" ? "var(--muted)" : "var(--k-wallet)")).attr("fill-opacity", baseOp)
      .attr("role", focusable ? "img" : null)
      .attr("aria-label", focusable ? (l) => `${famName.get(l.family)} in ${l.year}: ${money(l.usd)} in ${fmt.int(l.payments)} payments` : null)
      .on("pointerenter focus", (evt, l) => {
        d3.select(evt.currentTarget).attr("fill-opacity", hotOp(l));
        tip.show(evt, `${famName.get(l.family)} in ${l.year}`, money(l.usd), [{ text: `${fmt.int(l.payments)} payments` }]);
      })
      .on("pointerleave blur", (evt, l) => { d3.select(evt.currentTarget).attr("fill-opacity", baseOp(l)); tip.hide(); });
    if (focusable) roving(svg.selectAll("path.rib").nodes(), { prev: ["ArrowLeft", "ArrowUp"], next: ["ArrowRight", "ArrowDown"], start: 0 });   // one Tab stop, arrows between ribbons
    const nodeTip = (evt, title, usd, pay) => tip.show(evt, title, money(usd), pay != null ? [{ text: `${fmt.int(pay)} payments` }] : []);
    const nodes = svg.append("g");
    for (const f of fams) {
      const n = L.get(f.key);
      nodes.append("rect").attr("x", xl).attr("y", n.y).attr("width", NW).attr("height", Math.max(1, n.h)).attr("fill", "var(--k-wallet)")
        .on("pointerenter", (evt) => nodeTip(evt, f.label, f.usd, f.payments)).on("pointerleave", tip.hide);
      if (!labelled(famSum.get(f.key))) continue;
      const suffix = small ? "" : ` ${money(f.usd)}`;
      const maxCh = Math.max(6, Math.floor((labL - 8) / (fs * 0.56)));
      const shown = f.label.length + suffix.length > maxCh ? f.label.slice(0, Math.max(3, maxCh - suffix.length - 1)) + "…" + suffix : f.label + suffix;
      const link = f.actor_id && href;
      const parent = link ? nodes.append("a").attr("href", href(f.actor_id)).attr("class", "flow-link") : nodes;
      parent.append("text").attr("x", xl - 6).attr("y", n.y + n.h / 2 + 4).attr("text-anchor", "end").attr("font-size", fs).attr("font-family", "var(--sans)")
        .attr("fill", link ? "var(--link)" : "var(--ink)").attr("text-decoration", link ? "underline" : null).text(shown.trim());
    }
    for (const y of years) {
      const n = R.get(y.year);
      nodes.append("rect").attr("x", xr).attr("y", n.y).attr("width", NW).attr("height", Math.max(1, n.h)).attr("fill", "var(--ink-2)")
        .on("pointerenter", (evt) => nodeTip(evt, String(y.year), y.usd, y.payments)).on("pointerleave", tip.hide);
      if (!labelled(yearSum.get(y.year))) continue;
      nodes.append("text").attr("x", xr + NW + 6).attr("y", n.y + n.h / 2 + 4).attr("font-size", fs).attr("font-family", "var(--sans)").attr("fill", "var(--ink)")
        .text(small ? String(y.year) : `${y.year} ${money(y.usd)}`);
    }
  }

  return { panel, renderTable, reveal, timeBars, stackBars, hbars, heat, worldMap, calendar, matrix, flows, toCSV, downloadCSV, css, textOn, contrast };
})();
