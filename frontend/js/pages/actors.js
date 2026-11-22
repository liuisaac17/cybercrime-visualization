// Actors: a directory, and a profile per actor that maps everything known about it, with the
// evidence for how its names were resolved into one actor.
const TACTICS = ["reconnaissance", "resource-development", "initial-access", "execution", "persistence", "privilege-escalation",
  "defense-evasion", "credential-access", "discovery", "lateral-movement", "collection", "command-and-control", "exfiltration", "impact"];

App.pages.actors = {
  async render(main, st) {
    return st.rest ? this.profile(main, st, st.rest) : this.directory(main, st);
  },

  async directory(main, st) {
    const { h, fmt, api, win, href } = App;
    const kind = st.params.kind || "";
    const res = await api("/actors", { ...win(), kind: kind || null });
    main.replaceChildren();
    App.head(main, "Actors", `${fmt.int(res.rows.filter((r) => r.claims).length)} groups posted claims in the window`,
      `Each row is one actor after entity resolution: leak-site names from different crawlers, MITRE ATT&CK groups and software, MISP families, the Ransomware Tool/Vulnerability Matrices and names used in news are merged when the evidence says they are the same. ${fmt.int(res.total)} actors in all.`);
    const bar = h("div", { class: "tablebar" });
    const q = h("input", { type: "search", placeholder: "Filter by name or alias", "aria-label": "Filter actors by name or alias", maxlength: 80 });
    const sel = h("select", { "aria-label": "Kind of actor" },
      h("option", { value: "", text: "Ransomware and threat groups" }), h("option", { value: "ransomware", text: "Ransomware operations" }),
      h("option", { value: "threat-group", text: "Threat groups (ATT&CK)" }));
    sel.value = kind;
    sel.addEventListener("change", () => App.go("actors", "", { kind: sel.value || null }));
    bar.append(q, sel);
    const box = h("div", { class: "scroll", style: { maxHeight: "none" } });
    const panel = h("section", { class: "panel" }, bar, box);
    main.appendChild(panel);
    const draw = () => {
      const f = q.value.trim().toLowerCase();
      const rows = res.rows.filter((r) => !f || r.name.toLowerCase().includes(f));
      box.replaceChildren();
      Charts.renderTable(box, { rows, onRow: (r) => App.go("actors", r.id), initialSort: { key: "claims", dir: -1 }, columns: [
        { key: "name", label: "Actor", render: (r) => h("span", {}, App.kindChip(r.kind === "threat-group" ? "group" : "actor", ""), " ", h("a", { href: href("actors", r.id), text: r.name })) },
        { key: "claims", label: "Claims in window", align: "r", fmt: fmt.int },
        { key: "claims_all", label: "All time", align: "r", fmt: fmt.int },
        { key: "first", label: "First claim", fmt: fmt.date, cls: "nowrap" }, { key: "last", label: "Latest", fmt: fmt.date, cls: "nowrap" },
        { key: "ttps", label: "Tools, TTPs, CVEs", align: "r", fmt: fmt.int },
        { key: "aliases", label: "Names", align: "r", fmt: fmt.int },
        { key: "review", label: "Check", render: (r) => r.review ? h("span", { class: "tag", title: r.review, "aria-label": `Needs review: ${r.review}`, text: "review" }) : "" }] });
    };
    let t = null;
    q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(draw, 150); });
    draw();
  },

  async profile(main, st, id) {
    const { h, fmt, api, win, href } = App;
    const a = await api(`/actors/${id}`, win());
    main.replaceChildren();
    const kindKey = a.kind === "threat-group" ? "group" : a.kind === "malware" ? "malware" : "actor";
    main.appendChild(h("p", { class: "eyebrow" }, h("a", { href: href("actors", ""), text: "← All actors" })));
    const seen = new Set([a.name.toLowerCase()]);
    const aka = a.aliases.filter((x) => !seen.has(x.toLowerCase()) && seen.add(x.toLowerCase()));
    main.appendChild(h("div", { class: "profile-head" }, h("div", {},
      App.kindChip(kindKey, { actor: "Ransomware operation", group: "Threat group", malware: "Malware" }[kindKey]),
      h("h1", { text: a.name }),
      aka.length ? h("p", { class: "aka", text: `Also called ${aka.slice(0, 18).join(", ")}${aka.length > 18 ? ", …" : ""}` }) : null,
      a.review ? h("p", { class: "note", text: `Needs a check: ${a.review}` }) : null)));
    const fact = (value, label) => h("div", {}, h("dt", { text: label }), h("dd", {}, value));
    main.appendChild(h("dl", { class: "facts" },
      fact(fmt.int(a.claims), "claims in the window"),
      fact(fmt.int(a.claims_all), a.first ? `all time, ${fmt.date(a.first)} to ${fmt.date(a.last)}` : "all time"),
      fact(fmt.int(a.techniques.length), "ATT&CK techniques"),
      fact(fmt.int(a.tools.length), "tools"),
      fact(fmt.int(a.cves.length), "exploited CVEs"),
      fact(h("span", {}, h("a", { href: href("timeline", "", { actor: a.id }), text: "Timeline" }), " · ", h("a", { href: href("graph", "", { node: a.id }), text: "Graph" })), "see also")));

    if (a.first && a.claims < a.claims_all * 0.5 && (a.first < App.state.start || a.last > App.state.end)) {
      main.appendChild(h("p", { class: "callout" }, `${a.claims ? "Most" : "All"} of ${a.name}'s ${fmt.int(a.claims_all)} claims fall outside the window. `,
        h("button", { class: "btn secondary", type: "button", text: `Show ${fmt.date(a.first)} to ${fmt.date(a.last)}`, onclick: () => App.setWindow(a.first, a.last) })));
    }
    const grid = h("div", { class: "grid" });
    main.appendChild(grid);
    if (a.series) {
      const p = Charts.panel(grid, { title: "Claims over time", note: "In the window.",
        table: () => ({ columns: [{ key: "t", label: "Period" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }], rows: a.series.buckets }) });
      Charts.timeBars(p.body, a.series.buckets, { granularity: a.series.granularity, events: a.series.events, end: App.state.end, color: "var(--k-actor)", height: 180 });
    }
    const pc = Charts.panel(grid, { title: "Victim countries", span: 6, note: "Where country is known (ThreatCluster, 2024 on).",
      table: () => ({ columns: [{ key: "name", label: "Country" }, { key: "claims", label: "Claims", align: "r", fmt: fmt.int }], rows: a.countries }) });
    Charts.hbars(pc.body, a.countries.map((r) => ({ ...r, value: r.claims })), { kind: "victim" });
    const ps = Charts.panel(grid, { title: "Victim sectors", span: 6,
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
        h("ul", {}, byT.get(tac).map((t) => h("li", {}, t.url ? h("a", { href: t.url, target: "_blank", rel: "noopener", text: t.value }) : t.value, " ",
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
        h("ul", {}, ts.map((t) => h("li", { title: t.sources.join(", ") }, t.name)))))));
    }
    const pv = Charts.panel(grid, { title: "Vulnerabilities exploited", span: 6,
      note: "From the Ransomware Vulnerability Matrix, with CISA KEV status." });
    if (a.cves.length) Charts.renderTable(pv.body, { rows: a.cves, initialSort: { key: "cve", dir: -1 }, columns: [
      { key: "cve", label: "CVE", cls: "nowrap", render: (c) => h("a", { href: href("graph", "", { node: `cve:${c.cve}` }), text: c.cve }) },
      { key: "vendor", label: "Vendor" }, { key: "product", label: "Product" },
      { key: "kev_added", label: "In KEV since", fmt: fmt.date, cls: "nowrap" },
      { key: "kev_ransomware", label: "CISA ransomware flag", render: (c) => c.kev_ransomware ? h("span", { class: `tag ${c.kev_ransomware === "Known" ? "kev" : ""}`, text: c.kev_ransomware }) : "—" }] });
    else pv.body.appendChild(h("p", { class: "empty", text: "None recorded." }));

    const pi = Charts.panel(grid, { title: "Indicators of compromise", span: 6,
      note: a.indicators.total ? `${fmt.int(a.indicators.total)} from malware-analysis reports: ${Object.entries(a.indicators.by_type).map(([k, v]) => `${fmt.int(v)} ${k}`).join(", ")}.`
        : "None linked yet. With a free abuse.ch key, update.bat adds ThreatFox IoCs." });
    if (a.indicators.sample.length) Charts.renderTable(pi.body, { rows: a.indicators.sample, sortable: false, columns: [
      { key: "type", label: "Type" }, { key: "value", label: "Value", render: (r) => h("span", { class: "mono", text: r.value }) },
      { key: "context", label: "Report says" }, { key: "first_seen", label: "Seen", fmt: fmt.date }] });

    const pr = Charts.panel(grid, { title: "Reports that name it", span: 7, note: "News documents and malware IoC reports in the window that name it. Open one to see what was extracted from its text." });
    if (a.reports.length) {
      const ul = h("ul", { style: { margin: 0, paddingLeft: "18px" } });
      for (const r of a.reports) ul.appendChild(h("li", { style: { marginBottom: "4px" } }, h("span", { class: "muted", text: `${fmt.date(r.date)}  ` }),
        r.url ? h("a", { href: r.url, target: "_blank", rel: "noopener", text: r.title }) : r.title, " ",
        h("button", { class: "toggle", type: "button", text: "Extraction", "aria-label": `Show what was extracted from: ${r.title}`, onclick: () => showDoc(r.id) })));
      pr.body.appendChild(h("div", { class: "scroll" }, ul));
    } else pr.body.appendChild(h("p", { class: "empty", text: "None in this window." }));

    const pn = Charts.panel(grid, { title: "In the news", span: 5,
      note: "Story clusters that name this actor in the window: every article, post and digest about one event counts once." });
    const nres = await App.api("/news/stories", { ...App.win(), actor: a.id, limit: 8 }).catch(() => null);
    if (nres && nres.rows.length) {
      pn.body.appendChild(h("ol", { class: "news-mini" }, nres.rows.map((s) => h("li", {}, h("a", { href: href("news", s.id), text: s.title }),
        h("p", { class: "story-meta" }, h("time", { datetime: s.first_seen, text: fmt.date(s.first_seen) }), " · ", fmt.plural(s.outlets, "outlet"), " · ", fmt.plural(s.docs, "document"))))));
      if (nres.total > nres.rows.length) pn.body.appendChild(h("p", {}, h("a", { href: href("news", "", { actor: a.id }), text: `All ${fmt.int(nres.total)} stories` })));
    } else pn.body.appendChild(h("p", { class: "empty", text: "No news stories name it in this window." }));

    const pw = Charts.panel(grid, { title: "Wallets and payments", span: 5 });
    if (a.wallets.length) Charts.renderTable(pw.body, { rows: a.wallets, columns: [
      { key: "address", label: "Address", render: (w) => h("a", { class: "mono", href: href("graph", "", { node: `wallet:${w.chain}:${w.address}` }), text: w.address }) },
      { key: "payments", label: "Payments", align: "r", fmt: fmt.int }, { key: "received", label: "BTC", align: "r" },
      { key: "received_usd", label: "USD", align: "r", fmt: fmt.usd }] });
    else pw.body.appendChild(h("p", { class: "empty", text: "No wallets attributed yet. update.bat pulls Ransomwhere and RansomLook wallets and reads their payments from the Bitcoin ledger." }));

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
      h("b", { text: m.name }), h("span", { class: "muted", text: ` ${m.kind} in ` }), m.url ? h("a", { href: m.url, target: "_blank", rel: "noopener", text: m.source_title || m.source }) : (m.source_title || m.source)))));
    if (a.resolution.length) Charts.renderTable(pp.body, { rows: a.resolution, sortable: false, columns: [
      { key: "a", label: "Record" }, { key: "b", label: "Merged with" }, { key: "method", label: "Rule" },
      { key: "confidence", label: "Conf.", align: "r" }, { key: "evidence", label: "Evidence", cls: "evidence" }] });

    const pcl = Charts.panel(grid, { title: "Latest claims", note: "In the window, newest first." });
    Charts.renderTable(pcl.body, { rows: a.recent, sortable: false, columns: [
      { key: "date", label: "Seen", fmt: fmt.date, cls: "nowrap" }, { key: "victim", label: "Victim" }, { key: "country", label: "Country" },
      { key: "sector", label: "Sector" }, { key: "sources", label: "Seen by", render: (r) => r.sources.join(", ") }] });
  },
};

// A report's text with the extracted entities underlined, so the evidence is visible.
async function showDoc(ref) {
  const { h, fmt } = App;
  const d = await fetch(`/api/documents/by-ref?ref=${encodeURIComponent(ref)}`).then((r) => (r.ok ? r.json() : null));
  const body = App.$("#dlg-body");
  body.replaceChildren();
  if (!d) { body.appendChild(h("p", { text: "This report has no stored text.", id: "dlg-title" })); App.$("#dlg").showModal(); return; }
  body.append(h("h2", { text: d.title, id: "dlg-title" }), h("p", { class: "note", text: `${fmt.date(d.published)}. Underlined: what the extractor found. Dotted: found but rejected (failed checksum or a known example value).` }));
  const p = h("div", { class: "doc-text" });
  let at = 0;
  for (const e of d.extractions.filter((e, i, arr) => !arr.slice(0, i).some((x) => x.start < e.end && e.start < x.end))) {
    if (e.start < at) continue;
    p.append(d.text.slice(at, e.start), h("mark", { class: `${e.kind}${e.valid ? "" : " invalid"}`, title: `${e.kind}: ${e.norm}${e.note ? " (" + e.note + ")" : ""}`, text: d.text.slice(e.start, e.end) }));
    at = e.end;
  }
  p.append(d.text.slice(at));
  body.appendChild(p);
  const kinds = {};
  for (const e of d.extractions) (kinds[e.kind] = kinds[e.kind] || new Set()).add(e.norm);
  body.appendChild(h("dl", { class: "side", style: { border: 0, padding: 0 } }, Object.entries(kinds).flatMap(([k, v]) => [h("dt", { text: k }), h("dd", { text: [...v].join(", ") })])));
  if (d.source_tags) body.appendChild(h("p", { class: "note", text: `The source's own tags: ${Object.entries(d.source_tags).filter(([, v]) => v && v.length).map(([k, v]) => `${k}: ${[].concat(v).slice(0, 8).join(", ")}`).join("; ")}` }));
  if (d.url) body.appendChild(h("p", {}, h("a", { href: d.url, target: "_blank", rel: "noopener", text: "Original" })));
  App.$("#dlg").showModal();
}
