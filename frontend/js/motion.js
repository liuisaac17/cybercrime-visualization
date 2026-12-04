// Shared motion helpers (App.motion). Loaded right after core.js; everything that moves goes through here, so the
// reduced-motion rule lives in one place: every helper checks ok() and jumps to the end state when it is false.
// Calm and precise: motion starts from an element already on screen, goes somewhere meaningful, and never takes longer
// than --dur-3 (fling decay excepted). No randomness anywhere. The durations and easings mirror the CSS tokens in app.css.
App.motion = (() => {
  const mq = matchMedia("(prefers-reduced-motion: reduce)");
  const ok = () => !mq.matches;
  const tokens = {
    easeOut: "cubic-bezier(.2,.7,.2,1)", easeInOut: "cubic-bezier(.4,0,.2,1)", easeSettle: "cubic-bezier(.3,1.15,.6,1)",
    dur1: 120, dur2: 200, dur3: 320,
  };

  // ---------- number formats for tweens: the same words the page itself uses (data-fmt = int | compact | pct)
  const FMT = {
    int: (n) => App.fmt.int(n),
    compact: (n) => (typeof d3 !== "undefined" ? d3.format("~s")(Math.round(n)).replace("G", "B") : App.fmt.int(n)),
    pct: (n) => `${n > 0 ? "+" : ""}${Math.round(n)}%`,    // n is already in percent units
  };

  // ---------- number tween: from -> to over --dur-3, then the element's own final text is put back exactly
  const tweens = new Set();
  function tweenNumber(el, from, to, { fmt = "int", dur = tokens.dur3 } = {}) {
    const finalText = el.textContent;
    if (!ok() || !isFinite(from) || !isFinite(to) || from === to) return () => {};
    const f = typeof fmt === "function" ? fmt : FMT[fmt] || FMT.int;
    const t0 = performance.now();
    let raf = 0, dead = false;
    const stop = () => { dead = true; cancelAnimationFrame(raf); tweens.delete(stop); };
    const step = (now) => {
      if (dead) return;
      const p = Math.min(1, (now - t0) / dur), e = 1 - (1 - p) ** 3;       // ease-out cubic, the --ease-out family
      if (p >= 1) { el.textContent = finalText; stop(); return; }
      el.textContent = f(from + (to - from) * e);
      raf = requestAnimationFrame(step);
    };
    tweens.add(stop);
    raf = requestAnimationFrame(step);
    return stop;
  }

  // ---------- FLIP: First (snapshot before the page re-renders), Last (after), Invert, Play.
  // Elements carry data-key; [data-num] carries the number, [data-fmt] its format, [data-flip="width"] marks a bar fill that
  // grows or shrinks from its left edge (scaleX) instead of just moving.
  const anims = new Set();
  const pageRect = (el) => {
    const r = el.getBoundingClientRect();
    return { x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height };
  };
  function snapshot(root) {
    const m = new Map();
    root.querySelectorAll("[data-key]").forEach((el) => {
      const k = el.dataset.key;
      if (m.has(k)) return;                                  // keys are unique per view; the first one wins
      m.set(k, { rect: pageRect(el), num: el.dataset.num != null ? Number(el.dataset.num) : null });
    });
    return m;
  }
  function run(el, keyframes, dur) {
    const a = el.animate(keyframes, { duration: dur, easing: tokens.easeOut, fill: "backwards" });
    anims.add(a);
    const done = () => anims.delete(a);
    a.onfinish = done; a.oncancel = done;
  }
  function play(root, snap) {
    cancel();
    if (!ok() || !snap || !snap.size) return;
    root.querySelectorAll("[data-key]").forEach((el) => {
      const was = snap.get(el.dataset.key);
      if (!was) {                                            // a new key: it slides in 8px and fades up
        run(el, [{ opacity: 0, transform: "translateY(8px)" }, { opacity: 1, transform: "none" }], tokens.dur2);
        return;
      }
      const now = pageRect(el);
      const dx = was.rect.x - now.x, dy = was.rect.y - now.y;
      const sx = el.dataset.flip === "width" && now.w > 0 ? was.rect.w / now.w : 1;
      if (Math.abs(dx) > 0.5 || Math.abs(dy) > 0.5 || Math.abs(sx - 1) > 0.002) {
        run(el, [{ transform: `translate(${dx}px, ${dy}px) scaleX(${sx})`, transformOrigin: "0 50%" }, { transform: "none", transformOrigin: "0 50%" }], tokens.dur3);
      }
      if (el.dataset.num != null && was.num != null && Number(el.dataset.num) !== was.num) {
        tweenNumber(el, was.num, Number(el.dataset.num), { fmt: el.dataset.fmt || "int" });
      }
    });
  }
  function cancel() {
    for (const a of [...anims]) a.cancel();
    anims.clear();
    for (const s of [...tweens]) s();
  }
  const flip = { snapshot, play, cancel };

  // ---------- hover intent: no tooltip flicker while the pointer crosses a chart, no lag once someone is reading
  // enter(key, args, immediate): show args for the target `key`. The first show waits showDelay of the pointer staying on
  // one target; once something has been visible, moving to another target within warmMs shows at once. leave() hides
  // after hideDelay, and entering another target before then cancels the hide.
  function hoverIntent({ show, hide, showDelay = 90, hideDelay = 120, warmMs = 300 }) {
    let timer = 0, hideTimer = 0, pendingKey = null, pendingArgs = null, visible = false, lastHidden = -Infinity;
    const doShow = (args) => { visible = true; show(args); };
    const doHide = () => { clearTimeout(hideTimer); clearTimeout(timer); pendingKey = null; if (visible) { visible = false; lastHidden = performance.now(); hide(); } };
    return {
      enter(key, args, immediate = false) {
        clearTimeout(hideTimer);
        if (visible || immediate || performance.now() - lastHidden < warmMs) { clearTimeout(timer); pendingKey = null; doShow(args); return; }
        pendingArgs = args;
        if (pendingKey === key) return;                      // still resting on the same target: keep the running timer
        clearTimeout(timer);
        pendingKey = key;
        timer = setTimeout(() => { pendingKey = null; doShow(pendingArgs); }, showDelay);
      },
      leave() {
        clearTimeout(timer); pendingKey = null;
        if (!visible) return;
        clearTimeout(hideTimer);
        hideTimer = setTimeout(doHide, hideDelay);
      },
      hideNow: doHide,
      get visible() { return visible; },
    };
  }

  // ---------- fling: a glide that slows to a stop like a physical object, never bounces
  // v0 is a number (px/ms) or [vx, vy]; onFrame(dx, dy) moves things and may return false to stop dead (a wall was hit).
  // friction is the speed kept per 16ms; the glide ends under minV px/ms. onEnd() runs when it ends by itself (not when
  // cancelled). Returns { cancel, alive }.
  function decay(v0, onFrame, { friction = 0.92, minV = 0.02, onEnd } = {}) {
    let [vx, vy] = Array.isArray(v0) ? v0 : [v0, 0];
    if (!ok() || Math.hypot(vx, vy) < minV) return { cancel() {}, alive: () => false };
    let last = performance.now(), raf = 0, live = true;
    const end = () => { live = false; if (onEnd) onEnd(); };
    const step = (now) => {
      if (!live) return;
      const dt = Math.min(48, now - last);
      last = now;
      if (onFrame(vx * dt, vy * dt) === false) { end(); return; }
      const k = friction ** (dt / 16);
      vx *= k; vy *= k;
      if (Math.hypot(vx, vy) < minV) { end(); return; }
      raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    return { cancel() { live = false; cancelAnimationFrame(raf); }, alive: () => live };
  }

  // pointer velocity: the average over the last 80ms of moves (px/ms)
  function velocity(windowMs = 80) {
    let pts = [];
    return {
      push(x, y = 0, t = performance.now()) { pts.push([x, y, t]); pts = pts.filter((p) => t - p[2] <= windowMs); },
      reset() { pts = []; },
      get() {
        if (pts.length < 2) return [0, 0];
        const a = pts[0], b = pts[pts.length - 1], dt = b[2] - a[2];
        if (dt < 8 || performance.now() - b[2] > 100) return [0, 0];    // the pointer stopped before release: no fling
        return [(b[0] - a[0]) / dt, (b[1] - a[1]) / dt];
      },
    };
  }

  // smooth scrolling only when motion is welcome
  const behavior = () => (ok() ? "smooth" : "auto");

  return { ok, tokens, flip, tweenNumber, hoverIntent, decay, velocity, behavior, FMT };
})();
