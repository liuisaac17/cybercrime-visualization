// Overview: what happened in the window. One sentence first, then the shape of it over time,
// who did it, where, and to which sectors; then the claims themselves.
App.pages.overview = {
  async render(main, st) {
    const { h, fmt, api, win, href } = App;
    const w = win();
    const [ov, ser, top, mat, ctry, sect, news, watch] = await Promise.all([
      api("/overview", w), api("/series", w), api("/actors/top", { ...w, limit: 15 }), api("/actors/matrix", { ...w, top: 12 }),
      api("/countries", w), api("/sectors", w), api("/news/stories", { ...w, limit: 5 }).catch(() => null),
      App.isPublic ? null : api("/watchlist/matches", w).catch(() => null)]);
    const crime = await api("/crime/summary", w).catch(() => null);      // one cheap call; the strip is left out if it fails
    // v19: two analyst panels; each fails soft (a null leaves its panel out) and uses the same window and bulk params as everything above
    // v20: the posting calendar and the sector by country matrix, fetched with them and failing soft the same way
    const [surgeD, repeatD, calD, matD] = await Promise.all([api("/insights/surge", w).catch(() => null), api("/insights/repeat-victims", { ...w, limit: 50 }).catch(() => null),
      api("/insights/calendar", w).catch(() => null), api("/insights/matrix", { ...w, rows: 12, cols: 10 }).catch(() => null)]);
    main.replaceChildren();

    // the hero (js/hero.js): the page's only h1. The claims, groups, change on the previous period, countries and top group
    // all live there, so no "facts" row follows it
    App.hero.render({ ov, ser });
    // v17: the Bottom line, in the Intelligence Community's BLUF form: the judgment first, then key points, then confidence and gaps.
    // Every figure comes from the responses above; nothing is predicted. The confidence level follows fixed rules, never a guess.
    {
      const pri = ov.prior, chg = pri ? fmt.change(ov.claims, pri.claims, pri.comparable) : null;
      const span = `the ${fmt.plural(fmt.days(ov.start, ov.end), "day")} to ${fmt.date(ov.end)}`;
      const pd = pri ? fmt.plural(fmt.days(pri.start, pri.end), "day") : "";
      const trendOk = !!(chg && chg.c != null);                          // a percentage can be read: comparable, and the earlier count is large enough
      const lead = top[0] || ov.top_actor, cr = ctry.rows[0], sr = sect.rows[0], story = news && news.rows[0];
      const the = (n) => (/^(United |The )|^(Netherlands|Philippines|Bahamas|Gambia|Maldives|Seychelles|Comoros|Czech Republic)$/.test(n) ? "the " : "") + n;
      const lc = (n) => (/[A-Z]{2}/.test(n) ? n : n.toLowerCase());
      const actorLink = (a) => h("a", { href: href("actors", a.id), text: a.name });
      const ctryLink = () => h("a", { href: href("overview", "", { country: cr.a2 }), text: the(cr.name) });
      const sectLink = () => h("a", { href: href("overview", "", { sector: sr.id }), text: lc(sr.name) });
      const hasC = !!(cr && ctry.with_country), pct0 = (x) => fmt.pct(x, 0);
      // 1. the judgment, bold: direction and size of the change, then the scale, then the leader and the main targets
      const scale = [`${fmt.int(ov.claims)} leak-site ${ov.claims === 1 ? "claim" : "claims"} by ${fmt.plural(ov.actors, "group")}`, lead ? [", led by ", actorLink(lead)] : "", "."];
      let judge;
      if (trendOk) {
        const dir = Math.abs(chg.c) < 0.02 ? "was level (within \u00b12%)" : `${chg.c > 0 ? "rose" : "fell"} ${fmt.int(Math.abs(chg.c) * 100)}%`;
        judge = [`Ransomware and data-extortion activity ${dir} in ${span}: `, ...scale];
      } else if (chg && chg.incomparable) {
        judge = [`Ransomware and data-extortion activity cannot be compared with the previous period (different sources); in ${span} there were `, ...scale];
      } else if (pri && chg) {
        judge = [`Ransomware and data-extortion activity cannot be put as a percentage change (the previous period had only ${fmt.int(pri.claims)} claims); in ${span} there were `, ...scale];
      } else {
        judge = [`Ransomware and data-extortion activity has no earlier period here to compare with; in ${span} there were `, ...scale];
      }
      if (hasC || sr) {
        judge.push(" Named victims were most often in ");
        if (hasC) judge.push(ctryLink());
        if (hasC && sr) judge.push(" and in ");
        if (sr) judge.push(sectLink());
        judge.push(".");
      }
      // 2. the key points
      const pts = [];
      let trend;
      if (trendOk) trend = [`${fmt.int(ov.claims)} claims, ${Math.abs(chg.c) < 0.02 ? "level with" : chg.c > 0 ? `up ${fmt.int(chg.c * 100)}% on` : `down ${fmt.int(-chg.c * 100)}% on`} ${fmt.int(pri.claims)} in the previous ${pd}.`];
      else if (chg && chg.incomparable) trend = [`${fmt.int(ov.claims)} claims; the previous ${pd} had ${fmt.int(pri.claims)}, but no trend can be read from that: ${pri.why_not || "its sources differ"}.`];
      else if (pri && chg) trend = [`${fmt.int(ov.claims)} claims; the previous ${pd} had ${fmt.int(pri.claims)}, too few for a percentage.`];
      else trend = [`${fmt.int(ov.claims)} claims; there is no earlier period to compare with.`];
      pts.push(["Trend", trend]);
      const grow = top.filter((r) => r.comparable !== false && r.prior >= 20 && r.claims !== r.prior)
        .map((r) => ({ r, c: (r.claims - r.prior) / r.prior })).sort((x, y) => y.c - x.c)[0];
      if (lead) {
        const a = [actorLink(lead), ` posted the most (${fmt.int(lead.claims)})`];
        if (grow && grow.c > 0) a.push(`; `, actorLink(grow.r), ` grew fastest among the ${fmt.int(top.length)} most active (+${fmt.int(grow.c * 100)}%)`);
        a.push(".");
        pts.push(["Actors", a]);
      }
      if (hasC || sr) {
        const g = [];
        if (hasC) g.push(`where the country is known (${pct0(ctry.with_country / (ctry.total || 1))} of claims), `, ctryLink(), ` accounts for ${pct0(cr.claims / ctry.with_country)}`);
        if (sr) g.push(hasC ? "; " : "", sectLink(), ` is the most named sector (${fmt.int(sr.claims)})`);
        g.push(".");
        pts.push(["Targeting", g]);
      }
      if (story) pts.push(["Reporting", ["the most covered story was \u201c", h("a", { href: href("news", story.id), text: story.title }), `\u201d (${fmt.plural(story.outlets, "outlet")}).`]]);
      // 3. confidence: High when the earlier period is comparable, at least 30% of claims were seen by two crawlers and the country is known
      // for at least 60%; Moderate when it is comparable but either coverage test fails; Low when it is not comparable or there is none.
      const two = ov.claims ? (ov.seen_by_2plus_sources || 0) / ov.claims : 0, known = ov.claims ? (ov.with_country || 0) / ov.claims : 0;
      const fails = [];
      if (!trendOk) fails.push(!pri ? "there is no earlier period to compare with" : chg && chg.incomparable ? "the previous period came from different sources"
        : `the previous period had only ${fmt.int(pri.claims)} claims, too few to compare`);
      if (two < 0.3) fails.push(`only ${pct0(two)} of claims were seen by two crawlers (30% needed)`);
      if (known < 0.6) fails.push(`the country is known for only ${pct0(known)} of claims (60% needed)`);
      const level = !trendOk ? "Low" : fails.length ? "Moderate" : "High";
      const floors = "leak sites list only organisations that did not pay, so counts are floors";
      const why = level === "High" ? `The trend compares like with like, ${pct0(two)} of claims were seen by two crawlers and the country is known for ${pct0(known)}; still, ${floors}.`
        : level === "Moderate" ? `The trend compares like with like, but ${fails.join(" and ")}; ${floors}.`
        : `No trend can be read: ${fails.join("; ")}; ${floors}.`;
      const winKey = `${ov.start}|${ov.end}`, changed = App.pages.overview._win != null && App.pages.overview._win !== winKey;
      App.pages.overview._win = winKey;
      const body = h("div", { class: "bluf-body" },
        h("p", { class: "bluf-text" }, h("b", { text: "BLUF: " }), ...judge.flat(3)),
        h("h3", { class: "bluf-sub", text: "Key points" }),
        h("ul", { class: "bluf-points" }, pts.map(([k, v]) => h("li", {}, h("span", { class: "bluf-k", text: `${k}: ` }), ...v.flat(3)))),
        h("p", { class: "bluf-conf" }, h("b", { text: `Confidence: ${level}. ` }), why),
        h("p", { class: "note", text: "Claims are statements by criminal groups, not confirmed breaches." }));
      main.appendChild(h("section", { class: "bluf panel", "aria-labelledby": "bluf-h" },
        h("div", { class: "bluf-head" }, h("h2", { id: "bluf-h" }, App.term ? App.term("bluf", "Bottom line up front") : "Bottom line up front"),
          h("span", { class: "tlp", title: "Traffic Light Protocol: CLEAR. May be shared freely; the data is open source." }, App.term ? App.term("tlp", "TLP:CLEAR") : "TLP:CLEAR"),
          h("span", { class: "bluf-asof" }, "As of ", h("time", { datetime: ov.end, text: fmt.date(ov.end) }))),
        body));
      if (changed && typeof App.decrypt === "function") requestAnimationFrame(() => App.decrypt(body));
    }
    // data caveats in the window: bulk dumps (with the switch to leave them out) and days with no data at all
    const notes = [];
    let bulkSwitch = null;
    if (ov.bulk && ov.bulk.claims) {
      // v14: a real on/off setting, so the one switch (js/switch.js); checked = counted. The text beside it says what the state is.
      const bulkText = ov.bulk.excluded
        ? `${fmt.plural(ov.bulk.claims, "claim")} that arrived in bulk dumps (one group, ${ov.bulk.min_per_day} or more in a day) are left out of every count.`
        : `${fmt.plural(ov.bulk.claims, "claim")} (${fmt.pct(ov.bulk.claims / (ov.claims || 1))}) arrived in bulk dumps: one group, ${ov.bulk.min_per_day} or more in a day. Some are campaigns posted at once, some re-posted old breaches.`;
      const bulkSw = App.switch({ label: "Count bulk dumps", checked: !ov.bulk.excluded, describedBy: "bulk-text", onchange: (on) => { App.switchRefocus = "bulk"; App.setBulkExcluded(!on); } });
      bulkSwitch = bulkSw;
      notes.push(h("span", { class: "switch-line" }, bulkSw.el, h("span", { class: "muted", id: "bulk-text", text: ` ${bulkText} ` })));
    }
    if (ov.no_data_days) notes.push(h("span", { text: `The crawlers recorded nothing on ${fmt.plural(ov.no_data_days, "day")} of this window; the chart marks those periods as missing data. ` }));
    if (ov.seen_by_2plus_sources) notes.push(h("span", { text: `${fmt.int(ov.seen_by_2plus_sources)} of these claims were seen by two crawlers. ` }));
    if (notes.length) main.appendChild(h("div", { class: "callout", role: "note" }, h("b", { text: "Note. " }), ...notes));
    if (bulkSwitch && App.switchRefocus === "bulk") bulkSwitch.button.focus({ preventScroll: true });   // the page redrew under the switch: keep the keyboard where it was
    App.switchRefocus = null;
    // the watchlist, when anything on it shows up in this window
    const hits = (watch?.terms || []).filter((t) => t.claims_total || t.news_total);
    if (hits.length) {
      main.appendChild(h("div", { class: "callout", role: "note" }, h("span", {},
        h("b", { text: "Watchlist. " }),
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

    // v19: what is rising, and who was claimed more than once
    if (surgeD) App.insights.surge(grid, surgeD);
    if (repeatD) App.insights.repeat(grid, repeatD);
    if (calD) App.patterns.calendar(grid, calD);

    // in the news: the most covered stories in the window (all cybercrime, not only ransomware)
    if (news) {
      const pn = Charts.panel(grid, { title: "In the news", collapsible: false,
        note: `${fmt.plural(news.total, "cybercrime story", "cybercrime stories")} in the window, grouped from ${App.textSources()}. The five most covered:` });
      const ul = h("ol", { class: "news-mini" });
      for (const s of news.rows) {
        ul.appendChild(h("li", {}, h("a", { href: href("news", s.id), text: s.title }),
          h("p", { class: "story-meta" }, h("time", { datetime: s.first_seen, text: fmt.date(s.first_seen) }), `, ${fmt.plural(s.outlets, "outlet")}`,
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
    if (matD) App.patterns.matrix(grid, matD);
    // v21: full width below the rows above, so the tall "Most active groups" no longer leaves a gap beside it
    const p3 = Charts.panel(grid, { title: "Who led each period", span: 12, open: false,
      note: `The 12 most active groups in the window, by ${mat.granularity}. Click a name for its profile.`,
      table: () => ({ columns: [{ key: "name", label: "Group" }, ...mat.columns.map((c, i) => ({ key: "c" + i, label: c, align: "r", fmt: fmt.int }))],
        rows: mat.rows.map((r) => ({ name: r.name, ...Object.fromEntries(r.cells.map((v, i) => ["c" + i, v])) })) }) });
    Charts.heat(p3.body, mat, { onRow: (r) => App.go("actors", r.id) });

    // the claims themselves: the filter pill (facets.js) applies at once, server-side; the search box narrows by victim name
    const p6 = Charts.panel(grid, { title: "Claims", note: "Newest first. A claim merges the same post seen by several crawlers." });
    const KEYS = ["actor", "country", "sector", "seen"], PARAM = { actor: "group", country: "country", sector: "sector", seen: "seen" };
    const csv = (v) => (v ? String(v).split(",").map((x) => x.trim()).filter(Boolean) : []);
    const region = (code) => { try { return new Intl.DisplayNames(["en"], { type: "region" }).of(code) || code; } catch (e) { return code; } };
    const initial = Object.fromEntries(KEYS.map((k) => [k, csv(st.params[PARAM[k]])]));
    const q = h("input", { class: "bub-search", type: "search", placeholder: App.victimsHidden && App.victimsHidden() ? "search victims (names are hidden, matches still apply)…" : "search victims…", autocomplete: "off", maxlength: 100,
      "aria-label": "Filter claims by victim name" });
    const cap = (t) => (t ? t.charAt(0).toUpperCase() + t.slice(1) : t);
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
        .map((k) => `${cap(fx0.facets.find((f) => f.key === k).label)}: ${[...sel[k]].map((v) => (k === "country" && v !== "-" ? region(v) : (labels[k] && labels[k][v]) || v)).join(", ")}`);
      status.replaceChildren(...(parts.length ? [`Showing ${fmt.int(total)} claims. ${parts.join("; ")}. Filters apply to the claims table only. `,
        h("button", { class: "linklike", type: "button", text: "Clear filters", onclick: () => fac.clear() })] : []));
    };
    const draw = (res) => {
      total = res.total;
      box.replaceChildren();
      const cols = [
        { key: "date", label: "Seen", fmt: fmt.date, cls: "nowrap" },
        { key: "victim", label: "Victim", render: (r) => h("span", {}, (App.victimName || String)(r.victim), App.officialBadge(r.official)) },
        { key: "actor_name", label: "Group", render: (r) => h("a", { href: href("actors", r.actor), text: r.actor_name }) },
        { key: "country", label: "Country" }, { key: "sector", label: "Sector", render: (r) => sectorName(r.sector) },
        { key: "sources", label: "Seen by", render: (r) => r.sources.join(", ") }];
      const hide = !!(App.victimsHidden && App.victimsHidden());
      // v21: a Watch action per row (not when names are hidden); it opens the watchlist form with the name filled in
      const watchCol = { key: "watch", label: "Watch", render: (r) => (!r.victim ? "" : h("button", { class: "linklike", type: "button", text: "Watch",
        "aria-label": `Watch ${r.victim}`, onclick: () => App.go("watchlist", "", { term: r.victim }) })) };
      Charts.renderTable(box, { sortable: false, rows: res.rows, columns: hide || App.isPublic ? cols : [...cols, watchCol] });
      // the CSV leaves out the Watch column, so it is built here from the other columns
      box.querySelector(".tablewrap")?.before(h("div", { class: "table-tools" }, h("button", { type: "button", class: "btn secondary small csv-btn", text: "CSV",
        "aria-label": "Download Claims as CSV", onclick: () => Charts.downloadCSV(`cybercrime-${App.state.page}-claims-${App.state.start}-to-${App.state.end}.csv`, cols, res.rows) })));
      pager.replaceChildren(
        h("button", { class: "btn secondary small", type: "button", disabled: offset === 0, onclick: () => { offset = Math.max(0, offset - 100); load(); }, text: "Newer" }),
        h("span", { text: `${fmt.int(res.total ? offset + 1 : 0)}–${fmt.int(Math.min(offset + 100, res.total))} of ${fmt.int(res.total)}` }),
        h("button", { class: "btn small", type: "button", disabled: offset + 100 >= res.total, onclick: () => { offset += 100; load(); }, text: "Older" }));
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
