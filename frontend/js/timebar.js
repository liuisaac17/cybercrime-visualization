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
    svg.append("rect").attr("class", "brushwin").attr("y", M.t - 2).attr("height", H - M.b - M.t + 2);
    svg.append("rect").attr("class", "handle left").attr("y", M.t + 6).attr("height", H - M.b - M.t - 10).attr("width", 6);
    svg.append("rect").attr("class", "handle right").attr("y", M.t + 6).attr("height", H - M.b - M.t - 10).attr("width", 6);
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
    svg.select(".grip.left").attr("x", a - 12);
    svg.select(".grip.right").attr("x", b - 12);
    svg.selectAll(".bar").classed("in", (d) => d.t >= new Date(Date.parse(sel[0]) - 6 * DAY) && d.t <= new Date(sel[1] + "T00:00:00Z"));
  }

  const iso = (ms) => new Date(ms).toISOString().slice(0, 10);
  const clamp = (d) => (d < first ? first : d > last ? last : d);

  function wireDrag(W) {
    let mode = null, x0 = 0, s0 = null;
    const toDay = (px) => iso(x.invert(Math.max(0, Math.min(W, px))));
    svg.on("pointerdown", (evt) => {
      const [px] = d3.pointer(evt);
      const a = x(new Date(sel[0] + "T00:00:00Z")), b = x(new Date(Date.parse(sel[1]) + DAY));
      mode = Math.abs(px - a) < 12 ? "left" : Math.abs(px - b) < 12 ? "right" : (px > a && px < b) ? "move" : "new";
      x0 = px; s0 = [...sel];
      if (mode === "new") sel = [clamp(toDay(px)), clamp(toDay(px))];
      svg.node().setPointerCapture(evt.pointerId);
      paint();
    });
    svg.on("pointermove", (evt) => {
      if (!mode) return;
      const [px] = d3.pointer(evt);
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
      mode = null;
      if (sel[0] === sel[1]) sel = s0;           // a click, not a drag
      paint();
      if (sel[0] !== s0[0] || sel[1] !== s0[1]) App.setWindow(sel[0], sel[1]);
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

  return { init, setMode, redraw: draw, update(s, e) { sel = [s, e]; paint(); },
    get newsRange() { return news && news.first ? [news.first, news.last] : null; } };
})();
