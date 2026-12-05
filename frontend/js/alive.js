// Personality: the footer owl "Hoot" (it glances left when the pointer enters the footer; it no longer blinks or hops by itself) and the
// first-visit tip that shows what the time window does. v13: no typewriter, no pixel hand, no ambient motion.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const motionOk = () => App.motion.ok();
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private mode: the tip may show again; harmless */ } },
  };

  // ---------------------------------------------------------------- 1. the pixel field (footer, bottom right; decorative and static)
  // A pixel mosaic dissolving out of the corner: square cells with dark gaps, dense at the very corner, scattering up and to the left,
  // with one small bright cluster near the corner. Seeded, so it is identical on every load. Nothing here moves.
  const PITCH = 8, CELL = 6;                          // 6px squares, 2px gaps
  const TONES = ["#861F41", "#9E2A50", "#B8436A"];    // VT maroon tones (the bar behind is maroon-deep #6B1834)
  const ROSE = "#F2D4DD", ORANGE = "#E5751F", TINT = "#F7B27A";
  function mulberry32(a) {
    return () => {
      a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  // offsets from the bottom-right corner cell (0 = the corner itself): [right, up, colour]
  const CLUSTER = [[3, 2, TINT], [4, 2, TINT], [3, 3, TINT], [4, 1, ORANGE], [2, 3, ORANGE]];
  function field(pal, cols, rows) {
    pal.replaceChildren();
    const rnd = mulberry32(20261209);
    const svg = document.createElementNS(NS, "svg");
    const w = cols * PITCH - (PITCH - CELL), hgt = rows * PITCH - (PITCH - CELL);
    svg.setAttribute("viewBox", `0 0 ${w} ${hgt}`);
    svg.setAttribute("width", w); svg.setAttribute("height", hgt);
    svg.setAttribute("shape-rendering", "crispEdges");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const put = (x, y, fill) => {
      const r = document.createElementNS(NS, "rect");
      r.setAttribute("x", x * PITCH); r.setAttribute("y", y * PITCH);
      r.setAttribute("width", CELL); r.setAttribute("height", CELL); r.setAttribute("fill", fill);
      svg.appendChild(r);
    };
    const special = new Map(CLUSTER.map(([dx, dy, c]) => [(cols - 1 - dx) + "," + (rows - 1 - dy), c]));
    for (let y = 0; y < rows; y++) {
      for (let x = 0; x < cols; x++) {
        const roll = rnd(), pick = rnd(), tone = rnd();   // always draw all three so the pattern does not shift with the thresholds
        const sp = special.get(x + "," + y);
        if (sp) { put(x, y, sp); continue; }
        // distance from the corner as a fraction of the grid (rows count a little more: the grid is wider than tall)
        const dx = (cols - 1 - x) / cols, dy = (rows - 1 - y) / rows;
        const d = Math.sqrt(dx * dx + (dy * 1.25) * (dy * 1.25));
        const p = Math.pow(Math.max(0, 1 - d * 0.95), 1.3);   // 1 at the corner, falling to 0 beyond the diagonal
        if (roll >= p) continue;
        put(x, y, pick < 0.07 ? ROSE : TONES[Math.min(2, Math.floor(tone * (0.8 + p * 2.4)))]);
      }
    }
    pal.appendChild(svg);
  }
  const palMq = window.matchMedia ? window.matchMedia("(max-width: 640px)") : null;
  function pixelField() {
    const pal = document.querySelector(".pixel-pal");
    if (!pal) return;
    const small = !!(palMq && palMq.matches);
    const key = small ? "s" : "l";
    if (pal.dataset.size === key) return;
    pal.dataset.size = key;
    field(pal, small ? 15 : 26, small ? 7 : 12);
  }
  if (palMq) { if (palMq.addEventListener) palMq.addEventListener("change", pixelField); else palMq.addListener(pixelField); }

  // ---------------------------------------------------------------- 2. the search box, shown working
  // v13: the search placeholder is static and lives in index.html; nothing types into it.
  const BASE_PH = "Search, e.g. Qilin or CVE-2024-21762";
  // v14: below 480px the bell shares the row with the search box, so the short form fits
  const SHORT_PH = "Search, e.g. Qilin";
  const narrowMq = window.matchMedia ? window.matchMedia("(max-width: 479px)") : null;
  function searchHint() {
    const inp = document.getElementById("find");
    const want = narrowMq && narrowMq.matches ? SHORT_PH : BASE_PH;
    if (inp && inp.placeholder !== want) inp.placeholder = want;
  }
  if (narrowMq) { if (narrowMq.addEventListener) narrowMq.addEventListener("change", searchHint); else narrowMq.addListener(searchHint); }

  // ---------------------------------------------------------------- 3. the time window, shown working (first visit only)
  const TIP_TEXT = "Drag the yellow window to pick dates";
  let tip = null, tipDemoStarted = false;

  function showTip() {
    const tb = document.getElementById("timebar");
    if (tip || store.get("alive-timebar-demo") === "1" || !tb) return;
    if (!tb.querySelector(".brushwin")) return;
    const chip = document.createElement("div");
    chip.className = "tb-tip";
    chip.setAttribute("role", "note");
    const text = document.createElement("span");
    text.textContent = TIP_TEXT;
    const x = document.createElement("button");
    x.type = "button"; x.className = "tb-tip-x"; x.setAttribute("aria-label", "Dismiss the tip");
    x.innerHTML = '<svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true" focusable="false"><path d="M2 2l8 8M10 2l-8 8" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>';
    chip.append(text, x);
    document.body.appendChild(chip);

    let raf = 0;

    const place = () => {
      raf = 0;
      if (!tip) return;
      const win = tb.querySelector(".brushwin");
      const r = win && win.getBoundingClientRect();
      const tbr = tb.getBoundingClientRect();
      const visible = r && tb.offsetParent !== null && tbr.height > 0 && r.bottom > 0 && r.top < innerHeight;
      if (!visible) {
        chip.classList.add("off");
        return;
      }
      const cw = chip.offsetWidth, ch = chip.offsetHeight;
      const box = (tb.closest(".window") || tb).getBoundingClientRect();
      const mid = r.left + r.width / 2;
      // first choice: below the timebar, notch up at the window's centre, clamped inside the .window box (nothing but the bar is above it)
      const below = tbr.bottom + 10;
      let left, top, side;
      if (below + ch <= innerHeight - 8) {
        const lo = Math.max(8, box.left), hi = Math.min(innerWidth - 8, box.right);
        left = Math.max(lo, Math.min(hi - cw, mid - cw / 2));
        top = below; side = "below";
        chip.style.setProperty("--notch", Math.max(14, Math.min(cw - 14, mid - left)) + "px");
      } else {                                // no room below: to the left of the window, vertically centred, notch pointing right
        left = Math.max(8, r.left - cw - 10);
        top = r.top + r.height / 2 - ch / 2; side = "left";
      }
      if (top < 52 && side === "left") { chip.classList.add("off"); return; }
      chip.classList.remove("off");
      chip.dataset.side = side;
      chip.style.left = left + "px";
      chip.style.top = top + "px";
    };
    const schedule = () => { if (!raf) raf = requestAnimationFrame(place); };
    const onDown = () => dismiss();
    const onNav = () => dismiss();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
    ro?.observe(tb);
    addEventListener("scroll", schedule, { passive: true });
    addEventListener("resize", schedule);
    tb.addEventListener("pointerdown", onDown, true);
    tb.addEventListener("keydown", onDown, true);
    addEventListener("hashchange", onNav);
    x.addEventListener("click", () => dismiss());

    function dismiss() {
      if (!tip) return;
      tip = null;
      store.set("alive-timebar-demo", "1");
      cancelAnimationFrame(raf);
      ro?.disconnect();
      removeEventListener("scroll", schedule); removeEventListener("resize", schedule); removeEventListener("hashchange", onNav);
      tb.removeEventListener("pointerdown", onDown, true); tb.removeEventListener("keydown", onDown, true);
      chip.remove();
    }
    tip = { dismiss, el: chip };
    place();
  }

  // 1.2 s after the first page render that has a timebar (the bar draws once the data is in, so wait for it a little longer)
  function armTipDemo() {
    if (store.get("alive-timebar-demo") === "1" || tipDemoStarted) return;
    tipDemoStarted = true;
    let tries = 0;
    const attempt = () => {
      const tb = document.getElementById("timebar");
      if (tb && tb.offsetParent !== null && tb.querySelector(".brushwin")) { showTip(); return; }
      if (++tries < 20) setTimeout(attempt, 500);
    };
    setTimeout(attempt, 1200);
  }

  const start = () => { pixelField(); searchHint(); App.onRender(armTipDemo); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();

  App.alive = { TIP_TEXT, BASE_PH, dismissTip: () => tip && tip.dismiss() };
})();
