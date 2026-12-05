# v16: an original hero illustration under one spotlight, WebGL liquid glass, a reactor-style loader, the rail mark, data notes as bullets

Opus design spec. Sonnet agents build; Opus reviews. Branch `v12-unslop`, working tree only. **Do not commit, merge, stash, reset or push.**
A forked session is changing `frontend/js/notify.js` and `frontend/js/promo.js` at the same time: **nobody here edits those two files.**

## 0. Decisions

| User point | Decision |
|---|---|
| A hero image like the hooded figure at a laptop with cybercrime icons around it, lit by one key spotlight, not a copy | An **original** SVG illustration drawn in code: a hooded figure at a laptop seen from the front, in our own shapes and proportions (no moustache, no mask, different icon set and layout), with **eight line icons of the crimes this dashboard actually covers**, each joined to the laptop by a dashed line, and **each one a link to the page that holds that data**. One key light from the top-left: a light cone, a rim light on the hood, a shadow cast down-right. |
| Move the big number and the bars below the image | Hero order: corner specs at the top corners, the **illustration** across the top, then the **number** (a little smaller, so the hero still fits about one and a half screens), the **ribbon**, the sentence, and the bottom row (two specs and the dock). |
| Real liquid glass, not CSS blur: drawn per pixel, bends the background at the edges like a lens, rainbow fringe, reacts to moving light | A **WebGL** renderer behind the hero draws the hero's backdrop (the crimson light falloff, the spotlight cone, a faint dot grid) and the **time-window dock as a glass lens over it**: per-pixel refraction that is strongest at the rim, chromatic dispersion (R, G and B sampled at different offsets: a rainbow fringe at the edges), a Fresnel rim and a specular highlight placed by the key light. The light sweeps in once on load (inside the hero's one living moment) and follows the pointer while it is over the hero (user-caused). Everything falls back to the v14 CSS glass. |
| The reactor: where is it, and the Marvel look | It is the loading card, which appears only when a page takes over a second. It gets the **sci-fi power-core look**: a brass bezel with tick marks, glowing segments, a bright core with bloom, a "Charging 58%" readout. It is **styled after, not a copy of**, Marvel's design: no triangle core and no Iron Man name, because this is a public university site. A permanent, smaller one also sits in the sidebar showing the **data charge** (section 5). |
| "CV" in the collapsed rail reads as a résumé | Replace the letters with a **logo mark** (a small original glyph: a radar ring with a sweep and three nodes), with "Cybercrime Visualization" as its accessible name and tooltip. The expanded rail keeps the full name. Spelling the full name out in a 72px rail would need vertical text, which is hard to read. |
| "About the data" and "Machine access" as bullets with complete thoughts and disclaimers | Rewritten as headed bullet lists, every bullet a complete sentence; only statements that are true of this codebase (section 6). |

## 1. Ground rules

Vanilla JS, CSP (no inline `<script>`, no `style=""` in markup; `el.style.setProperty` is fine), keep each file's line endings (check for `\r`), ASCII in JS, `node --check`, **no edits to `backend/tests/`**, never ports 8000/8010, stop your server by port. Ports: I **8071**, G **8072**, R **8073**, S **8074**. Test with a short Playwright script (`backend/.venv` has it), screenshots saved under `C:\Users\hongj\AppData\Local\Temp\claude\s\415463004521\scratchpad` and Read. WCAG 2.2 AA. Reduced motion: final state at once. Report which tests break and what they should assert.

| Agent | Owns |
|---|---|
| **I (illustration + hero layout)** | `frontend/hero.css`, `frontend/js/hero.js`, new `frontend/js/hero-art.js` |
| **G (WebGL glass)** | new `frontend/js/glass.js`, new `frontend/glass.css` |
| **R (reactor)** | `frontend/js/workcard.js`, `frontend/reactor.css`, new `frontend/js/charge.js` |
| **S (shell)** | `frontend/index.html`, `frontend/nav.css`, `frontend/js/sidebar.js`, `frontend/app.css` (only the `.data-notes` rules) |

`index.html` (S) loads: `glass.css` after `reactor.css`; `js/hero-art.js` before `js/hero.js`; `js/glass.js` after `js/hero.js`; `js/charge.js` after `js/sidebar.js`; and every `?v=` becomes `20261210a`. S also adds the empty mount `<div class="side-charge" id="side-charge"></div>` above `#fresh` in the sidebar for R.

### The hero contract between I and G

- I keeps `#hero` as the positioned box with the CSS gradient as its fallback background, and sets on `#hero` (inline via `setProperty`, updated on every fit): `--light-x`, `--light-y` (the key light's position in px from the hero's top-left: top-left area, e.g. 12% / -10%), `--cone-angle` (deg), and on the dock nothing new. Every hero child is `position: relative; z-index: 1` except `canvas.hero-gl`.
- G inserts `canvas.hero-gl` (`aria-hidden`, `position:absolute; inset:0; z-index:0; pointer-events:none`) as the first child of `#hero` when WebGL works, adds `has-gl` to `#hero`, and reads the light variables and the dock's rect (`#hero .hero-dock`) on every resize/fit (observe the hero with `ResizeObserver`; I calls `App.glass && App.glass.update()` after each fit and after each render).
- With `has-gl`, I's CSS: the hero's own background becomes transparent (G draws it), I's SVG light cone is hidden (G draws it), and the dock's CSS glass is off (`background: transparent; backdrop-filter: none; box-shadow: none; border-color: transparent`): G draws the glass under it.
- Without WebGL, or with `prefers-reduced-transparency: reduce`, or `prefers-contrast: more`: G does nothing and v14's CSS glass and I's SVG cone stay.

## 2. The illustration and hero layout (agent I)

`hero-art.js` exports `App.heroArt(opts) -> SVGElement`. Original drawing, flat shapes, crisp:
- **Figure**: a hooded silhouette, head and shoulders, at a laptop seen from behind the screen (we see the lid's back with a small glowing seam, the figure's hood over it). Face area is a dark void (no face, no moustache, no mask). Colours: body `#2A0A0E`, hood inner `#14040A`, laptop lid `#3B0D14` with a `#FDE68A` seam glow line. **Rim light** on the hood's top-left edge: a 3px `#FECACA` stroke segment. **Cast shadow**: a soft dark ellipse/skew down-right on the "desk" line (one direction, matching the light).
- **Spotlight** (SVG fallback, hidden under `has-gl`): a cone from `--light-x/--light-y` widening onto the figure, a linear gradient from `rgba(255,236,214,.22)` to transparent along the cone. No radial blob.
- **Eight icons** around the figure on two arcs (four left, four right), 28px line icons, stroke `#FECACA` 1.75, the one for the period's biggest category in gold `#FDE68A`. Each icon is joined to the laptop by a dashed line (`stroke-dasharray: 4 5`, `#FCA5A5` at .55). Icons (original drawings) and their links:
  1. padlock on a document → Ransomware leak-site claims → `#/overview` claims table anchor or `#/actors`
  2. envelope with a hook → Phishing & identity → `#/crime/phishing`
  3. database with a crack → Data breaches → `#/crime/breaches`
  4. coin with a broken chain → Crypto theft & sanctions → `#/crime/crypto`
  5. burst of arrows at a server → Attacks & DDoS → `#/crime/attacks`
  6. bug → Exploited vulnerabilities (CVEs) → `#/graph` or the CVE view the dashboard has
  7. key with a tag → Credentials and indicators (IoCs) → `#/graph`
  8. megaphone/news sheet → News & clusters → `#/news`
  Each icon is an `<a>` inside the SVG with an accessible name ("Data breaches: 712 in this window" when the count is in data the Overview already has, else just the name), a 44px hit area, a visible focus ring, and a tooltip-like label that appears on hover/focus beside the icon (`#FFF5F5` on `rgba(20,4,8,.85)`, 13px). No counts are invented: use only figures the Overview already fetched (claims, crime summary headline, news total); otherwise no number.
- Size: the illustration spans the hero's inner width, height `clamp(220px, 26vw, 380px)` (below 640px: 200px, four icons only: 1, 2, 3, 8).
- **Layout** (12-col grid as now): row 1 corner specs TL/TR; row 2 the illustration; row 3 the number (fit to width as now but capped at `24vh`); row 4 the ribbon; row 5 the sentence; row 6 BL spec, dock, BR spec. Report the hero height at 1440×900; aim ≤ 1.5 viewports.
- Motion: the existing rise/count stays the one moment; the illustration is static (the light sweep is G's, within the same moment).

## 3. WebGL liquid glass (agent G)

`glass.js` exports `App.glass = { update(), destroy() }` and initialises itself when `#hero` renders (`App.onRender`).
- **One WebGL1 context** (fall back silently on failure; `failIfMajorPerformanceCaveat: true`), DPR capped at 2, canvas sized to the hero.
- **Pass 1, backdrop** (to a framebuffer texture): the hero gradient (122deg, `#9B2626` → `#7F1D1D` 46% → `#5E1515`), the key-light cone from `--light-x/--light-y` at `--cone-angle` (warm `rgba(255,236,214,.22)` fading along and across the cone), and a faint dot grid (2px dots every 24px, `#FFF5F5` at 5%) so the lens has detail to bend.
- **Pass 2, screen**: draw the backdrop; inside the dock's rounded rect (corner radius 16px, as CSS px × DPR), treat the glass as a **lens**: compute a signed-distance `d` to the rounded rect, a surface normal from the SDF gradient, and a height profile that rises steeply near the rim (e.g. `h = 1 - pow(1 - clamp(d/rimWidth,0,1), 3)`, rim width 18px). Refraction offset `= normal * (1-h) * strength` (strength ~14px at the rim, ~0 in the flat centre) plus a slight magnification (0.97) in the centre. **Chromatic dispersion**: sample R, G, B at offsets scaled 1.00, 1.06, 1.12 (the fringe appears only where the offset is large: at the rim). **Fresnel**: add white `0.18 * pow(1 - h, 3)` at the rim. **Specular**: a soft highlight whose position on the glass is set by the direction from the dock centre to the key light (top-left), intensity 0.35; the inner tint `rgba(255,245,245,.10)`. A 1px inner bright edge on the top-left, a darker edge bottom-right.
- **Light that moves**: on first render the light sweeps from 25% further left to its rest position over 900ms (ease-out), then stops (this is part of the hero's one living moment). While the pointer is over the hero, the light position eases toward the pointer (max 25% of the hero width from rest) so the highlight and fringe slide across the glass; when the pointer leaves, it returns to rest over 400ms. **Render only on demand** (rAF only while something animates), no continuous loop; stop when the hero is off screen (IntersectionObserver) or hidden.
- **Reduced motion**: no sweep, no pointer follow; one static frame. **Reduced transparency / more contrast / no WebGL**: do nothing (CSS fallback). `webglcontextlost` → remove the canvas and fall back.
- Text contrast: the dock's text sits on the lens; keep its inner tint so `#FFF5F5` text stays ≥ 4.5:1 over the brightest backdrop under the dock (measure by reading pixels under each button with `gl.readPixels` once in a test hook, report the worst ratio).
- No external libraries; shaders as JS strings.

## 4. Reactor-style loader (agent R)

In `workcard.js`/`reactor.css`, restyle the v15 ring (keep its honest, monotone percentage, its 25% announcements and its reduced-motion behaviour):
- 72px on the full card (16px mini ring on the strip stays simple). Layers: an outer **brass bezel** ring (`#B8862B` → `#F1D38A` linear gradient lit from the top-left) with 24 small tick marks; a dark gap ring `#1A0A0A`; **12 glowing segments** (unlit `#3A1414`, lit gradient `#FFE7A3` → `#FDBA4A`); a **core** disc that brightens from `#5A1A1A` to a warm white `#FFF4D6` with an SVG blur bloom (`feGaussianBlur` on a copy, opacity rising with the share); a thin bright inner ring. **No triangle**, no "Iron Man"/"arc reactor" text anywhere in the UI.
- Readout beside it: "Charging 58%" (sentence case, tabular numerals) over the existing "Loading Overview" title, then the steps.
- At 100%: the core flashes once (300ms) and the bloom peaks; reduced motion: none.

## 5. The data charge in the sidebar (agent R, new `charge.js`)

A small permanent reactor (28px, same look, no bloom animation) in `#side-charge`, above the freshness text in the expanded rail and alone (centred) in the collapsed rail. It shows how fresh the data is, from data the page already has (`App.meta`: the latest data date and the live-refresh state the freshness line uses; read core.js `pollMeta` / the freshness text logic):
- charge = 100% if the live refresh is running and the newest claim is ≤ 1 day old; otherwise it falls linearly to 0% at 14 days old (state clearly in a comment).
- Label (expanded rail, 12px `#C3C8CE`): "Data charge 86%"; accessible: the wrapper is `role="img"` with `aria-label="Data charge 86%: newest claims are 2 days old"`. Collapsed rail: the ring only, with the same label in the rail tooltip (use `sidebar.js`'s tooltip if it exposes a hook; otherwise `title` is not enough: ask S in the report).
- It updates when `App.meta` changes (listen to the same render/poll hook core.js uses); no animation loop.

## 6. Shell (agent S)

- **Rail mark**: replace the "CV" monogram in the collapsed rail with an original 32px glyph in a `--rose-600` rounded square: a radar ring with a quarter sweep and three small nodes (white strokes). It is the home link: accessible name "Cybercrime Visualization, Overview"; the rail tooltip shows "Cybercrime Visualization". No letters.
- **Data notes** (`.data-notes` in index.html): two sections with `h2`s, **"About the data"** and **"Machine access"**, each a `ul` of complete sentences. Content must be true of this codebase: take it from the current notes, the Sources page text (`js/pages/sources.js`), the Crime statistics licence notes (`js/pages/crime.js`) and `README.md`. Cover at least: what leak-site sources are used and their licences; the crime-statistics sources (licences on the Crime statistics page; EuRepoC non-commercial only); news read from publishers' public RSS feeds, headlines and short excerpts only, each linked to the original; **disclaimers**: a leak-site listing is a claim by a criminal group, not a confirmed breach; leak sites list organisations that did not pay, so every count is a floor; sources stop and start, so gaps are marked on the charts; the dashboard is for research and awareness, not legal, insurance or investment advice; machine access (STIX 2.1 over TAXII 2.1 at /taxii2/, the REST API at /docs); how freshness works (start.bat refresh intervals, autostart.bat). No invented claims. Style: rounded box as now, `h2` 15px 700, bullets 14px/1.55, `--ink` text, 60–90ch measure, two columns ≥ 1100px.
- index.html tags and version bump per section 1. Mount `#side-charge`.
