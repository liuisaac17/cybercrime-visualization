# v18: an overhead spotlight that stays still, hero text that follows the pointer, a complete sidebar, an exploded view of the pipeline

Opus design spec. Sonnet agents build; Opus reviews. Branch `v18-exploded` (from `main` at dcef521). **No commits, merges, stashes, resets or pushes by agents**: Opus commits and opens the pull request.

## 0. Decisions

| User point | Decision |
|---|---|
| The spotlight should not move and should shine on the figure directly from the top | One fixed key light **straight above the figure**: a vertical cone from the hero's top edge onto the hood, no load sweep, no pointer follow. Everything that implies the light agrees: rim light along the top of the hood (both sides, brightest on top), cast shadow straight down under the desk, the hero background falloff vertical (lighter at the top, darker at the bottom: 180deg), the ribbon's top faces lit, both side faces darker. The WebGL glass keeps its lens, fringe and bevel; its specular comes from the same fixed overhead light (it does not chase the pointer). |
| The hero's text and numbers should follow the pointer | Two layers of follow, hero only, only while the pointer is over the hero, behind the "Effects" switch: **(a) depth follow**: every text and number block moves toward the pointer by its depth (big number 18px, ribbon 12px, corner figures 10px, sentence 8px, icons 6px), spring-eased, back to rest when the pointer leaves; **(b) follow text**: a short line of the live figures ("12,499 claims, +19%, Qilin") trails the pointer as a chain of characters, each easing after the one before it (the classic follow-text effect), `aria-hidden`, fading out 600 ms after the pointer stops. |
| Sidebar: collapse to icons + tooltips, arrow keys in menus, Cmd+B, open and fold groups; tooltips and rail menus on every icon; Crime statistics needs a rail menu when collapsed (image 2) | Already there: collapse, tooltips, arrow keys inside the Crime menu, the Crime disclosure. Missing and added: **Cmd+B / Ctrl+B** toggles the sidebar (anywhere except inside a text field); **arrow keys between the sidebar's links** (Up/Down, Home/End; Right opens a group or its rail menu, Left folds it or closes the menu); the collapsed Crime icon's **rail menu opens on hover** as well as on click and keyboard, with a muted **heading** ("Crime statistics") over its items, like image 2. Tooltips: a light pill with a small notch pointing at the icon, like image 1, on every icon in the collapsed rail (including the toggle, the logo mark, the bell is in the header). |
| Sources & pipeline as an exploded view, like a product: scroll and it breaks apart into labelled 3D layers, then snaps back; the layers pop when the page opens | The page opens with an **exploded 3D stack of the dashboard as a product**: five plates seen from above at an angle, spreading apart on arrival, each with a leader line to its label and real specs. Scrolling through the section pulls the plates further apart, then they snap back together as you leave it. The detailed layer lists stay below as the accessible text version. |

## 1. Ground rules

Vanilla JS, CSP (no inline `<script>`, no `style=""` in markup; `setProperty` fine), keep line endings, ASCII in JS, `node --check`, **no edits to `backend/tests/`**, never ports 8000/8010, stop your server by port. Ports: H **8091**, N **8092**, X **8093**. Test with Playwright (backend/.venv; for real GPU timings launch with `--use-angle=d3d11 --enable-gpu --ignore-gpu-blocklist`; for the WebGL glass contract also check with SwiftShader args and `window.__glassSoft = true`), screenshots under `C:\Users\hongj\AppData\Local\Temp\claude\s\415463004521\scratchpad`, Read them. Every motion is behind `App.fx.on()` and reduced motion; text keeps WCAG AA contrast in every frame. Report the tests you break and what they should assert.

| Agent | Owns |
|---|---|
| **H (hero light + follow)** | `frontend/js/hero-art.js`, `frontend/js/hero.js`, `frontend/hero.css`, `frontend/js/glass.js` |
| **N (sidebar)** | `frontend/js/sidebar.js`, `frontend/nav.css`, `frontend/index.html` |
| **X (exploded view)** | `frontend/js/pages/sources.js`, new `frontend/js/exploded.js`, new `frontend/exploded.css` |

`index.html` (N): add `exploded.css` after `buttons-fx.css` and `js/exploded.js` right before `js/pages/sources.js`; bump every `?v=` to `20261218a`.

## 2. Hero (agent H)

- **Light**: the key light sits at the hero's horizontal centre of the figure, just above the hero's top edge (`--light-x` = figure centre, `--light-y` = -8% of the hero height), `--cone-angle` = 90 (straight down). The SVG cone (fallback) and the WebGL cone (glass.js) are the same vertical cone, narrow at the top, widening onto the hood and the laptop, fading toward the desk line. No sweep on load, no pointer follow of the light: delete those code paths from glass.js (keep render-on-demand, the lens, dispersion, prismatic rim, Fresnel, bevel and the per-text luminance guard). The specular highlight on the glass comes from the fixed light (top). Keep the dock text ≥ 5:1 (run `App.glass._probe()`, including SwiftShader).
- **Consistency**: rim light along the top curve of the hood; cast shadow directly below; hero background `linear-gradient(180deg, #9B2626 0%, #7F1D1D 46%, #5E1515 100%)` (both CSS fallback and the WebGL backdrop); ribbon side faces both darker than the front; re-check every hero text contrast against the new gradient (the corners at the top are now on the lightest part).
- **Depth follow**: as section 0 (a). Replace the v17 lean with it. Use CSS `translate` on wrappers so the fit, the ribbon alignment and the glass contract are untouched (the dock does not move). Spring-eased; rAF only while settling.
- **Follow text**: as section 0 (b). Text from the hero's live figures (claims, change, top group). 15px, weight 650, `#FFF5F5` with a 1px dark shadow, each character an absolutely positioned span (≤ 40 characters), the chain follows the pointer with per-character lag; it stays inside the hero box; hidden on touch, Effects off and reduced motion.

## 3. Sidebar (agent N)

- **Cmd+B / Ctrl+B**: toggles collapse/expand (≥ 900px), saved as now; ignored when focus is in an input, textarea, select or contenteditable; `aria-keyshortcuts="Control+B Meta+B"` on `#side-toggle`, and mention it in the toggle's tooltip ("Collapse the sidebar (Ctrl+B)" / Cmd on Mac).
- **Arrow keys in the sidebar**: a roving focus over the visible sidebar links: Up/Down move, Home/End jump; Right on Crime statistics opens its group (expanded) or its rail menu (collapsed) and focuses the first item; Left folds the group or closes the menu and returns to Crime statistics. Tab still moves in and out normally (do not trap).
- **Rail menu on hover** (collapsed): hovering the Crime statistics icon for 120 ms opens the rail menu to the right (as clicking does now); it stays open while the pointer is over the icon or the menu (a 250 ms grace when crossing the gap), closes on leave, Esc, outside click. A muted, non-interactive heading "Crime statistics" sits above the items (image 2). The menu's look: dark (`#111418` at .96 with the dark glass rim), white items, current item with the `--rose-100` pill and `--rose-900` text, radius 14px, 8px from the rail.
- **Tooltips** (collapsed rail, every icon): a light pill (`#FFFFFF`, `#111418` 13px text, radius 10px, soft shadow) with a 6px notch pointing at the icon (image 1), 8px from the rail, on hover (90 ms) and keyboard focus. The Crime statistics icon shows its rail menu instead of a tooltip.
- **Groups**: keep the expanded-rail disclosure; Right/Left keys as above; check `aria-expanded` and `aria-controls`.

## 4. Exploded view (agent X)

On Sources & pipeline, replace the top `ol.layers` block with `section.exploded` (the old lists remain below it as a `details`/visible block titled "The layers in detail", the accessible text version, with the same facts).

**The product**: five plates, top to bottom:
1. **Dashboard and API**: the screen. A miniature of the dashboard (sidebar strip, hero bar, three chart blocks drawn as simple shapes).
2. **Knowledge graph**: nodes and edges drawn on the plate.
3. **STIX 2.1 standardizer**: a grid of small object tiles.
4. **Sources**: rows of feed bars (leak sites, text feeds, malware analysis, blockchain, actor knowledge, crime statistics).
5. **Infrastructure**: the base: FastAPI server, SQLite database, refresh scheduler, TAXII 2.1 server, drawn as blocks.
Each plate is a CSS 3D slab (a rounded rectangle with visible thickness: a front face and a darker edge face), in the dashboard's palette (crimson, ink, rose, white glass), lit from the top like the hero. View: `perspective: 1600px`, the stack rotated `rotateX(58deg) rotateZ(-38deg)` (isometric-ish). **Labels**: each plate has a leader line (SVG, 1px ink) to a label on the right: the layer name (16px, 750) and one or two real specs from the data the page already fetches (the figures below show the format only, they are not real: use the API's values; e.g. "45,657 posts from 3 crawlers", "24,310 STIX objects in 9 collections", "1,234 actors from 5,678 merge decisions", "3 TAXII collections, REST at /docs"; infrastructure: "FastAPI + SQLite; new leak-site posts every 10 min, news every 30, full pipeline daily"). Numbers only from the API.

**Motion**:
- **On arrival** (the popping moment): the plates start stacked flat together and spread to the exploded spacing over 900 ms with a slight overshoot (≤ 4%), staggered 60 ms from the top; the labels and leader lines draw in after their plate settles. Once per page visit.
- **Scroll**: the section is a sticky stage (stage height about 200vh, the visual pinned while you scroll through it). Progress 0 → 0.5 widens the gaps (up to 2.2× the resting spacing) and tilts the stack a little more; 0.5 → 1 snaps them back together, ending as one assembled product just before the section leaves the screen. Driven by scroll position (no timers), `transform` only, rAF only while scrolling.
- **Hover/focus** a plate or its label: that plate lifts 12px and the others dim to 60% (the label stays readable).
- **Reduced motion / Effects off**: a static exploded view at the resting spacing, no pin (normal height), no pop.
- Below 640px: a 2D version (plates as stacked cards with labels under each, no 3D), no pin.

**Accessibility**: the 3D stage is `aria-hidden`; the same content is in an `ol` of the five layers with their names and specs (visually the labels; give the labels the semantics: an `ol` whose `li` are the labels, absolutely positioned next to their plates). Every plate label is keyboard focusable for the lift (tabindex 0 on the `li`, with a visible focus ring), or link each label to its detail below. Contrast ≥ 4.5:1 for every label and spec on the page background.

Report screenshots at: the arrival (0 ms, 300 ms, 900 ms), scroll progress 0.25, 0.5, 0.9, and reduced motion; 1440x900 and 375x812; GPU frame timing during the scroll.

## 5. Round 2 (from the user's review of the v18 ZIP)

### 5.1 Sidebar (agent N)
- Collapsed rail, **hovering** Crime statistics shows its **tooltip** like every other icon (undo the v18 hover-open).
- **Clicking** it (or Enter/Space, or Right arrow when focused) opens the rail menu with its heading, focus on the first item, arrow keys inside, Esc/Left closes and returns focus. Clicking again closes it. Outside click closes it.

### 5.2 Exploded view, version 2 (agent X)
The user's reference: a product page where a device is taken apart in 3D, each part labelled, and each label carries **overview bullet points** with a **disclosure arrow** that opens the full detail. Mimic that for this dashboard, large, with the stack on the left and the labels on the right (as now).

**Six layers**: add an outer **cover** on top, then the five existing plates under it.
0. **Cover: security, access and licences** (the outermost shell, like the device's top cover). Rendered as a translucent white-glass lid with a crimson rim and a padlock glyph, slightly larger than the plates.
1. Dashboard and API, 2. Knowledge graph, 3. STIX 2.1 standardizer, 4. Sources, 5. Infrastructure (as now).

**Layout ("scrollytelling")**: two columns inside `section.exploded`. Left (about 58% of the content width): the 3D stage, **sticky** (top under the context bar), as tall as the viewport, the stack drawn **large** (fill the column; no 0.7 shrink). Right (about 42%): the six layer labels as a normal-flow list, each with generous space, so the page scrolls through them. Leader lines (one SVG overlay over the section) run from each plate's anchor dot to its label's heading, drawn only while that label is on screen; recomputed on scroll, resize and when a disclosure opens or closes.
- **Explode on scroll**: progress through the label column drives the stack: assembled at the start → fully exploded around the middle → snapped back together after the last label (as v18).
- **Active layer**: the label nearest the viewport's vertical centre is active: its plate lifts and the others dim; clicking or focusing a label makes it active too.
- **Arrival**: the plates still pop apart from the assembled stack when the section first enters the view.
- Reduced motion / Effects off: static exploded stack (not sticky), leaders drawn statically, no lift animation.
- Below 900px: the stage goes on top (not sticky, smaller) and the labels follow below it with their bullets; below 640px the flat 2D cards as now, each with its bullets.

**Labels**: `h3` layer name ("1  Dashboard and API" style, number in --muted), one line of real headline figures (as now), then **3-4 overview bullets**. Each bullet is a disclosure: a `button` with the overview sentence and a chevron (rotates 90deg when open), `aria-expanded`, `aria-controls` to a panel with the full detail (2-4 sentences or a short list). All text true of this codebase (take it from the current detail lists in sources.js, README.md, docs/, the API responses the page already fetches, and backend/app where needed; every figure from the API). Examples of what each layer's bullets cover:
- Cover: the Content-Security-Policy (scripts and styles only from the dashboard itself, no inline code); read-only access (the API and TAXII serve data, nothing writes to the sources); accessibility (WCAG 2.2 AA, checked with axe in the browser tests, reduced motion and transparency respected); licences and safety (each source's licence on the Crime statistics page; the dashboard never visits leak sites or downloads leaked files; TLP:CLEAR).
- Dashboard and API: the pages; the REST API at /docs; TAXII 2.1 collections; the live "What's new" and notifications.
- Knowledge graph: entity resolution (actor merges, claims merged across crawlers); news clustering; graph size and backend.
- STIX 2.1 standardizer: object counts and collections; extraction from text; STIX 2.0 upgrade; custom SCO types for wallets and payments.
- Sources: leak-site crawlers; text feeds; malware analysis; blockchain; actor knowledge; crime statistics datasets.
- Infrastructure: FastAPI + SQLite; the refresh scheduler (10 min, 30 min, 24 h); start.bat / autostart.bat; the database release and its SHA-256 check.
- The old "The layers in detail" block below is now redundant: remove it (its facts move into the disclosures).
- Keyboard: Tab reaches each disclosure; Enter/Space toggles; focus ring visible. Contrast ≥ 4.5:1 everywhere.

Also check the user's screenshot: a grey square with an "abc" glyph appeared under the stack (likely the Windows text-input/handwriting icon, which appears when an editable element has focus). Find out whether anything on Sources is focusable-and-editable or shows such an element; if it is ours, remove the cause.
