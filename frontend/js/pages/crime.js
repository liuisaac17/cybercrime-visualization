// Crime statistics: what official and community datasets show about the crime that leak sites don't cover.
// Nine tabs (#/crime/<tab>), each backed by one /api/crime/<tab> call plus /api/crime/summary (the source cards the
// panels cite). Every panel says what it shows in one sentence computed from its data, names its source, carries the
// caveat that could mislead, has a table twin (the Table button) and an honest empty state. Charts show whole history;
// panels marked "in your window" use the time window.
App.pages.crime = (() => {
  const { h, fmt } = App;
  // v21: visitors never see maintainer commands. "Not loaded yet" (dataset known, no rows) and "Not included in this build" (opt-in
  // dataset whose terms forbid republishing) say why, and "Why?" opens Sources & pipeline, where the commands sit under "For maintainers".
  const NOT_LOADED = "Not loaded yet.";
  const NOT_INCLUDED = "Not included in this build.";
  const whyLink = () => h("a", { href: App.href("sources"), text: "Why?" });
  const TABS = [
    ["coverage", "Coverage", "Beyond leak sites: what the official records cover",
      "Leak sites only show ransomware and extortion claims. These official and community datasets cover the rest."],
    ["complaints", "Complaints & fraud", "Complaints and fraud reports",
      "What victims told the FBI's Internet Crime Complaint Center and the Canadian Anti-Fraud Centre. Complaints are reports, not crimes."],
    ["breaches", "Breaches", "Data breaches on the official record",
      "Health-data breaches reported to HHS, Washington State and California attorney-general notices, accounts in breaches found by Have I Been Pwned, and SEC cyber-incident filings."],
    ["phishing", "Phishing & identity", "Phishing, identity theft and harassment",
      "Phishing volume and brands in Japan, and what victims reported about phishing, identity theft and cyberstalking."],
    ["attacks", "Attacks & state activity", "Attacks, DDoS and state-linked operations",
      "Politically relevant incidents (EuRepoC) and publicly reported incidents coded by the VERIS Community Database."],
    ["crypto", "Crypto & sanctions", "Crypto theft, ransom payments and sanctions",
      "Hacks of crypto protocols, payments into ransomware wallets, and US Treasury cyber designations."],
    ["exploited", "Exploited vulnerabilities", "Exploited vulnerabilities and government advisories",
      "Vulnerabilities CISA says attackers are using, each with FIRST's exploit-probability score, and the #StopRansomware advisories."],
    ["matches", "Official records vs leak sites", "Official records that may match leak-site claims",
      "Where an official breach record and a leak-site claim name the same organisation within a year of each other."],
    ["sources", "Sources", "Where each dataset comes from", "Publisher, licence, what each dataset is and is not, and how much of it is loaded."],
  ];
  const SHORT = { "fbi-ic3": "FBI IC3", "cafc-fraud": "Canada CAFC", "hhs-ocr-breaches": "HHS OCR", "wa-ag-breaches": "Washington AG", "ca-ag-breaches": "California AG", "first-epss": "FIRST EPSS", "cisa-stopransomware": "CISA advisories",
    "sec-8k-105": "SEC 8-K", "hibp-breaches": "HIBP", "jpcert-phishurl": "JPCERT/CC", vcdb: "VCDB", eurepoc: "EuRepoC",
    "defillama-hacks": "DeFiLlama", "ofac-sdn-cyber": "OFAC", "leak-sites": "Leak sites", news: "News", "cisa-kev": "CISA KEV", ransomwhere: "Ransomwhere" };
  // categorical series colours (the dashboard's validated set first); "Other" is always grey
  const PAL = ["--s-news", "--s-research", "--s-social", "--s-linkedin", "--s-digest", "--k-cve", "--k-tool", "--k-victim"].map((v) => `var(${v})`);
  const OTHER = "var(--k-report)";
  const STATES = { AL: "Alabama", AK: "Alaska", AZ: "Arizona", AR: "Arkansas", CA: "California", CO: "Colorado", CT: "Connecticut", DE: "Delaware",
    DC: "District of Columbia", FL: "Florida", GA: "Georgia", HI: "Hawaii", ID: "Idaho", IL: "Illinois", IN: "Indiana", IA: "Iowa", KS: "Kansas",
    KY: "Kentucky", LA: "Louisiana", ME: "Maine", MD: "Maryland", MA: "Massachusetts", MI: "Michigan", MN: "Minnesota", MS: "Mississippi",
    MO: "Missouri", MT: "Montana", NE: "Nebraska", NV: "Nevada", NH: "New Hampshire", NJ: "New Jersey", NM: "New Mexico", NY: "New York",
    NC: "North Carolina", ND: "North Dakota", OH: "Ohio", OK: "Oklahoma", OR: "Oregon", PA: "Pennsylvania", RI: "Rhode Island", SC: "South Carolina",
    SD: "South Dakota", TN: "Tennessee", TX: "Texas", UT: "Utah", VT: "Vermont", VA: "Virginia", WA: "Washington", WV: "West Virginia",
    WI: "Wisconsin", WY: "Wyoming", PR: "Puerto Rico", GU: "Guam", VI: "US Virgin Islands" };

  // ---------- formatting
  const money = (n, cur = "$") => (n == null ? "—" : n >= 1e9 ? `${cur}${(n / 1e9).toFixed(1)} billion` : n >= 1e6 ? `${cur}${(n / 1e6).toFixed(1)} million`
    : `${cur}${fmt.int(n)}`);
  const people = (n) => (n == null ? "—" : n >= 1e9 ? `${(n / 1e9).toFixed(2)} billion` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} million` : fmt.int(n));
  const compact = (n) => d3.format("~s")(n).replace("G", "B");
  const looseDate = (s) => (!s ? "—" : s.length === 4 ? s : s.length === 7 ? fmt.month(s) : fmt.date(s));
  const label = (s) => String(s).replace(/-/g, " ");
  // v19: exploit probability (FIRST EPSS). A score is a percentage with one decimal; the percentile reads "top N%" (N rounded up, at least 1).
  const epssPct = (v) => (v == null ? null : v > 0 && v < 0.0005 ? "<0.1%" : `${(v * 100).toFixed(1)}%`);
  const epssTop = (p) => (p == null ? null : `top ${Math.max(1, Math.ceil((1 - p) * 100 - 1e-9))}%`);
  const withEpss = (rows) => rows.map((r) => ({ ...r, epss_s: r.epss == null ? -1 : r.epss }));
  const epssCol = { key: "epss_s", label: "Exploit probability (EPSS)", align: "r", cls: "nowrap",
    render: (r) => (r.epss == null ? h("span", { class: "muted", text: "not scored" })
      : h("span", {}, epssPct(r.epss), epssTop(r.epss_percentile) ? h("small", { class: "muted", text: ` ${epssTop(r.epss_percentile)}` }) : null)) };
  const epssSource = (m) => h("p", { class: "source" }, "Exploit probabilities: ", App.extLink("https://www.first.org/epss", "EPSS by FIRST"),
    m ? ` (model ${m.model_version}, scored ${fmt.date(m.score_date)})` : "");
  const officialLabel = (ds) => (ds === "ca-ag-breaches" ? "California AG" : App.OFFICIAL_LABEL[ds] || ds);
  const plural = (n, a, b) => fmt.plural(n, a, b);
  const bars = (rows, key) => rows.map((r) => ({ t: String(r.year), claims: r[key] ?? 0 }));
  const seriesFor = (types) => types.map((k, i) => ({ key: k, label: k, color: k === "Other" ? OTHER : PAL[i % PAL.length] }));

  // "rose from A in 2023 to B in 2025": two points of one series, in words
  function trend(series, key, noun, { from, money: isMoney } = {}) {
    const pts = series.filter((r) => r[key] != null);
    if (pts.length < 2) return pts.length ? `${fmt.int(pts[0][key])} ${noun} in ${pts[0].year}.` : "";
    const b = pts[pts.length - 1], a = (from && pts.find((r) => r.year === from)) || pts[Math.max(0, pts.length - 3)];
    const v = (x) => (isMoney ? money(x) : fmt.int(x));
    return `${noun[0].toUpperCase()}${noun.slice(1)} ${b[key] > a[key] ? "rose" : b[key] < a[key] ? "fell" : "held at"} ${b[key] === a[key] ? v(b[key]) : `from ${v(a[key])} in ${a.year} to ${v(b[key])} in ${b.year}`}.`;
  }

  // ---------- page furniture
  function citation(cards, ids) {
    const out = [];
    for (const id of ids || []) {
      const c = cards[id];
      if (!c) continue;
      out.push(h("span", {}, c.homepage ? App.extLink(c.homepage, c.title) : c.title,
        c.license ? h("span", { class: "muted", text: ` (${c.license})` }) : null,
        c.noncommercial ? h("span", { class: "tag", text: "non-commercial use only" }) : null));
    }
    if (!out.length) return null;
    return h("p", { class: "source" }, "Source: ", ...out.flatMap((e, i) => (i ? ["; ", e] : [e])));
  }

  // One panel: its title, a one-line takeaway computed from the data, the caveat that could mislead, a table twin and
  // the source line. `grid` is the page grid; draw into p.body.
  function box(ctx, grid, o) {
    const p = Charts.panel(grid, { title: o.title, span: o.span || 12, table: o.table, open: o.open });
    p.note.textContent = o.take || "";
    p.note.classList.add("takeaway");
    if (o.caveat) p.note.after(h("p", { class: "caveat" }, h("b", { text: "Read with care: " }), o.caveat));
    p.el.querySelector(".panel-inner").append(...[citation(ctx.cards, o.sources)].filter(Boolean));
    return p;
  }

  // The system does the work (Tesler's law): when the window is empty because the dataset ends before it, one button moves the
  // window to the dataset's last 12 months, so the reader doesn't have to work out the dates.
  const lastDay = (s) => (s.length === 4 ? `${s}-12-31` : s.length === 7 ? new Date(Date.UTC(+s.slice(0, 4), +s.slice(5, 7), 0)).toISOString().slice(0, 10) : s.slice(0, 10));
  function emptyIn(p, text, card) {
    const kids = [h("p", { class: "empty" }, text, text === NOT_LOADED || text === NOT_INCLUDED ? [" ", whyLink()] : null)];
    if (card && card.loaded && card.last && lastDay(card.last) < App.state.start) {
      const to = lastDay(card.last), m = App.meta;
      let from = new Date(Date.parse(to) - 365 * 864e5).toISOString().slice(0, 10);
      if (m && from < m.first) from = m.first;
      kids.push(h("p", {}, h("button", { class: "btn small secondary", type: "button", text: `Show its last 12 months (to ${fmt.month(to)})`,
        onclick: () => App.setWindow(from, to) })));
    }
    p.body.replaceChildren(...kids);
  }
  // why a window panel is empty: the dataset is not loaded, or it ends before the window starts
  function whyEmpty(card, what = "records") {
    if (!card || !card.loaded) return NOT_LOADED;
    if (card.last && card.last < App.state.start) return `No ${what} in this window: ${card.title} runs only to ${looseDate(card.last)}. Widen the window to see its data.`;
    return `No ${what} in this window.`;
  }
  // what: the dataset's name; optIn: not shipped with the build (its terms forbid republishing)
  const notLoaded = (grid, what, optIn) => grid.appendChild(h("div", { class: "callout", role: "note" },
    h("span", {}, h("b", { text: "Note. " }), what ? `${what}: ${(optIn ? NOT_INCLUDED : NOT_LOADED).toLowerCase()} ` : `${optIn ? NOT_INCLUDED : NOT_LOADED} `, whyLink())));

  function subnav(tab) {
    return h("nav", { class: "subnav", "aria-label": "Crime statistics sections" },
      TABS.map(([id, text]) => h("a", { href: App.href("crime", id === "coverage" ? "" : id, id === "breaches" ? { flagged: App.state.params.flagged } : {}),
        "aria-current": id === tab ? "page" : "false", text })));
  }

  // the legend of a by-year chart counts every year drawn, not the window: say so ("Phishing (1,204)" becomes "Phishing (1,204, all years)")
  function allYears(body) {
    for (const li of body.querySelectorAll(".legend li")) {
      const t = [...li.childNodes].reverse().find((n) => n.nodeType === 3 && /\)\s*$/.test(n.textContent));
      if (t) t.textContent = t.textContent.replace(/\)\s*$/, ", all years)");
    }
  }
  const link = (page, rest, params, text) => h("a", { href: App.href(page, rest, params), text });
  const actorLink = (id, name) => (id ? h("a", { href: App.href("actors", id), text: name || id }) : "");
  const refLink = (url, text) => (url ? App.extLink(url, text) : text);

  // ---------- entry
  return {
    TABS,
    async render(main, st) {
      const { api, win } = App;
      const id = TABS.some((t) => t[0] === st.rest) ? st.rest : "coverage";
      const tab = TABS.find((t) => t[0] === id);
      const w = win();
      const params = id === "breaches" && st.params.flagged ? { include_flagged: "true" } : {};
      const [sum, data] = await Promise.all([api("/crime/summary", w),
        ["coverage", "sources"].includes(id) ? null : api(`/crime/${id === "matches" ? "matches" : id}`, { ...w, ...params })]);
      const cards = Object.fromEntries(sum.cards.map((c) => [c.id, c]));
      main.replaceChildren();
      App.head(main, tab[2], id === "exploited" && data && !(data.loaded && data.loaded["first-epss"]) ? "Vulnerabilities CISA says attackers are using, and the #StopRansomware advisories." : tab[3]);
      main.appendChild(subnav(id));
      const grid = h("div", { class: "grid" });
      main.appendChild(grid);
      const ctx = { cards, sum, data, w, st, grid };
      await this[id](ctx);
    },

    // ================================================================ coverage
    async coverage(ctx) {
      const { sum, grid, cards } = ctx;
      const hd = sum.headline, f = [], annual = [];
      const fact = (value, text, tab, params, into = f) => into.push(h("div", {}, h("b", {}, link("crime", tab, params || {}, value)), h("span", { text })));
      const pick = (x) => (x && x.series.length ? x.series[x.series.length - 1] : null);
      if (hd.ic3) {
        const y = hd.ic3.latest_year;
        for (const [k, noun, tab] of [["identity_theft", "identity-theft", "phishing"], ["harassment", "harassment and stalking", "phishing"],
          ["phishing", "phishing and spoofing", "phishing"]]) {
          const r = pick(hd.ic3[k]);
          if (r && r.year === y) fact(fmt.int(r.complaints), `${noun} complaints to the FBI in ${y}, ${money(r.losses_usd)} lost`, tab, null, annual);
        }
      }
      if (hd.hhs) fact(fmt.int(hd.hhs.breaches), `health-data breaches in the window, ${people(hd.hhs.individuals)} people`, "breaches");
      if (hd.hibp) fact(people(hd.hibp.accounts), `accounts in ${fmt.int(hd.hibp.breaches)} breaches dated in the window (Have I Been Pwned)`, "breaches");
      if (hd.sec) fact(fmt.int(hd.sec.filings), "SEC 8-K Item 1.05 cyber-incident filings in the window", "breaches");
      if (hd.crypto) fact(money(hd.crypto.usd), `stolen in ${fmt.int(hd.crypto.hacks)} crypto hacks in the window`, "crypto");
      if (hd.kev) fact(fmt.int(hd.kev.added), `vulnerabilities added to CISA's exploited list in the window, ${fmt.int(hd.kev.ransomware_known)} with known ransomware use`, "exploited");
      if (hd.matches) fact(fmt.int(hd.matches.matches), "possible matches between official records and leak-site claims in the window", "matches");
      // v21: two subheads, because the figures have different clocks: the time window, and the latest calendar year of an annual source
      if (f.length || annual.length) grid.appendChild(h("div", { class: "span-12 headline-groups" }, h("h2", { class: "sr-only", text: "Headline figures" }),
        f.length ? h("section", { "aria-labelledby": "hl-win" }, h("h3", { id: "hl-win", class: "hl-sub", text: "In your window" }), h("div", { class: "facts nomargin" }, f)) : null,
        annual.length ? h("section", { "aria-labelledby": "hl-year" }, h("h3", { id: "hl-year", class: "hl-sub", text: "Latest annual figures" }),
          h("p", { class: "note hl-note", text: "Calendar-year figures from the FBI: the time window does not change them." }), h("div", { class: "facts nomargin" }, annual)) : null));

      // the matrix: crime family x source
      const cov = sum.coverage, srcs = cov.sources.filter((s) => s.loaded || s.tab);
      const withData = cov.families.filter((fm) => Object.keys(cov.cells[fm.id] || {}).some((k) => k !== "leak-sites" && k !== "news"));
      const leakOnly = cov.families.filter((fm) => (cov.cells[fm.id] || {})["leak-sites"]).length;
      const p = box({ cards, sum }, grid, { title: "What covers what", sources: [],
        take: `Leak sites speak to ${plural(leakOnly, "kind of crime", "kinds of crime")}; official and community datasets add data on ${withData.length} of ${cov.families.length}.`,
        caveat: "A number is how many records the dataset holds for that kind of crime, in that dataset's own unit (breaches, notices, yearly figures, incidents); counts in different columns are not comparable and do not add up." });
      const cell = (fm, s) => {
        const n = (cov.cells[fm.id] || {})[s.id];
        if (!n) return h("td", { class: "none" }, h("span", { "aria-hidden": "true", text: "–" }), h("span", { class: "sr-only", text: `no ${s.unit}` }));
        const lv = n >= 1000 ? 3 : n >= 100 ? 2 : 1;
        const text = n >= 10000 ? d3.format(".3~s")(n) : fmt.int(n);   // 45.7k, not 45.657k: the cell is narrow
        const a = s.tab ? h("a", { href: App.href("crime", s.tab) }, text, h("span", { class: "sr-only", text: ` ${s.unit} for ${fm.label} in ${SHORT[s.id] || s.title}` }))
          : h("span", { text });
        return h("td", { class: `r lv${lv}` }, a);
      };
      const tbl = h("table", { class: "matrix" }, h("caption", { class: "sr-only", text: "Records per crime type and source" }),
        h("thead", {}, h("tr", {}, h("th", { scope: "col", text: "Crime type" }), srcs.map((s) => h("th", { scope: "col", class: "r" },
          h("span", { text: SHORT[s.id] || s.title }), h("small", { text: s.loaded ? s.unit : (cards[s.id] || {}).opt_in ? "not included" : "not loaded" }))))),
        h("tbody", {}, cov.families.map((fm) => h("tr", {}, h("th", { scope: "row", text: fm.label }), srcs.map((s) => cell(fm, s))))));
      const wrap = h("div", { class: "tablewrap" }, tbl);
      // v21: under 900 px the matrix is a stack of cards, one per crime type, each listing "source: count" (combobox.css shows one or the other)
      const cards2 = h("div", { class: "mx-cards" }, cov.families.map((fm) => {
        const have = srcs.filter((s) => (cov.cells[fm.id] || {})[s.id]);
        return h("article", { class: "mx-card" }, h("h3", { text: fm.label }),
          have.length ? h("ul", { class: "plain" }, have.map((s) => {
            const n = cov.cells[fm.id][s.id], text = n >= 10000 ? d3.format(".3~s")(n) : fmt.int(n);
            return h("li", {}, `${SHORT[s.id] || s.title}: `, s.tab ? h("a", { href: App.href("crime", s.tab), text, "aria-label": `${text} ${s.unit} for ${fm.label} in ${SHORT[s.id] || s.title}` }) : text);
          })) : h("p", { class: "muted", text: "No dataset here covers it." }));
      }));
      const more = h("p", { class: "note mx-more", hidden: true, role: "status" });
      p.body.append(h("div", { class: "mx-table" }, wrap, more), cards2, h("p", { class: "note", text: "Darker = more records. A dash means the source has none for that crime type (or is not loaded yet). Each number opens the tab that shows it." }));
      App.scrollable(wrap, "Coverage matrix");
      // on a wide screen: say so when some sources are out of sight to the right
      const measure = () => {
        if (!wrap.clientWidth) { more.hidden = true; return; }
        const edge = wrap.getBoundingClientRect().right;
        const n = [...tbl.querySelectorAll("thead th")].slice(1).filter((th) => th.getBoundingClientRect().right > edge + 2).length;
        more.hidden = !n;
        more.textContent = n ? `Scroll sideways for ${fmt.plural(n, "more source")}.` : "";
      };
      requestAnimationFrame(measure);
      if (window.ResizeObserver) { const ro = new ResizeObserver(measure); ro.observe(wrap); }
      wrap.addEventListener("scroll", measure, { passive: true });
      const missing = srcs.filter((s) => !s.loaded && s.tab && s.id !== "leak-sites");
      const optIn = missing.filter((s) => (cards[s.id] || {}).opt_in), plain = missing.filter((s) => !(cards[s.id] || {}).opt_in);
      if (plain.length) p.body.appendChild(h("p", { class: "note" }, `Not loaded yet: ${plain.map((s) => SHORT[s.id] || s.title).join(", ")}. `, whyLink()));
      if (optIn.length) p.body.appendChild(h("p", { class: "note" }, `Not included in this build: ${optIn.map((s) => SHORT[s.id] || s.title).join(", ")} (its terms do not allow republishing). `, whyLink()));

      const pn = box({ cards, sum }, grid, { title: "How to read these numbers", open: true, sources: [], collapsibleHint: true });
      pn.body.appendChild(h("ul", { class: "plain" },
        h("li", { text: "Official counts are reports and filings, not crimes. Most victims never report: every number is a floor." }),
        h("li", { text: "Each dataset has its own definitions, dates and population (a state, a country, a sector, a licence). Compare shapes over time, not totals across datasets." }),
        h("li", {}, "Possible matches between official records and leak-site claims are leads to check: ", link("crime", "matches", {}, "see them"), ".")));
    },

    // ================================================================ complaints & fraud
    // small multiples: one bar chart per crime family, years on the x axis, a mark where the crime types changed
    minis(ctx, p, fams, measure, only) {
      p.body.replaceChildren();
      const key = measure === "losses" ? "losses_usd" : "complaints";
      const fm = measure === "losses" ? (n) => money(n) : fmt.int;
      const list = fams.filter((f) => !only || only.includes(f.id));
      const wrap = h("div", { class: "minis" });
      p.body.appendChild(wrap);
      for (const f of list) {
        const fig = h("figure", { class: "mini" }, h("h3", { text: f.label }));
        wrap.appendChild(fig);
        const rows = f.series.filter((r) => r[key] != null);
        const box = h("div", { class: "chart" });
        fig.appendChild(box);
        Charts.timeBars(box, bars(rows, key), { granularity: "year", height: 150, color: measure === "losses" ? "var(--k-wallet)" : "var(--k-actor)",
          label: measure === "losses" ? "lost" : "complaints", valueFmt: fm, tickFmt: measure === "losses" ? (n) => `$${compact(n)}` : compact,
          events: f.breaks.map((b, i) => ({ date: `${b.year}-01-01`, label: i ? "" : "type change" })) });
        const last = f.series[f.series.length - 1];
        fig.appendChild(h("figcaption", { class: "note" },
          last ? `${last.year}: ${f.series.length ? fm(last[key]) : ""} (${last.types.join(", ")}).` : "",
          f.breaks.length ? ` Crime types changed in ${f.breaks.map((b) => b.year).join(", ")}: not one continuous series.` : ""));
      }
      if (!list.length) emptyIn(p, "No families to show.");
    },

    async complaints(ctx) {
      const { data: d, grid, cards, sum } = ctx;
      const c = { cards, sum };
      if (!d.loaded["fbi-ic3"]) notLoaded(grid, "FBI IC3 figures");
      else {
        const fams = d.ic3.families;
        const ident = fams.find((f) => f.id === "identity-theft");
        let measure = "complaints";
        const p = box(c, grid, { title: "IC3 complaints by family of crime", sources: ["fbi-ic3"],
          take: (ident ? trend(ident.series, "complaints", "identity-theft and SIM-swap complaints to the FBI", { from: 2023 }) + " " : "") +
            (fams.find((f) => f.id === "phishing") ? trend(fams.find((f) => f.id === "phishing").series, "complaints", "phishing complaints") : ""),
          caveat: "Complaints are what victims chose to file; under-reporting is large. IC3 renamed and split crime types between report years, so each family is drawn per year with a mark where its crime types changed, and overlapping types are never added twice. Annual figures, so the time window does not apply.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "crime_type", label: "Crime type" }, { key: "family", label: "Family" },
            { key: "complaints", label: "Complaints", align: "r", fmt: fmt.int }, { key: "losses_usd", label: "Reported losses", align: "r", fmt: fmt.usd }],
          rows: d.ic3.types, initialSort: { key: "year", dir: -1 }, caption: "IC3 complaints and losses by crime type and year" }) });
        const tog = h("div", { class: "seg", role: "group", "aria-label": "Measure" },
          ...[["complaints", "Complaints"], ["losses", "Reported losses"]].map(([k, text]) => h("button", { type: "button", text, "aria-pressed": String(k === measure),
            onclick: (e) => { measure = k; tog.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.currentTarget)));
              this.minis(ctx, hold, fams, measure); } })));
        p.note.after(tog);
        const hold = { body: h("div") };
        p.body.appendChild(hold.body);
        this.minis(ctx, hold, fams, measure);
        // latest year, crime type by crime type (each listed alone, never summed across overlaps)
        const ly = Math.max(...d.ic3.years), now = d.ic3.types.filter((t) => t.year === ly && t.complaints != null).sort((a, b) => b.complaints - a.complaints).slice(0, 14);
        const p2 = box(c, grid, { title: `Crime types reported to IC3 in ${ly}`, span: 7, sources: ["fbi-ic3"],
          take: now.length ? `${now[0].crime_type} was the most reported crime type in ${ly}: ${fmt.int(now[0].complaints)} complaints.` : "",
          caveat: "Crime types are IC3's own categories and overlap in meaning (a phishing complaint can also be identity theft); each is shown on its own.",
          table: () => ({ columns: [{ key: "crime_type", label: "Crime type" }, { key: "complaints", label: "Complaints", align: "r", fmt: fmt.int },
            { key: "losses_usd", label: "Losses", align: "r", fmt: fmt.usd }], rows: now }) });
        Charts.hbars(p2.body, now.map((t) => ({ name: t.crime_type, value: t.complaints, loss: t.losses_usd })), { kind: "victim",
          sub: (r) => h("small", { text: money(r.loss) }) });
        const lost = d.ic3.types.filter((t) => t.year === ly && t.losses_usd != null).sort((a, b) => b.losses_usd - a.losses_usd).slice(0, 12);
        const p3 = box(c, grid, { title: `Largest reported losses in ${ly}`, span: 5, sources: ["fbi-ic3"],
          take: lost.length ? `${lost[0].crime_type} caused the largest reported losses in ${ly}: ${money(lost[0].losses_usd)}.` : "",
          caveat: "Losses are what complainants reported, in US dollars, and are not adjusted for inflation.",
          table: () => ({ columns: [{ key: "crime_type", label: "Crime type" }, { key: "losses_usd", label: "Losses", align: "r", fmt: fmt.usd }], rows: lost }) });
        Charts.hbars(p3.body, lost.map((t) => ({ name: t.crime_type, value: t.losses_usd })), { kind: "actor", sub: () => null });
        p3.body.querySelectorAll(".v").forEach((el, i) => { el.textContent = money(lost[i].losses_usd); });
      }
      // Canadian Anti-Fraud Centre
      if (!d.loaded["cafc-fraud"]) { notLoaded(grid, "Canadian Anti-Fraud Centre reports"); return; }
      const cw = d.cafc.window, fam = Object.entries(d.cafc.monthly.reduce((a, m) => { for (const [k, v] of Object.entries(m.by_type)) a[k] = (a[k] || 0) + v; return a; }, {}))
        .sort((a, b) => b[1] - a[1]).slice(0, 6).map(([k]) => k);
      const famName = (k) => (k === "other" ? "Other / unclassified" : (sum.coverage.families.find((x) => x.id === k) || {}).label || k);
      const monthly = d.cafc.monthly.map((m) => {
        const bt = {};
        for (const [k, v] of Object.entries(m.by_type)) bt[fam.includes(k) ? famName(k) : "Other"] = (bt[fam.includes(k) ? famName(k) : "Other"] || 0) + v;
        return { t: m.t, by_type: bt };
      });
      const p4 = box(c, grid, { title: "Canadian fraud reports by month", sources: ["cafc-fraud"],
        take: cw && cw.reports ? `${fmt.int(cw.reports)} reports in your window (${fmt.int(cw.victims)} victims), ${money(cw.loss_cad, "CA$")} lost.`
          : `No reports in your window: this dataset runs ${looseDate(d.cafc.first)} to ${looseDate(d.cafc.last)}.`,
        caveat: "CAFC counts reports (victims and attempts, mixed), not crimes; most frauds are never reported. Amounts are Canadian dollars. The families shown are this dashboard's mapping of CAFC's categories.",
        table: () => ({ columns: [{ key: "t", label: "Month" }, ...[...new Set([...fam.map(famName), "Other"])].map((k) => ({ key: k, label: k, align: "r", fmt: fmt.int }))],
          rows: monthly.map((m) => ({ t: m.t, ...m.by_type })), initialSort: { key: "t", dir: -1 } }) });
      Charts.stackBars(p4.body, monthly, { series: seriesFor([...new Set([...fam.map(famName), "Other"])]), granularity: "month", label: "reports", by: "family of crime" });
      const half = (title, rows, sub, kind) => {
        const p = box(c, grid, { title, span: 6, sources: ["cafc-fraud"], take: rows.length ? `${rows[0].name} is the most reported (${fmt.int(rows[0].reports)} reports in your window).` : "",
          table: () => ({ columns: [{ key: "name", label: "Name" }, { key: "reports", label: "Reports", align: "r", fmt: fmt.int }, { key: "victims", label: "Victims", align: "r", fmt: fmt.int },
            { key: "loss_cad", label: "Losses (CA$)", align: "r", fmt: fmt.usd }], rows }) });
        if (rows.length) Charts.hbars(p.body, rows.slice(0, 12).map((r) => ({ name: r.name, value: r.reports, loss: r.loss_cad })), { kind, sub });
        else emptyIn(p, whyEmpty(cards["cafc-fraud"], "reports"), cards["cafc-fraud"]);
        return p;
      };
      half("Canadian reports by province (in your window)", cw ? cw.by_region : [], (r) => h("small", { text: money(r.loss, "CA$") }), "victim");
      half("Canadian reports by how the victim was contacted (in your window)", cw ? cw.by_method : [], (r) => h("small", { text: money(r.loss, "CA$") }), "actor");
      const pc = box(c, grid, { title: "Canadian reports by category (in your window)", sources: ["cafc-fraud"],
        take: cw && cw.by_category.length ? `${cw.by_category[0].name} led with ${fmt.int(cw.by_category[0].reports)} reports.` : "" });
      if (cw && cw.by_category.length) Charts.renderTable(pc.body, { rows: cw.by_category, columns: [{ key: "name", label: "Category" },
        { key: "reports", label: "Reports", align: "r", fmt: fmt.int }, { key: "victims", label: "Victims", align: "r", fmt: fmt.int },
        { key: "loss_cad", label: "Losses (CA$)", align: "r", fmt: fmt.usd }], initialSort: { key: "reports", dir: -1 } });
      else emptyIn(pc, whyEmpty(cards["cafc-fraud"], "reports"), cards["cafc-fraud"]);
    },

    // ================================================================ breaches
    async breaches(ctx) {
      const { data: d, grid, cards, sum, st } = ctx;
      const c = { cards, sum };
      const hh = d.hhs, wa = d.wa, hb = d.hibp, sc = d.sec;
      // ---- the biggest breaches, year by year (a packed-bubble chart; first panel of the tab)
      const BSRC = { hhs: "hhs-ocr-breaches", wa: "wa-ag-breaches", hibp: "hibp-breaches" };
      const bsrc = BSRC[st.params.bsrc] ? st.params.bsrc : "hhs";
      let bub = null;
      const bp = box(c, grid, { title: "The biggest breaches, year by year", sources: [BSRC[bsrc]], take: "", caveat: "Loading the chart.",
        table: () => (bub ? bub.table() : { columns: [], rows: [] }) });
      bub = Bubbles.mount(bp, { source: bsrc, includeFlagged: !!st.params.flagged, seriesFor, people, notLoaded: NOT_LOADED,
        onLoaded: (bd, take) => {
          const ds = BSRC[bd.source];
          bp.note.textContent = take || whyEmpty(cards[ds], "breaches");
          bp.el.querySelector(".caveat").replaceChildren(h("b", { text: "Read with care: " }), bd.caveat);
          const old = bp.el.querySelector(".source"), fresh = citation(cards, [ds]);
          if (old && fresh) old.replaceWith(fresh); else if (old) old.remove(); else if (fresh) bp.el.querySelector(".panel-inner").append(fresh);
        } });
      // ---- HHS
      if (!d.loaded["hhs-ocr-breaches"]) notLoaded(grid, "HHS health-data breaches");
      else {
        const w = hh.window, yrs = hh.individuals_by_year;
        const p1 = box(c, grid, { title: "Health-data breaches by year and type", span: 7, sources: ["hhs-ocr-breaches"],
          take: w.breaches ? `${fmt.int(w.breaches)} breaches affecting ${people(w.individuals)} people were reported to HHS in your window.` : whyEmpty(cards["hhs-ocr-breaches"], "breaches"),
          caveat: "Only breaches affecting 500 or more people are listed. The year is when the breach was reported to HHS, not when it happened. The window figure counts people per report, so someone in two breaches counts twice.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, ...hh.types.map((k) => ({ key: k, label: k, align: "r", fmt: fmt.int })),
            { key: "total", label: "Total", align: "r", fmt: fmt.int }, { key: "individuals", label: "People affected", align: "r", fmt: fmt.int }],
            rows: hh.by_year_type.map((r) => ({ year: r.year, ...r.by_type, total: Object.values(r.by_type).reduce((a, v) => a + v, 0),
              individuals: (yrs.find((y) => y.year === r.year) || {}).individuals })), initialSort: { key: "year", dir: -1 } }) });
        Charts.stackBars(p1.body, hh.by_year_type.map((r) => ({ t: String(r.year), by_type: r.by_type })), { series: seriesFor(hh.types), granularity: "year", label: "breaches", by: "type of breach" });
        allYears(p1.body);
        const big = yrs.reduce((a, r) => (r.individuals > a.individuals ? r : a), yrs[0]);
        const p2 = box(c, grid, { title: "People affected by year", span: 5, sources: ["hhs-ocr-breaches"],
          take: `${people(big.individuals)} people were affected by breaches reported in ${big.year}, the most of any year.`,
          caveat: "A single huge breach moves a year: see the largest cases below.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "breaches", label: "Breaches", align: "r", fmt: fmt.int },
            { key: "individuals", label: "People affected", align: "r", fmt: fmt.int }], rows: yrs, initialSort: { key: "year", dir: -1 } }) });
        Charts.timeBars(p2.body, bars(yrs, "individuals"), { granularity: "year", height: 200, color: "var(--k-victim)", label: "people", valueFmt: people, tickFmt: compact });
        const states = w.by_state.slice(0, 15).map((r) => ({ name: STATES[r.state] || r.state, value: r.breaches, people: r.individuals }));
        const p3 = box(c, grid, { title: "Health breaches by US state (in your window)", span: 4, sources: ["hhs-ocr-breaches"],
          take: states.length ? `${states[0].name} had the most reported breaches in your window: ${fmt.int(states[0].value)}.` : "",
          caveat: "State of the reporting organisation, not of the people affected.",
          table: () => ({ columns: [{ key: "state", label: "State" }, { key: "breaches", label: "Breaches", align: "r", fmt: fmt.int },
            { key: "individuals", label: "People", align: "r", fmt: fmt.int }], rows: w.by_state }) });
        if (states.length) Charts.hbars(p3.body, states, { kind: "victim", sub: (r) => h("small", { text: people(r.people) }) }); else emptyIn(p3, whyEmpty(cards["hhs-ocr-breaches"], "breaches"), cards["hhs-ocr-breaches"]);
        const p4 = box(c, grid, { title: "Where the data was held (in your window)", span: 4, sources: ["hhs-ocr-breaches"],
          take: w.by_location.length ? `${w.by_location[0].location} was named in ${fmt.int(w.by_location[0].breaches)} breaches.` : "",
          caveat: "A breach can name several locations (email and a server), so these add up to more than the breaches.",
          table: () => ({ columns: [{ key: "location", label: "Location" }, { key: "breaches", label: "Breaches", align: "r", fmt: fmt.int }], rows: w.by_location }) });
        if (w.by_location.length) Charts.hbars(p4.body, w.by_location.map((r) => ({ name: r.location, value: r.breaches })), { kind: "actor" }); else emptyIn(p4, whyEmpty(cards["hhs-ocr-breaches"], "breaches"), cards["hhs-ocr-breaches"]);
        const p5 = box(c, grid, { title: "Who was breached (in your window)", span: 4, sources: ["hhs-ocr-breaches"],
          take: w.by_entity_type.length ? `${w.by_entity_type[0].entity_type} reported most: ${fmt.int(w.by_entity_type[0].breaches)} breaches.` : "",
          caveat: "A business associate is a company handling health data for a provider or plan; a breach at one can touch many clients.",
          table: () => ({ columns: [{ key: "entity_type", label: "Type of organisation" }, { key: "breaches", label: "Breaches", align: "r", fmt: fmt.int }], rows: w.by_entity_type }) });
        if (w.by_entity_type.length) Charts.hbars(p5.body, w.by_entity_type.map((r) => ({ name: r.entity_type, value: r.breaches })), { kind: "victim" }); else emptyIn(p5, whyEmpty(cards["hhs-ocr-breaches"], "breaches"), cards["hhs-ocr-breaches"]);
        const mFam = [...new Set(hh.mentions_by_year.flatMap((r) => Object.keys(r.by_type)))];
        const lastM = hh.mentions_by_year[hh.mentions_by_year.length - 1];
        const p6 = box(c, grid, { title: "Breaches whose description names an attack type, by year", sources: ["hhs-ocr-breaches"],
          take: lastM ? `${fmt.int(lastM.by_type.ransomware || 0)} of the ${fmt.int(lastM.archived)} described breaches reported in ${lastM.year} mention ransomware.` : "",
          caveat: "Only archived cases have a description, and it is OCR's short text: a missing mention does not mean the attack type was absent. Matched by keyword.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "archived", label: "Described breaches", align: "r", fmt: fmt.int },
            ...mFam.map((k) => ({ key: k, label: `Mention ${label(k)}`, align: "r", fmt: fmt.int }))],
          rows: hh.mentions_by_year.map((r) => ({ year: r.year, archived: r.archived, ...r.by_type })), initialSort: { key: "year", dir: -1 } }) });
        Charts.stackBars(p6.body, hh.mentions_by_year.map((r) => ({ t: String(r.year), by_type: r.by_type })), { series: seriesFor(mFam).map((s) => ({ ...s, label: label(s.label) })),
          granularity: "year", label: "mentions", by: "attack type named" });
        allYears(p6.body);
        const p7 = box(c, grid, { title: "Largest health breaches in your window", sources: ["hhs-ocr-breaches"],
          take: hh.largest.length ? `${hh.largest[0].entity} was the largest: ${fmt.int(hh.largest[0].individuals)} people, reported ${fmt.date(hh.largest[0].submitted)}.` : "",
          caveat: "The number is what the organisation submitted and can be revised. Descriptions exist for archived cases only." });
        if (hh.largest.length) Charts.renderTable(p7.body, { rows: hh.largest, initialSort: { key: "individuals", dir: -1 }, caption: "Largest health-data breaches in the window", columns: [
          { key: "entity", label: "Organisation" }, { key: "state", label: "State" }, { key: "individuals", label: "People", align: "r", fmt: fmt.int },
          { key: "submitted", label: "Reported", fmt: fmt.date, cls: "nowrap" }, { key: "breach_type", label: "Type" },
          { key: "description", label: "Description", render: (r) => (r.description ? h("details", {}, h("summary", { text: "Show" }), h("p", { class: "desc", text: r.description }))
            : h("span", { class: "muted", text: r.status === "archive" ? "none" : "case open" })) }] });
        else emptyIn(p7, whyEmpty(cards["hhs-ocr-breaches"], "breaches"), cards["hhs-ocr-breaches"]);
      }
      // ---- Washington
      if (!d.loaded["wa-ag-breaches"]) notLoaded(grid, "Washington State breach notices");
      else {
        const w = wa.window;
        const p = box(c, grid, { title: "Washington breach notices by attack type", span: 7, sources: ["wa-ag-breaches"],
          take: w.notices ? `${fmt.int(w.notices)} notices in your window affected ${fmt.int(w.residents)} Washington residents.` : whyEmpty(cards["wa-ag-breaches"], "notices"),
          caveat: "Washington is one state: only breaches affecting 500 or more of its residents are filed, and the attack type is the organisation's own description.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, ...wa.types.map((k) => ({ key: k, label: k, align: "r", fmt: fmt.int }))],
            rows: wa.by_year_attack.map((r) => ({ year: r.year, ...r.by_type })), initialSort: { key: "year", dir: -1 } }) });
        Charts.stackBars(p.body, wa.by_year_attack.map((r) => ({ t: String(r.year), by_type: r.by_type })), { series: seriesFor(wa.types), granularity: "year", label: "notices", by: "attack type" });
        allYears(p.body);
        const p2 = box(c, grid, { title: "How long Washington organisations took (in your window)", span: 5, sources: ["wa-ag-breaches"],
          take: w.median_days_identify != null ? `The typical organisation took ${w.median_days_identify} days to find a breach and ${w.median_days_notify ?? "?"} days to notify.` : "No timing figures in this window.",
          caveat: "Medians of the notices that give both dates; they cover only breaches serious enough to be reported." });
        if (w.by_attack.length) Charts.hbars(p2.body, w.by_attack.map((r) => ({ name: r.attack_type, value: r.notices })), { kind: "victim" }); else emptyIn(p2, whyEmpty(cards["wa-ag-breaches"], "notices"), cards["wa-ag-breaches"]);
        if (wa.largest.length) {
          const p3 = box(c, grid, { title: "Largest Washington notices in your window", sources: ["wa-ag-breaches"],
            take: `${wa.largest[0].organization} affected the most Washington residents: ${fmt.int(wa.largest[0].residents)}.` });
          Charts.renderTable(p3.body, { rows: wa.largest, initialSort: { key: "residents", dir: -1 }, columns: [{ key: "organization", label: "Organisation" },
            { key: "submitted", label: "Filed", fmt: fmt.date, cls: "nowrap" }, { key: "attack_type", label: "Attack" }, { key: "residents", label: "Residents", align: "r", fmt: fmt.int },
            { key: "days_to_identify", label: "Days to identify", align: "r", fmt: fmt.int }, { key: "days_to_notify", label: "Days to notify", align: "r", fmt: fmt.int }] });
        }
      }
      // ---- California
      if (!d.loaded["ca-ag-breaches"]) notLoaded(grid, "California breach notices");
      else if (d.ca) {
        const ca = d.ca, w = ca.window;
        const p = box(c, grid, { title: "California breach notices by year", span: 7, sources: ["ca-ag-breaches"],
          take: w.notices ? `${fmt.int(w.notices)} notices in your window; ${fmt.int(w.matched_to_leak_site)} may match a leak-site claim.` : whyEmpty(cards["ca-ag-breaches"], "notices"),
          caveat: "A notice gives only the organisation, the breach dates when known and the date it was reported to the California attorney general: not the attack type or how many people were affected. The year is the reported date. A leak-site match is the same organisation name within a year, so check it before relying on it.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "notices", label: "Notices", align: "r", fmt: fmt.int }], rows: ca.by_year, initialSort: { key: "year", dir: -1 } }) });
        Charts.timeBars(p.body, bars(ca.by_year, "notices"), { granularity: "year", height: 200, color: "var(--k-official)", label: "notices" });
        const p2 = box(c, grid, { title: "California notices in your window", span: 5, sources: ["ca-ag-breaches"],
          take: w.notices ? `${fmt.pct(w.matched_to_leak_site / w.notices)} of the notices in your window may match a leak-site claim: ${fmt.int(w.matched_to_leak_site)} of ${fmt.int(w.notices)}.` : "",
          caveat: "Most breaches never appear on a leak site, and most leak-site claims never appear in a state notice." });
        if (w.notices) Charts.hbars(p2.body, [{ name: "May match a leak-site claim", value: w.matched_to_leak_site }, { name: "No match found", value: w.notices - w.matched_to_leak_site }], { kind: "victim" });
        else emptyIn(p2, whyEmpty(cards["ca-ag-breaches"], "notices"), cards["ca-ag-breaches"]);
        if (ca.rows.length) {
          const p3 = box(c, grid, { title: "Latest California notices", sources: ["ca-ag-breaches"],
            take: `The ${fmt.int(ca.rows.length)} most recent notices are listed, newest first.` });
          // v21: 25 rows first, the rest one click away (the full list made this tab ten screens longer)
          const caRows = ca.rows.map((r) => ({ ...r, match_s: r.leak_site_match ? 1 : 0 }));
          const caBox = h("div"), caMore = h("p");
          p3.body.append(caBox, caMore);
          const drawCa = (n) => {
            caBox.replaceChildren(); caMore.replaceChildren();
            Charts.renderTable(caBox, { rows: caRows.slice(0, n), initialSort: { key: "submitted", dir: -1 }, caption: "Latest California attorney general breach notices", csv: "Latest California notices", columns: [
            { key: "organization", label: "Organisation" }, { key: "submitted", label: "Reported", fmt: fmt.date, cls: "nowrap" },
            { key: "breach_dates", label: "Breach dates", render: (r) => r.breach_dates || "not given" },
            { key: "match_s", label: "Leak-site claim", render: (r) => (r.leak_site_match ? h("a", { class: "tag", href: App.href("crime", "matches"), "aria-label": `possible match: ${r.organization} may match a leak-site claim`, text: "possible match" }) : "") }] });
            if (n < caRows.length) caMore.appendChild(h("button", { class: "btn secondary small", type: "button", text: `Show all ${fmt.int(caRows.length)}`,
              onclick: () => { drawCa(caRows.length); App.announce(`Showing all ${fmt.int(caRows.length)} notices.`); } }));
          };
          drawCa(25);
        }
      }
      // ---- HIBP
      if (!d.loaded["hibp-breaches"]) notLoaded(grid, "Have I Been Pwned");
      else {
        const w = hb.window, ex = w.excluded;
        const p = box(c, grid, { title: "Accounts in breaches, by year of breach", span: 7, sources: ["hibp-breaches"],
          take: w.breaches ? `${people(w.accounts)} accounts appear in ${fmt.int(w.breaches)} breaches dated in your window.` : whyEmpty(cards["hibp-breaches"], "breaches"),
          caveat: `Accounts are not people: the same person appears in many breaches. ${ex && ex.breaches ? `${fmt.plural(ex.breaches, "breach")} (${people(ex.accounts)} accounts) in the window are left out because Have I Been Pwned marks them fabricated or spam lists. ` : ""}`,
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "breaches", label: "Breaches", align: "r", fmt: fmt.int },
            { key: "accounts", label: "Accounts", align: "r", fmt: fmt.int }], rows: hb.by_year, initialSort: { key: "year", dir: -1 } }) });
        Charts.timeBars(p.body, bars(hb.by_year, "accounts"), { granularity: "year", height: 200, color: "var(--k-indicator)", label: "accounts", valueFmt: people, tickFmt: compact });
        // v14: a real on/off setting (it takes effect at once, by the same link as before), so the one switch
        const flagSw = App.switch({ label: "Include fabricated and spam-list breaches", checked: !!st.params.flagged, describedBy: "flagged-text",
          onchange: (on) => { App.switchRefocus = "flagged"; location.hash = App.href("crime", "breaches", { flagged: on ? "1" : null }); } });
        if (App.switchRefocus === "flagged") { App.switchRefocus = null; let tries = 0; const back = () => { if (flagSw.button.isConnected) flagSw.button.focus({ preventScroll: true }); else if (++tries < 40) requestAnimationFrame(back); }; requestAnimationFrame(back); }   // the page redrew under the switch: keep the keyboard where it was
        p.el.querySelector(".panel-inner").append(h("p", { class: "note switch-line" }, flagSw.el,
          h("span", { class: "muted", id: "flagged-text", text: st.params.flagged ? " Fabricated and spam-list breaches are included." : " Fabricated and spam-list breaches are left out." })));
        const p2 = box(c, grid, { title: "What data the breaches exposed (in your window)", span: 5, sources: ["hibp-breaches"],
          take: hb.data_classes.length ? `${hb.data_classes[0].name} were exposed in ${fmt.int(hb.data_classes[0].breaches)} of ${fmt.int(w.breaches)} breaches.` : "",
          table: () => ({ columns: [{ key: "name", label: "Data" }, { key: "breaches", label: "Breaches", align: "r", fmt: fmt.int }], rows: hb.data_classes }) });
        if (hb.data_classes.length) Charts.hbars(p2.body, hb.data_classes.map((r) => ({ name: r.name, value: r.breaches })), { kind: "actor" }); else emptyIn(p2, whyEmpty(cards["hibp-breaches"], "breaches"), cards["hibp-breaches"]);
        const p3 = box(c, grid, { title: "Largest breaches in Have I Been Pwned (in your window)", sources: ["hibp-breaches"],
          take: hb.largest.length ? `${hb.largest[0].title} was the largest: ${people(hb.largest[0].accounts)} accounts.` : "",
          caveat: "A breach's date is when it happened, as best known; Have I Been Pwned may have added it years later." });
        if (hb.largest.length) Charts.renderTable(p3.body, { rows: hb.largest, initialSort: { key: "accounts", dir: -1 }, columns: [{ key: "title", label: "Breach" },
          { key: "breach_date", label: "Breach date", fmt: fmt.date, cls: "nowrap" }, { key: "accounts", label: "Accounts", align: "r", fmt: fmt.int },
          { key: "data_classes", label: "Data", render: (r) => r.data_classes.join(", ") },
          { key: "flags", label: "Flags", render: (r) => (r.flags.length ? r.flags.join(", ") : "") }] });
        else emptyIn(p3, whyEmpty(cards["hibp-breaches"], "breaches"), cards["hibp-breaches"]);
      }
      // ---- SEC
      if (!d.loaded["sec-8k-105"]) notLoaded(grid, "SEC cyber-incident filings");
      else {
        const p = box(c, grid, { title: "SEC 8-K Item 1.05 filings in your window", sources: ["sec-8k-105"],
          take: sc.window.filings ? `${fmt.int(sc.window.filings)} listed companies told the SEC about a material cyber incident in your window; ${fmt.int(sc.window.matched_to_leak_site)} also appear on a leak site.`
            : whyEmpty(cards["sec-8k-105"], "filings"),
          caveat: "Item 1.05 has been required since December 2023, and only for incidents the company judges material: many incidents are never filed. 'Also on a leak site' is a possible name match, not proof." });
        if (sc.rows.length) Charts.renderTable(p.body, { rows: sc.rows, initialSort: { key: "filed", dir: -1 }, caption: "SEC 8-K Item 1.05 filings", columns: [
          { key: "filed", label: "Filed", fmt: fmt.date, cls: "nowrap" }, { key: "company", label: "Company", render: (r) => (r.ticker ? `${r.company} (${r.ticker})` : r.company) },
          { key: "form", label: "Form" }, { key: "url", label: "Filing", render: (r) => refLink(r.url, "Open on sec.gov") },
          { key: "actor_name", label: "Possible leak-site match", render: (r) => (r.actor_id ? h("span", {}, actorLink(r.actor_id, r.actor_name), " ", App.officialBadge([{ dataset: "sec-8k-105", record_name: r.company, record_date: r.filed }])) : "") }] });
        else emptyIn(p, whyEmpty(cards["sec-8k-105"], "filings"), cards["sec-8k-105"]);
      }
    },

    // ================================================================ phishing & identity
    async phishing(ctx) {
      const { data: d, grid, cards, sum } = ctx;
      const c = { cards, sum };
      if (!d.loaded["jpcert-phishurl"]) notLoaded(grid, "JPCERT/CC phishing counts");
      else {
        const jp = d.jpcert, w = jp.window;
        const p = box(c, grid, { title: "Phishing URLs confirmed by JPCERT/CC, by month", span: 7, sources: ["jpcert-phishurl"],
          take: w.urls ? `${fmt.int(w.urls)} phishing URLs were confirmed in your window, spoofing ${fmt.int(w.brands)} brands.` : whyEmpty(cards["jpcert-phishurl"], "phishing reports"),
          caveat: "JPCERT/CC reports phishing it confirmed, mostly aimed at Japan: this shows which brands attackers copy there, not worldwide volume. Only counts are kept: no URL is stored or shown.",
          table: () => ({ columns: [{ key: "month", label: "Month" }, { key: "urls", label: "URLs", align: "r", fmt: fmt.int }, { key: "hosts", label: "Hosts (summed by brand)", align: "r", fmt: fmt.int }],
            rows: jp.monthly, initialSort: { key: "month", dir: -1 } }) });
        Charts.timeBars(p.body, jp.monthly.map((m) => ({ t: m.month, claims: m.urls })), { granularity: "month", height: 220, color: "var(--k-victim)", label: "URLs" });
        const p2 = box(c, grid, { title: "Most spoofed brands (in your window)", span: 5, sources: ["jpcert-phishurl"],
          take: jp.top_brands.length ? `${jp.top_brands[0].brand} was the most copied brand: ${fmt.int(jp.top_brands[0].urls)} URLs.` : "",
          caveat: "Brand names are JPCERT/CC's descriptions and some are generic ('other').",
          table: () => ({ columns: [{ key: "brand", label: "Brand" }, { key: "urls", label: "URLs", align: "r", fmt: fmt.int }], rows: jp.top_brands_all }) });
        if (jp.top_brands.length) Charts.hbars(p2.body, jp.top_brands.map((r) => ({ name: r.brand, value: r.urls })), { kind: "victim" }); else emptyIn(p2, whyEmpty(cards["jpcert-phishurl"], "phishing reports"), cards["jpcert-phishurl"]);
      }
      const fam = Object.fromEntries(d.ic3.families.map((f) => [f.id, f]));
      if (d.ic3.families.length) {
        const ph = fam.phishing, idn = fam["identity-theft"], hr = fam.harassment;
        const p = box(c, grid, { title: "IC3 complaints: phishing, identity theft and harassment", sources: ["fbi-ic3"],
          take: [idn && trend(idn.series, "complaints", "identity-theft and SIM-swap complaints to the FBI", { from: 2023 }), hr && trend(hr.series, "complaints", "harassment and stalking complaints", { from: 2023 }),
            ph && trend(ph.series, "complaints", "phishing complaints", { from: 2023 })].filter(Boolean).join(" "),
          caveat: "Complaints are what victims filed, not crimes. Harassment and threats were reported differently before 2022, so that line starts later; overlapping crime types are never added twice. Annual figures.",
          table: () => ({ columns: [{ key: "family", label: "Family" }, { key: "year", label: "Year" }, { key: "complaints", label: "Complaints", align: "r", fmt: fmt.int },
            { key: "losses_usd", label: "Losses", align: "r", fmt: fmt.usd }, { key: "types", label: "Crime types counted" }],
          rows: d.ic3.families.flatMap((f) => f.series.map((r) => ({ family: f.label, year: r.year, complaints: r.complaints, losses_usd: r.losses_usd, types: r.types.join(", ") }))),
          initialSort: { key: "year", dir: -1 } }) });
        this.minis(ctx, p, d.ic3.families, "complaints");
      } else notLoaded(grid, "FBI IC3 figures");
      if (d.loaded["cafc-fraud"]) {
        for (const [key, title, noun] of [["phishing", "Canadian phishing reports by month", "phishing reports"], ["identity", "Canadian identity-fraud reports by month", "identity-fraud reports"]]) {
          const x = d.cafc[key], w = x.window;
          const p = box(c, grid, { title, span: 6, sources: ["cafc-fraud"],
            take: w && w.reports ? `${fmt.int(w.reports)} ${noun} in your window, ${money(w.loss_cad, "CA$")} lost.` : `No ${noun} in your window: the dataset runs to ${looseDate(cards["cafc-fraud"].last)}.`,
            caveat: "Reports, not crimes (victims and attempts together). Canadian dollars.",
            table: () => ({ columns: [{ key: "month", label: "Month" }, { key: "reports", label: "Reports", align: "r", fmt: fmt.int }, { key: "victims", label: "Victims", align: "r", fmt: fmt.int },
              { key: "loss_cad", label: "Losses (CA$)", align: "r", fmt: fmt.usd }], rows: x.monthly, initialSort: { key: "month", dir: -1 } }) });
          Charts.timeBars(p.body, x.monthly.map((m) => ({ t: m.month, claims: m.reports })), { granularity: "month", height: 180, color: key === "phishing" ? "var(--k-actor)" : "var(--k-wallet)", label: "reports" });
        }
      } else notLoaded(grid, "Canadian Anti-Fraud Centre reports");
      const pn = box(c, grid, { title: "Read the news about these crimes", sources: [], take: "Story clusters from news outlets, research blogs and social posts, filtered by crime type." });
      pn.body.appendChild(h("ul", { class: "plain" }, ...d.news_categories.map((k) => h("li", {}, link("news", "", { category: k }, `News about ${label(k)}`)))));
    },

    // ================================================================ attacks & state activity
    async attacks(ctx) {
      const { data: d, grid, cards, sum } = ctx;
      const c = { cards, sum };
      const eu = d.eurepoc, vc = d.vcdb;
      if (!d.loaded.eurepoc) notLoaded(grid, "EuRepoC political cyber incidents");
      else {
        const w = eu.window;
        const p = box(c, grid, { title: "Political cyber incidents by year and type", span: 7, sources: ["eurepoc"],
          take: w.incidents ? `${fmt.int(w.incidents)} incidents in your window, ${fmt.int(w.attributed)} attributed to an initiator.` : whyEmpty(cards.eurepoc, "incidents"),
          caveat: "EuRepoC records politically relevant incidents only, as coded by researchers from public reports: it is not a count of all attacks, and attribution is as coded, not proven. An incident with several types counts under each.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, ...eu.types.map((k) => ({ key: k, label: k, align: "r", fmt: fmt.int }))],
            rows: eu.by_year_type.map((r) => ({ year: r.year, ...r.by_type })), initialSort: { key: "year", dir: -1 } }) });
        Charts.stackBars(p.body, eu.by_year_type.map((r) => ({ t: String(r.year), by_type: r.by_type })), { series: seriesFor(eu.types), granularity: "year", label: "incidents", by: "incident type" });
        allYears(p.body);
        const inWin = w.by_country.length > 0, rows = inWin ? w.by_country : eu.by_country_all;
        const p2 = box(c, grid, { title: "Countries targeted", span: 5, sources: ["eurepoc"],
          take: rows.length ? `${rows[0].name} was the most targeted country${inWin ? " in your window" : " across all years"}: ${fmt.int(rows[0].incidents)} incidents.` : "",
          caveat: inWin ? "Receiver countries as coded; an incident can name several." : `No incidents in your window (EuRepoC runs to ${looseDate(cards.eurepoc.last)}), so the map shows all years.`,
          table: () => ({ columns: [{ key: "name", label: "Country" }, { key: "incidents", label: "Incidents", align: "r", fmt: fmt.int }], rows }) });
        if (rows.length) await Charts.worldMap(p2.body, rows.map((r) => ({ ...r, claims: r.incidents })), { label: "incidents", by: "targeted country" });
        else emptyIn(p2, whyEmpty(cards.eurepoc, "incidents"), cards.eurepoc);
        const p3 = box(c, grid, { title: "Who is behind the incidents (in your window)", span: 5, sources: ["eurepoc"],
          take: w.incidents ? `${fmt.pct(w.attributed / w.incidents)} of the incidents in your window carry an attribution.` : "",
          caveat: "Initiator categories as coded (state, non-state group, unknown)." });
        if (w.initiator_categories.length) Charts.hbars(p3.body, w.initiator_categories.map((r) => ({ name: r.category, value: r.incidents })), { kind: "actor" }); else emptyIn(p3, whyEmpty(cards.eurepoc, "incidents"), cards.eurepoc);
        const p4 = box(c, grid, { title: "DDoS incidents in your window", span: 7, sources: ["eurepoc"],
          take: w.ddos_total ? `${fmt.int(w.ddos_total)} denial-of-service incidents; the ${eu.ddos.length} most recent are listed.` : "",
          caveat: "Only politically relevant DDoS attacks are coded here; most DDoS attacks never appear in any dataset." });
        if (eu.ddos.length) Charts.renderTable(p4.body, { rows: eu.ddos, sortable: false, columns: [{ key: "start_date", label: "Started", fmt: fmt.date, cls: "nowrap" },
          { key: "name", label: "Incident", render: (r) => h("span", {}, r.name, r.description ? h("details", {}, h("summary", { text: "Show" }), h("p", { class: "desc", text: r.description })) : null) },
          { key: "receiver_countries", label: "Targeted", render: (r) => r.receiver_countries.join(", ") },
          { key: "actor_name", label: "Group", render: (r) => (r.actor_id ? actorLink(r.actor_id, r.actor_name) : r.initiator_categories.join(", ")) }] });
        else emptyIn(p4, whyEmpty(cards.eurepoc, "DDoS incidents"), cards.eurepoc);
      }
      if (!d.loaded.vcdb) notLoaded(grid, "VERIS Community Database");
      else {
        const w = vc.window, biased = vc.sub_source.filter((s) => s.sub_source !== "general");
        const p = box(c, grid, { title: "Publicly reported incidents by year and kind of crime", span: 7, sources: ["vcdb"],
          take: w.incidents ? `${fmt.int(w.incidents)} coded incidents fall in your window.` : whyEmpty(cards.vcdb, "incidents"),
          caveat: `VCDB holds only incidents that were publicly reported, and it was not sampled evenly: ${biased.map((s) => `${fmt.int(s.incidents)} come from the ${s.sub_source} projects`).join(", ")}. Yearly counts show what was coded, not what happened.`,
          table: () => ({ columns: [{ key: "year", label: "Year" }, ...vc.types.map((k) => ({ key: k, label: label(k), align: "r", fmt: fmt.int }))],
            rows: vc.by_year_family.map((r) => ({ year: r.year, ...r.by_type })), initialSort: { key: "year", dir: -1 } }) });
        Charts.stackBars(p.body, vc.by_year_family.map((r) => ({ t: String(r.year), by_type: r.by_type })), { series: seriesFor(vc.types).map((s) => ({ ...s, label: label(s.label) })),
          granularity: "year", label: "incidents", by: "kind of crime" });
        allYears(p.body);
        const p2 = box(c, grid, { title: "Where VCDB's incidents come from", span: 5, sources: ["vcdb"],
          take: "Healthcare and priority incidents were collected on purpose, so VCDB over-represents them.",
          caveat: "'general' incidents are the ones submitted without a special project.",
          table: () => ({ columns: [{ key: "sub_source", label: "Collection" }, { key: "incidents", label: "Incidents", align: "r", fmt: fmt.int },
            { key: "in_window", label: "In your window", align: "r", fmt: fmt.int }], rows: vc.sub_source }) });
        Charts.hbars(p2.body, vc.sub_source.map((r) => ({ name: r.sub_source, value: r.incidents })), { kind: "victim" });
        const p3 = box(c, grid, { title: "Denial-of-service incidents in VCDB (in your window)", sources: ["vcdb"],
          take: w.dos_total ? `${fmt.int(w.dos_total)} denial-of-service incidents; the ${vc.dos.length} most recent are listed with their public source.` : "",
          caveat: "Incidents are coded from public reports; the link is the first public source." });
        if (vc.dos.length) Charts.renderTable(p3.body, { rows: vc.dos, sortable: false, columns: [
          { key: "year", label: "When", render: (r) => (r.month ? `${fmt.month(`${r.year}-${String(r.month).padStart(2, "0")}`)}` : String(r.year)), cls: "nowrap" },
          { key: "industry", label: "Sector" }, { key: "country", label: "Country" },
          { key: "summary", label: "Summary", render: (r) => (r.reference ? App.extLink(r.reference, r.summary || "Source") : (r.summary || "")) }] });
        else emptyIn(p3, whyEmpty(cards.vcdb, "denial-of-service incidents"), cards.vcdb);
      }
      if (d.ic3_dos.length) {
        const p = box(c, grid, { title: "IC3 denial-of-service complaints", sources: ["fbi-ic3"],
          take: `IC3 listed denial of service as a crime type only for ${d.ic3_dos[0].year} to ${d.ic3_dos[d.ic3_dos.length - 1].year}: ${trend(d.ic3_dos, "complaints", "complaints")}`,
          caveat: "IC3 dropped the category after 2021, so no later figure exists here." });
        Charts.renderTable(p.body, { rows: d.ic3_dos, sortable: false, columns: [{ key: "year", label: "Year" }, { key: "crime_type", label: "Crime type" },
          { key: "complaints", label: "Complaints", align: "r", fmt: fmt.int }, { key: "losses_usd", label: "Losses", align: "r", fmt: fmt.usd }] });
      }
    },

    // ================================================================ crypto & sanctions
    async crypto(ctx) {
      const { data: d, grid, cards, sum } = ctx;
      const c = { cards, sum };
      const dl = d.defillama, rw = d.ransomwhere;
      if (!d.loaded["defillama-hacks"]) notLoaded(grid, "DeFiLlama crypto hacks", true);
      else {
        const w = dl.window, top = dl.by_year.reduce((a, r) => (r.usd > a.usd ? r : a), dl.by_year[0]);
        const p = box(c, grid, { title: "Crypto hacks: value stolen by year", span: 7, sources: ["defillama-hacks"],
          take: w.hacks ? `${money(w.usd)} was stolen in ${fmt.int(w.hacks)} hacks in your window (${money(w.returned_usd)} returned). The record year is ${top.year}: ${money(top.usd)}.`
            : whyEmpty(cards["defillama-hacks"], "hacks"),
          caveat: "Amounts are what DeFiLlama recorded at the time, in US dollars; they depend on token prices then. Hacks are those it tracks (protocols, bridges, exchanges), not all crypto theft.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "hacks", label: "Hacks", align: "r", fmt: fmt.int }, { key: "usd", label: "Stolen (USD)", align: "r", fmt: fmt.usd },
            { key: "returned_usd", label: "Returned (USD)", align: "r", fmt: fmt.usd }], rows: dl.by_year, initialSort: { key: "year", dir: -1 } }) });
        Charts.timeBars(p.body, bars(dl.by_year, "usd"), { granularity: "year", height: 220, color: "var(--k-wallet)", label: "stolen", valueFmt: money, tickFmt: (n) => `$${compact(n)}` });
        const p2 = box(c, grid, { title: "How the hacks worked (in your window)", span: 5, sources: ["defillama-hacks"],
          take: dl.by_technique.length ? `${dl.by_technique[0].name} accounted for ${money(dl.by_technique[0].usd)} stolen.` : "",
          caveat: "Technique labels are DeFiLlama's own and one incident has one label.",
          table: () => ({ columns: [{ key: "name", label: "Technique" }, { key: "hacks", label: "Hacks", align: "r", fmt: fmt.int }, { key: "usd", label: "Stolen (USD)", align: "r", fmt: fmt.usd }], rows: dl.by_technique }) });
        if (dl.by_technique.length) Charts.hbars(p2.body, dl.by_technique.map((r) => ({ name: r.name, value: r.usd, hacks: r.hacks })), { kind: "victim", sub: () => null });
        else emptyIn(p2, whyEmpty(cards["defillama-hacks"], "hacks"), cards["defillama-hacks"]);
        p2.body.querySelectorAll(".hbar .v").forEach((el, i) => { el.textContent = money(dl.by_technique[i].usd); });
        const p3 = box(c, grid, { title: "Largest crypto hacks in your window", sources: ["defillama-hacks"],
          take: dl.largest.length ? `${dl.largest[0].name} was the largest: ${money(dl.largest[0].amount_usd)} on ${fmt.date(dl.largest[0].date)}.` : "",
          caveat: "A named group is shown only where DeFiLlama's description names a known actor; most hacks are unattributed." });
        if (dl.largest.length) Charts.renderTable(p3.body, { rows: dl.largest, initialSort: { key: "amount_usd", dir: -1 }, columns: [{ key: "date", label: "Date", fmt: fmt.date, cls: "nowrap" },
          { key: "name", label: "Hack", render: (r) => refLink(r.reference, r.name) }, { key: "amount_usd", label: "Stolen", align: "r", fmt: (v) => money(v) },
          { key: "returned_usd", label: "Returned", align: "r", fmt: (v) => money(v) }, { key: "technique", label: "Technique" },
          { key: "actor_name", label: "Group", render: (r) => actorLink(r.actor_id, r.actor_name) }] });
        else emptyIn(p3, whyEmpty(cards["defillama-hacks"], "hacks"), cards["defillama-hacks"]);
      }
      // ransom payments (Ransomwhere)
      if (!d.loaded.ransomwhere) notLoaded(grid, "Ransom payments (Ransomwhere)");
      else {
        const w = rw.window, top = rw.by_year.reduce((a, r) => (r.usd > a.usd ? r : a), rw.by_year[0]);
        const p = box(c, grid, { title: "Ransom payments into known wallets, by year", span: 7, sources: ["ransomwhere"],
          take: w.payments ? `${money(w.usd)} in ${fmt.int(w.payments)} payments reached known ransomware wallets in your window. The largest year is ${top.year}: ${money(top.usd)}.`
            : `No payments in your window: the payment data ends ${rw.by_year.length ? rw.by_year[rw.by_year.length - 1].year : "earlier"}.`,
          caveat: "Only payments to wallets that victims or researchers reported, so a floor. Dollar values are at the day's closing price; Locky and other old campaigns dominate the total.",
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "payments", label: "Payments", align: "r", fmt: fmt.int }, { key: "usd", label: "USD", align: "r", fmt: fmt.usd }],
            rows: rw.by_year, initialSort: { key: "year", dir: -1 } }) });
        Charts.timeBars(p.body, bars(rw.by_year, "usd"), { granularity: "year", height: 220, color: "var(--k-wallet)", label: "paid", valueFmt: money, tickFmt: (n) => `$${compact(n)}` });
        const p2 = box(c, grid, { title: "Who was paid (in your window)", span: 5, sources: ["ransomwhere"],
          take: rw.by_actor.length ? `${rw.by_actor[0].name} received the most: ${money(rw.by_actor[0].usd)}.` : "",
          caveat: "Only wallets already linked to a group appear here; wallets labelled only by malware family are in the table.",
          table: () => ({ columns: [{ key: "family", label: "Family (as labelled)" }, { key: "payments", label: "Payments", align: "r", fmt: fmt.int }, { key: "usd", label: "USD", align: "r", fmt: fmt.usd }], rows: rw.by_family }) });
        if (rw.by_actor.length) Charts.hbars(p2.body, rw.by_actor.map((r) => ({ name: r.name, id: r.actor_id, value: r.usd })), { kind: "actor", href: (r) => App.href("actors", r.id), sub: () => null });
        else emptyIn(p2, whyEmpty({ loaded: true, last: null }, "linked payments"));
        p2.body.querySelectorAll(".hbar .v").forEach((el, i) => { el.textContent = money(rw.by_actor[i].usd); });
        // v20: where the payments went, family to year (every figure is the server's; a failed call leaves the not-loaded note)
        const pf = await App.api("/crime/payment-flows").catch(() => null);
        if (!pf || !pf.loaded) notLoaded(grid, "Where ransom payments went");
        else {
          const lab = Object.fromEntries(pf.families.map((f) => [f.key, f.label]));
          const named = pf.families.find((f) => f.key !== "other" && f.key !== "unlabeled");
          const y0 = (pf.first || "").slice(0, 4), y1 = (pf.last || "").slice(0, 4);
          const take = [`${money(pf.total_usd)} in ${fmt.int(pf.total_payments)} payments ${y0 && y1 && y0 !== y1 ? `from ${y0} to ${y1}` : `in ${y1 || y0}`}.`,
            pf.unlabeled_share != null ? `${fmt.pct(pf.unlabeled_share, 0)} went to wallets with no family label.` : "",
            named ? `The largest labelled family is ${named.label} (${money(named.usd)}).` : ""].filter(Boolean).join(" ");
          const p3 = box(c, grid, { title: "Where ransom payments went", span: 12, sources: ["ransomwhere"], take,
            caveat: (pf.caveats || []).join(" "),
            table: () => ({ caption: "Ransom payments by family and year",
              columns: [{ key: "family", label: "Family" }, { key: "year", label: "Year" }, { key: "payments", label: "Payments", align: "r", fmt: fmt.int },
                { key: "usd", label: "USD", align: "r", fmt: fmt.usd }],
              rows: pf.links.map((l) => ({ family: lab[l.family] || l.family, year: l.year, payments: l.payments, usd: l.usd })), initialSort: { key: "usd", dir: -1 } }) });
          Charts.flows(p3.body, pf, { href: (id) => App.href("actors", id) });
        }
      }
      // sanctions summary, with the full list on the same tab
      await this.sanctionsPanel(ctx, d.ofac.designations);
    },

    async sanctionsPanel(ctx, n) {
      const { grid, cards, sum, w } = ctx;
      const c = { cards, sum };
      if (!n) { notLoaded(grid, "US Treasury cyber designations"); return; }
      const d = await App.api("/crime/sanctions", w);
      const lnk = d.rows.filter((r) => r.actor_id).length;
      const p = box(c, grid, { title: "US Treasury cyber sanctions (OFAC)", sources: ["ofac-sdn-cyber"],
        take: `${fmt.int(d.total)} people and organisations are designated under cyber-related programmes; ${fmt.int(lnk)} are linked to a group in this dashboard.`,
        caveat: d.caveats.join(" "),
        table: () => ({ columns: [{ key: "program", label: "Programme" }, { key: "designations", label: "Designations", align: "r", fmt: fmt.int }], rows: d.by_program }) });
      const bar = h("div", { class: "tablebar" });
      const q = h("input", { type: "search", placeholder: "Filter by name, programme or country", "aria-label": "Filter designations", maxlength: 80 });
      bar.append(q, h("span", { class: "muted", text: d.by_program.slice(0, 6).map((x) => `${x.program}: ${fmt.int(x.designations)}`).join(", ") }));
      const box2 = h("div", { class: "scroll" });
      p.body.append(bar, box2);
      const draw = () => {
        const f = q.value.trim().toLowerCase();
        const rows = d.rows.filter((r) => !f || [r.name, ...r.programs, ...r.countries, ...r.aliases, ...r.linked_to].join(" ").toLowerCase().includes(f));
        box2.replaceChildren();
        Charts.renderTable(box2, { rows, initialSort: { key: "name", dir: 1 }, caption: "OFAC cyber-related designations", columns: [
          { key: "name", label: "Name", render: (r) => h("span", {}, r.name, r.aliases.length ? h("small", { class: "muted", text: ` also ${r.aliases.slice(0, 2).join(", ")}` }) : null) },
          { key: "kind", label: "Kind" }, { key: "programs", label: "Programmes", render: (r) => r.programs.join(", ") },
          { key: "countries", label: "Countries", render: (r) => r.countries.join(", ") },
          { key: "crypto_addresses", label: "Crypto addresses", align: "r", fmt: fmt.int },
          { key: "actor_name", label: "Group in this dashboard", render: (r) => actorLink(r.actor_id, r.actor_name) }] });
      };
      let t = null;
      q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(draw, 150); });
      draw();
    },

    // ================================================================ exploited vulnerabilities and advisories
    async exploited(ctx) {
      const { data: d, grid, cards, sum } = ctx;
      const c = { cards, sum };
      if (!d.loaded["cisa-kev"]) notLoaded(grid, "CISA exploited-vulnerabilities list");
      else {
        const w = d.window, scored = !!(d.loaded["first-epss"] && d.epss);       // scored: the EPSS dataset is loaded (a CVE it lacks is "not scored")
        // first mention of the two terms, linked to the glossary
        const tm = (id, t) => (App.term ? App.term(id, t) : t);
        grid.appendChild(h("p", { class: "span-12 note" }, "The ", tm("kev", "Known Exploited Vulnerabilities (KEV)"), " catalogue is CISA's list of vulnerabilities that attackers are using.",
          scored ? [" The ", tm("epss", "Exploit Prediction Scoring System (EPSS)"), " is FIRST's estimate of how likely each one is to be exploited."] : null));
        const p = box(c, grid, { title: "Vulnerabilities added to CISA's exploited list, by year", span: 7, sources: ["cisa-kev"],
          take: w.added ? `${fmt.int(w.added)} vulnerabilities were added in your window; CISA flags ${fmt.int(w.ransomware_known)} as used in ransomware attacks.` : whyEmpty(cards["cisa-kev"], "additions"),
          caveat: d.caveats[0],
          table: () => ({ columns: [{ key: "year", label: "Year" }, { key: "added", label: "Added", align: "r", fmt: fmt.int }, { key: "ransomware_known", label: "Known ransomware use", align: "r", fmt: fmt.int }],
            rows: d.by_year, initialSort: { key: "year", dir: -1 } }) });
        Charts.timeBars(p.body, bars(d.by_year, "added"), { granularity: "year", height: 200, color: "var(--k-cve)", label: "vulnerabilities" });
        const p2 = box(c, grid, { title: "Vendors with the most additions (in your window)", span: 5, sources: ["cisa-kev"],
          take: d.top_vendors.length ? `${d.top_vendors[0].vendor} products account for ${fmt.int(d.top_vendors[0].added)} additions.` : "",
          caveat: "A count of vulnerabilities, not of attacks, and a widely used vendor has more products to be listed." });
        if (d.top_vendors.length) Charts.hbars(p2.body, d.top_vendors.map((r) => ({ name: r.vendor, value: r.added })), { kind: "actor" }); else emptyIn(p2, whyEmpty(cards["cisa-kev"], "additions"), cards["cisa-kev"]);
        const top = scored ? d.recent.filter((r) => r.epss != null).sort((a, b) => b.epss - a.epss)[0] : null;
        const p3 = box(c, grid, { title: scored ? "Latest additions and how likely each is to be exploited" : "Latest additions to the exploited list", sources: scored ? ["cisa-kev", "first-epss"] : ["cisa-kev"],
          take: d.recent.length ? `The ${fmt.int(d.recent.length)} latest additions in your window are listed${top ? `; ${top.cve} has the highest exploit probability, ${epssPct(top.epss)}` : ""}.` : whyEmpty(cards["cisa-kev"], "additions"),
          caveat: scored ? "EPSS is FIRST's modelled probability that a vulnerability is exploited in the next 30 days, re-scored daily: a prediction, not evidence. \"Top 1%\" means the score is higher than that of 99% of scored vulnerabilities. Click a column heading to sort." : "Click a column heading to sort." });
        if (d.recent.length) {
          Charts.renderTable(p3.body, { rows: withEpss(d.recent), initialSort: { key: "kev_added", dir: -1 }, caption: "Latest vulnerabilities added to CISA's exploited list", columns: [
            { key: "cve", label: "CVE", cls: "nowrap", render: (r) => (r.url ? App.extLink(r.url, r.cve) : r.cve) },
            { key: "name", label: "Vulnerability", render: (r) => h("span", {}, r.name || "", h("small", { class: "muted", text: ` ${[r.vendor, r.product].filter(Boolean).join(": ")}` })) },
            { key: "kev_added", label: "Added", fmt: fmt.date, cls: "nowrap" },
            // CISA's "Unknown" means no use in ransomware is recorded, not missing data: say "Not known"
            { key: "ransomware", label: "Known ransomware use", render: (r) => (r.ransomware ? h("span", { class: `tag ${r.ransomware === "Known" ? "kev" : ""}`, text: r.ransomware === "Known" ? "Yes" : "Not known" }) : "\u2014") },
            ...(scored ? [epssCol] : [])] });
          if (scored) p3.el.querySelector(".panel-inner").appendChild(epssSource(d.epss));
          else p3.el.querySelector(".panel-inner").appendChild(h("p", { class: "note" }, "Exploit probabilities (EPSS) are not in this build; see ", link("sources", "", {}, "Sources & pipeline"), "."));
        } else emptyIn(p3, whyEmpty(cards["cisa-kev"], "additions"), cards["cisa-kev"]);
      }
      // ---- government advisories (all of them: there are only a few dozen)
      const adv = await App.api("/crime/advisories").catch(() => null);
      if (!adv || !adv.loaded["cisa-stopransomware"]) { notLoaded(grid, "CISA #StopRansomware advisories"); return; }
      const linked = adv.rows.filter((r) => r.actor_ids.length).length;
      const pa = box(c, grid, { title: "CISA #StopRansomware advisories", sources: ["cisa-stopransomware"],
        take: `${fmt.int(adv.total)} advisories, ${fmt.int(linked)} of them linked to a group on this dashboard.`,
        caveat: adv.caveats[0] });
      Charts.renderTable(pa.body, { rows: adv.rows.map((r) => ({ ...r, groups: r.actors.map((x) => x.name).join(", ") })), initialSort: { key: "released", dir: -1 }, caption: "CISA #StopRansomware advisories", columns: [
        { key: "code", label: "Advisory", cls: "nowrap", render: (r) => App.extLink(r.url, r.code) },
        { key: "title", label: "Title" }, { key: "released", label: "Released", fmt: fmt.date, cls: "nowrap" },
        { key: "updated", label: "Updated", cls: "nowrap", render: (r) => (r.updated && r.updated !== r.released ? fmt.date(r.updated) : "—") },
        { key: "groups", label: "Group", render: (r) => (r.actors.length ? h("span", {}, r.actors.flatMap((x, i) => (i ? [", ", actorLink(x.id, x.name)] : [actorLink(x.id, x.name)]))) : h("span", { class: "muted", text: "no single group" })) }] });
    },

    // ================================================================ official records vs leak sites
    async matches(ctx) {
      const { data: d, grid, cards, sum } = ctx;
      const c = { cards, sum };
      grid.appendChild(h("div", { class: "callout span-12", role: "note" }, h("span", {}, h("b", { text: "Possible matches, not confirmations. " }),
        "Same organisation name and dates within a year: check before relying on it. Names collide, and a leak-site claim is a criminal group's statement, not a confirmed breach.")));
      if (!d.loaded.crime_org_matches) { notLoaded(grid, "Matches between official records and leak-site claims"); return; }
      const by = d.by_dataset.map((x) => `${fmt.int(x.matches)} with ${officialLabel(x.dataset)}`);
      const p = box(c, grid, { title: "Possible matches in your window", sources: d.sources,
        take: d.total ? `${fmt.int(d.total)} leak-site claims in your window may match an official record: ${by.join(", ")}.` : "No possible matches in this window.",
        caveat: "The match is by organisation name and date only. A hospital group with a common name can match the wrong claim; a company can be breached twice." });
      const scroll = h("div", { class: "scroll" });
      p.body.appendChild(scroll);
      if (d.rows.length) Charts.renderTable(scroll, { rows: d.rows, initialSort: { key: "claim_date", dir: -1 }, caption: "Possible matches between official records and leak-site claims", columns: [
        { key: "record_name", label: "Official record", render: (r) => h("span", {}, r.record_name, h("small", { class: "muted", text: ` ${officialLabel(r.dataset)}, ${fmt.date(r.record_date)}` })) },
        { key: "victim_title", label: "Leak-site claim", render: (r) => h("span", {}, (App.victimName || String)(r.victim_title), h("small", { class: "muted", text: ` ${fmt.date(r.claim_date)}` })) },
        { key: "actor_name", label: "Group", render: (r) => actorLink(r.actor_id, r.actor_name) },
        { key: "days_apart", label: "Claim vs record", align: "r", render: (r) => (r.days_apart == null ? "—" : r.days_apart === 0 ? "same day" : `${Math.abs(r.days_apart)} days ${r.days_apart > 0 ? "after" : "before"}`) }] });
      else emptyIn(p, "No possible matches in this window.");
    },

    // ================================================================ sources
    async sources(ctx) {
      const { sum, grid } = ctx;
      const p = Charts.panel(grid, { title: "Datasets", collapsible: false,
        note: "Every dataset on this page, what it is and is not, how much is loaded and where it shows up. Full provenance (file hashes, upstream addresses) is on the Sources & pipeline page." });
      const list = h("div", { class: "srccards" });
      p.body.appendChild(list);
      for (const s of sum.cards) {
        const tab = s.tab && TABS.find((t) => t[0] === s.tab);
        list.appendChild(h("article", { class: "srccard" },
          h("h3", { text: s.title }),
          h("p", { class: "muted" }, s.publisher || "", s.homepage ? [", ", App.extLink(s.homepage, "Homepage", { label: `${s.title} homepage` })] : null),
          h("p", {}, s.what_it_is || (s.layer === "leak-site" ? "Claims posted on ransomware groups' leak sites, as collected by crawlers." : "")),
          h("dl", { class: "side-dl" },
            h("dt", { text: "Licence" }), h("dd", {}, s.license_url ? App.extLink(s.license_url, s.license || "terms") : (s.license || "not stated"),
              s.noncommercial ? h("span", { class: "tag", text: "non-commercial use only" }) : null),
            h("dt", { text: "Loaded" }), s.loaded ? h("dd", { text: `${fmt.int(s.rows)} ${s.unit}` }) : h("dd", {}, s.status_text || (s.opt_in ? "Not included in this build" : "Not loaded yet"), ". ", whyLink()),
            h("dt", { text: "Covers" }), h("dd", { text: s.first ? `${looseDate(s.first)} to ${looseDate(s.last)}` : "—" }),
            h("dt", { text: "Retrieved" }), h("dd", { text: s.retrieved_at ? fmt.date(s.retrieved_at) : "—" }),
            h("dt", { text: "Crime types" }), h("dd", { text: s.families.map((f) => (sum.coverage.families.find((x) => x.id === f) || {}).label || f).join(", ") || "—" }),
            tab ? [h("dt", { text: "Shown on" }), h("dd", {}, link("crime", tab[0], {}, tab[1]))] : null),
          s.caveats.length ? h("div", {}, h("h4", { text: "What it is not" }), h("ul", { class: "plain" }, s.caveats.map((x) => h("li", { text: x })))) : null));
      }
    },
  };
})();
