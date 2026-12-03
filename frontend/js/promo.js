// The announcement strip above the content: one constant describes it, a dismissal is remembered per promo id (so a
// future promo with a new id shows again), and it hides itself on the page it advertises.
const Promo = (() => {
  const { h } = App;
  const PROMO = {
    id: "bubbles-2026-12",
    lead: "New!",
    text: "The biggest data breaches, year by year: health records, hacked accounts and state notices in one bubble chart.",
    cta: "Find out more",
    page: "crime", rest: "breaches",
  };
  const KEY = "promo-dismissed";
  const dismissed = () => { try { return localStorage.getItem(KEY) === PROMO.id; } catch (e) { return false; } };
  let cta = null;

  function build(el) {
    cta = h("a", { class: "promo-cta", href: App.href(PROMO.page, PROMO.rest), text: PROMO.cta });
    el.replaceChildren(
      h("p", {}, h("b", { text: PROMO.lead }), ` ${PROMO.text}`),
      cta,
      h("button", { class: "promo-x", type: "button", "aria-label": "Dismiss this announcement", text: "\u00d7",
        onclick: () => {
          try { localStorage.setItem(KEY, PROMO.id); } catch (e) { /* private mode: it stays dismissed until reload */ }
          el.classList.add("hidden");
          document.getElementById("main")?.focus({ preventScroll: true });   // the button is gone: keep keyboard focus on the page
        } }));
  }

  function update(state) {
    const el = document.getElementById("promo");
    if (!el) return;
    const onTarget = state.page === PROMO.page && state.rest === PROMO.rest;
    if (dismissed() || onTarget) { el.classList.add("hidden"); return; }
    if (!cta) build(el);
    cta.setAttribute("href", App.href(PROMO.page, PROMO.rest));   // keeps the current window
    el.classList.remove("hidden");
  }

  App.onRender(update);
  return { update, PROMO };
})();
