// Overview: what happened in the window. One sentence first, then the shape of it over time,
// who did it, where, and to which sectors; then the claims themselves.
App.pages.overview = {
  async render(main, st) {
    const { h, fmt, api, win, href } = App;
    const w = win();
    const [ov, ser, top, mat, ctry, sect, news, watch] = await Promise.all([
      api("/overview", w), api("/series", w), api("/actors/top", { ...w, limit: 15 }), api("/actors/matrix", { ...w, top: 12 }),
      api("/countries", w), api("/sectors", w), api("/news/stories", { ...w, limit: 5 }).catch(() => null),
      api("/watchlist/matches", w).catch(() => null)]);
    const crime = await api("/crime/summary", w).catch(() => null);      // one cheap call; the strip is left out if it fails
    main.replaceChildren();

    // lede: a fixed "Bottom Line Up Front" heading over the key numbers (the trend, counts and dates live in
    // the numbers row below and the time-window bar above)
    const ch = ov.prior ? fmt.change(ov.claims, ov.prior.claims, ov.prior.comparable) : null;
    const priorDays = ov.prior ? fmt.int(fmt.days(ov.prior.start, ov.prior.end)) : "";
    App.head(main, `Overview · ${fmt.date(ov.start)} to ${fmt.date(ov.end)}`, "Bottom Line Up Front",
      `${fmt.int(ov.claims)} leak-site claims by ${fmt.plural(ov.actors, "group")} between ${fmt.date(ov.start)} and ${fmt.date(ov.end)}`
      + (ch && ch.c != null ? `, ${ch.c > 0 ? "up" : "down"} ${Math.abs(ch.c * 100).toFixed(0)}% on the ${priorDays} days before.`
        : ch && ch.incomparable ? `. The ${priorDays} days before had ${fmt.int(ov.prior.claims)}, but no trend can be read from that: ${ov.prior.why_not}.`
          : "."));
    // the KPI values are keyed (data-key) and numeric (data-num): when the window changes they count from the old value to the new
    const kpi = (id, n, f = "int") => ({ "data-key": `kpi-${id}`, "data-num": n, "data-fmt": f });
    const facts = h("div", { class: "facts region" },
      h("div", {}, h("b", { ...kpi("claims", ov.claims), text: fmt.int(ov.claims) }), h("span", { text: "claims (resolved across crawlers)" })),
      h("div", {}, h("b", { ...kpi("actors", ov.actors), text: fmt.int(ov.actors) }), h("span", { text: ov.actors === 1 ? "group posting" : "groups posting" })),
      ov.prior ? h("div", {}, h("b", { class: ch && ch.c != null ? ch.cls : "", ...(ch && ch.c != null ? kpi("change", ch.c * 100, "pct") : {}), text: ch && ch.c != null ? ch.text : "—" }),
        h("span", { text: `vs ${fmt.int(ov.prior.claims)} in the previous ${priorDays} days${ch && ch.incomparable ? " (not comparable: different sources or missing data)" : ""}` })) : null,
      ov.top_actor ? h("div", {}, h("b", { "data-key": "kpi-top" }, h("a", { href: href("actors", ov.top_actor.id), text: ov.top_actor.name })),
        h("span", { text: `posted the most: ${fmt.int(ov.top_actor.claims)}` })) : null,
      h("div", {}, h("b", { ...kpi("countries", ov.countries), text: fmt.int(ov.countries) }), h("span", { text: `victim countries (known for ${fmt.pct(ov.with_country / (ov.claims || 1))})` })),
      ov.seen_by_2plus_sources ? h("div", {}, h("b", { ...kpi("twosrc", ov.seen_by_2plus_sources), text: fmt.int(ov.seen_by_2plus_sources) }), h("span", { text: "claims seen by two crawlers" })) : null);
    main.appendChild(facts);
    // data caveats in the window: bulk dumps (with the switch to leave them out) and days with no data at all
    const notes = [];
    if (ov.bulk && ov.bulk.claims) {
      notes.push(h("span", {}, ov.bulk.excluded
        ? `${fmt.plural(ov.bulk.claims, "claim")} that arrived in bulk dumps (one group, ${ov.bulk.min_per_day} or more in a day) are left out of every count. `
        : `${fmt.plural(ov.bulk.claims, "claim")} (${fmt.pct(ov.bulk.claims / (ov.claims || 1))}) arrived in bulk dumps: one group, ${ov.bulk.min_per_day} or more in a day. Some are campaigns posted at once, some re-posted old breaches. `,
        h("button", { class: "btn small secondary", type: "button",
          text: ov.bulk.excluded ? "Count them again" : `Leave them out (−${fmt.int(ov.bulk.claims)} claims)`,       // feedforward: say what pressing it does
          onclick: () => App.setBulkExcluded(!ov.bulk.excluded) })));
    }
    if (ov.no_data_days) notes.push(h("span", { text: `The crawlers recorded nothing on ${fmt.plural(ov.no_data_days, "day")} of this window; the chart marks those periods as missing data. ` }));
    if (notes.length) main.appendChild(h("div", { class: "callout", role: "note" }, ...notes));
    // the watchlist, when anything on it shows up in this window
    const hits = (watch?.terms || []).filter((t) => t.claims_total || t.news_total);
    if (hits.length) {
      main.appendChild(h("div", { class: "callout", role: "note" }, h("span", {},
        h("b", { text: "Watchlist: " }),
        hits.slice(0, 4).map((t) => `${t.term} (${fmt.plural(t.claims_total, "claim")}, ${fmt.plural(t.news_total, "news document")})`).join("; ")
          + (hits.length > 4 ? `; and ${hits.length - 4} more` : "") + " in this window. "),
        h("a", { href: href("watchlist", "", {}), text: "See the matches" })));
    }

    // beyond leak sites: official records for the same window (each figure opens its Crime statistics tab)
    const hd = crime && crime.headline;
    if (hd) {
      const items = [];
      const fact = (v, text, tab) => items.push(h("div", {}, h("b", {}, h("a", { href: href("crime", tab, {}), text: v })), h("span", { text })));
      const people = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)} million` : fmt.int(n));
      if (hd.hhs) fact(fmt.int(hd.hhs.breaches), `health-data breaches reported to HHS, ${people(hd.hhs.individuals)} people affected`, "breaches");
      if (hd.hibp) fact(people(hd.hibp.accounts), "accounts in breaches dated in the window (Have I Been Pwned)", "breaches");
      if (hd.sec) fact(fmt.int(hd.sec.filings), "SEC 8-K cyber-incident filings", "breaches");
      const last = (x) => (x && x.series.length ? x.series[x.series.length - 1] : null);
      const idt = last(hd.ic3 && hd.ic3.identity_theft), har = last(hd.ic3 && hd.ic3.harassment);
      if (idt) fact(fmt.int(idt.complaints), `identity-theft complaints to the FBI in ${idt.year}`, "phishing");
      if (har) fact(fmt.int(har.complaints), `harassment and stalking complaints to the FBI in ${har.year}`, "phishing");
      if (items.length) main.appendChild(h("section", { class: "beyond", "aria-labelledby": "beyond-h" },
        h("h2", { id: "beyond-h", text: "Beyond leak sites" }),
        h("p", { class: "note", text: "Leak sites show only ransomware and extortion claims. Official records for the same window:" }),
        h("div", { class: "facts" }, items),
        h("p", { class: "note" }, h("a", { href: href("crime", "", {}), text: "All crime statistics and what each source covers" }))));
    }

    const grid = h("div", { class: "grid" });
    main.appendChild(grid);

    // over time
    const p1 = Charts.panel(grid, { title: "Claims over time",
      note: `${ser.granularity === "month" ? "Monthly" : ser.granularity === "week" ? "Weekly" : "Daily"}. Counted on the day a crawler first saw the post. `
        + "Click a bar to narrow the window to it.",
      table: () => ({ columns: [{ key: "t", label: "Period" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int },
        ...Object.keys(ser.buckets[0]?.by_source || {}).map((k) => ({ key: k, label: `Posts seen by ${k}`, align: "r", fmt: fmt.int }))],
      rows: ser.buckets.map((b) => ({ t: b.t, claims: b.claims, ...(b.by_source || {}) })), initialSort: { key: "t", dir: 1 } }) });
    Charts.timeBars(p1.body, ser.buckets, { granularity: ser.granularity, events: ser.events, end: ov.end, bySource: true, runs: ser.runs,
      onPick: (s, e) => App.setWindow(s < App.meta.first ? App.meta.first : s, e > App.meta.last ? App.meta.last : e) });

    // in the news: the most covered stories in the window (all cybercrime, not only ransomware)
    if (news) {
      const pn = Charts.panel(grid, { title: "In the news", collapsible: false,
        note: `${fmt.plural(news.total, "cybercrime story", "cybercrime stories")} in the window, grouped from ${App.textSources()}. The five most covered:` });
      const ul = h("ol", { class: "news-mini" });
      for (const s of news.rows) {
        ul.appendChild(h("li", {}, h("a", { href: href("news", s.id), text: s.title }),
          h("p", { class: "story-meta" }, h("time", { datetime: s.first_seen, text: fmt.date(s.first_seen) }), " · ", fmt.plural(s.outlets, "outlet"),
            ...s.categories.slice(0, 2).map((c) => h("span", { class: "tag", text: c.label })),
            ...s.actors.slice(0, 2).map((a) => h("a", { class: "tag actor", href: href("actors", a.id) }, App.kindChip("actor", a.name))))));
      }
      if (!news.rows.length) ul.appendChild(h("li", { class: "empty", text: "No news stories in this window. The News & clusters page says how far the news data reaches." }));
      pn.body.append(ul, h("p", {}, h("a", { href: href("news", "", {}), text: "All stories, coverage and categories" })));
    }

    // who
    const topComparable = !top.length || top[0].comparable !== false;
    const p2 = Charts.panel(grid, { title: "Most active groups", span: 5,
      note: topComparable ? "Claims in the window; the figure on the right is the change on the previous period of the same length."
        : "Claims in the window; on the right, the previous period's count. Its sources differ from this window's, so no percentage is given.",
      table: () => ({ columns: [{ key: "name", label: "Group" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int },
        { key: "prior", label: "Previous period", align: "r", fmt: fmt.int }, { key: "share", label: "Share", align: "r", fmt: (v) => fmt.pct(v, 1) },
        { key: "first", label: "First in window", fmt: fmt.date }, { key: "last", label: "Last", fmt: fmt.date }], rows: top }) });
    Charts.hbars(p2.body, top.map((r) => ({ ...r, value: r.claims })), { kind: "actor", href: (r) => href("actors", r.id),
      sub: (r) => { const c = fmt.change(r.claims, r.prior, r.comparable); return c ? h("small", { class: c.cls, text: c.text }) : null; } });

    const p3 = Charts.panel(grid, { title: "Who led each period", span: 7, open: false,
      note: `The 12 most active groups in the window, by ${mat.granularity}. Click a name for its profile.`,
      table: () => ({ columns: [{ key: "name", label: "Group" }, ...mat.columns.map((c, i) => ({ key: "c" + i, label: c, align: "r", fmt: fmt.int }))],
        rows: mat.rows.map((r) => ({ name: r.name, ...Object.fromEntries(r.cells.map((v, i) => ["c" + i, v])) })) }) });
    Charts.heat(p3.body, mat, { onRow: (r) => App.go("actors", r.id) });

    // where
    const p4 = Charts.panel(grid, { title: "Where the victims are", span: 7,
      note: `Country is known for ${fmt.int(ctry.with_country)} of ${fmt.int(ctry.total)} claims in the window (ThreatCluster records it from 2024; RansomWatch never did). Click a country to list its claims.`,
      table: () => ({ columns: [{ key: "name", label: "Country" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }], rows: ctry.rows,
        onRow: (r) => App.go("overview", "", { country: r.a2 }), caption: "Claims by victim country. Press Enter on a row to list its claims." }) });
    await Charts.worldMap(p4.body, ctry.rows, { onPick: (r) => App.go("overview", "", { country: r.a2 }) });

    const p5 = Charts.panel(grid, { title: "Sectors", span: 5,
      note: `Known for ${fmt.int(sect.with_sector)} of ${fmt.int(sect.total)} claims. Labels come from ThreatCluster, mapped to STIX industry sectors. Click one to list its claims.`,
      table: () => ({ columns: [{ key: "name", label: "Sector" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }], rows: sect.rows,
        onRow: (r) => App.go("overview", "", { sector: r.id }), caption: "Claims by sector. Press Enter on a row to list its claims." }) });
    Charts.hbars(p5.body, sect.rows.slice(0, 14).map((r) => ({ ...r, value: r.claims })), { kind: "victim", href: (r) => href("overview", "", { sector: r.id }) });

    // the claims themselves: the filter pill (facets.js) applies at once, server-side; the search box narrows by victim name
    const p6 = Charts.panel(grid, { title: "Claims", note: "Newest first. A claim merges the same post seen by several crawlers." });
    const KEYS = ["actor", "country", "sector", "seen"], PARAM = { actor: "group", country: "country", sector: "sector", seen: "seen" };
    const csv = (v) => (v ? String(v).split(",").map((x) => x.trim()).filter(Boolean) : []);
    const region = (code) => { try { return new Intl.DisplayNames(["en"], { type: "region" }).of(code) || code; } catch (e) { return code; } };
    const initial = Object.fromEntries(KEYS.map((k) => [k, csv(st.params[PARAM[k]])]));
    const q = h("input", { class: "bub-search", type: "search", placeholder: "search victims…", autocomplete: "off", maxlength: 100,
      "aria-label": "Filter claims by victim name" });
    const labels = {};                                       // facet key -> { value: label }, for the status line and the Sector column
    const toFacets = (fx) => fx.map((f) => {
      labels[f.key] = Object.fromEntries(f.values.map((v) => [v.v, v.label]));
      return { key: f.key, label: f.label, values: f.values.map((v) => ({ v: v.v, n: v.n,
        label: f.key === "country" && v.v !== "-" ? region(v.v) : v.label })) };
    });
    const apiParams = () => {
      const sel = fac ? fac.selected() : Object.fromEntries(KEYS.map((k) => [k, new Set(initial[k])]));
      return Object.fromEntries(KEYS.map((k) => [k, sel[k] && sel[k].size ? [...sel[k]].join(",") : null]));
    };
    let fac = null;
    const [fx0, first] = await Promise.all([api("/claims/facets", { ...w, ...apiParams() }), api("/claims", { ...w, limit: 100, ...apiParams() })]);
    fac = App.Facets.mount({ id: "claims-filter", label: "Filter claims", facets: toFacets(fx0.facets), selected: initial,
      onChange: () => { sync(); schedule(); } });
    const controls = h("div", { class: "bub-controls" }, fac.wrap, fac.pop, q);
    const status = h("p", { class: "claims-status", role: "status" });
    const box = h("div", { class: "scroll" });
    const pager = h("div", { class: "pager" });
    p6.body.append(controls, status, box, pager);
    let offset = 0, seq = 0, total = first.total;
    const sectorName = (id) => (labels.sector && labels.sector[id]) || (Object.fromEntries(sect.rows.map((r) => [r.id, r.name]))[id]) || id || "";
    const sync = () => { const p = apiParams(); for (const k of KEYS) App.setParam(PARAM[k], p[k]); };    // reload, back and share keep the filter
    const paintStatus = () => {
      const sel = fac.selected(), parts = KEYS.filter((k) => sel[k] && sel[k].size)
        .map((k) => `${fx0.facets.find((f) => f.key === k).label}: ${[...sel[k]].map((v) => (k === "country" && v !== "-" ? region(v) : (labels[k] && labels[k][v]) || v)).join(", ")}`);
      status.replaceChildren(...(parts.length ? [`Showing ${fmt.int(total)} claims · ${parts.join(" · ")} `,
        h("button", { class: "linklike", type: "button", text: "Clear filters", onclick: () => fac.clear() })] : []));
    };
    const draw = (res) => {
      total = res.total;
      box.replaceChildren();
      Charts.renderTable(box, { sortable: false, rows: res.rows, columns: [
        { key: "date", label: "Seen", fmt: fmt.date, cls: "nowrap" },
        { key: "victim", label: "Victim", render: (r) => h("span", {}, r.victim, App.officialBadge(r.official)) },
        { key: "actor_name", label: "Group", render: (r) => h("a", { href: href("actors", r.actor), text: r.actor_name }) },
        { key: "country", label: "Country" }, { key: "sector", label: "Sector", render: (r) => sectorName(r.sector) },
        { key: "sources", label: "Seen by", render: (r) => r.sources.join(", ") }] });
      pager.replaceChildren(
        h("button", { type: "button", disabled: offset === 0, onclick: () => { offset = Math.max(0, offset - 100); load(); }, text: "Newer" }),
        h("span", { text: `${fmt.int(res.total ? offset + 1 : 0)}–${fmt.int(Math.min(offset + 100, res.total))} of ${fmt.int(res.total)}` }),
        h("button", { type: "button", disabled: offset + 100 >= res.total, onclick: () => { offset += 100; load(); }, text: "Older" }));
      paintStatus();
    };
    // the options' counts and the list move together; a later answer never overwrites an earlier question's newer one
    const load = async (withFacets) => {
      const my = ++seq, p = { ...w, q: q.value.trim(), ...apiParams() };
      const [fx, res] = await Promise.all([withFacets ? api("/claims/facets", p) : null, api("/claims", { ...p, limit: 100, offset })]);
      if (my !== seq) return;
      if (fx) fac.setFacets(toFacets(fx.facets));
      draw(res);
    };
    let tq = null;
    const schedule = () => { clearTimeout(tq); tq = setTimeout(() => { offset = 0; load(true); }, 150); };
    q.addEventListener("input", () => { clearTimeout(tq); tq = setTimeout(() => { offset = 0; load(true); }, 250); });
    draw(first);
    if (KEYS.some((k) => initial[k].length)) { p6.setOpen(true); p6.el.scrollIntoView({ block: "start" }); }
  },
};
