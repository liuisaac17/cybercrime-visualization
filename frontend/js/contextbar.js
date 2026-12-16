// Context bar (App.ctx): once the time-window section has scrolled out of sight, a slim bar keeps the page title, the section
// being read, the current window, an "On this page" menu and a "Change window" button in view. How far down the page you are is a
// rose liquid band along the bottom edge of the bar (v17 "pour": #ctx-fill, at most 4px tall; its wave crest is driven by
// js/fx-pour.js), so it never runs behind the text. The bar itself is opaque (css/shell.css).
// Fixed to the top of the main column, so showing it moves nothing; not shown on short pages.
// While it is up, scroll-padding keeps focused or jumped-to elements from hiding under it (WCAG 2.4.11).
//
// The section name: an IntersectionObserver watches every panel through a thin band at the bar's bottom edge (the same line that
// scroll-padding keeps jumped-to headings on, so a panel you jumped to is the one named). The panel whose rect crosses the band
// is the current section; between two panels the name stays; above the first and past the last panel it clears.
// "On this page" (pages with 4 or more titled panels): a menu of the panel titles. Enter, Space or Down opens it, the arrows, Home
// and End move, Enter or Space picks (scrolls to the panel and focuses its heading), Escape closes and returns to the button.
App.ctx = (() => {
  const { $, h, fmt } = App;
  const BAR = 62;                       // a floating capsule: 44px bar + 10px above it + 8px of air: the padding that keeps focused elements clear of it
  const BAND_UP = 6, BAND_DOWN = 4;     // the detection band: from BAR-6 to BAR+4 px from the top of the window
  const MIN_MENU = 4;                   // "On this page" appears from this many titled panels
  let io = null, secIo = null, shown = false, above = false, raf = 0, list = [], dirty = true, active = -1;
  let menuBtn = null, menu = null, menuOpen = false;

  const bar = () => $("#ctxbar");
  const tall = () => document.documentElement.scrollHeight >= innerHeight * 1.5;

  function sections() {
    if (!dirty) return list;
    const main = $("#main");
    const els = main ? [...main.querySelectorAll("section.panel, :scope > section, :scope > h2")] : [];
    list = els.filter((el, i) => els.indexOf(el) === i && el.getClientRects().length)
      .map((el) => { const head = el.matches("h2") ? el : el.querySelector("h2"); return { el, head, title: head?.textContent.trim() || "" }; });
    dirty = false;
    return list;
  }

  function paintStatic() {
    const b = bar();
    if (!b) return;
    $("#ctx-page").textContent = App.PAGE_TITLE[App.state.page] || "Overview";
    const s = App.state.start, e = App.state.end;
    $("#ctx-win").textContent = s && e ? `${fmt.date(s)} – ${fmt.date(e)}, ${fmt.plural(fmt.days(s, e), "day")}` : "";
  }

  // the section at the bar's bottom edge (an index into sections(), or -1 for none)
  function locate(ss) {
    const lo = BAR - BAND_UP, hi = BAR + BAND_DOWN;
    let k = -1;
    ss.forEach((s, i) => { const r = s.el.getBoundingClientRect(); if (r.top <= hi && r.bottom > lo) k = i; });
    if (k >= 0) return k;
    if (!ss.length) return -1;
    if (ss[ss.length - 1].el.getBoundingClientRect().bottom <= lo) return -1;      // past the last panel
    if (ss[0].el.getBoundingClientRect().top > hi) return -1;                      // above the first
    return active < ss.length ? active : -1;                                       // in the gap between two panels: stays
  }

  function paintProgress() {
    raf = 0;
    if (!shown) return;
    const ss = sections(), top = BAR + 8;
    let k = 0;
    ss.forEach((s, i) => { if (s.el.getBoundingClientRect().top <= top) k = i + 1; });
    const last = ss[ss.length - 1];
    const lastIn = last && last.el.getBoundingClientRect().top < innerHeight && last.el.getBoundingClientRect().bottom > 0;
    active = locate(ss);
    $("#ctx-sec").textContent = active >= 0 ? ss[active].title : "";
    if (menu) [...menu.children].forEach((b, i) => b.setAttribute("aria-current", ss.filter((s) => s.title)[i] === ss[active] ? "true" : "false"));
    const frac = !ss.length ? 0 : lastIn ? 1 : k / ss.length;
    const fill = $("#ctx-fill");
    fill.style.width = `${Math.round(frac * 100)}%`;
    fill.classList.toggle("is-empty", frac === 0);      // no crest line at the left edge before anything is read
    fill.classList.toggle("is-full", frac === 1);
  }
  const queue = () => { if (!raf) raf = requestAnimationFrame(paintProgress); };

  // ---------- the section observer: the band at the bar's bottom edge
  function observeSections() {
    if (secIo) { secIo.disconnect(); secIo = null; }
    if (!("IntersectionObserver" in window)) return;
    const up = Math.max(0, BAR - BAND_UP), down = Math.max(0, innerHeight - (BAR + BAND_DOWN));
    secIo = new IntersectionObserver(() => { if (shown) queue(); }, { rootMargin: `-${up}px 0px -${down}px 0px` });
    for (const s of sections()) secIo.observe(s.el);
  }

  // ---------- "On this page"
  function closeMenu(focusBtn) {
    if (!menuOpen) return;
    menuOpen = false;
    menu.hidden = true;
    menuBtn.setAttribute("aria-expanded", "false");
    if (focusBtn) menuBtn.focus({ preventScroll: true });
  }
  const items = () => (menu ? [...menu.querySelectorAll('[role="menuitem"]')] : []);
  function openMenu() {
    if (menuOpen || !menu) return;
    menuOpen = true;
    menu.hidden = false;
    menuBtn.setAttribute("aria-expanded", "true");
    const its = items();
    (its.find((b) => b.getAttribute("aria-current") === "true") || its[0])?.focus({ preventScroll: true });
  }
  function pick(s) {
    closeMenu(false);
    s.el.scrollIntoView({ behavior: App.motion.behavior(), block: "start" });
    if (s.head) {
      if (!s.head.hasAttribute("tabindex")) s.head.setAttribute("tabindex", "-1");
      s.head.focus({ preventScroll: true });
    }
  }
  function buildMenu() {
    const wrap = $("#ctx-menu");
    if (!wrap || menuBtn) return;
    menuBtn = h("button", { class: "btn secondary small ctx-menu-btn", type: "button", id: "ctx-menu-btn", text: "On this page",
      "aria-haspopup": "menu", "aria-expanded": "false", "aria-controls": "ctx-menu-list" });
    menu = h("div", { class: "ctx-menu-list", id: "ctx-menu-list", role: "menu", "aria-label": "On this page", hidden: true });
    wrap.append(menuBtn, menu);
    menuBtn.addEventListener("click", () => { if (menuOpen) closeMenu(false); else openMenu(); });
    menuBtn.addEventListener("keydown", (e) => { if (e.key === "ArrowDown" && !menuOpen) { e.preventDefault(); openMenu(); } else if (e.key === "Escape" && menuOpen) { e.preventDefault(); closeMenu(true); } });
    menu.addEventListener("keydown", (e) => {
      const its = items(), i = its.indexOf(document.activeElement);
      const go = (n) => { e.preventDefault(); its[(n + its.length) % its.length]?.focus({ preventScroll: true }); };
      if (e.key === "ArrowDown") go(i + 1);
      else if (e.key === "ArrowUp") go(i - 1);
      else if (e.key === "Home") go(0);
      else if (e.key === "End") go(its.length - 1);
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
      else if (e.key === "Tab") closeMenu(false);
    });
    document.addEventListener("pointerdown", (e) => { if (menuOpen && !wrap.contains(e.target)) closeMenu(false); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && menuOpen && !wrap.contains(document.activeElement)) closeMenu(false); });
  }
  function paintMenu() {
    const wrap = $("#ctx-menu");
    if (!wrap) return;
    const titled = sections().filter((s) => s.title);
    const on = titled.length >= MIN_MENU;
    wrap.hidden = !on;
    bar()?.classList.toggle("has-menu", on);
    if (!on) { closeMenu(false); menu?.replaceChildren(); return; }
    buildMenu();
    menu.replaceChildren(...titled.map((s) => h("button", { class: "ctx-menu-item", type: "button", role: "menuitem", tabindex: "-1", text: s.title, onclick: () => pick(s) })));
  }

  function setShown(on) {
    on = on && tall();
    if (on === shown) return;
    shown = on;
    const b = bar();
    if (!b) return;
    b.classList.toggle("show", on);
    const root = document.documentElement;
    root.style.scrollPaddingTop = on ? `${BAR}px` : "";
    root.style.setProperty("--stick", on ? `${BAR + 8}px` : "8px");
    if (!on) closeMenu(false);
    if (on) { paintStatic(); paintMenu(); observeSections(); if (raf) { cancelAnimationFrame(raf); raf = 0; } paintProgress(); }
  }

  function wire() {
    const win = $("section.window");
    if (!win || io) return;
    io = new IntersectionObserver((entries) => {
      const en = entries[entries.length - 1];
      above = !en.isIntersecting && en.boundingClientRect.bottom < 0;
      setShown(above);
    });
    io.observe(win);
    // the observer only reports changes of intersection: a jump from above the window section to below it (it starts below the
    // fold under the Overview hero) changes nothing it can see, so each scroll also checks where the section is (one rect read a frame)
    let sraf = 0;
    const check = () => { sraf = 0; above = win.getBoundingClientRect().bottom < 0; setShown(above); if (shown) queue(); };
    addEventListener("scroll", () => { if (!sraf) sraf = requestAnimationFrame(check); }, { passive: true });
    addEventListener("resize", () => { dirty = true; if (above) setShown(true); else setShown(false); if (shown) { observeSections(); paintMenu(); queue(); } });
    $("#main")?.addEventListener("click", () => { dirty = true; });                 // a panel opened or closed
    $("#ctx-change")?.addEventListener("click", () => {
      if (App.windowCard) App.windowCard.expand();                 // a phone's collapsed card has its date fields hidden
      win.scrollIntoView({ behavior: App.motion.behavior(), block: "start" });
      $("#d-start")?.focus({ preventScroll: true });
    });
  }

  /** Called after every render: the page's sections changed, so measure again. */
  function refresh() {
    wire();
    dirty = true;
    active = -1;
    closeMenu(false);
    paintStatic();
    if (above) { setShown(true); if (!tall()) setShown(false); }
    if (shown) { paintMenu(); observeSections(); queue(); }
  }

  return { refresh, get shown() { return shown; } };
})();
