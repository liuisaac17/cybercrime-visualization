# Motion & UX principles for the cybercrime dashboard (v9) — design spec and motion prompts

Designed by Opus 5.5. Format borrowed from prompt-motion.com: each principle is a small "motion prompt" with
**Where**, **Direction**, **Build**, **Gotchas**. Build exactly this; report every deviation with the reason.
This file is also the deliverable doc: copy it into the repo as `docs/motion-ux.md` (keep it current with what you
actually built).

## 0. Ground rules (read first)
- Repo `D:\VT Downloaded Student Google Drive\RESEARCH LABS\TECH FOR HUMANITY LAB\Ransomware\cybercrime-dashboard`,
  branch `motion-ux` (already checked out, based on v8 = `iib-design`). Do NOT commit, push, merge or switch branch.
- Windows, Git Bash, no node (check JS by loading pages in Playwright and reading console errors). Venv `backend/.venv`
  has pytest, Playwright, axe-playwright-python; run tests from `backend/` with `.venv/Scripts/python.exe -m pytest -q`.
  CRLF working tree: keep each file's line endings. Use port 8031+ for your own servers; never touch 8000/8010.
- CSP: `script-src 'self'; style-src 'self'` — no inline `<script>`, no `style="…"` attributes in HTML (JS `el.style.x` is fine).
- Read core.js, charts.js, timebar.js, bubbles.js, graph.js, crime.js, watchlist.js before writing. Reuse `h`, `App.*`, `fmt`.
- New shared module `frontend/js/motion.js` (loaded right after core.js) exporting `App.motion` = { ok(), tokens,
  flip, tweenNumber, hoverIntent, decay }, used by everything below.
- Bump assets `?v=20261203b` → `?v=20261203c`.

### Global motion direction (applies to every item)
Calm, precise, analytical. Motion only ever comes from an element already on screen and goes somewhere meaningful.
Tokens in `:root`: `--ease-out: cubic-bezier(.2,.7,.2,1)`, `--ease-in-out: cubic-bezier(.4,0,.2,1)`,
`--ease-settle: cubic-bezier(.3,1.15,.6,1)` (≤3% overshoot, the only "spring"), `--dur-1: 120ms`, `--dur-2: 200ms`,
`--dur-3: 320ms`. Replace the existing ad-hoc easings/durations in app.css with these tokens (same feel).
**Banned:** glows, particle bursts, crossfades between views, bouncy/elastic easing, shimmer sweeps, camera shake,
parallax, `Math.random` in any layout or motion, motion longer than 320ms (except fling decay), dead time/holds,
anything that animates on every poll or re-render without a data change.
**Reduced motion:** the CSS kill-switch exists; every JS-driven motion (FLIP, tweens, fling, d3 transitions, smooth
scrolling) must check `App.motion.ok()` (= `!matchMedia("(prefers-reduced-motion: reduce)").matches`) and jump to the end state.

---

## 1. Scroll snap
**Where:** (a) the narrow (<900px) page tab row `nav.pages`; (b) the Crime statistics subnav on narrow screens;
(c) the "More to explore" cards below 640px; (d) the time-window preset buttons below 640px.
**Direction:** horizontal rows snap so an item never rests half-cut at the left edge. Never vertical snap on pages.
**Build:** (a)(b)(d) make the row a single horizontally scrolling line: `overflow-x:auto; scroll-snap-type:x proximity;`
items `scroll-snap-align:start; scroll-margin-inline:14px`. On every route render, scroll the active tab into view
(`scrollIntoView({inline:"nearest", block:"nearest", behavior: ok()?"smooth":"auto"})`, only the row, never the page —
use `row.scrollTo` with computed offset, not element.scrollIntoView, so the window doesn't jump).
(c) below 640px the explore grid becomes a carousel: `grid-auto-flow:column; grid-auto-columns:82%; overflow-x:auto;
scroll-snap-type:x mandatory;` cards `scroll-snap-align:center`. The 18% peek of the next card is the signifier (§16).
**Gotchas:** keyboard focus moving into an off-screen card must scroll it in (native behavior; verify). Keep
`scrollbar-width:none` only where §16's edge shadows show there is more.

## 2. Jakob's law (work the way other tools work)
**Where:** global search, popovers, links, tables.
**Build:** (a) `/` and `Ctrl+K` / `⌘K` focus the global search (ignored while typing in an input/textarea/select or
contenteditable; `preventDefault` only when acting). Show a `<kbd>/</kbd>` badge inside the right edge of the search
field (hidden when the field has focus or text). (b) `Esc` closes any open popover/listbox and returns focus to its
opener (search, bubble filter — already; make sure every popover does). (c) External links (`a[target="_blank"]`) get
a trailing `↗` via CSS `::after { content: "↗" / ""; }` (empty alt text so screen readers don't read it), 0.85em,
`--muted`; not on links that are buttons (`.btn`, footer mail button) or thumbnails/cards. (d) Sortable table headers
show the conventional ▲/▼ on the sorted column and a faint ↕ on hover of sortable ones (check what exists first).

## 3. Object constancy
**Where:** (a) any same-view re-render caused by a window/filter change (not a page change): bar rows, KPI numbers;
(b) the bubble chart (filter, search, resize, source switch); (c) the graph page across window changes.
**Direction:** "every state is the same element morphing" — nothing blinks out and back in when it merely changed.
**Build:**
(a) `App.motion.flip`: in core `render()`, when the view (page+rest) is unchanged, before `page.render` snapshot every
`[data-key]` element under `main` (rect, and for `[data-num]` its numeric value). After render, for each new element
with the same `data-key`: apply the inverse transform (translate dx,dy; for bar fills `[data-flip="width"]` use scaleX
old/new from the left edge) and transition to identity over `--dur-3` `--ease-out`. Numbers with `data-num` tween from
the old value to the new (`tweenNumber`, `--dur-3`, formatted with the element's existing formatter: store the
formatter name in `data-fmt` = int|compact|pct). New keys fade/slide in 8px over `--dur-2`; nothing animates on the
first render of a view. Add `data-key`s in charts.js `hbars` rows (key = row name) and the overview KPI values
(key = metric id). Keep it to those; don't key every element on the page.
(b) bubbles.js: keyed d3 join on `id`. Staying bubbles transition `transform` to their new position (`--dur-3`); exiting
ones shrink to r=0 over `--dur-1` then remove; entering ones grow from r=0 over `--dur-2` (no stagger). The simulation
for a re-layout starts from the previous positions of staying nodes (still deterministic: positions come only from data
and previous state). Search fade stays an opacity change (`--dur-1`).
(c) graph.js: keep a module-level `Map(id → {x,y})` of the last layout; when the graph re-renders for the same view,
seed nodes that existed before with their old x/y (and a low alpha, e.g. 0.3) so the picture evolves instead of
re-exploding. Skip fit-to-view animation when most nodes kept their place.
**Gotchas:** cancel running FLIP/tween animations when a new render starts (keep handles). Never FLIP across pages.

## 4. Labor illusion (honest)
**Where:** page loads that take > 1s (crime tabs, graph, overview on a cold cache).
**Direction:** show the real work as it happens — never invent steps or slow things down.
**Build:** wrap `App.api` with a per-render tracker: count requests started/finished for the current render (tie to the
render's AbortController). If the render is still running after 1000ms, show a "work card" at the top of `#main`
(`role="status"`, `aria-live="polite"`): title "Loading <Page title>", a checklist of the real stages:
1. "Asking the local server" (✓ when the first response arrives),
2. "Answers received: N of M" (updates live),
3. "Drawing the charts" (✓ when `page.render` resolves).
Under it a 3px progress rail (§7). For context add one factual line from `meta`: e.g. "45,657 claims and 7,475 stories
in the database". Remove the card the moment rendering finishes (respecting §13's minimum).
**Gotchas:** no fake percentages, no timers that advance by themselves. The card lives outside the elements the page
replaces, or is removed before `page.render` writes — choose robustly.

## 5. Poka-yoke (make mistakes impossible)
**Build:**
(a) Window dates: set `min`/`max` on `#d-start`/`#d-end` to the data extent from `meta` (first and last date the
timebar knows); keep the existing reversed-range message. Presets whose range has no data are not shown (check
`presets()`; only hide if truly empty).
(b) Watchlist add: normalise the term (§18) and compare against existing terms case-insensitively as the user types;
if it is already on the list, disable "Add" and show inline "Already on your watchlist" (`aria-describedby`). Too short
(< 2 chars after trimming) → Add disabled with the hint.
(c) Bubble filter: each option shows its count given the other facet's current selection, e.g. "Theft (3)"; an option
whose count is 0 is disabled (`disabled` on the checkbox, dimmed label) so the filter can never produce an empty chart;
"Clear filters" disabled when nothing is ticked.
(d) Timebar: dragging cannot produce a window shorter than 1 day or outside the data extent (check; enforce if missing).

## 6. Hover delay
**Where:** chart tooltips (`App.tip`), graph node highlight, explore-card lift.
**Direction:** no tooltip flicker while the pointer crosses a chart; no lag once the user is reading.
**Build:** `App.motion.hoverIntent` used by `App.tip.show/hide`: first show waits 90ms of the pointer resting on a
target; once a tooltip has been visible, moving to another target within 300ms shows instantly ("warm" mode); hide
waits 120ms (cancelled if the pointer enters another target). Keyboard focus shows immediately (no delay).
Explore card hover lift uses `transition-delay: 60ms` on hover-in only.
**Gotchas:** touch: tap shows immediately. Don't delay `aria` announcements.

## 7. Goal gradient
**Where:** (a) the work card's progress rail (§4); (b) the sticky context bar's section progress (§10).
**Direction:** visible progress toward done, honest, filling faster as it nears the end only because the work does.
**Build:** (a) rail width = (answered + drawn) / (requests + 1), starting at an endowed 8% when the card appears;
transitions width `--dur-2`. (b) the context bar shows "Section k of N" for the page's top-level panels (`.panel` and
section headings directly in `#main`) plus a 2px rail = fraction of those sections whose top has been scrolled past;
the rail fills to 100% when the last section is in view.

## 8. Spatial model
**Where:** page changes, crime subnav tabs, list → detail.
**Direction:** the dashboard is a map: the sidebar is a vertical list, subtabs are a horizontal row, details are one
level "in". Motion tells you where you went.
**Build:** replace the single `page-enter` animation with a direction-aware one (`--dur-2`, `--ease-out`, 12px):
going to a page lower in the sidebar → content enters from below; higher → from above; crime subtab to the right →
from the right; to the left → from the left; list → detail (`rest` gains an id, e.g. `#/actors/<id>`) → from the right;
detail → list → from the left. Opacity 0→1 with the move (that's a reveal, not a crossfade: the old view is not
animated out). The sidebar marker already slides; keep it.

## 9. Tesler's law (the system absorbs the complexity)
**Build:** (a) Empty-window states on Crime statistics: where `whyEmpty` says a dataset ends before the window, add a
button "Show its last 12 months (to <Mon YYYY>)" that sets the window to [last − 365 days, last] for that dataset.
(b) Search normalisation (§18) so analysts don't have to re-fang/re-format. (c) URL dates like `2025-1-5` are
normalised to `2025-01-05` instead of falling back to the default window.

## 10. Sticky headers
**Where:** a compact context bar for the main column; existing sticky table headers stay.
**Build:** when the time-window section (`section.window`) has scrolled out of view (IntersectionObserver), a 44px
bar slides down (`translateY(-100%)→0`, `--dur-2`) and sticks to the top of `.main-col` (full main-column width; at
<900px the top of the viewport). Content, left → right: page title, then " · " and the title of the section in view
(§7b, `aria-live` off); centre: the window "28 Nov 2025 – 27 Nov 2026 · 365 days"; right: "Change window" button that
smooth-scrolls (if ok()) back to the window section and focuses `#d-start`. Bottom: the 2px section rail (§7b).
Background `--surface` at 96% with a bottom `--rule` border, no blur. While it shows, set
`document.documentElement.style.scrollPaddingTop = "52px"` (and panels `scroll-margin-top`) so focused or jumped-to
elements are never hidden under it (WCAG 2.4.11). Hidden in print. Not shown on pages shorter than 1.5 viewports.

## 11. Feedforward (show what an action will do before it's done)
**Build:** (a) Preset buttons: on hover (after the §6 delay) or focus, the timebar draws a dashed ghost outline of the
preset's range and the window label shows "→ 1 Jan 2026 – 27 Nov 2026 (331 days)" in `--muted`; removed on leave/blur.
(b) The bulk-claims "Leave them out" button states its effect: "Leave them out (−836 claims)" (use the number already
in the note). (c) Bubble filter counts (§5c). (d) Search: when normalisation changed the query, the results list starts
with a line "Searching for CVE-2024-3400" (§18). (e) The "Change window" button in §10 and external-link arrows (§2c).

## 12. Fling (momentum)
**Where:** (a) moving the timebar window by dragging it; (b) panning the graph canvas.
**Direction:** released with speed, it keeps gliding and slows to a stop, like a physical object; never bounces.
**Build:** `App.motion.decay(v0, onFrame, {friction: 0.92 per 16ms, minV: 0.02px/ms})` with rAF; velocity = average
of the last 80ms of pointer moves. (a) timebar: on release of a window *move* drag with |v| > 0.25 px/ms, glide the
window; clamp at the data extent (stop dead at the edge); live-update the brush and label while gliding; call
`setWindow` once when it stops (and snap to whole days). A new pointerdown cancels the glide. Resizing a handle never
flings. (b) graph: on the end of a background pan (d3.zoom "end" with a mouse/touch source event and no scale change),
continue `zoom.translateBy` with the decayed velocity; any new pointerdown/wheel cancels it.
**Gotchas:** no fling when `!ok()`. Keyboard paths unchanged.

## 13. Spinner delay
**Build:** core `render()`: don't dim (`body.loading`) immediately; add it only if the render is still running after
400ms. The work card (§4) appears after 1000ms. Once the dim or card is shown, keep it at least 500ms (no flash) —
but never delay showing finished content beyond that. Same rule for bubbles.js' own "Loading…" message (show after 400ms).
`aria-busy` stays immediate (it costs nothing visually).

## 14. Common region
**Build:** (a) The overview KPI facts (the row with 12,499 / 210 / +19% …) sit in one region: `--surface` background,
1px `--rule` border, radius `var(--r)`, 16px padding — separate from the bulk-claims note beneath. (b) The bubble chart
controls (size, filter, search) sit in one region bar: `--well` background, radius, 8px padding; the legend directly
under it. (c) The time-window section: presets grouped in a segmented region (shared `--well` background, the active
one `--surface` with border, like `.seg` elsewhere); the From/to dates grouped with a small "Custom range" label.

## 15. Recognition rather than recall
**Build:** global search: on focus with an empty field, the listbox shows "Recent" — the last 6 queries the user ran
and results they opened (label + kind chip), stored in localStorage `search-recent` (dedup, newest first), with a
"Clear recent searches" button. When there's no history, show "Try" with 3 example chips built from live data:
the top actor in the current window (from `meta` or the overview API if cheap), a recent CVE, and "LockBit". Same
keyboard model as results (arrows/Enter/Esc). Never store more than 6; nothing leaves the browser.

## 16. Signifiers
**Build:** (a) Horizontal scrollers (`.scrollable` wrappers from `markScrollables`, the narrow tab rows, the explore
carousel) show edge shadows (CSS mask or pseudo-element gradients from `--page`/`--surface`) on the side(s) where more
content exists; toggle classes `.more-left` / `.more-right` on scroll/resize. (b) Timebar window: draw 3 short grip lines
on each handle and on the window's centre; `cursor: grab` → `grabbing` while dragging; `title`/tooltip "Drag to move the
window, drag an edge to resize". (c) Graph canvas: `grabbing` cursor while panning. (d) Clickable bubble (leak-site
ringed) shows `cursor:pointer` and the tooltip ends with "Click to open <actor>".

## 17. Proximity
**Build:** spacing scale tokens `--s1:4px --s2:8px --s3:12px --s4:16px --s5:24px --s6:32px`. Apply in the areas this
work touches: panel header (title → takeaway 4px, takeaway → caveat 8px, caveat → body 16px), the bubble control bar
→ legend 8px → chart 16px, window section rows. Labels sit closer to their own control than to the next one (check
the From/to date labels). Don't restyle untouched pages.

## 18. Postel's law (liberal in what you accept)
**Build:** in the backend search endpoint (find it in api.py), normalise the query before searching and return
`normalized` in the response when it differs: NFKC; trim; collapse whitespace; smart quotes → plain; refang IoCs
(`hxxp`→`http`, `hxxps`→`https`, `[.]`/`(.)`/`{.}`/` dot `→`.`, `[:]`→`:`, `[@]`/` at `→`@` only inside something that
looks like a domain/email); CVE ids in any spacing/case/separator (`cve 2024 3400`, `CVE_2024_3400`, `cve20243400`) →
`CVE-2024-3400`; bitcoin/eth addresses untouched apart from trimming. Unit tests in `backend/tests/test_search_normalize.py`.
Frontend shows the "Searching for …" line (§11d). The watchlist add (§5b) uses the same normalisation (expose it via
the existing API or a tiny `/api/normalize?q=` endpoint — your call; say which).

## 19. Aesthetic-usability
**Build:** the polish that makes all of the above feel like one system: tokens applied consistently; pressed state on
buttons (`:active { transform: translateY(1px) }`, `--dur-1`); focus rings consistent (`2px solid var(--focus)`,
offset 2px) on every new control; skeleton panels for a page's first load (grey `--well` blocks shaped like panels,
calm opacity pulse 1.4s, none if !ok()) inside the work card's place before data arrives; no layout shift when the
sticky bar, work card or tooltips appear (reserve space or overlay).

---

## Tests (add; keep the suite green)
- pytest unit: `test_search_normalize.py` (refang, CVE forms, NFKC, untouched hashes/addresses).
- e2e (follow test_e2e.py patterns; CSP blocks string-eval waits):
  - `/` and Ctrl+K focus search; Esc returns focus; recent searches appear on focus after one search.
  - search "hxxp://example[.]com"-style query shows the "Searching for" line.
  - delayed API (Playwright `page.route` adding ~1.5s to `/api/crime/**`) → work card with "of" counter appears, then
    disappears when done; a fast page never shows it.
  - sticky context bar appears after scrolling the overview past the window section, and "Change window" focuses `#d-start`.
  - at 375px: explore section computed `scroll-snap-type` contains `x`; nav row likewise.
  - bubble filter: an option with count 0 is disabled; counts are shown.
  - watchlist: typing an existing term disables Add with the hint.
  - reduced motion (`page.emulate_media(reduced_motion="reduce")`): changing the window performs no FLIP (no element
    with a running animation: `document.getAnimations().length === 0` after render settles).
  - axe on overview with the sticky bar visible and with the search "Recent" list open.

## Report
Files changed/added; per principle 1–19 one line "done / partial / skipped — why"; deviations; full-suite pytest
summary line verbatim; screenshots (after content has loaded) in
`C:\Users\hongj\AppData\Local\Temp\claude\9ab3e8086beb8359\bf94c51a-81be-48c9-a3f5-570eaf0e37fc\scratchpad\v9shots\`:
sticky bar on overview (1280), work card (delayed API), search Recent list, bubble filter with counts/disabled, 375px
explore carousel, timebar ghost feedforward on a preset hover. Stop your servers afterwards.

---

# As built (v9)

What the code in this repository actually does, and where it departs from the design above. Everything above still describes
the intent; this section is the record.

## Files
- New: `frontend/js/motion.js` (`App.motion`: `ok`, `tokens`, `flip` {snapshot, play, cancel}, `tweenNumber`, `hoverIntent`, `decay`,
  `velocity`, `behavior`), `frontend/js/workcard.js` (`App.loading`: spinner delay, work card, skeleton, goal-gradient rail),
  `frontend/js/contextbar.js` (`App.ctx`: sticky context bar and section progress), `backend/app/searchnorm.py`
  (`normalize_query`), `backend/tests/test_search_normalize.py`, this file.
- Changed: `frontend/app.css` (tokens, a "v9" block at the end), `frontend/index.html`, `frontend/js/core.js`, `charts.js`,
  `timebar.js`, `bubbles.js`, `explore.js`, `pages/overview.js`, `pages/graph.js`, `pages/crime.js`, `pages/watchlist.js`,
  `backend/app/api.py` (`/api/search` returns `normalized`; new `/api/normalize`), `backend/app/watchlist.py` (terms are
  normalised with the search rules), `backend/tests/test_e2e.py`. Assets are `?v=20261203c`.

## Principle by principle
1. **Scroll snap.** `nav.pages` (<900px), `.subnav` and `#presets` (<640px) are single scrolling lines with `x proximity`
   snapping; `.xgrid` (the scroller inside "More to explore") is an `x mandatory` carousel of 82% cards below 640px. On every
   route render the active tab is brought into view by scrolling only its row (`App.revealIn`), aligned to the item's start so it
   never fights the snap point.
2. **Jakob's law.** `/` and Ctrl/Cmd+K focus the search (ignored while typing in any field, a dialog is open, or a modifier other
   than Ctrl/Cmd is held); a `/` badge sits in the field; Escape closes the list and gives focus back to where it came from. The
   graph's pickers also close on Escape. `a[target=_blank]` gets a CSS `↗` with empty alt text; sortable headers show ▲/▼ and a
   faint ↕ on hover or focus.
3. **Object constancy.** `core.render()` snapshots every `[data-key]` under `main` when the same view is drawn again and plays the
   FLIP afterwards (`App.motion.flip`); bar rows (name, fill, number) and the overview KPI numbers are keyed. Bubbles are one
   persistent svg with a keyed join on the record id (stay: glide, leave: shrink, arrive: grow) and the simulation starts from the
   previous positions. The graph keeps the last positions and zoom for the same centre node and starts at alpha 0.3.
4. **Labor illusion.** `App.api` counts requests asked and answered for the running render only. After 1s the work card lists
   "Asking the local server", "Answers received: N of M", "Drawing the charts", with one fact from `meta`.
5. **Poka-yoke.** Presets are clamped to the data and dropped if empty; the date fields carry min/max from `meta`; the watchlist
   form disables "Watch" for a duplicate or a too-short term; bubble filter options show counts and are disabled at zero;
   the time bar clamps every drag to the data (a window is at least one day, dates being inclusive).
6. **Hover delay.** `hoverIntent` behind `App.tip`: 90ms first show, instant within 300ms ("warm"), 120ms hide; focus and touch are
   immediate. Explore card lift waits 60ms on hover-in only.
7. **Goal gradient.** The work card's rail starts at 8% and is (answered + drawn) / (requests + 1); the context bar rail is the
   share of sections scrolled past, full when the last one is in view.
8. **Spatial model.** `main[data-dir]` below / above (sidebar order), right / left (crime sub-tabs in tab order; list to detail and
   back); the old view is not animated out.
9. **Tesler's law.** "Show its last 12 months (to Mon YYYY)" in Crime statistics empty states; the search and watchlist read
   queries liberally; `2025-1-5`, `2025/01/05` and `20250105` in the address become `2025-01-05`.
10. **Sticky headers.** `#ctxbar`, fixed at the top of the main column, shown by an IntersectionObserver on `section.window`.
11. **Feedforward.** Preset hover/focus draws a dashed ghost on the time bar and previews the dates in the window label; the bulk
    button says "(−N claims)"; filter counts; "Searching for …"; the arrows on external links.
12. **Fling.** `decay()` for the time bar's window move and the graph's background pan; no fling when motion is reduced.
13. **Spinner delay.** Dim after 400ms, card after 1s, each held at least 500ms; the bubble chart's "Loading…" after 400ms and the
    chart on screen stays (dimmed) while a new source loads.
14. **Common region.** Overview KPI facts, bubble controls bar and the time-window presets/dates are each one region.
15. **Recognition.** `search-recent` in localStorage (max 6): queries run and results opened, plus "Clear recent searches";
    with no history, "Try" chips from live data (top actor in the window, a recent CISA KEV CVE, LockBit).
16. **Signifiers.** `.edge.more-left/.more-right` fades on every sideways scroller; grips and `grab`/`grabbing` on the time bar;
    `grabbing` while panning the graph; "Click to open <actor>" on clickable bubbles.
17. **Proximity.** Spacing tokens `--s1`..`--s6`, applied to panel heads, the bubble control bar and legend, the window section.
18. **Postel's law.** `backend/app/searchnorm.py`; `/api/search` returns `normalized` only when it changed the query.
19. **Aesthetic-usability.** Pressed state, one focus ring, skeleton blocks in the work card on a page's first load, no layout shift
    from the card, the bar or the tooltips.

## Deviations from the spec
- The work card is a sibling just before `<main>` (a zero-height sticky wrapper, `#work`), not a child of `#main`: pages replace
  `#main`'s children, and this way the card is never wiped mid-render.
- The context bar is `position: fixed` (left edge at the sidebar's width above 900px) rather than `sticky` inside `.main-col`,
  because `.main-col` is `display: contents` on narrow screens.
- The Crime sub-nav row scrolls below 640px (the breakpoint it already used), not at every "narrow" width.
- `/api/normalize?q=&kind=` is the watchlist's route to the normalisation (kind applies the watchlist's own rules, such as
  stripping a scheme and `www.`).
- A search counts as "run" for the Recent list when the reader commits it (Enter, or leaving the field with results shown), so
  half-typed prefixes are not stored.
- `" at "` becomes `@` only when the whole query is `name at domain.tld`; `" dot "` becomes `.` only before a real TLD.
- Section progress text ("Section k of N") is hidden below 640px; the title, window and button stay.

## Round 2 changes
- **Work card, two shapes (§4/§13).** A view change (page, sub-tab or detail differs): when the card appears the old `#main` is
  hidden (`main.stale`, `visibility: hidden`, no animation) and the card takes the full column width where `<main>` starts, with the
  skeleton under it. The same page drawn again (window or filter change): no skeleton; a one-line strip ("Loading Overview ·
  Answers received 1 of 3") with the rail, drawn in `<main>`'s top padding, so it covers nothing; the page below is dimmed as before.
  `#work` is no longer sticky.
- **Context bar** background is opaque `var(--surface)` (it was 96%, so page text showed through).
- **Search normalisation (§18)** only changes bracketed forms: `[at] (at) {at} [@]` become `@`, `[dot] (dot) {dot} [.]` become `.`.
  A bare " at " or " dot " is never touched ("look at example.com", "acme dot com" stay as typed and get no `normalized`). The
  watchlist uses the same function. This replaces the earlier TLD-based rule listed under Deviations.
- **Preset feedforward (§11a)** no longer replaces the window text. The current text stays; the preview ("→ 1 Jan 2026 – 27 Nov 2026
  (331 days)") is a separate muted italic span, `#window-ghost`, placed just under it and out of the flow, because a preview that
  widened the title reflowed the presets between mouse-down and mouse-up and swallowed the click. (Fling still previews the
  gliding window in the label itself.)
- **Recent searches (§15):** a past query shows a small history clock (inline SVG, `aria-hidden`) and the query; opened results keep
  their kind chip. The empty-field list opens only once it has options (a listbox needs at least one).
- **Promo strip:** `--promo-grad` is Virginia Tech Chicago Maroon `#861F41` to Burnt Orange `#E5751F` (the footer's top rule follows);
  strip text white, 19px, 700; the button is white with `#861F41` text, `#fde9d9` on hover/focus; white focus rings. White on the
  gradient under the first and last characters of the text: 8.6:1 and 3.2:1 at 1280px (8.7:1 and 3.5:1 at 375px); the large-text
  minimum is 3:1. The button got more padding and the search list is 400px wide so the open list never leaves less than 24px of it
  clear (WCAG 2.5.8).
- **Tests:** every wait in the new e2e tests has an explicit 15s timeout (`set_default_timeout`), and the delayed-API routes pause
  with `page.wait_for_timeout` instead of blocking `time.sleep`.
