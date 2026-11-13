// Core: routing (#/page/rest?start=&end=&...), the shared time window, API access, formatting, tooltip.
// Every page renders against the same window; changing it re-renders the page.
const App = (() => {
  const state = { page: "overview", rest: "", params: {}, start: null, end: null };
  const pages = {};
  let meta = null;
  let ctrl = null;           // AbortController for the page's in-flight requests
  let lastKey = "";

  // ---------- DOM helpers (text goes in as text, never as HTML)
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.appendChild(kid instanceof Node ? kid : document.createTextNode(String(kid)));
    }
    return el;
  }
  const $ = (sel, root = document) => root.querySelector(sel);

  // ---------- formatting
  const nf = new Intl.NumberFormat("en-US");
  const fmt = {
    int: (n) => (n == null ? "—" : nf.format(Math.round(n))),
    pct: (x, d = 0) => (x == null ? "—" : `${(x * 100).toFixed(d)}%`),
    usd: (n) => (n == null ? "—" : "$" + nf.format(Math.round(n))),
    date: (s) => {
      if (!s) return "—";
      const d = new Date(s.slice(0, 10) + "T00:00:00Z");
      return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
    },
    month: (s) => new Date(s.slice(0, 7) + "-01T00:00:00Z").toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" }),
    days: (a, b) => Math.round((Date.parse(b) - Date.parse(a)) / 864e5) + 1,
    change(now, before) {
      if (before == null || before === 0) return null;
      const c = (now - before) / before;
      return { c, text: `${c > 0 ? "+" : ""}${(c * 100).toFixed(0)}%`, cls: c > 0 ? "delta-up" : c < 0 ? "delta-down" : "" };
    },
    plural: (n, one, many) => `${nf.format(n)} ${n === 1 ? one : (many || one + "s")}`,
  };
  const KIND_LABEL = { actor: "Ransomware actor", group: "Threat group", malware: "Malware", victim: "Victim", country: "Country",
    sector: "Sector", technique: "ATT&CK technique", tool: "Tool", cve: "Vulnerability", indicator: "Indicator", report: "Report", wallet: "Wallet" };
  const kindChip = (kind, label) => h("span", { class: `kind ${kind}` }, h("i", { "aria-hidden": "true" }), label ?? KIND_LABEL[kind] ?? kind);

  // ---------- tooltip
  const tipEl = () => $("#tip");
  const tip = {
    show(evt, title, value, rows) {
      const t = tipEl();
      t.replaceChildren();
      if (title) t.appendChild(h("div", { class: "t", text: title }));
      if (value != null) t.appendChild(h("div", { class: "v", text: value }));
      for (const r of rows || []) {
        t.appendChild(h("div", { class: "row" }, r.color ? h("span", { class: "key", style: { background: r.color } }) : null,
          h("span", { text: r.text })));
      }
      t.style.display = "block";
      const w = t.offsetWidth, ht = t.offsetHeight;
      const x = evt.clientX ?? (evt.target.getBoundingClientRect().left + 10);
      const y = evt.clientY ?? (evt.target.getBoundingClientRect().top);
      t.style.left = Math.max(6, Math.min(window.innerWidth - w - 6, x + 14)) + "px";
      t.style.top = Math.max(6, y - ht - 12) + "px";
    },
    hide() { tipEl().style.display = "none"; },
  };

  // ---------- routing
  function parse() {
    const raw = location.hash.replace(/^#\/?/, "");
    const [path, qs] = raw.split("?");
    const parts = (path || "overview").split("/");
    const params = Object.fromEntries(new URLSearchParams(qs || ""));
    return { page: parts[0] || "overview", rest: decodeURIComponent(parts.slice(1).join("/")), params };
  }
  function href(page, rest, params) {
    const p = { ...(params || {}) };
    if (state.start) p.start = p.start ?? state.start;
    if (state.end) p.end = p.end ?? state.end;
    for (const k of Object.keys(p)) if (p[k] == null || p[k] === "") delete p[k];
    const qs = new URLSearchParams(p).toString();
    return `#/${page}${rest ? "/" + encodeURIComponent(rest).replace(/%3A/g, ":") : ""}${qs ? "?" + qs : ""}`;
  }
  function go(page, rest, params) { location.hash = href(page, rest, params); }
  function setWindow(start, end) {
    const cur = parse();
    const p = { ...cur.params, start, end };
    location.hash = `#/${cur.page}${cur.rest ? "/" + encodeURIComponent(cur.rest).replace(/%3A/g, ":") : ""}?${new URLSearchParams(p)}`;
  }
  function setParam(k, v) {
    const cur = parse();
    const p = { ...cur.params };
    if (v == null || v === "") delete p[k]; else p[k] = v;
    history.replaceState(null, "", `#/${cur.page}${cur.rest ? "/" + encodeURIComponent(cur.rest).replace(/%3A/g, ":") : ""}?${new URLSearchParams(p)}`);
  }

  // ---------- API
  async function api(path, params) {
    const p = Object.fromEntries(Object.entries(params || {}).filter(([, v]) => v != null && v !== "" && !Array.isArray(v)));
    const qs = new URLSearchParams(p);
    for (const [k, v] of Object.entries(params || {})) if (Array.isArray(v)) v.forEach((x) => qs.append(k, x));
    const r = await fetch(`/api${path}${qs.toString() ? "?" + qs : ""}`, { signal: ctrl?.signal });
    if (!r.ok) throw new Error(`${r.status} ${(await r.text()).slice(0, 200)}`);
    return r.json();
  }
  const win = () => ({ start: state.start, end: state.end });

  // ---------- window presets, relative to the newest data
  function presets() {
    const last = meta.last, first = meta.first;
    const back = (days) => new Date(Date.parse(last) - (days - 1) * 864e5).toISOString().slice(0, 10);
    const y = +last.slice(0, 4);
    const list = [["30 days", back(30), last], ["90 days", back(90), last], ["12 months", back(365), last],
      [`${y} so far`, `${y}-01-01`, last]];
    for (let yy = y - 1; yy >= Math.max(+first.slice(0, 4), y - 3); yy--) list.push([String(yy), `${yy}-01-01`, `${yy}-12-31`]);
    list.push(["All", first, last]);
    return list;
  }
  function drawWindowControls() {
    const box = $("#presets");
    box.replaceChildren(...presets().map(([label, s, e]) => h("button", {
      type: "button", "aria-pressed": String(s === state.start && e === state.end),
      onclick: () => setWindow(s, e), text: label })));
    $("#d-start").value = state.start; $("#d-end").value = state.end;
    $("#d-start").min = $("#d-end").min = meta.first; $("#d-start").max = $("#d-end").max = meta.last;
    const t = $("#window-title span");
    t.textContent = `${fmt.date(state.start)} to ${fmt.date(state.end)}, ${fmt.plural(fmt.days(state.start, state.end), "day")}`;
  }

  // ---------- menu marker: one bar that slides to the active page
  // Sidebar (column): a 3px bar on the left of the item. Tab row (narrow screens): a 2px underline.
  // Progressive enhancement: CSS marks the active page itself until nav gets .has-ind.
  let navInd = null;
  function placeNavIndicator(animate) {
    const nav = $("nav.pages"), cur = nav && nav.querySelector('a[aria-current="page"]');
    if (!nav || !cur) return;
    if (!navInd) { navInd = h("span", { class: "nav-ind", "aria-hidden": "true" }); nav.appendChild(navInd); nav.classList.add("has-ind"); }
    navInd.classList.toggle("no-anim", !animate);
    if (getComputedStyle(nav).flexDirection === "column") {
      navInd.style.width = "3px"; navInd.style.height = cur.offsetHeight + "px";
      navInd.style.transform = `translate(${cur.offsetLeft}px, ${cur.offsetTop}px)`;
    } else {
      navInd.style.width = cur.offsetWidth + "px"; navInd.style.height = "2px";
      navInd.style.transform = `translate(${cur.offsetLeft}px, ${cur.offsetTop + cur.offsetHeight - 2}px)`;
    }
    if (!animate) void navInd.offsetWidth;   // commit the jump before transitions are re-enabled
    navInd.classList.remove("no-anim");
  }

  // ---------- page entrance: fade the new page in when the page itself changes (not on resize/theme/window)
  let lastView = "";
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
  function playEnter(main) {
    if (reduceMotion.matches) return;         // the CSS disables the animation too; skip so the class never lingers
    main.classList.remove("enter");
    void main.offsetWidth;                    // restart the animation if it is already running
    main.classList.add("enter");
  }

  // ---------- render loop
  async function render() {
    const r = parse();
    if (!meta) return;
    const start = r.params.start && /^\d{4}-\d{2}-\d{2}$/.test(r.params.start) ? r.params.start : null;
    const end = r.params.end && /^\d{4}-\d{2}-\d{2}$/.test(r.params.end) ? r.params.end : null;
    if (!start || !end || start > end) {
      const [, s, e] = presets()[2];
      setWindow(start && end ? (start < end ? start : end) : s, start && end ? (start < end ? end : start) : e);
      return;
    }
    Object.assign(state, r, { start, end });
    document.querySelectorAll("nav.pages a").forEach((a) => a.setAttribute("aria-current", a.dataset.page === state.page ? "page" : "false"));
    placeNavIndicator(!!navInd);
    drawWindowControls();
    Timebar.update(state.start, state.end);
    const key = JSON.stringify([state.page, state.rest, state.params]);
    if (key === lastKey) return;
    lastKey = key;
    ctrl?.abort();
    ctrl = new AbortController();
    const page = pages[state.page] || pages.overview;
    const main = $("#main");
    document.body.classList.add("loading");
    const view = JSON.stringify([state.page, state.rest]);
    try {
      await page.render(main, state, ctrl.signal);
      if (view !== lastView) { lastView = view; playEnter(main); }
    } catch (e) {
      if (e.name !== "AbortError") {
        main.replaceChildren(h("p", { class: "lede", text: "This view could not load." }),
          h("p", { class: "sub", text: `${e.message}. Check that the server is running (start.bat), then reload.` }));
        console.error(e);
      }
    } finally {
      document.body.classList.remove("loading");
    }
  }

  // ---------- global search
  function wireSearch() {
    const input = $("#find"), box = $("#find-results");
    let t = null, seq = 0;
    input.addEventListener("input", () => {
      clearTimeout(t);
      const q = input.value.trim();
      if (q.length < 2) { box.classList.add("hidden"); return; }
      t = setTimeout(async () => {
        const my = ++seq;
        const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`).then((r) => r.json()).catch(() => null);
        if (!res || my !== seq) return;
        box.replaceChildren();
        if (res.entities.length) box.appendChild(h("div", { class: "grp", text: "In the graph" }));
        for (const n of res.entities.slice(0, 14)) {
          const link = ["actor", "group"].includes(n.kind) ? href("actors", n.id) : href("graph", "", { node: n.id });
          box.appendChild(h("a", { href: link, role: "option", onclick: () => box.classList.add("hidden") },
            kindChip(n.kind, ""), h("span", { text: n.label }), h("span", { class: "muted", text: KIND_LABEL[n.kind] || n.kind })));
        }
        if (res.claims.length) box.appendChild(h("div", { class: "grp", text: `Leak-site claims (${fmt.int(res.claims_total)})` }));
        for (const c of res.claims.slice(0, 8)) {
          box.appendChild(h("a", { href: href("actors", c.actor), role: "option", onclick: () => box.classList.add("hidden") },
            kindChip("victim", ""), h("span", { text: c.victim }), h("span", { class: "muted", text: `${c.actor_name}, ${fmt.date(c.date)}` })));
        }
        if (!box.children.length) box.appendChild(h("div", { class: "grp", text: "Nothing matches. Try a group name, a CVE or part of an address." }));
        box.classList.remove("hidden");
      }, 220);
    });
    input.addEventListener("keydown", (e) => { if (e.key === "Escape") { box.classList.add("hidden"); input.blur(); } });
    document.addEventListener("click", (e) => { if (!e.target.closest(".find")) box.classList.add("hidden"); });
  }

  function wireTheme() {
    const root = document.documentElement;
    try { const t = localStorage.getItem("theme"); if (t) root.dataset.theme = t; } catch (e) { /* storage blocked */ }
    $("#theme").addEventListener("click", () => {
      const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
      root.dataset.theme = dark ? "light" : "dark";
      try { localStorage.setItem("theme", root.dataset.theme); } catch (e) { /* ignore */ }
      lastKey = ""; render();
      Timebar.redraw();
    });
  }

  async function start() {
    wireTheme();
    wireSearch();
    ["#d-start", "#d-end"].forEach((sel) => $(sel).addEventListener("change", () => {
      const s = $("#d-start").value, e = $("#d-end").value, bad = s && e && s > e;
      $("#d-end").setCustomValidity(bad ? "The end date is before the start date." : "");
      $("#d-err").textContent = bad ? "End date is before the start date" : "";
      if (s && e && !bad) setWindow(s, e);
    }));
    try {
      meta = await fetch("/api/meta").then((r) => r.json());
    } catch (e) {
      $("#main").replaceChildren(h("p", { class: "lede", text: "The local server isn't answering." }),
        h("p", { class: "sub", text: "Start it with start.bat (Windows) or start.sh, then reload this page." }));
      return;
    }
    await Timebar.init($("#timebar"), meta);
    window.addEventListener("hashchange", render);
    let rt = null;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { lastKey = ""; render(); Timebar.redraw(); placeNavIndicator(false); }, 200); });
    document.fonts?.ready.then(() => placeNavIndicator(false));   // tab widths change once the web font loads
    $("#main").addEventListener("animationend", (e) => { if (e.target.id === "main") e.target.classList.remove("enter"); });
    render();
  }

  return { h, $, fmt, tip, api, win, go, href, setWindow, setParam, pages, state, start, kindChip, KIND_LABEL,
    get meta() { return meta; }, rerender: () => { lastKey = ""; render(); } };
})();
