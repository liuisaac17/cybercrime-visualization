# v12 "unslop": a dashboard that looks made by people, not generated — build spec

Designed by Opus 5.5 after a walk through all eight pages at 1440×900. Build exactly this; report every deviation with the reason.

## Why (the evaluation)
What makes the current build read as AI-generated:
1. **Eyebrows everywhere.** Every page opens with a grey, uppercase, letter-spaced line ("OVERVIEW · 28 NOV 2025 TO 27 NOV 2026",
   "KNOWLEDGE GRAPH"), and the footer headings and "CUSTOM RANGE" do the same. It's the single most recognisable template tell, and
   it repeats what the time-window bar and the context bar already say.
2. **A two-colour gradient banner** (maroon → orange) across the top of every page.
3. **Grey on grey.** Body text is #3f464e / #5a6068 on a #f6f6f3 page with #ffffff panels: low tonal contrast, so nothing pops.
4. **Card soup.** Every block is the same white box with a 1px pale border and 4px radius; the sidebar, header, panels and page all
   share near-identical light tones, so the eye has no anchor.
5. **Timid controls.** The main buttons ("Find connection", "Apply", "Change window") are small, thin and easy to miss; tabs and
   presets are pale outlines.
6. **No sign of a person** behind it, and nothing shows how the tools work until you happen to try them.

The fix, in one line: black text, a darker canvas with white panels on it, a dark sidebar, bold tabs, loud primary buttons,
editorial (FT/Economist-style) panel rules instead of floaty cards, no eyebrows, no gradient, a pixel-art mascot, and small
demonstrations that show the search, the time window and the explore cards working.

## 0. Ground rules (all agents)
- Repo `D:\VT Downloaded Student Google Drive\RESEARCH LABS\TECH FOR HUMANITY LAB\Ransomware\cybercrime-dashboard`, branch
  `v12-unslop` (checked out). Do NOT commit, push, merge or switch branch.
- Windows, Git Bash; `node --check` works. Venv `backend/.venv`; run pytest FROM `backend/`. Keep the line endings each file has.
- Servers: only your own port (A 8041, B 8042, C 8043), started as
  `backend/.venv/Scripts/python.exe -m uvicorn app.api:app --host 127.0.0.1 --port <p> --app-dir backend` (with
  `NEWS_BOOTSTRAP=0`), run in the background; stop them by port when done (PowerShell
  `Get-NetTCPConnection -LocalPort <p> | % { Stop-Process -Id $_.OwningProcess -Force }`). Never touch ports 8000/8010.
- CSP: no inline scripts or `style=` attributes in HTML (JS `el.style.x` / `style.setProperty` is fine). SVG presentation
  attributes (`fill="#…"`) are fine. Data-derived text only via `textContent` / `h(..., {text})`.
- `index.html` is already done by Opus (version bump to `?v=20261206a`, `alive.css` + `js/alive.js` linked, the empty
  `<div class="pixel-pal" aria-hidden="true"></div>` in `.foot-base`, ctxbar "Change window" now `.btn small`). Do not edit it;
  if you need a change there, report it.
- **File ownership (never edit another agent's files):**
  - **Agent A (visual system):** `frontend/app.css`, `scripts/contrast-check.py`.
  - **Agent B (personality and "in action"):** `frontend/alive.css` (new), `frontend/js/alive.js` (new), `frontend/js/explore.js`.
  - **Agent C (page code and tests):** `frontend/js/core.js`, `frontend/js/pages/*.js`, `frontend/js/facets.js`,
    `frontend/js/contextbar.js`, `frontend/js/promo.js`, `backend/tests/test_e2e.py`.
- Avoid stalls: never run a command that stays silent for more than ~4 minutes; e2e in `-k` slices with `-v` and a timeout;
  one pytest at a time (only C runs e2e).
- Accessibility is a requirement, not a polish step: WCAG 2.2 AA contrast for every new pair (text 4.5:1, UI/large 3:1),
  visible focus on every background (including the dark sidebar), targets ≥ 24×24 px, everything that moves honours
  `prefers-reduced-motion: reduce` (jump to the end state), and anything that moves on its own stops within 5 s.

## 1. Agent A — the visual system (`app.css`, `scripts/contrast-check.py`)

### 1.1 Tokens (`:root`)
| token | old | new | note |
|---|---|---|---|
| `--ink` | `#14181d` | `#0b0d10` | "make text black" |
| `--ink-2` | `#3f464e` | `#0b0d10` | body copy is black too; keep the token so nothing breaks |
| `--muted` | `#5a6068` | `#454b52` | only for chart tick labels, placeholders, table meta; must pass 4.5:1 on `--page`, `--surface`, `--well` |
| `--page` | `#f6f6f3` | `#e7e4dc` (tune within `#e4e1d8`–`#ebe8e1` until every TEXT/UI token passes on it) | the darker canvas the white panels sit on |
| `--rule` | `#dddbd4` | `#c9c5ba` | panel and control borders read as lines, not haze |
| `--well` | `#f0f0ec` | `#f2f0ea` | wells inside white panels |
| new `--side-bg` | — | `#111418` | sidebar and the narrow-screen tab row |
| new `--side-ink` | — | `#ffffff` | sidebar text and icons |
| new `--side-muted` | — | `#c3c8ce` | sidebar subtitle and the freshness line (≥ 4.5:1 on `--side-bg`) |
| new `--side-hover` | — | `#262b31` | sidebar hover |
| new `--cta` | — | `#E5751F` | VT Burnt Orange: primary buttons and the active sidebar item |
| new `--cta-hover` | — | `#F08A3C` | |
| new `--cta-ink` | — | `#0b0d10` | text on `--cta` (≥ 4.5:1 on both `--cta` and `--cta-hover`) |
| `--promo-grad` | gradient | **remove** | no gradients anywhere |

Extend `scripts/contrast-check.py`: add a `PAIRS` list checked explicitly (fg, bg, need) for
`side-ink/side-bg 4.5`, `side-muted/side-bg 4.5`, `cta-ink/cta 4.5`, `cta-ink/cta-hover 4.5`, `cta-ink/side-bg` is not a pair,
`ink/cta 4.5` (same value as cta-ink), `cta/side-bg 3.0` (the active pill against the sidebar), `focus/page 3.0`, plus the
white-focus-ring-on-sidebar pair (`#ffffff` on `--side-bg`). The script must exit non-zero on any failure and print every ratio.
Run it and paste the output in your report.

### 1.2 Sidebar: a dark rail (desktop) and a dark tab row (< 900px)
- `.sidebar` background `--side-bg`, no right border. `.mark` text `--side-ink` weight 800 17px; `.mark small` `--side-muted` 12px 500.
- `nav.pages a`: `--side-ink`, weight 600, 15px, padding 10px 14px, min-height 40px; `.ico` colour `--side-ink` (all states).
  Hover: background `--side-hover`. Focus ring on the dark rail: `outline: 2px solid #ffffff; outline-offset: 2px`.
- Active page: an **orange filled pill** — the `.nav-ind` slider (Agent C makes core.js size it to the whole link on desktop)
  is `background: var(--cta); border-radius: var(--r); z-index: 0`, and links sit above it (`position: relative; z-index: 1`).
  The active link text is `--cta-ink`, weight 750, and its icon `--cta-ink`. Without the indicator (`nav.pages:not(.has-ind)`)
  the active link itself gets the orange background. Keep the existing transitions on `.nav-ind`.
- `.nav-badge`: background `--cta`, colour `--cta-ink`; on the active link: background `--cta-ink`, colour `--cta`.
- `.fresh` text `--side-muted`; its status dot keeps its meaning colours but must have 3:1 against `--side-bg` (adjust the
  dot colours if needed and report them).
- **Below 900px** the rail becomes the tab row: `nav.pages` background `--side-bg`, links `--side-ink`, active link
  `box-shadow: inset 0 -4px 0 var(--cta)` and weight 750; the `.nav-ind` there is the 4px orange underline (C sets its height
  to 4px in that mode). `.mark` in the narrow top bar stays on `--surface` with `--ink` text (it sits in the white header row).
- Scrollbar of the rail: `scrollbar-color: #3a4048 var(--side-bg)`.

### 1.3 Type: black, bigger, bolder
- `body` colour `--ink`. Every rule that sets `color: var(--ink-2)` or `var(--muted)` on **reading text** becomes `--ink`:
  `.sub`, `.note`, `.facts span`, `.window-title span`, `th`, table cells, `.data-notes`, list meta, card descriptions.
  `--muted` stays only on chart tick text, the crawler-change italic labels, placeholders and `.empty`.
- `.lede` (each page's h1): weight 800, `clamp(26px, 2.6vw, 36px)`, `letter-spacing: -.02em`, colour `--ink`.
- `h2`: weight 760, 19px, `letter-spacing: -.01em`. `h3`: weight 700, 15.5px.
- `.facts b`: weight 820, 26px. `.facts span`: 14px, `--ink`.
- `th`: weight 750, `--ink`, `border-bottom: 2px solid var(--ink)`, background `--surface`.
- **No uppercase, no letter-spaced small caps anywhere.** Delete the `.eyebrow` rule. Add `.backlink` (the "← All actors" link
  C will emit): `display: inline-block; margin: 0 0 8px; font-weight: 650; font-size: 14px`. `.dates-label`: no transform,
  no letter-spacing, 13.5px, weight 650, `--ink`. Footer `.site-foot h2`: no transform, no letter-spacing, 16px, weight 760
  (colour unchanged). `.ft-h` (if styled uppercase anywhere) likewise. Search the whole file for `uppercase`,
  `letter-spacing: .0` and `small-caps` and remove each one used on text (keep letter-spacing ≤ 0 tightening on headlines).

### 1.4 Panels: editorial rules instead of floating cards
- `.panel`: background `--surface`; `border: 1px solid var(--rule)`; **`border-top: 3px solid var(--ink)`**; radius
  `0 0 var(--r) var(--r)`; padding unchanged. `.panel.flat` unchanged.
- `.window` (time window box): `border: 2px solid var(--ink)`, radius `var(--r)`, background `--surface`.
- Explore cards, story cards and any other white card component (search the file: `.xcard`, `.card`, `.story`, `.tile`…)
  get the same 3px ink top rule so the system is consistent. Popovers, the search results list and the dialog get a crisp
  edge instead of a soft blur: `border: 2px solid var(--ink); box-shadow: 4px 4px 0 rgba(11, 13, 16, .9)`.
- `.top` (header): `border-bottom: 2px solid var(--ink)`. `.ctxbar`: `border-bottom: 2px solid var(--ink)`.
- Search box `.find input`: height 44px, `border: 2px solid var(--ink)`, 15.5px, padding 0 40px 0 14px,
  width `min(520px, 62vw)`; placeholder colour `--muted`; focus = the standard ring.

### 1.5 Buttons: impossible to miss
- `.btn` (primary): background `--cta`, colour `--cta-ink`, `border: 2px solid var(--ink)`, `box-shadow: 3px 3px 0 var(--ink)`,
  weight 750, 15px, min-height 40px, padding 8px 18px, radius `var(--r)`, `display: inline-flex; align-items: center;
  justify-content: center; gap: 8px`. Hover: background `--cta-hover`. `:active`: `transform: translate(2px, 2px);
  box-shadow: 1px 1px 0 var(--ink)` (replace the current `translateY(1px)` rule for `.btn` only). Focus: the standard ring
  with `outline-offset: 3px`.
- `.btn.small`: min-height 34px, padding 5px 12px, 13.5px, shadow `2px 2px 0`.
- `.btn.secondary`: background `--surface`, colour `--ink`, `border: 2px solid var(--ink)`, no shadow, weight 650;
  hover background `--well`.
- `.graph-tools button` currently shares the `.btn` rule; give it the secondary look unless C marks it `.btn`.
- `.toggle` (the "Table" switches, "Later"): `border: 1.5px solid var(--ink)`, colour `--ink`, weight 650, 13px,
  min-height 28px, padding 3px 10px; hover background `--well`.
- Disabled: `opacity: .45; box-shadow: none; cursor: not-allowed`.
- Promo CTA (`.promo .promo-cta`): keep white with maroon text, add `border: 2px solid #0b0d10; box-shadow: 3px 3px 0 #0b0d10`,
  weight 800, and the same pressed state as `.btn`.

### 1.6 Tabs and segmented controls
- **Presets** (`.window .presets`): one segmented bar — container `display: inline-flex; gap: 0; border: 2px solid var(--ink);
  border-radius: var(--r); overflow: hidden`; buttons: no border except `border-left: 1px solid var(--ink)` between them,
  background `--surface`, colour `--ink`, weight 600, padding 6px 12px, min-height 34px; hover `--well`;
  `[aria-pressed="true"]`: background `--ink`, colour `#ffffff`, weight 750. Focus ring must stay visible: inset
  (`outline-offset: -4px; outline-color: #ffffff` on the pressed one, `--focus` on the others).
- **`.subnav`** (Crime statistics sections and any other sub-tab row): links weight 650, colour `--ink`, `border: 2px solid
  var(--ink)`, background `--surface`, min-height 36px; current: background `--ink`, colour `#ffffff`, weight 750. Remove the
  pale bottom rule under the row; use `border-bottom: 2px solid var(--ink)` instead with `padding-bottom: 12px`.
- Any other tab-like row (News page tabs, graph mode buttons — find them with the selectors `[role="tab"]`,
  `[aria-pressed]`, `.seg`, `.mode`) follows the same pressed = ink fill, white text rule.

### 1.7 Promo strip and footer
- `.promo`: background `#861F41` solid (no gradient), `border-bottom: 4px solid #E5751F`. Everything else unchanged.
- Footer top rule is already solid orange; make sure nothing still references `--promo-grad`.
- `.foot-base`: add `position: relative` and `padding-right: max(var(--foot-px), 104px)` at ≥ 641px so the pixel mascot
  (Agent B) never covers the legal line; at ≤ 640px add `padding-bottom: 84px` instead.

### 1.8 Print and narrow screens
Check the existing `@media print` block still hides the sidebar and that the dark rail never prints. At 375px, 768px, 1024px
and 1440px nothing may overflow horizontally (check `document.documentElement.scrollWidth <= innerWidth` on every page).

### 1.9 Done when
contrast-check passes and its output is in the report; screenshots (or a description of what you checked) of Overview, News,
Graph and Crime at 1440×900 and Overview at 375px; a list of every selector you changed. Do not touch other agents' files.

## 2. Agent B — personality and "in action" (`alive.css`, `js/alive.js`, `js/explore.js`)
`alive.js` is loaded after `explore.js` and before the page scripts' boot; wrap everything in an IIFE, attach to `App` only
as `App.alive = { … }` if C or tests need hooks. All motion goes through `App.motion.ok()` (or the same media query) so
reduced-motion users get the end state. No randomness: rotate by a counter kept in `localStorage`.

### 2.1 The pixel mascot: "Hoot", the night-shift owl
Draw it from this 16×16 map (row 0 at the top). Render as one inline `<svg viewBox="0 0 16 16" width="64" height="64"
shape-rendering="crispEdges">`, one `<rect>` per horizontal run of the same colour (merge runs), created with
`createElementNS`, into the existing `<div class="pixel-pal" aria-hidden="true">` in `.foot-base`. `.` is transparent.

```
K #0b0d10 outline   O #E5751F body    R #b85412 wing    T #F7B27A face/belly   W #ffffff eye   Y #f2c230 beak/feet

r0   ..KK........KK..
r1   ..KOK......KOK..
r2   ..KOOKKKKKKOOK..
r3   .KOOOOOOOOOOOOK.
r4   .KOTTTTOOTTTTOK.
r5   KOTWWWTOOTWWWTOK
r6   KOTWKWTOOTWKWTOK
r7   KOTWWWTYYTWWWTOK
r8   KOOTTTTYYTTTTOOK
r9   KOOOOOOOOOOOOOOK
r10  KORROTTTTTTORROK
r11  KORROTKTTKTORROK
r12  KORROTTTTTTORROK
r13  .KRROTTTTTTORRK.
r14  ..KKKKKKKKKKKK..
r15  ....YY....YY....
```
Frames (only rows 5–7 change; keep each frame as its own `<g>` and switch with a class, not by rebuilding):
- **blink**: r5 `KOTTTTTOOTTTTTOK`, r6 `KOTKKKTOOTKKKTOK`, r7 `KOTTTTTYYTTTTTOK`
- **look-left** (towards the page): r6 `KOTKWWTOOTKWWTOK`

Behaviour: blink for 140 ms every 6 s while the footer is on screen (IntersectionObserver; stop the timer when it isn't).
When the pointer enters `.site-foot` it looks left for 1.2 s, then back. A one-off 2-frame "hop" (translateY -4px then back,
`steps(1)`, 240 ms) when the footer first scrolls into view. With reduced motion: static default frame, no timers.
Place it: `.pixel-pal { position: absolute; right: 24px; bottom: 12px; width: 64px; height: 64px; image-rendering: pixelated; }`
(A gives `.foot-base` `position: relative` and the padding). At ≤ 640px centre it under the legal line
(`left: 50%; transform: translateX(-50%); right: auto`). It is decorative: no focus, no title, `pointer-events: none` on
the SVG (the footer hover is detected on `.site-foot`). Print: hidden.

### 2.2 Search, shown working
On load, if `#find` is empty, not focused, and motion is allowed, **type one example** into the placeholder: start from the
static placeholder `Search stories, actors, victims, CVEs, IoCs`, then over ≤ 2.5 s type ` — try “<example>”` one character every
45 ms, then stop and leave it (no looping; WCAG 2.2.2). Examples rotate per page load from:
`Qilin`, `CVE-2024-21762`, `ShinyHunters`, `Akira`, `LockBit`, `FIFA` (counter in localStorage `alive-search-i`).
Stop immediately (keeping the full text) on focus or input. Reduced motion: set the final placeholder at once. Do not change
the input's label, `aria-*` or value. Also: pressing the example's text is NOT a feature — it's only a hint.

### 2.3 The time window, shown working (first visit only)
Once per browser (`localStorage` `alive-timebar-demo` = `"1"` after it runs or is dismissed), 1.2 s after the first page render
with a visible `#timebar`:
- Add a hint chip anchored above the timebar's yellow window (`.timebar .brushwin` bounding box): ink background, white text,
  13.5px weight 650, a small ▾ notch, text **"Drag the yellow window to pick dates"**, and a 24×24 × close button
  (`aria-label="Dismiss the tip"`). The chip is `role="note"`; it is not announced on its own.
- If motion is allowed, animate a small pixel-style hand cursor (16×16 SVG, ink outline, white fill — draw it yourself with
  rects) from the window's left handle 48px right and back, twice, over 2.4 s total, then it fades out (opacity over `--dur-2`).
  The real window does not move.
- The chip stays until: the close button, any pointer-down or keydown on `#timebar`, or navigation to another page.
  Then it fades and the flag is set.
- Position on scroll/resize via `requestAnimationFrame`-throttled re-measure; hide if `#timebar` is hidden (the "Hide the
  time bar" toggle).

### 2.4 Explore cards, shown working (`explore.js` + `alive.css`)
In the eight thumbnail drawings, mark the data marks so they animate on hover/focus of their card
(`.xcard:hover .th …, .xcard:focus-visible .th …`) and once when the explore section first scrolls into view:
- lines/paths: add `pathLength="1"` and class `th-draw` → `stroke-dasharray: 1; stroke-dashoffset: 1 → 0` over 600 ms
  `--ease-out` (only while animating; the resting state is fully drawn: put the animation on a class `.th-play` that the
  observer / hover adds, and remove it on `animationend`).
- bars/rects: class `th-grow` → `transform: scaleY(0 → 1)` with `transform-box: fill-box; transform-origin: bottom`, staggered
  40 ms per bar (set `--i` with JS `style.setProperty`).
- circles/nodes: class `th-pop` → scale `0.6 → 1` with `--ease-settle`, staggered 30 ms.
Total ≤ 900 ms. Reduced motion: none of it (resting state only). Keep every existing visual and the test expectations about
the thumbnails (read the v11 thumbnail tests in `backend/tests/test_e2e.py` first and keep them passing).

### 2.5 Charts "in action"
Read `js/charts.js` (do NOT edit it). If bar/line charts already animate in on first render, do nothing. If not, report what
you would add and where — Opus will decide; don't touch charts.js.

### 2.6 Done when
`node --check frontend/js/alive.js frontend/js/explore.js` passes; on your port, with motion on and with
`emulateMedia({reducedMotion:'reduce'})`, the mascot, search hint, timebar demo and thumbnail animations behave as above
(describe what you saw); no console errors; nothing overflows at 375px. Report the contracts C needs for tests:
the mascot selector, the localStorage keys, the chip's text and selector.

## 3. Agent C — page code and tests (`core.js`, `pages/*.js`, `facets.js`, `contextbar.js`, `promo.js`, `test_e2e.py`)

### 3.1 Remove every eyebrow
- `App.head(main, lede, sub, opts)` — drop the eyebrow parameter entirely and update every caller (overview, news (both
  calls), crime, graph, actors, sources, timeline, watchlist; grep for others). The h1 text and sub stay exactly as they are.
- The actor profile's `p.eyebrow` with "← All actors" becomes `h("a", { class: "backlink", href: …, text: "← All actors" })`
  (A styles `.backlink`).
- Grep every JS file you own for `eyebrow`, `toUpperCase()` on display text, and `letter-spacing` in JS styles; remove the
  uppercase display (keep `toUpperCase` used for sentence-casing a single first letter).
- Update the comment at core.js `head()`.

### 3.2 The nav indicator becomes the active pill
In `placeNavIndicator` (core.js): on the vertical (desktop) rail, size the indicator to the whole active link
(`width = cur.offsetWidth`, `height = cur.offsetHeight`, translate to its offsetLeft/Top). In the horizontal (< 900px) row
keep the underline but 4px tall (`top = offsetTop + offsetHeight - 4`). Keep the no-anim logic.

### 3.3 Main buttons are primary
Audit each page and promote the page's main action to `.btn` (primary): Graph "Find connection"; News search "Apply";
facets popover "Show …" button; the notice's "Show the new data"; any "Load more"/"Show more" that is the only way to more
rows. The "filter" buttons that open the filter popover: label **"Filter"** (capital F), class `btn secondary small`, with a
funnel icon (inline SVG, `aria-hidden`, 16px, stroke currentColor) before the text, plus the count of active filters in the
label when > 0 (e.g. "Filter · 2") if facets.js already knows it. Secondary actions stay `.btn.secondary` or `.toggle`.
Report the full list of buttons you changed.

### 3.4 Tests (`backend/tests/test_e2e.py`)
Keep the existing suite passing; update anything that relied on the eyebrow or on old classes. Add:
1. `test_no_eyebrows_or_uppercase` — on overview, news, graph, crime, actors and an actor profile: no `.eyebrow` element, and
   no visible text element in `main`, `.window` or `footer` has computed `text-transform: uppercase` (evaluate in page).
2. `test_primary_buttons_stand_out` — on the Graph page the "Find connection" button has a computed background equal to
   `rgb(229, 117, 31)` and a non-`none` box-shadow; on 1440×900 it is at least 40px tall.
3. `test_sidebar_active_pill` — the `.nav-ind` on desktop has the active link's width and height (± 1px) and its background
   is `rgb(229, 117, 31)`; at 800px wide its height is 4px.
4. `test_pixel_mascot` — `footer .pixel-pal[aria-hidden="true"] svg[shape-rendering="crispEdges"]` exists, has ≥ 40 rects,
   and is not focusable; with reduced motion it has no running animations (`document.getAnimations()` filtered to it is empty).
5. `test_search_hint_and_timebar_demo` — with reduced motion: after load the `#find` placeholder starts with
   `Search stories, actors, victims, CVEs, IoCs` and contains `try “`; the timebar tip (selector from B; spec name
   `.tb-tip`) appears on a fresh context, its close button has an accessible name, clicking it removes the tip and sets
   `localStorage['alive-timebar-demo'] === '1'`; a second page load shows no tip.
6. axe: run the existing axe check on overview, graph and crime after the restyle; zero serious/critical violations.

Run order: unit tests (`-q`), then e2e in slices of ≤ 8 tests with `-v` and `timeout 240`. Report pass counts and any failure
with its message. If a failure is in another agent's file, describe it precisely (selector, expected, got) instead of fixing it.

### 3.5 Done when
`node --check` passes on every JS file you touched; unit + e2e pass (or failures are attributed with evidence); the button list
and the eyebrow list are in your report.
