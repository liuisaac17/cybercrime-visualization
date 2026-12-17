// v20: the "Victim names" switch.
//   App.victimsHidden()   -> true while victim names are hidden (localStorage "victim-names": "hide"; absent = shown)
//   App.victimName(name)  -> the text to show for a leak-site victim: the name, or "Name hidden" while hiding is on
//   App.privacy.set(bool) -> hide (true) or show (false); saves, announces and redraws the page
// Only leak-site victim names are covered. Official breach records (HHS, state attorneys general, SEC, Have I Been Pwned) are
// the organisations' own public filings and stay named. This changes what the screen and the CSV downloads show, not the data.
(() => {
  const KEY = "victim-names";
  const HIDDEN_TEXT = "Name hidden";
  const read = () => { try { return localStorage.getItem(KEY) === "hide"; } catch (e) { return false; } };
  let hidden = read();
  let sw = null;

  function victimName(name) { return hidden ? HIDDEN_TEXT : name; }

  function set(v, quiet) {
    const next = !!v;
    if (next === hidden) { if (sw) sw.set(!hidden); return; }
    hidden = next;
    try { if (hidden) localStorage.setItem(KEY, "hide"); else localStorage.removeItem(KEY); } catch (e) { /* private mode: lasts until reload */ }
    if (sw) sw.set(!hidden);
    if (quiet) return;
    App.announce(hidden ? "Victim names hidden." : "Victim names shown.");
    if (App.rerender) App.rerender();
  }

  function mount() {
    const slot = document.getElementById("privacy-toggle");
    if (!slot || sw || !App.switch) return;
    slot.style.setProperty("margin-left", "0");          // sits right after "Sound", which pushes all three to the right
    sw = App.switch({ label: "Victim names", checked: !hidden, id: "privacy-switch", onchange: (shown) => set(!shown) });
    slot.replaceChildren(sw.el);
  }

  window.addEventListener("storage", (e) => { if (e.key === KEY) { hidden = read(); if (sw) sw.set(!hidden); if (App.rerender) App.rerender(); } });

  App.victimName = victimName;
  App.victimsHidden = () => hidden;
  App.privacy = { set, mount };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
