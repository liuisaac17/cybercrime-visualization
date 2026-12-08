// v18 (round 2): the exploded product view on Sources & pipeline. App.exploded.build({ plates }) returns a <section class="exploded">.
// plates: six objects { name, head, bullets: [{ t, d }] } from the cover (security, access, licences) down to the infrastructure.
//   left   a sticky 3D stage: six CSS 3D plates (cover, dashboard, graph, STIX, sources, infrastructure) lit from the top
//   right  the labels, in normal flow: a heading, one line of figures and 3-4 bullets, each a disclosure button (chevron) that opens its detail
//   scroll the stack explodes as the labels scroll by (u = distance past the first label / distance first to last label), is fully
//          apart through the labels and snaps back together after the last one; the label nearest the viewport centre is active:
//          its plate lifts, the others wash out. A leader line runs from each plate to its heading, only while that label is on screen.
//   arrival the plates pop apart from the assembled stack when the stage first comes into view (once per page load).
// Effects off / reduced motion: static exploded stack, not sticky, no pop, no lift animation. Below 900px: stage on top, labels below.
// Below 640px: flat cards, each with its miniature and bullets. Only transform and opacity move; rAF runs only while scrolling,
// arriving or settling a lift.
App.exploded = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const PW = 340, PD = 220;                  // a plate's face, in px before the scale
  const T = 12, EDGE_N = 8;                  // thickness and the number of extruded edge layers
  const GAP = 68, MAXF = 2.0;                // resting spacing between plates; the widest the scroll pulls them apart
  const RX = 58, RX_MORE = 6, RZ = -38, PERSP = 1600;
  const STICK = 66;                          // the pinned stage sits under the floating context bar
  const LIFT = 14;                           // translateZ for a 12px lift on screen at ~58 degrees
  const COVER = 1.07;                        // the cover is a little larger than the plates
  const RAD = Math.PI / 180;
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const easeIO = (x) => (x < .5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
  const backOut = (x) => { const u = clamp(x, 0, 1) - 1; return 1 + 2 * u * u * u + u * u; };   // overshoots by 3.7%, then settles
  let played = false;                        // the arrival pop runs once per page load
  let uid = 0;

  const sv = (tag, attrs, ...kids) => {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    for (const kid of kids.flat()) if (kid) el.appendChild(kid);
    return el;
  };
  const svg = (...kids) => sv("svg", { viewBox: `0 0 ${PW} ${PD}`, class: "xp-art", "aria-hidden": "true", focusable: "false" }, ...kids);
  const rect = (x, y, w, h, r, cls) => sv("rect", { x, y, width: w, height: h, rx: r, class: cls });

  // the six miniatures (decorative: the same facts are in the labels)
  const ART = [
    () => svg(   // cover: a padlock on the glass, a shield-like inner frame
      rect(14, 14, 312, 192, 16, "a-glassline"), rect(26, 26, 288, 168, 10, "a-glassdash"),
      sv("path", { d: "M142 104 V86 a28 28 0 0 1 56 0 V104", class: "a-shackle" }),
      rect(126, 100, 88, 66, 12, "a-crim"), sv("circle", { cx: 170, cy: 128, r: 9, class: "a-w" }), rect(166, 130, 8, 20, 4, "a-w")),
    () => svg(   // dashboard: sidebar strip, hero bar, three chart blocks
      rect(14, 14, 46, 192, 12, "a-ink"),
      ...[0, 1, 2, 3, 4].map((i) => rect(24, 32 + i * 24, i === 0 ? 26 : 20, 8, 4, i === 0 ? "a-rose" : "a-w35")),
      rect(70, 14, 256, 64, 12, "a-crim"), rect(84, 28, 74, 20, 6, "a-w"), rect(84, 56, 118, 7, 3.5, "a-w60"),
      rect(244, 28, 66, 8, 4, "a-w60"), rect(262, 44, 48, 8, 4, "a-w35"),
      rect(70, 90, 80, 116, 10, "a-panel"), rect(158, 90, 80, 116, 10, "a-panel"), rect(246, 90, 80, 116, 10, "a-panel"),
      ...[34, 62, 46, 78, 54].map((h, i) => rect(80 + i * 13, 196 - h, 9, h, 3, i === 3 ? "a-crim" : "a-rose3")),
      sv("polyline", { points: "168,176 184,150 198,160 214,126 228,138", class: "a-line" }),
      sv("circle", { cx: 286, cy: 150, r: 26, class: "a-donut" }), sv("circle", { cx: 286, cy: 150, r: 26, class: "a-donut2" })),
    () => {      // knowledge graph: nodes and edges
      const hub = [170, 112], n = [[78, 58, 9], [252, 54, 10], [296, 122, 9], [236, 178, 11], [108, 172, 9], [48, 122, 8], [170, 36, 7], [304, 62, 6], [190, 196, 6]];
      const ex = [[0, 6], [6, 1], [1, 7], [7, 2], [2, 3], [3, 8], [4, 5], [5, 0]];
      return svg(
        ...n.map(([x, y]) => sv("line", { x1: hub[0], y1: hub[1], x2: x, y2: y, class: "a-edge" })),
        ...ex.map(([a, b]) => sv("line", { x1: n[a][0], y1: n[a][1], x2: n[b][0], y2: n[b][1], class: "a-edge2" })),
        ...n.map(([x, y, r], i) => sv("circle", { cx: x, cy: y, r, class: i % 3 === 0 ? "a-node-ink" : "a-node" })),
        sv("circle", { cx: hub[0], cy: hub[1], r: 22, class: "a-hubring" }), sv("circle", { cx: hub[0], cy: hub[1], r: 16, class: "a-crim" }));
    },
    () => {      // STIX: a grid of object tiles
      const tiles = [];
      for (let r = 0; r < 3; r++) for (let c = 0; c < 6; c++) {
        const x = 18 + c * 52, y = 18 + r * 64, k = (r * 6 + c) % 4;
        tiles.push(rect(x, y, 44, 56, 8, ["a-ink", "a-crim", "a-rose3", "a-panel"][k]), rect(x + 8, y + 12, 22, 6, 3, k === 3 ? "a-rose3" : "a-w60"), rect(x + 8, y + 24, 28, 5, 2.5, k === 3 ? "a-line-bg" : "a-w35"));
      }
      return svg(...tiles);
    },
    () => svg(   // sources: rows of feed bars
      ...[250, 210, 176, 232, 150, 198].map((w, i) => [sv("circle", { cx: 30, cy: 33 + i * 31, r: 6, class: "a-w" }), rect(46, 24 + i * 31, w, 18, 9, i % 2 ? "a-w35" : "a-w60"), rect(46, 24 + i * 31, Math.round(w * .38), 18, 9, "a-w")])),
    () => svg(   // infrastructure: server, database, scheduler, TAXII
      rect(20, 18, 300, 62, 12, "a-crim"), rect(34, 32, 120, 8, 4, "a-w"), rect(34, 48, 200, 6, 3, "a-w60"), rect(34, 60, 160, 6, 3, "a-w35"),
      rect(20, 92, 128, 110, 12, "a-rose3"),
      ...[0, 1, 2].map((i) => sv("ellipse", { cx: 84, cy: 120 + i * 24, rx: 38, ry: 11, class: i === 0 ? "a-crim" : "a-db" })),
      rect(160, 92, 76, 110, 12, "a-w35"), sv("circle", { cx: 198, cy: 147, r: 28, class: "a-clock" }), sv("polyline", { points: "198,128 198,147 212,155", class: "a-hand" }),
      rect(248, 92, 72, 110, 12, "a-rose"), rect(262, 112, 44, 8, 4, "a-ink"), rect(262, 132, 30, 8, 4, "a-ink"), rect(262, 152, 44, 8, 4, "a-ink"), rect(262, 172, 22, 8, 4, "a-ink")),
  ];

  const chevron = () => sv("svg", { viewBox: "0 0 16 16", class: "xp-chev", "aria-hidden": "true", focusable: "false" }, sv("path", { d: "M6 3.5 10.5 8 6 12.5", fill: "none", "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round" }));
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };

  function build({ title = "The dashboard, taken apart", plates }) {
    const N = plates.length, id = ++uid;
    const root = el("section", "exploded");
    root.setAttribute("aria-labelledby", `xp-title-${id}`);
    const heading = el("h2", "xp-title", title); heading.id = `xp-title-${id}`;
    const cols = el("div", "xp-cols");
    const left = el("div", "xp-left");
    const pin = el("div", "xp-pin");
    const stage = el("div", "xp-stage"); stage.setAttribute("aria-hidden", "true");
    const stack = el("div", "xp-stack");
    const plateEls = plates.map((_, i) => {
      const plate = el("div", `xp-plate xp-p${i}`);
      const slab = el("div", "xp-slab");
      if (i === N - 1) slab.appendChild(el("div", "xp-shadow"));
      for (let k = EDGE_N; k >= 1; k--) {         // the extruded edge: darker toward the bottom, so the side face is lit from the top
        const e = el("div", "xp-edge"); e.style.setProperty("--k", String(k / EDGE_N));
        e.style.setProperty("transform", `translateZ(${-(k * T / EDGE_N).toFixed(2)}px)`); slab.appendChild(e);
      }
      const face = el("div", "xp-face"); face.appendChild(ART[i]());
      slab.appendChild(face); plate.appendChild(slab); stack.appendChild(plate);
      return plate;
    });
    stage.appendChild(stack);
    pin.appendChild(stage); left.appendChild(pin);

    // leaders: a diagonal, a horizontal and a dot per plate, in a layer over the whole section (transform-only)
    const leadBox = el("div", "xp-leads"); leadBox.setAttribute("aria-hidden", "true");
    const leads = plates.map(() => {
      const a = el("i", "xp-lead"), b = el("i", "xp-lead"), d = el("i", "xp-dot");
      leadBox.append(a, b, d); return { a, b, d };
    });

    const ol = el("ol", "xp-labels"); ol.setAttribute("aria-label", "The six layers, from the cover down");
    const names = [];
    const labels = plates.map((p, i) => {
      const li = el("li", "xp-label");
      const art = el("span", "xp-card"); art.appendChild(ART[i]());
      const h3 = el("h3", "xp-name");
      if (i > 0) h3.append(el("span", "xp-num", `${i}  `));
      h3.appendChild(document.createTextNode(p.name));
      names.push(h3);
      const body = el("div", "xp-body");
      body.append(h3, el("p", "xp-head", p.head));
      li.append(art, body);
      const ul = el("ul", "xp-bullets");
      p.bullets.forEach((b, k) => {
        const bi = el("li", "xp-b"), pid = `xp-d-${id}-${i}-${k}`;
        const btn = el("button", "xp-bbtn"); btn.type = "button"; btn.setAttribute("aria-expanded", "false"); btn.setAttribute("aria-controls", pid);
        btn.append(chevron(), el("span", "xp-btext", b.t));
        const panel = el("div", "xp-panel"); panel.id = pid; panel.hidden = true;
        for (const d of [].concat(b.d)) {
          if (Array.isArray(d)) { const u = el("ul"); for (const x of d) u.appendChild(el("li", "", x)); panel.appendChild(u); } else panel.appendChild(el("p", "", d));
        }
        btn.addEventListener("click", () => {
          const open = btn.getAttribute("aria-expanded") !== "true";
          btn.setAttribute("aria-expanded", String(open)); panel.hidden = !open; kick();
        });
        bi.append(btn, panel); ul.appendChild(bi);
      });
      body.appendChild(ul); ol.appendChild(li); return li;
    });
    cols.append(left, ol);
    root.append(heading, cols, leadBox);

    // ---- state
    const st = { W: 0, H: 0, s: 1, sFit: 1, sRest: 1, cx: 0, cy: 0, restCy: 0, mode: "wide", live: false, u: 0, rx: RX,
      a: plates.map(() => 0), rev: plates.map(() => 0), lift: plates.map(() => 0), hov: -1, pick: -1, near: 0, arrival: null, raf: 0, ready: false, dead: false, pad: 0 };
    const mqFlat = matchMedia("(max-width: 639.98px)"), mqStack = matchMedia("(max-width: 899.98px)");
    const motionOk = () => !App.motion || typeof App.motion.ok !== "function" || App.motion.ok();
    const fxOn = () => !App.fx || typeof App.fx.on !== "function" || App.fx.on();
    const sz = (i) => (i === 0 ? COVER : 1);

    // ---- projection: the same chain the browser applies (translate, scale, rotateX, rotateZ, then the stage's perspective)
    const project = (x, y, z) => {
      const cz = Math.cos(RZ * RAD), sz_ = Math.sin(RZ * RAD), cp = Math.cos(st.rx * RAD), sp = Math.sin(st.rx * RAD);
      const x1 = x * cz - y * sz_, y1 = x * sz_ + y * cz;
      const y2 = y1 * cp - z * sp, z2 = y1 * sp + z * cp;
      const X = st.cx + st.s * x1, Y = st.cy + st.s * y2, f = PERSP / (PERSP - st.s * z2);
      return [st.W / 2 + (X - st.W / 2) * f, st.H / 2 + (Y - st.H / 2) * f];
    };

    // m: the gap multiplier along the labels. u < 0 rests; 0 to .45 widens; apart through the last label; snaps together after it
    function gapMul(u) {
      if (u <= 0) return 1;
      if (u < .45) return 1 + (MAXF - 1) * easeIO(u / .45);
      if (u < 1.03) return MAXF;
      return MAXF * (1 - easeIO(clamp((u - 1.03) / .17, 0, 1)));
    }

    function pose(rest, m) {
      st.rx = RX + RX_MORE * (rest ? 0 : clamp((m - 1) / (MAXF - 1), 0, 1));
      const z = new Array(N).fill(0);
      for (let j = N - 2; j >= 0; j--) {
        const f = (rest ? 1 : st.a[j]) * (rest ? 1 : m), sp = f <= 1 ? (T + 3) + (GAP - T - 3) * f : GAP * f;
        z[j] = z[j + 1] + sp;
      }
      const mid = z[0] / 2;
      return z.map((v, i) => v - mid + (rest ? 0 : st.lift[i]));
    }

    function layout() {
      st.mode = mqFlat.matches ? "flat" : mqStack.matches ? "stack" : "wide";
      root.classList.toggle("xp-flat", st.mode === "flat");
      root.classList.toggle("xp-stackmode", st.mode === "stack");
      if (st.mode === "flat") return;
      st.W = pin.clientWidth; st.H = pin.clientHeight;
      const srx = Math.sin((RX + RX_MORE) * RAD);
      const diamond = PW * Math.sin(-RZ * RAD) + PD * Math.cos(RZ * RAD);
      const needH = ((N - 1) * GAP * MAXF + diamond * COVER + 2 * T) * srx * 1.02 + 44;
      const needW = (PW * Math.cos(RZ * RAD) + PD * Math.sin(-RZ * RAD)) * COVER * 1.1;
      st.sFit = clamp(Math.min(st.W * .92 / needW, st.H / needH), .3, 1.5);
      st.cx = st.W / 2;
      // at rest the stack is as large as the column allows and sits under the top; scrolling shrinks it to sFit and centres it
      const keep = { s: st.s, cy: st.cy, rx: st.rx };
      st.s = 1; st.cy = 0;
      const zr = pose(true, 1), ys = [];
      for (const i of [0, N - 1]) for (const [x, y] of [[-1, -1], [1, -1], [-1, 1], [1, 1]]) ys.push(project(x * PW / 2 * sz(i), y * PD / 2 * sz(i), zr[i])[1]);
      const ext = Math.max(...ys) - Math.min(...ys) + 40, minY = Math.min(...ys);
      st.sRest = clamp(Math.min(st.W * .94 / needW, (st.H - 50) / ext), st.sFit, 1.5);
      st.s = st.sRest; st.cy = 0;
      const top = Math.min(...[0].flatMap((i) => [[-1, -1], [1, -1]].map(([x, y]) => project(x * PW / 2 * sz(i), y * PD / 2 * sz(i), zr[i])[1])));
      st.restCy = clamp(44 - top, 0, st.H / 2 + 6);
      st.s = keep.s; st.cy = keep.cy; st.rx = keep.rx;
      void minY;
      // room after the last label so that the stack can snap back together before the stage lets go
      let pad = 0;
      if (st.mode === "wide" && st.live) {
        const c0 = labels[0].offsetTop + labels[0].offsetHeight / 2, cN = labels[N - 1].offsetTop + labels[N - 1].offsetHeight / 2, span = cN - c0;
        pad = Math.max(0, Math.round(.22 * span + (STICK + st.H) - (STICK + innerHeight) / 2 - labels[N - 1].offsetHeight / 2));
      }
      if (Math.abs(pad - st.pad) > 1) { st.pad = pad; ol.style.setProperty("--xp-pad", `${pad}px`); }
    }

    function render(v) {
      if (st.mode === "flat" || !st.W) return;
      const m = st.live && st.mode === "wide" ? gapMul(st.u) : 1;
      const bump = clamp((m - 1) / (MAXF - 1), 0, 1);
      st.s = st.sRest + (st.sFit - st.sRest) * bump; st.cy = st.restCy + (st.H / 2 + 6 - st.restCy) * bump;
      const z = pose(false, m);
      stack.style.transform = `translate3d(${st.cx.toFixed(1)}px, ${st.cy.toFixed(1)}px, 0) scale3d(${st.s.toFixed(4)}, ${st.s.toFixed(4)}, ${st.s.toFixed(4)}) rotateX(${st.rx.toFixed(2)}deg) rotateZ(${RZ}deg)`;
      for (let i = 0; i < N; i++) plateEls[i].style.transform = `translate3d(0, 0, ${z[i].toFixed(2)}px)`;
      // leaders: from each plate's near-right corner to its heading, only while that label is on screen
      for (let i = 0; i < N; i++) {
        const L = leads[i];
        if (!v) { L.a.style.transform = L.b.style.transform = "scaleX(0)"; L.d.style.transform = "scale(0)"; continue; }
        const an = project(PW / 2 * sz(i) * .9, PD / 2 * sz(i) * .9, z[i]);
        const ax = v.pr.left + an[0] - v.sr.left, ay = v.pr.top + an[1] - v.sr.top;
        const hx = v.hr[i].left - v.sr.left - 12, hyv = v.hr[i].top + v.hr[i].height / 2, hy = hyv - v.sr.top;
        const vis = clamp((hyv - (STICK + 24)) / 50, 0, 1) * clamp(((innerHeight - 24) - hyv) / 50, 0, 1) * clamp((v.pr.top + an[1] - STICK + 4) / 30, 0, 1);
        const r = Math.min(vis, st.rev[i]);
        const ex = hx - 26, dx = ex - ax, dy = hy - ay, len = Math.hypot(dx, dy);
        const ra = clamp(r * 2, 0, 1), rb = clamp(r * 2 - 1, 0, 1);
        L.a.style.transform = `translate3d(${ax.toFixed(1)}px, ${ay.toFixed(1)}px, 0) rotate(${Math.atan2(dy, dx).toFixed(4)}rad) scaleX(${(len / 100 * ra).toFixed(4)})`;
        L.b.style.transform = `translate3d(${ex.toFixed(1)}px, ${hy.toFixed(1)}px, 0) scaleX(${((hx - 4 - ex) / 100 * rb).toFixed(4)})`;
        L.d.style.transform = `translate3d(${(ax - 4).toFixed(1)}px, ${(ay - 4).toFixed(1)}px, 0) scale(${r.toFixed(3)})`;
      }
    }

    const activeIdx = () => (st.hov >= 0 ? st.hov : st.pick >= 0 ? st.pick : st.mode === "wide" && !(st.live && st.u > 1.12) ? st.near : -1);   // once the stack has snapped together nothing is picked out
    let shown = -2;
    function paintActive() {
      const a = activeIdx();
      if (a === shown) return;
      shown = a;
      plateEls.forEach((pl, k) => { pl.classList.toggle("is-on", k === a); pl.classList.toggle("is-dim", a >= 0 && k !== a); });
      labels.forEach((li, k) => li.classList.toggle("is-on", k === a));
    }

    function tick(now) {
      st.raf = 0;
      if (st.dead || !root.isConnected) { dispose(); return; }
      let more = false, v = null;
      if (st.mode === "wide") {                  // read everything first, then write
        const sr = root.getBoundingClientRect(), pr = pin.getBoundingClientRect();
        const lr = labels.map((li) => li.getBoundingClientRect()), hr = names.map((n) => n.getBoundingClientRect());
        v = { sr, pr, hr };
        const vc = (STICK + innerHeight) / 2, cen = lr.map((r) => (r.top + r.bottom) / 2);
        const span = Math.max(1, cen[N - 1] - cen[0]);
        st.u = st.live ? (vc - cen[0]) / span : 0;
        let near = 0;
        for (let i = 1; i < N; i++) if (Math.abs(cen[i] - vc) < Math.abs(cen[near] - vc)) near = i;
        if (near !== st.near) { st.near = near; st.pick = -1; }
      }
      if (st.arrival) {                          // time-driven; plate i starts 60 ms after the one above it
        const t = now - st.arrival.t0;
        for (let i = 0; i < N; i++) {
          st.a[i] = i < N - 1 ? backOut((t - 60 * i) / 900) : 1;
          st.rev[i] = clamp((t - (60 * i + 900)) / 320, 0, 1);
        }
        if (t >= 60 * (N - 1) + 900 + 320) { st.arrival = null; st.a.fill(1); st.rev.fill(1); } else more = true;
      }
      paintActive();
      const a = activeIdx();
      for (let i = 0; i < N; i++) {              // the lift settles by easing (at once when effects are off)
        const target = i === a ? LIFT : 0, d = target - st.lift[i];
        if (!st.live) st.lift[i] = target;
        else if (Math.abs(d) < .05) st.lift[i] = target; else { st.lift[i] += d * .28; more = true; }
      }
      render(v);
      if (more) st.raf = requestAnimationFrame(tick);
    }
    function kick() { if (!st.raf && !st.dead) st.raf = requestAnimationFrame(tick); }

    plateEls.forEach((pl, i) => { pl.addEventListener("mouseenter", () => { st.hov = i; kick(); }); pl.addEventListener("mouseleave", () => { st.hov = -1; kick(); }); });
    labels.forEach((li, i) => {
      li.addEventListener("focusin", () => { st.pick = i; kick(); });
      li.addEventListener("click", () => { st.pick = i; kick(); });
    });

    // ---- mode: live (sticky, animated) or static (exploded at rest)
    function setMode() {
      const flat = mqFlat.matches;
      st.live = !flat && motionOk() && fxOn();
      root.classList.toggle("xp-static", !st.live);
      if (!st.live) { st.arrival = null; st.a.fill(1); st.rev.fill(1); st.u = 0; }
      else if (!played) { st.a.fill(1); st.rev.fill(1); }
      layout(); kick();
    }
    const onResize = () => { layout(); kick(); };
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(onResize) : null;
    const offFx = App.fx && typeof App.fx.onChange === "function" ? App.fx.onChange(setMode) : null;
    const onScroll = () => { if (st.mode === "wide") kick(); };
    window.addEventListener("scroll", onScroll, { passive: true });
    mqFlat.addEventListener("change", setMode); mqStack.addEventListener("change", setMode);
    function dispose() {
      st.dead = true; cancelAnimationFrame(st.raf);
      window.removeEventListener("scroll", onScroll); mqFlat.removeEventListener("change", setMode); mqStack.removeEventListener("change", setMode);
      if (ro) ro.disconnect(); if (offFx) offFx();
    }

    // ---- start once attached and the page is on screen (the page is hidden while it loads)
    let tries = 0;
    function begin() {
      if (st.dead) return;
      if (!root.isConnected) { if (++tries < 40) requestAnimationFrame(begin); return; }
      const main = root.closest("main");
      if (main && main.classList.contains("stale")) {
        const mo = new MutationObserver(() => { if (!main.classList.contains("stale")) { mo.disconnect(); begin(); } });
        mo.observe(main, { attributes: true, attributeFilter: ["class"] }); return;
      }
      st.live = !mqFlat.matches && motionOk() && fxOn();
      root.classList.toggle("xp-static", !st.live);
      if (!st.live || played) { st.a.fill(1); st.rev.fill(1); }
      layout(); render(null);
      root.classList.add("xp-ready"); st.ready = true;
      if (ro) { ro.observe(pin); ro.observe(ol); }
      kick();
      // the pop plays when the stage first comes into view
      if (st.live && !played) {
        const go = () => { if (played || st.dead) return; played = true; requestAnimationFrame((now) => { st.arrival = { t0: now }; kick(); }); };
        if (typeof IntersectionObserver !== "function") go();
        else { const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { io.disconnect(); go(); } }, { threshold: .1 }); io.observe(pin); }
      }
    }
    requestAnimationFrame(begin);
    return root;
  }

  return { build };
})();
