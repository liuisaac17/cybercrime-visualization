// Context bar (App.ctx): once the time-window section has scrolled out of sight, a slim bar keeps the page title, the section
// being read, the current window and a "Change window" button in view. How far down the page you are is a rose liquid
// filling the capsule from the left (v17 "pour": #ctx-fill; its wave crest is driven by js/fx-pour.js). Fixed to the top of
// the main column, so showing it moves nothing; not shown on short pages.
// While it is up, scroll-padding keeps focused or jumped-to elements from hiding under it (WCAG 2.4.11).
App.ctx = (() => {
  const { $, fmt } = App;
  const BAR = 62;                       // a floating capsule: 44px bar + 10px above it + 8px of air: the padding that keeps focused elements clear of it
  let io = null, shown = false, above = false, raf = 0, list = [], dirty = true;

  const bar = () => $("#ctxbar");
  const tall = () => document.documentElement.scrollHeight >= innerHeight * 1.5;

  function sections() {
    if (!dirty) return list;
    const main = $("#main");
    const els = main ? [...main.querySelectorAll("section.panel, :scope > section, :scope > h2")] : [];
    list = els.filter((el, i) => els.indexOf(el) === i && el.getClientRects().length)
      .map((el) => ({ el, title: (el.matches("h2") ? el : el.querySelector("h2"))?.textContent.trim() || "" }));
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

  function paintProgress() {
    raf = 0;
    if (!shown) return;
    const ss = sections(), top = BAR + 8;
    let k = 0;
    ss.forEach((s, i) => { if (s.el.getBoundingClientRect().top <= top) k = i + 1; });
    const last = ss[ss.length - 1];
    const lastIn = last && last.el.getBoundingClientRect().top < innerHeight && last.el.getBoundingClientRect().bottom > 0;
    $("#ctx-sec").textContent = k ? ss[k - 1].title : "";
    const frac = !ss.length ? 0 : lastIn ? 1 : k / ss.length;
    const fill = $("#ctx-fill");
    fill.style.width = `${Math.round(frac * 100)}%`;
    fill.classList.toggle("is-empty", frac === 0);      // no crest line at the left edge before anything is read
    fill.classList.toggle("is-full", frac === 1);
  }
  const queue = () => { if (!raf) raf = requestAnimationFrame(paintProgress); };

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
    if (on) { paintStatic(); queue(); }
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
    addEventListener("resize", () => { dirty = true; if (above) setShown(true); else setShown(false); if (shown) queue(); });
    $("#main")?.addEventListener("click", () => { dirty = true; });                 // a panel opened or closed
    $("#ctx-change")?.addEventListener("click", () => {
      win.scrollIntoView({ behavior: App.motion.behavior(), block: "start" });
      $("#d-start")?.focus({ preventScroll: true });
    });
  }

  /** Called after every render: the page's sections changed, so measure again. */
  function refresh() {
    wire();
    dirty = true;
    paintStatic();
    if (above) { setShown(true); if (!tall()) setShown(false); }
    if (shown) queue();
  }

  return { refresh, get shown() { return shown; } };
})();
