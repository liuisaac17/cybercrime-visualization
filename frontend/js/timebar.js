// The time window: every week of claims across all data, with the selected window brushed in yellow.
// Drag inside the window to move it, drag its edges to resize, drag elsewhere to draw a new one.
const Timebar = (() => {
  let el, data = [], events = [], x, svg, sel = [null, null], first, last;
  const H = 64, M = { t: 8, b: 18 };

  async function init(container, meta) {
    el = container;
    first = meta.first; last = meta.last;
    const r = await fetch(`/api/series?start=${first}&end=${last}&granularity=week`).then((r) => r.json());
    data = r.buckets.map((b) => ({ t: new Date(b.t + "T00:00:00Z"), v: b.claims }));
    events = r.events;
    draw();
  }

  function draw() {
    if (!el) return;
    el.replaceChildren();
    const W = el.clientWidth;
    svg = d3.select(el).append("svg").attr("viewBox", `0 0 ${W} ${H}`).attr("role", "img")
      .attr("aria-label", "Claims per week, all data. The highlighted span is the current time window.");
    const t0 = new Date(first + "T00:00:00Z"), t1 = new Date(Date.parse(last) + 864e5);
    x = d3.scaleUtc([t0, t1], [0, W]);
    const y = d3.scaleLinear([0, d3.max(data, (d) => d.v) || 1], [H - M.b, M.t]);
    const bw = Math.max(1, (W / data.length) - 0.6);
    svg.append("g").selectAll("rect").data(data).join("rect").attr("class", "bar")
      .attr("x", (d) => x(d.t)).attr("width", bw).attr("y", (d) => y(d.v)).attr("height", (d) => y(0) - y(d.v));
    const ax = svg.append("g").attr("class", "tick").attr("transform", `translate(0,${H - M.b + 2})`);
    for (const t of x.ticks(d3.utcYear.every(1))) {
      ax.append("text").attr("x", x(t) + 2).attr("y", 12).text(t.getUTCFullYear());
      ax.append("line").attr("x1", x(t)).attr("x2", x(t)).attr("y1", 0).attr("y2", 4);
    }
    const ev = svg.append("g").attr("class", "ev");
    for (const e of events) {
      const ex = x(new Date(e.date + "T00:00:00Z"));
      const g = ev.append("g").attr("tabindex", 0).attr("aria-label", `${e.label}, ${App.fmt.date(e.date)}`)
        .on("pointerenter focus", (evt) => App.tip.show(evt, App.fmt.date(e.date), e.label, [{ text: "Reference event (curated, with a primary source)" }]))
        .on("pointerleave blur", App.tip.hide);
      g.append("line").attr("x1", ex).attr("x2", ex).attr("y1", M.t - 4).attr("y2", H - M.b);
      g.append("circle").attr("cx", ex).attr("cy", M.t - 4).attr("r", 3);
      g.append("rect").attr("x", ex - 8).attr("y", 0).attr("width", 16).attr("height", H - M.b).attr("fill", "transparent");
    }
    svg.append("rect").attr("class", "brushwin").attr("y", M.t - 2).attr("height", H - M.b - M.t + 2).attr("rx", 2);
    svg.append("rect").attr("class", "handle left").attr("y", M.t + 8).attr("height", H - M.b - M.t - 14).attr("width", 4).attr("rx", 2);
    svg.append("rect").attr("class", "handle right").attr("y", M.t + 8).attr("height", H - M.b - M.t - 14).attr("width", 4).attr("rx", 2);
    wireDrag(W);
    paint();
  }

  function paint() {
    if (!svg || !sel[0]) return;
    const a = x(new Date(sel[0] + "T00:00:00Z")), b = x(new Date(Date.parse(sel[1]) + 864e5));
    svg.select(".brushwin").attr("x", a).attr("width", Math.max(2, b - a));
    svg.select(".handle.left").attr("x", a - 2);
    svg.select(".handle.right").attr("x", b - 2);
    svg.selectAll(".bar").classed("in", (d) => d.t >= new Date(Date.parse(sel[0]) - 6 * 864e5) && d.t <= new Date(sel[1] + "T00:00:00Z"));
  }

  function wireDrag(W) {
    let mode = null, x0 = 0, s0 = null;
    const toDay = (px) => {
      const d = x.invert(Math.max(0, Math.min(W, px)));
      return d.toISOString().slice(0, 10);
    };
    const clamp = (d) => (d < first ? first : d > last ? last : d);
    svg.on("pointerdown", (evt) => {
      const [px] = d3.pointer(evt);
      const a = x(new Date(sel[0] + "T00:00:00Z")), b = x(new Date(Date.parse(sel[1]) + 864e5));
      mode = Math.abs(px - a) < 7 ? "left" : Math.abs(px - b) < 7 ? "right" : (px > a && px < b) ? "move" : "new";
      x0 = px; s0 = [...sel];
      if (mode === "new") sel = [clamp(toDay(px)), clamp(toDay(px))];
      svg.node().setPointerCapture(evt.pointerId);
      paint();
    });
    svg.on("pointermove", (evt) => {
      if (!mode) return;
      const [px] = d3.pointer(evt);
      if (mode === "move") {
        const dd = Math.round((x.invert(px) - x.invert(x0)) / 864e5);
        const len = (Date.parse(s0[1]) - Date.parse(s0[0])) / 864e5;
        let a = new Date(Date.parse(s0[0]) + dd * 864e5).toISOString().slice(0, 10);
        if (a < first) a = first;
        let b = new Date(Date.parse(a) + len * 864e5).toISOString().slice(0, 10);
        if (b > last) { b = last; a = new Date(Date.parse(b) - len * 864e5).toISOString().slice(0, 10); }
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

  return { init, redraw: draw, update(s, e) { sel = [s, e]; paint(); } };
})();
