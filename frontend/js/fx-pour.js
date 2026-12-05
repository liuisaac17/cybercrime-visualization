// v17 "pour": scroll speed makes liquid slosh.
//   1. The context bar's fill (#ctx-fill, set by contextbar.js) has a wave crest on its leading edge. The crest's wave height
//      follows how fast you scroll (a damped spring, at most 4px) and its surface tilts a little in the scroll direction.
//   2. The Overview hero's bottom edge is a liquid surface: a clip-path wave that ripples (at most 10px, never more than the
//      hero's bottom padding minus 16px, so the dock and the bottom specs are never cut) while you scroll past it.
// Nothing runs by itself: requestAnimationFrame is used only while something is settling (about 1 s after you stop), then not at all.
// Reduced motion or Effects off: the fill stays a still fill with a straight crest line, and the hero edge stays flat.
(() => {
  const BAR_MAX = 4, HERO_MAX = 10, KEEP_CLEAR = 16, SETTLE_MS = 1100;
  const K = 120, C = 9;                          // spring: stiffness and damping per second (damping ratio ~0.41, settles in ~1.1 s)
  const H = 44, STEP = 2;                        // the crest svg is 16 x 44; the line is sampled every 2px
  const fxOn = () => (App.fx && typeof App.fx.on === "function" ? App.fx.on() : !matchMedia("(prefers-reduced-motion: reduce)").matches);

  const bar = { x: 0, v: 0, t: 0 };              // wave height of the context bar: position, velocity, target
  const hero = { x: 0, v: 0, t: 0 };
  let dir = 1, lastY = scrollY, lastT = performance.now(), speed = 0, phase = 0, raf = 0, lastScroll = 0, last = 0;
  let body = null, line = null, fill = null, heroEl = null, heroCap = 0;

  const $ = (s) => document.querySelector(s);

  function crestPath() {
    // x(y) of the leading edge: two sine terms and a small shear toward the scroll direction; mean line at x = 8, kept inside 4..12
    const a = bar.x, pts = [];
    for (let y = 0; y <= H; y += STEP) {
      const w = 0.8 * (0.7 * Math.sin(y * 0.24 + phase) + 0.3 * Math.sin(y * 0.55 - phase * 1.4));
      const shear = 0.2 * dir * ((y - H / 2) / (H / 2));
      pts.push([Math.max(4, Math.min(12, 8 + a * (w + shear))), y]);
    }
    return pts;
  }
  function drawBar() {
    if (!fill) { fill = $("#ctx-fill"); body = fill && fill.querySelector(".ctx-wave-body"); line = fill && fill.querySelector(".ctx-wave-line"); }
    if (!body || !line) return;
    if (Math.abs(bar.x) < 0.01) {                 // at rest: the straight crest
      body.setAttribute("d", "M3.5 0H8V" + H + "H3.5Z");
      line.setAttribute("d", "M8 0V" + H);
      return;
    }
    const p = crestPath();
    const pairs = p.map((q) => q[0].toFixed(2) + " " + q[1]);
    line.setAttribute("d", "M" + pairs.join("L"));
    body.setAttribute("d", "M3.5 0L" + pairs.join("L") + "L3.5 " + H + "Z");
  }

  function heroInView() {
    heroEl = $("#hero");
    if (!heroEl || heroEl.classList.contains("hidden")) return false;
    const r = heroEl.getBoundingClientRect();
    if (r.height < 40) return false;
    // "from the hero into the content": while the hero's bottom edge is on screen
    return r.bottom > -20 && r.bottom < innerHeight + 20;
  }
  function drawHero() {
    if (!heroEl) return;
    const a = Math.min(hero.x, heroCap);
    if (Math.abs(a) < 0.05 || heroCap < 0.5) { heroEl.style.removeProperty("clip-path"); heroEl.classList.remove("is-rippling"); return; }
    const pts = ["0 0", "100% 0"];
    const n = 24;
    for (let i = n; i >= 0; i--) {
      const f = i / n, w = 0.5 + 0.5 * (0.7 * Math.sin(f * 11 + phase) + 0.3 * Math.sin(f * 23 - phase * 1.3));
      const d = Math.max(0, a) * w;                                // only ever removes pixels above the edge: never extends past it
      pts.push((f * 100).toFixed(2) + "% calc(100% - " + d.toFixed(2) + "px)");
    }
    heroEl.style.setProperty("clip-path", "polygon(" + pts.join(",") + ")");
    heroEl.classList.add("is-rippling");
  }

  function reset() {
    bar.x = bar.v = bar.t = hero.x = hero.v = hero.t = 0;
    if (raf) { cancelAnimationFrame(raf); raf = 0; }
    drawBar();
    heroEl = $("#hero"); drawHero();
  }

  function spring(s, dt) {
    s.v += ((s.t - s.x) * K - s.v * C) * dt;
    s.x += s.v * dt;
  }

  function frame(now) {
    raf = 0;
    const dt = Math.min(0.04, Math.max(0.001, (now - (last || now - 16)) / 1000));
    last = now;
    phase += dt * 9;
    if (now - lastScroll > 90) { bar.t = 0; hero.t = 0; }
    spring(bar, dt); spring(hero, dt);
    const quiet = bar.t === 0 && hero.t === 0 && Math.abs(bar.x) < 0.05 && Math.abs(bar.v) < 0.2 && Math.abs(hero.x) < 0.05 && Math.abs(hero.v) < 0.2;
    if (quiet || now - lastScroll > SETTLE_MS) { reset(); last = 0; return; }
    drawBar(); drawHero();
    raf = requestAnimationFrame(frame);
  }

  function onScroll() {
    const now = performance.now(), y = scrollY, dy = y - lastY, dt = now - lastT;
    lastY = y; lastT = now;
    if (!fxOn()) return;
    if (dt > 0 && dt < 200 && dy !== 0) {
      speed = speed * 0.5 + (Math.abs(dy) / dt * 1000) * 0.5;      // px per second, smoothed
      dir = dy > 0 ? 1 : -1;
    } else if (dy === 0) return;
    lastScroll = now;
    const ctx = $("#ctxbar");
    bar.t = ctx && ctx.classList.contains("show") ? Math.min(BAR_MAX, speed / 400) : 0;
    if (heroInView()) {
      const pad = parseFloat(getComputedStyle(heroEl).paddingBottom) || 0;
      heroCap = Math.max(0, Math.min(HERO_MAX, pad - KEEP_CLEAR));
      hero.t = Math.min(heroCap, speed / 160);
    } else hero.t = 0;
    if (!raf && (bar.t || hero.t)) raf = requestAnimationFrame(frame);
  }

  addEventListener("scroll", onScroll, { passive: true });
  const stop = () => { reset(); };
  if (App.fx && typeof App.fx.onChange === "function") App.fx.onChange((on) => { if (!on) stop(); });
  if (window.matchMedia) {
    const mq = matchMedia("(prefers-reduced-motion: reduce)");
    (mq.addEventListener ? mq.addEventListener.bind(mq, "change") : mq.addListener.bind(mq))(() => { if (!fxOn()) stop(); });
  }
  addEventListener("hashchange", stop);
  addEventListener("resize", () => { if (!raf) drawHero(); });
})();
