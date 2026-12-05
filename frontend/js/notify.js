// Notifications (v14): the bell in the header, its red unread badge and its panel. Nothing is fetched here; three things feed it:
//   1. new data   core.js sets it (setData) when /api/meta reports data newer than the page shows (the same trigger as the #notice bar), and
//                 clears it when the reader applies the new data. Its action is the same "show the new data".
//   2. what's new App.Promo.items (the "What's new" strip's own /api/whatsnew answer). Re-read when the panel opens, on each render, after new
//                 data is applied and every few seconds (a cheap in-memory comparison, no request), so a late answer still shows up.
//   3. watchlist  core.js sets it (setWatch) from the call it already makes for the Watchlist menu badge: terms with new matches.
// The freshness sentence in the panel header is the #fresh-text line of the sidebar (watched, not fetched again).
// Read state: localStorage "notify-read" = the ids seen, newest first, at most 200. Opening an item marks it read; "Mark all as read" marks every
// item. The badge counts the unread ones ("9+" above nine; no badge at 0) and the bell's name says the same ("Notifications, 3 unread").
// "New since you last looked": on a first visit (no "notify-read" key at all) what each source delivers first is marked read silently, per source
// (a baseline, so a slow source still gets its own), and the key is written at once so a reload is not a first visit. Later arrivals are unread.
// An item the "What's new" strip counts as seen (promo:seen: dismissed, its link clicked, or on screen for 2 s) is read here too; not the reverse.
// When the count goes up the live region says "1 new notification" once. The panel is not modal: Esc closes it and returns focus to the bell, a click
// outside (or Tab out of it) closes it, Tab order is the page's.
App.Notify = (() => {
  const { h, fmt, $ } = App;
  const READ = "notify-read", CAP = 200;
  let data = null, watch = [], freshText = "", dataSet = false, watchSet = false;
  let seen = (() => { try { const v = JSON.parse(localStorage.getItem(READ) || "[]"); return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, CAP) : []; } catch (e) { return []; } })();
  const firstVisit = (() => { try { return localStorage.getItem(READ) === null; } catch (e) { return false; } })();
  const based = { data: !firstVisit, whatsnew: !firstVisit, watch: !firstVisit };
  let lastKey = "", lastCount = null, armed = false, opened = false;

  const bell = () => $("#bell"), panel = () => $("#notify-panel"), badge = () => $("#bell-badge");
  const isRead = (id) => seen.includes(id);
  function markRead(ids) {
    const add = ids.filter((id) => !seen.includes(id));
    if (!add.length) { if (firstVisit) { try { if (localStorage.getItem(READ) === null) localStorage.setItem(READ, JSON.stringify(seen)); } catch (e) { /* private mode */ } } return; }
    seen = [...add, ...seen].slice(0, CAP);
    try { localStorage.setItem(READ, JSON.stringify(seen)); } catch (e) { /* private mode: they stay read until reload */ }
  }
  // the first batch of a source on a first visit counts as read; a source with nothing to say still takes its baseline
  function baseline(kind, ids, delivered) {
    if (based[kind] || !delivered) return;
    based[kind] = true;
    markRead(ids);
  }
  const clock = (d) => d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });

  // ---------- the items, in the order of the panel: new data, what's new, watchlist
  function items() {
    const out = [];
    if (data) {
      const more = data.more > 0 ? `${fmt.plural(data.more, "new claim")} since ${clock(data.since)}` : `The database was updated since ${clock(data.since)}`;
      out.push({ id: data.id, kind: "data", title: "New data available", detail: more, date: "", action: data.apply, label: "Show the new data" });
    }
    const promo = (App.Promo && App.Promo.items) || [];
    for (const it of promo) {
      out.push({ id: `whatsnew:${it.id}`, kind: "whatsnew", title: it.lead ? String(it.lead).replace(/[:!]$/, "") : "What's new", detail: it.text || "",
        date: it.date ? fmt.date(it.date) : "", href: App.href(it.route.page, it.route.rest, it.route.params) });
    }
    for (const w of watch) {
      out.push({ id: `watch:${w.term}:${w.claims}:${w.news}`, kind: "watch", title: `${w.term}: ${fmt.plural(w.more, "new match", "new matches")}`,
        detail: `${fmt.plural(w.claims, "claim")} and ${fmt.plural(w.news, "news document")} in all`, date: "", href: "#/watchlist" });
    }
    baseline("data", out.filter((i) => i.kind === "data").map((i) => i.id), dataSet);
    baseline("whatsnew", out.filter((i) => i.kind === "whatsnew").map((i) => i.id), !!(App.Promo && App.Promo.loaded));
    baseline("watch", out.filter((i) => i.kind === "watch").map((i) => i.id), watchSet);
    return out;
  }
  const unread = (list) => list.filter((i) => !isRead(i.id)).length;

  // ---------- the bell
  function paintBell(list) {
    const n = unread(list), b = badge(), btn = bell();
    if (!btn || !b) return;
    b.classList.toggle("hidden", n === 0);
    b.textContent = n > 9 ? "9+" : String(n);
    btn.setAttribute("aria-label", n ? `Notifications, ${n} unread` : "Notifications");
    if (lastCount !== null && n > lastCount && armed) App.announce(n - lastCount === 1 ? "1 new notification" : `${n - lastCount} new notifications`);
    lastCount = n;
  }

  // ---------- the panel
  function row(it) {
    const unreadNow = !isRead(it.id);
    const kids = [h("span", { class: `np-dot${unreadNow ? "" : " read"}`, "aria-hidden": "true" }),
      h("span", { class: "np-body" },
        h("span", { class: "np-title" }, unreadNow ? h("span", { class: "sr-only", text: "Unread. " }) : null, it.title),
        h("span", { class: "np-detail", text: it.detail })),
      it.date ? h("span", { class: "np-date", text: it.date }) : null];
    const done = () => { markRead([it.id]); paintAll(); };
    if (it.action) {
      return h("button", { class: "np-item", type: "button", "aria-label": `${it.title}. ${it.detail}. ${it.label}`, onclick: () => { done(); close(true); it.action(); } }, ...kids);
    }
    return h("a", { class: "np-item", href: it.href, onclick: () => { done(); close(false); } }, ...kids);
  }
  function paintPanel(list) {
    const p = panel();
    if (!p) return;
    const n = unread(list);
    const head = h("div", { class: "np-head" },
      h("div", { class: "np-top" },
        h("h2", { class: "np-h", text: "Notifications" }),
        h("button", { class: "toggle np-all", type: "button", text: "Mark all as read", disabled: n === 0 ? "" : null,
          onclick: () => { markRead(items().map((i) => i.id)); paintAll(); } })),
      freshText ? h("p", { class: "np-fresh", text: freshText }) : null);
    const body = list.length
      ? h("ul", { class: "np-list" }, ...list.map((it) => h("li", {}, row(it))))
      : h("p", { class: "np-empty", text: "Nothing new right now." });
    // keep the keyboard where it was when the panel is redrawn under the reader
    const had = p.contains(document.activeElement) ? [...p.querySelectorAll("a, button")].indexOf(document.activeElement) : -1;
    p.replaceChildren(head, body);
    if (had >= 0) { const els = [...p.querySelectorAll("a, button:not([disabled])")]; (els[Math.min(had, els.length - 1)] || p).focus({ preventScroll: true }); }
  }
  function paintAll() {
    const list = items();
    const key = JSON.stringify([list.map((i) => [i.id, i.detail, isRead(i.id)]), freshText]);
    paintBell(list);
    if (key !== lastKey || opened) { lastKey = key; if (opened) paintPanel(list); }
  }

  const isOpen = () => !!panel() && !panel().classList.contains("hidden");
  function place() {
    const p = panel(), b = bell();
    const r = b.getBoundingClientRect();
    p.style.setProperty("--np-top", `${Math.round(r.bottom + 8)}px`);
  }
  function open() {
    if (isOpen()) return;
    readPromo();
    opened = true;
    paintPanel(items());
    place();
    panel().classList.remove("hidden");
    bell().setAttribute("aria-expanded", "true");
    panel().focus({ preventScroll: true });
  }
  function close(refocus) {
    if (!isOpen()) return;
    opened = false;
    panel().classList.add("hidden");
    bell().setAttribute("aria-expanded", "false");
    if (refocus) bell().focus({ preventScroll: true });
  }

  // what's new: a cheap in-memory comparison
  let promoKey = "";
  function readPromo() {
    const k = (App.Promo && App.Promo.loaded ? "1" : "0") + ((App.Promo && App.Promo.items) || []).map((i) => i.id).join("|");
    if (k !== promoKey) { promoKey = k; paintAll(); }
  }

  // ---------- feeds
  function setData(d) { data = d; dataSet = true; paintAll(); }
  function setWatch(list) { watch = (list || []).filter((w) => w && w.more > 0); watchSet = true; paintAll(); }
  // the strip counted an item as seen: it is read here too (same id the list above gives it)
  function promoSeen(id) { if (typeof id === "string") { markRead([`whatsnew:${id}`]); paintAll(); } }

  function wire() {
    const btn = bell(), p = panel();
    if (!btn || !p) return;
    btn.addEventListener("click", () => { if (isOpen()) close(true); else open(); });
    p.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); close(true); } });
    btn.addEventListener("keydown", (e) => { if (e.key === "Escape" && isOpen()) { e.stopPropagation(); close(true); } });
    document.addEventListener("pointerdown", (e) => { if (isOpen() && !p.contains(e.target) && !btn.contains(e.target)) close(false); });
    p.addEventListener("focusout", (e) => { if (isOpen() && e.relatedTarget && !p.contains(e.relatedTarget) && !btn.contains(e.relatedTarget)) close(false); });
    window.addEventListener("resize", () => { if (isOpen()) place(); });
    // the freshness line of the sidebar is the panel's header sentence
    const ft = $("#fresh-text");
    const take = () => { const t = ft ? ft.textContent.trim() : ""; if (t !== freshText) { freshText = t; paintAll(); } };
    if (ft) { new MutationObserver(take).observe(ft, { childList: true, characterData: true, subtree: true }); take(); }
    document.addEventListener("promo:items", readPromo);
    document.addEventListener("promo:seen", (e) => promoSeen(e.detail && e.detail.id));
    App.onRender(readPromo);
    App.onData(() => setTimeout(readPromo, 1200));
    setInterval(() => { if (!document.hidden) readPromo(); }, 4000);
    // announce only what arrives after the page has settled, not the first batch
    setTimeout(() => { armed = true; }, 5000);
    paintAll();
  }
  wire();
  return { setData, setWatch, close, get unread() { return unread(items()); } };
})();
