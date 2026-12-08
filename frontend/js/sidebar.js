// The sidebar (v14): an Apple-style floating dark rail. Wide screens (>= 900px) only; below that the page menu is the tab row and nothing here applies.
//   - Collapse: the "<" button folds the 248px rail to a 72px icon rail and back. Saved in localStorage "sidebar-collapsed" ("1" = collapsed).
//     The first lines of this file run in <head> and set class "sb-collapsed" on <html> before the first paint, so a collapsed rail never flashes open.
//     Everything else waits for DOMContentLoaded (App and the page files exist by then).
//   - Expanded: "Crime statistics" has a disclosure button (aria-expanded / aria-controls) that opens its sub-pages under it. It opens by itself the moment
//     the reader arrives on a Crime page, and stays as the reader leaves it.
//   - Collapsed: labels are visually hidden but still name the links. Hover or keyboard focus on an icon shows a tooltip to the right (role=tooltip, tied to the
//     link with aria-describedby only while it is shown; Esc hides it). The Crime icon opens a menu to the right instead of following its link.
//   - Keys (v18): Cmd+B / Ctrl+B toggles the rail (not inside a text field). Up/Down/Home/End walk the visible sidebar links; Right on "Crime statistics" opens its
//     group (expanded) or its rail menu (collapsed) and moves into it; Left folds the group or closes the menu and comes back. Tab is untouched: nothing traps focus.
//   - The collapsed Crime icon shows a tooltip on hover like every other icon; clicking it (Enter, Space, Right arrow) opens its rail menu, a second click or an outside click closes it.
//   - App.nav.sync(state) is called by core.js on every render: it sets the current sub-page, keeps the sub-page links on the current window, and tells CSS and the
//     sliding pill which row is current (class "sub-on" on the group = the pill sits behind the sub-page, not behind "Crime statistics").
(() => {
  const KEY = "sidebar-collapsed";
  const root = document.documentElement;
  try { if (localStorage.getItem(KEY) === "1") root.classList.add("sb-collapsed"); } catch (e) { /* private mode: expanded */ }

  // the ids and labels of the Crime tabs (the same list as crime.js TABS, which is read when available)
  const FALLBACK_TABS = [["coverage", "Coverage"], ["complaints", "Complaints & fraud"], ["breaches", "Breaches"], ["phishing", "Phishing & identity"],
    ["attacks", "Attacks & state activity"], ["crypto", "Crypto & sanctions"], ["matches", "Official records vs leak sites"], ["sources", "Sources"]];

  function init() {
    if (typeof App === "undefined") return;
    const { h, $ } = App;
    const wide = window.matchMedia("(min-width: 900px)");
    const side = $("#sidebar"), nav = $("#side-nav"), toggle = $("#side-toggle"), shell = $(".shell");
    const group = $("#nav-crime"), crimeLink = group && group.querySelector('a[data-page="crime"]'), disc = $("#crime-disc"), subUl = $("#crime-sub ul");
    if (!side || !nav || !toggle || !group || !crimeLink || !disc || !subUl) return;
    const tabs = () => ((App.pages.crime && App.pages.crime.TABS) || FALLBACK_TABS).map((t) => [t[0], t[1]]);
    const collapsed = () => wide.matches && root.classList.contains("sb-collapsed");
    const MOD = /Mac|iPhone|iPad/i.test(navigator.platform || navigator.userAgent || "") ? "Cmd" : "Ctrl";
    const motionOk = () => !(App.motion && App.motion.ok && !App.motion.ok());
    let open = false, lastPage = "", tab = null;

    // ---------- the sub-page list (built from the Crime tabs)
    const subHref = (id) => App.href("crime", id === "coverage" ? "" : id, {});
    for (const [id, text] of tabs()) {
      subUl.appendChild(h("li", {}, h("a", { class: "nsub", href: subHref(id), "data-tab": id, "aria-current": "false", text })));
    }

    // ---------- placing the pill: now, and on every frame while the rail or the list changes size
    const place = (animate) => { if (App.placeNav) App.placeNav(!!animate); };
    if (window.ResizeObserver) new ResizeObserver(() => place(false)).observe(nav);
    shell.addEventListener("transitionend", (e) => { if (e.target === shell && e.propertyName.startsWith("grid-template")) place(false); });

    // ---------- the rail's state
    function paintToggle() {
      const c = collapsed();
      toggle.setAttribute("aria-expanded", String(!c));
      toggle.setAttribute("aria-label", c ? "Expand the sidebar" : "Collapse the sidebar");
      toggle.setAttribute("aria-keyshortcuts", "Control+B Meta+B");
      // collapsed, "Crime statistics" opens a menu instead of a page: say so
      if (c) { crimeLink.setAttribute("aria-haspopup", "menu"); crimeLink.setAttribute("aria-controls", "crime-menu"); crimeLink.setAttribute("aria-expanded", String(menuOpen())); }
      else { crimeLink.removeAttribute("aria-haspopup"); crimeLink.removeAttribute("aria-controls"); crimeLink.removeAttribute("aria-expanded"); }
    }
    function setCollapsed(on) {
      root.classList.toggle("sb-collapsed", on);
      try { if (on) localStorage.setItem(KEY, "1"); else localStorage.removeItem(KEY); } catch (e) { /* private mode */ }
      closeMenu(false); hideTip();
      paintToggle(); paintSub();
      requestAnimationFrame(() => place(false));
      App.announce(on ? "Sidebar collapsed." : "Sidebar expanded.");
    }
    toggle.addEventListener("click", () => { setCollapsed(!root.classList.contains("sb-collapsed")); });
    // Cmd+B / Ctrl+B: anywhere except a text field
    document.addEventListener("keydown", (e) => {
      if (e.key.toLowerCase() !== "b" || !(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.repeat || e.defaultPrevented || !wide.matches) return;
      const t = e.target;
      if (t && t.closest && t.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"])')) return;
      e.preventDefault();
      setCollapsed(!root.classList.contains("sb-collapsed"));
    });
    wide.addEventListener("change", () => { closeMenu(false); hideTip(); paintToggle(); paintSub(); requestAnimationFrame(() => place(false)); });

    // ---------- disclosure
    function paintSub() {
      const shown = open && !collapsed() && wide.matches;
      group.classList.toggle("open", open);
      disc.setAttribute("aria-expanded", String(open));
      group.classList.toggle("sub-on", shown && !!tab);
    }
    disc.addEventListener("click", () => { open = !open; paintSub(); requestAnimationFrame(() => place(false)); });

    // ---------- tooltips (collapsed rail only)
    let tip = null, tipFor = null, tipTimer = 0;
    function tipEl() {
      if (!tip) { tip = h("div", { class: "side-tip", role: "tooltip", id: "side-tip" }); document.body.appendChild(tip); }
      return tip;
    }
    function hideTip() {
      clearTimeout(tipTimer);
      if (tipFor) { tipFor.removeAttribute("aria-describedby"); tipFor = null; }
      if (tip) tip.classList.remove("show");
    }
    const custom = new WeakMap();                  // element -> tooltip text set through App.nav.tip
    const labelOf = (el) => {
      if (custom.has(el)) return custom.get(el);
      if (el === toggle) return `${toggle.getAttribute("aria-label")} (${MOD}+B)`;
      const s = el.querySelector("span:not(.nav-badge)");
      return (s ? s.textContent : el.textContent).trim();
    };
    function showTip(el) {
      if (!collapsed() || menuOpen()) return;
      const t = tipEl(), r = el.getBoundingClientRect(), sr = side.getBoundingClientRect();
      if (tipFor && tipFor !== el) tipFor.removeAttribute("aria-describedby");
      t.textContent = labelOf(el);
      tipFor = el;
      el.setAttribute("aria-describedby", "side-tip");
      t.classList.add("show");
      t.style.setProperty("left", `${Math.round(sr.right + 8)}px`);
      t.style.setProperty("top", `${Math.round(r.top + r.height / 2 - t.offsetHeight / 2)}px`);
    }
    function attachTip(el) {
      el.addEventListener("pointerenter", () => {
        clearTimeout(tipTimer); tipTimer = setTimeout(() => showTip(el), 90); });
      el.addEventListener("pointerleave", () => { if (tipFor === el || tipTimer) hideTip(); });
      el.addEventListener("focus", () => { if (el.matches(":focus-visible")) showTip(el); });
      el.addEventListener("blur", () => { if (tipFor === el) hideTip(); });
    }
    // App.nav.tip(el, text): give any element a collapsed-rail tooltip with its own text (calling it again only changes the text)
    function tip_(el, text) {
      if (!el) return;
      if (!custom.has(el) && !tipTargets.includes(el)) attachTip(el);
      custom.set(el, String(text));
      if (tipFor === el && tip) tip.textContent = String(text);
    }
    const tipTargets = [toggle, ...nav.querySelectorAll(":scope > a[data-page], :scope > .nav-group > a[data-page]")];
    tipTargets.forEach(attachTip);
    const markLink = $(".mark", side);
    if (markLink) { custom.set(markLink, "Cybercrime Visualization"); attachTip(markLink); }
    document.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") return;
      hideTip();
      if (menuOpen()) closeMenu(menu.contains(document.activeElement));
    });
    window.addEventListener("scroll", hideTip, { passive: true });

    // ---------- the right-hand menu (collapsed Crime icon)
    let menu = null;
    const menuOpen = () => !!menu && !menu.classList.contains("hidden");
    function buildMenu() {
      menu = h("div", { class: "side-menu hidden", id: "crime-menu", role: "menu", "aria-label": "Crime statistics" });
      menu.addEventListener("keydown", (e) => {
        const items = [...menu.querySelectorAll('[role="menuitem"]')], i = items.indexOf(document.activeElement);
        if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
        else if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
        else if (e.key === "Home") { e.preventDefault(); items[0].focus(); }
        else if (e.key === "End") { e.preventDefault(); items[items.length - 1].focus(); }
        else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeMenu(true); }
        else if (e.key === "ArrowLeft") { e.preventDefault(); closeMenu(true); }
        else if (e.key === "Tab") closeMenu(true);          // focus goes back to the Crime icon first, then Tab moves on from there
      });
      menu.addEventListener("click", (e) => { if (e.target.closest("a")) closeMenu(true); });
      document.body.appendChild(menu);
    }
    function openMenu() {
      if (!menu) buildMenu();
      hideTip();
      menu.replaceChildren(h("div", { class: "side-menu-h", "aria-hidden": "true", text: "Crime statistics" }), ...tabs().map(([id, text]) => h("a", { href: subHref(id), role: "menuitem", tabindex: "-1", "data-tab": id,
        "aria-current": id === tab ? "page" : null, text })));
      menu.classList.remove("hidden");
      const r = crimeLink.getBoundingClientRect(), sr = side.getBoundingClientRect();
      menu.style.setProperty("left", `${Math.round(sr.right + 8)}px`);
      const top = Math.max(8, Math.min(r.top, innerHeight - menu.offsetHeight - 8));
      menu.style.setProperty("top", `${Math.round(top)}px`);
      crimeLink.setAttribute("aria-expanded", "true");
      focusMenuItem();
    }
    function focusMenuItem() { (menu.querySelector('[aria-current="page"]') || menu.querySelector('[role="menuitem"]')).focus(); }
    function closeMenu(refocus) {
      if (!menuOpen()) return;
      menu.classList.add("hidden");
      if (collapsed()) crimeLink.setAttribute("aria-expanded", "false");
      if (refocus) crimeLink.focus({ preventScroll: true });
    }
    crimeLink.addEventListener("click", (e) => {
      if (!collapsed() || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button) return;
      e.preventDefault();
      if (menuOpen()) closeMenu(true); else openMenu();
    });
    crimeLink.addEventListener("keydown", (e) => { if (e.key === " " && collapsed() && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); crimeLink.click(); } });

    // ---------- arrow keys over the sidebar's links
    const links = () => [...nav.querySelectorAll("a[data-page], a.nsub")].filter((a) => !a.classList.contains("nsub") || (open && !collapsed()));
    nav.addEventListener("keydown", (e) => {
      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
      const t = e.target, onDisc = t === disc;
      if (!onDisc && !(t.matches && t.matches("a[data-page], a.nsub"))) return;
      const list = links(), cur = onDisc ? list.indexOf(crimeLink) : list.indexOf(t);
      const go = (i) => { e.preventDefault(); if (list[i]) list[i].focus(); };
      const onCrime = t === crimeLink || onDisc, onSub = t.classList.contains("nsub");
      if (e.key === "ArrowDown") go(Math.min(list.length - 1, cur + 1));
      else if (e.key === "ArrowUp") go(Math.max(0, cur - 1));
      else if (e.key === "Home") go(0);
      else if (e.key === "End") go(list.length - 1);
      else if (e.key === "ArrowRight" && onCrime) {
        e.preventDefault();
        if (collapsed()) { if (menuOpen()) focusMenuItem(); else openMenu(); }
        else { if (!open) { open = true; paintSub(); requestAnimationFrame(() => place(false)); } const first = subUl.querySelector("a.nsub"); if (first) first.focus(); }
      } else if (e.key === "ArrowLeft" && !collapsed() && (onSub || (onCrime && open))) {
        e.preventDefault();
        open = false; paintSub(); requestAnimationFrame(() => place(false));
        crimeLink.focus();
      }
    });
    document.addEventListener("pointerdown", (e) => { if (menuOpen() && !menu.contains(e.target) && !crimeLink.contains(e.target)) closeMenu(false); });

    // ---------- App.nav: the render loop's hook
    function sync(state) {
      const onCrime = state.page === "crime";
      tab = onCrime ? (tabs().some((t) => t[0] === state.rest) ? state.rest : "coverage") : null;
      if (onCrime && lastPage !== "crime") open = true;       // arriving on a Crime page opens its list
      lastPage = state.page;
      for (const a of subUl.querySelectorAll("a.nsub")) {
        a.setAttribute("aria-current", a.dataset.tab === tab ? "true" : "false");
        a.setAttribute("href", subHref(a.dataset.tab));
      }
      if (menu) for (const a of menu.querySelectorAll("a")) a.setAttribute("href", subHref(a.dataset.tab));
      paintSub();
    }
    App.nav = { sync, tip: tip_, get collapsed() { return collapsed(); }, setCollapsed };
    paintToggle();
    paintSub();
    if (App.state && App.state.page) sync(App.state);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
