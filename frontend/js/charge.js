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
// The wrapper is role="img" with the whole sentence in aria-label; the ring and the visible label are aria-hidden inside it.
function chargeInit() {
  if (typeof App === "undefined") return;
  const { h, $ } = App;
  let wrap = null, rx = null, label = null;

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
    return { pct: c, age, live: live(m) };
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
      wrap = h("div", { class: "charge", role: "img" }, rx.root, label);
      mount.replaceChildren(wrap);
    }
    App.loading.setRing(rx, c.pct);
    label.textContent = `Data charge ${c.pct}%`;
    wrap.setAttribute("aria-label", `Data charge ${c.pct}%: newest data is ${ageText(c.age)}${c.live ? ", live refresh running" : ", live refresh not running"}`);
    if (App.nav && App.nav.tip) App.nav.tip(wrap, `Data charge ${c.pct}%, newest data ${ageText(c.age)}`);   // the collapsed rail's tooltip (sidebar.js)
  }

  App.charge = { update, compute };
  App.onRender(update);
  App.onData(update);
  update();
}
// sidebar.js is loaded in <head>, before core.js: wait for the page, like sidebar.js does
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", chargeInit);
else chargeInit();
