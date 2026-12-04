// "More to explore": three related-page cards under every page, each with a flat decorative thumbnail.
// The section is a sibling of <main> (not inside the node the pages replace), so a page render never wipes it; the
// onRender hook rebuilds it on every route render so the links carry the current time window.
// Thumbnails are static, hard-coded or packed with d3 from fixed numbers: nothing random, nothing at runtime that varies.
// Colours come from the classes in app.css (.th .f-actor ...), never from SVG attributes.
const Explore = (() => {
  const { h } = App;
  const NS = "http://www.w3.org/2000/svg";

  const circle = (cx, cy, r, cls, extra = "") => `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${r.toFixed(1)}" class="${cls}" ${extra}/>`;
  const rect = (x, y, w, hh, cls, extra = "") => `<rect x="${x}" y="${y}" width="${w}" height="${hh}" class="${cls}" ${extra}/>`;

  // a packed cluster of circles from fixed radii, scaled to fit a circle of radius `fit` around (cx, cy)
  function packed(radii, cx, cy, fit, cls, extra = () => "") {
    const cs = radii.map((r) => ({ r }));
    d3.packSiblings(cs);
    const enc = d3.packEnclose(cs), k = fit / enc.r;
    return cs.map((c, i) => circle(cx + (c.x - enc.x) * k, cy + (c.y - enc.y) * k, c.r * k, cls(i), extra(i))).join("");
  }

  const THUMBS = {
    overview: () => [0, 1, 2].map((i) => rect(12 + i * 46, 12, 40, 26, "f-surface s-rule", 'rx="4"') + rect(18 + i * 46, 18, 18, 4, "f-axis", 'rx="2"') + rect(18 + i * 46, 27, 28 - i * 4, 5, "f-ink", 'rx="2"')).join("") +
      '<path d="M100 104 147 90 194 76 241 56 288 32 V108 H100Z" class="f-actor" fill-opacity=".18"/>' +
      '<path d="M100 104 147 90 194 76 241 56 288 32" class="f-none s-actor" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"/>' +
      [[100, 104], [147, 90], [194, 76], [241, 56], [288, 32]].map(([x, y]) => circle(x, y, 5, "f-surface s-actor", 'stroke-width="3"')).join(""),

    news: () => [
      ["f-news", [[52, 64, 20], [78, 48, 14], [84, 76, 16], [58, 36, 10], [100, 60, 9], [38, 90, 8]]],
      ["f-research", [[146, 72, 22], [172, 54, 13], [174, 86, 15], [124, 48, 9], [150, 102, 8], [196, 68, 7]]],
      ["f-social", [[236, 56, 20], [262, 78, 13], [214, 34, 10], [258, 36, 9], [238, 90, 11], [280, 56, 7]]],
    ].map(([cls, cs]) => cs.map(([x, y, r]) => circle(x, y, r, `${cls} s-surface`, 'fill-opacity=".92" stroke-width="1.5"')).join("")).join(""),

    watchlist: () => {
      const hot = new Set(["0:6", "1:3", "1:14", "2:19", "3:9", "3:20"]);
      let out = "";
      for (let row = 0; row < 4; row++) for (let i = 0; i < 24; i++) {
        const x = 18 + i * 11.6, y = 20 + row * 27;
        out += hot.has(`${row}:${i}`) ? circle(x, y, 7, "f-select s-selink", 'stroke-width="1.5"') : circle(x, y, 2.5, "f-axis");
      }
      return out;
    },

    timeline: () => {
      let out = rect(10 + 27 * 7 - 3, 6, 13 * 7 + 3, 108, "f-wash");
      for (let i = 0; i < 40; i++) {
        const hgt = Math.round(14 + 34 * Math.abs(Math.sin(i * 1.3 + 0.5)) + 16 * Math.abs(Math.cos(i * 0.37)));
        out += rect(10 + i * 7, 112 - hgt, 3.4, hgt, i >= 27 ? "f-ink" : "f-axis");
      }
      return out;
    },

    graph: () => {
      const N = [[150, 60, 16, "f-actor"], [80, 34, 8, "f-victim"], [70, 88, 7, "f-victim"], [112, 102, 8, "f-cve"], [214, 30, 8, "f-tool"],
        [238, 76, 8, "f-ind"], [196, 102, 7, "f-tool"], [40, 62, 6, "f-cve"], [266, 38, 6, "f-victim"], [122, 18, 6, "f-ind"]];
      const E = [[0, 1], [0, 2], [0, 3], [0, 4], [0, 5], [0, 6], [1, 7], [2, 7], [4, 8], [5, 8], [0, 9], [1, 9]];
      return E.map(([a, b]) => `<line x1="${N[a][0]}" y1="${N[a][1]}" x2="${N[b][0]}" y2="${N[b][1]}" class="s-edge" stroke-width="1.6"/>`).join("") +
        N.map(([x, y, r, c]) => circle(x, y, r, `${c} s-surface`, 'stroke-width="2"')).join("");
    },

    actors: () => packed([34, 26, 22, 20, 17, 15, 13, 12, 10, 9, 8, 7, 6, 5], 150, 60, 56, () => "f-actor s-surface",
      (i) => `fill-opacity="${[1, .7, .45][i % 3]}" stroke-width="1.5"`),

    crime: () => {
      // two left-to-right rows of breach bubbles (like the chart itself); the biggest bubble of the first row carries the "interesting story" ring
      const A = [[40, 34, 14], [78, 38, 9], [120, 30, 24], [168, 36, 12], [205, 32, 18], [250, 38, 10], [278, 30, 6]];
      const B = [[30, 92, 8], [66, 88, 16], [110, 94, 10], [150, 86, 22], [202, 92, 12], [238, 88, 16], [274, 94, 8]];
      const row = (list, ringAt) => list.map(([x, y, r], i) => (i === ringAt ? circle(x, y, r, "f-victim s-select", 'stroke-width="4"') : circle(x, y, r, i % 3 === 1 ? "f-official" : "f-victim"))).join("");
      return row(A, 2) + row(B, -1);
    },

    sources: () => {
      const ys = [24, 60, 96];
      return ys.map((y) => `<path d="M38 ${y} C120 ${y} 150 60 222 60" class="s-report" stroke-width="2.5"/>`).join("") +
        ys.map((y) => circle(26, y, 10, "f-surface s-ink", 'stroke-width="3"')).join("") +
        '<path d="M222 34 V92 C222 101 270 101 270 92 V34" class="f-surface s-ink" stroke-width="3"/>' +
        '<path d="M222 62 C222 71 270 71 270 62" class="f-none s-ink" stroke-width="3"/>' +
        '<ellipse cx="246" cy="34" rx="24" ry="9" class="f-select s-ink" stroke-width="3"/>';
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
  };
  const RELATED = {
    overview: ["news", "actors", "crime"], news: ["watchlist", "timeline", "graph"], watchlist: ["news", "actors", "timeline"],
    timeline: ["overview", "actors", "news"], graph: ["actors", "news", "sources"], actors: ["graph", "timeline", "crime"],
    crime: ["actors", "overview", "sources"], sources: ["crime", "graph", "overview"],
  };

  function thumb(page) {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 300 120");
    svg.setAttribute("preserveAspectRatio", "xMidYMid slice");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.setAttribute("class", "th");
    svg.innerHTML = THUMBS[page]();      // our own static markup: no data from the network is ever put in here
    return svg;
  }

  function update(state) {
    const el = document.getElementById("explore");
    if (!el) return;
    const list = RELATED[state.page] || RELATED.overview;
    el.replaceChildren(
      h("h2", { id: "explore-h", text: "More to explore" }),
      h("ul", { class: "xgrid" }, list.map((p) => h("li", {},
        h("a", { class: "xcard", href: App.href(p), "data-page": p }, thumb(p),
          h("span", { class: "xbody" }, h("span", { class: "xt", text: INFO[p][0] }), h("span", { class: "xs", text: INFO[p][1] })))))));
    el.classList.remove("hidden");
    App.watchEdges(el.querySelector(".xgrid"));          // below 640px the cards scroll sideways: an edge fades where there is more
  }

  App.onRender(update);
  return { update, INFO, RELATED };
})();
