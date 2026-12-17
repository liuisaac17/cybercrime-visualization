// v19 Overview panels: "Surging now" (what is rising beyond its usual level) and "Claimed more than once" (organisations
// named by two or more groups). Both draw from /api/insights/*; every number shown is the server's, none is made up here.
// Sparklines and timelines are SVG; the Table toggle of each panel lists the same rows as text.
App.insights = (() => {
  const { h, fmt, href } = App;
  const NS = "http://www.w3.org/2000/svg";
  const svg = (tag, attrs, ...kids) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, String(v));
    kids.forEach((k) => el.appendChild(k));
    return el;
  };
  let drawn = false;                                   // the sparklines draw in once, on the first view, and only with Effects on

  const SURGE_NOTE = "A surge is at least 8 claims in the last 4 weeks and at least 3 standard deviations above the previous 12 weeks' rate.";
  const DIMS = [["actor", "Groups"], ["sector", "Sectors"], ["country", "Countries"]];
  const num = (x) => (x < 10 ? (Math.round(x * 10) / 10).toString() : fmt.int(x));

  // 16 weekly counts, oldest first; the latest 4 weeks in rose, the 12 before them in grey (one point shared so the line is whole)
  function spark(weekly, animate) {
    const W = 96, Ht = 28, n = weekly.length, max = Math.max(1, ...weekly);
    const x = (i) => (n < 2 ? W / 2 : 1 + (i * (W - 2)) / (n - 1)), y = (v) => Ht - 2 - (v / max) * (Ht - 5);
    const pts = (a, b) => weekly.slice(a, b).map((v, j) => `${x(a + j).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
    const cut = Math.max(0, n - 4);
    const cls = (c) => `spark-line ${c}${animate ? " draw" : ""}`;
    const el = svg("svg", { class: "spark", width: W, height: Ht, viewBox: `0 0 ${W} ${Ht}`, "aria-hidden": "true", focusable: "false" });
    if (cut > 0) el.appendChild(svg("polyline", { class: cls("early"), points: pts(0, cut + 1), pathLength: 1 }));
    el.appendChild(svg("polyline", { class: cls("late"), points: pts(cut, n), pathLength: 1 }));
    return el;
  }

  function surge(grid, d) {
    const rows = (d && d.rows) || {};
    const all = DIMS.flatMap(([k, label]) => (rows[k] || []).map((r) => ({ ...r, dim: label })));
    const animate = !drawn && App.fx.on();
    const p = Charts.panel(grid, { title: "Surging now", span: 12, collapsible: true,
      note: (d && d.note ? d.note : SURGE_NOTE) +(d && d.recent ? ` Last 4 weeks: ${fmt.date(d.recent.start)} to ${fmt.date(d.recent.end)}.` : ""),
      table: () => ({ caption: "Groups, sectors and countries claiming far more than their usual level in the last 4 weeks",
        columns: [{ key: "dim", label: "Kind" }, { key: "label", label: "Name" }, { key: "recent", label: "Last 4 weeks", align: "r", fmt: fmt.int },
          { key: "expected", label: "Expected", align: "r", fmt: num }, { key: "z", label: "Standard deviations above", align: "r", fmt: (v) => (Math.round(v * 10) / 10).toString() },
          { key: "ratio", label: "Times usual", align: "r", fmt: (v) => (v == null ? "no baseline" : `\u00d7${(Math.round(v * 10) / 10).toString()}`) }],
        rows: all, initialSort: { key: "z", dir: -1 } }) });
    const cols = h("div", { class: "surge-cols" });
    for (const [key, label] of DIMS) {
      const byZ = (a, b) => b.z - a.z, src = rows[key] || [];
      const list = [...src.filter((r) => r.ratio != null).sort(byZ), ...src.filter((r) => r.ratio == null).sort(byZ)];
      const firstNew = list.findIndex((r) => r.ratio == null);
      const ul = h("ul", { class: "surge-list" });
      for (const [i, r] of list.entries()) {
        if (i === firstNew && i > 0) ul.appendChild(h("li", { class: "divider", text: "New or returning" }));
        const to = key === "actor" ? href("actors", r.key) : key === "country" ? href("overview", "", { country: r.key }) : href("overview", "", { sector: r.key });
        const badge = r.ratio == null ? h("span", { class: "ratio none", text: "New or returning" }) : h("span", { class: "ratio", text: `\u00d7${(Math.round(r.ratio * 10) / 10).toString()}` });
        ul.appendChild(h("li", {},
          h("div", { class: "surge-main" }, h("a", { class: "surge-name", href: to, text: r.label || r.key }),
            h("span", { class: "surge-nums", text: `${fmt.int(r.recent)} ${r.recent === 1 ? "claim" : "claims"} in 4 weeks${r.ratio == null ? ", none in the 12 weeks before" : ` vs ${num(r.expected)} expected`}` })),
          badge, spark(r.weekly || [], animate)));
      }
      if (!list.length) ul.appendChild(h("li", { class: "empty", text: "Nothing above its usual level." }));
      cols.appendChild(h("section", { class: "surge-col", "aria-label": label }, h("h3", { text: label }), ul));
    }
    p.body.appendChild(cols);
    if (animate) { drawn = true; requestAnimationFrame(() => requestAnimationFrame(() => cols.classList.add("go"))); }
    return p;
  }

  // one dot per claim along a time axis from the first to the last claim; the gap between the first two is labelled
  function timeline(r) {
    const cl = r.claims.slice().sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
    const W = 220, Ht = 34, pad = 8;
    const t = (s) => Date.parse(s + "T00:00:00Z");
    const t0 = t(cl[0].date), t1 = t(cl[cl.length - 1].date), span = Math.max(1, t1 - t0);
    const x = (c) => (t1 === t0 ? W / 2 : pad + ((t(c.date) - t0) / span) * (W - 2 * pad));
    const el = svg("svg", { class: "timeline", width: W, height: Ht, viewBox: `0 0 ${W} ${Ht}`, "aria-hidden": "true", focusable: "false" });
    el.appendChild(svg("line", { class: "tl-line", x1: x(cl[0]), x2: x(cl[cl.length - 1]), y1: 22, y2: 22 }));
    cl.forEach((c) => el.appendChild(svg("circle", { class: "tl-dot", cx: x(c), cy: 22, r: 5 })));
    const second = cl.find((c) => c.actor_id !== cl[0].actor_id) || cl[1], mid = (x(cl[0]) + x(second)) / 2, lab = svg("text", { class: "tl-gap", x: Math.min(W - 30, Math.max(30, mid)), y: 12, "text-anchor": "middle" });
    lab.textContent = `${fmt.int(r.days_between)} ${r.days_between === 1 ? "day" : "days"}`;
    el.appendChild(lab);
    return el;
  }

  function repeat(grid, d) {
    const rows = (d && d.rows) || [], total = d ? d.total : 0;
    const p = Charts.panel(grid, { title: "Claimed more than once", span: 12, collapsible: true,
      note: "Claims are statements by criminal groups. A second claim can mean re-extortion, resale of stolen data, an affiliate posting under a new brand, or a mistaken match.",
      table: () => ({ caption: "Organisations claimed by two or more groups in this window",
        columns: [{ key: "org", label: "Organisation", render: (r) => (App.victimName || String)(r.org) }, { key: "country", label: "Country" }, { key: "sector", label: "Sector" },
          { key: "claims", label: "Claims", render: (r) => r.claims.map((c) => `${c.actor} (${fmt.date(c.date)})`).join("; ") },
          { key: "days_between", label: "Days between first two", align: "r", fmt: fmt.int }],
        rows, sortable: false }) });
    if (!rows.length) {
      p.body.appendChild(h("p", { class: "empty", text: "No organisation was claimed by two or more groups in this window." }));
      return p;
    }
    const med = d.median_days_between;
    p.body.appendChild(h("p", { class: "repeat-take", text: `${fmt.int(total)} ${total === 1 ? "organisation" : "organisations"} claimed by two or more groups in this window`
      + (med != null ? `; median ${fmt.int(med)} ${Math.round(med) === 1 ? "day" : "days"} between the first two claims.` : ".") }));
    const ol = h("ol", { class: "repeat-list" });
    for (const r of rows.slice(0, 12)) {
      const who = [];
      r.claims.slice(0, 6).forEach((c, i) => {
        if (i) who.push(", ");
        who.push(h("a", { href: href("actors", c.actor_id), text: c.actor }), h("span", { class: "muted", text: ` ${fmt.date(c.date)}` }));
      });
      if (r.claims.length > 6) who.push(h("span", { class: "muted", text: ` and ${r.claims.length - 6} more` }));
      ol.appendChild(h("li", {},
        h("div", { class: "repeat-org" }, h("b", { text: (App.victimName || String)(r.org) }), h("span", { class: "muted", text: [r.country, r.sector].filter(Boolean).join(", ") })),
        h("div", { class: "repeat-tl" }, timeline(r), h("p", { class: "repeat-who" }, ...who))));
    }
    p.body.appendChild(ol);
    if (rows.length > 12 || total > 12) p.body.appendChild(h("p", { class: "note", text: `The 12 most recent are shown; the Table view lists ${fmt.int(rows.length)}.` }));
    return p;
  }

  return { surge, repeat };
})();
