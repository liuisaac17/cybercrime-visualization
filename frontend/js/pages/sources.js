// Sources & pipeline: where every number comes from, how it was standardized and resolved,
// and how much to trust it.
App.pages.sources = {
  async render(main, st) {
    const { h, fmt, api } = App;
    const [src, runs, q, er, gs, docs, feeds, nsum] = await Promise.all([api("/sources"), api("/pipeline"), api("/quality"),
      api("/resolution", { max_confidence: 85, limit: 50 }), api("/graph/stats"), api("/documents", { limit: 10, min_kinds: 3 }),
      api("/news/feeds"), api("/news/summary", {})]);
    main.replaceChildren();
    App.head(main, "Where the numbers come from, and how far to trust them",
      "Four layers: open sources are loaded as-is, standardized to STIX 2.1, resolved into one entity per group, organisation, indicator or wallet and linked into a knowledge graph, then served to this dashboard and over TAXII 2.1.");

    const run = Object.fromEntries(runs.map((r) => [r.stage, r]));
    const by = (layer) => src.sources.filter((s) => s.layer === layer);
    const sum = (arr, k) => arr.reduce((a, s) => a + (s.records[k] || 0), 0);
    const stix = run.stix?.stats || {};
    const ra = run["resolve-actors"]?.stats || {}, rv = run["resolve-victims"]?.stats || {}, gr = run.graph?.stats || {};
    const layers = [
      ["1", "Sources", [`Leak-site feeds: ${fmt.int(sum(by("leak-site"), "posts"))} posts from ${by("leak-site").length} crawlers`,
        `Text: ${fmt.int(sum(by("text"), "documents"))} documents (${App.textSources()}; ${fmt.int(feeds.feeds.filter((f) => f.enabled).length)} web feeds enabled)`,
        `Malware analysis: ${fmt.int(sum(by("ioc"), "reports"))} reports, ${fmt.int(sum(by("ioc"), "indicators"))} IoCs`,
        `Blockchain: ${fmt.int(sum([...by("ledger"), ...by("knowledge")], "wallets"))} wallets, ${fmt.int(sum(by("ledger"), "payments"))} payments`,
        `Actor knowledge: ${fmt.int(sum(by("knowledge"), "actor_records"))} records (ATT&CK, MISP, matrices, KEV)`,
        `Crime statistics: ${by("statistics").length} official and community datasets, ${fmt.int(by("statistics").reduce((a, s) => a + Object.values(s.records).reduce((x, y) => x + y, 0), 0))} records`]],
      ["2", "STIX 2.1 standardizer", [`${fmt.int(stix.objects)} STIX objects in ${Object.keys(stix.by_collection || {}).length} TAXII collections`,
        "Text: actors, CVEs, wallets (checksummed), IoCs, money, data volume and countries extracted from prose",
        "Talos and Unit 42 STIX 2.0 upgraded to 2.1", "Wallets and payments as new STIX SCO types (extension definitions)"]],
      ["3", "Resolution and knowledge graph", [`${fmt.int(ra.actors)} actors from ${fmt.int(ra.links)} merge decisions`,
        `Text grouped into ${fmt.int(App.meta.news?.stories)} news stories (threat clusters)`,
        `${fmt.int(rv.victim_rows)} leak-site posts merged into ${fmt.int(rv.claims)} claims (${fmt.int(rv.cross_source_merges)} matched across crawlers)`,
        `Graph: ${fmt.int(gr.nodes)} nodes, ${fmt.int(gr.edges)} edges, served by ${gs.backend !== "sql" ? "Neo4j"
          : gs.neo4j?.configured ? `SQL tables, because Neo4j isn't reachable (${gs.neo4j.error || "starting"})` : "SQL tables (set NEO4J_URI to use Neo4j)"}`]],
      ["4", "Visualization and API", ["Overview, timeline, graph, actor profiles", "REST API at /docs", "TAXII 2.1 at /taxii2/ for OpenCTI, MISP and other tools"]],
    ];
    main.appendChild(h("ol", { class: "layers", "aria-label": "The four layers" }, layers.map(([n, t, items]) => h("li", { class: "layer" },
      h("div", { class: "n", text: `Layer ${n}` }), h("h3", { text: t }), h("ul", {}, items.map((i) => h("li", { text: i })))))));

    // a second live crawler is what makes cross-checking possible; say how to switch it on when it is off
    const rwl = App.meta.refresh?.posts?.result?.ransomwarelive;
    if (rwl && rwl.skipped) {
      main.appendChild(h("div", { class: "callout", role: "note" }, h("span", {},
        h("b", { text: "One live leak-site crawler. " }),
        "Only RansomLook is pulled live, so few claims can be confirmed by a second crawler. Ransomware.live is free: make a key at ",
        App.extLink("https://my.ransomware.live", "my.ransomware.live"),
        ", then put a line ", h("span", { class: "mono", text: "RANSOMWARELIVE_API_KEY=your-key" }),
        " in a file named ", h("span", { class: "mono", text: ".env" }), " in the dashboard folder and restart start.bat.")));
    }

    const grid = h("div", { class: "grid" });
    main.appendChild(grid);

    // source health: when each leak-site crawler last recorded something, and the feeds that fail
    const hl = App.meta.health;
    if (hl && hl.crawlers && hl.crawlers.length) {
      const ph = Charts.panel(grid, { title: "Source health", span: 12,
        note: `A live crawler is pulled by the refresh and should bring something new every day; one with nothing new for more than ${fmt.plural(hl.quiet_days, "day")} has broken, been blocked, or the refresh isn't running. An archive is a finished dataset: it ends where its data ends.` });
      const state = (c) => c.status === "quiet" ? `quiet for ${fmt.plural(c.days_silent ?? 0, "day")}` : c.status === "ok" ? "ok" : "ended (archive)";
      Charts.renderTable(ph.body, { columns: [{ key: "crawler", label: "Crawler" }, { key: "kind", label: "Kind" },
        { key: "first", label: "First post", fmt: (v) => (v ? fmt.date(v) : "—") }, { key: "last", label: "Latest post", fmt: (v) => (v ? fmt.date(v) : "—") },
        { key: "state", label: "State" }],
        rows: hl.crawlers.map((c) => ({ ...c, kind: c.live ? "live" : "archive", state: state(c) })) });
      if (hl.feeds_failed.length) {
        ph.body.appendChild(h("p", { class: "note" }, `${fmt.plural(hl.feeds_failed.length, "news feed")} failed on the last read: `,
          hl.feeds_failed.map((f) => `${f.title} (${f.error || "no detail"})`).join("; "), ". ",
          h("a", { href: App.href("sources", "", { show: "feeds" }), text: "Feed status" })));
      }
    }

    // coverage
    const pc = Charts.panel(grid, { title: "How complete are the crawlers?", span: 6,
      note: "Where two crawlers ran at the same time, claims seen by both let us estimate how many existed in total (Lincoln–Petersen capture–recapture). It assumes the crawlers miss posts independently and that matching found every shared claim, so read it as a rough guide." });
    for (const p of q.coverage.pairs || []) {
      pc.body.appendChild(h("p", {}, `${fmt.date(p.from)} to ${fmt.date(p.to)}: ${p.a} saw ${fmt.int(p.seen_by_a)}, ${p.b} saw ${fmt.int(p.seen_by_b)}, both saw ${fmt.int(p.seen_by_both)}.`));
      Charts.hbars(pc.body.appendChild(h("div")), [
        { name: `Estimated total`, value: p.estimated_total }, { name: "Seen by either", value: p.union },
        { name: p.b, value: p.seen_by_b }, { name: p.a, value: p.seen_by_a }], {
        sub: (r) => h("small", { class: "muted", text: fmt.pct(r.value / p.estimated_total) }) });
    }
    if (!(q.coverage.pairs || []).length) pc.body.appendChild(h("p", { class: "empty", text: "Needs two crawlers with overlapping dates." }));

    // extraction
    const ex = q.extraction || {};
    const pe = Charts.panel(grid, { title: "Text extraction", span: 6,
      note: "Compared with ThreatCluster's own tags on the same incident summaries. Their tags come from the full articles; the extractor sees only the summary, so 'only theirs' is expected to be high. 'Only ours' are names the extractor found that their tags missed, or false positives." });
    const ag = ex.agreement_with_source_tags || {};
    Charts.renderTable(pe.body, { sortable: false, rows: Object.entries(ag).map(([k, v]) => ({ k, ...v })).filter((r) => r.agreed || r.only_ours || r.only_theirs), columns: [
      { key: "k", label: "Entity" }, { key: "agreed", label: "Agreed", align: "r", fmt: fmt.int }, { key: "only_ours", label: "Only ours", align: "r", fmt: fmt.int },
      { key: "only_theirs", label: "Only theirs", align: "r", fmt: fmt.int },
      { key: "precision_vs_tags", label: "Share of ours they also tagged", align: "r", fmt: (v) => fmt.pct(v) }] });
    pe.body.appendChild(h("p", { class: "note", text: `Found in all text: ${Object.entries(ex.extractions || {}).map(([k, v]) => `${fmt.int(v)} ${k}`).join(", ")}. ${fmt.int(ex.indicator_context_actors)} IoCs labelled with an actor by their report's own description.` }));
    pe.body.appendChild(h("h3", { text: "Read a summary with what was extracted from it" }));
    pe.body.appendChild(h("ul", { style: { margin: 0, paddingLeft: "18px", fontSize: "13.5px" } }, docs.map((d) => h("li", {},
      h("span", { class: "muted", text: `${fmt.date(d.published)} ` }), h("button", { class: "linklike", type: "button", onclick: () => showDocId(d.id), text: d.title })))));

    // resolution review
    const pr = Charts.panel(grid, { title: "Entity resolution", span: 12,
      note: "Every merge is a recorded decision with a rule, a confidence and its evidence. Below: what the rules refused to merge, names that matched no actor, and the lowest-confidence merges, for a person to check." });
    Charts.renderTable(pr.body, { sortable: false, rows: er.summary, columns: [{ key: "kind", label: "What" }, { key: "method", label: "Rule" },
      { key: "links", label: "Decisions", align: "r", fmt: fmt.int }, { key: "min_conf", label: "Confidence", align: "r",
        render: (r) => r.min_conf === r.max_conf ? String(r.min_conf) : `${r.min_conf}–${r.max_conf}` }] });
    if (er.blocked.length) {
      pr.body.appendChild(h("h3", { text: `Merges refused (${er.blocked.length})` }));
      Charts.renderTable(pr.body, { sortable: false, rows: er.blocked, columns: [{ key: "a", label: "Name" }, { key: "b", label: "Would have joined" }, { key: "why_blocked", label: "Why refused" }] });
    }
    pr.body.appendChild(h("h3", { text: `Names in news that matched no actor (${er.unresolved_names.length})` }));
    pr.body.appendChild(h("p", { class: "note", text: er.unresolved_names.join(", ") || "None." }));
    const lowBox = h("div");
    pr.body.append(h("h3", { text: "Lowest-confidence decisions" }), lowBox);
    const filt = h("div", { class: "tablebar" });
    const kindSel = h("select", { "aria-label": "Decision type" }, ["", "actor", "actor-mention", "actor-variant", "claim", "org", "wallet", "indicator"]
      .map((k) => h("option", { value: k, text: k || "All decision types" })));
    const qIn = h("input", { type: "search", placeholder: "Filter by name", "aria-label": "Filter decisions by name" });
    filt.append(kindSel, qIn);
    lowBox.appendChild(filt);
    const tbl = h("div", { class: "scroll" });
    lowBox.appendChild(tbl);
    const loadLow = async () => {
      const r = await api("/resolution", { kind: kindSel.value || null, q: qIn.value.trim() || null, limit: 200 });
      tbl.replaceChildren();
      Charts.renderTable(tbl, { sortable: false, rows: r.rows, columns: [{ key: "kind", label: "What" }, { key: "a", label: "Record" },
        { key: "b", label: "Merged with" }, { key: "method", label: "Rule" }, { key: "confidence", label: "Conf.", align: "r" },
        { key: "evidence", label: "Evidence", cls: "evidence" }] });
    };
    kindSel.addEventListener("change", loadLow);
    let t = null;
    qIn.addEventListener("input", () => { clearTimeout(t); t = setTimeout(loadLow, 250); });
    await loadLow();

    // data quality notes
    const pq = Charts.panel(grid, { title: "Data problems found and handled", span: 6 });
    const notes = [];
    for (const w of q.wallets_rejected || []) notes.push(`MISP galaxy lists ${w.address} for ${w.family}: rejected (${w.reason}).`);
    notes.push(`${fmt.int(rv.domain_label_merges)} claims matched across crawlers only because one posted a domain and the other a company name.`);
    notes.push(`${fmt.int(rv.orgs_claimed_by_2plus_actors)} organisations were claimed by more than one group (re-extortion, affiliates moving, or reused leaks).`);
    notes.push("ThreatCluster sector labels that are model output rather than a sector (\"Real Estate is not on the list…\") are counted as unknown.");
    notes.push("Country codes that aren't ISO 3166 are corrected when unambiguous (UK becomes GB; US state and Canadian province codes) and dropped otherwise (EU, ??).");
    notes.push("A news summary attributed the Bitcoin documentation example address 3J98t1Wp… to a ransomware story; the extractor rejects known example addresses.");
    pq.body.appendChild(h("ul", { style: { margin: 0, paddingLeft: "18px" } }, notes.map((n) => h("li", { text: n, style: { marginBottom: "4px" } }))));

    // web feeds
    const pf = Charts.panel(grid, { title: "Web feeds", span: 12,
      note: `The news, research, social and LinkedIn feeds in backend/app/data/${feeds.file || "news_feeds.json"} (edit it to add or drop one). refresh.bat reads them every 30 minutes with conditional requests; only items about cybercrime are kept, and LinkedIn pages are found through search-engine RSS, never fetched from linkedin.com.` });
    pf.el.id = "feeds";
    const fstat = (f) => !f.last_fetch ? ["feed-never", "never read"] : f.status === "failed" ? ["feed-failed", "failed"] : f.status === "not-modified" ? ["feed-ok", "unchanged"] : ["feed-ok", "ok"];
    if (feeds.error) pf.body.appendChild(h("p", { class: "delta-up", text: `The feed list could not be read: ${feeds.error}` }));
    pf.body.appendChild(h("p", { class: "note", text: `In the database: ${Object.entries(nsum.totals.by_type).filter(([, v]) => v).map(([k, v]) => `${fmt.int(v)} ${App.pages.news.TYPES.find((t) => t.key === k)?.label.toLowerCase() || k}`).join(", ") || "nothing yet"}; news runs ${fmt.date(nsum.data.first)} to ${fmt.date(nsum.data.last)}.` }));
    const fbox = h("div", { class: "scroll" });
    pf.body.appendChild(fbox);
    Charts.renderTable(fbox, { rows: feeds.feeds, initialSort: { key: "kind", dir: 1 }, caption: "Configured web feeds and their last result", columns: [
      { key: "title", label: "Feed", render: (f) => h("span", {}, f.homepage ? App.extLink(f.homepage, f.title) : f.title,
        f.queries?.length ? h("span", { class: "muted", text: ` (${f.queries.length} searches)` }) : null, f.enabled ? null : h("span", { class: "muted", text: " (disabled)" })) },
      { key: "kind", label: "Type", render: (f) => App.pages.news.typeChip(f.kind) },
      { key: "status", label: "Last read", render: (f) => { const [c, t] = fstat(f); return h("span", { class: c, text: f.last_fetch ? `${t}, ${fmt.ago(f.last_fetch)}` : t }); } },
      { key: "kept", label: "Kept / items", align: "r", render: (f) => f.last_fetch ? `${fmt.int(f.kept)} / ${fmt.int(f.items)}` : "—" },
      { key: "total", label: "Stored", align: "r", fmt: fmt.int },
      { key: "error", label: "Problem", render: (f) => f.error ? h("span", { class: "evidence", text: f.error.slice(0, 180) }) : "" }] });

    if (st?.params?.show === "feeds") pf.el.scrollIntoView({ block: "start" });

    // pipeline runs
    const pp = Charts.panel(grid, { title: "Last pipeline run", span: 6, note: "update.bat runs everything once; refresh.bat keeps it running (new posts every few minutes, the full pipeline on a schedule)." });
    Charts.renderTable(pp.body, { sortable: false, rows: runs, columns: [
      { key: "stage", label: "Stage" }, { key: "status", label: "Status", render: (r) => h("span", { class: `status-${r.status}`, text: r.status, "aria-label": r.status === "ok" ? "ok" : r.status }) },
      { key: "finished", label: "Finished" }, { key: "stats", label: "Took", align: "r", render: (r) => r.stats?.seconds != null ? `${r.stats.seconds}s` : "" },
      { key: "error", label: "Error", render: (r) => r.error ? h("span", { class: "delta-up", text: r.error.slice(0, 160) }) : "" }] });

    // sources table
    const ps = Charts.panel(grid, { title: "Sources", note: "Each source's license, when it was last retrieved, what was loaded, and the TAXII collection that serves it as STIX 2.1." });
    Charts.renderTable(ps.body, { sortable: false, rows: src.sources, columns: [
      { key: "title", label: "Source", render: (s) => s.homepage ? App.extLink(s.homepage, s.title || s.name) : (s.title || s.name) },
      { key: "layer", label: "Kind", render: (s) => ({ statistics: "Crime statistics", "leak-site": "Leak-site feed", text: "News and text", ioc: "Malware IoCs", ledger: "Payments ledger", knowledge: "Knowledge base" })[s.layer] || s.layer }, { key: "license", label: "License" },
      { key: "retrieved", label: "Retrieved", render: (s) => s.retrieved ? fmt.date(s.retrieved) : (s.kind === "api" ? "live" : "—") },
      { key: "records", label: "Loaded", render: (s) => Object.entries(s.records).map(([k, v]) => `${fmt.int(v)} ${k.replace("_", " ")}`).join(", ") || "—" },
      { key: "collections", label: "TAXII collection", render: (s) => h("span", {}, ...s.collections.map((c) =>
        h("a", { href: `/taxii2/cti/collections/${c.id}/objects/?limit=20`, target: "_blank", rel: "noopener", text: `${c.name} (${fmt.int(c.objects)})`, style: { display: "block" } }))) }] });
    ps.body.appendChild(h("p", { class: "note", text: `Derived collections: ${src.derived_collections.map((c) => `${c.name} (${fmt.int(c.objects)} objects): ${c.description}`).join("; ")}.` }));
  },
};

async function showDocId(id) {
  const d = await fetch(`/api/documents/${id}`).then((r) => r.json());
  const { h, fmt } = App;
  const body = App.$("#dlg-body");
  body.replaceChildren(h("h2", { text: d.title, id: "dlg-title" }), h("p", { class: "note", text: `${[fmt.date(d.published), d.outlet, d.author].filter(Boolean).join(", ")}. Underlined: what the extractor found. Dotted: found but rejected.` }));
  const p = h("div", { class: "doc-text" });
  let at = 0;
  for (const e of d.extractions) {
    if (e.start < at) continue;
    p.append(d.text.slice(at, e.start), h("mark", { class: `${e.kind}${e.valid ? "" : " invalid"}`, title: `${e.kind}: ${e.norm}${e.note ? " (" + e.note + ")" : ""}`, text: d.text.slice(e.start, e.end) }));
    at = e.end;
  }
  p.append(d.text.slice(at));
  body.appendChild(p);
  if (d.source_tags) body.appendChild(h("p", { class: "note", text: `ThreatCluster's own tags: ${Object.entries(d.source_tags).filter(([, v]) => v && v.length).map(([k, v]) => `${k}: ${[].concat(v).slice(0, 8).join(", ")}`).join("; ")}` }));
  if (d.url) body.appendChild(h("p", {}, App.extLink(d.url, "Original", { label: `Original of ${d.title}` })));
  App.$("#dlg").showModal();
}
