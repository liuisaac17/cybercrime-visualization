# v11: VT footer, meaningful explore thumbnails, the filter popover everywhere it fits — build spec

Designed by Opus 5.5. Build exactly this; report every deviation with the reason.

## 0. Ground rules
- Repo `D:\VT Downloaded Student Google Drive\RESEARCH LABS\TECH FOR HUMANITY LAB\Ransomware\cybercrime-dashboard`, branch
  `v11-polish` (checked out, based on v10 = `whatsnew`). Do NOT commit, push, merge or switch branch.
- Windows, Git Bash, no node. Venv `backend/.venv`; run pytest FROM `backend/`. Keep CRLF line endings in files that have them.
  Servers on ports 8031+ only; stop them by port when done (PowerShell `Get-NetTCPConnection -LocalPort <p>` → `Stop-Process`;
  `kill $!` from Git Bash misses the python process). Never touch ports 8000/8010.
- CSP: no inline scripts or `style=` attributes in HTML (JS `el.style.x` / `style.setProperty` is fine). Data-derived text only
  via `textContent` / `h(..., {text})`. Static SVG markup we write ourselves may go in via innerHTML (as explore.js does now).
- Reuse `App.h`, `App.api`, `App.href`, `App.setParam`, `App.announce`, `App.motion`, `fmt`, the motion tokens and the existing
  `.pill` / `.bub-pop` / `.bub-list` styles. No new colours except the footer ones below.
- Bump every `?v=20261204a` → `?v=20261205a` in index.html.
- **Avoid stalls:** never run a command that stays silent for more than about 4 minutes. Run unit tests and e2e separately;
  e2e in `-k` slices with `-v` (don't pipe through grep), each with a timeout. Only one pytest at a time.

## 1. Footer in Virginia Tech colours (index.html + app.css "the lab's site footer" block)
Remove the "Research" (`?page_id=277`) and "Datasets" (`?page_id=269`) list items under "The lab" (keep Lab home, Our team, Blog).

New colours (contrast already computed by Opus; keep exactly these):
| Element | Value | Contrast |
|---|---|---|
| band background | Chicago Maroon `#861F41` | — |
| top rule | 4px solid Burnt Orange `#E5751F` (replaces the gradient border-image) | — |
| column headings `h2` | `#F7B27A` (light burnt orange), 13px 700, `text-transform: uppercase; letter-spacing: .06em` | 5.08:1 |
| body text | `#F2D4DD` | 6.67:1 |
| links | `#ffffff` | 9.19:1 |
| `›` chevrons | `#E5751F`, decorative: `content: "\203A" / ""` | 3.02:1 (non-text) |
| focus ring | `2px solid #ffffff`, offset 2px (same as the promo strip) | 9.19:1 |
| "Email the lab" button | background `#E5751F`, text `#14181d`, hover `#F08A3C` (check ≥ 4.5:1 for the hover text and report the value) | 5.86:1 |
| base row (wordmark, "Virginia Tech", ©) | full-bleed darker maroon `#6B1834` (negative side/bottom margins = the band's padding), no grey rule; wordmark `#ffffff`, "Virginia Tech" `#F7B27A`, legal text `#F2D4DD`, legal link `#ffffff` underlined | 11.63 / 6.43 / 8.44 |
Use custom properties at the top of the footer block (`--vt-maroon`, `--vt-orange`, `--vt-maroon-deep`, `--vt-orange-tint`, `--vt-rose`)
so the values live in one place. Keep the grid, spacing and the 640px rule. The external-link `↗` marker inside the footer
must read on maroon: colour it `#F2D4DD`. Update `test_site_footer` (headings, and assert no link to `page_id=277` / `page_id=269`).

## 2. "More to explore" thumbnails that show what each page is (explore.js + app.css `.th`)
Today most thumbnails are clusters of coloured circles. Replace all eight with a miniature of that page's signature view,
drawn in one shared visual grammar so the eight read as a set.

**Geometry.** `viewBox="0 0 360 120"` and `preserveAspectRatio="xMidYMid meet"` (not `slice`: at 430px card width `slice`
crops ~18 units off top and bottom; `meet` letterboxes onto the `--well` background, which the CSS already paints on the whole
element). Keep everything inside x 14–346, y 10–110.

**Grammar (all eight):**
1. **Panels**: white UI cards: `rect rx="6"` class `f-surface s-rule`, `stroke-width="1.5"`. A thumbnail has 1–3 panels.
2. **Text is never real text** (no `<text>`): headings are ink bars (class `f-ink`, height 5, `rx 2.5`), body lines are grey bars
   (class `f-axis`, height 4, `rx 2`, `fill-opacity=".45"`). Numbers in KPI tiles are short ink bars, height 8.
3. **Colour**: one data hue per thumbnail (the page's own key colour, from the existing `--k-*` / `--s-*` classes), plus ink/greys,
   plus `--select` yellow ONLY for "highlight / selected / ringed", exactly as the dashboard uses it. Exceptions are named below.
4. **Strokes**: panel 1.5, chart lines 2.5, network edges 2; round caps and joins.
5. **The page's sidebar icon** sits in a badge at the top-left of every thumbnail: `circle cx=30 cy=28 r=15` class
   `f-surface s-rule` (stroke 1.5), with `<use href="#i-<page>" x="20" y="18" width="20" height="20"/>` inside a
   `<g class="th-ico">`. CSS: `.th .th-ico { fill: none; stroke: var(--ink); stroke-width: 1.75; stroke-linecap: round;
   stroke-linejoin: round; color: var(--ink); }` (the symbols' filled parts use `currentColor`). The drawing leaves that
   corner free. This ties each card to its sidebar link.
6. Deterministic: fixed coordinates or fixed formulas; nothing random.

**The eight drawings** (page key colour in brackets):
- **overview** [k-actor]: left, a 2×2 block of KPI tiles (small panels ~44×30, each with a grey label bar and an ink number bar);
  centre, a wide panel with an area chart rising left→right (actor-blue 2.5 line, fill at `.18`, hollow end dot); right, a
  narrow panel with 4 horizontal bars descending in length (actor blue) = "Most active groups".
- **news** [s-news / s-research / s-social: the one allowed three-hue thumbnail, because source type is what the page encodes]:
  three article cards fanned and overlapping (rotated −7°, 0°, +7° around their bottom centres), each with a 5px coloured band
  across its top (news blue, research orange, social green), a heading bar and 2–3 body bars. To their right, a "story" pill
  (rounded panel) with a stack glyph and three small coloured dots = one story gathered from several outlets; a thin
  `s-edge` bracket joins the fan to the pill.
- **watchlist** [select]: a panel of 6 lines of body text; in 3 lines one word-length segment is highlighted with a `f-select`
  rounded rect behind an ink bar (like a highlighter). On the right, a large eye (the watchlist eye, outline ink 2.5, pupil
  ink) inside a white circle, with a small `f-victim` notification dot carrying a white "count" bar.
- **timeline** [k-actor bars, select window]: a panel with ~30 weekly bars on a baseline (grey `f-axis`); the selected
  window is a `f-wash` band with `s-selink` edges and two small `f-selink`-ish handles (use the `.th .s-selink` stroke on short
  vertical lines plus filled `f-select` 6×14 rounded handles); bars inside the window are `f-actor`. Above the bars, 3 event
  lollipops (thin `s-report` stem + small ink circle); below the baseline, a row of small `f-news` dots = the news lane.
- **graph** [kind colours: the second allowed multi-hue thumbnail, because node type is what the page encodes]: a node-link
  network whose node SHAPES match the `.kind` chips in app.css: actor = filled circle (`f-actor`, central, larger), threat
  group = hollow circle (`s-actor`), victim = square (`f-victim`), indicator = diamond (`f-ind`), CVE = hexagon (`f-cve`),
  tool = rounded square (`f-tool`). 9–11 nodes, two hubs, one node ringed in `--select` (selected), edges `s-edge` 2. Every
  node gets a `s-surface` 2 stroke so edges stop cleanly.
- **actors** [k-actor]: a "ranked directory" panel with 4 rows. Each row: an avatar (circle `f-actor` r=9 with the hooded
  figure from `#i-actors` drawn in white inside it via `<use>` in a `<g class="th-ico th-ico-inv">`, CSS `stroke:#fff;
  color:#fff`), a name bar (ink) and a horizontal bar (actor blue, lengths 100/72/51/34%, opacities 1/.8/.65/.5). On the right of
  the panel: three small grey source tags (rounded `f-surface s-rule` pills) whose `s-edge` lines converge into the first row
  = "one actor, resolved across crawlers".
- **crime** [k-official + k-victim]: left, an official-record clipboard (panel with a clip tab on top, 4 body bars and a round
  `f-official` seal with a white inner ring at the bottom right). Right, the biggest-breaches chart in miniature: a vertical
  spine (`s-rule` 2) with two year pills (small white rounded panels with an ink number bar), and breach bubbles in a row to the
  right of each pill (`f-victim` and `f-official`, varied radii), the biggest one ringed with `s-select` 3.
- **sources** [k-report pipes, k-tool check]: left, three small source tiles stacked (panels ~34×24) with tiny glyphs: RSS arcs,
  a globe (circle + meridian + equator), a document with a folded corner (ink outlines 1.75). Curved `s-report` 2.5 pipes merge
  into a funnel (trapezoid panel), then one pipe into a database cylinder (white body, ink 2.5 outline, `f-select` top
  ellipse), with a small `f-tool` circle carrying a white check mark on the cylinder = verified data.

Add CSS classes you need (`.th .th-ico`, `.th .th-ico-inv`, `.th .f-selink { fill: var(--select-ink); }`,
`.th .s-white { stroke: #fff; }`, `.th .f-white { fill: #fff; }` …) next to the existing `.th` rules; colours only through
classes. Keep the `aria-hidden` / `focusable="false"` SVG, the cards, titles and subtitles unchanged.

**Preview page for Opus**: write `C:\Users\hongj\AppData\Local\Temp\claude\9ab3e8086beb8359\bf94c51a-81be-48c9-a3f5-570eaf0e37fc\scratchpad\v11shots\thumbs.png`
by screenshotting the real app (not a mock): the explore section on three pages so all eight thumbnails appear, at 1280px, and
one at 375px. Name them `thumbs-<page>-1280.png` etc.

## 3. The filter popover, beyond the bubble chart
Today the IIB-style "filter" pill + popover exists only on Crime statistics → Breaches ("The biggest breaches, year by year").
Make it a shared component and use it on three more views.

### 3.1 Shared component `frontend/js/facets.js` (new; load it right after core.js and motion.js, before bubbles.js)
Extract the popover logic from `bubbles.js` into `App.Facets.mount(opts)`; then make bubbles.js use it with no visible or
behavioural change (its existing e2e tests must still pass unmodified).
```
const f = App.Facets.mount({
  id,                      // unique prefix for ids
  label,                   // popover aria-label, e.g. "Filter claims"
  facets,                  // [{ key, label, values: [{ v, label, color? }] }]  (label lower-case, like IIB: "group", "country")
  selected,                // { key: Set|array } initial ticks
  onChange(sel),           // { key: Set } after every tick / Clear
  findAbove: 12,           // a facet with more values than this gets a "Find a <label>…" search box at the top of its list
  footer,                  // optional (sel) => Node, appended after "Clear filters" (used by News for "Show N stories")
});
// f.button  (the pill: <b>filter</b> + count badge + sr-only "(N active)"), f.pop (the popover), f.wrap (button wrapper)
// f.setCounts({ key: { v: n } })  → writes " (n)" per option, disables zero-count options unless ticked, sorts nothing
// f.setFacets(facets)  f.selected()  f.clear()  f.close(refocus)
```
Behaviour to keep from bubbles.js exactly: `aria-expanded` / `aria-controls`; `role="group"` popover; fieldset + legend per
facet; round dot checkboxes (`--dot` colour per value when given); per-option counts; zero-count options disabled (poka-yoke);
"Clear filters" disabled when nothing is ticked; Esc and outside mousedown close it and return focus to the button; listeners
removed when closed or when the controls leave the DOM. New: the per-facet find box (`type=search`, `aria-label="Find a
<facet label>"`, filters that facet's labels by substring, case-insensitive; ticked options always stay visible); within a
facet, options are listed by count descending at first build, then never re-ordered while open (object constancy).
Facets combine as AND across facets, OR within a facet, everywhere. The caller places `f.wrap`, `f.pop` and its own search
input inside a `.bub-controls` row (rename nothing; reuse those classes).

### 3.2 Overview → "Claims" panel (server-side, immediate)
- Controls row: `filter` pill on the left, the existing victim search moved to the right of the row (`.bub-search` style,
  placeholder "search victims…", same aria-label as now). Remove the old `.tablebar` input.
- Facets: `group` (actor id → name), `country` (ISO a2 → `Intl.DisplayNames` name; "Not recorded" for none), `sector`
  (id → sector name; "Not recorded"), `seen by` (crawler source names). Value for "not recorded" is `-`.
- API: `/api/claims` accepts comma-separated `actor`, `country`, `sector` (back-compatible with one value) and a new `seen`
  (comma-separated source names: a claim matches if any of them saw it); max 60 values per parameter, each ≤ 120 chars, else 422.
  New `GET /api/claims/facets` (same window, `q` and filter params) → `{"total": n, "facets": [{"key","label","values":[{"v","label","n"}]}]}`
  where each facet's counts apply the window, `q` and every OTHER facet's selection but not its own (so you can add to a
  facet). Values with n = 0 are included only when selected. Put the counting in queries.py next to `claims_list`
  (`claims_facets`), over the in-memory snapshot rows as `claims_list` does.
- URL: params `group`, `country`, `sector`, `seen` (comma-joined) via `App.setParam`, so reload/back/share keep the filter.
  Existing links that set one `country` / `sector` (map click, sector bars) still work and show up as ticked boxes.
- Ticking applies immediately: refetch facets + the first page of claims (debounce 150ms), reset paging to 0.
- Replace the old "Only Germany. Show all" note with a status line: "Showing 1,234 claims · group: LockBit, Akira · country:
  Germany" and a `Clear filters` link-button; empty when nothing is ticked. Keep `role="status"`.
- When the page is opened with any of these params, open the Claims panel and scroll to it (as now for country/sector).

### 3.3 News & clusters (server-side, deferred with feedforward)
- Replace the three `<select>`s (Source, Category, Group) in the filter bar with the `filter` pill; keep the search box and
  the Apply button for the words; keep Clear filters.
- Facets: `source` (the TYPES keys with their labels and their `--s-*` colours as dots), `category` (LABELS), `group` (actors
  in the window's stories).
- API: `type`, `category`, `actor` accept comma-separated lists (each value validated as today: type pattern, category in
  LABELS, actor ≤ 120 chars; ≤ 30 values) everywhere `filters()` is used — `F` fields become tuples; matching is any-of within
  a field (`stories_in`, `docs_in`, the timeline lane, the summary). Back-compatible with one value.
  New `GET /api/news/facets` → same shape as `/claims/facets`, counts in stories, each facet excluding its own selection.
- Ticking does NOT re-render the page (that would close the popover under the user's hand): it refetches `/news/facets` and
  updates the counts and a footer button inside the popover: **"Show 132 stories"** (feedforward; disabled with "No stories
  match" when 0 — cannot happen if zero-count options are disabled, but guard anyway). Pressing it, or closing the popover with
  Esc / outside click when the ticks changed, applies via `App.go("news", "", {...params, type, category, actor})`.
- The badge shows the number of ticked options. URL params stay `type`, `category`, `actor` (comma-joined).

### 3.4 Actors directory (client-side, immediate)
- Controls row inside the panel: `filter` pill left, name/alias search right (`.bub-search`), replacing the `.tablebar`
  input and the kind `<select>`. Fetch `/actors` without `kind` once and filter in the browser.
- Facets: `kind` (Ransomware operation = `ransomware`, Threat group (ATT&CK) = `threat-group`; use the `.kind` chip colours
  as dots: actor blue for both is fine), `activity` (`window` "Posted claims in this window" = claims > 0, `quiet` "No claims in
  this window" = claims 0 and claims_all > 0, `never` "Never on a leak site" = claims_all 0), `evidence` (`ttps` "Has tools,
  TTPs or CVEs" = ttps > 0, `review` "Needs a review" = review truthy, `none` "Neither").
  Counts computed in the browser with the same other-facets rule.
- URL: `kind`, `act`, `ev` (comma-joined) via `App.setParam`; old `?kind=ransomware` links still work.
- Under the controls, a status line "Showing 212 of 640 actors".

### 3.5 Not added (say why in the report, one line each): Timeline and Graph already filter through their own controls
(lanes / node types); Crime statistics tabs other than Breaches are small fixed tables. Do not add the popover there.

## 4. Tests
Unit (backend/tests, existing patterns and fixtures):
- `/claims` multi-value `actor`/`country`/`sector`/`seen`, `-` for not recorded, back-compat single value, 422 on too many values.
- `/claims/facets`: each facet's counts exclude its own selection and include the others; selected zero values present; `q` applied.
- News: multi-value `type`/`category`/`actor` on `/news/stories` and `/news/summary`; `/news/facets` same rules; invalid value → 422.
E2E (test_e2e.py, explicit timeouts on every wait):
- Overview: open the Claims filter, 4 fieldsets; tick one group → every row's Group cell is that group, badge "1", URL has
  `group=`; reload keeps it ticked; Esc closes and focus returns to the pill; a zero-count option is disabled;
  `#/overview?country=DE` shows the country box ticked.
- News: tick one category → the popover's "Show N stories" button; press it → URL has `category=`, the list's count matches N.
- Actors: tick `kind` Threat group → every row is a threat group; status line updates.
- Bubble chart tests unchanged and passing (proves the refactor).
- Footer: no Research/Datasets links; axe passes on the page bottom (footer contrast).
- Explore: three thumbnails, each an `svg[aria-hidden=true]` containing a `use` whose href is `#i-<page>` of that card, no `<text>`.
- axe on overview with the Claims popover open, and on news with its popover open.

## 5. Report
Files changed/added; deviations with reasons; the hover colour you chose for the Email button with its contrast; verbatim pytest
summary lines (unit run, and each e2e slice); screenshots in
`C:\Users\hongj\AppData\Local\Temp\claude\9ab3e8086beb8359\bf94c51a-81be-48c9-a3f5-570eaf0e37fc\scratchpad\v11shots\`:
footer at 1280 and 375; the explore thumbnails (all eight, see §2); the popover open on overview Claims, news and actors at 1280,
and overview at 375. Take every screenshot after content has loaded. Stop your servers.
