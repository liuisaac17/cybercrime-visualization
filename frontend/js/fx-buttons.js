// v17 button effects: one effect per KIND of button, so the behaviour stays learnable.
//   roll    primary actions (.btn)                  the label rolls up, a copy rolls in from below, the fill deepens
//   pixel   secondary actions, pagers               a 6x3 pixel dissolve fills the button; white text appears with each filled cell
//   arrow   navigation buttons ("Show ...")         an arrow slides in from the left and pushes the label right
//   lock    investigate buttons, hero icons, cards  viewfinder brackets open outward; a small arrow slides through
//   ff      fast actions ("Show the new data")      a small square of chevrons stretches across the button and back
//   sheen   hero dock presets                       a glass sheen follows the pointer
//   custom  "Custom dates"                          a calendar glyph slides out left, an arrow slides in right
//   reveal  the bell, the sidebar toggle            a small round glyph grows out of the side and tucks back
// Also adds the shadcn taxonomy as attributes: data-slot="button", data-variant (default, secondary, outline, ghost, link) and
// data-size (xs, sm, default, icon). Every part added here is aria-hidden and absolutely positioned, the visible label stays the
// real text node (inside .fxb-in for the kinds that move it), copies follow the label when the app changes it, and only
// transform, opacity and clip-path animate (buttons-fx.css). Reduced motion or Effects off: colour change only.
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const SEL = ".btn, .toggle, .linklike, .graph-tools button, .pager button, .hero-dock button, #bell, #side-toggle, a.hero-art-link, a.xcard";
  const PATH = {
    arrow: "M4 12h15M13 6l6 6-6 6", fwd: "M5 6l6 6-6 6M12 6l6 6-6 6", down: "M6 9l6 6 6-6", left: "M15 6l-6 6 6 6",
    cal: "M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM4 10h16M8 3v4M16 3v4"
  };
  const WRAP = { roll: 1, arrow: 1, custom: 1 };           // kinds that move the label: it lives in .fxb-in
  const CLONES = { roll: 1, pixel: 1 };                    // kinds that show a copy of the label
  const doc = document, root = doc.documentElement;
  const isStr = (n) => n.nodeType === 1 && (n.hasAttribute("data-fxb") || n.hasAttribute("data-fxin"));

  function icon(d, w) {
    const s = doc.createElementNS(NS, "svg");
    for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": w || "2.4", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false", class: "fxb-i" })) s.setAttribute(k, v);
    const p = doc.createElementNS(NS, "path"); p.setAttribute("d", d); s.appendChild(p);
    return s;
  }
  function part(cls, tag) {
    const e = doc.createElement(tag || "span");
    e.className = "fxb-p " + cls; e.setAttribute("data-fxb", ""); e.setAttribute("aria-hidden", "true");
    return e;
  }
  function sources(el) {
    const w = el.querySelector(":scope > .fxb-in");
    return Array.from((w || el).childNodes).filter((n) => !isStr(n));
  }
  function labelOf(el) { return sources(el).map((n) => n.textContent).join("").replace(/\s+/g, " ").trim(); }
  function sigOf(el) { return sources(el).map((n) => (n.nodeType === 1 ? n.outerHTML : n.nodeValue)).join("|"); }
  // The copies must not add text to the button (textContent, innerText and text matchers see the label once): a node with text becomes
  // an empty span whose text is drawn by CSS (content: attr(data-t)); a node without text (an icon) is cloned.
  function cloneAll(nodes, into) {
    for (const n of nodes) {
      const t = (n.textContent || "").replace(/\s+/g, " ");
      if (t.trim()) { const s = doc.createElement("span"); s.className = "fxb-tx"; s.setAttribute("data-t", t.trim()); into.appendChild(s); continue; }
      if (n.nodeType !== 1) continue;
      const c = n.cloneNode(true);
      c.removeAttribute("id"); c.querySelectorAll("[id]").forEach((x) => x.removeAttribute("id"));
      into.appendChild(c);
    }
  }

  // ---- which kind is this element
  function kindOf(el) {
    if (el.matches("#bell, #side-toggle")) return "reveal";
    if (el.matches("a.hero-art-link, a.xcard")) return "lock";
    if (el.matches(".hero-dock button")) return el.classList.contains("hero-custom") ? "custom" : "sheen";
    if (el.matches(".toggle, .linklike")) return "";
    const btn = el.matches(".btn"), sec = el.matches(".btn.secondary");
    if (!btn && !el.matches(".pager button, .graph-tools button")) return "";
    const t = labelOf(el);
    if (btn && !sec && (el.id === "notice-apply" || /^(Next|Older)$/i.test(t))) return "ff";
    if (btn && /^(Find connection|Centre here)$/i.test(t)) return "lock";
    if (btn && (/^(Show|Read|See|Go to|Open|View|Move the window|Change window)\b/i.test(t) || (el.tagName === "A" && /^#\//.test(el.getAttribute("href") || "")))) return "arrow";
    if (sec || !btn) return "pixel";
    return "roll";
  }
  function taxonomy(el) {
    if (el.matches("a.hero-art-link, a.xcard")) return;
    el.setAttribute("data-slot", "button");
    let v = "default";
    if (el.matches(".linklike")) v = "link";
    else if (el.matches(".toggle, .hero-dock button, #side-toggle")) v = "ghost";
    else if (el.matches("#bell")) v = "outline";
    else if (el.matches(".btn.secondary, .pager button:not(.btn), .graph-tools button:not(.btn)")) v = "secondary";
    let z = "default";
    if (el.matches("#bell, #side-toggle")) z = "icon";
    else if (el.matches(".toggle")) z = "xs";
    else if (el.matches(".btn.small, .pager button, .graph-tools button, .hero-dock button")) z = "sm";
    el.setAttribute("data-variant", v); el.setAttribute("data-size", z);
  }

  // ---- build and tear down
  function undecorate(el) {
    const w = el.querySelector(":scope > .fxb-in");
    if (w) { while (w.firstChild) el.insertBefore(w.firstChild, w); w.remove(); }
    el.querySelectorAll("[data-fxb]").forEach((p) => p.remove());
    el.removeAttribute("data-fxk"); el._fxk = null; el._fxs = null;
  }
  function wrap(el) {
    const nodes = Array.from(el.childNodes).filter((n) => !isStr(n));
    const w = doc.createElement("span"); w.className = "fxb-in"; w.setAttribute("data-fxin", "");
    el.insertBefore(w, el.firstChild); w.append(...nodes);
  }
  function build(el, kind) {
    if (WRAP[kind]) wrap(el);
    const add = (p) => el.appendChild(p);
    if (kind === "roll") { const c = part("fxb-copy"); cloneAll(sources(el), c); add(c); }
    else if (kind === "arrow") { const a = part("fxb-arr"); a.appendChild(icon(PATH.arrow)); add(a); }
    else if (kind === "pixel") {
      const px = part("fxb-px"), pt = part("fxb-pt"), src = sources(el);       // fills under, white labels above (a fill never paints over a neighbour's text)
      for (let i = 0; i < 18; i++) {
        px.appendChild(Object.assign(doc.createElement("i"), { className: "fxb-c" }));
        const c = doc.createElement("i"); c.className = "fxb-ct"; const l = doc.createElement("span"); l.className = "fxb-cl"; cloneAll(src, l); c.appendChild(l); pt.appendChild(c);
      }
      add(px); add(pt);
    } else if (kind === "ff") {
      const f = part("fxb-ff"), bar = doc.createElement("span"), ch = doc.createElement("span");
      bar.className = "fxb-bar"; ch.className = "fxb-chev"; ch.appendChild(icon(PATH.fwd, "2.6")); f.append(bar, ch); add(f);
    } else if (kind === "lock") {
      if (el.namespaceURI === NS) {                                      // an SVG link: brackets around the icon, in its own coordinates
        const g = doc.createElementNS(NS, "g"); g.setAttribute("class", "fxb-p fxb-sp"); g.setAttribute("data-fxb", ""); g.setAttribute("aria-hidden", "true");
        for (const d of ["M-27 -17V-27H-17", "M27 -17V-27H17", "M-27 17V27H-17", "M27 17V27H17"]) { const p = doc.createElementNS(NS, "path"); p.setAttribute("d", d); g.appendChild(p); }
        (el.querySelector(":scope > g") || el).appendChild(g);
      } else {
        const card = el.classList.contains("xcard"), L = part("fxb-lock" + (card ? " is-card" : ""));
        for (let i = 0; i < 4; i++) L.appendChild(doc.createElement("i"));
        const t = part("fxb-thru" + (card ? " is-card" : "")); t.appendChild(icon(PATH.arrow));
        add(L); add(t);
      }
    } else if (kind === "sheen") { const s = part("fxb-sheen"); s.appendChild(doc.createElement("i")); add(s); }
    else if (kind === "custom") {
      const c = part("fxb-cal"), a = part("fxb-arr2"); c.appendChild(icon(PATH.cal, "2.2")); a.appendChild(icon(PATH.arrow)); add(c); add(a);
    } else if (kind === "reveal") { const r = part("fxb-rv"); r.appendChild(icon(el.id === "bell" ? PATH.down : PATH.left, "3")); add(r); }
  }
  function structureOk(el, kind) {
    if (!el.querySelector(":scope > [data-fxb], :scope > g > [data-fxb]")) return false;
    if (WRAP[kind]) {
      if (!el.querySelector(":scope > .fxb-in")) return false;
      for (const n of el.childNodes) if (!isStr(n) && (n.nodeType === 1 || (n.nodeType === 3 && n.nodeValue.trim()))) return false;
    }
    return true;
  }
  function decorate(el) {
    if (!el.isConnected) return;
    taxonomy(el);
    const kind = kindOf(el);
    if (!kind) { if (el._fxk) undecorate(el); return; }
    if (el._fxk === kind && structureOk(el, kind)) {
      if (CLONES[kind]) {                                               // the label changed ("Filter" to "Filters: 3"): the copies follow
        const sig = sigOf(el);
        if (sig !== el._fxs) { el._fxs = sig; el.querySelectorAll(":scope > [data-fxb]").forEach((p) => p.remove()); build(el, kind); }
      }
      return;
    }
    undecorate(el);
    el.setAttribute("data-fxk", kind); el._fxk = kind;
    build(el, kind); el._fxs = sigOf(el);
  }
  function scan(node) {
    if (node.nodeType !== 1 || isStr(node)) return;
    if (node.matches(SEL)) decorate(node);
    if (node.firstElementChild) node.querySelectorAll(SEL).forEach(decorate);
  }

  // ---- watch the page: new buttons, and label changes inside decorated ones
  const mo = new MutationObserver((recs) => {
    const dirty = new Set(), added = [];
    for (const r of recs) {
      if (r.type === "characterData") {
        const p = r.target.parentElement;
        if (!p || p.closest("[data-fxb]")) continue;
        const h = p.closest("[data-fxk]"); if (h) dirty.add(h);
      } else {
        const t = r.target;
        if (t.closest("[data-fxb]")) continue;
        const h = t.closest("[data-fxk]"); if (h) dirty.add(h);
        for (const n of r.addedNodes) if (n.nodeType === 1 && !isStr(n)) added.push(n);
      }
    }
    dirty.forEach(decorate);
    added.forEach(scan);
    mo.takeRecords();                                                    // what this function changed is not news
  });

  // ---- the glass sheen follows the pointer along the button (a transform, set as a custom property)
  doc.addEventListener("pointermove", (e) => {
    if (e.pointerType === "touch" || !e.target.closest) return;
    const b = e.target.closest('[data-fxk="sheen"]');
    if (!b) return;
    const r = b.getBoundingClientRect();
    b.style.setProperty("--sx", (e.clientX - r.left - r.width / 2).toFixed(1) + "px");
  }, { passive: true });
  doc.addEventListener("pointerleave", (e) => { if (e.target.closest && e.target.matches && e.target.matches('[data-fxk="sheen"]')) e.target.style.removeProperty("--sx"); }, true);

  // ---- the switch: Effects off means colour change only
  const fxApi = () => (typeof App !== "undefined" && App.fx) || null;
  function calm() { const f = fxApi(); root.classList.toggle("fxb-calm", !!(f && typeof f.on === "function" && !f.on())); }
  function start() {
    calm();
    const f = fxApi(); if (f && typeof f.onChange === "function") f.onChange(calm);
    scan(doc.body);
    mo.observe(doc.body, { childList: true, subtree: true, characterData: true });
    mo.takeRecords();
  }
  if (doc.body) start(); else doc.addEventListener("DOMContentLoaded", start);
  window.FxButtons = { decorate, scan, kindOf };
})();
