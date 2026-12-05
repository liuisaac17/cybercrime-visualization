// The one switch of the dashboard (v14): a real on/off setting that takes effect at once. Not for actions, not for choosing between views.
//   App.switch({ label, checked, onchange(checked), describedBy, id }) -> { el, set(checked) }
//   v15: the row carries data-on="true|false", and so does the element named by describedBy (data-switch-on): the CSS dims both when the switch is off.
//   el is span.switch-row: span.switch-label (the button's accessible name; a click on it toggles too) + button.switch[role=switch][aria-checked].
//   The knob carries two glyphs (x and a tick); the CSS slides the knob and spins it half a turn while one fades into the other
//   (instant with prefers-reduced-motion). onchange runs after the state flips; set() changes the state without calling it.
(() => {
  const NS = "http://www.w3.org/2000/svg";
  let seq = 0;

  function glyph(cls, d) {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("class", `switch-glyph ${cls}`);
    svg.setAttribute("viewBox", "0 0 12 12");
    svg.setAttribute("width", "12");
    svg.setAttribute("height", "12");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    const p = document.createElementNS(NS, "path");
    p.setAttribute("d", d);
    p.setAttribute("fill", "none");
    p.setAttribute("stroke", "currentColor");
    p.setAttribute("stroke-width", "1.8");
    p.setAttribute("stroke-linecap", "round");
    p.setAttribute("stroke-linejoin", "round");
    svg.appendChild(p);
    return svg;
  }

  function make({ label = "", checked = false, onchange = null, describedBy = null, id = null, disabled = false } = {}) {
    const n = ++seq;
    const labelId = `switch-label-${n}`;
    const text = document.createElement("span");
    text.className = "switch-label";
    text.id = labelId;
    text.textContent = label;

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "switch";
    btn.setAttribute("role", "switch");
    btn.setAttribute("aria-labelledby", labelId);
    if (describedBy) btn.setAttribute("aria-describedby", describedBy);
    if (id) btn.id = id;
    const knob = document.createElement("span");
    knob.className = "switch-knob";
    knob.appendChild(glyph("sw-off", "M3 3 9 9M9 3 3 9"));
    knob.appendChild(glyph("sw-on", "M2.4 6.3 5 8.9 9.8 3.4"));
    btn.appendChild(knob);

    const el = document.createElement("span");
    el.className = "switch-row";
    el.append(text, btn);

    let on = !!checked;
    const paint = () => {
      btn.setAttribute("aria-checked", String(on));
      el.setAttribute("data-on", String(on));
      const d = describedBy ? document.getElementById(describedBy) : null;      // may not be in the page yet when the switch is built
      if (d) d.setAttribute("data-switch-on", String(on));
    };
    paint();
    if (describedBy) requestAnimationFrame(paint);
    const isDisabled = () => btn.getAttribute("aria-disabled") === "true";
    if (disabled) btn.setAttribute("aria-disabled", "true");

    const flip = () => {
      if (isDisabled()) return;
      on = !on;
      paint();
      if (typeof onchange === "function") onchange(on);
    };
    btn.addEventListener("click", flip);
    text.addEventListener("click", () => { flip(); btn.focus({ preventScroll: true }); });

    return {
      el,
      button: btn,
      set(v) { on = !!v; paint(); },
      get checked() { return on; },
    };
  }

  App.switch = make;
})();
