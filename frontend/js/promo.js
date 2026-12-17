// The "What's new" strip above the content, built from /api/whatsnew (what changed in the data, plus the app's changelog).
// It shows the highest-priority item the reader hasn't dismissed, with "1 of N" and previous/next buttons when there are
// several. Nothing rotates by itself (WCAG 2.2.2): the item changes only when the data changes or the reader steps through.
//   - last visit: localStorage "whatsnew-visit" = {last: ISO}. Read at boot and sent as ?since=; rewritten when the page is
//     hidden or closed, so a visit only counts once it is over.
//   - dismissals: localStorage "whatsnew-dismissed" = [ids], newest first, at most 50. An id changes when the fact changes,
//     so new news shows again. The old single-promo key ("promo-dismissed" = bubbles-2026-12) still counts.
//   - fetched at boot (once the server answers) and again when the reader applies newer data (App.onData). Never polled.
//   - a refetch that changes the shown item morphs it (old text up and out, new one in from below) and is announced once.
//   - the × asks first: it opens a modal <dialog class="promo-confirm"> (Cancel is focused; Acknowledge hides the item; Cancel,
//     Esc or a click outside leave it and return focus to the ×).
//   - on News & clusters (list and stories) the strip can never be closed: the × is hidden, dismissals are ignored and every
//     item shows, including ones hidden elsewhere. It is re-decided on every render, so moving between pages flips it.
//   - "seen" (shared with the header bell): App.Promo.onSeen(fn) calls fn(id) and the document gets a CustomEvent "promo:seen"
//     ({detail: {id}}) when an item counts as read: it was dismissed (Acknowledge), its call-to-action was clicked, or it has been
//     the shown item for 2 seconds with the strip at least half in view and the page visible. Paging to another item restarts the timer.
// All text from the API goes in as text, never as markup.
App.Promo = (() => {
  const { h } = App;
  const VISIT = "whatsnew-visit", DISMISSED = "whatsnew-dismissed", OLD_KEY = "promo-dismissed", OLD_ID = "bubbles-2026-12";
  const MAX_DISMISSED = 50;

  const read = (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } };
  const write = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* private mode: it lasts until reload */ } };

  // ---------- last visit
  const since = (() => {
    try { const v = JSON.parse(read(VISIT) || "null"); return v && typeof v.last === "string" && !isNaN(Date.parse(v.last)) ? v.last : null; } catch (e) { return null; }
  })();
  const saveVisit = () => write(VISIT, JSON.stringify({ last: new Date().toISOString() }));
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") saveVisit(); });
  window.addEventListener("pagehide", saveVisit);

  // ---------- dismissals
  let dismissedMem = null;                        // also kept in memory: private mode can't store, the item must still go
  function dismissedList() {
    if (dismissedMem) return dismissedMem;
    let list = [];
    try { const v = JSON.parse(read(DISMISSED) || "[]"); if (Array.isArray(v)) list = v.filter((x) => typeof x === "string"); } catch (e) { /* start over */ }
    if (read(OLD_KEY) === OLD_ID && !list.includes(`feature:${OLD_ID}`)) list.push(`feature:${OLD_ID}`);
    return (dismissedMem = list);
  }
  function dismiss(id) {
    dismissedMem = [id, ...dismissedList().filter((x) => x !== id)].slice(0, MAX_DISMISSED);
    write(DISMISSED, JSON.stringify(dismissedMem));
  }

  // ---------- seen (the bell reads this)
  const SEEN_MS = 2000;
  const seenFns = [];
  let inView = false, seenTimer = 0;
  function emitSeen(id) {
    if (!id) return;
    for (const fn of seenFns) { try { fn(id); } catch (e) { /* a listener must not break the strip */ } }
    document.dispatchEvent(new CustomEvent("promo:seen", { detail: { id } }));
  }
  function evalSeen() {
    clearTimeout(seenTimer); seenTimer = 0;
    const el = document.getElementById("promo");
    const id = curId;
    if (!id || !inView || document.visibilityState !== "visible" || !el || el.classList.contains("hidden")) return;
    seenTimer = setTimeout(() => { seenTimer = 0; if (id === curId && inView && document.visibilityState === "visible") emitSeen(id); }, SEEN_MS);
  }
  document.addEventListener("visibilitychange", evalSeen);

  // ---------- state
  let all = [];                  // the API's items, in its order
  let curId = null;              // the id on show
  let loaded = false, loading = false, lastTry = 0;
  let version = null;
  let els = null;                // {main, text, cta, pager, count, prev, next, x}
  let seq = 0;                   // a newer render cancels an older morph

  let paintedKey = "";
  const onNews = () => App.state && App.state.page === "news";
  // v21: the strip shows on Overview and News only (the bell keeps every item on every page)
  const showHere = () => !!App.state && (App.state.page === "overview" || App.state.page === "news");
  const visible = () => { if (onNews()) return all.slice(); const d = new Set(dismissedList()); return all.filter((i) => !d.has(i.id)); };
  const current = () => { const v = visible(); return v.find((i) => i.id === curId) || v[0] || null; };

  // The reader is already on the page the item points to (same page and sub-page, and the route's own params, if any).
  function onTarget(item, st) {
    const r = item.route;
    if (!st || st.page !== r.page || (st.rest || "") !== (r.rest || "")) return false;
    return Object.entries(r.params || {}).every(([k, v]) => (st.params || {})[k] === v);
  }
  const hrefOf = (item) => App.href(item.route.page, item.route.rest, item.route.params);

  // ---------- markup
  function build(el) {
    els = {};
    els.text = h("p", {});
    els.cta = h("a", { class: "promo-cta", onclick: () => emitSeen(curId) });
    els.main = h("div", { class: "promo-main" }, els.text, els.cta);
    els.prev = h("button", { class: "btn secondary small promo-pg", type: "button", "aria-label": "Previous news item", text: "Previous", onclick: () => step(-1) });
    els.count = h("span", { class: "promo-count", "aria-live": "off" });
    els.next = h("button", { class: "btn secondary small promo-pg", type: "button", "aria-label": "Next news item", text: "Next", onclick: () => step(1) });
    els.pager = h("div", { class: "promo-pager" }, els.prev, els.count, els.next);
    els.x = h("button", { class: "promo-x", type: "button", "aria-label": "Dismiss this item", text: "×", onclick: askToHide });
    el.replaceChildren(els.main, els.pager, els.x);
    if ("IntersectionObserver" in window) {
      new IntersectionObserver((es) => { const e = es[es.length - 1]; inView = !!e && e.isIntersecting && e.intersectionRatio >= 0.5; evalSeen(); }, { threshold: [0, 0.5, 1] }).observe(el);
    }
  }

  function fill(item, n, pos) {
    els.text.replaceChildren(h("b", { text: item.lead }), ` ${item.text}`);
    els.cta.textContent = item.cta;
    els.cta.setAttribute("href", hrefOf(item));
    els.pager.hidden = n < 2;
    els.count.textContent = `${pos + 1} of ${n}`;
  }

  // Shows what update() decided: the strip is hidden when nothing is left or the reader is on the item's page.
  function paint({ morph = false, announce = false } = {}) {
    const el = document.getElementById("promo");
    if (!el) return;
    const v = visible(), item = current();
    if (!item) { el.classList.add("hidden"); return; }
    if (!els) build(el);
    curId = item.id;
    els.x.hidden = onNews();
    paintedKey = `${onNews()}|${v.map((i) => i.id).join(",")}`;
    const pos = v.findIndex((i) => i.id === item.id);
    el.classList.toggle("hidden", !showHere() || onTarget(item, App.state));
    const shown = els.cta.getAttribute("data-id");
    els.cta.setAttribute("data-id", item.id);
    const run = ++seq;
    els.main.getAnimations().forEach((a) => a.cancel());         // a morph still running is replaced, never stacked
    if (morph && shown && shown !== item.id && !el.classList.contains("hidden") && App.motion.ok()) {
      const t = App.motion.tokens;
      const out = els.main.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(-6px)" }],
        { duration: t.dur1, easing: t.easeOut, fill: "forwards" });
      out.onfinish = () => {
        if (run !== seq) return;
        out.cancel();
        fill(item, v.length, pos);
        els.main.animate([{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }],
          { duration: t.dur2, easing: t.easeOut });
      };
    } else {
      fill(item, v.length, pos);
    }
    if (announce && shown && shown !== item.id) App.announce(`What's new: ${item.lead} ${item.text}`);
    evalSeen();
  }

  function step(d) {
    const v = visible();
    if (v.length < 2) return;
    const i = v.findIndex((x) => x.id === curId);
    curId = v[(i + d + v.length) % v.length].id;
    paint();
  }

  // ---------- the confirmation
  let dlg = null;
  function buildDialog() {
    const cancel = h("button", { class: "btn secondary", type: "button", text: "Cancel", onclick: () => dlg.close() });
    const ok = h("button", { class: "btn", type: "button", text: "Acknowledge", onclick: () => { dlg.dataset.ok = "1"; dlg.close(); dismissCurrent(); } });
    dlg = h("dialog", { class: "promo-confirm", "aria-labelledby": "promo-confirm-title", "aria-describedby": "promo-confirm-text" },
      h("h2", { id: "promo-confirm-title", text: "Hide this item?" }),
      h("p", { id: "promo-confirm-text", text: "It won't appear on other pages again. You can still see every item on the News & clusters page." }),
      h("div", { class: "promo-confirm-actions" }, cancel, ok));
    dlg.cancelBtn = cancel;
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });          // the backdrop is part of the dialog box
    dlg.addEventListener("close", () => {
      const yes = dlg.dataset.ok === "1"; delete dlg.dataset.ok;
      if (!yes) els?.x.focus({ preventScroll: true });              // Esc fires close too, so it behaves like Cancel
    });
    document.body.appendChild(dlg);
  }
  function askToHide() {
    if (!els || onNews() || !current()) return;
    if (!dlg) buildDialog();
    dlg.showModal();
    dlg.cancelBtn.focus();
  }

  function dismissCurrent() {
    const before = visible(), i = before.findIndex((x) => x.id === curId);
    if (i < 0) return;
    emitSeen(curId);
    dismiss(curId);
    const left = visible();
    curId = left.length ? left[Math.min(i, left.length - 1)].id : null;
    paint();
    if (left.length) els.cta.focus({ preventScroll: true });
    else document.getElementById("main")?.focus({ preventScroll: true });     // the button is gone: keep keyboard focus on the page
  }

  // ---------- data
  async function refresh({ live = false } = {}) {
    if (loading) return;
    loading = true; lastTry = Date.now();
    try {
      const q = since ? `?since=${encodeURIComponent(since)}` : "";
      const r = await fetch(`/api/whatsnew${q}`, { cache: "no-store" });
      if (!r.ok) return;
      const d = await r.json();
      if (!d || !Array.isArray(d.items)) return;
      const before = visible().map((i) => i.id).join("|");
      const hadItem = !!current();
      all = d.items.filter((i) => i && typeof i.id === "string" && i.route && typeof i.route.page === "string");
      version = d.data_version || null;
      const same = before === visible().map((i) => i.id).join("|");
      if (!same) curId = visible()[0]?.id ?? null;     // the list changed: the highest-priority item leads again
      loaded = true;
      paint({ morph: live && hadItem, announce: live });
      document.dispatchEvent(new CustomEvent("promo:items"));          // the bell re-reads the list at once
    } catch (e) { /* the strip is optional: without an answer it stays as it was */ }
    finally { loading = false; }
  }

  function update(state) {
    const el = document.getElementById("promo");
    if (!el) return;
    if (!loaded) { if (!loading && Date.now() - lastTry > 5000) refresh(); return; }   // the first answer (or a retry after a failure)
    const item = current();
    if (!item) { el.classList.add("hidden"); return; }
    const key = `${onNews()}|${visible().map((i) => i.id).join(",")}`;
    if (!els || key !== paintedKey) { paint(); return; }          // another page changed which items count (News shows them all)
    el.classList.toggle("hidden", !showHere() || onTarget(item, state));
    if (els) els.cta.setAttribute("href", hrefOf(item));         // keeps the current window
  }

  App.onRender(update);
  App.onData(() => refresh({ live: true }));
  return { refresh, update, onSeen: (fn) => { if (typeof fn === "function") seenFns.push(fn); }, get items() { return all; }, get loaded() { return loaded; }, get version() { return version; } };
})();
