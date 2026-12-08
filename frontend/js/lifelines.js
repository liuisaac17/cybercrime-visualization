// Group lifelines (v19): one row per group on the Actors list, a month-by-month strip on a shared time axis.
// App.lifelines.panel(parent, data) builds the panel from /api/insights/lifelines. Everything drawn here is a view of
// the table behind the panel's Table toggle and of each row's aria-label, so the strips and brackets are aria-hidden.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const sv = (tag, attrs) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };
  const STATUS = { new: "New", active: "Active", quiet: "Quiet", gone: "Gone" };
  const FILTERS = ["all", "active", "new", "quiet", "gone"];
  const MOBILE_MONTHS = 24, ROW_H = 22, CELL_H = 12;
  const mq = window.matchMedia ? matchMedia("(max-width: 639px)") : { matches: false };

  function panel(parent, data) {
    const { h, fmt } = App;
    const rows = data.rows || [];
    const famOf = new Map();                                   // actor id -> family name, only families with 2+ members in the rows
    for (const f of data.families || []) for (const id of f.members) famOf.set(id, f.family);
    const famMembers = (id, rowsNow) => rowsNow.filter((r) => r.id !== id && famOf.get(r.id) === famOf.get(id)).map((r) => r.name);
    const advBy = new Map();                                   // actor id -> CISA #StopRansomware advisories that name it (loaded once, after the first draw)
    let advLoaded = false;
    const advText = (a) => `CISA advisory ${a.code}, ${fmt.month(a.released.slice(0, 7) + "-01")}`;
    const p = Charts.panel(parent, { title: "Lifelines", span: 12,
      note: `Each row is one of the ${fmt.int(rows.length)} groups with the most claims, oldest first. A cell is one month; the darker it is, the more claims that month. Ticks mark the first and last claim. These are claims posted by the groups, not confirmed breaches, and they ignore the window above.`,
      table: () => ({ columns: [{ key: "name", label: "Group" }, { key: "family", label: "Family (MISP/ATT&CK)" }, { key: "first", label: "First claim", fmt: fmt.date, cls: "nowrap" },
        { key: "last", label: "Last claim", fmt: fmt.date, cls: "nowrap" }, { key: "total", label: "Claims", align: "r", fmt: fmt.int },
        { key: "statusLabel", label: "Status" }, ...(advLoaded ? [{ key: "advisories", label: "Advisories" }] : [])],
        rows: rows.map((r) => ({ ...r, statusLabel: STATUS[r.status] || r.status, advisories: (advBy.get(r.id) || []).map((a) => `${a.code} (${fmt.month(a.released.slice(0, 7) + "-01")})`).join(", ") || "—" })) }) });
    if (!rows.length) { p.body.appendChild(h("p", { class: "empty", text: "No group has claims yet." })); return p; }

    const counts = { all: rows.length };
    for (const k of Object.keys(STATUS)) counts[k] = rows.filter((r) => r.status === k).length;
    const chipBtns = FILTERS.map((k) => h("button", { type: "button", "aria-pressed": String(k === "all"), "data-ll": k,
      text: `${k === "all" ? "All" : STATUS[k]} ${counts[k]}`, onclick: () => setFilter(k) }));
    const chips = h("div", { class: "seg ll-filter", role: "group", "aria-label": "Show groups by status" }, ...chipBtns);
    const legend = h("p", { class: "ll-legend" }, h("span", { class: "ll-key" }, "Fewer claims ", h("i", { class: "ll-sw s1" }), h("i", { class: "ll-sw s2" }), h("i", { class: "ll-sw s3" }), h("i", { class: "ll-sw s4" }), " more"),
      h("span", { class: "ll-key", text: "Bracket on the left: same family (MISP/ATT&CK), not a confirmed rebrand." }));
    const readout = h("p", { class: "ll-readout", "aria-hidden": "true", text: "Hover or tab to a group to read it." });
    const axisHost = h("div", { class: "ll-axis-row", "aria-hidden": "true" }, h("span", { class: "ll-g" }), h("span", { class: "ll-axis-name" }), h("span", { class: "ll-axis-chip" }), h("span", { class: "ll-axis" }), h("span", { class: "ll-axis-n" }));
    const list = h("ul", { class: "ll-list" });
    const note = h("p", { class: "note ll-note", text: `Status is measured from the newest claim in the data, ${fmt.date(data.data_end)}. New: first claim within 90 days of it. Active: a claim within 30 days. Quiet: last claim 31 to 180 days before. Gone: more than 180 days.` });
    p.body.append(h("div", { class: "ll-bar" }, chips, legend), readout, axisHost, list, note);

    const monthsAll = data.months || [];
    let vis = rows, strips = [];

    const plan = () => {                                       // months shown: all on wide screens, the last 24 on narrow ones
      const off = mq.matches ? Math.max(0, monthsAll.length - MOBILE_MONTHS) : 0;
      return { off, months: monthsAll.slice(off) };
    };
    const monthX = (iso, months, off, cw) => {                 // x of a date inside the strip, or null when it falls before the shown months
      const i = monthsAll.indexOf(iso.slice(0, 7)) - off;
      if (i < 0 || i >= months.length) return null;
      return (i + (Math.max(1, +iso.slice(8, 10) || 1) - 1) / 31) * cw;
    };

    function drawAxis(w) {
      const { months } = plan();
      const axis = axisHost.querySelector(".ll-axis");
      axis.replaceChildren();
      if (!w || !months.length) return;
      const cw = w / months.length;
      const svg = sv("svg", { width: w, height: 18, viewBox: `0 0 ${w} 18`, focusable: "false" });
      let last = -1e9;
      months.forEach((m, i) => {
        const jan = m.slice(5) === "01";
        if (!jan && i !== 0) return;
        const x = i * cw;
        if (!jan && months.length - i < 3) return;
        svg.appendChild(sv("line", { x1: x + 0.5, x2: x + 0.5, y1: 12, y2: 18, class: "ll-tick-ax" }));
        if (x - last >= 34) {
          const t = sv("text", { x: x + 3, y: 10, class: "ll-yr" });
          t.textContent = jan ? m.slice(0, 4) : fmt.month(m + "-01");
          svg.appendChild(t); last = x;
        }
      });
      axis.appendChild(svg);
    }

    function drawStrip(host, r, w) {
      host.replaceChildren();
      const { off, months } = plan();
      if (!w || !months.length) return;
      const cw = w / months.length;
      const svg = sv("svg", { width: w, height: ROW_H, viewBox: `0 0 ${w} ${ROW_H}`, focusable: "false" });
      const fx = monthX(r.first, months, off, cw), lx = monthX(r.last, months, off, cw);
      const from = fx == null ? 0 : fx, to = lx == null ? 0 : lx;
      if (to > from) svg.appendChild(sv("line", { x1: from, x2: to, y1: ROW_H / 2, y2: ROW_H / 2, class: "ll-span" }));
      const lmax = Math.log1p(maxMonth);
      (r.monthly || []).slice(off).forEach((v, i) => {
        if (!v) return;
        const op = 0.08 + 0.92 * (lmax ? Math.log1p(v) / lmax : 1);
        svg.appendChild(sv("rect", { x: (i * cw + 0.5).toFixed(1), y: (ROW_H - CELL_H) / 2, width: Math.max(cw - 1, 1).toFixed(1), height: CELL_H, class: "ll-cell", "fill-opacity": op.toFixed(2) }));
      });
      for (const a of advBy.get(r.id) || []) {                  // a diamond at the advisory's release month (aria-hidden: the readout and the table say it)
        const x = monthX(a.released, months, off, cw);
        if (x == null) continue;
        const cx = Math.min(Math.max(x, 5), w - 5).toFixed(1), cy = ROW_H / 2;
        svg.appendChild(sv("polygon", { points: `${cx},${cy - 5} ${(+cx + 5).toFixed(1)},${cy} ${cx},${cy + 5} ${(+cx - 5).toFixed(1)},${cy}`, class: "ll-adv" }));
      }
      for (const [x, cls] of [[fx, "ll-tick first"], [lx, "ll-tick last"]]) if (x != null) svg.appendChild(sv("line", { x1: x.toFixed(1), x2: x.toFixed(1), y1: 1, y2: ROW_H - 1, class: cls }));
      if (!(r.monthly || []).slice(off).some((v) => v)) {
        const t = sv("text", { x: 2, y: ROW_H / 2 + 4, class: "ll-yr" });
        t.textContent = mq.matches ? "no claims in the last 24 months" : "";
        svg.appendChild(t);
      }
      host.appendChild(svg);
    }

    let maxMonth = 1;
    const status = (r) => STATUS[r.status] || r.status;
    const sayDetail = (r) => {                                  // what a screen reader adds after the visible name, status and count
      const fam = famOf.get(r.id), others = fam ? famMembers(r.id, rows) : [];
      const adv = (advBy.get(r.id) || []).map(advText);
      return `first ${fmt.date(r.first)}, last ${fmt.date(r.last)}` + (adv.length ? `, ${adv.join("; ")}` : "") + (fam ? `, same family (MISP/ATT&CK) as ${others.slice(0, 4).join(", ")}` : "");
    };
    const info = (r, extra) => {
      const fam = famOf.get(r.id);
      const others = fam ? famMembers(r.id, rows) : [];
      return `${r.name}: ${fmt.int(r.total)} claims, first ${fmt.date(r.first)}, last ${fmt.date(r.last)}, ${status(r).toLowerCase()}`
        + (fam ? `. Same family (MISP/ATT&CK): ${fam}${others.length ? `, with ${others.length > 4 ? others.slice(0, 4).join(", ") + " and more" : others.length > 1 ? others.slice(0, -1).join(", ") + " and " + others[others.length - 1] : others[0]}` : ""}` : "") + ((advBy.get(r.id) || []).length ? `. ${(advBy.get(r.id) || []).map(advText).join("; ")}` : "") + (extra ? `. ${extra}` : "");
    };

    // brackets: one lane per family among the rows now shown; a vertical line from its first to its last row, a tick at each member
    function gutters() {
      const idx = new Map(vis.map((r, i) => [r.id, i]));
      const fams = [];
      for (const f of data.families || []) {
        const at = f.members.map((id) => idx.get(id)).filter((i) => i != null).sort((a, b) => a - b);
        if (at.length >= 2) fams.push({ a: at[0], b: at[at.length - 1], at: new Set(at) });
      }
      fams.sort((x, y) => x.a - y.a);
      const laneEnd = [];
      for (const f of fams) {
        let l = laneEnd.findIndex((e) => e < f.a);
        if (l < 0) { l = laneEnd.length; laneEnd.push(0); }
        laneEnd[l] = f.b; f.lane = l;
      }
      return { fams, width: Math.max(laneEnd.length, 0) * 7 + (laneEnd.length ? 4 : 0) };
    }

    function gutterSvg(i, g) {
      if (!g.width) return null;
      const svg = sv("svg", { width: g.width, height: "100%", viewBox: `0 0 ${g.width} 100`, preserveAspectRatio: "none", focusable: "false", class: "ll-gsvg" });
      for (const f of g.fams) {
        if (i < f.a || i > f.b) continue;
        const x = 3 + f.lane * 7;
        svg.appendChild(sv("line", { x1: x, x2: x, y1: i === f.a ? 50 : 0, y2: i === f.b ? 50 : 100, class: "ll-br" }));
        if (f.at.has(i)) svg.appendChild(sv("line", { x1: x, x2: g.width, y1: 50, y2: 50, class: "ll-br" }));
      }
      return svg;
    }

    function monthAt(evt, r, strip) {
      const { off, months } = plan(), b = strip.getBoundingClientRect();
      if (!b.width) return "";
      const i = Math.floor(((evt.clientX - b.left) / b.width) * months.length);
      if (i < 0 || i >= months.length) return "";
      const n = (r.monthly || [])[off + i] || 0;
      return `${fmt.month(months[i] + "-01")}: ${fmt.int(n)} ${n === 1 ? "claim" : "claims"}`;
    }

    function drawRows() {
      const g = gutters();
      axisHost.querySelector(".ll-g").replaceChildren(...(g.width ? [sv("svg", { width: g.width, height: 1, focusable: "false" })] : []));   // keeps the axis lined up with the strips
      list.replaceChildren();
      strips = [];
      vis.forEach((r, i) => {
        const strip = h("span", { class: "ll-strip", "aria-hidden": "true" });
        strips.push([strip, r]);
        const gs = gutterSvg(i, g);
        const a = h("a", { class: "ll-row", href: App.href("actors", r.id) },
          h("span", { class: "ll-g", "aria-hidden": "true" }, g.width ? sv("svg", { width: g.width, height: 1, focusable: "false" }) : null, gs),
          h("span", { class: "ll-name", text: r.name }),
          h("span", { class: `ll-chip st-${r.status}`, text: status(r) }),
          strip,
          h("span", { class: "ll-n" }, fmt.int(r.total), h("span", { class: "sr-only", text: ` claims, ${sayDetail(r)}` })));
        const say = (evt) => { readout.textContent = info(r, evt && evt.clientX != null && evt.type !== "focus" ? monthAt(evt, r, strip) : ""); };
        a.addEventListener("focus", () => say(null));
        a.addEventListener("pointerenter", () => say(null));
        a.addEventListener("pointermove", (evt) => say(evt));
        if (App.ooda) App.ooda.attach(a, (evt) => {
          const bnd = p.el.getBoundingClientRect(), sb = a.getBoundingClientRect(), m = monthAt(evt, r, strip);
          return { text: info(r, m), cx: evt.clientX, top: sb.top, bottom: sb.bottom, bounds: bnd, tone: "light" };
        });
        list.appendChild(h("li", {}, a));
      });
      if (!vis.length) list.appendChild(h("li", { class: "empty", text: "No group has this status." }));
      axisHost.classList.toggle("hidden", !vis.length);
      relayout();
    }

    function relayout() {
      const first = strips[0] && strips[0][0];
      const w = Math.floor(first ? first.clientWidth : axisHost.querySelector(".ll-axis").clientWidth);
      drawAxis(w);
      for (const [el, r] of strips) drawStrip(el, r, w);
    }

    function setFilter(k) {
      chipBtns.forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.ll === k)));
      vis = k === "all" ? rows : rows.filter((r) => r.status === k);
      maxMonth = Math.max(1, ...vis.flatMap((r) => r.monthly || []));
      drawRows();
      App.announce(`Showing ${vis.length} of ${rows.length} groups${k === "all" ? "" : `: ${STATUS[k].toLowerCase()}`}.`);
    }

    maxMonth = Math.max(1, ...rows.flatMap((r) => r.monthly || []));
    drawRows();
    const animOn = App.motion.ok() && !(App.fx && typeof App.fx.on === "function" && !App.fx.on());
    if (animOn) { list.classList.add("ll-anim"); setTimeout(() => list.classList.remove("ll-anim"), 1200); }
    // the strips are drawn in pixels, so draw them again whenever the panel changes width (or the narrow layout toggles)
    let raf = 0;
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(() => {
      if (!p.el.isConnected) { ro.disconnect(); return; }
      cancelAnimationFrame(raf); raf = requestAnimationFrame(relayout);
    }) : null;
    if (ro) ro.observe(list);
    // v19: CISA #StopRansomware advisories, once for the full range; the strips are drawn again when they arrive
    if (App.api) App.api("/crime/advisories").then((res) => {
      if (!p.el.isConnected || !res || !res.rows) return;
      for (const a of res.rows) for (const id of a.actor_ids || []) { if (!advBy.has(id)) advBy.set(id, []); advBy.get(id).push(a); }
      advLoaded = true;
      if (![...advBy.keys()].some((id) => rows.some((r) => r.id === id))) return;
      legend.appendChild(h("span", { class: "ll-key" }, sv("svg", { width: 12, height: 12, viewBox: "0 0 12 12", "aria-hidden": "true", focusable: "false", class: "ll-keydia" },
        sv("polygon", { points: "6,1 11,6 6,11 1,6", class: "ll-adv" })), "CISA #StopRansomware advisory, at its release month"));
      drawRows();
    }).catch(() => {});
    return p;
  }

  App.lifelines = { panel };
})();
