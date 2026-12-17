// Watchlist: names, domains and keywords to look for in leak-site claims and in the news, for the window.
// The analyst's first question is usually "is my organisation, a supplier or my sector in there?". A match is a lead
// to check, not a confirmed breach: leak sites post claims, and names collide.
App.pages.watchlist = {
  async render(main, st) {
    const { h, fmt, api, win, href } = App;
    const [list, res] = await Promise.all([api("/watchlist"), api("/watchlist/matches", win())]);
    main.replaceChildren();
    const withHits = res.terms.filter((t) => t.claims_total || t.news_total);
    App.head(main, "Is anything you watch on a leak site or in the news?",
      list.terms.length
        ? `${fmt.plural(withHits.length, "of your terms matches", "of your terms match")} in the window. A match is a lead to check, not a confirmed breach: leak sites post claims, and different organisations can share a name.`
        : "Add the organisations, suppliers, domains or topics you care about. Every leak-site claim and news document is searched for them, in whatever time window you pick.");

    // add a term. Poka-yoke: the term is read the way search reads it (a defanged domain is re-fanged), compared with what is
    // already watched as you type, and "Watch" stays off until it is a new term of at least two characters.
    const status = h("p", { class: "form-status", role: "status" });
    const term = h("input", { id: "wl-term", type: "text", required: true, minlength: 2, maxlength: 120, autocomplete: "off",
      placeholder: "e.g. Acme Corporation, acme.com, MOVEit", "aria-describedby": "wl-help wl-hint" });
    const kind = h("select", { id: "wl-kind" },
      h("option", { value: "name", text: "Organisation name (whole words)" }),
      h("option", { value: "domain", text: "Domain (and its subdomains)" }),
      h("option", { value: "keyword", text: "Keyword (anywhere in the text)" }));
    const hint = h("p", { class: "form-hint", id: "wl-hint", role: "status" });
    const watch = h("button", { class: "btn", type: "submit", text: "Watch", disabled: true });
    let norm = "", seq = 0, timer = null, focusSubmit = false;
    const have = (t, k) => list.terms.some((x) => x.kind === k && x.term.toLowerCase() === t.toLowerCase());
    function check() {
      const raw = term.value.trim(), k = kind.value, my = ++seq;
      if (!raw) { norm = ""; watch.disabled = true; hint.textContent = ""; return; }
      if (raw.length < 2) { norm = ""; watch.disabled = true; hint.textContent = "Type at least two characters."; return; }
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const r = await fetch(`/api/normalize?${new URLSearchParams({ q: raw, kind: k })}`).then((x) => x.json()).catch(() => null);
        if (my !== seq) return;
        norm = (r && r.normalized) || raw;
        if (norm.length < 2) { watch.disabled = true; hint.textContent = "Type at least two characters."; }
        else if (have(norm, k)) { watch.disabled = true; hint.textContent = "Already on your watchlist."; }
        else { watch.disabled = false; hint.textContent = norm !== raw ? `Will be watched as ${norm}.` : ""; }
        if (focusSubmit) { focusSubmit = false; (watch.disabled ? term : watch).focus({ preventScroll: true }); }      // arrived from a Watch button: ready to confirm
      }, 120);
    }
    term.addEventListener("input", () => { status.textContent = ""; check(); });
    kind.addEventListener("change", check);
    const form = h("form", { class: "filters", "aria-label": "Add to the watchlist", onsubmit: async (e) => {
      e.preventDefault();
      const v = (norm || term.value).trim();
      if (watch.disabled) { term.focus(); return; }
      try {
        const t = await App.send("POST", "/watchlist", { term: v, kind: kind.value });
        App.announce(`Now watching ${t.term}.`);
        App.rerender();
      } catch (err) { status.textContent = `Not added: ${err.message}.`; }
    } },
      h("div", { class: "field grow" }, h("label", { for: "wl-term", text: "Name, domain or keyword" }), term, hint),
      h("div", { class: "field" }, h("label", { for: "wl-kind", text: "Match as" }), kind),
      watch);
    main.append(form, h("p", { class: "note", id: "wl-help", text: "Names match whole words, so \"Ace\" doesn't match \"Grace\". Domains match with or without www. and include subdomains. The list is kept in the local database on this computer." }), status);
    // v21: the Overview's Watch buttons arrive as #/watchlist?term=Name: fill the form and put the focus on the button; nothing is submitted
    const want = ((st && st.params && st.params.term) || "").trim().slice(0, 120);
    if (want) { term.value = want; focusSubmit = true; check(); }
    App.markWatchSeen();          // what is on this page now counts as seen; new matches later show on the menu
    if (!list.terms.length) return;
    // alerts: the menu shows a count of new matches while the dashboard is open; a browser notification is opt-in
    const alerts = h("p", { class: "note" }, "New matches (from the background refresh) appear as a count next to Watchlist in the menu. ");
    if ("Notification" in window) {
      if (Notification.permission === "granted") alerts.append("Browser notifications are on.");
      else if (Notification.permission !== "denied") {
        alerts.append(h("button", { class: "linklike", type: "button", text: "Also notify me in this browser",
          onclick: async () => { await Notification.requestPermission(); App.rerender(); } }));
      } else alerts.append("Notifications are blocked for this page in the browser's settings.");
    }
    main.appendChild(alerts);

    const all = Object.fromEntries(list.terms.map((t) => [t.id, t]));
    const grid = h("div", { class: "grid" });
    main.appendChild(grid);
    const ordered = [...res.terms].sort((a, b) => (b.claims_total + b.news_total) - (a.claims_total + a.news_total) || a.term.localeCompare(b.term));
    for (const t of ordered) {
      const a = all[t.id] || {};
      const kindLabel = { name: "name", domain: "domain", keyword: "keyword" }[t.kind];
      const p = Charts.panel(grid, { title: `${t.term} (${kindLabel})`, collapsible: false,
        note: `${fmt.plural(t.claims_total, "leak-site claim")} and ${fmt.plural(t.news_total, "news document")} in the window; ${fmt.int(a.claims_all)} and ${fmt.int(a.news_all)} across all the data.` });
      p.el.querySelector(".panel-head").appendChild(h("button", { class: "toggle", type: "button", text: "Stop watching",
        "aria-label": `Stop watching ${t.term}`, onclick: async () => {
          try { await App.send("DELETE", `/watchlist/${t.id}`); App.announce(`Stopped watching ${t.term}.`); App.rerender(); }
          catch (err) { App.announce(`Could not remove it: ${err.message}`); }
        } }));
      if (!t.claims_total && !t.news_total) { p.body.appendChild(h("p", { class: "empty", text: "No matches in this window." })); continue; }
      if (t.claims_total) {
        p.body.appendChild(h("h3", { text: `Leak-site claims (${fmt.int(t.claims_total)})` }));
        const box = h("div", { class: "scroll" });
        p.body.appendChild(box);
        Charts.renderTable(box, { sortable: false, rows: t.claims, caption: `Leak-site claims matching ${t.term}`, columns: [
          { key: "date", label: "Seen", fmt: fmt.date, cls: "nowrap" }, { key: "victim", label: "Victim as posted", render: (r) => (App.victimName || String)(r.victim) },
          { key: "actor_name", label: "Group", render: (r) => h("a", { href: href("actors", r.actor), text: r.actor_name }) },
          { key: "country", label: "Country" }, { key: "sources", label: "Seen by", render: (r) => r.sources.join(", ") }] });
      }
      if (t.news_total) {
        p.body.appendChild(h("h3", { text: `News (${fmt.int(t.news_total)})` }));
        p.body.appendChild(h("ul", { class: "news-mini" }, t.news.slice(0, 50).map((d) => h("li", {},
          d.story ? h("a", { href: href("news", d.story), text: d.title }) : App.extLink(d.url, d.title, { dead: d.link_dead }),
          h("p", { class: "story-meta" }, h("time", { datetime: d.date, text: fmt.date(d.date) }), ", ", d.outlet || "", " ",
            App.pages.news.typeChip(d.type))))));
        if (t.news.length > 50) p.body.appendChild(h("p", { class: "note", text: `The 50 newest of ${fmt.int(t.news_total)}; narrow the window to see others.` }));
      }
    }
  },
};
