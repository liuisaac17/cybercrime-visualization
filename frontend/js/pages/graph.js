// Graph: the knowledge graph around one entity. Expand any node, or ask how two entities connect.
// Shape and colour both encode the kind, and every node lists the STIX objects it came from.
// Object constancy: the last picture's node positions and zoom, so the same graph drawn again for another time window evolves
// (nodes stay where they were, new ones settle in) instead of exploding from scratch.
let graphLast = null;
App.pages.graph = {
  async render(main, st) {
    const { h, fmt, api, win, href, tip, kindChip } = App;
    let center = st.params.node;
    if (!center) {
      const top = await api("/actors/top", { ...win(), limit: 1 });
      center = top[0]?.id || "actor:qilin";
    }
    const caps = st.params.caps || "";
    const [nb] = await Promise.all([api("/graph/neighborhood", { id: center, ...win(), caps })]);
    main.replaceChildren();
    const cnode = nb.nodes.find((n) => n.id === center);
    App.head(main, `Connections of ${cnode?.label || center}`,
      "Claims and reports are limited to the time window; tools, techniques and CVEs come from ATT&CK and the tool/vulnerability matrices and aren't dated. Click or Tab to a node for its details; the buttons on the canvas zoom and re-centre.");

    // ---- tools: centre search + path finder
    const tools = h("div", { class: "graph-tools" });
    const picker = (placeholder, onPick) => {
      const wrap = h("div", { class: "suggest" });
      const inp = h("input", { type: "search", placeholder, "aria-label": placeholder });
      const res = h("div", { class: "results hidden" });
      wrap.append(inp, res);
      // Escape closes the list and puts the focus back on the box it belongs to
      wrap.addEventListener("keydown", (e) => { if (e.key === "Escape" && !res.classList.contains("hidden")) { e.stopPropagation(); res.classList.add("hidden"); inp.focus(); } });
      let t = null;
      inp.addEventListener("input", () => {
        clearTimeout(t);
        t = setTimeout(async () => {
          const q = inp.value.trim();
          if (q.length < 2) { res.classList.add("hidden"); return; }
          const r = await api("/graph/search", { q, limit: 14 });
          res.replaceChildren(...r.map((n) => h("button", { type: "button", onclick: () => { inp.value = n.label; inp.dataset.id = n.id; res.classList.add("hidden"); onPick(n); } },
            kindChip(n.kind, ""), h("span", { text: n.label }), h("span", { class: "muted", text: App.KIND_LABEL[n.kind] }))));
          res.classList.toggle("hidden", !r.length);
        }, 200);
      });
      return { wrap, inp };
    };
    const go = picker("Centre on…", (n) => App.go("graph", "", { node: n.id }));
    const from = picker("Path from…", () => {});
    const to = picker("…to", () => {});
    from.inp.value = cnode?.label || ""; from.inp.dataset.id = center;
    const pathBtn = h("button", { class: "btn", type: "button", text: "Find connection" });
    const pathNote = h("span", { class: "muted", role: "status" });
    tools.append(go.wrap, h("span", { class: "muted", text: "or" }), from.wrap, to.wrap, pathBtn, pathNote);
    main.appendChild(tools);

    const legendKinds = ["actor", "group", "malware", "victim", "indicator", "wallet", "cve", "tool", "technique", "report", "country", "sector"];
    main.appendChild(h("ul", { class: "legend", "aria-label": "Kinds of node" }, legendKinds.filter((k) => nb.nodes.some((n) => n.kind === k) || ["actor", "victim"].includes(k))
      .map((k) => h("li", {}, kindChip(k, `${App.KIND_LABEL[k]} ${nb.totals?.[k] ? `(${fmt.int(nb.totals[k])})` : ""}`)))));

    const wrap = h("div", { class: "graph-wrap" });
    const canvas = h("div", { class: "graph-canvas" });
    const side = h("aside", { class: "side", "aria-live": "polite" });
    wrap.append(canvas, side);
    main.appendChild(wrap);

    // ---- graph model (mutable: expanding adds to it)
    const nodes = new Map(), links = new Map();
    const addData = (d, extra = {}) => {
      for (const n of d.nodes) if (!nodes.has(n.id)) nodes.set(n.id, { ...n, ...extra });
      for (const e of d.edges) links.set(e.id, { ...e, source: e.src, target: e.dst });
      for (const [k, c] of Object.entries(d.more || {})) {
        const id = `more:${d.center}:${k}`;
        nodes.set(id, { id, kind: "more", label: `+${fmt.int(c)} more ${App.KIND_LABEL[k]?.toLowerCase() || k}${c > 1 ? "s" : ""}`, of: d.center, more: k, count: c });
        links.set(id, { id, source: d.center, target: id, type: "MORE" });
      }
    };
    addData(nb);
    const prior = graphLast && graphLast.center === center ? graphLast : null;
    const me = { center, nodes, t: prior ? prior.t : d3.zoomIdentity };
    let kept = 0;
    if (prior) for (const n of nodes.values()) { const o = prior.nodes.get(n.id); if (o && o.x != null) { n.x = o.x; n.y = o.y; kept++; } }
    const settled = prior && kept >= 0.7 * nodes.size;      // most nodes kept their place: keep the view too, no fit-to-view
    graphLast = me;

    // ---- drawing
    const W = canvas.clientWidth, H = canvas.clientHeight;
    const svg = d3.select(canvas).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "group").attr("aria-label", `Graph around ${cnode?.label}. Each node is a button.`);
    const root = svg.append("g");
    // Fling: let go of a background pan with speed and the picture keeps gliding, slowing to a stop; a new press or the wheel stops it
    const vel = App.motion.velocity();
    let fling = null, startK = 1;
    const stopFling = () => { if (fling) { fling.cancel(); fling = null; } };
    const human = (e) => e.sourceEvent && /^(mouse|pointer|touch)/.test(e.sourceEvent.type);
    const zoom = d3.zoom().scaleExtent([0.25, 4])
      .on("start", (e) => {
        if (!e.sourceEvent) return;                        // a glide or a button, not the reader
        stopFling(); vel.reset(); startK = e.transform.k;
        if (human(e)) svg.classed("panning", true);
      })
      .on("zoom", (e) => {
        root.attr("transform", e.transform);
        me.t = e.transform;
        if (human(e)) vel.push(e.transform.x, e.transform.y);
      })
      .on("end", (e) => {
        svg.classed("panning", false);
        if (!human(e) || e.transform.k !== startK) return;   // a zoom is not thrown
        const [vx, vy] = vel.get();
        if (Math.hypot(vx, vy) < 0.25) return;
        fling = App.motion.decay([vx, vy], (dx, dy) => {
          if (!svg.node().isConnected) return false;
          svg.call(zoom.translateBy, dx / me.t.k, dy / me.t.k);
        });
      });
    svg.call(zoom);
    svg.node().addEventListener("pointerdown", stopFling, true);
    svg.node().addEventListener("wheel", stopFling, { capture: true, passive: true });
    if (settled) svg.call(zoom.transform, me.t);
    // a d3 transition only when motion is welcome; otherwise the change is immediate
    const eased = (sel, ms) => (App.motion.ok() ? sel.transition().duration(ms).ease(d3.easeCubicOut) : sel);
    // zoom without a wheel or a pinch (WCAG 2.5.7): buttons on the canvas
    canvas.appendChild(h("div", { class: "graph-zoom", role: "group", "aria-label": "Zoom" },
      h("button", { type: "button", "aria-label": "Zoom in", text: "+", onclick: () => eased(svg, 200).call(zoom.scaleBy, 1.4) }),
      h("button", { type: "button", "aria-label": "Zoom out", text: "−", onclick: () => eased(svg, 200).call(zoom.scaleBy, 1 / 1.4) }),
      h("button", { type: "button", "aria-label": "Fit the whole graph in view", text: "⤢", onclick: () => fit([...nodes.values()].filter((n) => n.x != null)) })));
    // once the layout settles, fit everything in view (the user can zoom from there)
    const fit = (ns) => {
      const xs = ns.map((d) => d.x), ys = ns.map((d) => d.y), pad = 48;
      const x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad, y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad;
      const k = Math.min(1.25, W / (x1 - x0), H / (y1 - y0));
      const t = d3.zoomIdentity.translate(W / 2, H / 2).scale(k).translate(-(x0 + x1) / 2, -(y0 + y1) / 2);
      eased(svg, App.motion.tokens.dur3).call(zoom.transform, t);
    };
    const gl = root.append("g"), gn = root.append("g");
    const hex = (r) => d3.range(6).map((i) => [r * Math.cos(Math.PI / 3 * i), r * Math.sin(Math.PI / 3 * i)]);
    const shape = (n) => {
      const big = n.id === center ? 1.8 : 1;
      switch (n.kind) {
        case "actor": case "group": return d3.symbol(d3.symbolCircle, 150 * big)();
        case "victim": return d3.symbol(d3.symbolSquare, 34)();
        case "indicator": return d3.symbol(d3.symbolDiamond, 50)();
        case "wallet": return d3.symbol(d3.symbolTriangle, 80 * big)();
        case "cve": return "M" + hex(6.5 * big).join("L") + "Z";
        case "tool": case "malware": return d3.symbol(d3.symbolSquare, 70)();
        case "technique": return d3.symbol(d3.symbolSquare, 38)();
        case "report": return "M-4,-5.5H4V5.5H-4Z";
        case "more": return d3.symbol(d3.symbolCircle, 340)();
        default: return d3.symbol(d3.symbolCircle, 40)();
      }
    };
    const fillOf = (n) => ({ actor: "var(--k-actor)", group: "none", malware: "none", victim: "var(--k-victim)", indicator: "var(--k-indicator)",
      wallet: "var(--k-wallet)", cve: "var(--k-cve)", tool: "var(--k-tool)", technique: "var(--k-tool)", report: "var(--k-report)",
      country: "var(--k-place)", sector: "var(--k-place)", more: "var(--well)" })[n.kind] || "var(--k-place)";
    const strokeOf = (n) => n.kind === "group" ? "var(--k-actor)" : n.kind === "malware" ? "var(--k-tool)" : n.kind === "more" ? "var(--axis)" : "var(--surface)";
    const labelled = (n) => n.id === center || ["actor", "group", "malware", "cve", "wallet", "tool", "more", "country", "sector"].includes(n.kind) || n.hl;

    const sim = d3.forceSimulation().force("link", d3.forceLink().id((d) => d.id).distance((l) => { const r = Math.min(W, H); return l.type === "MORE" ? r * 0.14 : l.type === "CLAIMED" ? r * 0.18 : r * 0.3; }).strength(0.45))
      .force("charge", d3.forceManyBody().strength((n) => n.kind === "victim" ? -60 : -260))
      .force("center", d3.forceCenter(W / 2, H / 2)).force("collide", d3.forceCollide(15));
    let pathIds = new Set(), pathEdges = new Set();
    let fresh0 = true;                       // the first draw of a re-visited graph starts from the old picture, gently

    function draw() {
      const ns = [...nodes.values()], ls = [...links.values()];
      const c = nodes.get(center);
      if (c && c.fx == null) { c.fx = W / 2; c.fy = H / 2; }
      const link = gl.selectAll("line").data(ls, (d) => d.id).join("line").attr("class", (d) => `link${pathEdges.has(d.id) ? " path" : ""}`)
        .attr("stroke-dasharray", (d) => d.type === "MORE" ? "3 3" : null).attr("stroke-width", (d) => Math.min(3, 0.7 + Math.log2((d.weight || 1))));
      const node = gn.selectAll("g.node").data(ns, (d) => d.id).join((enter) => {
        const g = enter.append("g").attr("class", "node").attr("tabindex", 0).attr("role", "button");
        g.append("circle").attr("class", "hit").attr("r", 12).attr("fill", "transparent");   // 24px target, whatever the shape
        g.append("path");
        g.append("text").attr("dy", "-0.9em").attr("text-anchor", "middle");
        return g;
      });
      node.attr("class", (d) => `node${d.id === center ? " center" : ""}${pathIds.has(d.id) ? " hl" : ""}`)
        .attr("aria-label", (d) => `${App.KIND_LABEL[d.kind] || "Group"}: ${d.label}`);
      node.select("path").attr("d", shape).attr("fill", fillOf).attr("stroke", strokeOf).attr("stroke-width", (d) => ["group", "malware"].includes(d.kind) ? 2.5 : d.kind === "more" ? 1 : 1.2)
        .attr("stroke-dasharray", (d) => d.kind === "more" ? "3 2" : null);
      // a long name is cut short on screen; the "…" sits in its own aria-hidden span, so the visible words stay part
      // of the node's accessible name ("Tool: Updater for Carbon Black's driver"), as WCAG 2.5.3 asks
      node.select("text").each(function (d) {
        const t = d3.select(this).text("");
        if (!labelled(d)) return;
        const cut = d.label.length > 28;
        // cut at a word boundary: a half word ("dr" of "driver") is not part of the name read out
        const head = cut ? (d.label.slice(0, 27).replace(/\s+\S*$/, "") || d.label.slice(0, 27)) : d.label;
        t.append("tspan").text(head);
        if (cut) t.append("tspan").attr("aria-hidden", "true").text("…");
      });
      node.on("click", (evt, d) => select(d)).on("keydown", (evt, d) => { if (evt.key === "Enter" || evt.key === " ") { evt.preventDefault(); select(d); } })
        .on("pointerenter", (evt, d) => tip.show(evt, App.KIND_LABEL[d.kind] || "", d.label, d.first_seen ? [{ text: `${fmt.date(d.first_seen)}${d.last_seen && d.last_seen !== d.first_seen ? " to " + fmt.date(d.last_seen) : ""}` }] : []))
        .on("pointerleave", tip.hide)
        .call(d3.drag().on("start", (e, d) => { if (!e.active) sim.alphaTarget(0.2).restart(); d.fx = d.x; d.fy = d.y; })
          .on("drag", (e, d) => { d.fx = e.x; d.fy = e.y; })
          .on("end", (e, d) => { if (!e.active) sim.alphaTarget(0); if (d.id !== center) { d.fx = null; d.fy = null; } }));
      sim.nodes(ns);
      sim.force("link").links(ls);
      let fitted = !!settled;
      sim.on("tick", () => {
        link.attr("x1", (d) => d.source.x).attr("y1", (d) => d.source.y).attr("x2", (d) => d.target.x).attr("y2", (d) => d.target.y);
        node.attr("transform", (d) => `translate(${d.x},${d.y})`);
        if (!fitted && sim.alpha() < 0.08) { fitted = true; fit(ns); }
      });
      sim.alpha(prior && fresh0 ? 0.3 : 0.9).restart();
      fresh0 = false;
    }

    // ---- details panel
    async function select(n) {
      if (n.kind === "more") {
        const extra = await api("/graph/neighborhood", { id: n.of, ...win(), caps: `${n.more}:300` });
        nodes.delete(n.id); links.delete(n.id);
        addData({ ...extra, more: Object.fromEntries(Object.entries(extra.more || {}).filter(([k]) => k === n.more)) });
        draw();
        return;
      }
      side.replaceChildren();
      side.append(h("h2", { text: n.label }), h("p", { class: "aka", text: `${App.KIND_LABEL[n.kind] || n.kind}.` }));
      App.announce(`${App.KIND_LABEL[n.kind] || "Node"} ${n.label} selected; details are in the panel beside the graph.`);
      const dl = h("dl");
      const add = (k, v) => { if (v != null && v !== "" && !(Array.isArray(v) && !v.length)) dl.append(h("dt", { text: k }), h("dd", {}, v)); };
      const p = n.props || {};
      add("First seen", n.first_seen ? fmt.date(n.first_seen) : null);
      add("Last seen", n.last_seen && n.last_seen !== n.first_seen ? fmt.date(n.last_seen) : null);
      if (n.kind === "victim") { add("Country", p.country); add("Sector", p.sector); add("Name is", p.name_kind); }
      if (n.kind === "indicator") { add("Type", p.ioc_type); add("Value", h("span", { class: "mono", text: p.value })); add("Report says", p.context); }
      if (n.kind === "wallet") { add("Chain", p.chain); add("Address", h("span", { class: "mono", text: n.label }));
        add("Payments in", fmt.int(p.payments)); add("Received", p.received ? `${p.received} BTC (${fmt.usd(p.received_usd)})` : "no ledger data yet"); }
      if (n.kind === "cve") { add("Product", [p.vendor, p.name].filter(Boolean).join(": ")); add("In CISA KEV", p.kev_added ? `since ${fmt.date(p.kev_added)}` : "no");
        add("Ransomware use (CISA)", p.kev_ransomware); }
      if (n.kind === "technique") add("Tactics", p.tactics);
      if (n.kind === "tool") add("Category", p.category);
      if (n.kind === "report") { add("Source", p.source); add("Link", p.url ? App.extLink(p.url, "Open report", { label: `Open report: ${n.label}` }) : null); }
      if (["actor", "group", "malware"].includes(n.kind)) { add("Also called", (p.aliases || []).filter((a, i, all) => a.toLowerCase() !== n.label.toLowerCase() && all.findIndex((b) => b.toLowerCase() === a.toLowerCase()) === i).slice(0, 12).join(", ")); add("Sources", (p.sources || []).join(", ")); }
      add("STIX objects", (n.stix_ids || []).length ? h("div", {}, ...(n.stix_ids || []).slice(0, 6).map((s) => h("div", { class: "mono", text: s }))) : null);
      side.appendChild(dl);
      const btns = h("div", { class: "graph-tools" },
        n.id !== center ? h("button", { class: "btn", type: "button", text: "Centre here", onclick: () => App.go("graph", "", { node: n.id }) }) : null,
        h("button", { class: "btn secondary", type: "button", text: "Expand", onclick: async () => {
          const d = await api("/graph/neighborhood", { id: n.id, ...win() });
          addData(d); draw();
        } }),
        ["actor", "group"].includes(n.kind) ? h("a", { href: href("actors", n.id), text: "Profile" }) : null,
        ["actor", "group"].includes(n.kind) ? h("a", { href: href("timeline", "", { actor: n.id }), text: "Timeline" }) : null);
      side.appendChild(btns);
      const edges = [...links.values()].filter((l) => (l.source.id || l.source) === n.id || (l.target.id || l.target) === n.id);
      if (edges.length) {
        side.appendChild(h("h3", { text: "Connections shown" }));
        side.appendChild(h("ul", { style: { paddingLeft: "18px", margin: 0, fontSize: "13px" } }, edges.slice(0, 40).map((l) => {
          const other = (l.source.id || l.source) === n.id ? l.target : l.source;
          const o = typeof other === "object" ? other : nodes.get(other);
          return h("li", {}, `${(l.type || "").toLowerCase().replace("_", " ")} `, h("b", { text: o?.label || "" }),
            l.confidence ? h("span", { class: "muted", text: ` (confidence ${l.confidence})` }) : null,
            l.sources?.length ? h("span", { class: "muted", text: `, ${l.sources.join(", ")}` }) : null);
        })));
      }
    }

    // ---- path finder
    pathBtn.addEventListener("click", async () => {
      const a = from.inp.dataset.id, b = to.inp.dataset.id;
      if (!a || !b) { pathNote.textContent = "Pick both ends from the suggestions."; return; }
      pathNote.textContent = "Searching…";
      const p = await api("/graph/path", { a, b, ...win() });
      if (!p.found) { pathNote.textContent = "No connection within 5 steps in this window (countries, sectors and techniques are skipped as too generic)."; return; }
      for (const n of p.nodes) if (!nodes.has(n.id)) nodes.set(n.id, n);
      for (const e of p.edges) links.set(e.id, { ...e, source: e.src, target: e.dst });
      pathIds = new Set(p.nodes.map((n) => n.id));
      pathEdges = new Set(p.edges.map((e) => e.id));
      for (const id of pathIds) nodes.get(id).hl = true;
      pathNote.textContent = `${p.nodes.map((n) => n.label).join("  >  ")} (${p.edges.length} step${p.edges.length > 1 ? "s" : ""})`;
      draw();
    });

    draw();
    select(nodes.get(center));
  },
};
