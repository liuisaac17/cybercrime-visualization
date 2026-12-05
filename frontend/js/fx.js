// v17: the one switch for every visual effect.
//   App.fx.on()         -> true when effects may run (the reader's saved choice, else on unless they prefer reduced motion)
//   App.fx.set(bool)    -> change it (saved in localStorage "fx": "1" or "0"); listeners run when the value changes
//   App.fx.onChange(fn) -> fn(on) runs after each change; returns a function that removes the listener
//   App.fx.reduced      -> true while prefers-reduced-motion: reduce is set
//   App.fx.mount()      -> draws the "Effects" switch into #fx-toggle (runs by itself once the page is ready)
// Effects are never needed for anything to work: every effect checks on() and falls back to plain behaviour.
(() => {
  const KEY = "fx";
  const mq = window.matchMedia ? matchMedia("(prefers-reduced-motion: reduce)") : { matches: false, addEventListener() {} };
  const readSaved = () => { try { const v = localStorage.getItem(KEY); return v === "1" ? true : v === "0" ? false : null; } catch (e) { return null; } };
  const listeners = new Set();
  let saved = readSaved();
  let sw = null;
  const value = () => (saved !== null ? saved : !mq.matches);
  let last = value();

  function notify() {
    const v = value();
    if (sw) sw.set(v);
    document.documentElement.classList.toggle("fx-off", !v);
    if (v === last) return;
    last = v;
    for (const fn of Array.from(listeners)) { try { fn(v); } catch (e) { console.error(e); } }
  }

  function set(v) {
    saved = !!v;
    try { localStorage.setItem(KEY, saved ? "1" : "0"); } catch (e) { /* private mode: the choice lasts until reload */ }
    notify();
  }

  function mount() {
    const slot = document.getElementById("fx-toggle");
    if (!slot || sw || !App.switch) return;
    sw = App.switch({ label: "Effects", checked: value(), onchange: (on) => set(on), id: "fx-switch" });
    slot.replaceChildren(sw.el);
  }

  // a change of the system setting counts only while the reader has not chosen for themselves
  const onMq = () => { if (saved === null) notify(); };
  if (mq.addEventListener) mq.addEventListener("change", onMq); else if (mq.addListener) mq.addListener(onMq);
  window.addEventListener("storage", (e) => { if (e.key === KEY) { saved = readSaved(); notify(); } });

  document.documentElement.classList.toggle("fx-off", !value());
  App.fx = {
    on: () => value(),
    set,
    onChange(fn) { listeners.add(fn); return () => listeners.delete(fn); },
    get reduced() { return !!mq.matches; },
    mount,
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
