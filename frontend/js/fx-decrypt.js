// v17 Decrypt: App.decrypt(el) resolves an element's text from random glyphs, left to right, in under 600ms, like a file being decrypted.
// The real text is in the DOM from the start (a screen reader reads it at once, and the element stays selectable); the animation runs on an
// aria-hidden, inert copy laid over it while the real one is held at opacity 0. Used when the time window changes, never on first load.
// With reduced motion or Effects off it does nothing. Nothing is left behind: the copy is removed and the opacity restored when it ends,
// when it is called again for the same element, or when the element leaves the page. requestAnimationFrame runs only while it plays.
App.decrypt = (() => {
  const GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789#%$&@\u2591\u2592\u2593\u2502\u2500\u253C";
  const MAX_MS = 580, SWAP_MS = 55;
  const running = new WeakMap();                               // element -> cancel()
  const on = () => App.motion.ok() && !(App.fx && typeof App.fx.on === "function" && !App.fx.on());
  const glyph = () => GLYPHS[(Math.random() * GLYPHS.length) | 0];

  function decrypt(el) {
    if (!el || !el.isConnected || !on()) return;
    const prev = running.get(el);
    if (prev) prev();
    if (!el.textContent.trim() || !el.offsetParent) return;
    const ov = el.cloneNode(true);
    ov.removeAttribute("id");
    for (const n of ov.querySelectorAll("[id]")) n.removeAttribute("id");
    for (const a of ov.querySelectorAll("a")) { a.removeAttribute("href"); a.setAttribute("tabindex", "-1"); }
    ov.classList.add("fx-decrypt-ov");
    ov.setAttribute("aria-hidden", "true");
    ov.inert = true;
    Object.assign(ov.style, { position: "absolute", margin: "0", boxSizing: "border-box", overflow: "hidden", pointerEvents: "none", zIndex: "6" });
    // the text nodes, in order, with their real strings
    const nodes = [], walker = document.createTreeWalker(ov, NodeFilter.SHOW_TEXT);
    let total = 0;
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const real = n.nodeValue;
      nodes.push({ n, real });
      total += real.replace(/\s/g, "").length;
    }
    if (!total) return;
    const was = el.style.opacity;
    const place = () => {
      ov.style.left = `${el.offsetLeft}px`; ov.style.top = `${el.offsetTop}px`;
      ov.style.width = `${el.offsetWidth}px`; ov.style.height = `${el.offsetHeight}px`;
    };
    place();
    el.after(ov);
    el.style.opacity = "0";
    const dur = Math.max(320, Math.min(MAX_MS, 240 + total * 1.6));
    const t0 = performance.now();
    let raf = 0, lastSwap = -1e9, done = false;
    const finish = () => {
      if (done) return;
      done = true;
      if (raf) cancelAnimationFrame(raf);
      ov.remove();
      if (el.isConnected) { if (was) el.style.opacity = was; else el.style.removeProperty("opacity"); }
      if (running.get(el) === finish) running.delete(el);
    };
    running.set(el, finish);
    const frame = (now) => {
      raf = 0;
      if (!el.isConnected || !on()) { finish(); return; }
      const e = now - t0;
      if (e >= dur) { finish(); return; }
      place();
      const reveal = Math.floor((e / dur) * total);              // non-space characters resolved so far, left to right
      if (now - lastSwap >= SWAP_MS) {
        lastSwap = now;
        let seen = 0;
        for (const o of nodes) {
          let out = "";
          for (const ch of o.real) {
            if (/\s/.test(ch)) { out += ch; continue; }
            out += seen < reveal ? ch : glyph();
            seen++;
          }
          o.n.nodeValue = out;
        }
      }
      raf = requestAnimationFrame(frame);
    };
    frame(t0);                                                   // first frame now: the text is already scrambled when the copy appears
  }
  return decrypt;
})();
