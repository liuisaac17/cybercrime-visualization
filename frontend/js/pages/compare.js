// Compare (v20): two groups side by side, or the window against another window.
// Groups come from /api/insights/compare, windows from /api/insights/compare-windows; every figure shown is the server's.
// Each chart has a Table twin (Charts.panel), and a CSV button comes with it. The mode, the two groups and the second window
// live in the address (mode, a, b, b_start, b_end), so a comparison can be shared as a link.
App.pages.compare = (() => {
  const { h, fmt, api, win } = App;
  const A_COLOR = "var(--k-actor)", B_COLOR = "var(--ink-2)";
  const hidden = (n) => (App.victimName || String)(n);
  let refocus = null;                                   // the control to focus again once a change has re-drawn the page

  // ---------- small helpers
  const go = (extra, focusId) => { refocus = focusId || null; App.go("compare", "", { ...App.state.params, ...extra }); };
  const isDate = (v) => /^\d{4}-\d{2}-\d{2}$/.test(v || "") && !isNaN(Date.parse(v + "T00:00:00Z")) && new Date(v + "T00:00:00Z").toISOString().slice(0, 10) === v;
  const addDays = (iso, n) => new Date(Date.parse(iso + "T00:00:00Z") + n * 864e5).toISOString().slice(0, 10);
  const yearBack = (iso) => {
    const [y, m, d] = iso.split("-").map(Number);
    const t = new Date(Date.UTC(y - 1, m - 1, d));
    if (t.getUTCMonth() !== m - 1) t.setUTCDate(0);     // 29 February: the last day of the month a year earlier
    return t.toISOString().slice(0, 10);
  };
  const one = (x) => (Math.round(x * 10) / 10).toLocaleString("en-US", { maximumFractionDigits: 1 });
  const changeText = (c) => (c == null ? "—" : `${c > 0 ? "+" : ""}${(c * 100).toFixed(0)}%`);
  const coverage = (n, of) => (of ? `${fmt.int(n)} of ${fmt.int(of)} claims (${fmt.pct(n / of, 0)})` : "No claims");
  // v21: "3,200 to 4,100 (+28%)", or why there is no percentage (the server decides; the reason is its)
  const priorText = (g) => {
    const p = g.prior, base = `${fmt.int(p.claims)} to ${fmt.int(g.claims)}`;
    if (p.change != null) return `${base} (${changeText(p.change)})`;
    if (!p.comparable) return `${base}. No percentage: ${String(p.why_not || "the two periods came from different sources").replace(/\.\s*$/, "")}.`;
    return `${base}. Too few claims in the earlier period (${fmt.int(p.claims)}, fewer than 20) for a percentage.`;
  };
  const nameKey = (name, i) => (name && name.trim()) || (i ? "Group B" : "Group A");

  function field(label, id, control) {
    return h("div", { class: "field" }, h("label", { for: id, text: label }), control);
  }
  function modeSwitch(mode) {
    return h("div", { class: "seg cmp-mode", role: "group", "aria-label": "What to compare" },
      ...[["groups", "Two groups"], ["windows", "Two windows"]].map(([k, text]) => h("button", { type: "button", text, "aria-pressed": String(k === mode),
        onclick: () => { if (k !== mode) go({ mode: k === "groups" ? "" : k }); } })));
  }
  function legend(items) {
    return h("p", { class: "cmp-key" }, ...items.map(([color, text]) => h("span", {}, h("i", { "aria-hidden": "true", class: "cmp-sw", style: { background: color } }), text)));
  }
  function facts(rows) {
    return h("dl", { class: "cmp-facts" }, ...rows.flatMap(([k, v]) => [h("dt", { text: k }), h("dd", { text: v })]));
  }
  const summaryCard = (grid, title, link, rows) => {
    const sec = h("section", { class: "panel span-6 cmp-card" });
    const id = `cmp-h-${Math.random().toString(36).slice(2, 8)}`;
    sec.setAttribute("aria-labelledby", id);
    sec.append(h("h2", { id }, link ? h("a", { href: link, text: title }) : title), facts(rows));
    grid.appendChild(sec);
    return sec;
  };
  const message = (grid, text) => grid.appendChild(h("p", { class: "callout cmp-msg", role: "status", text }));

  // ---------- paired bars over time (A and B side by side in each period)
  function pairedBars(el, buckets, a, b, gran, names, height = 240) {
    el.replaceChildren();
    if (!buckets.length || !(a.some((v) => v) || b.some((v) => v))) {
      el.appendChild(h("p", { class: "empty", text: "Neither group has claims in this window." }));
      return;
    }
    const W = el.clientWidth || 640, M = { t: 14, r: 8, b: 28, l: 44 };
    const label = (k) => (gran === "month" ? fmt.month(k) : gran === "year" ? k : fmt.date(k));
    const svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${height}`).attr("role", "img")
      .attr("aria-label", `Claims per ${gran}: ${names[0]} ${fmt.int(d3.sum(a))} in all, ${names[1]} ${fmt.int(d3.sum(b))} in all. The Table button lists every period.`);
    const x = d3.scaleBand(buckets, [M.l, W - M.r]).paddingInner(buckets.length > 80 ? 0.1 : 0.2);
    const inner = d3.scaleBand(["a", "b"], [0, x.bandwidth()]).padding(0.06);
    const max = Math.max(1, d3.max(a) || 0, d3.max(b) || 0);
    const y = d3.scaleLinear([0, max], [height - M.b, M.t]).nice(4);
    const g = svg.append("g").attr("class", "grid");
    for (const t of y.ticks(4).filter(Number.isInteger)) {
      g.append("line").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(t)).attr("y2", y(t));
      svg.append("text").attr("x", M.l - 6).attr("y", y(t) + 4).attr("text-anchor", "end").attr("class", "tick-label")
        .attr("fill", "var(--muted)").attr("font-size", 11).attr("font-family", "var(--sans)").text(fmt.int(t));
    }
    svg.append("line").attr("class", "zero").attr("x1", M.l).attr("x2", W - M.r).attr("y1", y(0)).attr("y2", y(0));
    const bars = svg.append("g");
    buckets.forEach((k, i) => {
      for (const [key, vals, color] of [["a", a, A_COLOR], ["b", b, B_COLOR]]) {
        const v = vals[i] || 0;
        bars.append("rect").attr("class", "mk").attr("x", x(k) + inner(key)).attr("width", Math.max(1, inner.bandwidth())).attr("y", y(v))
          .attr("height", Math.max(0, y(0) - y(v))).attr("fill", color);
      }
    });
    const step = Math.max(1, Math.ceil(buckets.length / Math.max(1, Math.floor((W - M.l - M.r) / 96))));
    buckets.forEach((k, i) => {
      if (i % step) return;
      svg.append("text").attr("x", x(k) + x.bandwidth() / 2).attr("y", height - 8).attr("text-anchor", "middle").attr("class", "tick-label")
        .attr("fill", "var(--muted)").attr("font-size", 11).attr("font-family", "var(--sans)").text(label(k));
    });
    svg.append("g").selectAll("rect").data(buckets).join("rect").attr("x", (k) => x(k)).attr("width", x.bandwidth()).attr("y", M.t)
      .attr("height", height - M.t - M.b).attr("fill", "transparent")
      .on("pointermove", (e, k) => { const i = buckets.indexOf(k);
        App.tip.show(e, label(k), null, [{ color: A_COLOR, text: `${names[0]}: ${fmt.int(a[i] || 0)}` }, { color: B_COLOR, text: `${names[1]}: ${fmt.int(b[i] || 0)}` }]); })
      .on("pointerleave", () => App.tip.hide());
  }

  // ---------- paired horizontal bars (windows mode): the same scale for A and B
  function pairBars(el, rows, linkOf) {
    el.replaceChildren();
    if (!rows.length) { el.appendChild(h("p", { class: "empty", text: "Nothing in either window." })); return; }
    const max = Math.max(1, ...rows.flatMap((r) => [r.a, r.b]));
    const grid = h("div", { class: "cmp-pairs" });
    for (const r of rows) {
      const name = linkOf ? h("a", { href: linkOf(r), title: r.name, text: r.name }) : h("span", { class: "l", title: r.name, text: r.name });
      const track = (v, color) => h("div", { class: "track" }, h("div", { class: "fill", style: { width: `${v ? Math.max(0.5, (v / max) * 100) : 0}%`, background: color } }));
      grid.append(name,
        h("div", { class: "pair", role: "img", "aria-label": `${r.name}: A ${fmt.int(r.a)}, B ${fmt.int(r.b)}${r.change == null ? "" : `, change ${changeText(r.change)} a day`}` }, track(r.a, A_COLOR), track(r.b, B_COLOR)),
        h("div", { class: "v" }, h("span", { text: fmt.int(r.a) }), h("span", { class: "muted", text: fmt.int(r.b) })),
        h("div", { class: "ch", title: r.change == null ? null : "Change in claims per day, A against B", text: r.change == null ? "" : changeText(r.change) }));
    }
    el.appendChild(grid);
  }

  // ---------- two groups
  async function groups(main, grid, st, w) {
    const list = await api("/actors", w);
    const pool = list.rows.filter((r) => r.kind !== "malware");
    const inWin = pool.filter((r) => r.claims > 0);
    let a = st.params.a || (inWin[0] && inWin[0].id) || "", b = st.params.b || (inWin.find((r) => r.id !== a) || {}).id || "";
    const byId = new Map(pool.map((r) => [r.id, r]));
    // v21: a typed picker over every actor (a datalist, so the browser filters as you type and the keyboard works), the ones with no claims in the
    // window marked as such. The text shown is the name; an id typed or pasted in works as well.
    const nameCount = new Map();
    for (const r of pool) nameCount.set(r.name.toLowerCase(), (nameCount.get(r.name.toLowerCase()) || 0) + 1);
    const valueOf = (r) => (nameCount.get(r.name.toLowerCase()) > 1 ? `${r.name} (${r.id.replace(/^[a-z]+:/, "")})` : r.name);
    const byText = new Map(pool.flatMap((r) => [[valueOf(r).toLowerCase(), r.id], [r.id.toLowerCase(), r.id]]));
    const dl = h("datalist", { id: "cmp-names" }, ...pool.map((r) => h("option", { value: valueOf(r), label: r.claims ? `${fmt.int(r.claims)} ${r.claims === 1 ? "claim" : "claims"} in this window` : "no claims in this window" })));
    const picker = (id, key, cur) => {
      const err = h("span", { class: "date-err", id: `${id}-err`, role: "alert" });
      const input = h("input", { id, type: "text", list: "cmp-names", autocomplete: "off", spellcheck: "false", maxlength: 90, placeholder: "Type a group name",
        value: cur && byId.has(cur) ? valueOf(byId.get(cur)) : "", "aria-describedby": `${id}-err` });
      input.addEventListener("focus", () => input.select());               // typing replaces the current group
      input.addEventListener("change", () => {
        const t = input.value.trim(), hit = byText.get(t.toLowerCase());
        if (!hit) { input.setAttribute("aria-invalid", "true"); err.textContent = t ? `There is no group called ${t}. Pick one from the suggestions.` : "Type a group name and pick one from the suggestions."; return; }
        input.removeAttribute("aria-invalid"); err.textContent = "";
        if (hit !== cur) go({ [key]: hit }, id);
      });
      return { input, err };
    };
    const selA = picker("cmp-a", "a", a), selB = picker("cmp-b", "b", b);
    const swap = h("button", { type: "button", class: "btn secondary", id: "cmp-swap", text: "Swap", onclick: () => { App.announce("Swapped the two groups."); go({ a: b, b: a }, "cmp-swap"); } });
    main.insertBefore(h("div", { class: "filters cmp-pick" }, h("div", { class: "field" }, h("label", { for: "cmp-a", text: "Group A" }), selA.input, selA.err),
      h("div", { class: "field" }, h("label", { for: "cmp-b", text: "Group B" }), selB.input, selB.err), swap, dl), grid);
    if (!a || !b || !byId.has(a) || !byId.has(b)) { message(grid, !a || !b ? "There are not two groups with claims to compare." : "One of those groups is not in the data. Pick two from the lists."); return; }
    if (a === b) { message(grid, "Pick two different groups."); App.announce("Pick two different groups."); return; }
    const d = await api("/insights/compare", { ...w, a, b }).catch((e) => { if (e.name === "AbortError") throw e; return null; });
    if (!d) { message(grid, "This pair could not be compared. Pick two other groups."); return; }
    const [ga, gb] = d.groups, names = [nameKey(ga.name, 0), nameKey(gb.name, 1)];
    for (const [g, i] of [[ga, 0], [gb, 1]]) {
      const span = g.first_ever ? `${fmt.date(g.first_ever)} to ${fmt.date(g.last_ever)}${g.status ? `, ${g.status}` : ""}` : "No claims on record";
      summaryCard(grid, names[i], App.href("actors", g.id), [
        ["Claims in this window", `${fmt.int(g.claims)} (${fmt.pct(g.share, 1)} of all claims)`],
        ["First and last in this window", g.first ? `${fmt.date(g.first)} to ${fmt.date(g.last)}` : "No claims in this window"],
        ["Active over all data", span],
        ["Sector known", coverage(g.with_sector, g.claims)],
        ["Country known", coverage(g.with_country, g.claims)],
        ...(g.prior ? [[`Previous ${fmt.plural(g.prior.days, "day")}`, priorText(g)]] : [])]);
    }
    // claims over time
    const p = Charts.panel(grid, { title: "Claims over time", span: 12, note: `Claims per ${d.granularity}. A group's bars are drawn at the same scale as the other's.`,
      table: () => ({ caption: `Claims per ${d.granularity} for ${names[0]} and ${names[1]}`,
        columns: [{ key: "bucket", label: d.granularity === "month" ? "Month" : d.granularity === "year" ? "Year" : d.granularity === "week" ? "Week starting" : "Day" },
          { key: "a", label: names[0], align: "r", fmt: fmt.int }, { key: "b", label: names[1], align: "r", fmt: fmt.int }],
        rows: d.buckets.map((k, i) => ({ bucket: k, a: ga.series[i] || 0, b: gb.series[i] || 0 })), initialSort: { key: "bucket", dir: 1 } }) });
    p.body.append(legend([[A_COLOR, names[0]], [B_COLOR, names[1]]]), h("div", { class: "cmp-chart" }));
    pairedBars(p.body.querySelector(".cmp-chart"), d.buckets, ga.series, gb.series, d.granularity, names);
    // top sectors and countries: two bar lists each, on the same scale
    for (const [title, key, idKey, link] of [["Top sectors", "sectors", "id", (r) => App.href("overview", "", { sector: r.id })],
      ["Top countries", "countries", "a2", (r) => App.href("overview", "", { country: r.a2 })]]) {
      const max = Math.max(1, ...ga[key].map((r) => r.claims), ...gb[key].map((r) => r.claims));
      [[ga, names[0], A_COLOR], [gb, names[1], B_COLOR]].forEach(([g, nm]) => {
        const pp = Charts.panel(grid, { title: `${title}, ${nm}`, span: 6,
          note: `Where ${nm}'s claims with a known ${key === "sectors" ? "sector" : "country"} were, on the same scale as the other group.`,
          table: () => ({ caption: `${title} for ${nm}`, columns: [{ key: "name", label: key === "sectors" ? "Sector" : "Country" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }],
            rows: g[key], initialSort: { key: "claims", dir: -1 } }) });
        Charts.hbars(pp.body, g[key].map((r) => ({ ...r, value: r.claims })), { kind: g === ga ? "actor" : "", href: link, max });
      });
    }
    // organisations both claimed
    const shared = d.shared.rows;
    const ps = Charts.panel(grid, { title: "Claimed by both", span: 12,
      note: "An organisation claimed by two groups may have been attacked twice, had its data resold, or been posted by an affiliate who changed brands.",
      table: () => ({ caption: `Organisations claimed by both ${names[0]} and ${names[1]}`,
        columns: [{ key: "org", label: "Organisation", render: (r) => hidden(r.org) }, { key: "country", label: "Country" }, { key: "sector", label: "Sector" },
          { key: "a_dates", label: `${names[0]} posted`, render: (r) => r.a_dates.map(fmt.date).join(", ") }, { key: "b_dates", label: `${names[1]} posted`, render: (r) => r.b_dates.map(fmt.date).join(", ") }],
        rows: shared }) });
    if (!shared.length) ps.body.appendChild(h("p", { class: "empty", text: "No organisation was claimed by both groups." }));
    else {
      ps.body.appendChild(h("p", { class: "cmp-total", text: `${fmt.int(d.shared.total)} ${d.shared.total === 1 ? "organisation" : "organisations"} claimed by both groups${d.shared.total > shared.length ? `; the latest ${shared.length} are listed` : ""}.` }));
      ps.body.appendChild(h("ul", { class: "cmp-shared" }, ...shared.map((r) => h("li", {},
        h("b", { text: hidden(r.org) }), h("span", { class: "muted", text: [r.country, r.sector].filter(Boolean).join(", ") }),
        h("span", { text: `${names[0]}: ${r.a_dates.map(fmt.date).join(", ")}` }), h("span", { text: `${names[1]}: ${r.b_dates.map(fmt.date).join(", ")}` })))));
    }
    main.appendChild(h("p", { class: "note cmp-foot", text: d.note }));
  }

  // ---------- two windows
  async function windows(main, grid, st, w) {
    const meta = App.meta, first = meta.first, last = meta.last;
    const len = fmt.days(st.start, st.end);
    const dEnd = addDays(st.start, -1), dStart = addDays(dEnd, -(len - 1));
    const def = dEnd < first ? null : { s: dStart < first ? first : dStart, e: dEnd };
    let bs = st.params.b_start, be = st.params.b_end, note = null;
    if (!(isDate(bs) && isDate(be) && bs <= be)) {
      if (bs || be) note = "The second window in the address was not usable, so the previous period is shown instead.";
      bs = def && def.s; be = def && def.e;
    }
    const sIn = h("input", { type: "date", id: "cmp-bs", min: first, max: last, value: bs || "" });
    const eIn = h("input", { type: "date", id: "cmp-be", min: first, max: last, value: be || "", "aria-describedby": "cmp-err" });
    const err = h("span", { class: "date-err", id: "cmp-err", role: "alert" });
    const apply = () => {
      const s = sIn.value, e = eIn.value, bad = s && e && s > e;
      eIn.setCustomValidity(bad ? "The end date is before the start date." : "");
      eIn.setAttribute("aria-invalid", String(!!bad));
      err.textContent = bad ? "The end date is before the start date. Choose an end date on or after the start date." : "";
      if (s && e && !bad) go({ mode: "windows", b_start: s, b_end: e }, "cmp-be");
    };
    sIn.addEventListener("change", apply); eIn.addEventListener("change", apply);
    const yBtn = h("button", { type: "button", class: "btn secondary", id: "cmp-year", text: "Use the same period a year earlier", onclick: () => {
      const ys = yearBack(st.start), ye = yearBack(st.end), s = ys < first ? first : ys, e = ye > last ? last : ye;
      if (ye < first || s > e) { App.announce("The data does not reach back a year before this window."); err.textContent = "The data does not reach back a year before this window."; return; }
      go({ mode: "windows", b_start: s, b_end: e }, "cmp-year");
    } });
    main.insertBefore(h("div", { class: "filters cmp-pick" },
      h("div", { class: "field cmp-bdates", role: "group", "aria-labelledby": "cmp-bl" }, h("span", { class: "cmp-bl", id: "cmp-bl", text: "Compare with" }),
        h("span", { class: "cmp-dates" }, h("span", { class: "dpair" }, h("label", { for: "cmp-bs", text: "From" }), sIn), h("span", { class: "dpair" }, h("label", { for: "cmp-be", text: "to" }), eIn), err)),
      yBtn), grid);
    if (note) grid.appendChild(h("p", { class: "note", text: note }));
    if (!bs || !be) { message(grid, "There is no earlier period in the data. Choose dates for the window to compare with."); return; }
    const d = await api("/insights/compare-windows", { ...w, b_start: bs, b_end: be }).catch((e) => { if (e.name === "AbortError") throw e; return null; });
    if (!d) { message(grid, "These windows could not be compared. Check the dates and try again."); return; }
    const dates = (x) => `${fmt.date(x.start)} to ${fmt.date(x.end)}`;
    const aLabel = dates(d.a);
    const relYear = yearBack(d.a.start) === d.b.start && yearBack(d.a.end) === d.b.end, relPrev = d.b.end === addDays(d.a.start, -1) && d.b.days === d.a.days;
    const bLabel = relYear ? `the year before, ${dates(d.b)}` : relPrev ? `the period before, ${dates(d.b)}` : dates(d.b);
    for (const [key, title] of [["a", "A: this window"], ["b", "B: compared with"]]) {
      const s = d[key];
      summaryCard(grid, title, null, [["Period", `${fmt.date(s.start)} to ${fmt.date(s.end)}, ${fmt.plural(s.days, "day")}`], ["Claims", fmt.int(s.claims)],
        ["Claims per day", s.per_day == null ? "—" : one(s.per_day)], ["Groups", fmt.int(s.groups)], ["Countries named", fmt.int(s.countries_known)]]);
    }
    const why = String(d.why_not || "the two windows came from different sources").replace(/\.\s*$/, "");
    grid.appendChild(h("p", { class: "note takeaway cmp-compar", text: d.comparable ? "Both windows came from the same crawlers, so percentage changes are shown where the earlier count is at least 20." : `No percentage change is shown: ${why}.` }));
    const cols = (label) => [{ key: "name", label }, { key: "a", label: `A (${aLabel})`, align: "r", fmt: fmt.int }, { key: "b", label: `B (${bLabel})`, align: "r", fmt: fmt.int },
      { key: "change", label: "Change", align: "r", render: (r) => changeText(r.change) }];
    for (const [title, key, label, link] of [["Groups", "groups", "Group", (r) => App.href("actors", r.id)], ["Sectors", "sectors", "Sector", (r) => App.href("overview", "", { sector: r.id })],
      ["Countries", "countries", "Country", (r) => App.href("overview", "", { country: r.a2 })]]) {
      const p = Charts.panel(grid, { title, span: 12, note: `A is ${aLabel}, B is ${bLabel}. Counts, not rates; the change printed beside a row is in claims per day, A against B.`,
        table: () => ({ caption: `${title}: claims in window A and window B`, columns: cols(label), rows: d[key], initialSort: { key: "a", dir: -1 } }) });
      p.body.append(legend([[A_COLOR, `A: ${aLabel}`], [B_COLOR, `B: ${bLabel}`]]), h("div", { class: "cmp-chart" }));
      pairBars(p.body.querySelector(".cmp-chart"), d[key], link);
    }
    for (const [title, key, count, linkNote, empty] of [["New in A", "new_groups", "a", "Groups with claims in A and none in B.", "No group appears only in A."],
      ["Gone since B", "gone_groups", "b", "Groups with claims in B and none in A.", "No group in B is missing from A."]]) {
      const p = Charts.panel(grid, { title, span: 6, note: linkNote });
      const rows = d[key];
      p.body.appendChild(rows.length ? h("ul", { class: "cmp-list" }, ...rows.map((r) => h("li", {}, h("a", { href: App.href("actors", r.id), text: r.name }), h("span", { class: "muted", text: `${fmt.int(r[count])} ${r[count] === 1 ? "claim" : "claims"}` }))))
        : h("p", { class: "empty", text: empty }));
    }
    main.appendChild(h("p", { class: "note cmp-foot", text: d.note }));
  }

  async function render(main, st) {
    const w = win(), mode = st.params.mode === "windows" ? "windows" : "groups";
    main.replaceChildren();
    App.head(main, "Compare", "Two groups side by side, or this window against another.");
    main.appendChild(modeSwitch(mode));
    const grid = h("div", { class: "grid cmp-grid" });
    main.appendChild(grid);
    await (mode === "groups" ? groups(main, grid, st, w) : windows(main, grid, st, w));
    if (refocus) { const el = document.getElementById(refocus); refocus = null; if (el) el.focus({ preventScroll: true }); }
  }

  return { render };
})();
