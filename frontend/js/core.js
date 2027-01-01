// Core: routing (#/page/rest?start=&end=&...), the shared time window, API access, formatting, tooltip,
// search, and the freshness line that watches /api/meta for new data. One colour theme: light.
// Every page renders against the same window; changing it re-renders the page.
const App = (() => {
  const state = { page: "overview", rest: "", params: {}, start: null, end: null };
  const pages = {};
  // A published, read-only copy (the server marks the page; backend/app/public.py): no watchlist, no refresh, nothing to
  // set up. What is only true of a dashboard on your own computer is taken out of the page, not hidden.
  const isPublic = document.documentElement.dataset.public === "1";
  const SERVER = isPublic ? "The server" : "The local server";
  if (isPublic) {
    document.querySelectorAll("[data-private]").forEach((el) => el.remove());
    document.querySelectorAll("[data-public-text]").forEach((el) => { el.textContent = el.dataset.publicText; });
    // a busy public server answers 503 at once (public.Work): ask twice more before a page says it could not load
    const ask = window.fetch.bind(window);
    window.fetch = async (url, options) => {
      let r = await ask(url, options);
      for (let i = 1; i <= 2 && r.status === 503; i++) {
        await new Promise((res) => setTimeout(res, 1000 * i + Math.random() * 1000));
        r = await ask(url, options);
      }
      return r;
    };
  }
  const PAGE_TITLE = { overview: "Overview", news: "News & clusters", watchlist: "Watchlist", timeline: "Timeline", graph: "Graph", actors: "Actors", crime: "Crime statistics", sources: "Sources & pipeline", compare: "Compare", glossary: "Glossary" };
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

  // Every page starts the same way: the headline (the page's h1), then an optional sentence. No eyebrow line.
  function head(main, lede, sub, { wide = true } = {}) {
    main.append(h("h1", { class: `lede${wide ? " lede-wide" : ""}`, text: lede }));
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
  // Hover intent (App.motion.hoverIntent): the first tooltip waits 90ms of the pointer resting on a target, so crossing a chart
  // doesn't flicker; once one has been visible, the next target within 300ms shows at once; hiding waits 120ms and is
  // cancelled by entering another target. Keyboard focus and touch show immediately. The tooltip is only a view of the
  // target (its text is also its aria-label), so nothing assistive is delayed.
  const tipEl = () => $("#tip");
  let tipHover = null;
  const tipIntent = () => tipHover || (tipHover = App.motion.hoverIntent({ show: (a) => paintTip(...a), hide: () => { tipEl().style.display = "none"; } }));
  const tip = {
    show(evt, title, value, rows) {
      // the event is read later (after the delay), so keep what is needed from it now
      const box = evt.target?.getBoundingClientRect ? evt.target.getBoundingClientRect() : null;
      const snap = { clientX: evt.clientX, clientY: evt.clientY, box };
      const immediate = /^(focus|focusin)$/.test(evt.type) || evt.pointerType === "touch" || evt.type === "touchstart";
      tipIntent().enter(evt.currentTarget || evt.target, [snap, title, value, rows], immediate);
    },
    hide() { tipIntent().leave(); },
    hideNow() { tipIntent().hideNow(); },
  };
  function paintTip(evt, title, value, rows) {
    const t = tipEl();
    t.replaceChildren();
    if (title) t.appendChild(h("div", { class: "t", text: title }));
    if (value != null) t.appendChild(h("div", { class: "v", text: value }));
    for (const r of rows || []) {
      t.appendChild(h("div", { class: "row" }, r.color ? h("span", { class: "key", style: { background: r.color } }) : null,
        h("span", { text: r.text })));
    }
    t.style.display = "block";
    const w = t.offsetWidth, ht = t.offsetHeight, box = evt.box;
    const x = evt.clientX ?? (box ? box.left + box.width / 2 : 20);
    const y = evt.clientY ?? (box ? box.top : 20);
    t.style.left = Math.max(6, Math.min(window.innerWidth - w - 6, x + 14)) + "px";
    t.style.top = Math.max(6, y - ht - 12) + "px";
  }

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
  const OFFICIAL_LABEL = { "hhs-ocr-breaches": "HHS health-breach portal", "wa-ag-breaches": "Washington attorney general notice", "ca-ag-breaches": "California attorney general notice",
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
    root.querySelectorAll(".tablewrap, .subnav").forEach(watchEdges);
    root.querySelectorAll(".subnav").forEach((row) => revealIn(row, row.querySelector('[aria-current="page"]')));
  }

  // Signifier for a row that scrolls sideways: an edge fades on each side where more is hidden (.more-left / .more-right,
  // toggled on scroll, resize and content change; the fade itself is CSS)
  const watched = new WeakSet();
  function watchEdges(el) {
    if (!el || watched.has(el)) return;
    watched.add(el);
    el.classList.add("edge");
    const upd = () => {
      const room = el.scrollWidth - el.clientWidth;
      el.classList.toggle("more-left", room > 8 && el.scrollLeft > 2);
      el.classList.toggle("more-right", room > 8 && el.scrollLeft < room - 2);
    };
    el.addEventListener("scroll", upd, { passive: true });
    new ResizeObserver(upd).observe(el);
    new MutationObserver(upd).observe(el, { childList: true });
    upd();
  }
  // bring one item of a horizontal row into view by scrolling only that row (never the page), with 14px of air before it
  function revealIn(row, el) {
    if (!row || !el || row.scrollWidth <= row.clientWidth + 2) return;
    const pad = 14, left = el.offsetLeft, right = left + el.offsetWidth;
    let to = row.scrollLeft;
    // aligned to its start (the row snaps there anyway, so the two never fight over where it should rest)
    if (left - pad < to || right + pad > to + row.clientWidth) to = left - pad;
    to = Math.max(0, Math.min(to, row.scrollWidth - row.clientWidth));
    if (Math.abs(to - row.scrollLeft) > 1) row.scrollTo({ left: to, behavior: App.motion.behavior() });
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
  // One address-bar parameter. By default it replaces the current history entry (typing in a search box must not fill the
  // Back button); { push: true } adds an entry, so Back undoes the change (a committed filter). withPush(fn) makes the first
  // setParam that really changes something inside fn a push (a filter change that sets several parameters is one step back).
  // The page is not drawn again (the caller already changed what is on screen), so the render key follows the address.
  let pushOnce = false;
  function setParam(k, v, opts) {
    const cur = parse();
    const p = { ...cur.params };
    if (v == null || v === "") delete p[k]; else p[k] = v;
    if (JSON.stringify(p) === JSON.stringify(cur.params)) return;
    const push = opts && opts.push !== undefined ? !!opts.push : pushOnce;
    if (push) pushOnce = false;
    history[push ? "pushState" : "replaceState"](null, "", `#/${cur.page}${cur.rest ? "/" + encodeURIComponent(cur.rest).replace(/%3A/g, ":") : ""}?${new URLSearchParams(p)}`);
    state.params = p;
    lastKey = JSON.stringify([state.page, state.rest, p]);
  }
  function withPush(fn) {
    pushOnce = true;
    try { return fn(); } finally { pushOnce = false; }
  }

  // ---------- API
  // `job` is the running render's tracker (workcard.js): it counts requests asked and answered, nothing else. Calls made
  // outside a render (the watchlist check) pass track: false so they never show up as page work.
  let job = null;
  async function api(path, params, { track = true } = {}) {
    const p = Object.fromEntries(Object.entries(params || {}).filter(([, v]) => v != null && v !== "" && !Array.isArray(v)));
    const qs = new URLSearchParams(p);
    for (const [k, v] of Object.entries(params || {})) if (Array.isArray(v)) v.forEach((x) => qs.append(k, x));
    const sig = ctrl?.signal;
    if (sig?.aborted) throw new DOMException("Aborted", "AbortError");
    const mine = track ? job : null;
    mine?.req();
    const r = await fetch(`/api${path}${qs.toString() ? "?" + qs : ""}`, { signal: sig });
    mine?.res();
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
    // poka-yoke: a preset never reaches outside the data, and one with no data in it is not offered
    return list.map(([l, s, e]) => [l, s < first ? first : s, e > last ? last : e]).filter(([, s, e]) => s <= e);
  }
  const DEFAULT_PRESET = "12 months";
  const defaultWindow = () => presets().find((x) => x[0] === DEFAULT_PRESET) || presets()[0];
  const spanText = (s, e) => `${fmt.date(s)} to ${fmt.date(e)}, ${fmt.plural(fmt.days(s, e), "day")}`;
  const windowText = () => { const el = $("#window-span"); return el.dataset.real || el.textContent; };
  // the label while a preset is hovered or a window glides, without touching the real text
  function ghostLabel(text) {
    const el = $("#window-span");
    if (!el.dataset.real) el.dataset.real = el.textContent;
    el.textContent = text;
    el.classList.add("ghost");
  }
  function realLabel() {
    const el = $("#window-span");
    if (el.dataset.real) { el.textContent = el.dataset.real; delete el.dataset.real; }
    el.classList.remove("ghost");
  }
  // the preview of a preset goes after the current window text, in its own muted span: the "from" state stays readable
  const previewLabel = (text) => { const g = $("#window-ghost"); if (g) g.textContent = text ? ` ${text}` : ""; };
  // feedforward: hovering or focusing a preset shows what it would do (a dashed outline on the time bar, the dates in the label)
  const presetHint = () => presetHint.i || (presetHint.i = App.motion.hoverIntent({
    show: ([s, e]) => { Timebar.ghost(s, e); previewLabel(`Preview: ${fmt.date(s)} to ${fmt.date(e)} (${fmt.plural(fmt.days(s, e), "day")})`); },
    hide: () => { Timebar.ghost(null); previewLabel(""); } }));
  function drawWindowControls() {
    const box = $("#presets");
    presetHint().hideNow();
    box.replaceChildren(...presets().map(([label, s, e]) => {
      const current = s === state.start && e === state.end;
      const enter = (now) => { if (!current) presetHint().enter(label, [s, e], now); };
      return h("button", {
        type: "button", "aria-pressed": String(current), onclick: () => { presetHint().hideNow(); setWindow(s, e); }, text: label,
        onpointerenter: () => enter(false), onpointerleave: () => presetHint().leave(),
        onfocus: () => enter(true), onblur: () => presetHint().leave() });
    }));
    watchEdges(box);
    $("#d-start").value = state.start; $("#d-end").value = state.end;
    $("#d-start").min = $("#d-end").min = meta.first; $("#d-start").max = $("#d-end").max = meta.last;
    realLabel();
    $("#window-span").textContent = spanText(state.start, state.end);
    // bulk dumps left out: say so on every page, with the switch that counts them again (a switch: it takes effect at once)
    let bn = $("#bulk-note");
    if (bulkExcluded()) {
      if (!bn) {
        bulkSw = App.switch({ label: "Count bulk dumps", checked: false, id: "bulk-switch", describedBy: "bulk-note-text",
          onchange: (on) => { if (on) { App.announce("Bulk dumps are counted again."); setBulkExcluded(false); } } });
        bn = h("p", { class: "bulk-note", id: "bulk-note" }, h("span", { id: "bulk-note-text", text: "Claims from bulk dumps are left out." }), bulkSw.el);
        $(".window-row").appendChild(bn);
      }
      bulkSw.set(false);
    } else if (bn) {
      const had = bn.contains(document.activeElement);
      bn.remove(); bulkSw = null;
      if (had) $("#timebar-toggle")?.focus({ preventScroll: true });   // the switch the reader used is gone: stay in the same row
    }
    // the time bar itself: shown where the window's shape matters, folded away on Graph, Sources and Crime (the presets and
    // dates stay); the reader's choice per page wins. A switch: shown / hidden.
    const sec = $("section.window");
    let pref = null;
    try { pref = localStorage.getItem(`cdash.timebar.${state.page}`); } catch (e) { /* private mode */ }
    const folded = pref ? pref === "hide" : ["graph", "sources", "crime"].includes(state.page);
    sec.classList.toggle("folded", folded);
    if (!barSw) {
      barSw = App.switch({ label: "Time bar", checked: !folded, id: "timebar-toggle",
        onchange: (shown) => {
          try { localStorage.setItem(`cdash.timebar.${state.page}`, shown ? "show" : "hide"); } catch (e) { /* private mode */ }
          drawWindowControls();
          if (shown) Timebar.redraw();
        } });
      barSw.el.classList.add("timebar-switch");
      barSw.el.querySelector("button")?.setAttribute("aria-controls", "timebar");
    }
    barSw.set(!folded);
    const row = $(".window-row");
    if (row.lastElementChild !== barSw.el) row.appendChild(barSw.el);   // the last item of the row, after the bulk note (moving it would drop focus)
  }
  let bulkSw = null, barSw = null;

  // ---------- menu marker: one pill that slides to the active page
  // Sidebar (column): a rose pill behind the whole active link (behind the active sub-page instead, when the Crime list is open
  // and the reader is on one of its tabs). Tab row (narrow screens): the dark pill of the segmented track. Collapsed rail: a
  // 44x40 square under the icon. Positions are measured with rects, so the nested list and the scrolled tab row both work.
  // Progressive enhancement: CSS marks the active page itself until nav gets .has-ind.
  let navInd = null;
  function placeNavIndicator(animate) {
    const nav = $("nav.pages");
    const cur = nav && (nav.querySelector(".nav-group.sub-on a.nsub[aria-current='true']") || nav.querySelector('a[aria-current="page"]'));
    if (!nav || !cur) return;
    if (!navInd) { navInd = h("span", { class: "nav-ind", "aria-hidden": "true" }); nav.appendChild(navInd); nav.classList.add("has-ind"); }
    navInd.classList.toggle("no-anim", !animate);
    const n = nav.getBoundingClientRect(), c = cur.getBoundingClientRect();
    const x = c.left - n.left + nav.scrollLeft - nav.clientLeft, y = c.top - n.top + nav.scrollTop - nav.clientTop;
    navInd.style.width = c.width + "px"; navInd.style.height = c.height + "px";
    navInd.style.transform = `translate(${x}px, ${y}px)`;
    if (!animate) void navInd.offsetWidth;   // commit the jump before transitions are re-enabled
    navInd.classList.remove("no-anim");
    revealIn(nav, cur);                      // narrow screens: the active tab is never left half cut off
  }

  let lastView = "";

  // ---------- site chrome that follows the route (promo strip, "More to explore" cards): each registers a hook here
  const renderHooks = [];
  const onRender = (fn) => { renderHooks.push(fn); };
  // ... and to the moment newer data is switched in (the reader pressed "Show"): the "What's new" strip refetches then
  const dataHooks = [];
  const onData = (fn) => { dataHooks.push(fn); };

  // ---------- "Nothing here.": an address that is no page, an unknown Crime tab, or an item that is not in the data. Never a
  // silent fallback to another page: say so, and offer the way on (the page list, the parent list, back).
  const NOT_FOUND_PAGES = [["overview", "Overview"], ["actors", "Actors"], ["crime", "Crime statistics"], ["sources", "Sources & pipeline"]];
  const PARENT_LIST = { actors: ["All actors", "actors"], news: ["All news stories", "news"], graph: ["The graph", "graph"], watchlist: ["The watchlist", "watchlist"] };
  function notFound(main, { page, item } = {}) {
    const links = [];
    const parent = item && PARENT_LIST[page];
    if (parent) links.push([parent[0], parent[1], ""]);
    for (const [id, label] of NOT_FOUND_PAGES) if (!(parent && parent[1] === id)) links.push([label, id, ""]);
    const back = h("button", { type: "button", class: "btn secondary", text: "Go back",
      onclick: () => { if (history.length > 1) history.back(); else go("overview"); } });
    main.replaceChildren(h("h1", { class: "lede", text: "Nothing here." }),
      h("p", { class: "sub", text: item
        ? "This item isn't in the data (it may have been merged with another, or the link is old). Search for it above, or choose a place to go."
        : "There is no page at this address. Choose a place to go, or go back." }),
      h("nav", { "aria-label": "Where to go" }, h("ul", { class: "nf-links", style: { display: "flex", flexWrap: "wrap", gap: "8px 20px", listStyle: "none", margin: "0 0 16px", padding: "0" } }, ...links.map(([label, id, rest]) => h("li", {}, h("a", { href: href(id, rest), text: label, style: { display: "inline-block", padding: "6px 0" } }))))),
      h("p", {}, back));
  }

  // ---------- render loop
  // Postel's law for the address bar: 2025-1-5, 2025/01/05 and 20250105 all mean 2025-01-05 (null when it is not a real date)
  function normDate(v) {
    const m = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(String(v || "").trim()) || /^(\d{4})(\d{2})(\d{2})$/.exec(String(v || "").trim());
    if (!m) return null;
    const iso = `${m[1]}-${m[2].padStart(2, "0")}-${m[3].padStart(2, "0")}`;
    const d = new Date(`${iso}T00:00:00Z`);
    return !isNaN(d) && d.toISOString().slice(0, 10) === iso ? iso : null;
  }
  async function render() {
    let r = parse();
    if (!meta) return;
    if (isPublic && r.page === "watchlist") {          // there is none: an old link lands on the Overview
      history.replaceState(null, "", `#/overview${location.hash.includes("?") ? location.hash.slice(location.hash.indexOf("?")) : ""}`);
      r = parse();
    }
    const start = normDate(r.params.start), end = normDate(r.params.end);
    if (!start || !end || start > end || start !== r.params.start || end !== r.params.end) {
      const [, s, e] = defaultWindow();
      setWindow(start && end ? (start < end ? start : end) : s, start && end ? (start < end ? end : start) : e);
      return;
    }
    Object.assign(state, r, { start, end });
    document.querySelectorAll("nav.pages a[data-page]").forEach((a) => a.setAttribute("aria-current", a.dataset.page === state.page ? "page" : "false"));
    document.body.dataset.page = state.page;                    // page-level CSS hooks (v18: Sources has no time window)
    if (App.nav) App.nav.sync(state);            // sidebar.js: the Crime sub-pages, their current one, and which row the pill sits on
    placeNavIndicator(!!navInd);
    const known = pages[state.page];
    const tabs = state.page === "crime" && known && Array.isArray(known.TABS) ? known.TABS : null;
    const unknown = !known || !!(tabs && state.rest && !tabs.some((t) => t[0] === state.rest));     // an unknown page or Crime tab
    document.title = `${unknown ? "Nothing here" : PAGE_TITLE[state.page] || "Overview"} – Cybercrime Visualization`;
    drawWindowControls();
    for (const fn of renderHooks) { try { fn(state); } catch (e) { console.error(e); } }
    Timebar.setMode(state.page === "news" ? "news" : "claims");   // News draws news volume, the rest draw claims
    Timebar.update(state.start, state.end);
    const key = JSON.stringify([state.page, state.rest, state.params]);
    if (key === lastKey) return;
    lastKey = key;
    ctrl?.abort();
    ctrl = new AbortController();
    const page = known;
    const main = $("#main");
    const view = JSON.stringify([state.page, state.rest]);
    const fresh = view !== lastView;                   // another page (or sub-tab, or detail), not just another window or filter
    const title = unknown ? "Nothing here" : PAGE_TITLE[state.page] || "Overview";
    main.setAttribute("aria-busy", "true");            // for assistive tech this is immediate; it costs nothing to look at
    announce(`Loading ${title}…`);
    // object constancy: when the same view is drawn again for a new window or filter, remember where its keyed pieces are
    // (bars, KPI numbers) so they can glide to their new places instead of blinking out and back in
    App.motion.flip.cancel();
    const snap = !fresh && lastView ? App.motion.flip.snapshot(main) : null;
    if (fresh) tip.hideNow();
    const mine = App.loading.start({ title, fresh });  // dims after 400ms, work card after 1s; a quick render shows neither
    job = mine;
    // another page (not just another window or filter): start at its top, not at the old page's scroll position
    if (fresh && lastView) window.scrollTo({ top: 0, behavior: "auto" });
    let ok = false;
    try {
      if (unknown) notFound(main, { page: state.page });
      else await page.render(main, state, ctrl.signal);
      ok = true;
      renderFailed = false;
      markScrollables(main);
      if (fresh) lastView = view;
      else App.motion.flip.play(main, snap);
      announce(unknown ? "Nothing here." : `${title} loaded, ${windowText()}.`);
    } catch (e) {
      if (e.name !== "AbortError") {
        const missing = /^404\b/.test(e.message || "");
        renderFailed = !missing;                  // pollMeta re-renders when the server answers again
        if (missing) notFound(main, { page: state.page, item: true });
        else main.replaceChildren(h("h1", { class: "lede", text: "This view could not load." }),
          h("p", { class: "sub", text: isPublic ? `${e.message}. This page loads by itself once the server answers.`
            : `${e.message}. Check that the server is running (start.bat); this page loads by itself once it answers.` }));
        announce(missing ? "Nothing here." : "This view could not load.");
        console.error(e);
      }
    } finally {
      if (job === mine) job = null;
      main.setAttribute("aria-busy", "false");
      mine.finish(ok);
      if (ctrl.signal.aborted === false) App.ctx.refresh();
    }
  }

  // ---------- global search: a combobox with a listbox (arrow keys move, Enter opens, Escape closes).
  // Works the way search works elsewhere: "/" or Ctrl/Cmd+K focuses it, Escape closes it and gives focus back. Empty and focused,
  // it lists what you did last time (recognition rather than recall) or a few things worth trying. What you type is
  // read liberally by the server (a defanged URL, "cve 2024 3400"), and the list says what it actually searched for.
  const RECENT_KEY = "search-recent", RECENT_MAX = 6;
  const recentRead = () => {
    try { const v = JSON.parse(localStorage.getItem(RECENT_KEY) || "[]"); return Array.isArray(v) ? v.filter((x) => x && typeof x.label === "string").slice(0, RECENT_MAX) : []; }
    catch (e) { return []; }
  };
  const recentWrite = (list) => { try { localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, RECENT_MAX))); } catch (e) { /* private mode */ } };
  const recentKey = (x) => (x.type === "q" ? `q:${x.label.toLowerCase()}` : `o:${x.to.page}/${x.to.rest}/${JSON.stringify(x.to.params || {})}`);
  function remember(item) { recentWrite([item, ...recentRead().filter((x) => recentKey(x) !== recentKey(item))]); }
  const examplesCache = new Map();
  async function examples() {
    const w = win(), k = `${w.start}|${w.end}`;
    if (examplesCache.has(k)) return examplesCache.get(k);
    const qs = new URLSearchParams(w).toString();
    const [top, kev] = await Promise.all([
      fetch(`/api/actors/top?limit=1&${qs}`).then((r) => r.json()).catch(() => null),
      fetch(`/api/crime/exploited?${qs}`).then((r) => r.json()).catch(() => null)]);
    const out = [];
    if (top && top[0]) out.push(top[0].name);
    if (kev && kev.recent && kev.recent[0]) out.push(kev.recent[0].cve);
    if (!out.some((x) => x.toLowerCase() === "lockbit")) out.push("LockBit");
    examplesCache.set(k, out);
    return out;
  }

  // Glossary terms whose name, id or alias is the query (case-insensitive, whole term, 3+ characters). Terms live in glossary.js.
  function glossaryMatches(q) {
    const ql = String(q || "").trim().toLowerCase();
    const terms = (App.glossary && App.glossary.TERMS) || [];
    if (ql.length < 3) return [];
    return terms.filter((t) => [t.term, t.id, ...(t.aliases || [])].some((x) => String(x).toLowerCase() === ql)).slice(0, 2);
  }

  function wireSearch() {
    const input = $("#find"), box = $("#find-results");
    let t = null, seq = 0, active = -1, opener = null;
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
    let n = 0;
    const optId = () => `find-opt-${n++}`;
    // a result: a link; opening it is remembered
    const opt = (to, kind, label, ...kids) => h("a", { href: href(to.page, to.rest, to.params), role: "option", id: optId(), "aria-selected": "false", "data-name": label.replace(/^Glossary: /, ""),
      onclick: () => { remember({ type: "o", label, kind, to }); close(); } }, ...kids);
    // a suggestion that fills the box and searches (a button: there is no page to go to)
    const sug = (q, ...kids) => h("button", { type: "button", role: "option", class: "sug", id: optId(), "aria-selected": "false", "data-q": q,
      onclick: () => { input.value = q; input.focus(); run(q); } }, ...kids);

    // a past query shows a small history clock (decorative); a result you opened keeps its kind chip
    const historyIcon = () => {
      const s = h("span", { class: "hist", "aria-hidden": "true" });
      s.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>';
      return s;
    };
    async function showEmpty() {
      const my = ++seq;
      n = 0;
      const recent = recentRead();
      box.replaceChildren();
      if (recent.length) {
        box.appendChild(h("div", { class: "grp", text: "Recent" }));
        for (const it of recent) {
          box.appendChild(it.type === "q" ? sug(it.label, historyIcon(), h("span", { text: it.label }))
            : opt(it.to, it.kind, it.label, kindChip(it.kind, ""), h("span", { text: it.label }), h("span", { class: "muted", text: KIND_LABEL[it.kind] || it.kind })));
        }
        box.appendChild(h("button", { type: "button", role: "option", class: "sug clear", id: optId(), "aria-selected": "false",
          onclick: () => { recentWrite([]); showEmpty(); input.focus(); } }, h("span", { text: "Clear recent searches" })));
      } else {
        const list = await examples();                    // the list opens once it has something to choose (a listbox needs options)
        if (my !== seq) return;
        box.appendChild(h("div", { class: "grp", text: "Try" }));
        box.appendChild(h("div", { class: "try" }, ...list.map((q) => sug(q, h("span", { text: q })))));
      }
      open(); mark(-1);
    }

    async function run(raw) {
      const q = raw.trim();
      if (q.length < 2) { q.length ? close() : showEmpty(); return; }
      const my = ++seq;
      const res = await fetch(`/api/search?q=${encodeURIComponent(q)}`).then((r) => r.json()).catch(() => null);
      if (!res || my !== seq || !res.entities) return;
      box.replaceChildren();
      n = 0;
      let count = 0;
      if (res.normalized) box.appendChild(h("div", { class: "grp norm", text: `Searching for ${res.normalized}` }));
      // Order: what the query names (an actor, CVE, wallet ...; the server puts exact matches first, then prefix matches), a
      // glossary term, leak-site claims whose victim matches, then news, then the other graph nodes (victims, news posts).
      // With victim names hidden, victim nodes and claims are left out, so a hidden name cannot be found by typing it.
      const hideVictims = !!(App.victimsHidden && App.victimsHidden());
      const graphOpt = (e) => {
        count++;
        const to = ["actor", "group"].includes(e.kind) ? { page: "actors", rest: e.id } : { page: "graph", rest: "", params: { node: e.id } };
        return opt(to, e.kind, e.label, kindChip(e.kind, ""), h("span", { text: e.label }), h("span", { class: "muted", text: KIND_LABEL[e.kind] || e.kind }));
      };
      const named = res.entities.filter((e) => e.kind !== "victim" && e.kind !== "report");
      const others = res.entities.filter((e) => e.kind === "report" || (e.kind === "victim" && !hideVictims));
      if (named.length) box.appendChild(h("div", { class: "grp", text: "In the graph" }));
      for (const e of named.slice(0, 10)) box.appendChild(graphOpt(e));
      // a glossary term (or alias) that matches the whole query, 3 characters or more
      const terms = glossaryMatches(q);
      if (terms.length) box.appendChild(h("div", { class: "grp", text: "Glossary" }));
      for (const t of terms) {
        count++;
        box.appendChild(opt({ page: "glossary", rest: "", params: { term: t.id } }, "glossary", `Glossary: ${t.term}`, h("span", { text: `Glossary: ${t.term}` })));
      }
      const claimHits = hideVictims ? [] : res.claims;
      if (claimHits.length) box.appendChild(h("div", { class: "grp", text: `Leak-site claims (${fmt.int(res.claims_total)})` }));
      for (const c of claimHits.slice(0, 8)) {
        count++;
        const vname = (App.victimName || String)(c.victim);
        box.appendChild(opt({ page: "actors", rest: c.actor }, "victim", vname, kindChip("victim", ""), h("span", { text: vname }), h("span", { class: "muted", text: `${c.actor_name}, ${fmt.date(c.date)}` })));
      }
      if (res.stories?.length) box.appendChild(h("div", { class: "grp", text: "News stories" }));
      for (const st of (res.stories || []).slice(0, 6)) {
        count++;
        box.appendChild(opt({ page: "news", rest: st.id }, "report", st.title, kindChip("report", ""), h("span", { text: st.title }),
          h("span", { class: "muted", text: `${fmt.date(st.first_seen)}, ${fmt.plural(st.outlets, "outlet")}` })));
      }
      if (others.length) box.appendChild(h("div", { class: "grp", text: "More in the graph" }));
      for (const e of others.slice(0, 6)) box.appendChild(graphOpt(e));
      if (!count) box.appendChild(h("div", { class: "grp", text: "Nothing matches. Try a group name, a CVE or part of an address." }));
      run.last = { q, found: count > 0 };
      open();
      mark(-1);
      announce(count ? `${count} results. Use the arrow keys to choose one.` : "No results.");
    }

    input.addEventListener("input", () => {
      clearTimeout(t);
      const q = input.value.trim();
      if (q.length < 2) { seq++; if (q.length) close(); else showEmpty(); return; }
      t = setTimeout(() => run(q), 220);
    });
    // a search counts as run when the reader commits to it: Enter, or leaving the box with results shown
    const commit = () => { const q = input.value.trim(); if (q.length >= 2 && run.last && run.last.q === q && run.last.found) remember({ type: "q", label: q }); };
    input.addEventListener("change", commit);
    // back to where the reader was before "/" took them here (or nowhere in particular)
    const giveBack = () => {
      const o = opener; opener = null;
      if (o && o.isConnected && o !== document.body && o !== input) o.focus(); else input.blur();
    };
    const nameKey = (x) => String(x || "").toLowerCase().replace(/[\s._-]+/g, "");
    async function openBest(q) {
      if (!run.last || run.last.q !== q) await run(q);              // typed and pressed Enter before the list arrived
      if (input.value.trim() !== q) return;                         // the reader kept typing
      const links = options().filter((o) => o.tagName === "A");
      const el = links.find((o) => nameKey(o.dataset.name) === nameKey(q)) || links[0];
      if (!el) return;                                              // nothing matches: the list already says so
      commit();
      el.click();
      location.hash = el.getAttribute("href");
    }
    input.addEventListener("keydown", (e) => {
      const opts = options();
      if (e.key === "Escape") { const shown = !box.classList.contains("hidden"); close(); if (opener || !shown) giveBack(); return; }
      if (e.key === "Enter" && active < 0) {
        // nothing highlighted: Enter opens the best result: the one named exactly as typed, else the first
        const q = input.value.trim();
        commit();
        if (q.length < 2) return;
        e.preventDefault();
        clearTimeout(t);
        openBest(q);
        return;
      }
      if (box.classList.contains("hidden") || !opts.length) {
        if (e.key === "ArrowDown" && !input.value.trim()) { e.preventDefault(); showEmpty(); }
        return;
      }
      if (e.key === "ArrowDown") { e.preventDefault(); mark((active + 1) % opts.length); }
      else if (e.key === "ArrowUp") { e.preventDefault(); mark((active - 1 + opts.length) % opts.length); }
      else if (e.key === "Home") { e.preventDefault(); mark(0); }
      else if (e.key === "End") { e.preventDefault(); mark(opts.length - 1); }
      else if (e.key === "Enter" && active >= 0) {
        e.preventDefault();
        const el = opts[active];                 // read it first: the click closes the list and resets `active`
        commit();
        el.click();
        if (el.tagName === "A") location.hash = el.getAttribute("href");
      }
    });
    const onEnter = () => { if (input.value.trim().length >= 2) { if (box.children.length) open(); } else if (box.classList.contains("hidden")) showEmpty(); };
    input.addEventListener("focus", onEnter);
    input.addEventListener("click", onEnter);          // closed with Escape, still focused: a click asks for it again
    document.addEventListener("click", (e) => { if (!e.target.closest(".find")) close(); });
    // "/" and Ctrl/Cmd+K: the shortcuts every search box has; ignored while typing somewhere, and the key is only taken when used
    document.addEventListener("keydown", (e) => {
      const slash = e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey;
      const k = (e.key === "k" || e.key === "K") && (e.ctrlKey || e.metaKey) && !e.altKey;
      if (!slash && !k) return;
      const el = e.target;
      if (el && el.closest && el.closest("input, textarea, select, [contenteditable=''], [contenteditable='true']")) return;
      if (document.querySelector("dialog[open]")) return;
      e.preventDefault();
      opener = document.activeElement;
      input.focus();
      input.select();
    });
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
    const parts = [`Data runs to ${fmt.date(m.last)}`, `${fmt.int(m.claims)} claims are loaded`];
    if (m.news?.stories) parts.push(`${fmt.int(m.news.stories)} news stories run to ${fmt.date(m.news.last)}`);
    if (m.news?.bootstrap === "running") parts.push("Preparing news clusters");
    if (isPublic) return { text: parts.concat(`This is a published copy, built ${fmt.date(m.built)}`).join(". ") + ".", state: "" };
    const ago = fmt.ago(m.updated_at);
    if (ago) parts.push(`Updated ${ago}`);
    const r = m.refresh;
    let state = "";
    if (r && r.heartbeat) {
      const alive = r.running && (Date.now() - Date.parse(r.heartbeat)) < 5 * 60e3;
      if (alive) {
        state = "on";
        const every = r.posts?.every_s;
        parts.push(every ? `Live refresh runs every ${every >= 3600 ? `${Math.round(every / 3600)} h` : every >= 60 ? `${Math.round(every / 60)} min` : `${every} s`}` : "Live refresh is on");
        if (r.full?.phase === "running") parts.push("Full rebuild running");
      } else {
        state = "off";
        parts.push("Not updating: the live refresh stopped");
      }
    }
    // source health: a live crawler that went quiet, feeds that fail (details on the Sources page)
    const hl = m.health || {};
    const quiet = (hl.crawlers || []).filter((c) => c.live && c.status === "quiet");
    for (const c of quiet) {
      parts.push(c.last ? `${c.crawler} has had nothing new for ${fmt.plural(c.days_silent, "day")}` : `${c.crawler} has no posts yet`);
      if (state !== "off") state = "warn";
    }
    if ((hl.feeds_failed || []).length) parts.push(`${fmt.plural(hl.feeds_failed.length, "news feed")} failing`);
    return { text: parts.join(". ") + ".", state };
  }
  // no dot: the words carry the meaning; a problem state is set heavier on the rail
  function setFreshState(state) { const f = $("#fresh"); if (f) f.dataset.state = state || ""; }
  function paintFresh(m) {
    if (!$("#fresh-text")) return;
    const { text, state } = describeFresh(m);
    $("#fresh-text").textContent = text;
    setFreshState(state);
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
    if (m && m.problem) { if ($("#fresh-text")) { $("#fresh-text").textContent = m.problem; setFreshState("off"); } return; }
    if (m === "busy") { if ($("#fresh-text")) $("#fresh-text").textContent = isPublic ? "The server is busy; retrying." : "The local server is busy updating data; retrying."; return; }
    if (!m) {
      serverDown = true;
      if ($("#fresh-text")) { $("#fresh-text").textContent = isPublic ? "The server is not answering." : "The local server is not answering. Is start.bat still running?"; setFreshState("off"); }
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
      // the same news goes to the notifications panel (notify.js); its action is the same "show the new data"
      if (App.Notify) App.Notify.setData({ id: `data:${m.data_version}`, more, since: loadedAt, apply: applyPending });
    }
    paintFresh(pending || m);
  }
  // ---------- watchlist alerts: new matches since the reader last looked (counts kept on this computer)
  const SEEN_KEY = "cdash.watch.seen";
  const readSeen = () => { try { return JSON.parse(localStorage.getItem(SEEN_KEY) || "{}"); } catch (e) { return {}; } };
  const writeSeen = (v) => { try { localStorage.setItem(SEEN_KEY, JSON.stringify(v)); } catch (e) { /* private mode */ } };
  let watchNew = 0;
  async function checkWatchlist() {
    if (isPublic) return;
    let terms;
    try { terms = (await api("/watchlist", null, { track: false })).terms || []; } catch (e) { return; }
    const seen = readSeen();
    const fresh = [];
    for (const t of terms) {
      const k = `${t.kind}:${t.term}`, now = (t.claims_all || 0) + (t.news_all || 0);
      if (!(k in seen)) { seen[k] = now; continue; }                  // a new term starts from what it has today
      if (now > seen[k]) fresh.push({ term: t.term, more: now - seen[k], claims: t.claims_all || 0, news: t.news_all || 0 });
    }
    writeSeen(seen);
    const total = fresh.reduce((a, f) => a + f.more, 0);
    const link = document.querySelector('nav.pages a[data-page="watchlist"]');
    if (link) {
      let b = link.querySelector(".nav-badge");
      if (total && state.page !== "watchlist") {
        if (!b) { b = h("span", { class: "nav-badge" }); link.appendChild(b); }
        // the count is drawn (aria-hidden); the link's name carries it: "Watchlist, 3 new matches"
        b.replaceChildren(h("span", { "aria-hidden": "true", text: fmt.int(total) }), h("span", { class: "sr-only", text: `, ${fmt.plural(total, "new match", "new matches")}` }));
      } else if (b) b.remove();
    }
    if (App.Notify) App.Notify.setWatch(state.page === "watchlist" ? [] : fresh);
    if (total > watchNew && state.page !== "watchlist" && "Notification" in window && Notification.permission === "granted") {
      try {
        new Notification("Cybercrime dashboard: watchlist", { body: fresh.map((f) => `${f.term}: ${fmt.plural(f.more, "new match", "new matches")}`).join("\n"), tag: "watchlist" });
      } catch (e) { /* some browsers only notify from a service worker */ }
    }
    watchNew = total;
  }
  // the Watchlist page calls this when shown: what is on screen now counts as seen
  async function markWatchSeen() {
    if (isPublic) return;
    let terms;
    try { terms = (await api("/watchlist", null, { track: false })).terms || []; } catch (e) { return; }
    writeSeen(Object.fromEntries(terms.map((t) => [`${t.kind}:${t.term}`, (t.claims_all || 0) + (t.news_all || 0)])));
    watchNew = 0;
    document.querySelector('nav.pages a[data-page="watchlist"] .nav-badge')?.remove();
    if (App.Notify) App.Notify.setWatch([]);
  }

  let loadedAt = new Date();      // when the data on screen was fetched (the notifications panel says "since 10:40")
  async function applyPending() {
    if (!pending) return;
    meta = pending; pending = null; loadedAt = new Date();
    $("#notice").classList.add("hidden");
    if (App.Notify) App.Notify.setData(null);
    await Timebar.init($("#timebar"), meta);
    lastKey = ""; render();
    announce("Showing the new data.");
    for (const fn of dataHooks) { try { fn(meta); } catch (e) { console.error(e); } }
  }
  function wireNotice() {
    if (!$("#notice-apply")) return;           // an older index.html without the notice bar
    $("#notice-apply").addEventListener("click", applyPending);
    $("#notice-dismiss").addEventListener("click", () => $("#notice").classList.add("hidden"));
  }

  async function start() {
    const yr = $("#foot-year");
    if (yr) yr.textContent = String(new Date().getFullYear());
    wireSearch();
    wireNotice();
    watchEdges($("nav.pages"));
    $("#dlg-close")?.addEventListener("click", () => $("#dlg").close());
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") tip.hideNow(); });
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
        if ($("#fresh-text")) { $("#fresh-text").textContent = "There is no database."; setFreshState("off"); }
        return;
      }
      if (m && m !== "busy" && !m.first) {        // answered, but there is no data to show (e.g. an empty database)
        $("#main").replaceChildren(h("h1", { class: "lede", text: "The database has no data yet." }),
          h("p", { class: "sub", text: "The server is running but found no leak-site claims to show. Close this window's server (Ctrl+C) and run start.bat again: it builds the database from the bundled datasets when it is missing or empty." }));
        if ($("#fresh-text")) { $("#fresh-text").textContent = "No data in the database."; setFreshState("off"); }
        return;
      }
      if (m && m !== "busy") { meta = m; break; }
      const busy = m === "busy";
      if ($("#fresh-text")) $("#fresh-text").textContent = busy ? `${SERVER} is preparing data…` : `Waiting for ${SERVER.toLowerCase()}…`;
      if (i === 0) $("#main").replaceChildren(h("h1", { class: "lede", text: busy ? "Preparing the data…" : `Connecting to ${SERVER.toLowerCase()}…` }),
        h("p", { class: "sub", text: isPublic ? "This page loads by itself once the server answers."
          : busy ? "The first start after an update takes up to a minute while the news clusters are built." : "If this doesn't change, start it with start.bat (Windows) or start.sh." }));
      await new Promise((res) => setTimeout(res, 3000));
    }
    if (!meta) {
      $("#main").replaceChildren(h("h1", { class: "lede", text: `${SERVER} isn't answering.` }),
        h("p", { class: "sub", text: isPublic ? "Reload this page in a few minutes."
          : "Start it with start.bat (Windows) or start.sh, then reload this page. If its window shows an error, the last lines of backend\\setup.log or of that window say what went wrong." }));
      if ($("#fresh-text")) $("#fresh-text").textContent = `${SERVER} is not answering.`;
      return;
    }
    paintFresh(meta);
    await Timebar.init($("#timebar"), meta);
    window.addEventListener("hashchange", render);
    let rt = null;
    window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { lastKey = ""; render(); Timebar.redraw(); placeNavIndicator(false); }, 200); });
    document.fonts?.ready.then(() => placeNavIndicator(false));   // tab widths change once the web font loads
    setInterval(pollMeta, 60e3);
    checkWatchlist();
    render();
  }

  return { isPublic, h, $, fmt, tip, api, win, go, href, setWindow, setParam, withPush, pages, state, start, kindChip, KIND_LABEL, head, announce, scrollable, safeUrl, extLink, send, textSources, officialBadge, OFFICIAL_LABEL,
    bulkExcluded, setBulkExcluded, markWatchSeen, placeNav: placeNavIndicator, applyNewData: applyPending, onRender, onData, PAGE_TITLE, watchEdges, revealIn, ghostLabel, realLabel, spanText, windowText,
    get meta() { return meta; }, rerender: () => { lastKey = ""; render(); } };
})();
