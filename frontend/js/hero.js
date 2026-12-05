// The Overview hero (App.hero): one monumental number, the leak-site claims in the window, set edge to edge, with the
// weekly shape of the window as a solid extruded ribbon on its own row under it. Specs sit in the four corners; one frosted dock
// holds the preset windows. The only ambient motion in the dashboard: the bars rise and the number counts once per page
// load; after that, a window change morphs the bars and counts the number (480ms). Reduced motion: the final state at once.
// The ribbon is decorative (aria-hidden); the same series is the "Claims over time" chart below.
App.hero = (() => {
  const { h, $, fmt } = App;
  const SVGNS = "http://www.w3.org/2000/svg";
  const MAX_BARS = 52, DEPTH = 6, GAP = 0.22, NUM_VH = 0.24;
  const C = { front: "#F87171", top: "#FCA5A5", side: "#DC2626" };
  const GOLD = { front: "#FBBF24", top: "#FDE68A", side: "#B45309" };      // the latest bar: ties the ribbon to the gold figures

  let el = null;              // section#hero
  let svg = null;             // svg.hero-obj, kept across renders so a window change can morph it
  let numEl = null;           // .hero-num of the current render
  let bars = [];              // [{ g, f, t, s }] path triplets
  let shown = [];             // normalised bar heights (0..1) as currently drawn
  let target = [];            // normalised bar heights the ribbon is heading for
  let shownNum = null;        // the number as currently drawn (a count in progress)
  let played = false;         // the first-load moment happens once per page load
  let wasHidden = true;
  let anim = null;            // { raf }
  let box = { w: 0, h: 0 };   // ribbon box in px
  let ro = null, fitRaf = 0;
  let lastWin = null;         // v17: "start|end" of the previous render, so only a window change decrypts the sentence
  let buckets = [], gran = "week";   // v17: the series behind the ribbon, for the OODA readout
  let leanEls = [];           // v17: [[element, max px]] that lean toward the pointer
  let artHost = null, art = null, artKey = "", artCounts = {};   // v16: the illustration (js/hero-art.js), drawn at its host's pixel size

  // ---------- easing: cubic-bezier solver, so the CSS tokens (--ease-out, --ease-settle) are the same curves here
  const bezier = (x1, y1, x2, y2) => {
    const ax = 1 - 3 * x2 + 3 * x1, bx = 3 * x2 - 6 * x1, cx = 3 * x1;
    const ay = 1 - 3 * y2 + 3 * y1, by = 3 * y2 - 6 * y1, cy = 3 * y1;
    const X = (t) => ((ax * t + bx) * t + cx) * t, Y = (t) => ((ay * t + by) * t + cy) * t;
    return (x) => {
      if (x <= 0) return 0;
      if (x >= 1) return 1;
      let lo = 0, hi = 1, t = x;
      for (let i = 0; i < 24; i++) { const d = X(t) - x; if (Math.abs(d) < 1e-4) break; if (d > 0) hi = t; else lo = t; t = (lo + hi) / 2; }
      return Y(t);
    };
  };
  const easeOut = bezier(0.2, 0.7, 0.2, 1), easeSettle = bezier(0.3, 1.15, 0.6, 1);

  // ---------- the data: at most 52 bars, consecutive buckets summed
  function aggregate(buckets) {
    const n = buckets.length, g = Math.max(1, Math.ceil(n / MAX_BARS)), out = [];
    for (let i = 0; i < n; i += g) out.push(buckets.slice(i, i + g).reduce((a, b) => a + (b.claims || 0), 0));
    const max = Math.max(1, ...out);
    return out.map((v) => v / max);
  }
  // old heights resampled to a new bar count (linear along the window), so a window change with a different number of bars still morphs
  function resample(arr, m) {
    if (arr.length === m) return arr.slice();
    if (!arr.length) return new Array(m).fill(0);
    return Array.from({ length: m }, (_, i) => {
      const p = m === 1 ? 0 : (i * (arr.length - 1)) / (m - 1), a = Math.floor(p), b = Math.min(arr.length - 1, a + 1);
      return arr[a] + (arr[b] - arr[a]) * (p - a);
    });
  }

  // ---------- the ribbon: three faces per bar, lit from the top-left
  const path = (cls, fill) => { const p = document.createElementNS(SVGNS, "path"); p.setAttribute("fill", fill); p.setAttribute("class", cls); return p; };
  function build(n) {
    svg.replaceChildren();
    bars = Array.from({ length: n }, (_, i) => {
      const g = document.createElementNS(SVGNS, "g");
      const P = i === n - 1 ? GOLD : C;
      const s = path("hs", P.side), f = path("hf", P.front), t = path("ht", P.top);   // side first, then front, then top: the top face overlaps both
      g.append(s, f, t);
      svg.appendChild(g);
      return { g, f, t, s };
    });
  }
  // draw: heights are 0..1 of the ribbon's tallest bar; the baseline is the bottom of the box
  function draw(hs) {
    const n = bars.length, W = box.w, H = box.h;
    if (!n || W <= 0 || H <= 0) return;
    const pitch = (W - DEPTH) / n, bw = pitch * (1 - GAP), maxH = Math.max(1, H - DEPTH);
    for (let i = 0; i < n; i++) {
      const v = hs[i] || 0;
      const x = i * pitch + (pitch - bw) / 2, hh = v > 0.0005 ? Math.max(2, v * maxH) : 0, y = H - hh, b = bars[i];
      if (hh <= 0) { b.g.setAttribute("visibility", "hidden"); continue; }
      b.g.removeAttribute("visibility");
      const r = (q) => q.toFixed(2);
      b.f.setAttribute("d", `M${r(x)} ${r(y)}H${r(x + bw)}V${r(H)}H${r(x)}Z`);
      b.t.setAttribute("d", `M${r(x)} ${r(y)}L${r(x + DEPTH)} ${r(y - DEPTH)}H${r(x + bw + DEPTH)}L${r(x + bw)} ${r(y)}Z`);
      b.s.setAttribute("d", `M${r(x + bw)} ${r(y)}L${r(x + bw + DEPTH)} ${r(y - DEPTH)}V${r(H - DEPTH)}L${r(x + bw)} ${r(H)}Z`);
    }
  }

  // ---------- the fit: the number is measured at 100px and scaled so its width is the hero's inner width (never vw), capped at 24vh
  function fit() {
    if (!el || el.classList.contains("hidden") || !numEl || !numEl.isConnected) return;
    const cs = getComputedStyle(el);
    const inner = el.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
    if (inner <= 0) return;
    const now = numEl.textContent;                       // a count may be in progress: fit to the final figure, not the part-way one
    numEl.textContent = fmt.int(Number(numEl.dataset.num));
    numEl.style.setProperty("--num-w", "max-content");
    numEl.style.setProperty("--num-size", "100px");
    const w100 = numEl.getBoundingClientRect().width;
    numEl.textContent = now;
    if (!w100) return;
    // The box is not the ink: negative letter-spacing and the side bearings of the first and last digit move the black off the box
    // by a few px. Measure the ink with canvas (at 100px) so the black, not the box, spans the content width.
    const text = fmt.int(Number(numEl.dataset.num)), fam = getComputedStyle(numEl).fontFamily, ls = -5.5;
    let lb = 0, ro = 0, ascent = null, asc = 0, desc = 0;
    try {
      const cx2 = document.createElement("canvas").getContext("2d");
      cx2.font = `900 100px ${fam}`;
      const a1 = cx2.measureText(text[0]), z1 = cx2.measureText(text[text.length - 1]), whole = cx2.measureText(text), zero = cx2.measureText("0");
      lb = -a1.actualBoundingBoxLeft;                                           // gap from the box's left edge to the first digit's black
      ro = z1.actualBoundingBoxRight - z1.width - ls;                           // how far the last digit's black runs past the box's right edge
      if (whole.fontBoundingBoxAscent != null) { asc = whole.fontBoundingBoxAscent; desc = whole.fontBoundingBoxDescent; ascent = zero.actualBoundingBoxAscent; }
    } catch (e) { /* no canvas: fall back to the box */ }
    const inkW100 = w100 - lb + ro;
    let size = (100 * inner) / inkW100;
    const lh = 0.78;
    size = Math.min(size, (NUM_VH * innerHeight) / lh);
    numEl.style.setProperty("--num-size", size.toFixed(2) + "px");
    const k = size / 100, nw = w100 * k;
    numEl.style.setProperty("--num-w", nw.toFixed(2) + "px");
    numEl.style.setProperty("--num-shift", (-lb * k).toFixed(2) + "px");
    numEl.parentNode.style.setProperty("--ink-w", (inkW100 * k).toFixed(2) + "px");              // the ribbon spans exactly the number's ink
    // the ribbon sits in the flow under the number (CSS sets its width and height); its drawing box is its own rect
    const sr = svg.getBoundingClientRect();
    box = { w: Math.round(sr.width), h: Math.round(sr.height) };
    svg.setAttribute("viewBox", `0 0 ${box.w} ${box.h}`);
    if (!anim) draw(shown);
    drawArt();
    if (App.glass && App.glass.update) App.glass.update();
  }
  // v16: the illustration is drawn at exactly its host's size (so its icons are 28px at any width) and redrawn when that size, the
  // four-or-eight icon choice or the figures change. The key light is set on #hero as --light-x/--light-y (px from the hero's top-left) and
  // --cone-angle (deg clockwise from +x, the cone's axis toward the figure's head); the SVG fallback cone uses the same numbers.
  function drawArt() {
    if (!el || !artHost || !artHost.isConnected || typeof App.heroArt !== "function") return;
    const hr = el.getBoundingClientRect(), ar = artHost.getBoundingClientRect();
    const w = Math.round(ar.width), hh = Math.round(ar.height);
    if (w <= 0 || hh <= 0) return;
    const compact = matchMedia("(max-width: 640px)").matches;
    const key = `${w}x${hh}${compact ? "c" : ""}${JSON.stringify(artCounts)}`;
    if (!art || key !== artKey || art.parentNode !== artHost) {
      const hadFocus = artHost.contains(document.activeElement) ? document.activeElement.getAttribute("data-art") : null;
      art = App.heroArt({ w, h: hh, compact, counts: artCounts, gold: null, href: App.href });
      artKey = key;
      artHost.replaceChildren(art);
      if (hadFocus) { const a = art.querySelector(`[data-art="${hadFocus}"]`); if (a) a.focus({ preventScroll: true }); }
    }
    const lx = hr.width * 0.12, ly = -hr.height * 0.10;                      // the key light: top-left, above the box
    const hx = ar.left - hr.left + art.head.x, hy = ar.top - hr.top + art.head.y;
    const deg = Math.atan2(hy - ly, hx - lx) * 180 / Math.PI;
    el.style.setProperty("--light-x", lx.toFixed(1) + "px");
    el.style.setProperty("--light-y", ly.toFixed(1) + "px");
    el.style.setProperty("--cone-angle", deg.toFixed(2) + "deg");
    art.setLight(lx - (ar.left - hr.left), ly - (ar.top - hr.top), deg);
  }
  const scheduleFit = () => { if (fitRaf) return; fitRaf = requestAnimationFrame(() => { fitRaf = 0; fit(); }); };

  // ---------- motion
  function stop() { if (anim) { cancelAnimationFrame(anim.raf); anim = null; } }
  // play: bars from `from` to `to`, the number from `n0` to `n1`. mode "rise": left to right, 40ms stagger, 420ms settle each, number 900ms.
  // mode "morph": all together, 480ms, number 480ms. Nothing runs longer than 1.2s.
  function play(from, to, n0, n1, mode) {
    stop();
    const n = to.length;
    const rise = mode === "rise";
    const stag = (i) => Math.min(i * 40, 280);
    const total = rise ? Math.max(stag(n - 1) + 420, 900) : 480;
    const t0 = performance.now();
    if (numEl) numEl.textContent = fmt.int(n0);
    const step = (now) => {
      const el_ = now - t0;
      shown = to.map((v, i) => {
        const p = rise ? Math.min(1, Math.max(0, (el_ - stag(i)) / 420)) : Math.min(1, el_ / 480);
        const e = rise ? easeSettle(p) : easeOut(p);
        return Math.max(0, from[i] + (v - from[i]) * e);
      });
      draw(shown);
      const np = Math.min(1, el_ / (rise ? 900 : 480));
      shownNum = n0 + (n1 - n0) * easeOut(np);
      if (numEl && numEl.isConnected) numEl.textContent = fmt.int(shownNum);
      if (el_ >= total) { shown = to.slice(); shownNum = n1; draw(shown); if (numEl) numEl.textContent = fmt.int(n1); anim = null; return; }
      anim.raf = requestAnimationFrame(step);
    };
    anim = { raf: requestAnimationFrame(step) };
  }

  // ---------- v17: lean toward the pointer, and the OODA readout over the ribbon
  // Lean: the number and ribbon move up to 6px, the corner specs up to 3px, toward the pointer (a spring, so they ease in and back).
  // It uses the `translate` property, which leaves the fit, the morph and the WebGL glass (it only reads the dock) untouched.
  const animOn = () => App.motion.ok() && !(App.fx && typeof App.fx.on === "function" && !App.fx.on());
  const lean = { x: 0, y: 0, vx: 0, vy: 0, tx: 0, ty: 0, raf: 0 };
  function leanPaint() {
    const rest = Math.abs(lean.x) < 0.002 && Math.abs(lean.y) < 0.002 && lean.tx === 0 && lean.ty === 0;
    for (const [n, px] of leanEls) {
      if (!n.isConnected) continue;
      if (rest) n.style.removeProperty("translate");
      else n.style.setProperty("translate", `${(lean.x * px).toFixed(2)}px ${(lean.y * px).toFixed(2)}px`);
    }
  }
  function leanStep() {
    lean.raf = 0;
    lean.vx = (lean.vx + (lean.tx - lean.x) * 0.18) * 0.75; lean.vy = (lean.vy + (lean.ty - lean.y) * 0.18) * 0.75;
    lean.x += lean.vx; lean.y += lean.vy;
    const live = Math.abs(lean.tx - lean.x) > 0.002 || Math.abs(lean.ty - lean.y) > 0.002 || Math.abs(lean.vx) > 0.002 || Math.abs(lean.vy) > 0.002;
    if (live) lean.raf = requestAnimationFrame(leanStep);
    else { lean.x = lean.tx; lean.y = lean.ty; lean.vx = lean.vy = 0; }
    leanPaint();
  }
  function leanTo(nx, ny) {
    lean.tx = nx; lean.ty = ny;
    if (!animOn()) { if (lean.raf) { cancelAnimationFrame(lean.raf); lean.raf = 0; } lean.x = lean.tx = 0; lean.y = lean.ty = 0; lean.vx = lean.vy = 0; leanPaint(); return; }
    if (!lean.raf) lean.raf = requestAnimationFrame(leanStep);
  }
  // the end of a bucket (inclusive), as in Charts.timeBars
  function bucketEnd(t) {
    const d = new Date(t + (t.length === 7 ? "-01" : "") + "T00:00:00Z");
    if (gran === "month") d.setUTCMonth(d.getUTCMonth() + 1); else d.setUTCDate(d.getUTCDate() + (gran === "week" ? 7 : 1));
    return new Date(d - 864e5).toISOString().slice(0, 10);
  }
  // the readout for the ribbon bar under the pointer: one bar is one bucket, or the sum of a few consecutive buckets when the window is long
  function ribbonInfo(evt) {
    const n = bars.length;
    if (!svg || !n || !buckets.length || !svg.isConnected) return null;
    const sr = svg.getBoundingClientRect();
    if (!sr.width || !sr.height || !box.w) return null;
    const k = sr.width / box.w, pitch = (box.w - DEPTH) / n;
    const px = (evt.clientX - sr.left) / k;
    if (px < 0 || px > pitch * n + DEPTH || evt.clientY < sr.top - DEPTH || evt.clientY > sr.bottom + 2) return null;
    const i = Math.max(0, Math.min(n - 1, Math.floor(px / pitch)));
    const g = Math.max(1, Math.ceil(buckets.length / MAX_BARS)), from = i * g, to = Math.min(buckets.length, from + g);
    const part = buckets.slice(from, to);
    if (!part.length) return null;
    const total = part.reduce((a, b) => a + (b.claims || 0), 0);
    const noun = total === 1 ? "claim" : "claims", t0 = part[0].t;
    const first = gran === "month" ? fmt.month(t0) : fmt.date(t0);
    const text = part.length === 1
      ? `${gran === "day" ? "Day of" : gran === "week" ? "Week of" : "Month of"} ${first}: ${fmt.int(total)} ${noun}`
      : `${first} to ${fmt.date(bucketEnd(part[part.length - 1].t))}: ${fmt.int(total)} ${noun}`;
    const cx = sr.left + (i * pitch + pitch / 2) * k;
    return { text, cx, top: sr.top - DEPTH * k, bottom: sr.bottom, bounds: el.getBoundingClientRect(), tone: "dark" };
  }
  let wired = null;
  function wire() {
    if (!el || wired === el) return;
    wired = el;
    el.addEventListener("pointermove", (evt) => {
      if (evt.pointerType === "touch") return;
      const r = el.getBoundingClientRect();
      if (r.width && r.height) leanTo(Math.max(-1, Math.min(1, (evt.clientX - r.left - r.width / 2) / (r.width / 2))), Math.max(-1, Math.min(1, (evt.clientY - r.top - r.height / 2) / (r.height / 2))));
    });
    el.addEventListener("pointerleave", (evt) => { if (evt.pointerType !== "touch") leanTo(0, 0); });
    if (App.ooda) App.ooda.attach(el, ribbonInfo);
    if (App.fx && typeof App.fx.onChange === "function") App.fx.onChange(() => { if (!animOn()) leanTo(0, 0); });
  }

  // ---------- the pieces
  // 22px line icons before the corner labels: drawn in the label colour (currentColor), decorative
  function icon(kind, dir) {
    const s = document.createElementNS(SVGNS, "svg");
    s.setAttribute("class", "hero-ico"); s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("width", "22"); s.setAttribute("height", "22");
    s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
    const add = (tag, a) => { const e = document.createElementNS(SVGNS, tag); for (const k in a) e.setAttribute(k, a[k]); s.appendChild(e); };
    if (kind === "actors") { const u = document.createElementNS(SVGNS, "use"); u.setAttribute("href", "#i-actors"); s.appendChild(u); }
    else if (kind === "trend") add("polyline", { points: dir > 0 ? "3,17 9,11 13,14 21,6" : dir < 0 ? "3,7 9,13 13,10 21,18" : "3,12 21,12" });
    else if (kind === "globe") { add("circle", { cx: 12, cy: 12, r: 9 }); add("ellipse", { cx: 12, cy: 12, rx: 4, ry: 9 }); add("line", { x1: 12, y1: 3, x2: 12, y2: 21 }); add("line", { x1: 3, y1: 12, x2: 21, y2: 12 }); }
    else if (kind === "podium") { add("rect", { x: 3, y: 13, width: 5, height: 8 }); add("rect", { x: 9.5, y: 6, width: 5, height: 15 }); add("rect", { x: 16, y: 10, width: 5, height: 11 }); }
    return s;
  }
  function spec(cls, label, valueNode, small, ico) {
    return h("dl", { class: `hero-spec ${cls}` }, h("dt", {}, ico || null, h("span", { text: label })), h("dd", {}, valueNode, small ? h("small", { text: small }) : null));
  }
  // the dock: the same preset buttons as the time-window panel (a click on one is a click on the original, so the one handler
  // and the one list of presets stay in core.js), plus "Custom dates", which takes you to the date fields
  function dock() {
    const keepFocus = el && el.contains(document.activeElement) ? document.activeElement.textContent : null;
    const KEEP = ["30 days", "90 days", "12 months", "All"];                      // the year presets stay in the time-window panel below
    const orig = [...document.querySelectorAll("#presets button")].filter((o) => KEEP.includes(o.textContent));
    const btns = orig.map((o) => h("button", { type: "button", "aria-pressed": o.getAttribute("aria-pressed") || "false", text: o.textContent,
      onclick: () => o.click() }));
    btns.push(h("button", { type: "button", class: "hero-custom", text: "Custom dates", onclick: () => {
      const w = $("section.window"), d = $("#d-start");
      if (w) w.scrollIntoView({ block: "center", behavior: App.motion.behavior() });
      if (d) d.focus({ preventScroll: true });
    } }));
    const d = h("div", { class: "hero-dock", role: "group", "aria-label": "Time window" }, btns);
    if (keepFocus) { const b = btns.find((x) => x.textContent === keepFocus); if (b) requestAnimationFrame(() => b.focus({ preventScroll: true })); }
    return d;
  }

  function render({ ov, ser, counts }) {
    if (!el) el = $("#hero");
    if (!el) return;
    if (!svg) { svg = document.createElementNS(SVGNS, "svg"); svg.setAttribute("class", "hero-obj"); svg.setAttribute("aria-hidden", "true"); svg.setAttribute("focusable", "false"); }
    const prior = ov.prior;
    const ch = prior ? fmt.change(ov.claims, prior.claims, prior.comparable) : null;
    const priorDays = prior ? fmt.int(fmt.days(prior.start, prior.end)) : "";
    const kpi = (id, n, f = "int") => ({ "data-key": `kpi-${id}`, "data-num": n, "data-fmt": f });

    const num = h("span", { class: "hero-num", ...kpi("claims", ov.claims), text: fmt.int(ov.claims) });
    const line = h("span", { class: "hero-line" }, `leak-site ${ov.claims === 1 ? "claim" : "claims"} between `,
      h("span", { class: "hero-date", text: fmt.date(ov.start) }), " and ", h("span", { class: "hero-date", text: fmt.date(ov.end) }));
    artCounts = Object.assign({ claims: fmt.int(ov.claims) }, counts || {});
    artHost = h("div", { class: "hero-art" });
    const h1 = h("h1", { class: "hero-h", id: "hero-h" }, num, svg, line);      // the ribbon sits between the number and the sentence

    const specs = [
      spec("tl", ov.actors === 1 ? "Group posting" : "Groups posting", h("span", kpi("actors", ov.actors), fmt.int(ov.actors)), null, icon("actors")),
    ];
    if (ch) {
      if (ch.c != null) specs.push(spec("tr", `On the previous ${priorDays} days (${fmt.int(prior.claims)})`,
        h("span", { class: ch.c > 0 ? "up" : ch.c < 0 ? "down" : "", ...kpi("change", ch.c * 100, "pct"), text: ch.text }), null, icon("trend", ch.c)));
      else if (ch.incomparable) specs.push(spec("tr", `Previous ${priorDays} days, not comparable`, h("span", { text: fmt.int(prior.claims) }), null, icon("trend", 0)));
      else specs.push(spec("tr", `Previous ${priorDays} days`, h("span", { text: ch.text }), null, icon("trend", 0)));
    }
    specs.push(spec("bl", ov.countries === 1 ? "Victim country" : "Victim countries", h("span", kpi("countries", ov.countries), fmt.int(ov.countries)),
      `known for ${fmt.pct(ov.with_country / (ov.claims || 1))} of claims`, icon("globe")));
    if (ov.top_actor) specs.push(spec("br", "Posted the most", h("a", { "data-key": "kpi-top", href: App.href("actors", ov.top_actor.id), text: ov.top_actor.name }),
      fmt.plural(ov.top_actor.claims, "claim"), icon("podium")));

    el.classList.remove("hidden");
    el.replaceChildren(artHost, h1, ...specs, dock());
    numEl = num;
    buckets = ser.buckets || []; gran = ser.granularity || "week";
    leanEls = [[num, 6], [svg, 6], ...[...el.querySelectorAll(".hero-spec")].map((s) => [s, 3])];
    lean.x = lean.y = lean.vx = lean.vy = lean.tx = lean.ty = 0;
    if (lean.raf) { cancelAnimationFrame(lean.raf); lean.raf = 0; }
    wire();

    // the ribbon's new heights, and where it starts from
    const to = aggregate(ser.buckets || []);
    if (bars.length !== to.length) build(to.length);
    const motionOk = App.motion.ok();
    const first = !played;
    const wasShown = !wasHidden;
    wasHidden = false;
    fit();
    stop();
    if (!motionOk) { shown = to.slice(); shownNum = ov.claims; draw(shown); }
    else if (first) {
      played = true;
      shown = new Array(to.length).fill(0); draw(shown);
      play(shown, to, prior && prior.claims != null ? prior.claims : 0, ov.claims, "rise");
    } else if (wasShown && shownNum != null && (shownNum !== ov.claims || shown.some((v, i) => Math.abs(v - (to[i] ?? 0)) > 0.002 || shown.length !== to.length))) {
      const from = resample(shown, to.length);
      shown = from; draw(shown);
      play(from, to, shownNum, ov.claims, "morph");
    } else { shown = to.slice(); shownNum = ov.claims; draw(shown); }
    target = to;

    if (typeof ResizeObserver !== "undefined") {
      if (!ro) ro = new ResizeObserver(scheduleFit);
      ro.disconnect(); ro.observe(el); ro.observe(h1); ro.observe(artHost);      // the hero itself, and the number's block (the grid can move it without resizing the hero)
    } else addEventListener("resize", scheduleFit);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(scheduleFit);
    if (App.glass && App.glass.update) App.glass.update();
    // v17: a window change (not the first load, not a redraw of the same window) decrypts the sentence
    const winKey = `${ov.start}|${ov.end}`;
    if (lastWin !== null && lastWin !== winKey && typeof App.decrypt === "function") App.decrypt(line);
    lastWin = winKey;
  }

  function hide() {
    if (!el) el = $("#hero");
    if (!el) return;
    stop();
    el.classList.add("hidden");
    art = null; artKey = ""; artHost = null;
    el.replaceChildren();                       // off the page for good: no second h1 for tools that read hidden markup
    wasHidden = true;
    shownNum = null;
  }

  App.onRender((st) => { if (st.page !== "overview") hide(); });
  return { render, hide };
})();
