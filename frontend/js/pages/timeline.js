// Timeline: every dated thing on one axis. Claims as bars; news, IoC reports, newly exploited CVEs
// (CISA KEV) and payments as marks in their own lanes. Pick an actor to see only what touches it.
App.pages.timeline = {
  async render(main, st) {
    const { h, fmt, api, win, href, tip } = App;
    const actor = st.params.actor || null;
    const [tl, prof] = await Promise.all([api("/timeline", { ...win(), actor }), actor ? api(`/actors/${actor}`, win()) : null]);
    main.replaceChildren();
    const title = actor ? `Everything dated about ${prof.name}` : "Everything dated, all groups";
    App.head(main, title, actor
      ? "Its leak-site claims, the news and malware reports that name it, CVEs it is reported to exploit (when CISA added them to KEV), and payments into wallets attributed to it."
      : "Leak-site claims, cybercrime news stories (each story once, on the day it was first reported), malware IoC reports, CVEs CISA flags as used in ransomware campaigns (on the day they were added to KEV), and payments into known ransom wallets.");

    // actor picker (v21: App.Combobox: keyboard operable, an exact typed name is accepted, the label is visible)
    const picker = h("div", { class: "picker" });
    const inp = h("input", { type: "text", id: "tl-group", maxlength: 100, placeholder: "Type a group name" });
    const gcb = App.Combobox.mount({ input: inp, label: "Group", minChars: 2, delay: 200,
      noMatch: (q) => `No group is called \u201c${q}\u201d. Check the spelling or pick one of the suggestions.`,
      fetch: async (q) => (await api("/actors", { ...win(), q })).rows.slice(0, 12).map((a) => ({ id: a.id, label: a.name, kind: a.kind === "threat-group" ? "group" : "actor", detail: `${fmt.int(a.claims)} in window` })),
      onPick: (o) => App.go("timeline", "", { actor: o.id }) });
    if (actor) gcb.set({ id: actor, label: prof.name, kind: "actor" });
    picker.append(...[h("div", { class: "cbx-field" }, h("label", { for: "tl-group", text: "Group" }), gcb.wrap),
      actor ? h("button", { class: "btn secondary", type: "button", text: "All groups", onclick: () => App.go("timeline", "", {}) }) : null,
      actor ? h("a", { href: href("actors", actor), text: `${prof.name} profile` }) : null].filter(Boolean));
    main.appendChild(picker);

    const open = (e) => { if (e.story) App.go("news", e.story); else if (App.safeUrl(e.url)) window.open(App.safeUrl(e.url), "_blank", "noopener,noreferrer"); };
    const lanes = [
      { key: "news", label: "News stories", kind: "report", note: actor ? "stories naming it" : "story clusters, first report" },
      { key: "ioc_reports", label: "IoC reports", kind: "indicator", note: "malware-analysis reports" },
      { key: "kev", label: "Exploited CVEs", kind: "cve", note: "added to CISA KEV" },
      { key: "payments", label: "Payments", kind: "wallet", note: "into attributed wallets" },
      { key: "official", label: "Official records", kind: "official", note: actor ? "SEC 8-K filings naming it" : "SEC 8-K Item 1.05, largest HHS breaches" },
    ];
    const panel = h("section", { class: "panel" });
    main.appendChild(panel);
    panel.appendChild(h("ul", { class: "legend", "aria-label": "Lanes" }, h("li", {}, App.kindChip("victim", "Claims per period")),
      ...lanes.map((l) => h("li", {}, App.kindChip(l.kind, `${l.label} (${fmt.int(l.key === "news" && tl.news_total != null ? tl.news_total : (tl.lanes[l.key] || []).length)})`)))));
    const box = h("div", { class: "chart lanes" });
    panel.appendChild(box);
    const W = box.clientWidth || 900, narrow = W < 640, L = narrow ? 4 : Math.min(150, W * 0.2);
    const claimH = 130, laneH = 52, top = 18;
    const H = top + claimH + lanes.length * laneH + 24;
    const svg = d3.select(box).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "group").attr("aria-label", `${title}. Each lane of marks is one Tab stop, and the arrow keys move along it; the list below has every event.`);
    const x = d3.scaleUtc([new Date(tl.start + "T00:00:00Z"), new Date(Date.parse(tl.end) + 864e5)], [L, W - 8]);
    // claims lane
    const cb = tl.lanes.claims.buckets;
    const g = tl.lanes.claims.granularity;
    const nextT = (s) => { const d = new Date((s.length === 7 ? s + "-01" : s) + "T00:00:00Z");
      if (g === "month") d.setUTCMonth(d.getUTCMonth() + 1); else d.setUTCDate(d.getUTCDate() + (g === "week" ? 7 : 1)); return d; };
    const y = d3.scaleLinear([0, d3.max(cb, (b) => b.claims) || 1], [top + claimH - 4, top + 8]);
    if (!narrow) svg.append("text").attr("class", "lane-label").attr("x", 0).attr("y", top + 16).text("Claims");
    if (!narrow) svg.append("text").attr("x", 0).attr("y", top + 32).attr("font-size", 11).attr("fill", "var(--muted)").text(`per ${g}, max ${fmt.int(d3.max(cb, (b) => b.claims) || 0)}`);
    svg.append("line").attr("x1", L).attr("x2", W - 8).attr("y1", y(0)).attr("y2", y(0)).attr("stroke", "var(--axis)");
    svg.append("g").selectAll("rect").data(cb).join("rect")
      .attr("x", (b) => x(new Date((b.t.length === 7 ? b.t + "-01" : b.t) + "T00:00:00Z")) + 0.5)
      .attr("width", (b) => Math.max(1, x(nextT(b.t)) - x(new Date((b.t.length === 7 ? b.t + "-01" : b.t) + "T00:00:00Z")) - 1.5))
      .attr("y", (b) => y(b.claims)).attr("height", (b) => y(0) - y(b.claims)).attr("class", "mk").attr("fill", "var(--k-victim)").attr("rx", 1)
      .on("pointerenter", (evt, b) => tip.show(evt, g === "month" ? fmt.month(b.t) : g === "week" ? `Week of ${fmt.date(b.t)}` : fmt.date(b.t), `${fmt.int(b.claims)} claims`))
      .on("pointerleave", tip.hide);
    // event lanes: marks stack upward when several fall on the same pixel column
    // same shapes as the legend chips and the graph: report bar, indicator diamond, CVE hexagon, wallet triangle
    const hexagon = { draw(ctx, size) { const r = Math.sqrt(size / 2.6); for (let i = 0; i < 6; i++) {
      const a = Math.PI / 3 * i; i ? ctx.lineTo(r * Math.cos(a), r * Math.sin(a)) : ctx.moveTo(r, 0); } ctx.closePath(); } };
    const bar = { draw(ctx, size) { const w = Math.sqrt(size) * 0.7, hh = w * 1.45; ctx.rect(-w / 2, -hh / 2, w, hh); } };
    const shapes = { report: bar, indicator: d3.symbolDiamond, cve: hexagon, wallet: d3.symbolTriangle, official: d3.symbolSquare };
    lanes.forEach((l, i) => {
      const y0 = top + claimH + i * laneH;
      svg.append("line").attr("x1", L).attr("x2", W - 8).attr("y1", y0 + laneH - 8).attr("y2", y0 + laneH - 8).attr("stroke", "var(--grid)");
      svg.append("text").attr("class", "lane-label").attr("x", narrow ? L : 0).attr("y", y0 + (narrow ? 14 : 20)).text(l.label);
      if (!narrow && !(l.key === "news" && tl.news_buckets)) svg.append("text").attr("x", 0).attr("y", y0 + 35).attr("font-size", 11).attr("fill", "var(--muted)").text(l.note);
      const evs = tl.lanes[l.key] || [];
      if (l.key === "news" && tl.news_buckets) {
        // many stories: how many per period (like the claims lane above), not thousands of overlapping marks
        const nb = tl.news_buckets, nmax = d3.max(nb, (b) => b.stories) || 1;
        const ny = d3.scaleLinear([0, nmax], [y0 + laneH - 9, y0 + 6]);
        svg.append("g").selectAll("rect").data(nb.filter((b) => b.stories)).join("rect")
          .attr("x", (b) => x(new Date((b.t.length === 7 ? b.t + "-01" : b.t) + "T00:00:00Z")) + 0.5)
          .attr("width", (b) => Math.max(1, x(nextT(b.t)) - x(new Date((b.t.length === 7 ? b.t + "-01" : b.t) + "T00:00:00Z")) - 1.5))
          .attr("y", (b) => ny(b.stories)).attr("height", (b) => ny(0) - ny(b.stories)).attr("class", "mk").attr("fill", "var(--k-report)").attr("rx", 1)
          .on("pointerenter", (evt, b) => tip.show(evt, g === "month" ? fmt.month(b.t) : g === "week" ? `Week of ${fmt.date(b.t)}` : fmt.date(b.t), `${fmt.int(b.stories)} news stories`))
          .on("pointerleave", tip.hide);
        if (!narrow) svg.append("text").attr("x", 0).attr("y", y0 + 35).attr("font-size", 11).attr("fill", "var(--muted)").text(`stories per ${g}, max ${fmt.int(nmax)}`);
        return;
      }
      const stack = new Map();
      const pts = evs.map((e) => {
        const px = Math.round(x(new Date(e.date + "T00:00:00Z")) / 5) * 5;
        const k = stack.get(px) || 0; stack.set(px, k + 1);
        return { e, px, py: y0 + laneH - 16 - Math.min(k, 4) * 7, over: k >= 4 };
      });
      const amt = l.key === "payments" ? d3.scaleSqrt([0, d3.max(evs, (e) => e.usd || 0) || 1], [30, 160]) : null;
      const lg = svg.append("g").attr("role", "group").attr("aria-label", `${l.label}: ${pts.length} marks. Tab enters the lane once; Left and Right arrow keys move between marks.`);
      lg.selectAll("path").data(pts).join("path").attr("class", "ev")
        .attr("d", (p) => d3.symbol(shapes[l.kind], amt ? amt(p.e.usd || 0) : 42)())
        .attr("transform", (p) => `translate(${p.px},${p.py})`).attr("fill", `var(--k-${l.kind})`)
        .attr("stroke", "var(--surface)").attr("stroke-width", 1).attr("tabindex", (p, i) => (i === 0 ? 0 : -1)).style("pointer-events", "none")
        .attr("role", (p) => (p.e.url || p.e.story ? "link" : "img")).attr("aria-label", (p) => `${l.label}, ${fmt.date(p.e.date)}: ${p.e.label}${p.e.story ? ". Opens the story" : p.e.url ? ". Opens the source in a new tab" : ""}`)
        .on("focus", (evt, p) => tip.show(evt, fmt.date(p.e.date), p.e.label, [{ text: p.e.source || l.label }]))
        .on("blur", tip.hide)
        .on("keydown", (evt, p) => {
          if (evt.key === "Enter") { open(p.e); return; }
          const ns = lg.selectAll("path.ev").nodes(), i = ns.indexOf(evt.currentTarget);
          const j = evt.key === "ArrowRight" ? Math.min(ns.length - 1, i + 1) : evt.key === "ArrowLeft" ? Math.max(0, i - 1) : evt.key === "Home" ? 0 : evt.key === "End" ? ns.length - 1 : -1;
          if (j < 0) return;
          evt.preventDefault(); ns[i].setAttribute("tabindex", "-1"); ns[j].setAttribute("tabindex", "0"); ns[j].focus();
        });
      // a 24 x 24 px invisible target per mark (the drawn mark is 7 x 12 px); pointer events live here
      lg.selectAll("rect.evhit").data(pts).join("rect").attr("class", "evhit").attr("x", (p) => p.px - 12).attr("y", (p) => p.py - 12).attr("width", 24).attr("height", 24)
        .attr("fill", "transparent").style("cursor", "pointer")
        .on("pointerenter", (evt, p) => tip.show(evt, fmt.date(p.e.date), p.e.label, [{ text: p.e.source || l.label }]))
        .on("pointerleave", tip.hide).on("click", (evt, p) => open(p.e));
      if (!evs.length) svg.append("text").attr("x", L + 6).attr("y", y0 + laneH - 14).attr("font-size", 12).attr("fill", "var(--muted)")
        .text(l.key === "payments" ? "No payment data for this window." : "None in this window");
    });
    if (!(tl.lanes.payments || []).length) panel.appendChild(h("p", { class: "note" }, "Payments come from the Ransomwhere and RansomLook wallet data. ", h("a", { href: href("sources"), text: "Why is there none for this window?" })));
    Charts.reveal(box, "v", "timeline");           // first draw of this view only (charts.js)
    // axis + reference events across all lanes
    const ax = svg.append("g").attr("transform", `translate(0,${H - 18})`);
    for (const d of x.ticks(Math.max(3, Math.floor((W - L) / 110)))) {
      ax.append("text").attr("x", x(d)).attr("y", 12).attr("text-anchor", "middle").attr("font-size", 11).attr("fill", "var(--muted)")
        .text(d3.utcFormat(fmt.days(tl.start, tl.end) > 500 ? "%Y" : "%b %Y")(d));
    }
    for (const e of tl.events) {
      const ex = x(new Date(e.date + "T00:00:00Z"));
      svg.append("line").attr("x1", ex).attr("x2", ex).attr("y1", top).attr("y2", H - 20).attr("stroke", "var(--ink)").attr("stroke-width", 1);
      const tx = svg.append("text").attr("y", top - 4).attr("font-size", 11.5).attr("fill", "var(--ink)").text(e.label);
      const w = tx.node().getComputedTextLength();
      tx.attr("x", ex + w + 4 > W ? ex - w - 4 : ex + 4);
    }

    // event list
    const all = lanes.flatMap((l) => (tl.lanes[l.key] || []).map((e) => ({ ...e, lane: l })))
      .sort((a, b) => b.date.localeCompare(a.date));
    const listed = tl.news_buckets ? ` News: ${fmt.int(tl.lanes.news.length)} of ${fmt.int(tl.news_total)} stories, the most covered of each period; the News & clusters page has them all.` : "";
    const list = h("section", { class: "panel", style: { marginTop: "16px" } },
      h("h2", { text: `Events in the window (${fmt.int(all.length)})` }),
      h("p", { class: "note", text: "Newest first. News stories open their cluster on the News & clusters page; other links go to the original report." + listed }));
    const ul = h("ul");
    for (const e of all.slice(0, 400)) {
      ul.appendChild(h("li", {}, h("time", { datetime: e.date, text: fmt.date(e.date) }), App.kindChip(e.lane.kind, ""), " ",
        e.story ? h("a", { href: href("news", e.story), text: e.label })
          : e.url ? App.extLink(e.url, e.label) : e.label,
        e.source ? h("span", { class: "muted", text: `  ${e.source}` }) : null));
    }
    if (all.length > 400) ul.appendChild(h("li", { class: "muted", text: `and ${fmt.int(all.length - 400)} more; narrow the window to see them.` }));
    list.appendChild(h("div", { class: "evlist" }, ul));
    main.appendChild(list);
  },
};
