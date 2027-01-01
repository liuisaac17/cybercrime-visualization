// Sources & pipeline: where every number comes from, how it was standardized and resolved,
// and how much to trust it.
App.pages.sources = {
  async render(main, st) {
    const { h, fmt, api, isPublic } = App;
    const published = isPublic ? `This is a published copy, built ${fmt.date(App.meta.built)}` : "";
    const [src, runs, q, er, gs, docs, feeds, nsum, crimeSum] = await Promise.all([api("/sources"), api("/pipeline"), api("/quality"),
      api("/resolution", { max_confidence: 85, limit: 50 }), api("/graph/stats"), api("/documents", { limit: 10, min_kinds: 3 }),
      api("/news/feeds"), api("/news/summary", {}), api("/crime/summary", {}).catch(() => null)]);
    main.replaceChildren();
    App.head(main, "Where the numbers come from, and how far to trust them",
      "Six layers, from the cover down: a cover of security, access and licences over five working layers. Open sources are loaded as-is, standardized to STIX 2.1, resolved into one entity per group, organisation, indicator or wallet and linked into a knowledge graph, then served to this dashboard and over TAXII 2.1 from one FastAPI server.");

    const run = Object.fromEntries(runs.map((r) => [r.stage, r]));
    const by = (layer) => src.sources.filter((s) => s.layer === layer);
    const sum = (arr, k) => arr.reduce((a, s) => a + (s.records[k] || 0), 0);
    const stix = run.stix?.stats || {};
    const ra = run["resolve-actors"]?.stats || {}, rv = run["resolve-victims"]?.stats || {}, gr = run.graph?.stats || {};
    // v18: the exploded view (js/exploded.js): six layers, each with a line of figures and bullets that open to their detail.
    // Every figure is read from the responses above; the sentences are what the codebase does (README.md, docs/, backend/app).
    const I = fmt.int;
    const nColl = Object.keys(stix.by_collection || {}).length;
    const pad = (n) => (n && n % 3600 === 0 && n <= 172800 ? `${n / 3600} h` : n && n >= 60 ? `${Math.round(n / 60)} min` : "");
    const rf = App.meta.refresh || {};
    const sched = [["new leak-site posts", rf.posts?.every_s], ["news, blog and social feeds", rf.news?.every_s], ["the full pipeline", rf.full?.every_s]].filter(([, n]) => pad(n));
    const schedText = sched.length ? `Refresh scheduler: ${sched.map(([k, n]) => `${k} every ${pad(n)}`).join(", ")}` : "Refresh scheduler: not reporting";
    const dbName = App.meta.db === "sqlite" ? "SQLite" : App.meta.db || "database";
    const lic = [...new Set(src.sources.map((x) => x.license).filter(Boolean))];
    const kinds = new Set(src.sources.map((x) => x.layer)).size;
    const topColl = Object.entries(stix.by_collection || {}).sort((x, y) => y[1] - x[1]).slice(0, 4).map(([k, v]) => `${k} (${I(v)})`).join(", ");
    const top = (o, n) => Object.entries(o || {}).sort((x, y) => y[1] - x[1]).slice(0, n).map(([k, v]) => `${I(v)} ${k}`).join(", ");
    const crawlers = (App.meta.health?.crawlers || []).map((c) => `${c.crawler} (${c.live ? "live" : "archive"}, latest post ${c.last ? fmt.date(c.last) : "none"})`);
    const tal = run.load?.stats?.["talos-iocs"] || {}, u42 = run.load?.stats?.["unit42-iocs"] || {};
    const backend = gs.backend !== "sql" ? "Neo4j" : "SQL tables";
    const plates = [
      { name: "Security, access and licences", head: `Same-origin only, ${isPublic ? "read-only" : "read-only apart from your Watchlist"}; ${I(lic.length)} licences across ${I(src.sources.length)} datasets`, bullets: [
        { t: "Scripts and styles only from the dashboard itself", d: "Every page carries a Content-Security-Policy that allows scripts, styles, fonts, images and connections only from the dashboard's own address. There is no inline code, no frames, no plug-ins, and forms can only post back to the dashboard." },
        isPublic ? { t: "Read-only", d: "This published copy answers only GET and HEAD requests, over the REST API and TAXII 2.1. Nothing can be added or changed: the database is opened read-only, and there is no watchlist and no sign-in. Dark-web addresses and the descriptions written by gangs are left out, and web articles are cut to a short excerpt." }
        : { t: "Read-only apart from the Watchlist", d: "The REST API and the TAXII 2.1 server answer GET requests, with one exception: adding or removing your own Watchlist terms. Nothing on this site writes to the sources; the only other writes are the refresh scheduler appending new posts and articles to the local database." },
        { t: "Accessible by design", d: "The target is WCAG 2.2 level AA (docs/accessibility.md): every colour pair is contrast-checked, controls work from the keyboard, and the browser tests run the axe checker on every page at desktop and phone width. Reduced motion and the Effects switch turn the animation off." },
        { t: "Licences and safe handling", d: [`${I(lic.length)} distinct licences cover the ${I(src.sources.length)} datasets (${lic.slice(0, 6).join(", ")}${lic.length > 6 ? ", and more" : ""}); each source's licence is in the Sources table below and on the Crime statistics page.`,
          "The dashboard never visits leak sites or downloads leaked files; it uses aggregator metadata only. Everything in the STIX layer is public data marked TLP:CLEAR."] } ] },
      { name: "Dashboard and API", head: [App.meta.claims != null ? `${I(App.meta.claims)} claims` : "", App.meta.news?.stories != null ? `${I(App.meta.news.stories)} news stories` : ""].filter(Boolean).join(", ") || "Overview, timeline, graph, actor profiles", bullets: [
        { t: `${isPublic ? "Seven" : "Eight"} pages over one dataset`, d: [`Overview, News and clusters, ${isPublic ? "" : "Watchlist, "}Timeline, Graph, Actors, Crime statistics and Sources and pipeline.`, "Counts are floors and every listing is a claim, not a confirmed breach; the pages say so where it matters."] },
        isPublic ? { t: "A REST API", d: "Every chart reads the same JSON endpoints under /api, so anything the dashboard shows can be fetched by a script. The interactive documentation is left out of this published copy." }
        : { t: "A REST API at /docs", d: "Every chart reads the same JSON endpoints under /api, documented interactively at /docs (OpenAPI), so anything the dashboard shows can be fetched by a script." },
        { t: "TAXII 2.1 at /taxii2/", d: `${I(nColl)} collections (one per source, plus reference, resolved and derived) that OpenCTI, MISP and other tools can read with paging, added_after and type filters.` },
        isPublic ? { t: "A published copy", d: `${published}. Its data does not change until a new copy is published.` }
        : { t: "New data never re-renders behind your back", d: "While the background refresh runs, the header shows how recently the data was updated; when new data arrives a notice offers to show it. New Watchlist matches appear as a count in the menu and, if you allow it, as a browser notification." } ] },
      { name: "Knowledge graph", head: `${I(gr.nodes)} nodes and ${I(gr.edges)} edges in ${backend}`, bullets: [
        { t: `${I(ra.actors)} actors from ${I(ra.links)} merge decisions`, d: [`Every merge is a recorded decision with a rule, a confidence and its evidence. Guards refuse merges that would join two leak sites from one crawler or two ATT&CK groups: ${I(er.blocked.length)} refused merges wait for a person to review.`, `${I(er.unresolved_names.length)} names in news matched no actor and are listed in the Entity resolution panel below.`] },
        { t: `${I(rv.victim_rows)} posts merged into ${I(rv.claims)} claims`, d: `${I(rv.cross_source_merges)} claims were matched across crawlers, ${I(rv.domain_label_merges)} of them only because one posted a domain and the other a company name. ${I(rv.orgs_claimed_by_2plus_actors)} organisations were claimed by more than one group.` },
        { t: "News grouped into stories", d: `${I(App.meta.news?.documents)} news, research, social and digest documents are grouped into ${I(App.meta.news?.stories)} stories (threat clusters), so that one incident reported by many outlets is one story.` },
        { t: "How big the graph is", d: [`Nodes: ${top(gr.by_kind, 6)}.`, `Edges: ${top(gr.by_type, 5)}.`, `Served by ${gs.backend !== "sql" ? "Neo4j" : gs.neo4j?.configured ? `SQL tables, because Neo4j isn't reachable (${gs.neo4j.error || "starting"})` : isPublic ? "SQL tables" : "SQL tables (set NEO4J_URI to use Neo4j)"}.`] } ] },
      { name: "STIX 2.1 standardizer", head: `${I(stix.objects)} STIX objects in ${I(nColl)} TAXII collections`, bullets: [
        { t: "Objects and collections", d: [`${I(stix.objects)} objects; the largest collections are ${topColl}.`, `The last run added ${I(stix.new)}, changed ${I(stix.changed)}, left ${I(stix.unchanged)} unchanged and removed ${I(stix.removed)}.`] },
        { t: "Facts read out of prose", d: `Actors, CVEs, wallets (checksummed), IoCs, money, data volume and countries are extracted from text. Found in all text: ${Object.entries(q.extraction?.extractions || {}).map(([k, v]) => `${I(v)} ${k}`).join(", ") || "nothing yet"}.` },
        { t: "STIX 2.0 upgraded to 2.1", d: `Talos (${I(tal.reports)} reports, ${I(tal.indicators)} indicators) and Unit 42 (${I(u42.reports)} reports, ${I(u42.indicators)} indicators) publish STIX 2.0; they are upgraded to 2.1 on the way in.` },
        { t: "New object types for wallets and payments", d: "Wallets and payments are new STIX cyber-observable types, defined with extension definitions (docs/stix-extensions). Every object is marked TLP:CLEAR." } ] },
      { name: "Sources", head: `${I(sum(by("leak-site"), "posts"))} posts from ${I(by("leak-site").length)} crawlers; ${I(src.sources.length)} datasets of ${I(kinds)} kinds`, bullets: [
        { t: `Leak-site feeds: ${I(sum(by("leak-site"), "posts"))} posts from ${I(by("leak-site").length)} crawlers`, d: crawlers.length ? [`Crawlers: ${crawlers.join("; ")}.`, isPublic ? "A live crawler keeps recording new posts; an archive is a finished dataset." : "A live crawler is pulled by the refresh; an archive is a finished dataset."] : "Posts listed on ransomware groups' leak sites, as collected by aggregators." },
        { t: `Text: ${I(sum(by("text"), "documents"))} documents`, d: `${App.textSources()}; ${I(feeds.feeds.filter((f) => f.enabled).length)} web feeds are enabled and ${isPublic ? "were read when this copy was built" : "read every 30 minutes with conditional requests"}. Only items about cybercrime are kept.` },
        { t: "Malware analysis and blockchain", d: [`Malware analysis: ${I(sum(by("ioc"), "reports"))} reports, ${I(sum(by("ioc"), "indicators"))} IoCs.`, `Blockchain: ${I(sum([...by("ledger"), ...by("knowledge")], "wallets"))} wallets, ${I(sum(by("ledger"), "payments"))} payments.`] },
        { t: "Actor knowledge and crime statistics", d: [`Actor knowledge: ${I(sum(by("knowledge"), "actor_records"))} records (ATT&CK, MISP, matrices, KEV).`, `Crime statistics: ${I(by("statistics").length)} official and community datasets, ${I(by("statistics").reduce((x, y) => x + Object.values(y.records).reduce((u, w) => u + w, 0), 0))} records.`] } ] },
      { name: "Infrastructure", head: `FastAPI + ${dbName}`, bullets: [
        { t: `FastAPI server and a ${dbName} database`, d: "One FastAPI process serves the API, TAXII and this page. " + (isPublic ? "The database is a single file, opened read-only." : "The database is a single file, switched to write-ahead logging so readers are never blocked by the refresh.") },
        ...(isPublic ? [
        { t: published, d: "Nothing is fetched or refreshed here. A new copy is built from the maintainer's database, signed, and deployed in place of this one." } ] : [
        { t: schedText, d: [`${schedText}.`, "Only one refresh runs per database: a second one sees the first and exits.", rf.news?.last ? `The last news read finished ${fmt.ago(rf.news.last)} (${rf.news.status || "ok"}).` : "The scheduler has not reported a news read yet."].filter(Boolean) },
        { t: "start.bat and autostart.bat", d: "start.bat installs packages once, serves the dashboard on port 8000 (or the next free port) and runs the refresh in the background. autostart.bat starts both hidden every time you sign in to Windows." },
        { t: "The database comes with a SHA-256 check", d: "The database is not in git. It is published as a release file named in db/DATABASE.json with its SHA-256; start.bat downloads it, checks both hashes and only then uses it. Without it, the database is built from the datasets in data/raw/." } ]) ] },
    ];
    const illustration = App.exploded ? App.exploded.build({ plates }) : null;
    // v21: the index goes right under the heading (the illustration is ~4,000 px tall, so the tables used to start far below it)
    const indexSlot = h("nav", { class: "page-index", "aria-label": "On this page" });
    main.appendChild(indexSlot);
    if (illustration) { illustration.id = "src-illustration"; main.appendChild(illustration); }

    // a second live crawler is what makes cross-checking possible; say how to switch it on when it is off
    const rwl = App.meta.refresh?.posts?.result?.ransomwarelive;
    let rwlNote = null;
    if (rwl && rwl.skipped) {
      rwlNote = (h("div", { class: "callout", role: "note" }, h("span", {},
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
      var ph = Charts.panel(grid, { title: "Source health", span: 12,
        note: isPublic ? `Each crawler as it stood when this copy was built: quiet means nothing new for more than ${fmt.plural(hl.quiet_days, "day")} at that time. An archive is a finished dataset: it ends where its data ends.`
          : `A live crawler is pulled by the refresh and should bring something new every day; one with nothing new for more than ${fmt.plural(hl.quiet_days, "day")} has broken, been blocked, or the refresh isn't running. An archive is a finished dataset: it ends where its data ends.` });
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
      note: `${isPublic ? "The news, research, social and LinkedIn feeds, with their last read before this copy was built." : "The news, research, social and LinkedIn feeds the refresh reads every 30 minutes with conditional requests."} Only items about cybercrime are kept, and LinkedIn pages are found through search-engine RSS, never fetched from linkedin.com.` });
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
      ...(isPublic ? [] : [{ key: "error", label: "Problem", render: (f) => f.error ? h("span", { class: "evidence", text: f.error.slice(0, 180) }) : "" }])] });

    if (st?.params?.show === "feeds") pf.el.scrollIntoView({ block: "start" });

    // pipeline runs
    const pp = Charts.panel(grid, { title: "Last pipeline run", span: 6, note: isPublic ? "Each stage of the last full run before this copy was built: its status, when it finished and how long it took."
      : "Each stage of the most recent full run: its status, when it finished, how long it took and any error. New posts are read every few minutes and the full pipeline runs on a schedule." });
    Charts.renderTable(pp.body, { sortable: false, rows: runs, columns: [
      { key: "stage", label: "Stage" }, { key: "status", label: "Status", render: (r) => h("span", { class: `status-${r.status}`, text: r.status, "aria-label": r.status === "ok" ? "ok" : r.status }) },
      { key: "finished", label: "Finished" }, { key: "stats", label: "Took", align: "r", render: (r) => r.stats?.seconds != null ? `${r.stats.seconds}s` : "" },
      ...(isPublic ? [] : [{ key: "error", label: "Error", render: (r) => r.error ? h("span", { class: "delta-up", text: r.error.slice(0, 160) }) : "" }])] });

    // sources table
    const ps = Charts.panel(grid, { title: "Sources", note: "Each source's license, when it was last retrieved, what was loaded, and the TAXII collection that serves it as STIX 2.1." });
    Charts.renderTable(ps.body, { sortable: false, rows: src.sources, columns: [
      { key: "title", label: "Source", render: (s) => s.homepage ? App.extLink(s.homepage, s.title || s.name) : (s.title || s.name) },
      { key: "layer", label: "Kind", render: (s) => ({ statistics: "Crime statistics", "leak-site": "Leak-site feed", text: "News and text", ioc: "Malware IoCs", ledger: "Payments ledger", knowledge: "Knowledge base" })[s.layer] || s.layer }, { key: "license", label: "License" },
      { key: "retrieved", label: "Retrieved", render: (s) => s.retrieved ? fmt.date(s.retrieved) : (s.kind === "api" ? "live" : "—") },
      { key: "records", label: "Loaded", render: (s) => Object.entries(s.records).map(([k, v]) => `${fmt.int(v)} ${k.replace("_", " ")}`).join(", ") || "—" },
      { key: "collections", label: "TAXII collection", render: (s) => h("span", {}, ...s.collections.map((c) =>
        h("a", { href: `/taxii2/cti/collections/${c.id}/objects/?limit=20`, target: "_blank", rel: "noopener", text: `${c.name} (${fmt.int(c.objects)})`, style: { display: "block" } }))) }] });
    // v21: the commands live here, not on the pages that need the data
    const cmds = (crimeSum && crimeSum.maintainer_commands) || [];
    // a published copy has no commands to run; the "Why?" links of the Crime statistics pages still need an answer here
    const maint = isPublic ? h("p", { class: "note", id: "src-maintainers", text: "Some datasets are not in this published copy: their terms do not allow republishing them." })
      : h("details", { class: "maintainers", id: "src-maintainers" }, h("summary", { text: "For maintainers" }),
      h("p", { class: "note", text: "Command lines for whoever runs this dashboard. Visitors do not need them." }),
      h("ul", { class: "plain" },
        ...cmds.map((c) => h("li", {}, `${c.what}: `, h("span", { class: "mono", text: c.command }))),
        h("li", {}, "Run the whole pipeline once: ", h("span", { class: "mono", text: "update.bat" })),
        h("li", {}, "Keep it refreshing in the background: ", h("span", { class: "mono", text: "refresh.bat" }), ", or read the news feeds once: ", h("span", { class: "mono", text: "python -m app.news refresh" })),
        h("li", {}, `The feed list is the file backend/app/data/${feeds.file || "news_feeds.json"}: edit it to add or drop a feed.`)),
      rwlNote);
    main.appendChild(maint);
    // the index: one link per part of the page (a click scrolls to its heading and moves the focus there)
    const parts = [["src-health", "Source health", typeof ph !== "undefined" ? ph : null], ["src-coverage", "Crawler completeness", pc], ["src-resolution", "Entity resolution", pr],
      ["src-sources", "Sources list", ps], ["src-illustration", "Pipeline illustration", illustration], ["src-maintainers", "For maintainers", isPublic ? null : maint]];
    const jump = (id) => { const el = document.getElementById(id); if (!el) return; const hd = el.querySelector("h2, summary") || el; hd.setAttribute("tabindex", "-1");
      el.scrollIntoView({ block: "start", behavior: App.motion.behavior ? App.motion.behavior() : "auto" }); if (el.tagName === "DETAILS") el.open = true; hd.focus({ preventScroll: true }); };
    indexSlot.append(h("span", { class: "page-index-label", text: "On this page: " }), h("ul", { class: "plain page-index-list" },
      ...parts.filter((x) => x[2]).map(([id, text, p]) => { (p.el || p).id = id; return h("li", {}, h("a", { href: App.href("sources", "", { show: id }), text, onclick: (e) => { e.preventDefault(); jump(id); } })); })));
    if (st?.params?.show && st.params.show !== "feeds" && document.getElementById(st.params.show)) requestAnimationFrame(() => jump(st.params.show));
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
