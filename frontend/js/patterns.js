// v20 Overview panels: "When claims appear" (a posting calendar: do groups post at weekends or on holidays?) and
// "Sectors by country" (which sectors were named in which countries). Both draw from /api/insights/*; every number in a
// takeaway sentence is the server's, none is made up here. The drawing is Charts.calendar and Charts.matrix (charts.js).
App.patterns = (() => {
  const { h, fmt, href } = App;
  const DAY_LABEL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const SET_LABEL = { us: "US federal holidays", ru: "the Russian New Year holidays" };
  const SET_NAME = { us: "US federal", ru: "Russian New Year" };
  const one = (x) => (Math.round(x * 10) / 10).toFixed(1);                 // a mean a day, one decimal
  const sig2 = (x) => String(Number(x.toPrecision(2)));                    // two significant figures

  // the takeaway paragraph: a bold first sentence, then the rest in plain weight
  const take = (first, rest) => h("p", { class: "pat-take" }, h("b", { text: first }), rest.length ? ` ${rest.join(" ")}` : "");

  function calendar(grid, d) {
    const wk = d.weekday || [];
    const withDays = wk.filter((r) => r.days > 0);
    const hs = d.holiday_summary || {};
    const p = Charts.panel(grid, { title: "When claims appear", span: 12, collapsible: true, note: d.note || "",
      table: () => ({ caption: "Claims by weekday and on holidays",
        columns: [{ key: "kind", label: "Kind" }, { key: "day", label: "Day" }, { key: "days", label: "Days with data", align: "r", fmt: (v) => (v == null ? "" : fmt.int(v)) },
          { key: "claims", label: "Claims", align: "r", fmt: fmt.int }, { key: "mean", label: "Mean or usual", align: "r", fmt: (v) => (v == null ? "—" : one(v)) },
          { key: "ratio", label: "Ratio", align: "r", fmt: (v) => (v == null ? "—" : `×${sig2(v)}`) }],
        rows: [...wk.map((r) => ({ kind: "Weekday", day: r.label || DAY_LABEL[r.dow], days: r.days, claims: r.claims, mean: r.mean, ratio: null })),
          ...(d.holidays || []).map((r) => ({ kind: "Holiday", day: `${fmt.date(r.d)}, ${r.name} (${SET_NAME[r.set] || r.set})`, days: null, claims: r.claims, mean: r.expected, ratio: r.ratio }))],
        sortable: false }) });
    if (d.weekend_share == null || !withDays.length) {
      p.body.appendChild(h("p", { class: "empty", text: "No claims in this window." }));
      return p;
    }
    // the takeaway, from the response only
    const first = `Weekends carried ${fmt.pct(d.weekend_share, 1)} of claims, against ${fmt.pct(d.weekend_expected, 1)} if every day were alike.`;
    const rest = [];
    const by = [...withDays].sort((a, b) => b.mean - a.mean);
    if (by.length > 1) rest.push(`The busiest weekday was ${by[0].label}, ${one(by[0].mean)} a day; the quietest was ${by[by.length - 1].label}, ${one(by[by.length - 1].mean)}.`);
    else rest.push(`The only weekday with data was ${by[0].label}, ${one(by[0].mean)} a day.`);
    for (const k of ["us", "ru"]) {
      const s = hs[k];
      if (!s || !(s.days > 0) || s.ratio == null) continue;
      const how = s.ratio >= 0.9 && s.ratio <= 1.1 ? "about the same claims as usual" : `${sig2(s.ratio)}× the usual claims`;
      rest.push(`On ${SET_LABEL[k]} there were ${how} for that weekday (${fmt.plural(s.days, "day")}).`);
    }
    p.body.appendChild(take(first, rest));
    const cal = h("div", { class: "pat-cal" });
    p.body.appendChild(cal);
    Charts.calendar(cal, d, { onPick: (day) => App.setWindow(day, day) });
    const prof = h("div", { class: "pat-prof" });
    p.body.append(h("h3", { class: "pat-sub", text: "Average claims by weekday" }), prof);
    Charts.hbars(prof, wk.map((r) => ({ name: r.label || DAY_LABEL[r.dow], value: Math.round(r.mean * 10) / 10 })), { kind: "victim" });
    // hbars rounds to whole numbers; a mean a day needs its decimal
    prof.querySelectorAll(".hbar .v span").forEach((el, i) => {
      el.removeAttribute("data-num");
      el.textContent = one(wk[i].mean);
    });
    prof.querySelectorAll(".hbar .track").forEach((el, i) => el.setAttribute("aria-label", `${wk[i].label || DAY_LABEL[wk[i].dow]}: ${one(wk[i].mean)} claims a day`));
    return p;
  }

  function matrix(grid, d) {
    const rows = d.rows || [], cols = d.cols || [], cells = d.cells || [];
    const long = () => ({ caption: "Claims by sector and victim country",
      columns: [{ key: "sector", label: "Sector" }, { key: "country", label: "Country" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int },
        { key: "share", label: "Share of sector", align: "r", fmt: (v) => fmt.pct(v, 1) }],
      rows: rows.flatMap((r, i) => cols.map((c, j) => ({ sector: r.name, country: c.name, claims: (cells[i] || [])[j] || 0,
        share: r.total ? ((cells[i] || [])[j] || 0) / r.total : 0 }))).filter((r) => r.claims > 0),
      initialSort: { key: "claims", dir: -1 } });
    const none = !d.with_both;
    const p = Charts.panel(grid, { title: "Sectors by country", span: 12, collapsible: true, note: d.note || "", table: none ? null : long });
    if (none) {
      p.body.appendChild(h("p", { class: "empty", text: "No claim in this window has both a sector and a country." }));
      return p;
    }
    let best = null;
    cells.forEach((line, i) => line.forEach((n, j) => { if (n > 0 && (!best || n > best.n)) best = { n, i, j }; }));
    const sentences = [];
    // the same article and case rules as the Bottom line (overview.js): "the United States", sector names in lower case
    const the = (n) => (/^(United |The )|^(Netherlands|Philippines|Bahamas|Gambia|Maldives|Seychelles|Comoros|Czech Republic)$/.test(n) ? "the " : "") + n;
    const lc = (n) => (/[A-Z]{2}/.test(n) ? n : n.toLowerCase());
    if (best) { const sn = lc(rows[best.i].name); sentences.push(`${sn[0].toUpperCase()}${sn.slice(1)} in ${the(cols[best.j].name)} is the largest pairing: ${fmt.int(best.n)} ${best.n === 1 ? "claim" : "claims"}.`); }
    const held = cols.reduce((a, c) => a + (c.total || 0), 0);
    sentences.push(`The top ${fmt.int(cols.length)} countries hold ${fmt.pct(held / d.with_both, 0)} of claims with both known.`);
    p.body.appendChild(h("p", { class: "pat-take" }, h("b", { text: sentences[0] }), sentences[1] ? ` ${sentences[1]}` : ""));
    const box = h("div", { class: "pat-matrix" });
    p.body.appendChild(box);
    Charts.matrix(box, d, { href: (r, c) => href("overview", "", { sector: r.id, country: c.a2 }) });
    return p;
  }

  return { calendar, matrix };
})();
