// Core: routing (#/page/rest?start=&end=&...), the shared time window, API access, formatting, tooltip,
// search, and the freshness line that watches /api/meta for new data. One colour theme: light.
// Every page renders against the same window; changing it re-renders the page.
const App = (() => {
  const state = { page: "overview", rest: "", params: {}, start: null, end: null };
  const pages = {};
  const PAGE_TITLE = { overview: "Overview", news: "News & clusters", watchlist: "Watchlist", timeline: "Timeline", graph: "Graph", actors: "Actors", crime: "Crime statistics", sources: "Sources & pipeline" };
  let meta = null;
  let ctrl = null;           // AbortController for the page's in-flight requests
  let lastKey = "";
  let renderFailed = false;  // the page could not load (server down?): reload it when the server answers
  let serverDown = false;
  let retryTimer = null;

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

  // Every page starts the same way: a small-caps eyebrow, the headline (the page's h1), an optional sentence.
  function head(main, eyebrow, lede, sub, { wide = true } = {}) {
    main.append(h("p", { class: "eyebrow", text: eyebrow }), h("h1", { class: `lede${wide ? " lede-wide" : ""}`, text: lede }));
    if (sub) main.appendChild(h("p", { class: "sub", text: sub }));
  }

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
    ago(iso) {
      if (!iso) return null;
      const s = Math.max(0, (Date.now() - Date.parse(iso)) / 1000);
      if (s < 90) return "just now";
      if (s < 3600) return `${Math.round(s / 60)} min ago`;
      if (s < 86400 * 2) return `${Math.round(s / 3600)} h ago`;
      return `${Math.round(s / 86400)} days ago`;
    },
    // A change is a percentage only when the earlier figure is big enough for one to mean something: 2 -> 8 is
    // "+300%", which reads as alarming and says little. Below MIN_BASE the earlier count is shown instead.
    // comparable === false: the two periods came from different sources (or one has missing data), so a percentage
    // would describe the sources more than the crime; the earlier count is shown instead.
    change(now, before, comparable = true) {
      if (before == null) return null;
      if (comparable === false) return { c: null, text: `was ${nf.format(before)}`, cls: "muted", incomparable: true };
      if (before === 0) return now ? { c: null, text: "new", cls: "muted" } : null;
      if (before < 20) return { c: null, text: `was ${nf.format(before)}`, cls: "muted" };
      const c = (now - before) / before;
      return { c, text: `${c > 0 ? "+" : ""}${(c * 100).toFixed(0)}%`, cls: c > 0 ? "delta-up" : c < 0 ? "delta-down" : "" };
    },
    plural: (n, one, many) => `${nf.format(n)} ${n === 1 ? one : (many || one + "s")}`,
  };
  // the kinds of text the stories are actually built from: only types with documents in the database, so the page
  // never claims social or LinkedIn posts while those feeds have returned none
  const TEXT_TYPES = [["news", "news articles"], ["research", "research blogs"], ["social", "social posts"],
    ["linkedin", "LinkedIn posts"], ["digest", "ThreatCluster digests"]];
  const textSources = () => {
    const have = (meta && meta.news && meta.news.last_by_type) || {};
    const l = TEXT_TYPES.filter(([k]) => have[k]).map(([, label]) => label);
    return l.length ? (l.length === 1 ? l[0] : `${l.slice(0, -1).join(", ")} and ${l[l.length - 1]}`) : "no text documents yet";
  };
  const KIND_LABEL = { actor: "Ransomware actor", group: "Threat group", malware: "Malware", victim: "Victim", country: "Country",
    sector: "Sector", technique: "ATT&CK technique", tool: "Tool", cve: "Vulnerability", indicator: "Indicator", report: "Report", wallet: "Wallet" };
  const kindChip = (kind, label) => h("span", { class: `kind ${kind}` }, h("i", { "aria-hidden": "true" }), label ?? KIND_LABEL[kind] ?? kind);

  // ---------- status messages for assistive tech (WCAG 4.1.3): one polite live region
  let liveT = null;
  function announce(text) {
    const el = $("#live");
    if (!el) return;
    clearTimeout(liveT);
    el.textContent = "";
    liveT = setTimeout(() => { el.textContent = text; }, 50);
  }

  // ---------- tooltip (hover or focus; Escape hides it, WCAG 1.4.13)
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
      const box = evt.target?.getBoundingClientRect ? evt.target.getBoundingClientRect() : null;
      const x = evt.clientX ?? (box ? box.left + box.width / 2 : 20);
      const y = evt.clientY ?? (box ? box.top : 20);
      t.style.left = Math.max(6, Math.min(window.innerWidth - w - 6, x + 14)) + "px";
      t.style.top = Math.max(6, y - ht - 12) + "px";
    },
    hide() { tipEl().style.display = "none"; },
  };

  // ---------- external links: only http(s) (a "javascript:" or "data:" URL from a feed would run code when clicked),
  // always in a new tab without access to this page, and a page the link checker found gone is text, not a link
  function safeUrl(u) {
    try { const x = new URL(String(u || ""), location.href); return x.protocol === "https:" || x.protocol === "http:" ? x.href : null; }
    catch (e) { return null; }
  }
  function extLink(url, text, { dead = false, label } = {}) {
    const href = safeUrl(url);
    if (!href) return h("span", { text });
    if (dead) return h("span", {}, h("span", { text }), h("span", { class: "dead-link", text: " (original page not found)" }));
    return h("a", { href, target: "_blank", rel: "noopener noreferrer", text, "aria-label": `${label || text} (opens in a new tab)` });
  }

  // ---------- crime statistics: a claim that an official record (HHS, a state attorney general, an SEC 8-K) possibly matches.
  // `official` is [{dataset, record_name, record_date}] from /api/claims. A lead to check, never a confirmation.
  const OFFICIAL_LABEL = { "hhs-ocr-breaches": "HHS health-breach portal", "wa-ag-breaches": "Washington attorney general notice",
    "sec-8k-105": "SEC 8-K Item 1.05 filing" };
  function officialBadge(list) {
    if (!list || !list.length) return null;
    const text = list.map((o) => `${OFFICIAL_LABEL[o.dataset] || o.dataset}: ${o.record_name}${o.record_date ? ", " + fmt.date(o.record_date) : ""}`).join("; ");
    return h("span", { class: "tag official", title: `Possible match: ${text}. Check before relying on it.` },
      h("span", { text: "possible official record" }), h("span", { class: "sr-only", text: `: ${text}. A possible match, check before relying on it.` }));
  }

  // ---------- a scrolling box must be reachable by keyboard (WCAG 2.1.1): focusable, named, a region
  function scrollable(el, label) {
    if (!el || el.hasAttribute("tabindex")) return;
    el.setAttribute("tabindex", "0");
    el.setAttribute("role", "region");
    el.setAttribute("aria-label", `${label} (scrolls)`);
  }
  function markScrollables(root) {
    root.querySelectorAll(".scroll, .evlist").forEach((el) => {
      const sec = el.closest("section");
      const name = sec?.querySelector("h2")?.textContent?.trim() || "List";
      scrollable(el, name);
    });
  }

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
  // writes (the watchlist): JSON, so the server can tell them from cross-site form posts
  async function send(method, path, body) {
    const r = await fetch(`/api${path}`, { method, headers: { "Content-Type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) {
      const j = await r.json().catch(() => null);
      throw new Error((j && (typeof j.detail === "string" ? j.detail : j.detail?.[0]?.msg)) || `${r.status}`);
    }
    return r.status === 204 ? null : r.json();
  }
  // Bulk dumps (one group, 40+ claims on one day) in or out of every count: the reader's choice, kept on this
  // computer, sent with every API call that uses the window.
  const BULK_KEY = "cdash.bulk";
  const bulkExcluded = () => { try { return localStorage.getItem(BULK_KEY) === "exclude"; } catch (e) { return false; } };
  const setBulkExcluded = (on) => {
    try { if (on) localStorage.setItem(BULK_KEY, "exclude"); else localStorage.removeItem(BULK_KEY); } catch (e) { /* private mode */ }
    lastKey = ""; render();
  };
  const win = () => ({ start: state.start, end: state.end, ...(bulkExcluded() ? { bulk: "exclude" } : {}) });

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
    $("#window-span").textContent = `${fmt.date(state.start)} to ${fmt.date(state.end)}, ${fmt.plural(fmt.days(state.start, state.end), "day")}`;
    // bulk dumps left out: say so on every page, with the way back
    let bn = $("#bulk-note");
    if (bulkExcluded()) {
      if (!bn) { bn = h("p", { class: "bulk-note", id: "bulk-note", role: "status" }); $(".window-row").appendChild(bn); }
      bn.replaceChildren("Claims from bulk dumps are left out. ",
        h("button", { class: "linklike", type: "button", text: "Count them again", onclick: () => setBulkExcluded(false) }));
    } else if (bn) bn.remove();
    // the time bar itself: shown where the window's shape matters, folded away on Graph and Sources (the presets and
    // dates stay); the reader's choice per page wins
    const sec = $("section.window");
    let pref = null;
    try { pref = localStorage.getItem(`cdash.timebar.${state.page}`); } catch (e) { /* private mode */ }
    const folded = pref ? pref === "hide" : ["graph", "sources", "crime"].includes(state.page);
    sec.classList.toggle("folded", folded);
    let tg = $("#timebar-toggle");
    if (!tg) {
      tg = h("button", { class: "linklike timebar-toggle", id: "timebar-toggle", type: "button", "aria-controls": "timebar",
        onclick: () => {
          const now = !sec.classList.contains("folded");
          try { localStorage.setItem(`cdash.timebar.${state.page}`, now ? "hide" : "show"); } catch (e) { /* private mode */ }
          drawWindowControls();
          if (!now) Timebar.redraw();
        } });
      $(".window-row").appendChild(tg);
    }
    tg.textContent = folded ? "Show the time bar" : "Hide the time bar";
    tg.setAttribute("aria-expanded", String(!folded));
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

  // ---------- page entrance: fade the new page in when the page itself changes (not on resize/window)
  let lastView = "";
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)");
  function playEnter(main) {
    if (reduceMotion.matches) return;         // the CSS disables the animation too; skip so the class never lingers
    main.classList.remove("enter");
    void main.offsetWidth;                    // restart the animation if it is already running
    main.classList.add("enter");
  }

  // ---------- site chrome that follows the route (promo strip, "More to explore" cards): each registers a hook here
  const renderHooks = [];
  const onRender = (fn) => { renderHooks.push(fn); };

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
    document.title = `${PAGE_TITLE[state.page] || "Overview"} · Cybercrime Visualization`;
    drawWindowControls();
    for (const fn of renderHooks) { try { fn(state); } catch (e) { console.error(e); } }
    Timebar.setMode(state.page === "news" ? "news" : "claims");   // News draws news volume, the rest draw claims
    Timebar.update(state.start, state.end);
    const key = JSON.stringify([state.page, state.rest, state.params]);
    if (key === lastKey) return;
    lastKey = key;
    ctrl?.abort();
    ctrl = new AbortController();
    const page = pages[state.page] || pages.overview;
    const main = $("#main");
    main.setAttribute("aria-busy", "true");
    announce(`Loading ${PAGE_TITLE[state.page] || "overview"}…`);
    document.body.classList.add("loading");
    const view = JSON.stringify([state.page, state.rest]);
    // another page (not just another window or filter): start at its top, not at the old page's scroll position
    if (view !== lastView && lastView) window.scrollTo({ top: 0, behavior: "auto" });
    try {
      await page.render(main, state, ctrl.signal);
      renderFailed = false;
      markScrollables(main);
      if (view !== lastView) { lastView = view; playEnter(main); }
      announce(`${PAGE_TITLE[state.page] || "Overview"} loaded, ${$("#window-span").textContent}.`);
    } catch (e) {
      if (e.name !== "AbortError") {
        const missing = /^404\b/.test(e.message || "");
        renderFailed = !missing;                  // pollMeta re-renders when the server answers again
        main.replaceChildren(h("h1", { class: "lede", text: missing ? "Nothing here." : "This view could not load." }),
          h("p", { class: "sub", text: missing
            ? "This item isn't in the data (it may have been merged with another, or the link is old). Search for it above, or go back."
            : `${e.message}. Check that the server is running (start.bat); this page loads by itself once it answers.` }));
        announce(missing ? "Nothing here." : "This view could not load.");
        console.error(e);
      }
    } finally {
      main.setAttribute("aria-busy", "false");
      document.body.classList.remove("loading");
    }
  }

  // ---------- global search: a combobox with a listbox of links (arrow keys move, Enter opens, Escape closes)
  function wireSearch() {
    const input = $("#find"), box = $("#find-results");
    let t = null, seq = 0, active = -1;
    const options = () => [...box.querySelectorAll('[role="option"]')];
    const close = () => { box.classList.add("hidden"); input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); active = -1; };
    const open = () => { box.classList.remove("hidden"); input.setAttribute("aria-expanded", "true"); };
    const mark = (i) => {
      const opts = options();
      opts.forEach((o, j) => o.setAttribute("aria-selected", String(j === i)));
      active = i;
      if (i >= 0) { input.setAttribute("aria-activedescendant", opts[i].id); opts[i].scrollIntoView({ block: "nearest" }); }
      else input.removeAttribute("aria-activedescendant");
    };
    input.addEventListener("input", () => {
      clearTimeout(t);
      const q = input.value.trim();
      if (q.length < 2) { close(); return; }
      t = setTimeout(async () => {
        const my = ++seq;
        const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`).then((r) => r.json()).catch(() => null);
        if (!res || my !== seq) return;
        box.replaceChildren();
        let n = 0;
        const opt = (link, ...kids) => h("a", { href: link, role: "option", id: `find-opt-${n++}`, "aria-selected": "false", onclick: close }, ...kids);
        if (res.stories?.length) box.appendChild(h("div", { class: "grp", text: "News stories" }));
        for (const st of (res.stories || []).slice(0, 6)) {
          box.appendChild(opt(href("news", st.id), kindChip("report", ""), h("span", { text: st.title }),
            h("span", { class: "muted", text: `${fmt.date(st.first_seen)}, ${fmt.plural(st.outlets, "outlet")}` })));
        }
        if (res.entities.length) box.appendChild(h("div", { class: "grp", text: "In the graph" }));
        for (const e of res.entities.slice(0, 14)) {
          const link = ["actor", "group"].includes(e.kind) ? href("actors", e.id) : href("graph", "", { node: e.id });
          box.appendChild(opt(link, kindChip(e.kind, ""), h("span", { text: e.label }), h("span", { class: "muted", text: KIND_LABEL[e.kind] || e.kind })));
        }
        if (res.claims.length) box.appendChild(h("div", { class: "grp", text: `Leak-site claims (${fmt.int(res.claims_total)})` }));
        for (const c of res.claims.slice(0, 8)) {
          box.appendChild(opt(href("actors", c.actor), kindChip("victim", ""), h("span", { text: c.victim }), h("span", { class: "muted", text: `${c.actor_name}, ${fmt.date(c.date)}` })));
        }
        if (!n) box.appendChild(h("div", { class: "grp", text: "Nothing matches. Try a group name, a CVE or part of an address." }));
        open();
        mark(-1);
        announce(n ? `${n} results. Use the arrow keys to choose one.` : "No results.");
      }, 220);
    });
    input.addEventListener("keydown", (e) => {
      const opts = options();
      if (e.key === "Escape") { close(); return; }
      if (box.classList.contains("hidden") || !opts.length) return;
      if (e.key === "ArrowDown") { e.preventDefault(); mark((active + 1) % opts.length); }
      else if (e.key === "ArrowUp") { e.preventDefault(); mark((active - 1 + opts.length) % opts.length); }
      else if (e.key === "Home") { e.preventDefault(); mark(0); }
      else if (e.key === "End") { e.preventDefault(); mark(opts.length - 1); }
      else if (e.key === "Enter" && active >= 0) {
        e.preventDefault();
        const el = opts[active];                 // read it first: the click closes the list and resets `active`
        el.click(); location.hash = el.getAttribute("href");
      }
    });
    input.addEventListener("focus", () => { if (box.children.length && input.value.trim().length >= 2) open(); });
    document.addEventListener("click", (e) => { if (!e.target.closest(".find")) close(); });
  }

  // The window can reach the newest data of any kind: news read today extends past the last leak-site claim.
  function widen(m) {
    const nl = m.news?.last;
    if (nl && m.last && nl > m.last && nl <= (m.today || nl)) m.last = nl;
    if (!m.first && m.news?.first) m.first = m.news.first;
    return m;
  }

  // ---------- freshness: the header line, and a notice when the database changed underneath us
  let pending = null;          // meta of the newer data, until the user asks to see it
  function describeFresh(m) {
    const parts = [`Data to ${fmt.date(m.last)}`, `${fmt.int(m.claims)} claims`];
    if (m.news?.stories) parts.push(`${fmt.int(m.news.stories)} news stories to ${fmt.date(m.news.last)}`);
    if (m.news?.bootstrap === "running") parts.push("preparing news clusters…");
    const ago = fmt.ago(m.updated_at);
    if (ago) parts.push(`updated ${ago}`);
    const r = m.refresh;
    let dot = "";
    if (r && r.heartbeat) {
      const alive = r.running && (Date.now() - Date.parse(r.heartbeat)) < 5 * 60e3;
      if (alive) {
        dot = "on";
        const every = r.posts?.every_s;
        parts.push(every ? `live refresh every ${every >= 3600 ? `${Math.round(every / 3600)} h` : every >= 60 ? `${Math.round(every / 60)} min` : `${every} s`}` : "live refresh on");
        if (r.full?.phase === "running") parts.push("full rebuild running");
      } else {
        dot = "off";
        parts.push("live refresh stopped");
      }
    }
    // source health: a live crawler that went quiet, feeds that fail (details on the Sources page)
    const hl = m.health || {};
    const quiet = (hl.crawlers || []).filter((c) => c.live && c.status === "quiet");
    for (const c of quiet) {
      parts.push(c.last ? `${c.crawler}: nothing new for ${fmt.plural(c.days_silent, "day")}` : `${c.crawler}: no posts yet`);
      if (dot !== "off") dot = "warn";
    }
    if ((hl.feeds_failed || []).length) parts.push(`${fmt.plural(hl.feeds_failed.length, "news feed")} failing`);
    return { text: parts.join(" · "), dot };
  }
  function paintFresh(m) {
    if (!$("#fresh-text")) return;
    const { text, dot } = describeFresh(m);
    $("#fresh-text").textContent = text;
    $("#fresh .dot").className = `dot ${dot}`;
  }
  // /api/meta, told apart: null = no answer at all (server stopped), "busy" = it answered with an error (usually a
  // long write in progress), else the metadata.
  async function fetchMeta() {
    try {
      const r = await fetch("/api/meta", { cache: "no-store" });
      if (r.ok) return widen(await r.json());
      if (r.status === 503) {                    // a setup problem the server can describe (e.g. no database)
        const j = await r.json().catch(() => null);
        if (j && j.problem) return { problem: j.detail };
      }
      return "busy";
    } catch (e) { return null; }
  }
  async function pollMeta() {
    const m = await fetchMeta();
    if (m && m.problem) { if ($("#fresh-text")) { $("#fresh-text").textContent = m.problem; $("#fresh .dot").className = "dot off"; } return; }
    if (m === "busy") { if ($("#fresh-text")) $("#fresh-text").textContent = "The local server is busy updating data; retrying…"; return; }
    if (!m) {
      serverDown = true;
      if ($("#fresh-text")) { $("#fresh-text").textContent = "The local server is not answering. Is start.bat still running?"; $("#fresh .dot").className = "dot off"; }
      clearTimeout(retryTimer); retryTimer = setTimeout(pollMeta, 5000);   // look again soon, not in a minute
      return;
    }
    // back after an outage, or a page that failed to load: load it again without waiting for a manual reload
    if (serverDown || renderFailed) { serverDown = false; renderFailed = false; lastKey = ""; render(); }
    checkWatchlist();
    if (m.data_version !== meta.data_version) {
      pending = m;
      const more = m.claims - meta.claims;
      $("#notice-text").textContent = more > 0 ? `${fmt.plural(more, "new claim")} arrived since this page loaded.` : "The database was updated since this page loaded.";
      $("#notice").classList.remove("hidden");
    }
    paintFresh(pending || m);
  }
  // ---------- watchlist alerts: new matches since the reader last looked (counts kept on this computer)
  const SEEN_KEY = "cdash.watch.seen";
  const readSeen = () => { try { return JSON.parse(localStorage.getItem(SEEN_KEY) || "{}"); } catch (e) { return {}; } };
  const writeSeen = (v) => { try { localStorage.setItem(SEEN_KEY, JSON.stringify(v)); } catch (e) { /* private mode */ } };
  let watchNew = 0;
  async function checkWatchlist() {
    let terms;
    try { terms = (await api("/watchlist")).terms || []; } catch (e) { return; }
    const seen = readSeen();
    const fresh = [];
    for (const t of terms) {
      const k = `${t.kind}:${t.term}`, now = (t.claims_all || 0) + (t.news_all || 0);
      if (!(k in seen)) { seen[k] = now; continue; }                  // a new term starts from what it has today
      if (now > seen[k]) fresh.push({ term: t.term, more: now - seen[k] });
    }
    writeSeen(seen);
    const total = fresh.reduce((a, f) => a + f.more, 0);
    const link = document.querySelector('nav.pages a[data-page="watchlist"]');
    if (link) {
      let b = link.querySelector(".nav-badge");
      if (total && state.page !== "watchlist") {
        if (!b) { b = h("span", { class: "nav-badge" }); link.appendChild(b); }
        b.textContent = fmt.int(total);
        b.setAttribute("aria-label", `${fmt.plural(total, "new match", "new matches")}`);
      } else if (b) b.remove();
    }
    if (total > watchNew && state.page !== "watchlist" && "Notification" in window && Notification.permission === "granted") {
      try {
        new Notification("Cybercrime dashboard: watchlist", { body: fresh.map((f) => `${f.term}: ${fmt.plural(f.more, "new match", "new matches")}`).join("\n"), tag: "watchlist" });
      } catch (e) { /* some browsers only notify from a service worker */ }
    }
    watchNew = total;
  }
  // the Watchlist page calls this when shown: what is on screen now counts as seen
  async function markWatchSeen() {
    let terms;
    try { terms = (await api("/watchlist")).terms || []; } catch (e) { return; }
    writeSeen(Object.fromEntries(terms.map((t) => [`${t.kind}:${t.term}`, (t.claims_all || 0) + (t.news_all || 0)])));
    watchNew = 0;
    document.querySelector('nav.pages a[data-page="watchlist"] .nav-badge')?.remove();
  }

  function wireNotice() {
    if (!$("#notice-apply")) return;           // an older index.html without the notice bar
    $("#notice-apply").addEventListener("click", async () => {
      if (!pending) return;
      meta = pending; pending = null;
      $("#notice").classList.add("hidden");
      await Timebar.init($("#timebar"), meta);
      lastKey = ""; render();
      announce("Showing the new data.");
    });
    $("#notice-dismiss").addEventListener("click", () => $("#notice").classList.add("hidden"));
  }

  async function start() {
    const yr = $("#foot-year");
    if (yr) yr.textContent = String(new Date().getFullYear());
    wireSearch();
    wireNotice();
    $("#dlg-close")?.addEventListener("click", () => $("#dlg").close());
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") tip.hide(); });
    ["#d-start", "#d-end"].forEach((sel) => $(sel).addEventListener("change", () => {
      const s = $("#d-start").value, e = $("#d-end").value, bad = s && e && s > e;
      $("#d-end").setCustomValidity(bad ? "The end date is before the start date." : "");
      $("#d-end").setAttribute("aria-invalid", String(!!bad));
      $("#d-err").textContent = bad ? "The end date is before the start date. Choose an end date on or after the start date." : "";
      if (s && e && !bad) setWindow(s, e);
    }));
    // The server can be slow to answer for a minute after an upgrade (it prepares the news clusters), so keep trying
    // for about two minutes before saying it is down.
    for (let i = 0; i < 40; i++) {
      const m = await fetchMeta();
      if (m && m.problem) {
        $("#main").replaceChildren(h("h1", { class: "lede", text: "The database isn't available." }), h("p", { class: "sub", text: m.problem }));
        if ($("#fresh-text")) { $("#fresh-text").textContent = "No database."; $("#fresh .dot").className = "dot off"; }
        return;
      }
      if (m && m !== "busy" && !m.first) {        // answered, but there is no data to show (e.g. an empty database)
        $("#main").replaceChildren(h("h1", { class: "lede", text: "The database has no data yet." }),
          h("p", { class: "sub", text: "The server is running but found no leak-site claims to show. Close this window's server (Ctrl+C) and run start.bat again: it builds the database from the bundled datasets when it is missing or empty." }));
        if ($("#fresh-text")) { $("#fresh-text").textContent = "No data in the database."; $("#fresh .dot").className = "dot off"; }
        return;
      }
      if (m && m !== "busy") { meta = m; break; }
      const busy = m === "busy";
      if ($("#fresh-text")) $("#fresh-text").textContent = busy ? "The local server is preparing data…" : "Waiting for the local server…";
      if (i === 0) $("#main").replaceChildren(h("h1", { class: "lede", text: busy ? "Preparing the data…" : "Connecting to the local server…" }),
        h("p", { class: "sub", text: busy ? "The first start after an update takes up to a minute while the news clusters are built." : "If this doesn't change, start it with start.bat (Windows) or start.sh." }));
      await new Promise((res) => setTimeout(res, 3000));
    }
    if (!meta) {
      $("#main").replaceChildren(h("h1", { class: "lede", text: "The local server isn't answering." }),
        h("p", { class: "sub", text: "Start it with start.bat (Windows) or start.sh, then reload this page. If its window shows an error, the last lines of backend\\setup.log or of that window say what went wrong." }));
      if ($("#fresh-text")) $("#fresh-text").textContent = "The local server is not answering.";
      return;
    }
    paintFresh(meta);
    await Timebar.init($("#timebar"), meta);
    window.addEventListener("hashchange", render);
    let rt = null;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { lastKey = ""; render(); Timebar.redraw(); placeNavIndicator(false); }, 200); });
    document.fonts?.ready.then(() => placeNavIndicator(false));   // tab widths change once the web font loads
    $("#main").addEventListener("animationend", (e) => { if (e.target.id === "main") e.target.classList.remove("enter"); });
    setInterval(pollMeta, 60e3);
    checkWatchlist();
    render();
  }

  return { h, $, fmt, tip, api, win, go, href, setWindow, setParam, pages, state, start, kindChip, KIND_LABEL, head, announce, scrollable, safeUrl, extLink, send, textSources, officialBadge, OFFICIAL_LABEL,
    bulkExcluded, setBulkExcluded, markWatchSeen, onRender, PAGE_TITLE,
    get meta() { return meta; }, rerender: () => { lastKey = ""; render(); } };
})();
