// Shared chart pieces. Thin marks, hairline grid, one hue per job; every chart has a hover layer
// and a table twin (the "Table" toggle), so no value is only reachable by hovering.
const Charts = (() => {
  const { h, fmt, tip } = App;
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const SEQ = () => [1, 2, 3, 4, 5, 6].map((i) => css(`--seq-${i}`));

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
  let panelSeq = 0;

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
    const body = h("div", { class: "chart" });
    const tableBox = h("div", { class: "hidden scroll" });
    const noteEl = h("p", { class: "note" });
    if (note) noteEl.textContent = note;
    let showing = "chart";
    const toggle = table ? h("button", { class: "toggle", type: "button", "aria-pressed": "false", text: "Table",
      onclick: () => {
        showing = showing === "chart" ? "table" : "chart";
        toggle.textContent = showing === "chart" ? "Table" : "Chart";
        toggle.setAttribute("aria-pressed", String(showing === "table"));
        body.classList.toggle("hidden", showing === "table");
        tableBox.classList.toggle("hidden", showing === "chart");
        if (showing === "table") { tableBox.replaceChildren(); renderTable(tableBox, table()); }
      } }) : null;

    const canCollapse = collapsible && !!title;
    const key = `${App.state.page}:${title}`;
    let isOpen = canCollapse && key in openState ? !!openState[key] : true;
    if (canCollapse && !(key in openState)) isOpen = open;
    const id = `panel-body-${++panelSeq}`;
    const inner = h("div", { class: "panel-inner" }, noteEl, body, tableBox);
    const region = h("div", { class: "panel-body", id }, inner);
    const heading = !title ? null : canCollapse
      ? h("h2", {}, h("button", { class: "disclose", type: "button", "aria-expanded": String(isOpen), "aria-controls": id,
          onclick: () => setOpen(!isOpen, true) },
          h("span", { class: "chev", "aria-hidden": "true" }),
          h("span", { text: title })))
      : h("h2", { text: title });
    const el = h("section", { class: `panel span-${span}${flat ? " flat" : ""}${canCollapse ? " collapsible" : ""}` },
      h("div", { class: "panel-head" }, h("div", { class: "grow" }, heading), toggle), region);
    // chevron: static markup parsed as SVG (h() makes HTML-namespace elements), inherits currentColor in both themes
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
  function renderTable(el, { columns, rows, onRow, sortable = true, initialSort }) {
    let sortKey = initialSort?.key, dir = initialSort?.dir || -1;
    const tbl = h("table");
    const draw = () => {
      const sorted = sortKey ? [...rows].sort((a, b) => {
        const x = a[sortKey], y = b[sortKey];
        return (typeof x === "number" && typeof y === "number" ? x - y : String(x ?? "").localeCompare(String(y ?? ""))) * dir;
      }) : rows;
      const thead = h("thead", {}, h("tr", {}, columns.map((c) => {
        const label = sortable ? h("button", { type: "button", onclick: () => { dir = sortKey === c.key ? -dir : -1; sortKey = c.key; draw(); },
          text: c.label + (sortKey === c.key ? (dir > 0 ? " ▲" : " ▼") : "") }) : c.label;
        return h("th", { class: c.align === "r" ? "r" : null, scope: "col",
          "aria-sort": sortKey === c.key ? (dir > 0 ? "ascending" : "descending") : null }, label);
      })));
      const tbody = h("tbody", {}, sorted.map((r) => h("tr", { class: onRow ? "click" : null, onclick: onRow ? () => onRow(r) : null,
        tabindex: onRow ? 0 : null, onkeydown: onRow ? (e) => { if (e.key === "Enter") onRow(r); } : null },
        columns.map((c) => {
          const v = c.render ? c.render(r) : c.fmt ? c.fmt(r[c.key]) : r[c.key];
          return h("td", { class: c.align === "r" ? "r" : c.cls || null }, v instanceof Node ? v : (v ?? "—"));
        }))));
      tbl.replaceChildren(thead, tbody);
    };
    draw();
    el.appendChild(h("div", { class: "tablewrap" }, tbl));   // scrolls sideways on narrow screens
    return tbl;
  }

  // ---------- bars over time
  function timeBars(el, buckets, { granularity, events = [], height = 220, end, color = "var(--ink-2)", label = "claims",
                                   bySource = false, onPick } = {}) {
    el.replaceChildren();
    if (!buckets.length) { el.appendChild(h("p", { class: "empty", text: "No data in this window." })); return; }
    const W = el.clientWidth || 600;
    const M = { t: 22, r: 8, b: 26, l: 44 };
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${height}`).attr("role", "img")
      .attr("aria-label", `${label} per ${granularity}`);
    const x = d3.scaleBand(buckets.map((b) => b.t), [M.l, W - M.r]).paddingInner(buckets.length > 80 ? 0.12 : 0.22);
    const max = d3.max(buckets, (b) => b.claims) || 1;
    const y = d3.scaleLinear([0, max], [height - M.b, M.t]).nice(4);
    const g = svg.append("g").attr("class", "grid");
    for (const t of y.ticks(4).filter(Number.isInteger)) {
      g.append("line").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(t)).attr("y2", y(t));
      svg.append("text").attr("x", M.l - 6).attr("y", y(t) + 4).attr("text-anchor", "end").attr("class", "tick-label")
        .attr("fill", "var(--muted)").attr("font-size", 11).text(fmt.int(t));
    }
    svg.append("line").attr("class", "zero").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(0)).attr("y2", y(0));
    const bucketEnd = (t) => {
      const d = new Date(t + (t.length === 7 ? "-01" : "") + "T00:00:00Z");
      if (granularity === "month") d.setUTCMonth(d.getUTCMonth() + 1); else d.setUTCDate(d.getUTCDate() + (granularity === "week" ? 7 : 1));
      return new Date(d - 864e5).toISOString().slice(0, 10);
    };
    const partial = (b) => end && bucketEnd(b.t) > end;
    const bw = x.bandwidth();
    const r = Math.min(3, bw / 2);
    const barPath = (b) => {
      const x0 = x(b.t), y0 = y(b.claims), y1 = y(0);
      if (y1 - y0 < 0.5) return "";
      const rr = Math.min(r, y1 - y0);
      return `M${x0},${y1}V${y0 + rr}Q${x0},${y0} ${x0 + rr},${y0}H${x0 + bw - rr}Q${x0 + bw},${y0} ${x0 + bw},${y0 + rr}V${y1}Z`;
    };
    svg.append("g").selectAll("path").data(buckets).join("path").attr("d", barPath)
      .attr("fill", color).attr("fill-opacity", (b) => (partial(b) ? 0.45 : 1));
    // labels: ~8 across
    const every = Math.ceil(buckets.length / Math.max(2, Math.floor(W / 90)));
    const lab = (t) => granularity === "month" ? fmt.month(t) : fmt.date(t).replace(/ \d{4}$/, "");
    svg.append("g").selectAll("text").data(buckets.filter((b, i) => i % every === 0)).join("text")
      .attr("x", (b) => x(b.t) + bw / 2).attr("y", height - 8).attr("text-anchor", "middle").attr("fill", "var(--muted)")
      .attr("font-size", 11).text((b) => lab(b.t));
    // reference events
    const evg = svg.append("g");
    events.forEach((e, i) => {
      const t = buckets.find((b) => e.date >= b.t && e.date <= bucketEnd(b.t));
      if (!t) return;
      const ex = x(t.t) + bw / 2;
      evg.append("line").attr("x1", ex).attr("x2", ex).attr("y1", M.t - 6).attr("y2", height - M.b).attr("stroke", "var(--ink)").attr("stroke-width", 1);
      const tx = evg.append("text").attr("y", M.t - 10 - (i % 2) * 0).attr("font-size", 11.5).attr("fill", "var(--ink)").text(e.label);
      const w = tx.node().getComputedTextLength();
      tx.attr("x", ex + 4 + w > W - M.r ? ex - 4 - w : ex + 4);
    });
    // hover layer: the whole column is the target
    svg.append("g").selectAll("rect").data(buckets).join("rect")
      .attr("x", (b) => x(b.t) - (x.step() - bw) / 2).attr("width", x.step()).attr("y", M.t).attr("height", height - M.t - M.b)
      .attr("fill", "transparent").attr("tabindex", buckets.length < 120 ? 0 : null)
      .style("cursor", onPick ? "pointer" : null)
      .on("pointerenter focus", (evt, b) => {
        const rows = [];
        if (bySource && b.by_source) for (const [k, v] of Object.entries(b.by_source)) rows.push({ text: `${fmt.int(v)} posts seen by ${k}` });
        if (partial(b)) rows.push({ text: "Partial: the window ends inside this period" });
        const span = granularity === "day" ? fmt.date(b.t) : granularity === "month" ? fmt.month(b.t) : `Week of ${fmt.date(b.t)}`;
        tip.show(evt, span, `${fmt.int(b.claims)} ${label}`, rows);
        d3.select(evt.currentTarget).attr("fill", "var(--well)").attr("fill-opacity", 0.35);
      })
      .on("pointerleave blur", (evt) => { tip.hide(); d3.select(evt.currentTarget).attr("fill", "transparent"); })
      .on("click", (evt, b) => onPick && onPick(b.t, bucketEnd(b.t)));
  }

  // ---------- horizontal bars (HTML: wraps and reads well at any width)
  function hbars(el, rows, { kind, href, sub, max } = {}) {
    el.replaceChildren();
    if (!rows.length) { el.appendChild(h("p", { class: "empty", text: "Nothing in this window." })); return; }
    const m = max || d3.max(rows, (r) => r.value) || 1;
    const grid = h("div", { class: "hbar" });
    for (const r of rows) {
      const name = href ? h("a", { href: href(r), title: r.name, text: r.name }) : h("span", { class: "l", title: r.name, text: r.name });
      grid.append(name,
        h("div", { class: "track", role: "img", "aria-label": `${r.name}: ${fmt.int(r.value)}` },
          h("div", { class: `fill ${kind || ""}`, style: { width: `${Math.max(0.5, (r.value / m) * 100)}%` } })),
        h("div", { class: "v" }, fmt.int(r.value), sub ? sub(r) : null));
    }
    el.appendChild(grid);
  }

  // ---------- heatmap: rows x columns, one sequential hue
  function heat(el, { columns, rows }, { onRow, label = "claims" } = {}) {
    el.replaceChildren();
    if (!rows.length) { el.appendChild(h("p", { class: "empty", text: "Nothing in this window." })); return; }
    const W = el.clientWidth || 600;
    const rowH = 24, top = 22;
    const labW = Math.min(170, W * 0.28);
    const H = top + rows.length * rowH + 4;
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "img").attr("aria-label", `${label} by actor and period`);
    const x = d3.scaleBand(columns, [labW, W]).paddingInner(0.06);
    const max = d3.max(rows, (r) => d3.max(r.cells)) || 1;
    const ramp = SEQ();
    const color = d3.scaleQuantize([1, max], ramp);
    const step = Math.max(1, Math.ceil(columns.length / Math.floor((W - labW) / 54)));
    svg.append("g").selectAll("text").data(columns.filter((c, i) => i % step === 0)).join("text")
      .attr("x", (c) => x(c) + x.bandwidth() / 2).attr("y", 13).attr("text-anchor", "middle").attr("font-size", 11)
      .attr("fill", "var(--muted)").text((c) => c);
    rows.forEach((r, i) => {
      const yy = top + i * rowH;
      const gl = svg.append("text").attr("x", labW - 8).attr("y", yy + rowH / 2 + 4).attr("text-anchor", "end").attr("font-size", 12.5)
        .attr("fill", "var(--ink)").style("cursor", onRow ? "pointer" : null).text(r.name).on("click", () => onRow && onRow(r));
      r.cells.forEach((v, j) => {
        svg.append("rect").attr("x", x(columns[j])).attr("y", yy + 2).attr("width", x.bandwidth()).attr("height", rowH - 4).attr("rx", 2)
          .attr("fill", v ? color(v) : "var(--well)")
          .on("pointerenter", (evt) => tip.show(evt, `${r.name}, ${columns[j]}`, `${fmt.int(v)} ${label}`))
          .on("pointerleave", tip.hide);
        if (x.bandwidth() > 34 && v) {
          svg.append("text").attr("x", x(columns[j]) + x.bandwidth() / 2).attr("y", yy + rowH / 2 + 4).attr("text-anchor", "middle")
            .attr("font-size", 11).attr("pointer-events", "none")
            .attr("fill", ramp.indexOf(color(v)) >= 3 ? "var(--surface)" : "var(--ink)").text(fmt.int(v));
        }
      });
    });
    const sc = h("div", { class: "scale" }, h("span", { text: "Fewer" }),
      h("span", { class: "ramp" }, ramp.map((c) => h("span", { style: { background: c } }))), h("span", { text: `More (max ${fmt.int(max)})` }));
    el.appendChild(sc);
  }

  // ---------- world map
  let world = null;
  async function worldMap(el, rows, { label = "claims", onPick } = {}) {
    el.replaceChildren();
    world = world || await fetch("vendor/countries-110m.json").then((r) => r.json());
    const W = el.clientWidth || 600, H = Math.round(W * 0.5);
    const feats = topojson.feature(world, world.objects.countries).features.filter((f) => f.id !== "010");
    const proj = d3.geoNaturalEarth1().fitSize([W, H], { type: "FeatureCollection", features: feats });
    const path = d3.geoPath(proj);
    const byNum = new Map(rows.map((r) => [String(r.num).padStart(3, "0"), r]));
    const max = d3.max(rows, (r) => r.claims) || 1;
    const ramp = SEQ();
    const color = d3.scaleQuantile(rows.map((r) => Math.log10(r.claims + 1)), ramp);
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "img").attr("aria-label", `${label} by victim country`);
    svg.append("g").selectAll("path").data(feats).join("path").attr("d", path)
      .attr("fill", (f) => (byNum.get(f.id) ? color(Math.log10(byNum.get(f.id).claims + 1)) : "var(--well)"))
      .attr("stroke", "var(--surface)").attr("stroke-width", 0.6)
      .style("cursor", (f) => (onPick && byNum.get(f.id) ? "pointer" : null))
      .on("pointerenter", (evt, f) => {
        const r = byNum.get(f.id);
        tip.show(evt, r ? r.name : f.properties.name, r ? `${fmt.int(r.claims)} ${label}` : `No ${label}`);
        d3.select(evt.currentTarget).attr("stroke", "var(--ink)").attr("stroke-width", 1.2).raise();
      })
      .on("pointerleave", (evt) => { tip.hide(); d3.select(evt.currentTarget).attr("stroke", "var(--surface)").attr("stroke-width", 0.6); })
      .on("click", (evt, f) => { const r = byNum.get(f.id); if (r && onPick) onPick(r); });
    el.appendChild(h("div", { class: "scale" }, h("span", { text: "1" }),
      h("span", { class: "ramp" }, ramp.map((c) => h("span", { style: { background: c } }))),
      h("span", { text: `${fmt.int(max)} ${label} (log scale)` }), h("span", { style: { marginLeft: "12px" } },
        h("span", { style: { display: "inline-block", width: "10px", height: "10px", background: "var(--well)", border: "1px solid var(--rule)", verticalAlign: "-1px" } }),
        " none recorded")));
  }

  return { panel, renderTable, timeBars, hbars, heat, worldMap, css };
})();
