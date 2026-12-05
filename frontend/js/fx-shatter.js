// v17 "Breach": the page transition for deliberate drill-downs (the hero's crime icons, the "More to explore" cards).
// Cracks run out from the point that was clicked, then the page falls away in shards while the next page renders underneath.
//   1. the on-screen page (.shell, without the sidebar) is cloned once into a template: ids stripped (SVG-internal ids are renamed per shard so
//      url(#x) references keep working), canvases tagged, everything far below or above the viewport pruned;
//   2. a radial crack pattern around the click: n rays (5-6, or 4 when the build is slow) and one ring cut the screen into 2n pieces: n small
//      triangles around the impact and n outer wedges; each piece is one clone of the template clipped by clip-path: polygon();
//   3. 0-90 ms white crack lines draw out; 90-700 ms the shards fall (gravity), turn (max 18 deg), are pushed away from the impact and fade
//      over the last 200 ms (Web Animations); then everything is removed.
// The hash changes at once, so the new page renders (and focus returns to main) while the old one falls. Effects off: a plain link.
(() => {
  const SEL = "#hero a.hero-art-link, #explore a.xcard";
  const CRACK = 90, TOTAL = 700, FADE = 200, BUDGET = 40;
  const NS = "http://www.w3.org/2000/svg";
  let busy = false, slow = false;
  const rnd = (a, b) => a + Math.random() * (b - a);

  // ---------- geometry: 2n polygons (viewport pixels) plus the crack lines
  function geometry(px, py, W, H, n) {
    const R = Math.hypot(W, H) * 1.6;
    const r1 = Math.max(46, Math.min(110, Math.min(W, H) * 0.11));
    const step = (Math.PI * 2) / n, base = Math.random() * Math.PI * 2;
    const ang = [];
    for (let i = 0; i < n; i++) ang.push(base + (i + rnd(-0.22, 0.22)) * step);
    const dir = (a) => [Math.cos(a), Math.sin(a)];
    const ring = ang.map((a) => { const r = r1 * rnd(0.78, 1.22), d = dir(a); return [px + d[0] * r, py + d[1] * r]; });
    const far = ang.map((a) => { const d = dir(a); return [px + d[0] * R, py + d[1] * R]; });
    const cells = [];
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      const gap = (j === 0 ? ang[0] + Math.PI * 2 : ang[j]) - ang[i];
      const am = ang[i] + gap / 2, dm = dir(am);
      cells.push([[px, py], ring[i], ring[j]]);                                                    // near the impact: small
      cells.push([ring[i], far[i], [px + dm[0] * R * 1.5, py + dm[1] * R * 1.5], far[j], ring[j]]);   // the rest of the sector
    }
    // crack lines: a slightly wavering path along each ray, and the ring
    const cracks = [];
    const L = Math.hypot(W, H);
    for (let i = 0; i < n; i++) {
      const d = dir(ang[i]), nx = -d[1], ny = d[0];
      let t = 0, path = `M${px.toFixed(1)} ${py.toFixed(1)}`;
      while (t < L) {
        t += rnd(50, 90);
        const j = rnd(-3.5, 3.5);
        path += `L${(px + d[0] * t + nx * j).toFixed(1)} ${(py + d[1] * t + ny * j).toFixed(1)}`;
      }
      cracks.push({ d: path, delay: 0 });
    }
    cracks.push({ d: "M" + ring.map((p) => p[0].toFixed(1) + " " + p[1].toFixed(1)).join("L") + "Z", delay: 18 });
    return { cells, cracks };
  }

  // ---------- the snapshot template
  // One walk over the live page builds the template (a pruned copy of .shell) and rec, a parallel tree of element boxes {t, b, w, h, keep, kids}
  // (so nothing reads layout again). Far below the screen: left out. Far above it: an empty box of the same height. Everything else: copied.
  function strip(root, T) {                       // ids off (kept as data-fxid); inside SVG they stay until each shard renames them
    const all = [root, ...root.querySelectorAll("[id]")];
    for (const e of all) {
      if (!e.hasAttribute || !e.hasAttribute("id")) continue;
      e.setAttribute("data-fxid", e.getAttribute("id"));
      if (e.closest("svg")) T.hasSvgIds = true; else e.removeAttribute("id");
    }
    root.querySelectorAll("script").forEach((n) => n.remove());
  }
  function snap(orig, T, depth, parentKeep) {
    if (orig.tagName === "SCRIPT" || orig.tagName === "STYLE" || orig.tagName === "TEMPLATE") return null;
    const r = orig.getBoundingClientRect();
    const cs = depth > 0 ? getComputedStyle(orig) : null;
    const disp = cs ? cs.display : "";
    const node = { t: r.top, b: r.bottom, w: r.width, h: r.height, keep: false, kids: null };
    node.keep = /^(inline|table)/.test(disp) || orig.tagName === "TABLE" || !!(cs && cs.position === "sticky");   // dropping or emptying these would reflow neighbours
    const zero = r.width === 0 && r.height === 0;
    const free = !zero && !node.keep && !parentKeep && depth > 0;
    if (free && r.top > T.H + 40) return null;
    let clone;
    if (free && r.bottom < -40) {
      clone = orig.cloneNode(false);
      clone.removeAttribute("id");
      clone.style.setProperty("height", r.height + "px");
      clone.style.setProperty("box-sizing", "border-box");
      clone.style.setProperty("overflow", "hidden");
      return { clone, node };
    }
    const tag = orig.tagName.toLowerCase();
    if (tag === "canvas") {                          // a WebGL canvas reads back blank: leave it out (the CSS fallback paints what it covered)
      let gl = null;
      try { gl = orig.getContext("webgl2") || orig.getContext("webgl"); } catch (e) { gl = null; }
      if (gl) { T.gl = true; return null; }
    }
    if (tag === "svg" || tag === "canvas" || node.keep && (r.top > T.H + 40 || r.bottom < -40)) {
      clone = orig.cloneNode(true);
      strip(clone, T);
      if (tag === "canvas" && r.width && r.height && r.bottom >= 0 && r.top <= T.H && r.right >= 0 && r.left <= T.W) {
        clone.setAttribute("data-fxc", String(T.canvases.length));
        T.canvases.push({ src: orig, flat: null, l: r.left, t: r.top, r: r.right, b: r.bottom });
      }
      return { clone, node };
    }
    clone = orig.cloneNode(false);
    if (clone.hasAttribute("id")) { clone.setAttribute("data-fxid", clone.getAttribute("id")); clone.removeAttribute("id"); }
    if (orig.classList.contains("sidebar") && !T.narrow) { clone.classList.add("fx-gone"); node.kids = []; return { clone, node }; }
    node.kids = [];
    for (let c = orig.firstChild; c; c = c.nextSibling) {
      if (c.nodeType === 1) {
        const k = snap(c, T, depth + 1, node.keep || parentKeep);
        if (k) { clone.appendChild(k.clone); node.kids.push(k.node); }
      } else if (c.nodeType === 3) clone.appendChild(c.cloneNode(false));
    }
    return { clone, node };
  }
  // cut a clone down to what a band [y0, y1] of the screen can show (rec is read, never changed)
  function trim(clone, node, y0, y1) {
    const kids = node.kids;
    if (!kids) return;
    for (let i = kids.length - 1; i >= 0; i--) {
      const k = kids[i], c = clone.children[i];
      if (!c) continue;
      const zero = k.w === 0 && k.h === 0;
      if (!zero && !k.keep && !node.keep) {
        if (k.t > y1) { c.remove(); continue; }
        if (k.b < y0) {
          c.replaceChildren();
          c.style.setProperty("height", k.h + "px");
          c.style.setProperty("box-sizing", "border-box");
          c.style.setProperty("overflow", "hidden");
          continue;
        }
      }
      trim(c, k, y0, y1);
    }
  }

  function makeTemplate(shell, W, H, narrow) {
    const T = { W, H, narrow, canvases: [], hasSvgIds: false, tpl: null, rec: null };
    const s = snap(shell, T, 0, false);
    T.tpl = s.clone; T.rec = s.node;
    if (T.gl) { T.tpl.classList.remove("has-gl"); T.tpl.querySelectorAll(".has-gl").forEach((e) => e.classList.remove("has-gl")); }
    return T;
  }

  let shardSeq = 0;
  function makeShard(T, rect, narrow, poly, bbox) {
    const wrap = document.createElement("div");
    wrap.className = "fx-shard";
    const holder = document.createElement("div");
    holder.className = "fx-snap" + (narrow ? " fx-paint" : "");
    holder.style.setProperty("left", rect.left + "px");
    holder.style.setProperty("top", rect.top + "px");
    holder.style.setProperty("width", rect.width + "px");
    const clone = T.tpl.cloneNode(true);
    trim(clone, T.rec, bbox.y0 - 8, bbox.y1 + 8);
    if (!narrow) { const mc = clone.querySelector(".main-col"); if (mc) mc.classList.add("fx-paint"); }
    // SVG-internal ids get a unique prefix (and the references to them follow), so gradients and clip paths keep working without duplicate ids
    if (T.hasSvgIds) {
      const pre = `fxs${++shardSeq}-`;
      const ids = new Map();
      clone.querySelectorAll("svg [id]").forEach((e) => { const id = e.getAttribute("id"); ids.set(id, pre + id); e.setAttribute("id", pre + id); });
      const fix = (v) => v.replace(/url\(#([^)]+)\)/g, (m, id) => (ids.has(id) ? `url(#${ids.get(id)})` : m));
      clone.querySelectorAll('svg [fill*="url(#"],svg [stroke*="url(#"],svg [clip-path*="url(#"],svg [mask*="url(#"],svg [filter*="url(#"],svg [marker-end*="url(#"],svg [href^="#"],svg [*|href^="#"]').forEach((e) => {
        for (const a of e.attributes) {
          if (a.name === "href" || a.name === "xlink:href") { if (a.value[0] === "#" && ids.has(a.value.slice(1))) a.value = "#" + ids.get(a.value.slice(1)); }
          else if (a.value.indexOf("url(#") >= 0) a.value = fix(a.value);
        }
      });
    }
    // canvases do not clone their pixels: draw those this piece can see
    clone.querySelectorAll("canvas[data-fxc]").forEach((c) => {
      const info = T.canvases[+c.getAttribute("data-fxc")];
      if (!info || info.r < bbox.x0 || info.l > bbox.x1 || info.b < bbox.y0 || info.t > bbox.y1) return;
      try {
        // read the source once (a WebGL canvas stalls the GPU on every read) into a plain 2D copy that every piece then draws from
        if (!info.flat) { const f = document.createElement("canvas"); f.width = info.src.width; f.height = info.src.height; f.getContext("2d").drawImage(info.src, 0, 0); info.flat = f; }
        const ctx = c.getContext("2d");
        if (ctx) {                                   // only the part of the canvas this piece can show
          const k = c.width / Math.max(1, info.r - info.l), kv = c.height / Math.max(1, info.b - info.t);
          const sx = Math.max(0, (bbox.x0 - info.l) * k), sy = Math.max(0, (bbox.y0 - info.t) * kv);
          const ex = Math.min(c.width, (bbox.x1 - info.l) * k), ey = Math.min(c.height, (bbox.y1 - info.t) * kv);
          if (ex > sx && ey > sy) ctx.drawImage(info.flat, sx, sy, ex - sx, ey - sy, sx, sy, ex - sx, ey - sy);
        }
      } catch (e) { /* tainted or lost: the piece stays blank */ }
    });
    holder.appendChild(clone);
    // the layer is only as big as the piece's bounding box (small pieces cost little to paint); inside it, a frame the size of the viewport
    // keeps every coordinate (and any fixed element) exactly where it was on screen
    const x0 = Math.floor(bbox.x0), y0 = Math.floor(bbox.y0);
    const frame = document.createElement("div");
    frame.className = "fx-frame";
    frame.style.setProperty("left", -x0 + "px");
    frame.style.setProperty("top", -y0 + "px");
    frame.style.setProperty("width", T.W + "px");
    frame.style.setProperty("height", T.H + "px");
    frame.appendChild(holder);
    const cut = document.createElement("div");
    cut.className = "fx-cut";
    cut.appendChild(frame);
    wrap.appendChild(cut);
    wrap.style.setProperty("left", x0 + "px");
    wrap.style.setProperty("top", y0 + "px");
    wrap.style.setProperty("width", Math.ceil(bbox.x1 - x0) + 1 + "px");
    wrap.style.setProperty("height", Math.ceil(bbox.y1 - y0) + 1 + "px");
    cut.style.setProperty("clip-path", "polygon(" + poly.map((p) => `${(p[0] - x0).toFixed(1)}px ${(p[1] - y0).toFixed(1)}px`).join(",") + ")");
    wrap.setAttribute("aria-hidden", "true");
    wrap.inert = true;
    return wrap;
  }

  function bboxOf(poly, W, H) {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, cx = 0, cy = 0;
    for (const p of poly) {
      const x = Math.min(W, Math.max(0, p[0])), y = Math.min(H, Math.max(0, p[1]));
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      cx += x; cy += y;
    }
    return { x0, y0, x1, y1, cx: cx / poly.length, cy: cy / poly.length };
  }

  function cracksSvg(W, H, cracks) {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", "fx-cracks");
    svg.setAttribute("width", String(W));
    svg.setAttribute("height", String(H));
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const mk = (d, stroke, w) => {
      const p = document.createElementNS(NS, "path");
      p.setAttribute("d", d); p.setAttribute("fill", "none"); p.setAttribute("stroke", stroke);
      p.setAttribute("stroke-width", String(w)); p.setAttribute("stroke-linecap", "round"); p.setAttribute("stroke-linejoin", "round");
      p.setAttribute("pathLength", "1"); p.setAttribute("stroke-dasharray", "1 1");
      svg.appendChild(p);
      return p;
    };
    const paths = [];
    for (const c of cracks) paths.push([mk(c.d, "rgba(17,20,24,.55)", 3), c.delay]);       // the dark shadow first
    for (const c of cracks) paths.push([mk(c.d, "#FFF5F5", 1.5), c.delay]);
    return { svg, paths };
  }

  // ---------- the transition
  function run(link, x, y) {
    const t0 = performance.now();
    const W = document.documentElement.clientWidth, H = window.innerHeight;
    const shell = document.querySelector(".shell");
    if (!shell || !W || !H) return false;
    const mc = shell.querySelector(".main-col");
    const narrow = !mc || getComputedStyle(mc).display === "contents";
    const rect = shell.getBoundingClientRect();
    const T = makeTemplate(shell, W, H, narrow);
    const tTpl = performance.now() - t0;
    const host = document.createElement("div");
    host.className = "fx-shatter";
    host.setAttribute("aria-hidden", "true");
    host.inert = true;

    // one probe shard tells whether twelve fit in the budget; if not, four rays (eight pieces) instead of five or six
    let n = slow ? 4 : (Math.random() < 0.5 ? 5 : 6);
    let geo = geometry(x, y, W, H, n);
    let boxes = geo.cells.map((p) => bboxOf(p, W, H));
    const tp = performance.now();
    let shards = [makeShard(T, rect, narrow, geo.cells[0], boxes[0])];
    const perShard = performance.now() - tp;
    if (n > 4 && (tp - t0) + perShard * geo.cells.length > BUDGET) {
      slow = true; n = 4;
      geo = geometry(x, y, W, H, n);
      boxes = geo.cells.map((p) => bboxOf(p, W, H));
      shards = [makeShard(T, rect, narrow, geo.cells[0], boxes[0])];
    }
    for (let i = 1; i < geo.cells.length; i++) shards.push(makeShard(T, rect, narrow, geo.cells[i], boxes[i]));
    const cr = cracksSvg(W, H, geo.cracks);
    host.append(...shards, cr.svg);
    document.body.appendChild(host);
    const built = performance.now() - t0;

    const hash = link.getAttribute("href");
    const play = () => {
      // cracks run out
      for (const [p, delay] of cr.paths) {
        p.animate([{ strokeDashoffset: 1 }, { strokeDashoffset: 0 }], { duration: CRACK - delay * 0.5, delay, easing: "cubic-bezier(.2,.7,.2,1)", fill: "both" });
      }
      cr.svg.animate([{ opacity: 1 }, { opacity: 1, offset: 0.35 }, { opacity: 0 }], { duration: 330, delay: CRACK, easing: "linear", fill: "both" });
      // the pieces fall
      let maxd = 1;
      const ds = boxes.map((b) => { const d = Math.hypot(b.cx - x, b.cy - y); if (d > maxd) maxd = d; return d; });
      shards.forEach((s, i) => {
        const b = boxes[i], d = ds[i];
        let ux = b.cx - x, uy = b.cy - y;
        const len = Math.hypot(ux, uy);
        if (len < 1) { const a = rnd(0, Math.PI * 2); ux = Math.cos(a); uy = Math.sin(a); } else { ux /= len; uy /= len; }
        const delay = CRACK + (d / maxd) * 50;
        const dur = TOTAL - delay, T1 = dur / 1000;
        const dx = ux * rnd(70, 190), dy = uy * rnd(30, 110), g = rnd(2700, 3500), rot = rnd(-18, 18);
        s.style.setProperty("transform-origin", `${(b.cx - Math.floor(b.x0)).toFixed(1)}px ${(b.cy - Math.floor(b.y0)).toFixed(1)}px`);
        const fadeAt = 1 - FADE / dur, STEPS = 12, kf = [];
        for (let k = 0; k <= STEPS; k++) {
          const u = k / STEPS, ease = 1 - (1 - u) * (1 - u);
          const px = dx * ease, py = dy * ease + 0.5 * g * (T1 * u) * (T1 * u), r = rot * Math.pow(u, 1.15);
          kf.push({ offset: u, transform: `translate(${px.toFixed(1)}px,${py.toFixed(1)}px) rotate(${r.toFixed(2)}deg)`, opacity: u <= fadeAt ? 1 : Math.max(0, 1 - (u - fadeAt) / (1 - fadeAt)) });
        }
        s.animate(kf, { duration: dur, delay, easing: "linear", fill: "both" });
      });
    };
    let done = false;
    const cleanup = () => { if (done) return; done = true; host.remove(); busy = false; };
    busy = true;
    Breach.last = { build: built, tpl: tTpl, ms: Math.round(built * 10) / 10, probe: perShard, shards: shards.length, nodes: host.getElementsByTagName("*").length };
    setTimeout(cleanup, TOTAL + 40);
    window.addEventListener("pagehide", cleanup, { once: true });
    play();
    // the next page renders underneath from this moment
    location.hash = hash;
    afterNav();
    return true;
  }

  // the clicked link is replaced when the page renders: put focus on the new main, the way a page change should (only if it was lost)
  function afterNav() {
    const main = document.getElementById("main");
    if (!main) return;
    let tries = 0;
    const tick = () => {
      const ae = document.activeElement;
      const lost = !ae || ae === document.body || !ae.isConnected;
      if (main.getAttribute("aria-busy") === "false") {
        if (lost) main.focus({ preventScroll: true });
        return;
      }
      if (++tries < 80) setTimeout(tick, 50);
    };
    setTimeout(tick, 60);
  }

  const Breach = { last: null };
  document.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    const link = e.target && e.target.closest ? e.target.closest(SEL) : null;
    if (!link) return;
    const href = link.getAttribute("href");
    if (!href || href[0] !== "#" || href === location.hash || link.getAttribute("target") === "_blank") return;
    if (busy || !App.fx || !App.fx.on()) { afterNav(); return; }
    let x = e.clientX, y = e.clientY;
    if (!e.detail || (x === 0 && y === 0)) {                 // Enter (a keyboard click): break from the middle of the link
      const r = link.getBoundingClientRect();
      x = r.left + r.width / 2; y = r.top + r.height / 2;
    }
    e.preventDefault();
    try { if (!run(link, x, y)) location.hash = href; }
    catch (err) { console.error(err); document.querySelectorAll(".fx-shatter").forEach((n) => n.remove()); busy = false; location.hash = href; }
  });
  if (typeof App !== "undefined") App.breach = Breach;
})();
