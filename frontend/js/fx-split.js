// v17 "split": the liquid-glass menus bend what scrolls under them and split it into red, green and blue at the edges.
// index.html holds two SVG filters (#lg-split for the context bar, #lg-split-tab for the narrow tab row): a displacement map
// (neutral grey in the middle, a lens gradient at the edges) moves the red, green and blue channels of the backdrop by 1x, 1.1x
// and 1.2x of k (v17 review: 1x, 1.35x, 1.7x, so the fringe survives the light blur). This file (a) draws the lens map at each element's real size, (b) sets k from the scroll speed: 8 at rest, up to 40,
// decaying over about 400 ms, and (c) turns the filter on only where it can work: html.has-split.
// It is real refraction of the page underneath, so it needs a Chromium backdrop-filter that accepts url(); everywhere else, and under
// reduced motion, reduced transparency, more contrast or Effects off, the plain v14 glass stays.
(() => {
  const K_REST = 8, K_MAX = 40, TAU = 130;       // TAU ms: k - K_REST falls to ~5% in 400 ms
  const root = document.documentElement;
  const targets = [
    { id: "lg-split", sel: "#ctxbar", w: 0, h: 0 },
    { id: "lg-split-tab", sel: ".shell nav.pages", w: 0, h: 0 },
  ];
  const media = {
    motion: window.matchMedia ? matchMedia("(prefers-reduced-motion: reduce)") : null,
    transp: window.matchMedia ? matchMedia("(prefers-reduced-transparency: reduce)") : null,
    contrast: window.matchMedia ? matchMedia("(prefers-contrast: more)") : null,
  };

  const fxOn = () => (App.fx && typeof App.fx.on === "function" ? App.fx.on() : !(media.motion && media.motion.matches));
  const chromium = () => {
    const b = navigator.userAgentData && navigator.userAgentData.brands;
    if (b && b.length) return b.some((x) => /Chromium/i.test(x.brand));
    return /Chrome\/\d/.test(navigator.userAgent) && !/Firefox/.test(navigator.userAgent);
  };
  const supported = () => {
    try { return !!(window.CSS && CSS.supports && CSS.supports("backdrop-filter", "url(#lg-split)") && chromium()); } catch (e) { return false; }
  };
  const allowed = () => fxOn() && !(media.motion && media.motion.matches) && !(media.transp && media.transp.matches) && !(media.contrast && media.contrast.matches);

  let k = K_REST, raf = 0, last = 0, lastY = scrollY, lastT = performance.now(), active = false;

  const maps = (id) => { const f = document.getElementById(id); return f ? f.querySelectorAll("feDisplacementMap") : []; };
  function setK(v) {
    const m = [1, 1.35, 1.7];          // channel spread: wide enough that red and blue land several px apart (a visible fringe)
    for (const t of targets) maps(t.id).forEach((el, i) => el.setAttribute("scale", (v * m[i]).toFixed(2)));
  }

  /** The lens map: R and G carry the x and y push (128 = none). Strongest at the edges, falling to nothing bx px in from the ends (24px, or the bar's own side padding if smaller) and 24px (at most half the height) from top and bottom. */
  function lensURL(w, h, bx) {
    const c = document.createElement("canvas");
    c.width = w; c.height = h;
    const g = c.getContext("2d");
    if (!g) return null;
    const img = g.createImageData(w, h), bandY = Math.min(24, h / 2 - 1), bandX = Math.max(4, Math.min(24, bx)), d = img.data;
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < w; x++) {
        const dl = x + 0.5, dr = w - x - 0.5, dt = y + 0.5, db = h - y - 0.5;
        let nx = 0, ny = 0;
        if (dl < bandX) nx += Math.pow(1 - dl / bandX, 2);
        if (dr < bandX) nx -= Math.pow(1 - dr / bandX, 2);
        if (dt < bandY) ny += Math.pow(1 - dt / bandY, 2);
        if (db < bandY) ny -= Math.pow(1 - db / bandY, 2);
        const i = (y * w + x) * 4;
        d[i] = Math.max(0, Math.min(255, 128 + 127 * nx));
        d[i + 1] = Math.max(0, Math.min(255, 128 + 127 * ny));
        d[i + 2] = 128; d[i + 3] = 255;
      }
    }
    g.putImageData(img, 0, 0);
    try { return c.toDataURL("image/png"); } catch (e) { return null; }
  }
  function remap(t) {
    const el = document.querySelector(t.sel);
    if (!el) return;
    const r = el.getBoundingClientRect(), w = Math.round(r.width), h = Math.round(r.height);
    if (w < 8 || h < 8 || (Math.abs(w - t.w) < 2 && h === t.h)) return;
    const pad = t.id === "lg-split" ? parseFloat(getComputedStyle(el).paddingLeft) || 24 : 24;
    const url = lensURL(Math.min(w, 2000), h, pad);
    const im = document.getElementById(t.id) && document.getElementById(t.id).querySelector("feImage");
    if (!url || !im) return;
    t.w = w; t.h = h;
    im.setAttribute("href", url);
  }
  let rm = 0;
  const remapAll = () => { clearTimeout(rm); rm = setTimeout(() => targets.forEach(remap), 120); };

  function frame(now) {
    raf = 0;
    const dt = Math.min(64, Math.max(1, now - (last || now - 16)));
    last = now;
    k = K_REST + (k - K_REST) * Math.exp(-dt / TAU);
    if (k - K_REST < 0.05) { k = K_REST; setK(k); last = 0; return; }
    setK(k);
    raf = requestAnimationFrame(frame);
  }
  function onScroll() {
    const now = performance.now(), y = scrollY, dy = Math.abs(y - lastY), dt = now - lastT;
    lastY = y; lastT = now;
    if (!active || !dy || dt <= 0 || dt > 200) return;
    const v = dy / dt * 1000;                                        // px per second
    const target = Math.min(K_MAX, K_REST + v / 80);
    if (target > k) { k = target; setK(k); }
    if (!raf) { last = 0; raf = requestAnimationFrame(frame); }
  }

  function update() {
    const on = supported() && allowed();
    if (on === active) return;
    active = on;
    root.classList.toggle("has-split", on);
    if (on) { targets.forEach((t) => { t.w = t.h = 0; remap(t); }); setK(K_REST); }
    else { if (raf) { cancelAnimationFrame(raf); raf = 0; } k = K_REST; setK(k); }
  }

  const init = () => {
    update();
    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => { if (active) remapAll(); });
      targets.forEach((t) => { const el = document.querySelector(t.sel); if (el) ro.observe(el); });
    }
    addEventListener("resize", () => { if (active) remapAll(); });
  };
  addEventListener("scroll", onScroll, { passive: true });
  if (App.fx && typeof App.fx.onChange === "function") App.fx.onChange(update);
  Object.values(media).forEach((m) => { if (m) (m.addEventListener ? m.addEventListener("change", update) : m.addListener(update)); });
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
