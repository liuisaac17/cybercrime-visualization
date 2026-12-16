// App.Combobox (v21): the WAI-ARIA combobox (list autocomplete) for the Graph and Timeline pickers.
//   const cb = App.Combobox.mount({ input, fetch: async (q) => [{ id, label, kind }], onPick: (opt) => {}, label: "Centre on" });
// `input` is a text input that already has a visible <label>. mount() puts it inside a wrapper (cb.wrap) in the same place,
// adds the listbox and a polite status line, and returns:
//   cb.wrap            the wrapper element (already in the page when the input had a parent)
//   cb.selected()      the option picked or typed exactly, or null  (also input.dataset.id / dataset.kind)
//   cb.set(opt)        show an option as the current value without calling onPick
//   cb.resolve()       Promise of the option the text names: the picked one, an exact (case-insensitive) match, or null
//   cb.error(msg)      show a message under the field (aria-invalid + aria-describedby); cb.error(null) clears it
//   noMatch(q) (option) words the message shown when Enter finds nothing
//   cb.close()         close the list
// Keys: ArrowDown/ArrowUp open the list and move through it; Enter picks the highlighted option, or the exact match, or the first
// option; Escape closes the list, and pressed again clears the box; Tab or a click elsewhere closes it. Options are one line
// each, long names end in an ellipsis (the full text is in the option's title).
App.Combobox = (() => {
  let uid = 0;
  const same = (a, b) => String(a || "").trim().toLowerCase() === String(b || "").trim().toLowerCase();

  function mount({ input, fetch, onPick, label, minChars = 1, delay = 160, noMatch }) {
    const { h } = App;
    const n = ++uid;
    const listId = `cbx-list-${n}`, statusId = `cbx-status-${n}`, errId = `cbx-err-${n}`;
    const wrap = h("span", { class: "cbx" });
    if (input.parentNode) input.parentNode.replaceChild(wrap, input);
    const list = h("ul", { class: "cbx-list", id: listId, role: "listbox", "aria-label": label ? `${label} suggestions` : "Suggestions", hidden: true });
    const status = h("span", { class: "sr-only", id: statusId, role: "status", "aria-live": "polite" });
    const err = h("p", { class: "cbx-err", id: errId, hidden: true });
    wrap.append(input, list, status, err);
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", listId);
    input.setAttribute("autocomplete", "off");
    input.setAttribute("autocapitalize", "off");
    input.setAttribute("spellcheck", "false");
    if (label && !input.getAttribute("aria-label") && !input.id) input.setAttribute("aria-label", label);
    const baseDesc = input.getAttribute("aria-describedby") || "";

    let opts = [], active = -1, seq = 0, timer = null, chosen = null;

    const isOpen = () => !list.hidden;
    function setActive(i) {
      active = i;
      [...list.children].forEach((li, k) => { li.setAttribute("aria-selected", String(k === i)); });
      if (i >= 0 && list.children[i]) {
        input.setAttribute("aria-activedescendant", list.children[i].id);
        list.children[i].scrollIntoView({ block: "nearest" });
      } else input.removeAttribute("aria-activedescendant");
    }
    function close() {
      list.hidden = true;
      input.setAttribute("aria-expanded", "false");
      setActive(-1);
    }
    function show(rows) {
      opts = rows;
      list.replaceChildren(...rows.map((o, i) => {
        const chip = o.kind && App.kindChip && App.KIND_LABEL && App.KIND_LABEL[o.kind] ? App.kindChip(o.kind, "") : null;
        return h("li", { class: "cbx-opt", id: `${listId}-${i}`, role: "option", "aria-selected": "false", title: o.label,
          onmousedown: (e) => e.preventDefault(),            // keep the focus in the box
          onclick: () => pick(o) },
        chip, h("span", { class: "cbx-label", text: o.label }),
        o.kind ? h("span", { class: "cbx-kind", text: (App.KIND_LABEL && App.KIND_LABEL[o.kind]) || o.kind }) : null,
        o.detail ? h("span", { class: "cbx-kind", text: o.detail }) : null);
      }));
      const any = rows.length > 0;
      list.hidden = !any;
      input.setAttribute("aria-expanded", String(any));
      setActive(-1);
      status.textContent = any ? `${rows.length} suggestion${rows.length > 1 ? "s" : ""}. Use the up and down arrow keys, then Enter.`
        : (input.value.trim().length >= minChars ? "No suggestions." : "");
    }
    function pick(o) {
      chosen = o;
      input.value = o.label;
      input.dataset.id = o.id;
      if (o.kind) input.dataset.kind = o.kind;
      clear();
      close();
      status.textContent = `${o.label} chosen.`;
      if (onPick) onPick(o);
    }
    function error(msg) {
      if (!msg) { clear(); return; }
      err.textContent = msg; err.hidden = false;
      input.setAttribute("aria-invalid", "true");
      input.setAttribute("aria-describedby", `${errId}${baseDesc ? " " + baseDesc : ""}`);
    }
    function clear() { err.hidden = true; err.textContent = ""; input.removeAttribute("aria-invalid"); if (baseDesc) input.setAttribute("aria-describedby", baseDesc); else input.removeAttribute("aria-describedby"); }
    async function query(q) {
      const my = ++seq;
      let rows = [];
      try { rows = (await fetch(q)) || []; } catch (e) { rows = []; }
      if (my !== seq) return null;                           // a newer question is on its way
      return rows;
    }
    async function refresh(openEmpty) {
      const q = input.value.trim();
      if (q.length < minChars && !openEmpty) { seq++; show([]); return; }
      const rows = await query(q);
      if (rows) show(rows);
    }

    input.addEventListener("input", () => {
      chosen = null; delete input.dataset.id; delete input.dataset.kind;
      if (!err.hidden) clear();
      clearTimeout(timer);
      timer = setTimeout(() => refresh(false), delay);
    });
    input.addEventListener("keydown", async (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        if (!isOpen()) { await refresh(true); if (isOpen()) setActive(e.key === "ArrowDown" ? 0 : opts.length - 1); return; }
        const k = opts.length;
        setActive(e.key === "ArrowDown" ? (active + 1) % k : (active - 1 + k) % k);
      } else if (e.key === "Enter") {
        // Enter in a field is "choose": the highlighted option, else the exact match, else the first option
        if (isOpen() && active >= 0) { e.preventDefault(); pick(opts[active]); return; }
        if (input.value.trim().length < minChars) return;
        if (!isOpen() && input.dataset.id) return;           // already chosen: Enter belongs to the form around it
        e.preventDefault();
        clearTimeout(timer);
        let rows = isOpen() ? opts : await query(input.value.trim());
        if (!rows) return;
        if (!rows.length) { show([]); error(noMatch ? noMatch(input.value.trim()) : `Nothing is called “${input.value.trim()}”.`); return; }
        pick(rows.find((o) => same(o.label, input.value)) || rows[0]);
      } else if (e.key === "Escape") {
        if (isOpen()) { e.preventDefault(); e.stopPropagation(); close(); }
        else if (input.value) { e.preventDefault(); e.stopPropagation(); input.value = ""; chosen = null; delete input.dataset.id; clear(); }
      } else if (e.key === "Tab") close();
    });
    input.addEventListener("blur", () => close());
    input.addEventListener("focus", () => { if (opts.length && input.value.trim().length >= minChars && !chosen) { list.hidden = false; input.setAttribute("aria-expanded", "true"); } });

    return {
      wrap, input, close,
      selected: () => (input.dataset.id ? chosen || { id: input.dataset.id, label: input.value, kind: input.dataset.kind } : null),
      set(o) { chosen = o; input.value = o ? o.label : ""; if (o) { input.dataset.id = o.id; if (o.kind) input.dataset.kind = o.kind; } else { delete input.dataset.id; delete input.dataset.kind; } },
      async resolve() {
        if (input.dataset.id) return chosen || { id: input.dataset.id, label: input.value, kind: input.dataset.kind };
        const q = input.value.trim();
        if (!q) return null;
        clearTimeout(timer); seq++;
        let rows = [];
        try { rows = (await fetch(q)) || []; } catch (e) { rows = []; }
        const hit = rows.find((o) => same(o.label, q));
        if (hit) { chosen = hit; input.dataset.id = hit.id; if (hit.kind) input.dataset.kind = hit.kind; }
        return hit || null;
      },
      error,
    };
  }
  return { mount };
})();
