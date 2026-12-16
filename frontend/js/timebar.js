// The time window: every week of claims across all data, with the selected window brushed in amber.
// Pointer: drag inside the window to move it, drag its edges to resize, drag elsewhere to draw a new one.
// Keyboard (the bar is focusable): Left/Right move the window a week, Shift+Left/Right move its end,
// Alt+Left/Right move its start, Home/End jump to the start or end of the data. The presets and date
// fields above do the same without any dragging (WCAG 2.5.7).
const Timebar = (() => {
  let el, data = [], events = [], x, svg, sel = [null, null], first, last;
  // "claims": leak-site claims per week (every page but News). "news": news documents per week, with the years
  // before news coverage starts shaded, so a window there visibly has nothing to show.
  let mode = "claims", news = null;
  const H = 72, M = { t: 10, b: 20 };
  const DAY = 864e5;
  const LABEL = {
    claims: "Claims per week across all data, with the current window highlighted.",
    news: "News articles, posts and digests per week, with the current window highlighted. News coverage starts later than the leak-site claims; the earlier years are shaded.",
  };
  const KEYS = " Drag to choose a window, or use the keyboard: Left and Right arrows move it a week, Shift with an arrow changes its end, Home and End jump to the start or end of the data.";

  async function init(container, meta) {
    el = container;
    first = meta.first; last = meta.last;
    const r = await fetch(`/api/series?start=${first}&end=${last}&granularity=week`).then((r) => r.json());
    data = r.buckets.map((b) => ({ t: new Date(b.t + "T00:00:00Z"), v: b.claims }));
    events = r.events;
    news = null;                                  // the data changed: fetch the news volume again when needed
    if (!el.dataset.wired) { wireKeys(); el.dataset.wired = "1"; }
    if (mode === "news") await loadNews();
    draw();
  }

  async function loadNews() {
    try {
      const r = await fetch("/api/news/volume").then((r) => r.json());
      news = { first: r.first, last: r.last, bars: r.buckets.map((b) => ({ t: new Date(b.t + "T00:00:00Z"), v: b.documents })) };
    } catch (e) {
      news = { first: null, last: null, bars: [] };   // no news layer: the bar stays empty rather than wrong
    }
  }

  async function setMode(m) {
    if (m === mode) return;
    mode = m;
    if (el) el.setAttribute("aria-label", LABEL[mode] + KEYS);
    if (mode === "news" && !news) await loadNews();
    draw();
  }

  function draw() {
    if (!el) return;
    el.replaceChildren();
    const W = el.clientWidth;
    svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("aria-hidden", "true");
    const t0 = new Date(first + "T00:00:00Z"), t1 = new Date(Date.parse(last) + DAY);
    x = d3.scaleUtc([t0, t1], [0, W]);
    const bars = mode === "news" && news ? news.bars.filter((d) => d.t >= t0 && d.t < t1) : data;
    const y = d3.scaleLinear([0, d3.max(bars, (d) => d.v) || 1], [H - M.b, M.t]);
    const bw = Math.max(1, (W / Math.max(1, (t1 - t0) / (7 * DAY))) - 0.6);
    if (mode === "news" && news) {
      // the years with leak-site claims but no news yet
      const nf = news.first ? new Date(news.first + "T00:00:00Z") : t1;
      if (nf > t0) {
        const xe = x(nf > t1 ? t1 : nf);
        const g = svg.append("g").attr("class", "nocover");
        g.append("rect").attr("x", 0).attr("y", M.t - 2).attr("width", xe).attr("height", H - M.b - M.t + 2);
        // at the left edge: the right end of the shaded years is where the window and event markers usually are;
        // dropped when it would run into a marker or past the shading (narrow screens), the shading says it anyway
        const tx = g.append("text").attr("x", 8).attr("y", (H - M.b + M.t) / 2 + 4)
          .text(news.first ? `No news coverage before ${App.fmt.date(news.first)}` : "No news coverage yet");
        const right = 8 + tx.node().getComputedTextLength();
        const firstEv = Math.min(...events.map((e) => x(new Date(e.date + "T00:00:00Z"))).filter((v) => v > 8), Infinity);
        if (right > xe - 6 || right > firstEv - 6) tx.remove();
      }
    }
    svg.append("g").selectAll("rect").data(bars).join("rect").attr("class", "bar")
      .attr("x", (d) => x(d.t)).attr("width", bw).attr("y", (d) => y(d.v)).attr("height", (d) => y(0) - y(d.v));
    const ax = svg.append("g").attr("class", "tick").attr("transform", `translate(0,${H - M.b + 2})`);
    for (const t of x.ticks(d3.utcYear.every(1))) {
      ax.append("text").attr("x", x(t) + 3).attr("y", 13).text(t.getUTCFullYear());
      ax.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", 0).attr("y2", 5);
    }
    const ev = svg.append("g").attr("class", "ev");
    for (const e of events) {
      const ex = x(new Date(e.date + "T00:00:00Z"));
      const g = ev.append("g")
        .on("pointerenter", (evt) => App.tip.show(evt, App.fmt.date(e.date), e.label, [{ text: "Reference event (curated, with a primary source)" }]))
        .on("pointerleave", App.tip.hide);
      g.append("line").attr("x1", ex).attr("x2", ex).attr("y1", M.t - 5).attr("y2", H - M.b);
      g.append("circle").attr("cx", ex).attr("cy", M.t - 5).attr("r", 3.5);
      g.append("rect").attr("x", ex - 10).attr("y", 0).attr("width", 20).attr("height", H - M.b).attr("fill", "transparent");
    }
    svg.append("rect").attr("class", "ghostwin").attr("y", M.t - 2).attr("height", H - M.b - M.t + 2).attr("display", "none");
    const hint = "Drag to move the window, drag an edge to resize";
    svg.append("rect").attr("class", "brushwin").attr("y", M.t - 2).attr("height", H - M.b - M.t + 2).append("title").text(hint);
    svg.append("rect").attr("class", "handle left").attr("y", M.t + 6).attr("height", H - M.b - M.t - 10).attr("width", 6).append("title").text(hint);
    svg.append("rect").attr("class", "handle right").attr("y", M.t + 6).attr("height", H - M.b - M.t - 10).attr("width", 6).append("title").text(hint);
    // grips: three short lines on each handle and in the middle of the window say "this can be dragged"
    for (const side of ["left", "right"]) {
      const g = svg.append("g").attr("class", `grips ${side}`);
      for (const dx of [-1.6, 0, 1.6]) g.append("line").attr("y1", (H - M.b + M.t) / 2 - 5).attr("y2", (H - M.b + M.t) / 2 + 5).attr("data-dx", dx);
    }
    const cg = svg.append("g").attr("class", "cgrip");
    cg.append("rect").attr("width", 14).attr("height", 18).attr("rx", 3).attr("y", (H - M.b + M.t) / 2 - 9);
    for (const dx of [-3, 0, 3]) cg.append("line").attr("y1", (H - M.b + M.t) / 2 - 5).attr("y2", (H - M.b + M.t) / 2 + 5).attr("data-dx", dx);
    // wide invisible grips so the handles are easy to catch (24px, WCAG 2.5.8)
    svg.append("rect").attr("class", "grip left").attr("y", 0).attr("height", H - M.b).attr("width", 24);
    svg.append("rect").attr("class", "grip right").attr("y", 0).attr("height", H - M.b).attr("width", 24);
    wireDrag(W);
    paint();
  }

  function paint() {
    if (!svg || !sel[0]) return;
    const a = x(new Date(sel[0] + "T00:00:00Z")), b = x(new Date(Date.parse(sel[1]) + DAY));
    svg.select(".brushwin").attr("x", a).attr("width", Math.max(2, b - a));
    svg.select(".handle.left").attr("x", a - 3);
    svg.select(".handle.right").attr("x", b - 3);
    for (const [side, cx] of [["left", a], ["right", b]]) svg.selectAll(`.grips.${side} line`).attr("x1", function () { return cx + +this.dataset.dx; }).attr("x2", function () { return cx + +this.dataset.dx; });
    const mid = (a + b) / 2, wide = b - a > 44;                 // the centre grip needs room; a narrow window has just its handles
    svg.select(".cgrip").attr("display", wide ? null : "none");
    svg.select(".cgrip rect").attr("x", mid - 7);
    svg.selectAll(".cgrip line").attr("x1", function () { return mid + +this.dataset.dx; }).attr("x2", function () { return mid + +this.dataset.dx; });
    svg.select(".grip.left").attr("x", a - 12);
    svg.select(".grip.right").attr("x", b - 12);
    svg.selectAll(".bar").classed("in", (d) => d.t >= new Date(Date.parse(sel[0]) - 6 * DAY) && d.t <= new Date(sel[1] + "T00:00:00Z"));
  }

  const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
  const clamp = (d) => (d < first ? first : d > last ? last : d);

  // Fling: let go of the window with speed and it keeps gliding, slowing to a stop, and stops dead at the edge of the data.
  // The brush and the label follow the glide; the window is set once, when it stops, on whole days. A new press cancels it.
  let glide = null;
  function stopGlide(commit) {
    if (!glide) return;
    const g = glide; glide = null;
    g.cancel();
    if (commit && (sel[0] !== g.from[0] || sel[1] !== g.from[1])) App.setWindow(sel[0], sel[1]);
  }
  function startGlide(v) {
    const len = Date.parse(sel[1]) - Date.parse(sel[0]), t0 = Date.parse(first), t1 = Date.parse(last);
    let a = Date.parse(sel[0]);                          // float ms, so slow glides don't lose their fractions to whole days
    const perPx = x.invert(1) - x.invert(0);             // ms per pixel
    const from = [...sel];
    const run = App.motion.decay([v, 0], (dx) => {
      a += dx * perPx;
      let wall = false;
      if (a < t0) { a = t0; wall = true; }                // stops dead at the edge of the data
      if (a + len > t1) { a = t1 - len; wall = true; }
      const day = Math.round(a / DAY) * DAY;
      sel = [iso(day), iso(day + len)];
      paint();
      App.ghostLabel(App.spanText(sel[0], sel[1]));
      return wall ? false : undefined;
    }, { onEnd: () => stopGlide(true) });
    glide = { from, cancel: () => { run.cancel(); App.realLabel(); } };
  }

  function wireDrag(W) {
    let mode = null, x0 = 0, s0 = null;
    const vel = App.motion.velocity();
    const toDay = (px) => iso(x.invert(Math.max(0, Math.min(W, px))));
    svg.on("pointerdown", (evt) => {
      stopGlide(true);                                   // grabbing a gliding window stops it where it is
      const [px] = d3.pointer(evt);
      const a = x(new Date(sel[0] + "T00:00:00Z")), b = x(new Date(Date.parse(sel[1]) + DAY));
      mode = Math.abs(px - a) < 12 ? "left" : Math.abs(px - b) < 12 ? "right" : (px > a && px < b) ? "move" : "new";
      x0 = px; s0 = [...sel];
      vel.reset(); vel.push(px);
      el.dataset.drag = mode;
      if (mode === "new") sel = [clamp(toDay(px)), clamp(toDay(px))];
      svg.node().setPointerCapture(evt.pointerId);
      paint();
    });
    svg.on("pointermove", (evt) => {
      if (!mode) return;
      const [px] = d3.pointer(evt);
      vel.push(px);
      if (mode === "move") {
        const dd = Math.round((x.invert(px) - x.invert(x0)) / DAY);
        const len = (Date.parse(s0[1]) - Date.parse(s0[0])) / DAY;
        let a = iso(Date.parse(s0[0]) + dd * DAY);
        if (a < first) a = first;
        let b = iso(Date.parse(a) + len * DAY);
        if (b > last) { b = last; a = iso(Date.parse(b) - len * DAY); }
        sel = [a, b];
      } else if (mode === "left") sel = [clamp(toDay(px)) <= sel[1] ? clamp(toDay(px)) : sel[1], sel[1]];
      else if (mode === "right") sel = [sel[0], clamp(toDay(px)) >= sel[0] ? clamp(toDay(px)) : sel[0]];
      else { const d = clamp(toDay(px)), o = clamp(toDay(x0)); sel = d < o ? [d, o] : [o, d]; }
      paint();
    });
    const end = () => {
      if (!mode) return;
      const was = mode;
      mode = null;
      delete el.dataset.drag;
      if (sel[0] === sel[1] && was === "new") sel = s0;           // a click, not a drag
      paint();
      if (sel[0] === s0[0] && sel[1] === s0[1]) return;
      const [v] = vel.get();                                      // px/ms over the last 80ms before release
      if (was === "move" && Math.abs(v) > 0.25 && App.motion.ok()) { startGlide(v); return; }
      App.setWindow(sel[0], sel[1]);
    };
    svg.on("pointerup pointercancel", end);
  }

  function wireKeys() {
    el.addEventListener("keydown", (evt) => {
      if (!sel[0]) return;
      const step = (evt.key === "ArrowLeft" ? -7 : evt.key === "ArrowRight" ? 7 : 0) * DAY;
      let [a, b] = [Date.parse(sel[0]), Date.parse(sel[1])];
      if (evt.key === "Home") { b = b - a + Date.parse(first); a = Date.parse(first); }
      else if (evt.key === "End") { a = Date.parse(last) - (b - a); b = Date.parse(last); }
      else if (!step) return;
      else if (evt.shiftKey) b += step;
      else if (evt.altKey) a += step;
      else { a += step; b += step; }
      evt.preventDefault();
      let s = clamp(iso(a)), e = clamp(iso(b));
      if (s > e) [s, e] = [e, s];
      if (s === sel[0] && e === sel[1]) return;
      sel = [s, e];
      paint();
      App.setWindow(s, e);
    });
  }

  // feedforward: a dashed outline of where a preset would put the window (null removes it)
  function ghost(s, e) {
    if (!svg) return;
    const g = svg.select(".ghostwin");
    if (!s) { g.attr("display", "none"); return; }
    const a = x(new Date(s + "T00:00:00Z")), b = x(new Date(Date.parse(e) + DAY));
    g.attr("x", a).attr("width", Math.max(2, b - a)).attr("display", null);
  }

  return { init, setMode, redraw: draw, ghost, update(s, e) { if (glide) return; sel = [s, e]; paint(); },
    get newsRange() { return news && news.first ? [news.first, news.last] : null; } };
})();

// v21 window card. Three small jobs that belong to the time-window section but not to the bar itself:
//   1. The freshness line under the presets: "Presets count back from the newest data, 27 Nov 2026." (the presets are built in core.js
//      from meta.last, not from today's date, and until now only the sidebar's small text said how old that is).
//   2. A phone (640px and narrower): the card is one line, "28 Nov 2025 to 27 Nov 2026, 365 days", and a "Change" button that expands
//      the presets, the dates and the bar. Open or closed is remembered for the session (sessionStorage "window-card").
//      App.windowCard.expand() opens it, for the callers that need #d-start on screen ("Change window" in the context bar, the hero's "Custom dates").
//   3. The tip that shows what the time bar does (js/alive.js) is shown once per browser: the reader's first sight of it is
//      remembered at once (alive.js remembers it only when the tip is closed, so a tip nobody closed came back on every visit).
App.windowCard = (() => {
  const { $ } = App;
  const KEY = "window-card";
  const mq = window.matchMedia ? matchMedia("(max-width: 640px)") : null;
  const phone = () => !!(mq && mq.matches);
  const saved = () => { try { return sessionStorage.getItem(KEY); } catch (e) { return null; } };
  const save = (v) => { try { sessionStorage.setItem(KEY, v); } catch (e) { /* private mode: it lasts until reload */ } };
  let open = saved() === "open";

  function paint() {
    const card = $("#window-card"), btn = $("#window-change");
    if (!card || !btn) return;
    const collapsed = phone() && !open;
    card.classList.toggle("is-collapsed", collapsed);
    btn.setAttribute("aria-expanded", String(!collapsed));
    btn.textContent = collapsed ? "Change" : "Done";
    const line = $("#window-phone-line");
    if (line && App.windowText) line.textContent = App.windowText();
  }
  function set(v, focusBtn) {
    open = !!v;
    save(open ? "open" : "closed");
    paint();
    if (focusBtn) $("#window-change")?.focus({ preventScroll: true });
  }

  function note() {
    const el = $("#presets-note"), last = App.meta && App.meta.last;
    if (el && last) el.textContent = `Presets count back from the newest data, ${App.fmt.date(last)}.`;
  }

  function start() {
    const btn = $("#window-change");
    if (!btn) return;
    btn.addEventListener("click", () => set(!open, false));
    const span = $("#window-span");
    if (span && "MutationObserver" in window) new MutationObserver(paint).observe(span, { childList: true, characterData: true, subtree: true });
    if (mq) { if (mq.addEventListener) mq.addEventListener("change", paint); else if (mq.addListener) mq.addListener(paint); }
    App.onRender(() => { note(); paint(); });
    App.onData(() => { note(); paint(); });
    note(); paint();
    if ("MutationObserver" in window) {
      const mo = new MutationObserver((recs) => {
        for (const r of recs) for (const n of r.addedNodes) {
          if (n.nodeType === 1 && n.classList && n.classList.contains("tb-tip")) {
            try { if (localStorage.getItem("alive-timebar-demo") !== "1") localStorage.setItem("alive-timebar-demo", "1"); } catch (e) { /* private mode */ }
          }
        }
      });
      mo.observe(document.body, { childList: true });
    }
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
  return { expand: () => { if (phone() && !open) set(true, false); }, get collapsed() { return phone() && !open; } };
})();
