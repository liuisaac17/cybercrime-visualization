// "More to explore" (v15): three separate rounded cards in a row under every page: the page's thumbnail on top, then its name and one sentence. The whole card is one link.
// The section is a sibling of <main> (not inside the node the pages replace), so a page render never wipes it; the
// onRender hook rebuilds it on every route render so the links carry the current time window.
// Thumbnails are static: fixed coordinates or fixed formulas, nothing random, nothing at runtime that varies.
// Colours come from the classes in app.css (.th .f-actor ...), never from SVG attributes.
const Explore = (() => {
  const { h } = App;
  const NS = "http://www.w3.org/2000/svg";

  // One shared drawing grammar, so the eight read as a set: white panels (rx 6, stroke 1.5), text drawn as bars (ink headings,
  // grey body lines, never <text>), one data hue per thumbnail (the page's own key colour) with the select yellow only for
  // "highlighted / selected", round caps and joins, the page's sidebar icon in a badge at the top-left, fixed coordinates.
  const f1 = (n) => String(+n.toFixed(1));
  const circle = (cx, cy, r, cls, extra = "") => `<circle cx="${f1(cx)}" cy="${f1(cy)}" r="${f1(r)}" class="${cls}" ${extra}/>`;
  const rect = (x, y, w, hh, cls, extra = "") => `<rect x="${f1(x)}" y="${f1(y)}" width="${f1(w)}" height="${f1(hh)}" class="${cls}" ${extra}/>`;
  const path = (d, cls, extra = "") => `<path d="${d}" class="${cls}" ${extra}/>`;
  const line = (x1, y1, x2, y2, cls, sw = 2) => `<line x1="${f1(x1)}" y1="${f1(y1)}" x2="${f1(x2)}" y2="${f1(y2)}" class="${cls}" stroke-width="${sw}"/>`;
  const panel = (x, y, w, hh) => rect(x, y, w, hh, "f-surface s-rule", 'rx="6" stroke-width="1.5"');
  const ink = (x, y, w, hh = 5) => rect(x, y, w, hh, "f-ink", `rx="${hh / 2}"`);              // headings, numbers
  const grey = (x, y, w) => rect(x, y, w, 4, "f-axis", 'rx="2" fill-opacity=".45"');          // body lines
  const hexagon = (x, y, r) => path(`M${f1(x + r)} ${f1(y)}L${f1(x + r / 2)} ${f1(y + r * 0.866)}L${f1(x - r / 2)} ${f1(y + r * 0.866)}L${f1(x - r)} ${f1(y)}L${f1(x - r / 2)} ${f1(y - r * 0.866)}L${f1(x + r / 2)} ${f1(y - r * 0.866)}Z`, "f-cve s-surface", 'stroke-width="2"');
  const badge = (page) => circle(30, 28, 15, "f-surface s-rule", 'stroke-width="1.5"') + `<g class="th-ico"><use href="#i-${page}" x="20" y="18" width="20" height="20"/></g>`;

  const THUMBS = {
    // KPI tiles | a rising area chart | "most active groups" bars
    overview: () => {
      let out = badge("overview");
      [[14, 48], [64, 48], [14, 80], [64, 80]].forEach(([x, y], i) => {
        out += panel(x, y, 44, 28) + grey(x + 6, y + 6, 22) + ink(x + 6, y + 14, [26, 18, 30, 22][i], 8);
      });
      out += panel(118, 14, 144, 92) + ink(128, 24, 52);
      const pts = [[130, 90], [160, 82], [190, 70], [222, 52], [252, 36]];
      out += path(`M130 96L${pts.map((p) => p.join(" ")).join("L")}L252 96Z`, "f-actor", 'fill-opacity=".18"');
      out += path(`M${pts.map((p) => p.join(" ")).join("L")}`, "f-none s-actor", 'stroke-width="2.5"');
      out += circle(252, 36, 4.5, "f-surface s-actor", 'stroke-width="2.5"');
      out += panel(272, 14, 74, 92) + ink(280, 24, 40);
      [58, 44, 30, 20].forEach((w, i) => { out += rect(280, 40 + i * 16, w, 8, "f-actor", 'rx="4"'); });
      return out;
    },

    // three article cards fanned (news / research / social), gathered into one story
    news: () => {
      const card = (cx, rot, cls) => {
        const x = cx - 32, y = 40;
        return `<g transform="rotate(${rot} ${cx} 106)">` + panel(x, y, 64, 66) +
          path(`M${x} ${y + 5}A5 5 0 0 1 ${x + 5} ${y}H${x + 59}A5 5 0 0 1 ${x + 64} ${y + 5}Z`, cls) +
          ink(x + 8, y + 14, 44) + grey(x + 8, y + 26, 48) + grey(x + 8, y + 34, 40) + grey(x + 8, y + 42, 32) + "</g>";
      };
      let out = badge("news") + card(108, -7, "f-news") + card(176, 7, "f-social") + card(142, 0, "f-research");
      out += path("M214 50H228V94H214M228 72H252", "f-none s-edge", 'stroke-width="2"');
      out += rect(252, 38, 88, 68, "f-surface s-rule", 'rx="16" stroke-width="1.5"');
      out += rect(264, 54, 20, 14, "f-surface s-ink", 'rx="3" stroke-width="1.75"') + rect(268, 50, 20, 14, "f-surface s-ink", 'rx="3" stroke-width="1.75"') +
        rect(272, 46, 20, 14, "f-surface s-ink", 'rx="3" stroke-width="1.75"');
      out += ink(302, 52, 28) + grey(302, 64, 20);
      out += circle(268, 86, 4.5, "f-news") + circle(284, 86, 4.5, "f-research") + circle(300, 86, 4.5, "f-social");
      return out;
    },

    // a panel of text with highlighted words, and the watchlist eye with a notification dot
    watchlist: () => {
      let out = badge("watchlist") + panel(56, 14, 152, 92);
      const lines = [[118, null], [100, [40, 28]], [124, null], [90, [52, 24]], [112, [20, 30]], [76, null]];
      lines.forEach(([len, hl], i) => {
        const y = 28 + i * 13, x0 = 66;
        if (!hl) { out += grey(x0, y, len); return; }
        const [hx, hw] = hl;
        out += grey(x0, y, hx - 4) + rect(x0 + hx - 3, y - 3, hw + 6, 10, "f-select", 'rx="3"') + ink(x0 + hx, y, hw) + grey(x0 + hx + hw + 5, y, Math.max(8, len - hx - hw - 5));
      });
      out += circle(280, 62, 40, "f-surface s-rule", 'stroke-width="1.5"');
      out += path("M252 62Q280 36 308 62Q280 88 252 62Z", "f-none s-ink", 'stroke-width="2.5"');
      out += circle(280, 62, 8.5, "f-ink") + circle(283, 59, 2.5, "f-white");
      out += circle(308, 34, 6, "f-victim s-surface", 'stroke-width="2"');
      return out;
    },

    // ~30 weekly bars with the selected window between handles, event lollipops above and the news lane below
    timeline: () => {
      let out = badge("timeline") + panel(54, 14, 292, 92);
      out += rect(213, 46, 94, 46, "f-wash");
      out += line(213, 46, 213, 92, "s-selink", 1.5) + line(307, 46, 307, 92, "s-selink", 1.5);
      for (let i = 0; i < 30; i++) {
        const hgt = Math.round(8 + 20 * Math.abs(Math.sin(i * 1.3 + 0.5)) + 8 * Math.abs(Math.cos(i * 0.37)));
        out += rect(64 + i * 9, 86 - hgt, 5, hgt, i >= 17 && i <= 26 ? "f-actor" : "f-axis", 'rx="1.5"');
      }
      out += line(60, 86, 340, 86, "s-rule", 1.5);
      [[104, 56], [249, 52], [288, 56]].forEach(([x, y2]) => { out += line(x, 26, x, y2, "s-report", 1.5) + circle(x, 26, 3.5, "f-ink"); });
      out += rect(210, 58, 6, 14, "f-select s-selink", 'rx="3" stroke-width="1"') + rect(304, 58, 6, 14, "f-select s-selink", 'rx="3" stroke-width="1"');
      for (let i = 0; i < 30; i++) if ((i * 7) % 4 !== 0) out += circle(66.5 + i * 9, 97, 2.5, "f-news");
      return out;
    },

    // actors, groups, victims, indicators, CVEs and tools, drawn with the node shapes of the page's chips
    graph: () => {
      const N = { A: [190, 58], G: [276, 62], V1: [122, 28], V2: [116, 78], V3: [176, 100], I1: [236, 28], I2: [236, 98], C1: [322, 32], C2: [326, 92], T1: [76, 58], T2: [214, 88] };
      const E = [["A", "G"], ["A", "V1"], ["A", "V2"], ["A", "V3"], ["A", "I1"], ["A", "T1"], ["A", "T2"], ["G", "I1"], ["G", "I2"], ["G", "C1"], ["G", "C2"], ["V1", "T1"], ["V2", "T1"]];
      let out = badge("graph") + E.map(([a, b]) => line(...N[a], ...N[b], "s-edge", 2)).join("");
      out += circle(...N.I1, 13, "f-none s-select", 'stroke-width="3"');
      out += circle(...N.A, 14, "f-actor s-surface", 'stroke-width="2"') + circle(...N.G, 11, "f-surface s-actor", 'stroke-width="3.5"');
      for (const k of ["V1", "V2", "V3"]) out += rect(N[k][0] - 7, N[k][1] - 7, 14, 14, "f-victim s-surface", 'stroke-width="2"');
      for (const k of ["I1", "I2"]) { const [x, y] = N[k]; out += path(`M${x} ${y - 10}L${x + 10} ${y}L${x} ${y + 10}L${x - 10} ${y}Z`, "f-ind s-surface", 'stroke-width="2"'); }
      for (const k of ["C1", "C2"]) out += hexagon(...N[k], 10);
      for (const k of ["T1", "T2"]) out += rect(N[k][0] - 7, N[k][1] - 7, 14, 14, "f-tool s-surface", 'rx="4" stroke-width="2"');
      return out;
    },

    // a ranked directory (avatar, name, a bar), with three crawler tags resolving into the first row
    actors: () => {
      let out = badge("actors") + panel(54, 12, 200, 96);
      [150, 108, 76, 51].forEach((w, i) => {
        const cy = 32 + i * 21;
        out += circle(72, cy, 9, "f-actor") + `<g class="th-ico th-ico-inv"><use href="#i-actors" x="64" y="${cy - 8}" width="16" height="16"/></g>`;
        out += ink(88, cy - 7, [44, 38, 50, 34][i]) + rect(88, cy + 1, w, 6, "f-actor", `rx="3" fill-opacity="${[1, 0.8, 0.65, 0.5][i]}"`);
      });
      [27, 61, 95].forEach((cy) => {
        out += path(`M282 ${cy}C270 ${cy} 266 32 256 32`, "f-none s-edge", 'stroke-width="2"');
        out += rect(282, cy - 9, 56, 18, "f-surface s-rule", 'rx="9" stroke-width="1.5"') + grey(292, cy - 2, 36);
      });
      return out;
    },

    // the official-record clipboard, and the biggest-breaches chart in miniature
    crime: () => {
      let out = badge("crime") + panel(54, 18, 96, 88);
      out += rect(86, 11, 32, 12, "f-ink", 'rx="4"');
      [76, 60, 70, 46].forEach((w, i) => { out += grey(64, 38 + i * 11, w); });
      out += circle(130, 88, 11, "f-official") + circle(130, 88, 6.5, "f-none s-white", 'stroke-width="1.5"');
      out += line(176, 16, 176, 108, "s-rule", 2);
      [40, 82].forEach((cy) => { out += rect(159, cy - 10, 34, 20, "f-surface s-rule", 'rx="6" stroke-width="1.5"') + ink(168, cy - 2.5, 16); });
      [[208, 44, 9, "f-official"], [232, 34, 12, "f-victim"], [266, 40, 18, "f-victim"], [296, 44, 10, "f-official"], [322, 38, 14, "f-victim"],
        [206, 84, 10, "f-official"], [232, 80, 13, "f-victim"], [262, 86, 9, "f-victim"], [290, 78, 15, "f-official"], [322, 86, 10, "f-victim"]]
        .forEach(([x, y, r, c]) => { out += circle(x, y, r, `${c} s-surface`, 'stroke-width="1.5"'); });
      out += circle(266, 40, 18, "f-none s-select", 'stroke-width="3"');
      return out;
    },

    // three kinds of source, piped through a funnel into one verified database
    sources: () => {
      let out = badge("sources");
      [[16, 28], [48, 60], [80, 92]].forEach(([y, cy], i) => {
        out += path(`M90 ${cy}C118 ${cy} 130 34 ${[152, 172, 192][i]} 34`, "s-report", 'stroke-width="2.5"');
        out += panel(56, y, 34, 24);
      });
      out += circle(66, 34, 2, "f-ink") + path("M66 28.5a5.5 5.5 0 0 1 5.5 5.5M66 23a11 11 0 0 1 11 11", "f-none s-ink", 'stroke-width="1.75"');
      out += circle(73, 60, 8, "f-none s-ink", 'stroke-width="1.75"') + `<ellipse cx="73" cy="60" rx="3.5" ry="8" class="f-none s-ink" stroke-width="1.75"/>` + line(65, 60, 81, 60, "s-ink", 1.75);
      out += path("M66 83H75L80 88V101H66Z", "f-none s-ink", 'stroke-width="1.75"') + path("M75 83V88H80M69 94H77M69 97.5H77", "f-none s-ink", 'stroke-width="1.75"');
      out += path("M142 30H202L180 62V78H164V62Z", "f-surface s-rule", 'stroke-width="1.5"');
      out += path("M172 78C172 92 214 68 250 68", "f-none s-report", 'stroke-width="2.5"');
      out += path("M250 42V90C250 100 302 100 302 90V42", "f-surface s-ink", 'stroke-width="2.5"') + path("M250 66C250 75 302 75 302 66", "f-none s-ink", 'stroke-width="2.5"');
      out += `<ellipse cx="276" cy="42" rx="26" ry="9" class="f-select s-ink" stroke-width="2.5"/>`;
      out += circle(298, 94, 10, "f-tool s-surface", 'stroke-width="2"') + path("M293 94l4 4 7-8", "f-none s-white", 'stroke-width="2.5"');
      return out;
    },

    // two groups side by side: paired bars in two hues
    compare: () => {
      let out = badge("compare") + panel(60, 14, 240, 94) + ink(72, 24, 56);
      out += line(72, 98, 288, 98, "s-rule", 1.5);
      [[34, 26], [52, 40], [70, 22], [88, 34]].forEach(([h1, h2], i) => {
        const x = 84 + i * 52;
        out += rect(x, 98 - h1, 18, h1, "f-actor", 'rx="3"') + rect(x + 22, 98 - h2, 18, h2, "f-ink", 'rx="3"');
      });
      out += circle(266, 28, 4.5, "f-actor") + circle(280, 28, 4.5, "f-ink");
      return out;
    },

    // a page of lines: a term in ink, its definition in grey, one entry outlined
    glossary: () => {
      let out = badge("glossary") + panel(70, 12, 220, 98);
      [[24, 44], [50, 52], [76, 38]].forEach(([y, w], i) => {
        out += ink(84, y, w, 6) + grey(84, y + 11, 180) + grey(84, y + 18, 130);
        if (i === 1) out += rect(78, y - 6, 204, 32, "f-none s-select", 'rx="5" stroke-width="2.5"');
      });
      return out;
    },
  };

  // current page -> three cards; title and subtitle per page
  const INFO = {
    overview: ["Overview", "The year at a glance: claims, groups and victims"],
    news: ["News & clusters", "Stories grouped by event, from many outlets"],
    watchlist: ["Watchlist", "Terms you follow, and what is new for them"],
    timeline: ["Timeline", "Leak-site claims and news, week by week"],
    graph: ["Graph", "Actors, victims, tools and CVEs, connected"],
    actors: ["Actors", "Every group, resolved across crawlers"],
    crime: ["Crime statistics", "Official records: breaches, fraud and sanctions"],
    sources: ["Sources & pipeline", "Where every number comes from"],
    compare: ["Compare", "Two groups side by side, or two periods"],
    glossary: ["Glossary", "What the words on this dashboard mean"],
  };
  const RELATED = {
    overview: ["news", "actors", "crime"], news: ["watchlist", "timeline", "graph"], watchlist: ["news", "actors", "timeline"],
    timeline: ["overview", "actors", "news"], graph: ["actors", "news", "sources"], actors: ["graph", "timeline", "compare"],
    crime: ["actors", "overview", "sources"], sources: ["crime", "glossary", "overview"],
    compare: ["actors", "timeline", "glossary"], glossary: ["overview", "sources", "compare"],
  };

  function thumb(page) {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 360 120");
    svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.setAttribute("class", "th");
    svg.innerHTML = THUMBS[page]();      // our own static markup: no data from the network is ever put in here
    return svg;
  }

  function update(state) {
    const el = document.getElementById("explore");
    if (!el) return;
    let list = RELATED[state.page] || RELATED.overview;
    if (App.isPublic) list = list.map((p) => (p === "watchlist" ? "actors" : p));     // a published copy has no watchlist
    el.replaceChildren(
      h("h2", { id: "explore-h", text: "More to explore" }),
      h("ul", { class: "xgrid" }, list.map((p) => h("li", {},
        h("a", { class: "xcard", href: App.href(p), "data-page": p },
          h("span", { class: "xthumb" }, thumb(p)),
          h("span", { class: "xbody" }, h("span", { class: "xt", text: INFO[p][0] }), h("span", { class: "xs", text: INFO[p][1] })))))));
    el.classList.remove("hidden");
  }

  App.onRender(update);
  return { update, INFO, RELATED };
})();
