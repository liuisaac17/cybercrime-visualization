// News & clusters: what is being reported about cybercrime in the window. Every article, research post, social post,
// LinkedIn article and ThreatCluster digest about one event is grouped into a story (backend/app/stories.py), so
// "how big was it" reads as outlets and documents rather than as a pile of near-duplicate headlines.
//   #/news                      the window: coverage over time, top stories, categories, groups, outlets, latest items
//   #/news/story:<id>           one story: every member document, its outlets, entities and how it was grouped
// Filters (type, category, actor, q, sort) live in the URL like the window, so a link reproduces the view.
App.pages.news = (() => {
  const TYPES = [   // stack order = validated palette order (see app.css --s-*)
    { key: "news", label: "News articles", short: "News", color: "var(--s-news)" },
    { key: "research", label: "Research blogs & advisories", short: "Research", color: "var(--s-research)" },
    { key: "social", label: "Social posts", short: "Social", color: "var(--s-social)" },
    { key: "linkedin", label: "LinkedIn", short: "LinkedIn", color: "var(--s-linkedin)" },
    { key: "digest", label: "ThreatCluster digests", short: "Digest", color: "var(--s-digest)" },
  ];
  const TYPE = Object.fromEntries(TYPES.map((t) => [t.key, t]));
  // source types with at least one document in the database (until a feed of that kind returns something, its
  // type is left out of the filter and the chart instead of showing as an empty "(0)")
  const haveType = (k) => !!((App.meta && App.meta.news && App.meta.news.last_by_type) || {})[k];
  const csv = (v) => (v ? String(v).split(",").map((x) => x.trim()).filter(Boolean) : []);
  const typeChip = (t, text) => App.h("span", { class: `stype ${t}` }, App.h("i", { "aria-hidden": "true" }), text ?? TYPE[t]?.short ?? t);

  async function render(main, st) {
    if (st.rest && st.rest.startsWith("story:")) return renderStory(main, st);
    const { h, fmt, api, win, href } = App;
    const p = st.params;
    const filt = { type: p.type, category: p.category, actor: p.actor, q: p.q };
    const sort = p.sort || "score";
    const [sm, feeds, fx] = await Promise.all([api("/news/summary", { ...win(), ...filt }), api("/news/feeds"), api("/news/facets", { ...win(), ...filt })]);
    main.replaceChildren();
    const t = sm.totals;
    const ch = fmt.change(t.stories, t.prior_stories, t.prior_comparable);
    App.head(main, "Cybercrime in the news",
      t.stories
        ? `${fmt.plural(t.stories, "story", "stories")} from ${fmt.plural(t.outlets, "outlet")} in the window, grouped from ${fmt.plural(t.documents, "article, post and digest", "articles, posts and digests")}.`
          + (ch && ch.c != null ? ` That is ${ch.c > 0 ? "up" : "down"} ${Math.abs(ch.c * 100).toFixed(0)}% on the ${fmt.int(fmt.days(sm.prior.start, sm.prior.end))} days before.`
            : ch && ch.incomparable ? ` The ${fmt.int(fmt.days(sm.prior.start, sm.prior.end))} days before had ${fmt.int(t.prior_stories)}, but the sources changed in between (${t.prior_why_not}), so that is no trend.` : "")
        : sm.data.first && sm.end < sm.data.first
          ? `No stories in this window: news coverage starts on ${fmt.date(sm.data.first)}. The leak-site claims on the other pages go back further.`
          : sm.data.last && sm.start > sm.data.last
            ? `No stories in this window: the news so far ends on ${fmt.date(sm.data.last)}.`
            : "No stories in this window.");

    // where the data ends and whether the web feeds have run: the reason a window can be empty
    const ran = feeds.feeds.filter((f) => f.last_fetch);
    const ok = feeds.feeds.filter((f) => f.status === "ok" || f.status === "not-modified");
    const enabled = feeds.feeds.filter((f) => f.enabled);
    const lastFetch = ran.map((f) => f.last_fetch).sort().pop();
    const callout = h("div", { class: "callout", role: "note" });
    const latest = sm.data.last;
    if (!ran.length) {
      callout.append(h("span", {}, h("b", { text: "Web feeds have not been read yet. " }),
        `Stories here come from the ThreatCluster archive${latest ? `, which ends on ${fmt.date(latest)}` : ""}. The ${fmt.int(enabled.length)} news, research, social and LinkedIn feeds ${App.isPublic ? "were read when this copy was built" : "are read in the background every 30 minutes once the refresh is running"}. `,
        h("a", { href: href("sources", "", { show: "feeds" }), text: "Feed status" })));
    } else {
      callout.append(h("span", {}, h("b", { text: "Feeds. " }), `Feeds last read ${fmt.ago(lastFetch)}: ${fmt.int(ok.length)} of ${fmt.int(enabled.length)} answered. `,
        h("a", { href: href("sources", "", { show: "feeds" }), text: "Feed status" })));
    }
    // an empty window outside the news coverage (before it starts, or after the last item): one click to the news
    if (latest && !t.documents && (sm.end > latest || (sm.data.first && sm.end < sm.data.first))) {
      const s0 = new Date(Date.parse(latest) - 89 * 864e5).toISOString().slice(0, 10);
      callout.append(h("button", { class: "btn small", type: "button", text: "Show the latest 90 days of news",
        onclick: () => App.setWindow(s0 < App.meta.first ? App.meta.first : s0, latest) }));
    }
    main.appendChild(callout);

    // filters: one row above everything they change
    main.appendChild(filterBar(fx, filt));

    const facts = h("dl", { class: "facts" },
      fact(fmt.int(t.stories), "stories", ch ? h("span", { class: ch.cls, text: ch.c != null ? ` (${ch.text} on the previous period)` : ` (previous period: ${fmt.int(t.prior_stories)})` }) : null),
      fact(fmt.int(t.multi_source), "reported by two or more outlets"),
      fact(fmt.int(t.documents), "documents"),
      fact(fmt.int(t.outlets), "outlets"),
      sm.actors[0] ? fact(h("a", { href: href("actors", sm.actors[0].id), text: sm.actors[0].name }), `most covered group (${fmt.plural(sm.actors[0].stories, "story", "stories")})`) : null);
    main.appendChild(facts);

    const grid = h("div", { class: "grid" });
    main.appendChild(grid);
    const tset = csv(filt.type);
    const series = TYPES.filter((x) => tset.length ? tset.includes(x.key) : haveType(x.key));

    const p1 = Charts.panel(grid, { title: "Coverage over time",
      note: `${sm.series.granularity === "month" ? "Monthly" : sm.series.granularity === "week" ? "Weekly" : "Daily"} documents by source type, on the day each was published. A ThreatCluster digest is one document standing for every outlet it groups. Click a bar to narrow the window to it.`,
      table: () => ({ columns: [{ key: "t", label: "Period" }, ...series.map((x) => ({ key: x.key, label: x.label, align: "r", fmt: fmt.int })),
        { key: "total", label: "Total", align: "r", fmt: fmt.int }],
        rows: sm.series.buckets.map((b) => ({ t: b.t, total: b.total, ...b.by_type })), initialSort: { key: "t", dir: 1 } }) });
    Charts.stackBars(p1.body, sm.series.buckets, { series, granularity: sm.series.granularity, end: sm.end,
      onPick: (s, e) => App.setWindow(s < App.meta.first ? App.meta.first : s, e > App.meta.last ? App.meta.last : e) });

    // top stories (left) + what they are about (right)
    const left = h("div", { class: "span-8 stack" }), right = h("div", { class: "span-4 stack" });
    grid.append(left, right);
    const ps = Charts.panel(left, { title: "Top stories", collapsible: false,
      note: "Ranked by how widely each story was covered: distinct outlets first, then documents and source types, with ransomware, extortion and breaches ahead of lighter categories on ties." });
    await storyList(ps.body, { ...win(), ...filt }, sort);

    const pc = Charts.panel(right, { title: "What the stories are about",
      note: "Stories per category (a story can be in several). The figure on the right is the change on the previous period of the same length. Click one to filter.",
      table: () => ({ columns: [{ key: "label", label: "Category" }, { key: "stories", label: "Stories", align: "r", fmt: fmt.int },
        { key: "prior", label: "Previous period", align: "r", fmt: fmt.int }], rows: sm.categories }) });
    Charts.hbars(pc.body, sm.categories.map((c) => ({ ...c, name: c.label, value: c.stories })), {
      href: (r) => href("news", "", { ...filt, category: csv(filt.category).length === 1 && filt.category === r.id ? null : r.id, sort: p.sort }),
      sub: (r) => { const c = fmt.change(r.stories, r.prior, t.prior_comparable); return c ? h("small", { class: c.cls, text: c.text }) : null; } });

    const pa = Charts.panel(right, { title: "Groups in the news",
      note: "Ransomware and threat groups named in the most stories. Opens the group's profile.",
      table: () => ({ columns: [{ key: "name", label: "Group" }, { key: "stories", label: "Stories", align: "r", fmt: fmt.int },
        { key: "prior", label: "Previous period", align: "r", fmt: fmt.int }], rows: sm.actors }) });
    Charts.hbars(pa.body, sm.actors.slice(0, 12).map((a) => ({ ...a, value: a.stories })), { kind: "actor", href: (r) => href("actors", r.id) });

    const po = Charts.panel(right, { title: "Outlets", open: false,
      note: "Who published the documents in the window. For digests, every outlet ThreatCluster grouped into them." });
    Charts.renderTable(po.body, { rows: sm.outlets.slice(0, 20).map((o) => ({ ...o, types: Object.keys(o.by_type) })), initialSort: { key: "documents", dir: -1 },
      columns: [{ key: "name", label: "Outlet" }, { key: "documents", label: "Documents", align: "r", fmt: fmt.int },
        { key: "types", label: "As", render: (o) => h("span", { class: "chips" }, o.types.map((x) => typeChip(x))) }] });

    // the documents themselves
    const pl = Charts.panel(grid, { title: "Latest articles and posts", open: false,
      note: "Every document in the window, newest first, with the story it was grouped into. Dates marked ≈ are when the item was first seen (the source gave none)." });
    await articleList(pl.body, { ...win(), ...filt });
  }

  function fact(value, label, extra) {
    const { h } = App;
    return h("div", {}, h("dt", { class: "sr-only", text: label }), h("dd", {}, h("b", {}, value), h("span", { text: ` ${label}` }), extra || null));
  }

  // The filter pill (facets.js). Ticking does not re-render the page, which would close the popover under the reader's hand:
  // it asks /news/facets what each option would leave and what the result would be, and the popover's last button says so
  // ("Show 132 stories"). Pressing it, or closing the popover with the ticks changed, applies them (a new URL).
  function filterBar(fx, filt) {
    const { h, fmt } = App;
    const bar = h("form", { class: "filters", role: "search", "aria-label": "Filter stories", onsubmit: (e) => { e.preventDefault(); apply(); } });
    const applied = { type: csv(filt.type), category: csv(filt.category), actor: csv(filt.actor) };
    const q = h("input", { id: "nf-q", type: "search", value: filt.q || "", placeholder: "Words in the headline or summary", maxlength: 100 });
    let fac = null, total = fx.total, seq = 0;
    const toFacets = (list) => list.map((f) => ({ key: f.key, label: f.label, values: f.values.map((v) => ({ v: v.v, n: v.n,
      label: f.key === "type" ? (TYPE[v.v] || {}).label || v.label : v.label, color: f.key === "type" && TYPE[v.v] ? TYPE[v.v].color : undefined })) }));
    const params = (sel) => Object.fromEntries(["type", "category", "actor"].map((k) => [k, sel[k] && sel[k].size ? [...sel[k]].join(",") : null]));
    const same = (sel) => ["type", "category", "actor"].every((k) => { const a = applied[k], b = sel[k] || new Set(); return a.length === b.size && a.every((x) => b.has(x)); });
    const apply = () => {
      const sel = fac.selected();
      App.go("news", "", { ...App.state.params, ...params(sel), q: q.value.trim() || null });
    };
    fac = App.Facets.mount({ id: "news-filter", label: "Filter stories", facets: toFacets(fx.facets), selected: applied, findAbove: 12,
      onChange: async (sel) => {
        const my = ++seq;
        try {
          const r = await App.api("/news/facets", { ...App.win(), ...params(sel), q: q.value.trim() || null }, { track: false });
          if (my !== seq) return;
          total = r.total;
          fac.setFacets(toFacets(r.facets));
        } catch (e) { if (e.name === "AbortError" || my !== seq) return; total = null; }
        fac.refreshFooter();
      },
      onClose: () => { if (!same(fac.selected())) apply(); },
      footer: () => (total == null ? "" : h("button", { class: "btn", type: "button", disabled: total === 0, onclick: apply,
        text: total === 0 ? "No stories match" : `Show ${fmt.plural(total, "story", "stories")}` })) });
    bar.append(
      h("div", { class: "field bub-anchor" }, fac.wrap, fac.pop),
      h("div", { class: "field grow" }, h("label", { for: "nf-q", text: "Search" }), q),
      h("button", { class: "btn", type: "submit", text: "Apply" }));
    if (filt.type || filt.category || filt.actor || filt.q) {
      bar.appendChild(h("button", { class: "btn secondary", type: "button", text: "Clear filters",
        onclick: () => App.go("news", "", { sort: App.state.params.sort }) }));
    }
    return bar;
  }

  async function storyList(box, params, sort) {
    const { h, fmt, api } = App;
    const top = h("div", { class: "tablebar" });
    const sortSel = h("select", { id: "nf-sort", "aria-label": "Order stories by" },
      [["score", "Most covered"], ["recent", "Most recent"], ["coverage", "Most outlets"]].map(([v, l]) => h("option", { value: v, text: l, selected: sort === v })));
    sortSel.addEventListener("change", () => App.go("news", "", { ...App.state.params, sort: sortSel.value === "score" ? null : sortSel.value }));
    const count = h("span", { class: "muted", role: "status" });
    top.append(h("label", { for: "nf-sort", text: "Order" }), sortSel, count);
    const list = h("ol", { class: "stories" });
    const pager = h("div", { class: "pager" });
    box.append(top, list, pager);
    let offset = 0;
    const N = 12;
    const load = async () => {
      const res = await api("/news/stories", { ...params, sort, limit: N, offset });
      count.textContent = `${fmt.plural(res.total, "story", "stories")}`;
      list.replaceChildren(...res.rows.map((s, i) => storyCard(s, offset + i + 1)));
      list.setAttribute("start", String(offset + 1));
      if (!res.rows.length) list.appendChild(h("li", { class: "empty", text: "No stories match. Widen the window or clear a filter." }));
      pager.replaceChildren(
        h("button", { class: "btn secondary small", type: "button", disabled: offset === 0, onclick: () => { offset = Math.max(0, offset - N); load().then(() => list.firstElementChild?.querySelector("a")?.focus()); }, text: "Previous" }),
        h("span", { text: `${fmt.int(res.total ? offset + 1 : 0)}–${fmt.int(Math.min(offset + N, res.total))} of ${fmt.int(res.total)}` }),
        h("button", { class: "btn small", type: "button", disabled: offset + N >= res.total, onclick: () => { offset += N; load().then(() => list.firstElementChild?.querySelector("a")?.focus()); }, text: "Next" }));
    };
    await load();
  }

  // "52 outlets, 1 document" read as a contradiction: a ThreatCluster digest is one document that names every outlet it grouped,
  // so when outlets outnumber documents say where the outlets came from (counts are the server's: s.outlets, s.docs, s.kinds.digest)
  function reach(s) {
    const { fmt } = App, dig = (s.kinds && s.kinds.digest) || 0;
    if (dig && s.outlets > s.docs) {
      const digs = fmt.plural(dig, "ThreatCluster digest", "ThreatCluster digests");
      return dig >= s.docs ? `${fmt.plural(s.outlets, "outlet")}, via ${digs}`
        : `${fmt.plural(s.outlets, "outlet")} in ${fmt.plural(s.docs, "document")}, ${digs} among them`;
    }
    return `${fmt.plural(s.outlets, "outlet")}, ${fmt.plural(s.docs, "document")}`;
  }

  function storyCard(s, rank) {
    const { h, fmt, href } = App;
    const dates = s.first_seen === s.last_seen ? fmt.date(s.first_seen) : `${fmt.date(s.first_seen)} to ${fmt.date(s.last_seen)}`;
    const types = TYPES.filter((x) => s.kinds[x.key]);
    return h("li", { class: "story" },
      h("div", { class: "rank", "aria-hidden": "true", text: String(rank) }),
      h("div", { class: "story-body" },
        h("h3", {}, h("a", { href: href("news", s.id), text: s.title })),
        h("p", { class: "story-meta" },
          h("time", { datetime: s.first_seen, text: dates }), ", ",
          h("span", { text: reach(s) }), " ",
          h("span", { class: "chips" }, types.map((x) => typeChip(x.key, `${x.short} ${s.kinds[x.key]}`)))),
        s.summary ? h("p", { class: "story-sum", text: s.summary }) : null,
        h("p", { class: "story-tags" },
          ...s.categories.slice(0, 4).map((c) => h("a", { class: "tag", href: href("news", "", { ...App.state.params, category: c.id }), text: c.label })),
          ...s.actors.slice(0, 4).map((a) => h("a", { class: "tag actor", href: href("actors", a.id) }, App.kindChip("actor", a.name))),
          ...s.cves.slice(0, 3).map((c) => h("a", { class: "tag mono", href: href("graph", "", { node: `cve:${c}` }), text: c })))));
  }

  async function articleList(box, params) {
    const { h, fmt, api, href } = App;
    const tbl = h("div", { class: "scroll" });
    const pager = h("div", { class: "pager" });
    box.append(tbl, pager);
    let offset = 0;
    const N = 50;
    const load = async () => {
      const res = await api("/news/articles", { ...params, limit: N, offset });
      tbl.replaceChildren();
      Charts.renderTable(tbl, { sortable: false, rows: res.rows, caption: "Documents in the window, newest first", columns: [
        { key: "date", label: "Date", cls: "nowrap", render: (d) => (d.estimated ? "≈ " : "") + fmt.date(d.date) },
        { key: "title", label: "Headline", render: (d) => d.url ? App.extLink(d.url, d.title, { dead: d.link_dead }) : d.title },
        { key: "outlet", label: "Outlet", render: (d) => [d.outlet, d.author && d.type !== "digest" ? h("span", { class: "muted", text: `, ${d.author}` }) : null].filter(Boolean) },
        { key: "type", label: "Source", render: (d) => typeChip(d.type) },
        { key: "story", label: "Story", render: (d) => d.story ? h("a", { href: href("news", d.story), text: d.story_title === d.title ? "Open story" : d.story_title }) : "" }] });
      pager.replaceChildren(
        h("button", { class: "btn secondary small", type: "button", disabled: offset === 0, onclick: () => { offset = Math.max(0, offset - N); load(); }, text: "Newer" }),
        h("span", { text: `${fmt.int(res.total ? offset + 1 : 0)}–${fmt.int(Math.min(offset + N, res.total))} of ${fmt.int(res.total)}` }),
        h("button", { class: "btn small", type: "button", disabled: offset + N >= res.total, onclick: () => { offset += N; load(); }, text: "Older" }));
    };
    await load();
  }

  // ---------------------------------------------------------------- one story
  async function renderStory(main, st) {
    const { h, fmt, api, href } = App;
    const s = await api(`/news/stories/${encodeURIComponent(st.rest)}`);
    main.replaceChildren();
    main.appendChild(h("p", { class: "crumbs" }, h("a", { href: href("news", "", {}), text: "News & clusters" }), h("span", { "aria-hidden": "true", text: " / " }), "Story"));
    App.head(main, s.title, null);
    if (s.summary) main.appendChild(h("p", { class: "sub story-lead", text: s.summary }));
    const outside = s.last_seen < App.state.start || s.first_seen > App.state.end;
    const facts = h("dl", { class: "facts" },
      fact(fmt.int(s.outlets), s.outlets === 1 ? "outlet" : "outlets"),
      fact(fmt.int(s.docs), s.docs === 1 ? "document" : "documents"),
      fact(fmt.int(fmt.days(s.first_seen, s.last_seen)), fmt.days(s.first_seen, s.last_seen) === 1 ? "day of coverage" : "days of coverage"),
      fact(h("span", { class: "chips" }, TYPES.filter((x) => s.kinds[x.key]).map((x) => typeChip(x.key, `${x.short} ${s.kinds[x.key]}`))), ""));
    main.appendChild(facts);
    if ((s.kinds && s.kinds.digest) && s.outlets > s.docs) main.appendChild(h("p", { class: "note", text: `${fmt.int(s.outlets)} outlets: ThreatCluster's digest lists the outlets that reported the story, so there are more outlets than documents here.` }));
    if (outside) main.appendChild(h("div", { class: "callout", role: "note" }, h("span", {}, h("b", { text: "Note. " }), "This story is outside the current time window."),
      h("button", { class: "btn small", type: "button", text: "Move the window to it", onclick: () => App.setWindow(
        new Date(Date.parse(s.first_seen) - 14 * 864e5).toISOString().slice(0, 10) < App.meta.first ? App.meta.first : new Date(Date.parse(s.first_seen) - 14 * 864e5).toISOString().slice(0, 10),
        new Date(Date.parse(s.last_seen) + 14 * 864e5).toISOString().slice(0, 10) > App.meta.last ? App.meta.last : new Date(Date.parse(s.last_seen) + 14 * 864e5).toISOString().slice(0, 10)) })));

    const grid = h("div", { class: "grid" });
    main.appendChild(grid);
    const pm = Charts.panel(grid, { title: `Who reported it (${fmt.int(s.members.length)})`, span: 8, collapsible: false,
      note: "Every document grouped into this story, in the order they appeared. 'Joined at' is the title similarity that put it here (the first document founded the story). Open one to see what was extracted from its text." });
    const ul = h("ol", { class: "members-list" });
    for (const m of s.members) {
      ul.appendChild(h("li", {},
        h("p", { class: "m-head" }, typeChip(m.type), " ",
          h("time", { datetime: m.date, text: (m.estimated ? "≈ " : "") + fmt.date(m.date) }), ", ",
          h("span", { text: m.type === "digest" ? `ThreatCluster, grouping ${fmt.plural(m.outlets.length, "outlet")}` : (m.outlet || "") }),
          m.author && m.type !== "digest" ? h("span", { class: "muted", text: `, ${m.author}` }) : null,
          h("span", { class: "muted", text: m.similarity >= 1 ? ", founded the story" : `, joined at ${(m.similarity || 0).toFixed(2)}` })),
        h("p", { class: "m-title" }, m.url ? App.extLink(m.url, m.title, { dead: m.link_dead }) : m.title),
        m.excerpt && m.excerpt !== m.title ? h("p", { class: "m-ex", text: m.excerpt }) : null,
        h("p", {}, h("button", { class: "toggle", type: "button", text: "What was extracted", "aria-label": `Show what was extracted from: ${m.title}`, onclick: () => showDocId(m.id) }))));
    }
    pm.body.appendChild(ul);

    const side = h("div", { class: "span-4 stack" });
    grid.appendChild(side);
    const pe = Charts.panel(side, { title: "What it names", collapsible: false });
    const dl = h("dl", { class: "side-dl" });
    const row = (k, v) => { if (v && (!Array.isArray(v) || v.length)) dl.append(h("dt", { text: k }), h("dd", {}, v)); };
    row("Categories", h("span", { class: "chips" }, s.categories.map((c) => h("a", { class: "tag", href: href("news", "", { category: c.id }), text: c.label }))));
    row("Groups", s.actors.length ? h("span", { class: "chips" }, s.actors.map((a) => h("a", { class: "tag actor", href: href("actors", a.id) }, App.kindChip("actor", a.name)))) : null);
    row("CVEs", s.cves.length ? h("span", { class: "chips" }, s.cves.map((c) => h("a", { class: "tag mono", href: href("graph", "", { node: `cve:${c}` }), text: c }))) : null);
    row("Countries", s.countries.length ? s.countries.join(", ") : null);
    pe.body.appendChild(dl.children.length ? dl : h("p", { class: "empty", text: "Nothing the extractor recognises." }));
    if (s.by_day.length > 1) {
      const pd = Charts.panel(side, { title: "Documents per day",
        table: () => ({ columns: [{ key: "date", label: "Day", fmt: fmt.date }, { key: "documents", label: "Documents", align: "r", fmt: fmt.int }], rows: s.by_day, initialSort: { key: "date", dir: 1 } }) });
      Charts.hbars(pd.body, s.by_day.map((d) => ({ name: fmt.date(d.date), value: d.documents })));
    }
    // the stored list stops at 300 names; the count above it is the full one
    const nOut = Math.max(s.outlets || 0, s.outlet_names.length);
    const po = Charts.panel(side, { title: `Outlets (${fmt.int(nOut)})`, open: s.outlet_names.length <= 20,
      note: nOut > s.outlet_names.length ? `The first ${fmt.int(s.outlet_names.length)} are listed.` : undefined });
    po.body.appendChild(h("p", { class: "outlets", text: s.outlet_names.join(", ") || "—" }));
  }

  return { render, TYPES, typeChip, storyCard };
})();
