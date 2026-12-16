// Actors: a directory, and a profile per actor that maps everything known about it, with the
// evidence for how its names were resolved into one actor.
const TACTICS = ["reconnaissance", "resource-development", "initial-access", "execution", "persistence", "privilege-escalation",
  "defense-evasion", "credential-access", "discovery", "lateral-movement", "collection", "command-and-control", "exfiltration", "impact"];

const usdWords = (n) => (n >= 1e9 ? `$${(n / 1e9).toFixed(1)} billion` : n >= 1e6 ? `$${(n / 1e6).toFixed(1)} million` : App.fmt.usd(n));

// Rows past a limit are hidden, not dropped, so a column sort still orders every row (the table redraws its body on a sort).
function limitRows(tbl, limit) {
  const apply = () => { if (tbl.tBodies[0]) [...tbl.tBodies[0].rows].forEach((tr, i) => { tr.style.display = i >= limit() ? "none" : ""; }); };
  new MutationObserver(apply).observe(tbl, { childList: true });
  apply();
  return apply;
}

App.pages.actors = {
  async render(main, st) {
    return st.rest ? this.profile(main, st, st.rest) : this.directory(main, st);
  },

  async directory(main, st) {
    const { h, fmt, api, win, href } = App;
    // v19 lifelines: whole history (not windowed), bulk-aware; the page still loads if this endpoint is unavailable
    const [res, life, pipe] = await Promise.all([api("/actors", win()),
      App.lifelines ? api("/insights/lifelines", { limit: 40, ...(App.bulkExcluded() ? { bulk: "exclude" } : {}) }).catch(() => null) : null,
      api("/pipeline").catch(() => null)]);
    // the Sources page's count is the number of actors the resolve step produced from source records
    const resolved = (Array.isArray(pipe) ? (pipe.find((x) => x.stage === "resolve-actors") || {}).stats : null)?.actors;
    main.replaceChildren();
    App.head(main, `${fmt.int(res.rows.filter((r) => r.claims).length)} groups posted claims in the window`,
      "Each row is one actor after entity resolution: leak-site names from different crawlers, MITRE ATT&CK groups and software, MISP families, the Ransomware Tool/Vulnerability Matrices and names used in news are merged when the evidence says they are the same.");
    // v21: why this page counts differently from Sources (the reason is in the code: this list leaves malware out, and adds leak-site groups no source describes)
    main.appendChild(h("p", { class: "note act-count", text: `${fmt.int(res.total)} actors after entity resolution.` + (resolved != null && resolved !== res.total
      ? ` The Sources page counts ${fmt.int(resolved)}: that figure is taken when the source records are merged, so it includes malware and software entries that this list leaves out, and it comes before groups known only from leak-site claims are added.` : "") }));
    if (life && life.rows && life.rows.length) {
      const lgrid = h("div", { class: "grid" });
      main.appendChild(lgrid);
      App.lifelines.panel(lgrid, life);
    }
    // The filter pill (facets.js), applied in the browser: the whole directory is fetched once. Counts follow the same rule as
    // the server's facets: each facet counts the rows that pass the search and every OTHER facet's ticks, not its own.
    const FACETS = [
      { key: "kind", label: "Kind", opts: [["ransomware", "Ransomware operation", (r) => r.kind === "ransomware"],
        ["threat-group", "Threat group (ATT&CK)", (r) => r.kind === "threat-group"]] },
      { key: "act", label: "Activity", opts: [["window", "Posted claims in this window", (r) => r.claims > 0],
        ["quiet", "No claims in this window", (r) => r.claims === 0 && r.claims_all > 0], ["never", "Never on a leak site", (r) => r.claims_all === 0]] },
      { key: "ev", label: "Evidence", opts: [["ttps", "Has tools, TTPs or CVEs", (r) => r.ttps > 0], ["review", "Needs review", (r) => !!r.review],
        ["none", "No tools or review flag", (r) => !(r.ttps > 0) && !r.review]] },
    ];
    const csv = (v) => (v ? String(v).split(",").map((x) => x.trim()).filter(Boolean) : []);
    const initial = Object.fromEntries(FACETS.map((f) => [f.key, csv(st.params[f.key])]));
    // v21: the list starts with the actors that have claims in the window (the rest are one click away)
    let showAll = st.params.all === "1";
    const PAGE = 50;
    let limit = PAGE;
    const q = h("input", { class: "bub-search", type: "search", placeholder: "search names and aliases…", autocomplete: "off", maxlength: 80,
      "aria-label": "Filter actors by name or alias" });
    const nameOk = (r, f) => !f || r.name.toLowerCase().includes(f) || (r.alias_text || "").includes(f);
    const passes = (r, sel, skip, f) => nameOk(r, f) && (skip === "act" || showAll || sel.act.size > 0 || r.claims > 0)
      && FACETS.every((x) => x.key === skip || !sel[x.key].size || x.opts.some(([v, , t]) => sel[x.key].has(v) && t(r)));
    const facetsFor = (sel, f) => FACETS.map((x) => ({ key: x.key, label: x.label, values: x.opts.map(([v, label, t]) => ({ v, label, color: "var(--k-actor)",
      n: res.rows.filter((r) => t(r) && passes(r, sel, x.key, f)).length })) }));
    const fac = App.Facets.mount({ id: "actors-filter", label: "Filter actors", facets: facetsFor(Object.fromEntries(FACETS.map((x) => [x.key, new Set(initial[x.key])])), ""),
      selected: initial, onChange: (sel) => { for (const x of FACETS) App.setParam(x.key, [...sel[x.key]].join(",") || null); refresh(); } });
    const controls = h("div", { class: "bub-controls" }, fac.wrap, fac.pop, q);
    const status = h("p", { class: "claims-status", role: "status" });
    const key = h("p", { class: "note act-key" }, "Dot: ", App.kindChip("actor", "ransomware operation"), " ", App.kindChip("group", "threat group"), ".");
    const box = h("div", { class: "scroll act-rows", style: { maxHeight: "none" } });
    const pager = h("p", { class: "act-pager" });
    const panel = h("section", { class: "panel" }, controls, status, key, box, pager);
    main.appendChild(panel);
    let tbl = null, matches = 0;
    const paintPager = () => {
      const shown = Math.min(limit, matches);
      pager.replaceChildren(...(matches > PAGE ? [`${fmt.int(shown)} of ${fmt.int(matches)} listed. `,
        shown < matches ? h("button", { class: "btn secondary small", type: "button", text: `Show ${PAGE} more`, onclick: () => more(limit + PAGE) }) : null, " ",
        shown < matches ? h("button", { class: "btn secondary small", type: "button", text: `Show all ${fmt.int(matches)}`, onclick: () => more(Infinity) }) : null] : []));
    };
    const more = (to) => {
      const was = Math.min(limit, matches);
      limit = to;
      applyLimit();
      paintPager();
      App.announce(`${fmt.int(Math.min(limit, matches))} of ${fmt.int(matches)} actors listed.`);
      const next = tbl && tbl.tBodies[0] && tbl.tBodies[0].rows[was];
      const link = next && next.querySelector("a");
      if (link) link.focus({ preventScroll: false });
    };
    // rows past the limit are hidden, not left out, so a click on a column heading sorts every match and the first rows of that order show
    const applyLimit = () => { if (tbl && tbl.tBodies[0]) [...tbl.tBodies[0].rows].forEach((tr, i) => { tr.style.display = i >= limit ? "none" : ""; }); };
    const draw = () => {
      const f = q.value.trim().toLowerCase(), sel = fac.selected();
      const rows = res.rows.filter((r) => passes(r, sel, null, f));
      matches = rows.length;
      limit = PAGE;
      const restricted = !showAll && !sel.act.size;
      status.replaceChildren(`Showing ${fmt.int(rows.length)} of ${fmt.int(res.rows.length)} actors${restricted ? " with claims in this window" : ""}. `,
        restricted ? h("button", { class: "linklike", type: "button", text: "Show all", onclick: () => { showAll = true; App.setParam("all", "1"); refresh(); const b = status.querySelector("button"); if (b) b.focus(); } })
          : showAll && !sel.act.size ? h("button", { class: "linklike", type: "button", text: "Only actors with claims in this window", onclick: () => { showAll = false; App.setParam("all", null); refresh(); const b = status.querySelector("button"); if (b) b.focus(); } }) : null);
      box.replaceChildren();
      tbl = Charts.renderTable(box, { rows, initialSort: { key: "claims", dir: -1 }, columns: [
        { key: "name", label: "Actor", render: (r) => h("span", {}, App.kindChip(r.kind === "threat-group" ? "group" : "actor", ""), " ", h("a", { href: href("actors", r.id), text: r.name })) },
        { key: "claims", label: "Claims in window", align: "r", fmt: fmt.int },
        { key: "claims_all", label: "All time", align: "r", fmt: fmt.int },
        { key: "first", label: "First claim", fmt: fmt.date, cls: "nowrap" }, { key: "last", label: "Latest", fmt: fmt.date, cls: "nowrap" },
        { key: "ttps", label: "Tools, TTPs, CVEs", align: "r", fmt: fmt.int },
        { key: "aliases", label: "Names", align: "r", fmt: fmt.int },
        { key: "review", label: "Needs review", render: (r) => r.review ? h("span", { class: "tag", title: r.review, "aria-label": `Needs review: ${r.review}`, text: "Yes" }) : "" }] });
      // v21: one tab stop per row (its name link); the rest of the row is a bigger mouse target for the same link
      tbl.addEventListener("click", (e) => { if (e.target.closest("a, button")) return; const a = e.target.closest("tbody tr") && e.target.closest("tbody tr").querySelector("a"); if (a) a.click(); });
      new MutationObserver(applyLimit).observe(tbl, { childList: true });
      applyLimit();
      paintPager();
    };
    const refresh = () => { fac.setFacets(facetsFor(fac.selected(), q.value.trim().toLowerCase())); draw(); };
    let t = null;
    q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(refresh, 150); });
    draw();
  },

  async profile(main, st, id) {
    const { h, fmt, api, win, href } = App;
    const bulk = App.bulkExcluded() ? { bulk: "exclude" } : {};
    const [a, sec, lifeEnd] = await Promise.all([api(`/actors/${id}`, win()),
      api("/sectors", { ...win(), actor: id }).catch(() => null),                                   // how many of the window's claims have a known sector
      api("/insights/lifelines", { limit: 1, ...bulk }).catch(() => null)]);                       // data_end, for the status chip
    main.replaceChildren();
    const kindKey = a.kind === "threat-group" ? "group" : a.kind === "malware" ? "malware" : "actor";
    main.appendChild(h("a", { class: "backlink", href: href("actors", ""), text: "All actors" }));
    const seen = new Set([a.name.toLowerCase()]);
    const aka = a.aliases.filter((x) => !seen.has(x.toLowerCase()) && seen.add(x.toLowerCase()));
    // v21: the same status rules as the lifelines (insights_api.status_of): new within 90 days of the newest claim in the data, else by days since the last claim
    const STATUS = { new: "New", active: "Active", quiet: "Quiet", gone: "Gone" };
    const dataEnd = (lifeEnd && lifeEnd.data_end) || App.meta.last;
    const status = a.first && a.last && dataEnd ? (() => {
      const dd = (x, y) => Math.round((Date.parse(x) - Date.parse(y)) / 864e5);
      if (dd(dataEnd, a.first) <= 90) return "new";
      const since = dd(dataEnd, a.last);
      return since <= 30 ? "active" : since <= 180 ? "quiet" : "gone";
    })() : null;
    main.appendChild(h("div", { class: "profile-head" }, h("div", {},
      h("div", { class: "profile-title" }, h("h1", { text: a.name }),
        status ? h("span", { class: `ll-chip st-${status}`, title: `${STATUS[status]}: ${{ new: "first claim within 90 days of the newest claim in the data", active: "last claim within 30 days of the newest", quiet: "last claim within 180 days of the newest", gone: "no claim for over 180 days" }[status]}`, text: STATUS[status] }) : null),
      h("p", { class: "aka", text: `${{ actor: "Ransomware operation", group: "Threat group", malware: "Malware" }[kindKey]}.${aka.length ? ` Also called ${aka.slice(0, 18).join(", ")}${aka.length > 18 ? ", …" : ""}.` : ""}` }),
      a.review ? h("p", { class: "note", text: `Needs a check: ${a.review}` }) : null)));
    const fact = (value, label) => h("div", {}, h("dt", { text: label }), h("dd", {}, value));
    main.appendChild(h("dl", { class: "facts" },
      fact(fmt.int(a.claims), "claims in the window"),
      fact(fmt.int(a.claims_all), a.first ? `all time, ${fmt.date(a.first)} to ${fmt.date(a.last)}` : "all time"),
      a.last ? fact(fmt.date(a.last), "last claim") : null,
      fact(fmt.int(a.techniques.length), "ATT&CK techniques"),
      fact(fmt.int(a.tools.length), "tools"),
      fact(fmt.int(a.cves.length), "exploited CVEs"),
      fact(h("span", {}, h("a", { href: href("timeline", "", { actor: a.id }), text: "Timeline" }), ", ", h("a", { href: href("graph", "", { node: a.id }), text: "Graph" })), "see also")));

    // v21: the ransom total, from the profile's payment data (a floor: only wallets someone reported)
    {
      const pby = (a.crime && a.crime.payments_by_year) || [];
      const n = pby.length ? pby.reduce((x, y) => x + y.payments, 0) : a.wallets.reduce((x, y) => x + (y.payments || 0), 0);
      const usd = pby.length ? pby.reduce((x, y) => x + (y.usd || 0), 0) : a.wallets.reduce((x, y) => x + (y.received_usd || 0), 0);
      const years = pby.length ? pby.map((y) => y.year) : a.wallets.flatMap((w) => [w.first, w.last]).filter(Boolean).map((d) => +d.slice(0, 4));
      if (n > 0 && usd > 0 && years.length) {
        const y0 = Math.min(...years), y1 = Math.max(...years);
        main.appendChild(h("p", { class: "ransom-lead", text: `${usdWords(usd)} in ${fmt.plural(n, "payment")} to ${fmt.plural(a.wallets.length, "wallet")}, ${y0 === y1 ? y0 : `${y0}\u2013${y1}`} (a floor: reported wallets only).` }));
      }
    }
    if (a.first && a.claims < a.claims_all * 0.5 && (a.first < App.state.start || a.last > App.state.end)) {
      main.appendChild(h("p", { class: "callout" }, h("b", { text: "Note. " }), `${a.claims ? "Most" : "All"} of ${a.name}'s ${fmt.int(a.claims_all)} claims fall outside the window. `,
        h("button", { class: "btn secondary", type: "button", text: `Show ${fmt.date(a.first)} to ${fmt.date(a.last)}`, onclick: () => App.setWindow(a.first, a.last) })));
    }
    const grid = h("div", { class: "grid" });
    main.appendChild(grid);
    if (a.series && a.claims > 0) {
      const p = Charts.panel(grid, { title: "Claims over time", note: "In the window.",
        table: () => ({ columns: [{ key: "t", label: "Period" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }], rows: a.series.buckets }) });
      Charts.timeBars(p.body, a.series.buckets, { granularity: a.series.granularity, events: a.series.events, end: App.state.end, color: "var(--k-actor)", height: 180, runs: a.series.runs });
    }
    const pc = Charts.panel(grid, { title: "Victim countries", span: 6, note: "Where country is known (ThreatCluster, 2024 on).",
      table: () => ({ columns: [{ key: "name", label: "Country" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }], rows: a.countries }) });
    Charts.hbars(pc.body, a.countries.map((r) => ({ ...r, value: r.claims })), { kind: "victim" });
    const ps = Charts.panel(grid, { title: "Victim sectors", span: 6,
      note: sec && sec.total ? `Where the sector is known (${fmt.int(sec.with_sector)} of ${fmt.int(sec.total)} claims).` : undefined,
      table: () => ({ columns: [{ key: "name", label: "Sector" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }], rows: a.sectors }) });
    Charts.hbars(ps.body, a.sectors.map((r) => ({ ...r, value: r.claims })), { kind: "victim" });

    // how they operate: techniques by tactic, tools by category, CVEs
    const pt = Charts.panel(grid, { title: "How they operate", note: "ATT&CK techniques grouped by tactic, in kill-chain order (MITRE ATT&CK). Tools from ATT&CK and the Ransomware Tool Matrix."
      + (a.family_root ? ` Includes what these sources record for the ${a.family_root.name} family as a whole.` : ""),
      table: () => ({ columns: [{ key: "value", label: "ID" }, { key: "label", label: "Technique" }, { key: "category", label: "Tactics" }, { key: "src", label: "Source" }],
        rows: a.techniques.map((t) => ({ ...t, src: t.sources.join(", ") })) }) });
    if (a.techniques.length) {
      const byT = new Map();
      for (const t of a.techniques) for (const tac of (t.category || "other").split(",")) {
        if (!byT.has(tac)) byT.set(tac, []);
        byT.get(tac).push(t);
      }
      const order = [...TACTICS.filter((x) => byT.has(x)), ...[...byT.keys()].filter((x) => !TACTICS.includes(x))];
      pt.body.appendChild(h("div", { class: "ttp" }, order.map((tac) => h("section", {}, h("h4", { text: tac.replace(/-/g, " ") }),
        h("ul", {}, byT.get(tac).map((t) => h("li", {}, t.url ? App.extLink(t.url, t.value) : t.value, " ",
          (t.label || "").replace(/^T[\d.]+\s*/, ""))))))));
    } else pt.body.appendChild(h("p", { class: "empty", text: "No ATT&CK mapping for this actor." }));
    if (a.tools.length) {
      const byC = new Map();
      for (const t of a.tools) for (const c of (t.categories.length ? t.categories : ["Other"])) {
        if (!byC.has(c)) byC.set(c, []);
        byC.get(c).push(t);
      }
      pt.body.appendChild(h("h3", { text: `Tools (${a.tools.length})` }));
      pt.body.appendChild(h("div", { class: "ttp" }, [...byC.entries()].map(([c, ts]) => h("section", {}, h("h4", { text: c }),
        h("ul", {}, ts.map((t) => h("li", { title: t.sources.join(", ") }, h("b", { text: t.name }))))))));
    }
    // v19: exploit probability (FIRST EPSS) for each CVE; the model version and date come with /crime/exploited
    const expl = a.cves.length ? await api("/crime/exploited", win()).catch(() => null) : null;
    const epssLoaded = !!(expl && expl.loaded && expl.loaded["first-epss"]) || a.cves.some((c) => c.epss != null);   // dataset present, as opposed to a CVE it does not score
    const epssMeta = epssLoaded && expl ? expl.epss : null;
    const epssPct = (v) => (v > 0 && v < 0.0005 ? "<0.1%" : `${(v * 100).toFixed(1)}%`);
    const epssTop = (p) => (p == null ? null : `top ${Math.max(1, Math.ceil((1 - p) * 100 - 1e-9))}%`);
    const epssCol = { key: "epss_s", label: "Exploit probability (EPSS)", align: "r", cls: "nowrap",
      render: (c) => (c.epss == null ? h("span", { class: "muted", text: "not scored" })
        : h("span", {}, epssPct(c.epss), epssTop(c.epss_percentile) ? h("small", { class: "muted", text: ` ${epssTop(c.epss_percentile)}` }) : null)) };
    const pv = Charts.panel(grid, { title: "Vulnerabilities exploited", span: 12 });
    pv.note.replaceChildren("From the Ransomware Vulnerability Matrix, with CISA ", (App.term ? App.term("kev", "Known Exploited Vulnerabilities (KEV)") : "Known Exploited Vulnerabilities (KEV)"), " status", ...(epssLoaded ? [" and FIRST's ", (App.term ? App.term("epss", "exploit probability (EPSS)") : "exploit probability (EPSS)")] : []), ".");
    if (a.cves.length) Charts.renderTable(pv.body, { rows: a.cves.map((c) => ({ ...c, epss_s: c.epss == null ? -1 : c.epss })), initialSort: { key: "cve", dir: -1 }, columns: [
      { key: "cve", label: "CVE", cls: "nowrap", render: (c) => h("a", { href: href("graph", "", { node: `cve:${c.cve}` }), text: c.cve }) },
      { key: "vendor", label: "Vendor" }, { key: "product", label: "Product" },
      { key: "kev_added", label: "In KEV since", fmt: fmt.date, cls: "nowrap" },
      { key: "kev_ransomware", label: "Known ransomware use", render: (c) => c.kev_ransomware ? h("span", { class: `tag ${c.kev_ransomware === "Known" ? "kev" : ""}`, text: c.kev_ransomware === "Known" ? "Yes" : "Not known" }) : "—" },
      ...(epssLoaded ? [epssCol] : [])] });
    else pv.body.appendChild(h("p", { class: "empty", text: "None recorded." }));
    if (a.cves.length && !epssLoaded) pv.el.querySelector(".panel-inner").appendChild(h("p", { class: "source" }, "Exploit probabilities (EPSS) are not in this build; see ", h("a", { href: href("sources", "", {}), text: "Sources & pipeline" }), "."));
    else if (a.cves.length) pv.el.querySelector(".panel-inner").appendChild(h("p", { class: "source" }, "Exploit probabilities: ", App.extLink("https://www.first.org/epss", "EPSS by FIRST"),
      epssMeta ? ` (model ${epssMeta.model_version}, scored ${fmt.date(epssMeta.score_date)})` : ""));

    const pi = Charts.panel(grid, { title: "Indicators of compromise", span: 12 });
    if (a.indicators.total) pi.note.replaceChildren(`${fmt.int(a.indicators.total)} `, (App.term ? App.term("ioc", "IoCs") : "IoCs"), ` from malware-analysis reports: ${Object.entries(a.indicators.by_type).map(([k, v]) => `${fmt.int(v)} ${k}`).join(", ")}.`);
    else pi.note.replaceChildren("None linked yet. ", h("a", { href: href("sources", "", {}), text: "Which sources are loaded" }), ".");
    if (a.indicators.sample.length) Charts.renderTable(pi.body, { rows: a.indicators.sample, sortable: false, columns: [
      { key: "type", label: "Type" }, { key: "value", label: "Value", render: (r) => h("span", { class: "mono", text: r.value }) },
      { key: "context", label: "Report says" }, { key: "first_seen", label: "Seen", fmt: fmt.date }] });

    const pr = Charts.panel(grid, { title: "Reports that name it", span: 7, note: "News documents and malware IoC reports in the window that name it. Open one to see what was extracted from its text." });
    if (a.reports.length) {
      const ul = h("ul", { style: { margin: 0, paddingLeft: "18px" } });
      for (const r of a.reports) ul.appendChild(h("li", { style: { marginBottom: "4px" } }, h("span", { class: "muted", text: `${fmt.date(r.date)}  ` }),
        r.url ? App.extLink(r.url, r.title) : r.title, " ",
        h("button", { class: "toggle", type: "button", text: "What was found", "aria-label": `What was found in ${r.title}`, onclick: () => showDoc(r.id, { [a.id]: a.name }) })));
      pr.body.appendChild(h("div", { class: "scroll" }, ul));
    } else pr.body.appendChild(h("p", { class: "empty", text: "None in this window." }));

    const pn = Charts.panel(grid, { title: "In the news", span: 5,
      note: "Story clusters that name this actor in the window: every article, post and digest about one event counts once." });
    const nres = await App.api("/news/stories", { ...App.win(), actor: a.id, limit: 8 }).catch(() => null);
    if (nres && nres.rows.length) {
      pn.body.appendChild(h("ol", { class: "news-mini" }, nres.rows.map((s) => h("li", {}, h("a", { href: href("news", s.id), text: s.title }),
        h("p", { class: "story-meta" }, h("time", { datetime: s.first_seen, text: fmt.date(s.first_seen) }), ", ", fmt.plural(s.outlets, "outlet"), ", ", fmt.plural(s.docs, "document"))))));
      if (nres.total > nres.rows.length) pn.body.appendChild(h("p", {}, h("a", { href: href("news", "", { actor: a.id }), text: `All ${fmt.int(nres.total)} stories` })));
    } else pn.body.appendChild(h("p", { class: "empty", text: "No news stories name it in this window." }));

    // crime statistics about this actor (official and community datasets); each panel appears only when there is something
    const cr = a.crime || {};
    const credit = (text) => h("p", { class: "source", text });
    const money = (n) => (n == null ? "—" : n >= 1e9 ? `$${(n / 1e9).toFixed(1)} billion` : n >= 1e6 ? `$${(n / 1e6).toFixed(1)} million` : fmt.usd(n));
    if (cr.advisories && cr.advisories.length) {
      const pg = Charts.panel(grid, { title: "Government advisories", span: 12,
        note: `${fmt.plural(cr.advisories.length, "CISA #StopRansomware advisory names", "CISA #StopRansomware advisories name")} this group in its title.` });
      Charts.renderTable(pg.body, { rows: cr.advisories, initialSort: { key: "released", dir: -1 }, caption: "Government advisories naming this group", columns: [
        { key: "code", label: "Advisory", cls: "nowrap", render: (r) => App.extLink(r.url, r.code) },
        { key: "title", label: "Title", render: (r) => App.extLink(r.url, r.title) },
        { key: "released", label: "Released", fmt: fmt.date, cls: "nowrap" },
        { key: "updated", label: "Updated", cls: "nowrap", render: (r) => (r.updated && r.updated !== r.released ? fmt.date(r.updated) : "—") }] });
      pg.el.querySelector(".panel-inner").append(credit("Source: CISA #StopRansomware advisories (US Government work, public domain). An advisory is linked to a group only when its title names the group."));
    }
    if (cr.payments_by_year && cr.payments_by_year.length) {
      const py = Charts.panel(grid, { title: "Ransom payments by year", span: 7, note: "Payments into this actor's attributed wallets, valued at the day's closing price. A floor: only reported wallets.",
        table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "payments", label: "Payments", align: "r", fmt: fmt.int }, { key: "usd", label: "USD", align: "r", fmt: fmt.usd }], rows: cr.payments_by_year }) });
      Charts.timeBars(py.body, cr.payments_by_year.map((r) => ({ t: String(r.year), claims: r.usd })), { granularity: "year", height: 180, color: "var(--k-wallet)", label: "paid", valueFmt: money,
        tickFmt: (n) => `$${d3.format("~s")(n).replace("G", "B")}` });
      py.el.querySelector(".panel-inner").append(credit("Source: Ransomwhere."));
    }
    // v21: wallets below the chart, full width, ten rows then "Show all"; the address is cut in the middle for the eye only (title, link text and CSV keep it whole)
    {
      const pw = Charts.panel(grid, { title: "Wallets and payments", span: 12,
        table: undefined });
      if (a.wallets.length) {
        pw.note.textContent = `${fmt.plural(a.wallets.length, "wallet")} attributed to this actor.`;
        const WALLET_ROWS = 10;
        let wl = WALLET_ROWS;
        const short = (w) => h("a", { class: "mono wa", title: w.address, href: href("graph", "", { node: `wallet:${w.chain}:${w.address}` }) },
          h("span", { class: "wa-s", text: w.address.slice(0, -4) }), h("span", { class: "wa-e", text: w.address.slice(-4) }));
        const wt = Charts.renderTable(pw.body, { rows: a.wallets, csv: "Wallets", initialSort: { key: "received_usd", dir: -1 }, caption: "Wallets attributed to this actor", columns: [
          { key: "address", label: "Address", render: short },
          { key: "payments", label: "Payments", align: "r", fmt: fmt.int }, { key: "received", label: "BTC", align: "r" },
          { key: "received_usd", label: "USD", align: "r", fmt: fmt.usd }] });
        const more = h("p", { class: "act-pager" });
        const apply = limitRows(wt, () => wl);
        const paint = () => more.replaceChildren(...(a.wallets.length > WALLET_ROWS ? [`${fmt.int(Math.min(wl, a.wallets.length))} of ${fmt.int(a.wallets.length)} shown. `,
          wl < a.wallets.length ? h("button", { class: "btn secondary small", type: "button", text: `Show all ${fmt.int(a.wallets.length)}`, onclick: () => { wl = Infinity; apply(); paint(); App.announce(`All ${fmt.int(a.wallets.length)} wallets shown.`); } })
            : h("button", { class: "btn secondary small", type: "button", text: `Show ${WALLET_ROWS} only`, onclick: () => { wl = WALLET_ROWS; apply(); paint(); } })] : []));
        paint();
        pw.body.appendChild(more);
      } else pw.body.appendChild(h("p", { class: "empty" }, "No wallets attributed yet. ", h("a", { href: href("sources", "", {}), text: "Which sources are loaded" }), "."));
    }
    if (cr.sanctions && cr.sanctions.length) {
      const ps2 = Charts.panel(grid, { title: "Sanctions (US Treasury OFAC)", span: 12, note: "A designation is a sanctions decision by the US Treasury, not a conviction." });
      Charts.renderTable(ps2.body, { rows: cr.sanctions, sortable: false, columns: [{ key: "name", label: "Designated" }, { key: "kind", label: "Kind" },
        { key: "programs", label: "Programmes", render: (r) => r.programs.join(", ") }, { key: "countries", label: "Countries", render: (r) => r.countries.join(", ") },
        { key: "crypto_addresses", label: "Crypto addresses", align: "r", fmt: fmt.int }] });
      ps2.el.querySelector(".panel-inner").append(credit("Source: US Treasury OFAC, Specially Designated Nationals list (public domain)."));
    }
    if (cr.political_incidents) {
      const pp2 = Charts.panel(grid, { title: "Political cyber incidents (EuRepoC)", span: 12,
        note: `${fmt.int(cr.political_incidents.total)} incidents attributed to it in all, ${fmt.int(cr.political_incidents.in_window)} in the window. Attribution is as coded by the repository.` });
      Charts.renderTable(pp2.body, { rows: cr.political_incidents.rows, sortable: false, columns: [{ key: "start_date", label: "Started", fmt: fmt.date, cls: "nowrap" },
        { key: "name", label: "Incident" }, { key: "incident_types", label: "Types", render: (r) => r.incident_types.join(", ") },
        { key: "receiver_countries", label: "Targeted", render: (r) => r.receiver_countries.join(", ") }] });
      pp2.el.querySelector(".panel-inner").append(credit("Source: European Repository of Cyber Incidents, CC BY-NC 4.0 (non-commercial use only)."));
    }
    if (cr.crypto_hacks) {
      const ph2 = Charts.panel(grid, { title: "Crypto hacks (DeFiLlama)", span: 12,
        note: `${fmt.int(cr.crypto_hacks.total)} hacks name this actor, ${money(cr.crypto_hacks.usd)} in all (${fmt.int(cr.crypto_hacks.in_window)} in the window). Named only where DeFiLlama's description names it.` });
      Charts.renderTable(ph2.body, { rows: cr.crypto_hacks.rows, sortable: false, columns: [{ key: "date", label: "Date", fmt: fmt.date, cls: "nowrap" },
        { key: "name", label: "Hack", render: (r) => (r.reference ? App.extLink(r.reference, r.name) : r.name) }, { key: "amount_usd", label: "Stolen", align: "r", fmt: money },
        { key: "technique", label: "Technique" }] });
      ph2.el.querySelector(".panel-inner").append(credit("Source: DeFiLlama hacks dataset."));
    }
    if ((cr.official_matches && cr.official_matches.length) || (cr.sec_filings && cr.sec_filings.length)) {
      const pm = Charts.panel(grid, { title: "Official breach records that may match this group's claims", span: 12,
        note: "Possible matches: the same organisation name and dates within a year. Check before relying on one; names collide and a claim is not a confirmed breach." });
      if (cr.official_matches.length) Charts.renderTable(pm.body, { rows: cr.official_matches, initialSort: { key: "claim_date", dir: -1 }, columns: [
        { key: "record_name", label: "Official record", render: (r) => h("span", {}, r.record_name, h("small", { class: "muted", text: ` ${r.dataset === "ca-ag-breaches" ? "California AG" : App.OFFICIAL_LABEL[r.dataset] || r.dataset}, ${fmt.date(r.record_date)}` })) },
        { key: "victim_title", label: "Claim on the leak site", render: (r) => (App.victimName || String)(r.victim_title) }, { key: "claim_date", label: "Claimed", fmt: fmt.date, cls: "nowrap" },
        { key: "days_apart", label: "Days apart", align: "r", fmt: fmt.int }] });
      if (cr.sec_filings.length) pm.body.appendChild(h("p", { class: "note" }, "SEC 8-K Item 1.05 filings by companies it claimed: ",
        ...cr.sec_filings.flatMap((f, i) => [i ? "; " : "", f.url ? App.extLink(f.url, `${f.company}, ${fmt.date(f.filed)}`) : `${f.company}, ${fmt.date(f.filed)}`])));
      pm.el.querySelector(".panel-inner").append(credit("Sources: HHS OCR breach portal, Washington attorney general, SEC EDGAR; leak-site claims."));
    }

    const prel = Charts.panel(grid, { title: "Related actors", span: 5, note: "Other groups that claimed the same organisations, and links from ATT&CK (groups that use this ransomware) or from version names." });
    const relList = h("ul", { style: { margin: 0, paddingLeft: "18px" } });
    for (const r of a.related) relList.appendChild(h("li", {}, h("a", { href: href("actors", r.id), text: r.name }),
      h("span", { class: "muted", text: ` ${r.relation.toLowerCase().replace("_", " ")} ${r.direction === "in" ? "(them to this)" : ""}` })));
    for (const r of a.shared_victims) relList.appendChild(h("li", {}, h("a", { href: href("actors", r.id), text: r.name }),
      h("span", { class: "muted", text: ` also claimed ${fmt.plural(r.orgs, "of the same organisations", "of the same organisations")}` })));
    prel.body.appendChild(relList.children.length ? relList : h("p", { class: "empty", text: "None." }));

    const pp = Charts.panel(grid, { title: "How this actor was resolved", span: 7,
      note: "Every source record merged into this actor, and the decisions that merged them. Confidence is on STIX's 0–100 scale." });
    pp.body.appendChild(h("ul", { class: "members", style: { paddingLeft: "18px", margin: "0 0 8px" } }, a.members.map((m) => h("li", {},
      h("b", { text: m.name }), h("span", { class: "muted", text: ` ${m.kind} in ` }), m.url ? App.extLink(m.url, m.source_title || m.source) : (m.source_title || m.source)))));
    if (a.resolution.length) Charts.renderTable(pp.body, { rows: a.resolution, sortable: false, columns: [
      { key: "a", label: "Record" }, { key: "b", label: "Merged with" }, { key: "method", label: "Rule" },
      { key: "confidence", label: "Conf.", align: "r" }, { key: "evidence", label: "Evidence", cls: "evidence" }] });

    const pcl = Charts.panel(grid, { title: "Latest claims", note: "In the window, newest first." });
    Charts.renderTable(pcl.body, { rows: a.recent, sortable: false, columns: [
      { key: "date", label: "Seen", fmt: fmt.date, cls: "nowrap" }, { key: "victim", label: "Victim", render: (r) => h("span", {}, (App.victimName || String)(r.victim), App.officialBadge(r.official)) }, { key: "country", label: "Country" },
      { key: "sector", label: "Sector" }, { key: "sources", label: "Seen by", render: (r) => r.sources.join(", ") }] });
  },
};

// A report's text with the extracted entities underlined, so the evidence is visible.
async function showDoc(ref, actorNames) {
  const { h, fmt } = App;
  const d = await fetch(`/api/documents/by-ref?ref=${encodeURIComponent(ref)}`).then((r) => (r.ok ? r.json() : null));
  const body = App.$("#dlg-body");
  body.replaceChildren();
  if (!d) { body.appendChild(h("p", { text: "This report has no stored text.", id: "dlg-title" })); App.$("#dlg").showModal(); return; }
  body.append(h("h2", { text: d.title, id: "dlg-title" }), h("p", { class: "note", text: `${fmt.date(d.published)}. Underlined: what the extractor found. Dotted: found but rejected (failed checksum or a known example value).` }));
  // v21: say "Actor: Qilin", not "actor:qilin" (an actor id) or "ID" (a country code)
  const cap = (t) => (t ? t.charAt(0).toUpperCase() + t.slice(1) : t);
  const shown = (e) => (e.kind === "actor" ? (actorNames && actorNames[e.norm]) || e.value : e.kind === "country" || e.kind === "sector" ? e.value : e.norm);
  const p = h("div", { class: "doc-text" });
  let at = 0;
  for (const e of d.extractions.filter((e, i, arr) => !arr.slice(0, i).some((x) => x.start < e.end && e.start < x.end))) {
    if (e.start < at) continue;
    p.append(d.text.slice(at, e.start), h("mark", { class: `${e.kind}${e.valid ? "" : " invalid"}`, title: `${cap(e.kind)}: ${shown(e)}${e.note ? " (" + e.note + ")" : ""}`, text: d.text.slice(e.start, e.end) }));
    at = e.end;
  }
  p.append(d.text.slice(at));
  body.appendChild(p);
  const kinds = {};
  for (const e of d.extractions) (kinds[e.kind] = kinds[e.kind] || new Set()).add(shown(e));
  body.appendChild(h("ul", { class: "doc-found" }, Object.entries(kinds).map(([k, v]) => h("li", {}, h("b", { text: `${cap(k)}: ` }), [...v].join(", ")))));
  if (d.source_tags) body.appendChild(h("p", { class: "note", text: `The source's own tags: ${Object.entries(d.source_tags).filter(([, v]) => v && v.length).map(([k, v]) => `${k}: ${[].concat(v).slice(0, 8).join(", ")}`).join("; ")}` }));
  if (d.url) body.appendChild(h("p", {}, App.extLink(d.url, "Original", { label: `Original of ${d.title}` })));
  App.$("#dlg").showModal();
}
