// v17 section 7: interface sounds, synthesised with the Web Audio API. No audio files, no fetches, no music, no loops.
//   App.sound.play(name, opts) -> plays one sound now (names: tick slide on off pluck pluck-off move popup popdown chime buzz shatter decrypt)
//   App.sound.on()             -> true while the "Sound" switch is on (saved in localStorage "sound": "1" or "0"; default off since v20)
//   App.sound.set(bool)        -> change it; the header switch follows
// Everything is wired by event delegation and observers, so no other file knows about it. Rules (spec section 7):
//   - only trusted user events cause a sound (event.isTrusted); page loads and scripted changes are silent
//   - one sound per gesture: for 30 ms after a click/key/change the candidates are collected and the strongest plays
//     (shatter > slide > error > select > pop > tick); a global 40 ms rate limit; moves are the exception (25 per second)
//   - the AudioContext starts on the first gesture and is suspended while the tab is hidden; Sound off = silence
//   - master gain 0.12 into a compressor: soft attack/decay envelopes, no clipping
(() => {
  const KEY = "sound";
  const DEFAULT_ON = false;           // v20: off until the reader turns it on; a saved "1" or "0" still wins
  const MASTER = 0.12;
  const GESTURE_MS = 30;              // how long a gesture collects candidates before the strongest one plays
  const MIN_GAP_MS = 40;              // global rate limit
  const MOVE_GAP_MS = 40;             // 25 move ticks per second

  const readSaved = () => { try { const v = localStorage.getItem(KEY); return v === "1" ? true : v === "0" ? false : null; } catch (e) { return null; } };
  let saved = readSaved();
  const isOn = () => (saved !== null ? saved : DEFAULT_ON);

  // ---------- voices: (ctx, dest, t0, opts) -> length in seconds
  const noiseCache = new WeakMap();
  function noise(c) {
    let b = noiseCache.get(c);
    if (!b) {
      b = c.createBuffer(1, Math.max(1, Math.floor(c.sampleRate * 0.25)), c.sampleRate);
      const d = b.getChannelData(0);
      for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
      noiseCache.set(c, b);
    }
    return b;
  }
  // a gain node with a soft attack and an exponential decay; connects to dest
  function env(c, dest, t0, peak, attack, dur) {
    const g = c.createGain();
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.linearRampToValueAtTime(peak, t0 + attack);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    g.connect(dest);
    return g;
  }
  function osc(c, type, f0, f1, t0, dur, out) {
    const o = c.createOscillator();
    o.type = type;
    o.frequency.setValueAtTime(f0, t0);
    if (f1 !== f0) o.frequency.exponentialRampToValueAtTime(f1, t0 + dur);
    o.connect(out);
    o.start(t0);
    o.stop(t0 + dur + 0.02);
  }
  function burst(c, out, t0, len, type, freq, q) {
    const s = c.createBufferSource();
    s.buffer = noise(c);
    const f = c.createBiquadFilter();
    f.type = type;
    f.frequency.value = freq;
    f.Q.value = q;
    s.connect(f);
    f.connect(out);
    s.start(t0, Math.random() * 0.2);
    s.stop(t0 + len + 0.01);
  }
  function panned(c, dest, pan) {
    if (!c.createStereoPanner) return dest;
    const p = c.createStereoPanner();
    p.pan.value = Math.max(-1, Math.min(1, pan));
    p.connect(dest);
    return p;
  }
  const rand = (a, b) => a + Math.random() * (b - a);

  function note(c, d, t, type, f0, f1, dur, peak, attack) {
    osc(c, type, f0, f1, t, dur, env(c, d, t, peak, attack, dur));
  }
  function pluck(c, d, t, f) { note(c, d, t, "triangle", f, f, 0.075, 1.3, 0.003); return 0.09; }

  const V = {
    // 6 ms band-passed noise at ~3 kHz + a 1.8 kHz sine blip, 30 ms
    tick(c, d, t) {
      burst(c, env(c, d, t, 2.6, 0.0006, 0.006), t, 0.006, "bandpass", 3000, 1.2);
      note(c, d, t, "sine", 1800, 1800, 0.03, 0.4, 0.002);
      return 0.035;
    },
    // sine glide 320 -> 520 Hz, 140 ms, light low-pass (a quiet fifth above makes it a two-tone)
    slide(c, d, t) {
      const lp = c.createBiquadFilter();
      lp.type = "lowpass";
      lp.frequency.value = 2400;
      lp.connect(d);
      note(c, lp, t, "sine", 320, 520, 0.14, 0.8, 0.012);
      note(c, lp, t, "sine", 480, 780, 0.14, 0.25, 0.012);
      return 0.16;
    },
    // triangle 660 -> 990 (on), 990 -> 660 (off), 2 x 45 ms
    on(c, d, t) { note(c, d, t, "triangle", 660, 660, 0.045, 0.75, 0.004); note(c, d, t + 0.045, "triangle", 990, 990, 0.045, 0.75, 0.004); return 0.1; },
    off(c, d, t) { note(c, d, t, "triangle", 990, 990, 0.045, 0.75, 0.004); note(c, d, t + 0.045, "triangle", 660, 660, 0.045, 0.75, 0.004); return 0.1; },
    // triangle 880 Hz, 60 ms exponential decay; checkbox off: 660 Hz
    pluck(c, d, t) { return pluck(c, d, t, 880); },
    "pluck-off"(c, d, t) { return pluck(c, d, t, 660); },
    // a 3 ms click; pitch rises with the position (400-1200 Hz)
    move(c, d, t, o) {
      const pos = Math.max(0, Math.min(1, o && typeof o.pos === "number" ? o.pos : 0.5));
      burst(c, env(c, d, t, 14, 0.0005, 0.004), t, 0.004, "bandpass", 400 + 800 * pos, 6);
      return 0.006;
    },
    popup(c, d, t) { note(c, d, t, "sine", 420, 700, 0.07, 1.2, 0.008); return 0.09; },
    popdown(c, d, t) { note(c, d, t, "sine", 700, 420, 0.07, 1.2, 0.008); return 0.09; },
    // sine 1320 then 1760 Hz, 2 x 90 ms, quieter than the rest
    chime(c, d, t) { note(c, d, t, "sine", 1320, 1320, 0.09, 0.45, 0.006); note(c, d, t + 0.09, "sine", 1760, 1760, 0.09, 0.45, 0.006); return 0.19; },
    // square 140 Hz through a low-pass, 120 ms
    buzz(c, d, t) {
      const lp = c.createBiquadFilter();
      lp.type = "lowpass";
      lp.frequency.value = 380;
      lp.Q.value = 0.7;
      lp.connect(d);
      note(c, lp, t, "square", 140, 140, 0.12, 0.7, 0.01);
      return 0.14;
    },
    // 12 tiny ticks over 400 ms, quiet
    decrypt(c, d, t) {
      for (let i = 0; i < 12; i++) burst(c, env(c, d, t + i * 0.0363, 1.1, 0.0005, 0.004), t + i * 0.0363, 0.004, "bandpass", rand(3500, 6500), 3);
      return 0.41;
    },
  };
  // a sharp high-passed crack, then 6-10 short random high pings (2-6 kHz) over 600 ms, panned by where the pieces fly
  V.shatter = function (c, d, t, o) {
    const x = o && typeof o.x === "number" ? o.x : 0;
    burst(c, env(c, d, t, 2.4, 0.0008, 0.06), t, 0.06, "highpass", 2500, 0.7);
    burst(c, env(c, panned(c, d, x * 0.3), t + 0.012, 1.4, 0.001, 0.12), t + 0.012, 0.12, "bandpass", 5200, 0.9);
    const n = 6 + Math.floor(Math.random() * 5);
    for (let i = 0; i < n; i++) {
      const at = 0.08 + (i / n) * 0.5 + rand(0, 0.04);
      const dur = rand(0.045, 0.08);
      const f = rand(2000, 6000);
      note(c, panned(c, d, x * 0.5 + rand(-0.7, 0.7)), t + at, "sine", f, f, dur, rand(0.18, 0.32), 0.002);
    }
    return 0.69;
  };

  // ---------- the master bus: gain -> compressor -> speakers
  function chain(c) {
    const input = c.createGain();
    input.gain.value = MASTER;
    const comp = c.createDynamicsCompressor();
    comp.threshold.value = -14;
    comp.knee.value = 12;
    comp.ratio.value = 8;
    comp.attack.value = 0.003;
    comp.release.value = 0.12;
    input.connect(comp);
    comp.connect(c.destination);
    return input;
  }

  // ---------- the live context
  const log = [];
  let ctx = null, bus = null, lastPlay = 0, lastMove = 0;
  function ensure() {
    if (ctx) return ctx;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    try { ctx = new AC({ latencyHint: "interactive" }); bus = chain(ctx); } catch (e) { ctx = null; return null; }
    return ctx;
  }
  function wake() { if (ctx && ctx.state === "suspended" && !document.hidden && isOn()) { try { ctx.resume(); } catch (e) { /* the next gesture tries again */ } } }
  document.addEventListener("visibilitychange", () => {
    if (!ctx) return;
    try { if (document.hidden) ctx.suspend(); else wake(); } catch (e) { /* ignore */ }
  });

  // fire(name, opts, delaySeconds) -> true when it was scheduled
  function fire(name, opts, delay) {
    if (!isOn() || !V[name]) return false;
    const c = ensure();
    if (!c || document.hidden) return false;
    wake();
    V[name](c, bus, c.currentTime + 0.004 + (delay || 0), opts || {});
    log.push(name);
    return true;
  }
  const now = () => performance.now();
  // a normal sound: obeys the global rate limit
  function play(name, opts) {
    const t = now();
    if (name !== "move" && t - lastPlay < MIN_GAP_MS) return false;
    if (name === "move") { if (t - lastMove < MOVE_GAP_MS) return false; lastMove = t; }
    const ok = fire(name, opts, 0);
    if (ok && name !== "move") lastPlay = t;
    return ok;
  }
  // an outcome of the gesture (an error, a chime, the decrypt ticks): never dropped, only moved past the previous sound
  function extra(name, opts) {
    const t = now();
    const wait = Math.max(0, MIN_GAP_MS - (t - lastPlay)) / 1000;
    if (fire(name, opts, wait)) lastPlay = t + wait * 1000;
  }

  // ---------- gestures: collect for 30 ms, play the strongest
  const PR = { shatter: 100, slide: 90, error: 80, switch: 56, select: 55, popup: 51, popdown: 50, tick: 10 };
  let g = null, lastX = 0;
  let afterFlush = [];
  function touch(cand) {
    const t = now();
    if (!g || g.flushed) {
      g = { t, flushed: false, spent: false, cands: [] };
      const mine = g;
      setTimeout(() => flush(mine), GESTURE_MS);
    } else g.t = t;
    if (cand) g.cands.push(cand);
    return g;
  }
  function resolve(c) {
    const r = typeof c.fn === "function" ? c.fn() : c.name;
    if (!r) return null;
    return typeof r === "string" ? { name: r, opts: c.opts } : r;
  }
  function flush(mine) {
    mine.flushed = true;
    let best = null;
    for (const c of mine.cands) if (!best || c.pr > best.pr) best = c;
    mine.cands = [];
    if (best) {
      const r = resolve(best);
      if (r) { if (!mine.noPlay) play(r.name, r.opts); mine.spent = true; }
    }
    const later = afterFlush;
    afterFlush = [];
    for (const fn of later) fn();
  }
  // a candidate from an observer: joins the open gesture, or plays once if the last gesture is recent and has not made a sound
  function claim(cand, horizon) {
    const t = now();
    if (!g || t - g.t > (horizon || 300)) return false;
    if (!g.flushed) { g.cands.push(cand); return true; }
    if (g.spent) return false;
    const r = resolve(cand);
    if (!r) return false;
    if (play(r.name, r.opts)) g.spent = true;
    return true;
  }
  // an outcome that always sounds, after the gesture's own sound
  function outcome(name, opts, horizon) {
    const t = now();
    if (horizon !== 0 && (!g || t - g.t > horizon)) return;
    const run = () => extra(name, opts);
    if (g && !g.flushed) afterFlush.push(run); else run();
  }

  // ---------- classification of a click
  const SELECT = '[role=option],[role=menuitem],[role=menuitemradio],[role=menuitemcheckbox],[role=tab],[role=radio],.seg button,#presets button,[aria-pressed],th[aria-sort],th button,[role=columnheader] button';
  const BUTTONISH = 'button,a[href],[role=button],summary,input[type=button],input[type=submit]';
  const disabled = (el) => el.disabled || el.getAttribute("aria-disabled") === "true";
  function hashPath(h) { return String(h || "").replace(/^#/, "").split("?")[0]; }
  function classify(t) {
    if (!(t instanceof Element)) return null;
    if (t.closest(".timebar, .fx-shatter, .fx-decrypt-ov")) return null;
    const a = t.closest("a[href]");
    if (a && !disabled(a)) {
      const href = a.getAttribute("href") || "";
      if (href.indexOf("#/") === 0 && href !== location.hash) return { pr: PR.slide, name: "slide" };
    }
    const sw = t.closest("[role=switch],.switch-row");
    if (sw) {
      const el = sw.matches("[role=switch]") ? sw : sw.querySelector("[role=switch]");
      if (el && !disabled(el)) return { pr: PR.switch, fn: () => (el.getAttribute("aria-checked") === "true" ? "on" : "off") };
    }
    let inp = t.closest("input[type=checkbox],input[type=radio]");
    if (!inp) {
      const lab = t.closest("label");
      inp = lab ? (lab.control || lab.querySelector("input[type=checkbox],input[type=radio]")) : null;
      if (inp && !/^(checkbox|radio)$/.test(inp.type)) inp = null;
    }
    if (inp && !inp.disabled) return { pr: PR.select, fn: () => (inp.type === "checkbox" && !inp.checked ? "pluck-off" : "pluck") };
    const sel = t.closest(SELECT);
    if (sel && !disabled(sel) && !sel.hasAttribute("aria-expanded")) return { pr: PR.select, name: "pluck" };
    const b = t.closest(BUTTONISH);
    if (b && !disabled(b)) return { pr: PR.tick, name: "tick" };
    return null;
  }

  // ---------- events
  const unlock = (e) => { if (!e.isTrusted) return; if (isOn()) { ensure(); wake(); } };
  document.addEventListener("pointerdown", unlock, true);
  document.addEventListener("keydown", unlock, true);
  document.addEventListener("click", unlock, true);

  document.addEventListener("click", (e) => {
    if (!e.isTrusted) return;
    lastX = e.clientX;
    const cand = classify(e.target);
    touch(cand);
  }, true);
  document.addEventListener("change", (e) => { if (e.isTrusted) touch(null); }, true);
  document.addEventListener("pointerdown", (e) => {
    if (!e.isTrusted) return;
    touch(null);
    if (e.target instanceof Element && e.target.closest(".timebar")) drag = e.target.closest(".timebar");
  }, true);
  document.addEventListener("pointerup", (e) => { if (e.isTrusted) { touch(null); drag = null; } }, true);
  document.addEventListener("pointercancel", () => { drag = null; }, true);

  // moving: pointer drags on the time bar, sliders, arrow keys on the time bar
  let drag = null;
  document.addEventListener("pointermove", (e) => {
    if (!drag || !e.isTrusted) return;
    const r = drag.getBoundingClientRect();
    if (r.width > 0) play("move", { pos: (e.clientX - r.left) / r.width });
  }, true);
  document.addEventListener("input", (e) => {
    const t = e.target;
    if (!e.isTrusted || !(t instanceof HTMLInputElement) || t.type !== "range") return;
    const lo = +t.min || 0, hi = t.max === "" ? 100 : +t.max;
    play("move", { pos: hi > lo ? (+t.value - lo) / (hi - lo) : 0.5 });
  }, true);
  const barCenter = () => {
    const bar = document.getElementById("timebar");
    const w = bar && bar.querySelector(".brushwin");
    if (!w || !bar.clientWidth) return null;
    return (parseFloat(w.getAttribute("x")) + parseFloat(w.getAttribute("width")) / 2) / bar.clientWidth;
  };
  const MOVE_KEYS = ["ArrowLeft", "ArrowRight", "Home", "End"];
  document.addEventListener("keydown", (e) => {
    if (!e.isTrusted) return;
    touch(null);
    if (MOVE_KEYS.indexOf(e.key) < 0 || !(e.target instanceof Element) || !e.target.closest("#timebar")) return;
    const before = barCenter();
    setTimeout(() => {
      const after = barCenter();
      if (after !== null && after !== before) play("move", { pos: after });
    }, 0);
  }, true);

  // navigation: a page or sub-tab changes within 300 ms of a trusted gesture
  window.addEventListener("hashchange", (e) => {
    if (hashPath(e.oldURL && e.oldURL.split("#")[1]) === hashPath(e.newURL && e.newURL.split("#")[1])) return;
    claim({ pr: PR.slide, name: "slide" }, 300);
  });
  let lastPage = null;
  if (App.onRender) App.onRender((s) => {
    const k = `${s.page}/${s.rest}`;
    if (lastPage !== null && k !== lastPage) claim({ pr: PR.slide, name: "slide" }, 300);
    lastPage = k;
  });

  // ---------- observers: expanded/collapsed, dialogs, the bell, errors, Breach, Decrypt
  const lastText = new Map();
  let lastDecrypt = -1e9;     // the Bottom line and the hero sentence decrypt together: one burst of ticks, not two
  const visible = (el) => !el.hidden && !/(^|\s)hidden(\s|$)/.test(el.getAttribute("class") || "") && (el.tagName !== "DIALOG" || el.hasAttribute("open"));
  const badge = () => document.getElementById("bell-badge");
  const badgeCount = () => { const b = badge(); return !b || b.classList.contains("hidden") ? 0 : (parseInt(b.textContent, 10) || (b.textContent.trim() ? 1 : 0)); };
  let bellCount = 0;
  const reduced = () => (App.fx && App.fx.reduced) || (App.motion && typeof App.motion.ok === "function" && !App.motion.ok());

  function textEvent(el) {
    if (el.closest("#d-err")) {
      const tx = el.closest("#d-err").textContent.trim();
      const had = lastText.get("d-err") || "";
      lastText.set("d-err", tx);
      if (tx && tx !== had) claim({ pr: PR.error, name: "buzz" }, 1500);
    }
    const hint = el.closest("#wl-hint");
    if (hint) {
      const tx = hint.textContent.trim();
      const had = lastText.get("wl-hint") || "";
      lastText.set("wl-hint", tx);
      if (tx !== had && /Already on your watchlist/i.test(tx)) claim({ pr: PR.error, name: "buzz" }, 1500);
    }
    if (el.closest("#bell-badge")) bellEvent();
  }
  function bellEvent() {
    const n = badgeCount();
    const up = n > bellCount;
    bellCount = n;
    if (up && ctx) outcome("chime", null, 0);
  }

  const mo = new MutationObserver((list) => {
    for (const m of list) {
      const t = m.target;
      if (m.type === "attributes") {
        if (!(t instanceof Element)) continue;
        if (m.attributeName === "aria-expanded") {
          const v = t.getAttribute("aria-expanded");
          if (v === m.oldValue || t.getAttribute("role") === "combobox") continue;
          claim(v === "true" ? { pr: PR.popup, name: "popup" } : { pr: PR.popdown, name: "popdown" }, 300);
        } else if (t.id === "bell-badge") {
          bellEvent();
        } else if (t.matches("[role=dialog],dialog")) {
          const old = m.oldValue;
          const was = m.attributeName === "class" ? !/(^|\s)hidden(\s|$)/.test(old || "")
            : m.attributeName === "hidden" ? old === null : old !== null;
          const is = visible(t);
          if (was !== is) claim(is ? { pr: PR.popup, name: "popup" } : { pr: PR.popdown, name: "popdown" }, 300);
        }
      } else {
        if (m.type === "characterData") { if (t.parentElement) textEvent(t.parentElement); continue; }
        if (t instanceof Element) textEvent(t);
        for (const n of m.addedNodes) {
          if (!(n instanceof Element)) continue;
          if (n.classList.contains("fx-shatter") || n.querySelector(".fx-shatter")) {
            claim({ pr: PR.shatter, fn: () => (reduced() ? "tick" : { name: "shatter", opts: { x: (lastX / Math.max(1, window.innerWidth)) * 2 - 1 } }) }, 600);
          }
          if ((n.classList.contains("fx-decrypt-ov") || n.querySelector(".fx-decrypt-ov")) && now() - lastDecrypt > 600) { lastDecrypt = now(); outcome("decrypt", null, 4000); }
          if (n.id === "wl-hint" || n.id === "d-err" || n.id === "bell-badge" || n.querySelector("#wl-hint,#d-err,#bell-badge")) textEvent(n.id ? n : (n.querySelector("#wl-hint,#d-err,#bell-badge")));
        }
      }
    }
  });

  // ---------- the header switch
  let sw = null;
  function mount() {
    const slot = document.getElementById("sound-toggle");
    if (!slot || sw || !App.switch) return;
    slot.style.setProperty("margin-left", "0");          // sits right after "Effects", which pushes both to the right
    sw = App.switch({ label: "Sound", checked: isOn(), onchange: (v) => set(v), id: "sound-switch" });
    slot.replaceChildren(sw.el);
  }
  function set(v) {
    saved = !!v;
    try { localStorage.setItem(KEY, saved ? "1" : "0"); } catch (e) { /* private mode: lasts until reload */ }
    if (sw) sw.set(saved);
    if (saved) { ensure(); wake(); } else if (ctx) { try { ctx.suspend(); } catch (e) { /* ignore */ } }
  }
  window.addEventListener("storage", (e) => { if (e.key === KEY) { saved = readSaved(); if (sw) sw.set(isOn()); } });

  App.sound = {
    play,
    on: isOn,
    set,
    mount,
    _log: log,                          // test hooks: the names actually played, the voices and the master bus
    _voices: V,
    _chain: chain,
  };

  function start() {
    bellCount = badgeCount();
    mo.observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true,
      attributeOldValue: true, attributeFilter: ["aria-expanded", "open", "class", "hidden"] });
    mount();
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
