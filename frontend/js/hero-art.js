// v16: the Overview hero illustration (App.heroArt). An original drawing, built in code from flat shapes: a hooded figure behind a
// laptop (we see the lid's back and the glow along its hinge), eight line icons of the crimes this dashboard covers on two arcs, each
// joined to the laptop by a dashed line and each a link to the page that holds that data.
//
// Light (v18): one fixed key light straight above the figure. A vertical cone from the hero's top edge onto the hood (hidden under
// .has-gl, where glass.js draws the same cone), a rim light along the top curve of the hood (brightest on top, both sides), the figure
// shaded from the top down, a cast shadow straight down from the desk line. The light is --light-x / --light-y (px from the hero's
// top-left) and --cone-angle (90 deg: straight down), set on #hero by hero.js; hero.js passes them on with art.setLight(x, y, deg) in
// the art's own pixel coordinates. art.desk is the desk line's y, so the cone can fade out there.
//
// App.heroArt({ w, h, compact, counts, gold, href }) -> SVGElement, drawn at exactly w x h CSS px so the icons are 28px at any width.
//   counts: { id: "5,118" }  figures the Overview already fetched (an icon with no figure gets only its name; nothing is invented)
//   gold:   an icon id drawn in gold (the period's biggest category, when the caller can say so honestly); none by default
//   href:   (page, rest) -> "#/page/rest?start=..&end=.."  (App.href)
App.heroArt = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const STROKE = "#FECACA", GOLD = "#FDE68A";

  // the eight icons: 24x24 line drawings, ours. `to` is the page each opens.
  const ICONS = [
    { id: "claims", name: "Ransomware leak-site claims", to: ["actors", ""], unit: "in this window",
      d: ["M12 3H6.5A1.5 1.5 0 0 0 5 4.5v15A1.5 1.5 0 0 0 6.5 21H11", "M12 3l4 4v3", "M8 11h4M8 14.5h2.5", "M13 14.5a1.5 1.5 0 0 1 1.5-1.5h4a1.5 1.5 0 0 1 1.5 1.5v5a1.5 1.5 0 0 1-1.5 1.5h-4A1.5 1.5 0 0 1 13 19.5z", "M15 13v-1.2a2 2 0 0 1 4 0V13"] },
    { id: "phishing", name: "Phishing and identity theft", to: ["crime", "phishing"],
      d: ["M3 6.5A1.5 1.5 0 0 1 4.5 5h15A1.5 1.5 0 0 1 21 6.5v8", "M3 6.5v8A1.5 1.5 0 0 0 4.5 16H12", "M3.5 7.5l8.5 6 8.5-6", "M18 16v4a2.5 2.5 0 0 1-5 0", "M13 20l-1.3-1.5"] },
    { id: "breaches", name: "Data breaches", to: ["crime", "breaches"],
      d: ["M4.5 5.5c0-1.5 3.4-2.8 7.5-2.8s7.5 1.3 7.5 2.8-3.4 2.8-7.5 2.8-7.5-1.3-7.5-2.8z", "M4.5 5.5v13c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8v-13", "M4.5 12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8", "M13.5 8.2l-2.2 3 2.6 1.6-2.2 3.4"] },
    { id: "crypto", name: "Crypto theft and sanctions", to: ["crime", "crypto"],
      d: ["M14.3 9.2A5.6 5.6 0 1 1 9.2 3.7", "M9 6.5v6M7.2 8.2h3.1a1.2 1.2 0 0 1 0 2.4H7.2", "M15.5 10.5l2-2a2.2 2.2 0 0 1 3 3l-1.5 1.5", "M14.5 16.5l-1.8 1.8a2.2 2.2 0 0 0 3 3l1.5-1.5", "M16.5 15.2l.9.9"] },
    { id: "attacks", name: "Attacks and DDoS", to: ["crime", "attacks"],
      d: ["M14 4.5h6.5a.8.8 0 0 1 .8.8v4.4a.8.8 0 0 1-.8.8H14a.8.8 0 0 1-.8-.8V5.3a.8.8 0 0 1 .8-.8z", "M14 13.5h6.5a.8.8 0 0 1 .8.8v4.4a.8.8 0 0 1-.8.8H14a.8.8 0 0 1-.8-.8v-4.4a.8.8 0 0 1 .8-.8z", "M16 7.5h.01M16 16.5h.01", "M2 12h8.5M8.5 10l2 2-2 2", "M3 6.5l6 3.2M3 17.5l6-3.2"] },
    { id: "cves", name: "Exploited vulnerabilities (CVEs)", to: ["graph", ""],
      d: ["M9.5 8.5a2.5 2.5 0 0 1 5 0", "M7.8 12.5a4.2 4.2 0 0 1 8.4 0V15a4.2 4.2 0 0 1-8.4 0z", "M12 10v10", "M7.8 12.5H4M7.8 16H4.5M16.2 12.5H20M16.2 16h3.5", "M9.7 7L7.7 4.8M14.3 7l2-2.2"] },
    { id: "iocs", name: "Credentials and indicators (IoCs)", to: ["graph", ""],
      d: ["M10 4.5a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0z", "M8.5 7l11 11", "M15.5 14l2.8-2.8", "M18 16.5l2.3-2.3", "M4.5 8.2V12l-1.6 1.8V20h5v-6.2L6.4 12"] },
    { id: "news", name: "News and clusters", to: ["news", ""],
      d: ["M3 10.2v3.6a1 1 0 0 0 1 1h2.6L13 19V5L6.6 9.2H4a1 1 0 0 0-1 1z", "M6.6 14.8l1.2 5h2.4L9.3 17", "M16 9.2a4.2 4.2 0 0 1 0 5.6", "M18.6 6.6a8 8 0 0 1 0 10.8"] },
  ];
  // [angle in degrees on the ellipse, counter-clockwise from +x] for the left side; the right side mirrors them (180 - a)
  const LEFT = { claims: 108, phishing: 134, breaches: 162, crypto: 196 };
  const RIGHT = { attacks: 72, cves: 46, iocs: 18, news: 344 };
  const LEFT_C = { claims: 135, phishing: 172 }, RIGHT_C = { breaches: 45, news: 8 };            // four icons only on a phone
  const COMPACT = ["claims", "phishing", "breaches", "news"];

  const el = (tag, attrs, parent) => {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  };
  const r2 = (n) => Math.round(n * 100) / 100;

  function heroArt(opts) {
    const o = opts || {};
    const W = Math.max(120, Math.round(o.w || 800)), H = Math.max(120, Math.round(o.h || 300));
    const compact = !!o.compact, counts = o.counts || {};
    const svg = el("svg", { class: "hero-art-svg", width: W, height: H, viewBox: `0 0 ${W} ${H}`, role: "group",
      "aria-label": "Crime types this dashboard covers; each icon opens its page", focusable: "false" });
    const cx = W / 2;
    // the figure is drawn in a 380-unit-high box (x centred on 0) and scaled to fit the height and, on a narrow screen, the width
    const s = Math.min(H / 380, W / 400);
    const oy = (H - 380 * s) / 2;                                  // the figure's box sits at the centre when the width is the limit
    const X = (x) => r2(cx + x * s), Y = (y) => r2(oy + y * s);
    const D = (cmds) => cmds.map((c) => (typeof c === "string" ? c : `${X(c[0])} ${Y(c[1])}`)).join(" ");

    // ---------- defs
    const defs = el("defs", {}, svg);
    const lg = (id, attrs, stops) => { const g = el("linearGradient", { id, ...attrs }, defs); for (const [off, col, op] of stops) el("stop", { offset: off, "stop-color": col, "stop-opacity": op }, g); return g; };
    const coneG = lg("ha-cone", { gradientUnits: "userSpaceOnUse", x1: 0, y1: 0, x2: 1, y2: 1 }, [[0, "#FFECD6", 0.20], [1, "#FFECD6", 0]]);
    const coneStops = coneG.querySelectorAll("stop");
    const poolG = el("radialGradient", { id: "ha-pool" }, defs);                                       // the pool of light on the desk (wide screens)
    el("stop", { offset: 0, "stop-color": "#FFECD6", "stop-opacity": 0.18 }, poolG); el("stop", { offset: 1, "stop-color": "#FFECD6", "stop-opacity": 0 }, poolG);
    lg("ha-fade-g", { x1: 0, y1: 0, x2: 0, y2: 1 }, [[0, "#fff", 0], [0.3, "#fff", 1], [1, "#fff", 1]]);
    const mask = el("mask", { id: "ha-fade", maskUnits: "userSpaceOnUse", x: 0, y: 0, width: W, height: H }, defs);
    el("rect", { x: 0, y: 0, width: W, height: H, fill: "url(#ha-fade-g)" }, mask);
    lg("ha-shadow", { x1: 0, y1: 0, x2: 0, y2: 1 }, [[0, "#14040A", 0.5], [1, "#14040A", 0]]);            // straight down from the desk
    lg("ha-shade", { gradientUnits: "userSpaceOnUse", x1: 0, y1: Y(22), x2: 0, y2: Y(336) }, [[0, "#14040A", 0], [1, "#14040A", 0.5]]);   // the top is lit, the base is in shade
    lg("ha-rim", { gradientUnits: "userSpaceOnUse", x1: 0, y1: Y(22), x2: 0, y2: Y(150) }, [[0, "#FFE4E4", 1], [1, "#FECACA", 0.12]]);    // brightest on top
    lg("ha-lidtop", { gradientUnits: "userSpaceOnUse", x1: 0, y1: Y(246), x2: 0, y2: Y(330) }, [[0, "#6B1A25", 0.9], [1, "#6B1A25", 0]]);
    lg("ha-void", { x1: 0, y1: 0, x2: 1, y2: 1 }, [[0, "#1F0710", 1], [1, "#0B0206", 1]]);

    svg.head = { x: cx, y: Y(110) };                                // the middle of the hood
    svg.desk = Y(336); svg.poolRx = 210 * s;                                              // the desk line: the cone fades out here

    // ---------- the key light's cone (SVG fallback; hidden under .has-gl)
    const cone = el("polygon", { class: "hero-cone", fill: "url(#ha-cone)", mask: "url(#ha-fade)", points: "0,0 0,0 0,0" }, svg);
    // the cone's axis is straight down (90 deg) from the light; the spread is 17 degrees either side
    svg.setLight = (lx, ly, deg, peak) => {
      const pk = typeof peak === "number" ? peak : 0.2, wide = pk > 0.25;           // >= 900px wide: a stronger beam that reaches the desk
      coneStops[0].setAttribute("stop-opacity", pk);
      const a = (typeof deg === "number" ? deg : 90);
      const dist = Math.max(1, Y(110) - ly), L = Math.max(1, Y(336) - ly) * (wide ? 1.25 : 1.1), sp = 17 * Math.PI / 180, ar = a * Math.PI / 180;
      const p1 = [lx + L * Math.cos(ar - sp), ly + L * Math.sin(ar - sp)], p2 = [lx + L * Math.cos(ar + sp), ly + L * Math.sin(ar + sp)];
      cone.setAttribute("points", `${r2(lx)},${r2(ly)} ${r2(p1[0])},${r2(p1[1])} ${r2(p2[0])},${r2(p2[1])}`);
      coneG.setAttribute("x1", r2(lx + dist * (wide ? 0.2 : 0.45) * Math.cos(ar))); coneG.setAttribute("y1", r2(ly + dist * 0.45 * Math.sin(ar)));
      coneG.setAttribute("x2", r2(lx + L * Math.cos(ar))); coneG.setAttribute("y2", r2(ly + L * Math.sin(ar)));
    };

    // ---------- the desk line and the cast shadow (straight down: the one direction of the shadow)
    el("line", { x1: 0, y1: Y(336), x2: W, y2: Y(336), stroke: "#FECACA", "stroke-opacity": 0.22, "stroke-width": 1.5 }, svg);
    el("path", { d: `M${X(-170)} ${Y(336)} L${X(170)} ${Y(336)} L${X(150)} ${Y(368)} L${X(-150)} ${Y(368)} Z`, fill: "url(#ha-shadow)" }, svg);

    const pool = el("ellipse", { class: "hero-pool", cx: cx, cy: Y(338), rx: 210 * s, ry: 24 * s, fill: "url(#ha-pool)", display: "none" }, svg);
    const setPool = svg.setLight;
    svg.setLight = (lx, ly, deg, peak) => { setPool(lx, ly, deg, peak); if (peak > 0.25) pool.removeAttribute("display"); else pool.setAttribute("display", "none"); };
    // ---------- the figure (decorative)
    const fig = el("g", { "aria-hidden": "true" }, svg);
    // shoulders and the hood draped over them
    el("path", { d: D(["M", [-168, 336], "C", [-168, 276], [-136, 240], [-88, 226], "C", [-70, 220], [-62, 214], [-62, 214], "L", [62, 214], "C", [62, 214], [70, 220], [88, 226],
      "C", [136, 240], [168, 276], [168, 336], "Z"]), fill: "#2A0A0E" }, fig);
    el("path", { d: D(["M", [-64, 218], "C", [-84, 190], [-90, 150], [-80, 108], "C", [-68, 56], [-34, 24], [4, 22], "C", [46, 22], [78, 58], [88, 108],
      "C", [96, 150], [86, 192], [64, 218], "Z"]), fill: "#2A0A0E" }, fig);
    // the face area: a dark void, no features
    el("path", { d: D(["M", [-46, 196], "C", [-58, 164], [-56, 120], [-38, 92], "C", [-26, 72], [-10, 66], [4, 66], "C", [26, 66], [46, 84], [52, 112],
      "C", [58, 142], [54, 172], [42, 196], "C", [26, 208], [-30, 208], [-46, 196], "Z"]), fill: "url(#ha-void)" }, fig);
    // the shade: from the top (lit) down (darker), the same on both sides, since the light is overhead
    const shoulders = ["M", [-168, 336], "C", [-168, 276], [-136, 240], [-88, 226], "C", [-70, 220], [-62, 214], [-62, 214], "L", [62, 214], "C", [62, 214], [70, 220], [88, 226],
      "C", [136, 240], [168, 276], [168, 336], "Z"];
    el("path", { d: D(shoulders), fill: "url(#ha-shade)" }, fig);
    el("path", { d: D(["M", [-64, 218], "C", [-84, 190], [-90, 150], [-80, 108], "C", [-68, 56], [-34, 24], [4, 22], "C", [46, 22], [78, 58], [88, 108],
      "C", [96, 150], [86, 192], [64, 218], "Z"]), fill: "url(#ha-shade)" }, fig);
    // a fold in the hood
    el("path", { d: D(["M", [-30, 216], "C", [-22, 232], [-20, 246], [-24, 262]]), fill: "none", stroke: "#14040A", "stroke-width": 2.2 * s, "stroke-linecap": "round", "stroke-opacity": 0.8 }, fig);
    el("path", { d: D(["M", [30, 216], "C", [24, 232], [22, 246], [26, 262]]), fill: "none", stroke: "#14040A", "stroke-width": 2.2 * s, "stroke-linecap": "round", "stroke-opacity": 0.8 }, fig);
    // the rim light along the top curve of the hood, both sides, brightest on top; a fainter one along both shoulders
    el("path", { class: "hero-rim", d: D(["M", [-84, 138], "C", [-86, 118], [-82, 100], [-76, 82], "C", [-62, 46], [-34, 26], [4, 22], "C", [40, 24], [70, 48], [82, 84],
      "C", [88, 102], [90, 120], [88, 138]]), fill: "none", stroke: "url(#ha-rim)", "stroke-width": 3, "stroke-linecap": "round" }, fig);
    el("path", { d: D(["M", [-90, 226], "C", [-138, 240], [-168, 276], [-168, 318]]), fill: "none", stroke: "#FECACA", "stroke-width": 2, "stroke-linecap": "round", "stroke-opacity": 0.4 }, fig);
    el("path", { d: D(["M", [90, 226], "C", [138, 240], [168, 276], [168, 318]]), fill: "none", stroke: "#FECACA", "stroke-width": 2, "stroke-linecap": "round", "stroke-opacity": 0.4 }, fig);

    // ---------- icons and their dashed lines. Lines run over the shoulders and under the laptop lid.
    const side = compact ? { ...LEFT_C, ...RIGHT_C } : { ...LEFT, ...RIGHT };
    const ids = compact ? COMPACT : ICONS.map((i) => i.id);
    const rx = W * (compact ? 0.44 : 0.4), ry = H * (compact ? 0.38 : 0.4), cy = H * 0.52;
    const lines = el("g", { "aria-hidden": "true", fill: "none", stroke: "#FCA5A5", "stroke-opacity": 0.55, "stroke-width": 1.5, "stroke-dasharray": "4 5", "stroke-linecap": "round" }, svg);
    const lidTop = 252;
    const icons = [];
    ids.forEach((id, idx) => {
      const isLeft = id in (compact ? LEFT_C : LEFT);
      const a = side[id] * Math.PI / 180;
      let x = cx + rx * Math.cos(a), y = cy - ry * Math.sin(a);
      x = Math.max(24, Math.min(W - 24, x)); y = Math.max(24, Math.min(H - 24, y));
      icons.push({ id, x, y, isLeft, idx });
      const n = icons.filter((q) => q.isLeft === isLeft).length;                   // 1..4 on this side, in arc order
      const ex = X((isLeft ? -1 : 1) * (28 + n * 17)), ey = Y(lidTop + 6);
      const vx = ex - x, vy = ey - y, len = Math.hypot(vx, vy) || 1, k = 24 / len;   // starts 24px off the icon's centre, clear of its ring
      el("path", { d: `M${r2(x + vx * k)} ${r2(y + vy * k)} L${r2(ex)} ${r2(ey)}` }, lines);
    });

    // the laptop lid, from behind: the figure sits behind it; a small glowing seam along the hinge
    const lid = el("g", { "aria-hidden": "true" }, svg);
    el("path", { d: D(["M", [-124, 330], "L", [-112, lidTop], "Q", [-110, 246], [-102, 246], "L", [102, 246], "Q", [110, 246], [112, lidTop], "L", [124, 330], "Z"]), fill: "#3B0D14" }, lid);
    el("path", { d: D(["M", [-112, lidTop], "Q", [-110, 246], [-102, 246], "L", [102, 246], "Q", [110, 246], [112, lidTop], "L", [124, 330], "L", [-124, 330], "Z"]), fill: "url(#ha-lidtop)" }, lid);   // the lid's top is lit
    el("path", { d: D(["M", [-124, 330], "L", [124, 330]]), stroke: GOLD, "stroke-width": 3, "stroke-linecap": "round", fill: "none", "stroke-opacity": 0.95 }, lid);
    el("path", { d: D(["M", [-124, 336], "L", [124, 336]]), stroke: GOLD, "stroke-width": 8 * s, "stroke-linecap": "round", fill: "none", "stroke-opacity": 0.12 }, lid);
    el("circle", { cx: X(0), cy: Y(292), r: 9 * s, fill: "none", stroke: GOLD, "stroke-width": 1.5, "stroke-opacity": 0.8 }, lid);        // the lid's one mark: a ring and a sweep
    el("path", { d: D(["M", [0, 292], "L", [6.4, 285.6]]), stroke: GOLD, "stroke-width": 1.5, "stroke-linecap": "round", "stroke-opacity": 0.8 }, lid);
    el("circle", { cx: X(0), cy: Y(292), r: 1.6, fill: GOLD, "fill-opacity": 0.9 }, lid);

    // ---------- the icons themselves: links, 44px hit area, focus ring, label on hover/focus
    const links = el("g", { class: "hero-art-links", role: "list" }, svg);
    const labels = el("g", { class: "hero-art-labels" }, svg);                      // after the links: drawn on top of every icon
    for (const ic of icons) {
      const def = ICONS.find((q) => q.id === ic.id);
      const gold = o.gold === ic.id, col = gold ? GOLD : STROKE;
      const cnt = counts[ic.id];
      const name = cnt != null ? `${def.name}: ${cnt} ${def.unit || "in this window"}` : def.name;
      const a = el("a", { class: "hero-art-link", href: o.href ? o.href(def.to[0], def.to[1]) : `#/${def.to[0]}${def.to[1] ? "/" + def.to[1] : ""}`,
        "aria-label": name, "data-art": ic.id, role: "link" }, el("g", { role: "listitem" }, links));
      const g = el("g", { transform: `translate(${r2(ic.x)} ${r2(ic.y)})` }, a);
      el("circle", { class: "art-hit", r: 22, fill: "rgba(0,0,0,0)" }, g);
      el("circle", { class: "art-ring", r: 22, fill: "none", stroke: "#fff", "stroke-width": 2 }, g);
      el("circle", { r: 19, fill: "#5E1515", "fill-opacity": 0.6, stroke: col, "stroke-opacity": 0.35, "stroke-width": 1 }, g);
      const gi = el("g", { transform: `translate(-14 -14) scale(${28 / 24})`, fill: "none", stroke: col, "stroke-width": 1.5, "stroke-linecap": "round", "stroke-linejoin": "round" }, g);
      for (const d of def.d) el("path", { d }, gi);
      // the label, beside the icon, on its own top layer (so a neighbouring icon never covers it); shown on hover and on keyboard focus
      const text = cnt != null ? `${def.name}: ${cnt}` : def.name;
      const tw = Math.ceil(text.length * 7.3 + 20), th = 28;
      let lx = ic.isLeft ? 30 : -30 - tw;
      if (ic.x + lx < 4) lx = 30; else if (ic.x + lx + tw > W - 4) lx = -30 - tw;
      const lab = el("g", { class: "art-label", transform: `translate(${r2(ic.x + lx)} ${r2(ic.y - th / 2)})`, "aria-hidden": "true" }, labels);
      el("rect", { width: tw, height: th, rx: 8, fill: "rgba(20,4,8,.85)" }, lab);
      const t = el("text", { x: 10, y: 18.5, fill: "#FFF5F5", "font-size": 13, "font-weight": 600, "font-family": "inherit" }, lab);
      t.textContent = text;
      const on = () => lab.classList.add("is-on"), off = () => lab.classList.remove("is-on");
      a.addEventListener("mouseenter", on); a.addEventListener("mouseleave", off);
      a.addEventListener("focus", () => { if (a.matches(":focus-visible")) on(); }); a.addEventListener("blur", off);
    }
    return svg;
  }
  heroArt.ICONS = ICONS;
  return heroArt;
})();
