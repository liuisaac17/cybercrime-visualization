// The data charge: a permanent 28px power core in the sidebar (#side-charge) showing how fresh the data is. It only reads what the page
// already has: App.meta (core.js), the same fields the freshness line uses. No timers, no animation: it is redrawn when the page renders
// or new data is applied.
//
// FORMULA (age in whole days between meta.today, the server's date, and meta.last, the newest data date; meta.last can be a news day):
//   live  = the live refresh is running and its heartbeat is under 5 minutes old (the same test describeFresh() uses for "Updated ... ago"
//           / "Not updating: the live refresh stopped")
//   charge = 100                         when live and age <= 1
//          = 99                          when not live and age <= 1 (it cannot be full without a running refresh)
//          = round(100 * (14 - age) / 13) for age 1..14, falling linearly to 0 at 14 days, and capped at 99 if not live
//          = 0                           when age >= 14
// v21: the wrapper is a button (so it can be reached by keyboard and touch) whose aria-label is the whole sentence; the ring and the
// visible label are aria-hidden inside it. Hover, keyboard focus or a click shows a popover beside the rail with that sentence and the
// rule above in plain words (Escape or moving away hides it). It is appended to <body>, because the rail clips what overflows it.
function chargeInit() {
  if (typeof App === "undefined") return;
  const { h, $ } = App;
  let wrap = null, rx = null, label = null, pop = null, pinned = false, hoverT = 0;
  const RULE = `Data charge shows how fresh the data is. It is full when the newest data is from today or yesterday${App.isPublic ? "" : " and the live refresh is running"}, and it falls to 0% as the newest data gets 14 days old.`;

  function days(m) {
    const t = Date.parse(m.today || new Date().toISOString().slice(0, 10)), l = Date.parse(m.last);
    return Number.isFinite(t) && Number.isFinite(l) ? Math.max(0, Math.round((t - l) / 864e5)) : null;
  }
  function live(m) {
    const r = m.refresh;
    return !!(r && r.heartbeat && r.running && (Date.now() - Date.parse(r.heartbeat)) < 5 * 60e3);
  }
  function compute(m) {
    const age = days(m);
    if (age === null) return null;
    let c = age <= 1 ? 100 : Math.round(100 * (14 - age) / 13);
    c = Math.max(0, Math.min(live(m) ? 100 : 99, c));
    if (App.isPublic && age <= 1) c = 100;                 // a published copy has no refresh to wait for
    return { pct: c, age, live: live(m) };
  }
  function popEl() {
    if (!pop) { pop = h("div", { class: "charge-pop", role: "tooltip", id: "charge-pop" }, h("p", { class: "charge-pop-now" }), h("p", { class: "charge-pop-rule", text: RULE })); document.body.appendChild(pop); }
    return pop;
  }
  function showPop() {
    if (!wrap) return;
    clearTimeout(hoverT);
    const p = popEl(), r = wrap.getBoundingClientRect(), side = $("#sidebar"), sr = side ? side.getBoundingClientRect() : r;
    p.querySelector(".charge-pop-now").textContent = wrap.getAttribute("aria-label") + ".";
    p.classList.add("show");
    p.style.setProperty("left", `${Math.round(sr.right + 8)}px`);
    p.style.setProperty("top", `${Math.max(8, Math.round(r.bottom - p.offsetHeight))}px`);
    wrap.setAttribute("aria-describedby", "charge-pop");
  }
  function hidePop() {
    clearTimeout(hoverT); pinned = false;
    if (pop) pop.classList.remove("show");
    if (wrap) wrap.removeAttribute("aria-describedby");
  }
  function ageText(age) { return age === 0 ? "from today" : age === 1 ? "1 day old" : `${age} days old`; }

  function update() {
    const mount = $("#side-charge"), m = App.meta;
    if (!mount || !m || !m.last) return;
    const c = compute(m);
    if (!c) return;
    if (!wrap) {
      rx = App.loading.core(28);
      rx.still = true;                                   // no flash: this one is permanent and quiet
      label = h("span", { class: "charge-label", "aria-hidden": "true" });
      wrap = h("button", { class: "charge", type: "button" }, rx.root, label);
      mount.replaceChildren(wrap);
      wrap.addEventListener("pointerenter", () => { clearTimeout(hoverT); hoverT = setTimeout(showPop, 90); });
      wrap.addEventListener("pointerleave", () => { if (!pinned) hidePop(); });
      wrap.addEventListener("focus", () => { if (wrap.matches(":focus-visible")) showPop(); });
      wrap.addEventListener("blur", hidePop);
      wrap.addEventListener("click", () => { if (pinned) hidePop(); else { showPop(); pinned = true; } });
      wrap.addEventListener("keydown", (e) => { if (e.key === "Escape") hidePop(); });
      document.addEventListener("pointerdown", (e) => { if (pinned && !wrap.contains(e.target)) hidePop(); });
      addEventListener("scroll", () => { if (pop && pop.classList.contains("show")) hidePop(); }, { passive: true });
    }
    App.loading.setRing(rx, c.pct);
    label.textContent = `Data charge ${c.pct}%`;
    wrap.setAttribute("aria-label", `Data charge ${c.pct}%: newest data is ${ageText(c.age)}${App.isPublic ? ", published copy" : c.live ? ", live refresh running" : ", live refresh not running"}`);
    if (pop && pop.classList.contains("show")) showPop();                  // the numbers changed while it was open
  }

  App.charge = { update, compute };
  App.onRender(update);
  App.onData(update);
  update();
}
// sidebar.js is loaded in <head>, before core.js: wait for the page, like sidebar.js does
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", chargeInit);
else chargeInit();
