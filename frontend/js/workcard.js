// What the reader sees while a page loads (App.loading). Three honest rules:
//  * a render that finishes quickly shows nothing at all;
//  * after 400ms the page dims (so it is clear the old content is on its way out);
//  * after 1000ms a "work card" lists the real stages as they happen: the server was asked, how many answers have come back
//    of how many were asked for, and the drawing. No invented steps, no timers that advance by themselves, no fake percentages.
// Once the dim or the card is on screen it stays at least 500ms, so it never flashes; finished content is never held back.
// The first time a page is opened, grey blocks shaped like its panels fill the card's space (and only if motion is welcome).
App.loading = (() => {
  const { h, $, fmt } = App;
  const DIM_AFTER = 400, CARD_AFTER = 1000, HOLD = 500;
  let cur = null;

  // The charging ring, two builds. The 72px power core on the full card (and, at 28px, the sidebar's data charge): a brass bezel with
  // 24 ticks, a dark gap, 12 glowing segments, a core that warms with the share (an SVG blur copy is its bloom) and a thin inner ring.
  // The 16px strip keeps a simple ring of 12 segments. Original artwork (no triangle, nothing borrowed); the ring only ever shows the
  // share paint() computes. Exposed as App.loading.core / App.loading.setRing so charge.js draws the same look.
  const NS = "http://www.w3.org/2000/svg";
  function svg(tag, attrs) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    return el;
  }
  const arcPath = (cx, cy, r, a0, a1) => {              // angles in degrees, 0 = 12 o'clock, clockwise
    const p = (a) => [cx + r * Math.sin(a * Math.PI / 180), cy - r * Math.cos(a * Math.PI / 180)].map((n) => n.toFixed(2)).join(" ");
    return `M ${p(a0)} A ${r} ${r} 0 0 1 ${p(a1)}`;
  };
  let uid = 0;
  function core(size) {
    const id = `rx${++uid}`;
    const root = svg("svg", { class: "reactor core", width: size, height: size, viewBox: "0 0 72 72", "aria-hidden": "true", focusable: "false" });
    const defs = svg("defs");
    const grad = (name, x1, y1, x2, y2, stops) => {
      const g = svg("linearGradient", { id: `${id}-${name}`, gradientUnits: "userSpaceOnUse", x1, y1, x2, y2 });
      stops.forEach(([o, c]) => g.appendChild(svg("stop", { offset: o, "stop-color": c })));
      defs.appendChild(g);
    };
    grad("bz", 8, 8, 64, 64, [[0, "#F1D38A"], [0.5, "#B8862B"], [1, "#7A5518"]]);     // lit from the top left
    grad("lit", 36, 10, 36, 62, [[0, "#FFE7A3"], [1, "#FDBA4A"]]);
    const blur = svg("filter", { id: `${id}-bloom`, x: "-80%", y: "-80%", width: "260%", height: "260%" });
    blur.appendChild(svg("feGaussianBlur", { stdDeviation: 4.5 }));
    defs.appendChild(blur);
    root.appendChild(defs);
    root.appendChild(svg("circle", { class: "rx-bezel", cx: 36, cy: 36, r: 33, fill: "none", stroke: `url(#${id}-bz)`, "stroke-width": 5 }));
    for (let k = 0; k < 24; k++) {
      const a = k * 15 * Math.PI / 180, x = (r) => (36 + r * Math.sin(a)).toFixed(2), y = (r) => (36 - r * Math.cos(a)).toFixed(2);
      root.appendChild(svg("line", { class: "rx-tick", x1: x(31), y1: y(31), x2: x(34.5), y2: y(34.5) }));
    }
    root.appendChild(svg("circle", { class: "rx-gap", cx: 36, cy: 36, r: 30.5 }));
    const segs = [];
    for (let k = 0; k < 12; k++) {
      const seg = svg("path", { class: "rx-seg", d: arcPath(36, 36, 23, k * 30 + 2.5, k * 30 + 27.5), fill: "none", "stroke-width": 7, "stroke-linecap": "butt" });
      seg.style.setProperty("--lit", `url(#${id}-lit)`);
      root.appendChild(seg); segs.push(seg);
    }
    const bloom = svg("circle", { class: "rx-bloom", cx: 36, cy: 36, r: 11, filter: `url(#${id}-bloom)` });
    const disc = svg("circle", { class: "rx-core", cx: 36, cy: 36, r: 11 });
    root.appendChild(bloom); root.appendChild(disc);
    root.appendChild(svg("circle", { class: "rx-inner", cx: 36, cy: 36, r: 15, fill: "none" }));
    return { root, segs, core: disc, bloom, flashed: false };
  }
  const SEG_R = 19, SEG_LEN = 2 * Math.PI * SEG_R / 12, SEG_GAP = 3;
  function ring(size) {                                  // the 16px strip ring
    const root = svg("svg", { class: "reactor mini", width: size, height: size, viewBox: "0 0 56 56", "aria-hidden": "true", focusable: "false" });
    const segs = [];
    for (let k = 0; k < 12; k++) {
      const seg = svg("circle", { class: "rx-seg", cx: 28, cy: 28, r: SEG_R, fill: "none", transform: `rotate(${-90 + k * 30} 28 28)`,
        "stroke-dasharray": `${(SEG_LEN - SEG_GAP).toFixed(2)} ${(2 * Math.PI * SEG_R).toFixed(2)}` });
      root.appendChild(seg); segs.push(seg);
    }
    const disc = svg("circle", { class: "rx-core", cx: 28, cy: 28, r: 9 });
    root.appendChild(disc);
    return { root, segs, core: disc, flashed: false };
  }
  // the core's colour: dark red at 0, warm amber at 60%, warm white at 100% (two linear steps, so it never passes through a muddy pink)
  const STOPS = [[0, [0x5A, 0x1A, 0x1A]], [0.6, [0xFD, 0xBA, 0x4A]], [1, [0xFF, 0xF4, 0xD6]]];
  function coreColor(f) {
    let k = 1;
    while (k < STOPS.length - 1 && f > STOPS[k][0]) k++;
    const [f0, c0] = STOPS[k - 1], [f1, c1] = STOPS[k], t = Math.max(0, Math.min(1, (f - f0) / (f1 - f0)));
    return `rgb(${c0.map((v, i) => Math.round(v + (c1[i] - v) * t)).join(",")})`;
  }
  function setRing(rx, pct) {
    const f = Math.min(1, pct / 100);
    if (rx.bloom) { const c = coreColor(f); rx.core.style.setProperty("--core", c); rx.bloom.style.setProperty("--core", c); }
    rx.segs.forEach((seg, k) => seg.classList.toggle("lit", f >= (k + 1) / 12 - 1e-9));
    rx.core.style.setProperty("--fill", String(f));
    if (rx.bloom) rx.bloom.style.setProperty("--fill", String(f));
    if (f >= 1 && !rx.flashed && !rx.still) {            // one 300ms flash at 100% (the CSS drops it under reduced motion)
      rx.flashed = true;
      rx.core.classList.add("flash");
      if (rx.bloom) rx.bloom.classList.add("flash");
    }
  }

  function clear(job) {
    if (!job) return;
    job.timers.forEach(clearTimeout);
    job.timers = [];
  }
  function remove() {
    document.body.classList.remove("loading");
    $("#main")?.classList.remove("stale");
    const el = $("#work");
    if (el) { el.classList.add("hidden"); el.replaceChildren(); }
  }

  /** Begin tracking one render. `fresh`: the view changed (a page opened, not the same page re-drawn for a new window). */
  function start({ title, fresh }) {
    if (cur) { clear(cur); if (cur.shown) remove(); }
    const job = {
      title, fresh, requests: 0, answered: 0, drawn: false, finished: false, timers: [], dimAt: 0, cardAt: 0, shown: false, parts: null,
      req() { this.requests++; paint(this); },
      res() { this.answered++; paint(this); },
      finish(ok = true) {
        this.finished = true;
        this.drawn = ok;
        clear(this);
        if (!this.shown) return;
        paint(this);
        const left = Math.max(0, Math.max(this.dimAt, this.cardAt) + HOLD - performance.now());
        this.timers.push(setTimeout(() => { if (cur === this) { remove(); this.shown = false; } }, left));
      },
    };
    cur = job;
    job.timers.push(setTimeout(() => {
      job.shown = true; job.dimAt = performance.now();
      document.body.classList.add("loading");
    }, DIM_AFTER));
    job.timers.push(setTimeout(() => { job.shown = true; job.cardAt = performance.now(); card(job); }, CARD_AFTER));
    return job;
  }

  // Two shapes. A view change (another page, sub-tab or detail): the old page is hidden and the card takes the column where
  // <main> starts, with the skeleton under it. The same page drawn again (a new window or filter): no skeleton, just a one-line
  // strip with the rail, in main's top padding, over nothing; the page is dimmed below it. The card never covers visible old content.
  function card(job) {
    const el = $("#work");
    if (!el || job.finished) return;
    const meta = App.meta;
    const rail = h("i");
    const rx = job.fresh ? core(72) : ring(16);
    // the live region only hears this line, and only every 25% (the visible card is aria-hidden: it changes every frame)
    const say = h("span", { class: "sr-only" });
    const parts = { rail, card: null, rx, say, bucket: -1 };
    if (job.fresh) {
      const step = (text) => h("li", {}, h("span", { class: "wmark", "aria-hidden": "true" }), h("span", { text }));
      Object.assign(parts, { ask: step("Asking the local server"), got: step("Answers received"), draw: step("Drawing the charts") });
      const facts = meta && meta.claims ? `${fmt.int(meta.claims)} claims${meta.news && meta.news.stories ? ` and ${fmt.int(meta.news.stories)} stories` : ""} in the database` : "";
      const skeleton = App.motion.ok()
        ? h("div", { class: "work-skel", "aria-hidden": "true" }, h("i", { class: "skel wide" }), h("i", { class: "skel" }), h("i", { class: "skel" }))
        : null;
      parts.charge = h("p", { class: "work-charge", text: "Charging 8%" });
      parts.title = h("p", { class: "work-title", text: `Loading ${job.title}` });
      parts.card = h("div", { class: "work-card" },
        h("div", { class: "work-vis", "aria-hidden": "true" },
          h("div", { class: "work-head" }, rx.root,
            h("div", { class: "work-main" }, parts.charge, parts.title, h("ol", { class: "work-steps" }, parts.ask, parts.got, parts.draw))),
          h("div", { class: "work-rail" }, rail),
          facts ? h("p", { class: "work-facts", text: facts }) : null, skeleton),
        say);
      $("#main")?.classList.add("stale");              // no animation: the old page is simply not there any more
    } else {
      parts.line = h("p", { class: "work-line" });
      parts.card = h("div", { class: "work-card strip" },
        h("div", { class: "work-vis", "aria-hidden": "true" }, rx.root, parts.line, h("div", { class: "work-rail" }, rail)), say);
    }
    job.parts = parts;
    el.replaceChildren(parts.card);
    el.classList.remove("hidden");
    paint(job);
  }

  function paint(job) {
    const p = job.parts;
    if (!p || cur !== job) return;
    if (p.line) p.line.textContent = `Loading ${job.title}. Answers received: ${job.answered} of ${job.requests}`;
    else {
      p.ask.classList.toggle("done", job.answered > 0 || job.drawn);
      p.got.lastChild.textContent = `Answers received: ${job.answered} of ${job.requests}`;
      p.got.classList.toggle("done", job.requests > 0 && job.answered >= job.requests);
      p.draw.classList.toggle("done", job.drawn);
    }
    // goal gradient: an endowed 8% at the start, then the real share of the work that is done (the +1 is the drawing)
    const share = (job.answered + (job.drawn ? 1 : 0)) / (job.requests + 1);
    // The honest share can fall when a chained request is discovered (requests grows: 90% -> 75%). Never show that: the figure only
    // moves forward within one job. job.shown lives on the job object, so the next job starts again from the 8% endowment.
    const pct = job.shown = Math.max(job.shown || 0, 8, Math.round(share * 100));
    p.rail.style.width = `${pct}%`;
    setRing(p.rx, pct);
    if (p.charge) p.charge.textContent = `Charging ${pct}%`;
    const bucket = pct >= 100 ? 4 : Math.floor(pct / 25);
    if (bucket !== p.bucket) {                       // announce at 0, 25, 50, 75 and 100 per cent only
      p.bucket = bucket;
      p.say.textContent = bucket === 4 ? `Loading ${job.title}, 100%` : bucket === 0 ? `Loading ${job.title}` : `Loading ${job.title}, ${bucket * 25}%`;
    }
  }

  return { start, core, setRing };
})();
