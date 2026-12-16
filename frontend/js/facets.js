// The "Filter" button and its popover (the IIB pattern): one pill, a badge with how many boxes are ticked, and under it one
// fieldset per facet with round dot checkboxes. AND across facets, OR within a facet. Shared by the biggest-breaches chart
// (bubbles.js), the Claims list (overview.js), News & clusters (news.js) and the Actors directory (actors.js).
//
//   const f = App.Facets.mount({ id, label, facets: [{ key, label, values: [{ v, label, color?, n? }] }], selected: { key: [..] },
//     onChange(sel), onClose(), findAbove: 12, footer: (sel) => Node });
//   place f.wrap (the pill) and f.pop (the popover) inside a `.bub-controls` row, the popover is positioned against it.
//   f.setCounts({ key: { v: n } })   f.setFacets(facets, { reset })   f.selected()   f.clear()   f.close(refocus)   f.refreshFooter()
//
// Poka-yoke: an option that would leave nothing is disabled (unless it is ticked, so it can be unticked). Options are listed by
// count at the first build and never re-ordered while the popover is open (object constancy); new values go to the end.
App.Facets = (() => {
  const { h, fmt } = App;
  // group names read as sentences everywhere: "Country", not "country" ("Country: Germany" in a status line)
  const sentence = (t) => { const x = String(t == null ? "" : t); return x.charAt(0).toUpperCase() + x.slice(1); };

  function mount(o) {
    const id = o.id || "facets";
    const findAbove = o.findAbove ?? 12;
    let facets = o.facets || [];
    const sel = {};
    const setOf = (k) => (sel[k] || (sel[k] = new Set()));
    for (const f of facets) setOf(f.key);
    for (const [k, vs] of Object.entries(o.selected || {})) for (const x of vs || []) setOf(k).add(String(x));
    const rows = new Map();                     // facet key -> { f, fs, list, find, items: Map(value -> item) }
    let open = false, clearBtn = null;

    const label = h("span", { text: "Filter" });
    const funnel = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: "16", height: "16", fill: "none", stroke: "currentColor", "stroke-width": "2.2", "stroke-linejoin": "round", "stroke-linecap": "round", "aria-hidden": "true", focusable: "false" })) funnel.setAttribute(k, v);
    const fp = document.createElementNS("http://www.w3.org/2000/svg", "path"); fp.setAttribute("d", "M3 5h18l-7 8v6l-4 2v-8z"); funnel.appendChild(fp);
    const btn = h("button", { class: "btn secondary small filter-btn", type: "button", "aria-expanded": "false", "aria-controls": `${id}-pop`, onclick: () => setOpen(!open, false) },
      funnel, label);
    btn.style.whiteSpace = "nowrap";                     // "Filters (3)" never wraps or clips
    const wrap = h("div", { class: "bub-filter" }, btn);
    const pop = h("div", { class: "bub-pop hidden", id: `${id}-pop`, role: "group", "aria-label": o.label || "Filter" });
    const footHost = h("span", { class: "bub-foot-extra" });
    const api = { button: btn, pop, wrap };

    const copy = () => Object.fromEntries(Object.entries(sel).map(([k, v]) => [k, new Set(v)]));
    const active = () => Object.values(sel).reduce((a, s) => a + s.size, 0);

    // ---- open / close
    const onKey = (e) => { if (e.key === "Escape") { e.stopPropagation(); setOpen(false, true); } };
    const onDoc = (e) => {
      if (!wrap.isConnected) { cleanup(); return; }
      const root = wrap.parentElement || wrap;
      if (!root.contains(e.target)) setOpen(false, true);
    };
    function cleanup() { document.removeEventListener("keydown", onKey, true); document.removeEventListener("mousedown", onDoc, true); }
    function setOpen(on, refocus) {
      const was = open;
      open = on;
      pop.classList.toggle("hidden", !on);
      btn.setAttribute("aria-expanded", String(on));
      cleanup();
      if (on) {
        document.addEventListener("keydown", onKey, true); document.addEventListener("mousedown", onDoc, true);
        // the keyboard reader lands inside the popover: the first option that can be ticked (Escape gives focus back to the pill)
        const first = [...pop.querySelectorAll('input[type="checkbox"]')].find((x) => !x.disabled && !x.closest(".hidden"));
        if (first) first.focus({ preventScroll: false });
      }
      else if (refocus) btn.focus();
      if (was && !on && o.onClose) o.onClose();
    }

    // ---- painting
    // A zero-count option is disabled; on a long list (one with a find box) it is also hidden until its count rises, so the
    // list is not a wall of zeros. It keeps its place in the DOM. Short lists show their zeros, disabled.
    function paintItem(it) {
      const off = it.n === 0 && !it.input.checked;
      it.input.disabled = off;
      it.lab.classList.toggle("off", off);
      it.zeroHide = off && it.r.items.size > findAbove;
      it.lab.classList.toggle("hidden", it.zeroHide || !!it.findHide);
    }
    function paint() {
      const n = active();
      label.textContent = n ? `Filters (${n})` : "Filter";
      pop.classList.toggle("many", rows.size > 2);         // more than two facets: shorter lists, so the popover fits the screen
      for (const r of rows.values()) for (const it of r.items.values()) paintItem(it);
      if (clearBtn) clearBtn.disabled = n === 0;
    }
    function setN(it, n) {
      it.n = n;
      it.cnt.textContent = typeof n === "number" ? ` (${fmt.int(n)})` : "";
      paintItem(it);
    }
    // the find box exists only on a long list (more values than findAbove); a short list has no extra input at all
    function applyFind(r) {
      if (!r.find && r.items.size > findAbove) {
        r.find = h("input", { class: "bub-find", type: "search", autocomplete: "off", placeholder: `Find a ${String(r.f.label).toLowerCase()}…`, "aria-label": `Find a ${String(r.f.label).toLowerCase()}`,
          oninput: () => applyFind(r) });
        r.fs.insertBefore(r.find, r.list);
      }
      const q = r.find ? r.find.value.trim().toLowerCase() : "";
      for (const it of r.items.values()) {
        it.findHide = !!q && !it.input.checked && !it.text.toLowerCase().includes(q);
        it.lab.classList.toggle("hidden", it.zeroHide || it.findHide);
      }
    }
    function emit() {
      paint();
      refreshFooter();
      // a committed change is a step in the history (Back undoes it): withPush makes the first address-bar change in it a push
      if (o.onChange) { if (App.withPush) App.withPush(() => o.onChange(copy())); else o.onChange(copy()); }
    }

    // ---- building
    function addItem(r, v) {
      const set = setOf(r.f.key), val = String(v.v), text = v.label == null ? val : String(v.label);
      const input = h("input", { type: "checkbox", name: `${id}-${r.f.key}`, value: val,
        onchange: () => { if (input.checked) set.add(val); else set.delete(val); applyFind(r); emit(); } });
      input.style.setProperty("--dot", v.color || "var(--ink)");
      input.style.borderRadius = "4px";                  // a square box: many can be ticked at once (a radio group would stay round)
      input.checked = set.has(val);
      const cnt = h("span", { class: "n" });
      const lab = h("label", {}, input, h("span", {}, h("span", { text }), cnt));
      const it = { v: val, text, input, lab, cnt, n: undefined, r, zeroHide: false, findHide: false };
      r.items.set(val, it);
      r.list.appendChild(lab);
      setN(it, typeof v.n === "number" ? v.n : undefined);
    }
    function buildFacet(f) {
      const vals = f.values.slice();
      if (vals.some((v) => typeof v.n === "number")) vals.sort((a, b) => (b.n ?? -1) - (a.n ?? -1));       // stable: ties keep the given order
      const list = h("div", { class: "bub-list" });
      const r = { f, find: null, list, items: new Map(), fs: null };
      r.fs = h("fieldset", {}, h("legend", { text: sentence(f.label) }), list);
      for (const v of vals) addItem(r, v);
      applyFind(r);
      rows.set(f.key, r);
      return r.fs;
    }
    function build() {
      rows.clear();
      for (const f of facets) setOf(f.key);
      const fsets = facets.map(buildFacet);
      clearBtn = h("button", { class: "linklike bub-foot", type: "button", text: "Clear filters", onclick: () => api.clear() });
      pop.replaceChildren(...fsets, h("div", { class: "bub-actions" }, clearBtn, footHost));
      refreshFooter();
      paint();
    }
    function refreshFooter() {
      if (o.footer) footHost.replaceChildren(o.footer(copy()) || "");
    }

    api.setCounts = (counts) => {
      for (const [k, byV] of Object.entries(counts || {})) {
        const r = rows.get(k);
        if (!r) continue;
        for (const it of r.items.values()) setN(it, byV[it.v] ?? 0);
      }
      paint();
    };
    // new facets: updated in place when the same facets are there (counts change, new values go to the end, vanished ones
    // read 0), so a popover the reader is using never jumps; { reset: true } (or different facets) rebuilds it and drops the ticks
    api.setFacets = (next, opts = {}) => {
      const same = !opts.reset && next.length === facets.length && next.every((f, i) => f.key === facets[i].key);
      facets = next;
      if (!same) {
        if (opts.reset) for (const k of Object.keys(sel)) delete sel[k];
        build();
        return;
      }
      for (const f of facets) {
        const r = rows.get(f.key);
        r.f = f;
        const seen = new Set();
        for (const v of f.values) {
          const key = String(v.v);
          seen.add(key);
          const it = r.items.get(key);
          if (it) setN(it, typeof v.n === "number" ? v.n : it.n);
          else addItem(r, v);
        }
        if (f.values.some((v) => typeof v.n === "number")) for (const it of r.items.values()) if (!seen.has(it.v)) setN(it, 0);
        applyFind(r);
      }
      paint();
    };
    api.selected = () => copy();
    api.clear = () => {
      if (!active()) return;
      for (const s of Object.values(sel)) s.clear();
      for (const r of rows.values()) { for (const it of r.items.values()) it.input.checked = false; applyFind(r); }
      emit();
    };
    api.close = (refocus) => { if (open) setOpen(false, !!refocus); };
    api.isOpen = () => open;
    api.refreshFooter = refreshFooter;
    api.destroy = cleanup;
    build();
    return api;
  }

  return { mount, sentence };
})();
