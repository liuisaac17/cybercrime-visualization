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
    // victim names follow the header's "Victim names" switch: a victim node's label is replaced as it arrives, so every use below is covered
    const veil = (list) => { for (const n of list || []) if (n.kind === "victim") n.label = (App.victimName || String)(n.label); return list; };
    veil(nb.nodes);
    main.replaceChildren();
    const cnode = nb.nodes.find((n) => n.id === center);
    App.head(main, `Connections of ${cnode?.label || center}`,
      "Claims and reports are limited to the time window; tools, techniques and CVEs come from ATT&CK and the tool/vulnerability matrices and aren't dated. Click or Tab to a node for its details; the buttons on the canvas zoom and re-centre.");

    // ---- tools: centre search + path finder
    // v21: three labelled App.Combobox fields (keyboard operable; an exact typed name is accepted), then the connection result card
    const tools = h("div", { class: "graph-tools graph-tools-fields" });
    const field = (id, text, hint) => {
      const inp = h("input", { type: "text", id, maxlength: 100, placeholder: hint });
      const cb = App.Combobox.mount({ input: inp, label: text, minChars: 2, delay: 200,
        fetch: async (q) => veil(await api("/graph/search", { q, limit: 14 })).map((n) => ({ id: n.id, label: n.label, kind: n.kind })),
        onPick: (o) => { if (id === "gt-centre") App.go("graph", "", { node: o.id }); } });
      return { cb, el: h("div", { class: "cbx-field" }, h("label", { for: id, text }), cb.wrap) };
    };
    const go = field("gt-centre", "Centre on", "Name, CVE or tool");
    const from = field("gt-from", "Path from", "Name, CVE or tool");
    const to = field("gt-to", "To", "Name, CVE or tool");
    from.cb.set(cnode ? { id: center, label: cnode.label, kind: cnode.kind } : null);
    const pathBtn = h("button", { class: "btn", type: "button", text: "Find connection" });
    const pathClear = h("button", { class: "btn secondary", type: "button", text: "Clear connection", hidden: true });
    const pathNote = h("span", { class: "muted", role: "status" });
    tools.append(go.el, h("span", { class: "graph-tools-or muted", text: "or find how two connect:" }), from.el, to.el, h("div", { class: "graph-tools-act" }, pathBtn, pathClear), pathNote);
    main.appendChild(tools);
    const pathSlot = h("div", { class: "path-slot" });
    main.appendChild(pathSlot);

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
      for (const n of veil(d.nodes)) if (!nodes.has(n.id)) nodes.set(n.id, { ...n, ...extra });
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
    let pathIds = new Set(), pathEdges = new Set(), fitPath = false;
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
      svg.classed("has-path", pathIds.size > 0);          // a connection is shown: the rest of the graph is dimmed (combobox.css)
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
        if (fitPath && sim.alpha() < 0.1) { fitPath = false; const ps = ns.filter((d) => pathIds.has(d.id) && d.x != null); if (ps.length) fit(ps); }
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
      side.appendChild(dl);
      // v21: raw ids stay out of the way (a reader rarely needs them; a developer opens the disclosure)
      side.appendChild(h("details", { class: "tech" }, h("summary", { text: "Technical ids" }),
        n.kind === "victim" && App.victimsHidden && App.victimsHidden() ? h("p", { class: "muted", text: "Hidden while victim names are hidden." }) : h("div", {},
          h("div", { class: "mono", text: `Node: ${n.id}` }), ...(n.stix_ids || []).slice(0, 6).map((s) => h("div", { class: "mono", text: s })))));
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

    // ---- path finder (v21): a result card, the path lit and the rest dimmed, and ?from=&to= in the URL (pushed, so Back undoes it)
    const REL = { CLAIMED: ["claimed", "was claimed by"], USES: ["uses", "is used by"], EXPLOITS: ["exploits", "is exploited by"],
      MENTIONS: ["mentions", "is mentioned by"], INDICATES: ["indicates", "is indicated by"], ABOUT: ["is about", "is the subject of"],
      CONTAINS: ["contains", "is contained in"], RECEIVED_AT: ["received payment at", "received payment from"], VARIANT_OF: ["is a variant of", "has the variant"],
      IN_SECTOR: ["is in the sector", "is the sector of"], LOCATED_IN: ["is located in", "is the location of"] };
    const relText = (e, fromId) => { const r = REL[e.type]; if (r) return e.src === fromId ? r[0] : r[1]; return String(e.type || "linked to").toLowerCase().replace(/_/g, " "); };
    const VERB = { tool: "used by", malware: "used by", cve: "exploited by", victim: "claimed by" };
    const pushParams = (obj) => {
      const [path, qs] = location.hash.replace(/^#/, "").split("?");
      const q = new URLSearchParams(qs || "");
      for (const [k, v] of Object.entries(obj)) { if (v == null) q.delete(k); else q.set(k, v); }
      history.pushState(null, "", `#${path}${q.toString() ? "?" + q : ""}`);
    };
    let pathSeq = 0;
    function clearPath(push) {
      pathSeq++;
      pathIds = new Set(); pathEdges = new Set();
      for (const n of nodes.values()) n.hl = false;
      pathSlot.replaceChildren(); pathClear.hidden = true; pathNote.textContent = "";
      if (push) pushParams({ from: null, to: null });
      draw();
    }
    // how many groups sit behind a shared node, from the graph API's own neighbour totals (never a guess)
    async function sharedBy(n) {
      const d = await api("/graph/neighborhood", { id: n.id, ...win() });
      const k = (d.totals?.actor || 0) + (d.totals?.group || 0);
      return { n, k };
    }
    async function showPath(a, b, { push, fromUrl } = {}) {
      const my = ++pathSeq;
      pathNote.textContent = "Searching…";
      const p = await api("/graph/path", { a, b, ...win() });
      if (my !== pathSeq) return;
      if (!p.found) {
        pathNote.textContent = "";
        pathSlot.replaceChildren(h("p", { class: "path-none", role: "status", text: "No connection within 5 steps in this window. Countries, sectors and techniques are skipped as too generic; widening the time window can help." }));
        pathClear.hidden = false;
        if (push) pushParams({ from: a, to: b });
        return;
      }
      veil(p.nodes);
      for (const n of nodes.values()) n.hl = false;
      for (const n of p.nodes) { if (!nodes.has(n.id)) nodes.set(n.id, n); }
      for (const e of p.edges) links.set(e.id, { ...e, source: e.src, target: e.dst });
      pathIds = new Set(p.nodes.map((n) => n.id));
      pathEdges = new Set(p.edges.map((e) => e.id));
      for (const id of pathIds) if (nodes.get(id)) nodes.get(id).hl = true;
      if (fromUrl) { from.cb.set({ id: p.nodes[0].id, label: p.nodes[0].label, kind: p.nodes[0].kind }); to.cb.set({ id: p.nodes[p.nodes.length - 1].id, label: p.nodes[p.nodes.length - 1].label, kind: p.nodes[p.nodes.length - 1].kind }); }
      const steps = p.edges.length;
      pathNote.textContent = `Connection found: ${steps} step${steps > 1 ? "s" : ""}.`;
      pathClear.hidden = false;
      if (push) pushParams({ from: a, to: b });
      fitPath = true;
      draw();
      // the card: each step in words, and for a shared node how many groups it ties together
      const first = p.nodes[0], last = p.nodes[p.nodes.length - 1];
      const ol = h("ol", { class: "path-steps" });
      p.edges.forEach((e, i) => {
        const A = p.nodes[i], B = p.nodes[i + 1];
        ol.appendChild(h("li", {}, h("b", { text: A.label }), " \u2014 ", relText(e, A.id), " \u2014 ", h("b", { text: B.label }),
          e.confidence ? h("span", { class: "muted", text: ` (confidence ${e.confidence}${e.sources?.length ? ", " + e.sources.join(", ") : ""})` }) : null));
      });
      const weak = h("ul", { class: "path-weak plain" });
      const tech = h("details", { class: "tech" }, h("summary", { text: "Technical ids" }),
        h("div", {}, p.nodes.map((n) => (n.kind === "victim" && App.victimsHidden && App.victimsHidden() ? null : h("div", { class: "mono", text: `${n.id}${(n.stix_ids || []).length ? ": " + n.stix_ids.slice(0, 3).join(", ") : ""}` })))));
      pathSlot.replaceChildren(h("section", { class: "path-card", "aria-labelledby": "path-h" },
        h("h2", { id: "path-h", text: `How ${first.label} connects to ${last.label}` }),
        h("p", { class: "muted", text: `${steps} step${steps > 1 ? "s" : ""}, shortest route in this window. A link through a node many groups share says little.` }),
        ol, weak, tech));
      const mids = p.nodes.slice(1, -1).filter((n) => !["actor", "group", "country", "sector"].includes(n.kind));
      const counts = await Promise.all(mids.map((n) => sharedBy(n).catch(() => null)));
      if (my !== pathSeq) return;
      for (const c of counts.filter(Boolean)) {
        const verb = VERB[c.n.kind] || "linked to";
        // 10 or more groups is a common link (a heuristic, said as such); fewer is a specific one
        weak.appendChild(h("li", { text: `${c.n.label} is ${verb} ${fmt.plural(c.k, "group")}${c.n.kind === "victim" ? " in this window" : ""}${c.k >= 10 ? ", so this link is weak." : c.k <= 3 ? ", so this link is specific." : "."}` }));
      }
    }
    pathClear.addEventListener("click", () => { clearPath(true); to.cb.set(null); });
    pathBtn.addEventListener("click", async () => {
      from.cb.error(null); to.cb.error(null);
      const [a, b] = await Promise.all([from.cb.resolve(), to.cb.resolve()]);
      if (!a || !b) {
        if (!a) from.cb.error(from.cb.input.value.trim() ? `Nothing is called \u201c${from.cb.input.value.trim()}\u201d. Pick one of the suggestions.` : "Enter where the path starts.");
        if (!b) to.cb.error(to.cb.input.value.trim() ? `Nothing is called \u201c${to.cb.input.value.trim()}\u201d. Pick one of the suggestions.` : "Enter where the path ends.");
        (!a ? from : to).cb.input.focus();
        return;
      }
      if (a.id === b.id) { to.cb.error("Pick two different things."); to.cb.input.focus(); return; }
      await showPath(a.id, b.id, { push: true });
    });
    for (const f of [from, to]) f.cb.input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.defaultPrevented) { e.preventDefault(); pathBtn.click(); } });

    draw();
    select(nodes.get(center));
    // a shared link (?from=&to=) draws its connection at once
    if (st.params.from && st.params.to) showPath(st.params.from, st.params.to, { fromUrl: true }).catch(() => { pathNote.textContent = "That connection could not be drawn."; });
  },
};
