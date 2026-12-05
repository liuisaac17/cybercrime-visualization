# v14: Crimson Rose, Apple-style boxes and sidebar, one switch, notifications

Opus design spec. Sonnet agents build from it; Opus reviews in the browser afterwards.
Branch `v12-unslop`, working tree only. **Do not commit, merge, stash, reset or push.**

## 0. Decisions (Opus, from the user's references)

| Reference | Decision |
|---|---|
| Arc Reactor toggle (images 1-2) | **Not used.** It is Iron Man / Marvel imagery from another creator's reel, and its skeuomorphic red-and-gold metal clashes with every other element. Its one good idea, a state you can see at a glance, is carried by the icon-morph switch. |
| Icon-morph toggle (image 3) | **The one switch of the dashboard** (`App.switch`, section 3). Used only for real on/off settings that take effect at once (Apple HIG), never for actions or for choosing between views. |
| Crimson Rose Luxury (image 4) | The palette: `#7F1D1D` `#DC2626` `#F87171` `#FCA5A5` `#FEE2E2` `#FFF5F5`. The Overview hero is a deep crimson box; the page is rose-white; primary buttons are crimson. Colour that already means something (entity kinds, source types, up/down, the yellow selected window) keeps its meaning. |
| Tab bar (image 5) | The segmented control for every set of tabs or exclusive choices: presets, `.subnav`, `.seg`, the crime "Complaints / Reported losses" choice, Chart / Table, and the tab row below 900px. |
| Icon rail (images 6-7) | The sidebar collapses with a "<" button to an icon-only rounded rail and expands again to the right. Items with sub-pages open to the right as a menu when collapsed. |
| Rounded boxes (image 8) | Panels become white rounded boxes on the rose-white page. **This reverses v13's "no cards" rule at the user's request.** The rest of v13 stays: no dots between words, no italics, no coloured left stripes, no section numbers, no arrows on buttons, no scroll fades, one ambient motion (the hero). |
| Code screenshot (image 9) | Not used (React / framer-motion; the dashboard is vanilla JS). |
| Apple Design Resources | The kits are Figma/Sketch files that cannot be read here. Use HIG conventions: sidebar with rounded selection, disclosure chevrons, segmented controls, switches, soft materials, 10-28px radii, soft shadows. Keep Schibsted Grotesk (no SF Pro: licence). |

## 1. Ground rules (all agents)

- Vanilla JS, `App.h`. CSP: no inline `<script>`, no `style=""` in markup (`el.style.setProperty` is fine).
- Keep each file's existing line endings (check for `\r` first). ASCII in JS; `\u` escapes for anything else.
- Ports: agent T uses **8051**, agent N **8052**, agent H **8053**. Never 8000/8010. Start with
  `NEWS_BOOTSTRAP=0 backend/.venv/Scripts/python.exe -m uvicorn app.api:app --host 127.0.0.1 --port <port> --app-dir backend` (background), stop by port with PowerShell when done.
- Use your **own** browser tab (`tabs_create`, then pass `tabId` every time); other agents share the pane. Load with a fresh `?nc=<n>` query to bypass the cache.
- `node --check` every JS file you touch. **Do not edit `backend/tests/`**: Opus updates the tests afterwards. Report which tests your change breaks and what each should now assert.
- `prefers-reduced-motion` / `App.motion.ok()` false = no animation, final state at once.
- WCAG 2.2 AA: text 4.5:1 (large 3:1), UI boundaries and states 3:1, targets ≥ 24px, visible focus (`--focus` #1f4fbf, or white on dark).

### File ownership (disjoint)

| Agent | Owns |
|---|---|
| **T (theme)** | `frontend/app.css`, `frontend/alive.css`, new `frontend/js/switch.js`, `charts.js`, `promo.js`, `explore.js`, `facets.js`, every `js/pages/*.js`, `scripts/contrast-check.py` |
| **N (navigation)** | `frontend/index.html`, `frontend/js/core.js`, `frontend/js/contextbar.js`, new `frontend/nav.css`, new `frontend/js/sidebar.js`, new `frontend/js/notify.js` |
| **H (hero)** | `frontend/hero.css`, `frontend/js/hero.js` |

`index.html` (N) must load: `nav.css` after `hero.css`; `js/switch.js` right after `js/core.js`; `js/sidebar.js` and `js/notify.js` after `js/promo.js`. Bump every `?v=` to `20261208a`.
N's `nav.css` overrides the old sidebar/nav/header rules in `app.css`; T must not edit the sidebar, `nav.pages`, `.mark`, `.fresh`, `.top`, `.find` or `.nav-ind` rules in `app.css` (N lists any dead ones in the report and Opus removes them).

## 2. Tokens (agent T, `app.css :root`)

```
--rose-900: #7F1D1D;  --rose-600: #DC2626;  --rose-400: #F87171;  --rose-300: #FCA5A5;  --rose-100: #FEE2E2;  --rose-50: #FFF5F5;
--page: #FFF5F5;            /* was #f6f4ee */
--surface: #ffffff;
--well: #FBEFEF;            /* table stripes, hovers: a whisper of rose */
--rule: #EAD9D9;            /* hairlines inside boxes */
--box-edge: rgba(127, 29, 29, .09);
--box-shadow: 0 1px 2px rgba(40, 10, 10, .05), 0 8px 24px rgba(127, 29, 29, .06);
--r-box: 18px; --r-ctl: 10px; --r-pill: 999px;
--cta: #DC2626; --cta-hover: #7F1D1D; --cta-ink: #ffffff;      /* white on #DC2626 = 4.83:1 */
--tint: #FEE2E2; --tint-ink: #7F1D1D;                           /* secondary buttons, the sidebar's current item */
--seg-track: #F4E7E7; --seg-on: #111418; --seg-on-ink: #ffffff;
```
Everything else (`--ink`, `--muted`, kind colours, `--up/--down`, `--select*`, `--focus`) unchanged. Add every new text/background and boundary pair to `scripts/contrast-check.py`; it must end "all token pairs pass".

## 3. The switch: `App.switch` (agent T builds `js/switch.js`; T and N use it)

```js
// returns a <button role="switch" class="switch" aria-checked="true|false"> with its visible label
App.switch({ label: "Count bulk dumps", checked: true, onchange: (checked) => {...}, describedBy: "id-or-null", id: null })
// -> { el, set(checked) }   el = <label-like wrapper>: <span class="switch-label">label</span><button role="switch">…</button>
```
- Markup: a wrapper `span.switch-row` holding the text label (`span.switch-label`, the button's `aria-labelledby`) and `button.switch[role=switch][aria-checked]` containing `span.switch-knob` with two inline SVG glyphs (× and ✓, 12px, `aria-hidden`). Space and Enter toggle (native button), click on the text label toggles too.
- Look (52×32, Apple proportions): capsule track; off: track `#E9DEDE` with a 1px `#8C7F7F` inner border (3:1 on white and on the page); on: track `--rose-600`, no border. Knob 26px white circle, `box-shadow: 0 1px 3px rgba(0,0,0,.25)`, 3px inset. The knob shows × in `#5b5050` when off and ✓ in `--rose-600` when on.
- Motion (user-caused, allowed): the knob slides 20px and **spins 180°** while × cross-fades to ✓ (image 3), 260ms `var(--ease-settle)`; the track colour fades 200ms. Reduced motion: instant.
- Focus: 2px `--focus` ring, 2px offset. Disabled: 45% opacity, `aria-disabled`.
- `onchange` is called after the state flips; `set()` changes the state without calling it.

**Where it goes** (on/off settings only):
1. Bulk dumps, Overview notes (`overview.js`, T): replaces "Leave them out (−836 claims)" / "Count them again" with switch **"Count bulk dumps"** (checked = counted), followed by muted text "836 claims (7%) arrived in bulk dumps: one group, 40 or more in a day." → `App.setBulkExcluded(!checked)`.
2. Bulk dumps, time-window bulk note (`core.js` line ~323, N): the same switch, same label.
3. Time bar (`core.js` line ~343, N): "Hide the time bar" / "Show the time bar" → switch **"Time bar"** (checked = shown).
4. Crime › Breaches flagged records (`crime.js` ~402, T): switch **"Include fabricated and spam-list breaches"** (checked = included), which follows the same link it does today.
5. Anything else T finds that is a true on/off setting (report it). Not switches: Chart/Table (a 2-segment control "Chart | Table", T in `charts.js`), Complaints/Reported losses (segmented), presets (segmented), filters (checkboxes stay checkboxes).

## 4. Boxes, buttons, controls (agent T, `app.css`)

- **Boxes**: `.panel`, `.window`, `.facts.region`, `.srccard`, `.side`, `.filters`, `.graph-canvas`, `.layer`, `.beyond`, `.explore` (the whole list in one box), `.data-notes`: `background: var(--surface); border: 1px solid var(--box-edge); border-radius: var(--r-box); box-shadow: var(--box-shadow); padding: 20px 24px;` (16px 16px below 640px). Remove the v13 `border-top: 1px solid var(--ink)` rules. Grid gap `20px` (16px below 640px). Boxes inside boxes get no shadow and a `--well` background, radius 14px.
- **Callouts** `.callout`, `.notice`, `.caveat`: radius 14px, `--select-wash` background, no top rule, padding 12px 16px. Lead word stays bold.
- **Buttons**: `.btn` primary: `--cta` background, white text, radius `--r-pill`, height 40 (`.small` 32), weight 650, no border, no hard offset shadow (v12's 3px ink shadow goes), `box-shadow: 0 1px 2px rgba(127,29,29,.25)`; hover `--cta-hover`; pressed `transform: scale(.97)`. `.btn.secondary`: `--tint` background, `--tint-ink` text. `.toggle` / link-like buttons: plain text in `--tint-ink`, hover `--tint` background, radius `--r-ctl`.
- **Segmented control** (image 5) for `.window .presets`, `.subnav`, `.seg`, crime measure, Chart|Table: `display: inline-flex; background: var(--seg-track); border-radius: 12px; padding: 3px; gap: 2px;` items: 32px tall, radius 9px, padding 0 12px, weight 600, `--ink` text, transparent; current/pressed: `--seg-on` background, `--seg-on-ink` text, `box-shadow: 0 1px 2px rgba(0,0,0,.2)`. Remove the v12 ink-bordered segmented bars and their dividers. Below 640px the track scrolls sideways (snap kept).
- **Inputs**: radius `--r-ctl`, 1px `#CDBFBF` border (3:1), 40px tall, white. Date inputs too.
- **Popovers, dialogs, search results**: radius 16px, 1px `--box-edge`, `box-shadow: 0 12px 40px rgba(40,10,10,.18)`; drop v12's 2px ink border and 4px hard shadow.
- **Tables**: the scroll container is rounded 12px with `overflow: hidden`; header row `--well`; no ink 2px rule (1px `--rule`).
- **Promo strip** ("What's new", `promo.js` + its CSS): a rounded banner inside the content column (margin 16px 24px 0, radius `--r-box`), `--rose-100` background, `--rose-900` text, the CTA a primary `.btn`, the pager `btn secondary small`, the × a 32px round button. No full-bleed maroon strip, no orange bottom border.
- **Explore list**: one rounded box; rows keep their hairlines (`--rule`).
- **Sidebar, header, search, freshness**: not T's (N).
- Kind colours, chart colours and the yellow selected window are unchanged; check them on white boxes (they were validated on white).

## 5. Sidebar, header, search, notifications (agent N)

### Sidebar ≥ 900px (images 6-7)
- A floating dark rounded rail: `position: sticky; top: 12px; height: calc(100vh - 24px); margin: 12px 0 12px 12px; border-radius: 22px; background: #111418;` width **248px** expanded, **72px** collapsed. The content column follows (`.shell` grid column `var(--side-w)`), transition 240ms `--ease-out` (reduced motion: none).
- Top: the title block (hidden when collapsed; a 32px monogram "CV" in a `--rose-600` rounded square shows instead) and the **collapse button** at the top right of the rail: `button.side-toggle` with a chevron "<" glyph drawn in SVG (not a text arrow), `aria-label="Collapse the sidebar"` / `"Expand the sidebar"`, `aria-expanded="true|false"`, `aria-controls` the nav. When collapsed the glyph points ">" and the button sits centred above the icons. State saved in `localStorage["sidebar-collapsed"]` and applied before first paint (class on `<html>` set from `sidebar.js` at load).
- Items: 40px tall, radius 12px, icon 20px + label, `#C3C8CE` text; hover `#262B31`; **current item: `--rose-100` background, `--rose-900` text and icon**, weight 650 (the sliding `.nav-ind` pill keeps sliding, recoloured; in collapsed mode it is a 44×40 rounded square under the icon).
- **Sub-pages, disclosure** (expanded): "Crime statistics" has a chevron button (`aria-expanded`, `aria-controls`) that opens a nested list below it with its sub-pages (from `crime.js` TABS: Coverage, Complaints & fraud, Breaches, Phishing & identity, Attacks & state activity, Crypto & sanctions, … read the full list; N may expose `App.CRIME_TABS` from core.js or duplicate the ids+labels with a comment). Open automatically when on a crime page. Nested items 34px tall, indented 32px; the current nested item has the `--rose-100` background like the top level, and its parent keeps a `--rose-300` icon colour only.
- **Collapsed rail**: labels are visually hidden (still the links' accessible names). Hover or keyboard focus on an icon shows a **tooltip to the right** (dark `#111418`, white text, radius 8px, 6px from the rail, `role="tooltip"`, linked by `aria-describedby` only while shown). The "Crime statistics" icon opens a **menu to the right** on click/Enter (a rounded 16px popover, white, listing its sub-pages as links; Esc and outside click close it and return focus; arrow keys move between its links). This is the "dropdown menu that expands to the right".
- Freshness line (`#fresh`): bottom of the rail, expanded only. Collapsed: hidden (the same text is in the notifications panel header).
- Notification badge on items: the Watchlist item's `.nav-badge` becomes a **red** `--rose-600` count capsule (white text); collapsed, it is a 10px red dot at the icon's top right with a 2px `#111418` ring (its count is in the link's accessible name: "Watchlist, 3 new matches").
- Below 900px: no rail and no collapse button. The existing tab row stays, restyled as the image-5 segmented track (`--seg-track` light track on white; current tab `--seg-on` pill) and horizontally scrollable.

### Header
- The `.top` bar: white, a 1px `--box-edge` bottom hairline, height 64px. Search on the left of the content column, notifications bell on the right.
- **Search**: capsule input (`--r-pill`), 40px tall, `#F6EDED` background, 1px `#CDBFBF` border, a 16px magnifier SVG inside on the left (decorative), the `/` key hint on the right. Width `min(480px, 100%)`. Results popover per section 4.
- **Notifications**: `button.bell` (40px round, bell SVG, `aria-label="Notifications"` + `", 3 unread"`, `aria-haspopup="dialog"`, `aria-expanded`, `aria-controls="notify-panel"`). Unread count badge: red `--rose-600` capsule with white 11px bold number at the bell's top right (`9+` above 9), 2px white ring; no badge at 0. The panel: a rounded 16px popover (`role="dialog"`, `aria-label="Notifications"`), 360px wide (full width minus 16px on phones), max-height 70vh, scrolls.
  - Header row: "Notifications" (h2, 15px 700), "Mark all as read" (`.toggle` button), and the freshness sentence in muted 13px below.
  - Items (newest first), each a link row with a 8px red unread dot on the left (unread only), a title, one line of detail, the date:
    1. **New data**: when `/api/meta` reports data newer than what the page shows (the same trigger as `#notice`): "New data available: 214 new claims since 10:40", action = the existing apply function. Keep `#notice` too.
    2. **What's new**: the items `/api/whatsnew` returns (read `promo.js` for the shape and the links).
    3. **Watchlist**: terms with matches in the current window (from the same calls core.js already makes for the nav badge): "Qilin: 12 claims, 3 news documents" → the watchlist page.
  - Read state: `localStorage["notify-read"]` = ids seen (cap 200). Opening an item marks it read; "Mark all as read" marks all. The badge counts unread.
  - Keyboard: Esc closes and returns focus to the bell; Tab stays in order; the panel is not modal (no focus trap), it closes on outside click.
  - Live: when the count goes up, announce once through `#live`: "1 new notification".
- Below 640px: the search takes the row; the bell sits to its right (40px).

### `core.js` changes (N)
- The two switch call sites (section 3, items 2-3) using `App.switch`.
- Expose what the sidebar needs (`PAGE_TITLE`, crime tabs, current page/tab) and keep `placeNavIndicator` correct in both widths and after collapse/expand (call it at the end of the width transition, `transitionend`, or at once with reduced motion).
- Keep `document.title`, freshness, the watchlist badge logic; feed `notify.js` rather than duplicating fetches.

## 6. The hero in Crimson Rose (agent H)

- The hero becomes a **rounded box**: `margin: 16px 24px 24px; border-radius: 28px;` (12px margin and 22px radius below 640px), `overflow: hidden`.
- **Light** (one direction, top-left): `background: linear-gradient(122deg, #9B2626 0%, #7F1D1D 46%, #5E1515 100%);` no radial glow, no blur. 
- **Number**: `#FFF5F5`. Hero line: `#FFF5F5`, weight 700.
- **Corner specs**: `dt` and `small` `#FCA5A5` (5.8:1 on #7F1D1D; check on the lightest corner, #9B2626, ≥ 4.5:1, else use `#FEE2E2`); `dd` `#FFF5F5`; the change value `#FFF5F5` (no red/green on crimson; the sign carries it); the top group link `#FFF5F5`, underlined.
- **Ribbon** (the floating object): front `#F87171`, top face `#FCA5A5`, side face `#DC2626`; shadows down-right `drop-shadow(22px 26px 0 rgba(30,4,4,.28)) drop-shadow(10px 12px 14px rgba(30,4,4,.45))`.
- **Dock**: frosted glass on crimson: `background: rgba(255,245,245,.12); backdrop-filter: blur(18px) saturate(1.4); border: 1px solid rgba(255,245,245,.28); box-shadow: inset 0 1px 0 rgba(255,255,255,.18), 8px 12px 28px rgba(30,4,4,.35); border-radius: 16px;` buttons `#FFF5F5` text, hover `rgba(255,245,245,.12)`, pressed `#FFF5F5` background with `#7F1D1D` text. Focus ring white 2px.
- Motion unchanged (the one living moment).
- Check contrast in the browser for every hero text on its actual background (the gradient's lightest point under it).

## 7. Review checklist (Opus)

1. 1440, 1024, 375: sidebar expanded/collapsed (persisted on reload), tooltip and right-hand menu when collapsed, disclosure when expanded, nav pill aligned, no overflow.
2. Bell: badge count, panel open/close/Esc/outside click, mark read, focus return, announcements.
3. Switches: all four places, keyboard, reduced motion, state matches behaviour.
4. Boxes, buttons, segmented controls, popovers: consistent radii and shadows; no v12 hard shadows or ink borders left.
5. Hero: crimson box, contrast, ribbon, dock.
6. axe: no serious/critical; contrast script; `node --check`; units; e2e after the test update.

## 8. Liquid Glass (added at the user's request)

Apple's Liquid Glass is a material for the **controls and navigation layer that floats above content**, never for content itself (HIG). It reads as glass only where something sits or moves behind it, and it is lit from the same top-left as the hero, so its sheen and shadows agree with the rest of the page.

### The recipe (tokens defined once, by agent N, in `nav.css :root`; everyone uses `var(--lg-…)`)

```
--lg-blur: blur(22px) saturate(180%);
/* light glass, over light content; text-bearing surfaces use the "solid" fill so ink stays >= 4.5:1 over anything */
--lg-fill: rgba(255, 255, 255, .58);
--lg-fill-solid: rgba(255, 255, 255, .80);
--lg-rim: inset 0 1px 0 rgba(255, 255, 255, .9), inset 0 0 0 1px rgba(255, 255, 255, .5), inset 0 -1px 0 rgba(127, 29, 29, .07);
--lg-edge: rgba(127, 29, 29, .10);
--lg-shadow: 8px 14px 34px rgba(40, 10, 10, .14), 0 1px 2px rgba(40, 10, 10, .08);          /* down-right */
--lg-sheen: linear-gradient(135deg, rgba(255, 255, 255, .60) 0%, rgba(255, 255, 255, .10) 34%, rgba(255, 255, 255, 0) 58%, rgba(255, 255, 255, .14) 100%);
/* dark glass: the rail, tooltips */
--lg-dark-fill: rgba(17, 20, 24, .78);
--lg-dark-rim: inset 0 1px 0 rgba(255, 255, 255, .16), inset 0 0 0 1px rgba(255, 255, 255, .07);
--lg-dark-sheen: linear-gradient(135deg, rgba(255, 255, 255, .13) 0%, rgba(255, 255, 255, 0) 42%);
/* crimson glass: the hero dock */
--lg-rose-fill: rgba(255, 245, 245, .12);
--lg-rose-rim: inset 0 1px 0 rgba(255, 255, 255, .30), inset 0 0 0 1px rgba(255, 245, 245, .22);
```

A glass surface = `background: var(--lg-fill…); backdrop-filter: var(--lg-blur); -webkit-backdrop-filter: var(--lg-blur); box-shadow: var(--lg-rim), var(--lg-shadow); border: 1px solid var(--lg-edge);` plus a `::before` (or `::after` if `::before` is taken) overlay: `content:""; position:absolute; inset:0; border-radius:inherit; background: var(--lg-sheen); pointer-events:none;` (the element gets `position: relative` or is already positioned; `isolation: isolate` so the sheen stays under its text: give the children `position: relative; z-index: 1` or put the sheen at `z-index: 0`). No moving highlights (motion budget).

**Accessibility, required:**
- `@media (prefers-reduced-transparency: reduce)` and `@supports not (backdrop-filter: blur(1px))`: every glass surface becomes solid (`#fff` light, `#111418` dark, `#7F1D1D` rose), no sheen.
- `@media (prefers-contrast: more)`: solid as above plus a 1px `--ink` (light) or `#fff` (dark) border.
- Text on glass: check the worst case, i.e. the fill composited over the darkest thing that can sit behind it (the crimson hero `#5E1515`, black chart bars `#0b0d10`, and the page). Light glass that carries text uses `--lg-fill-solid` (ink over white 80% over black is still > 7:1? compute and report).

### Where (and who)

| Surface | Material | Agent |
|---|---|---|
| Sidebar rail (expanded and collapsed) | dark glass slab, `--lg-dark-*`, radius 22px; the current item pill stays solid `--rose-100` | N (`nav.css`) |
| Collapsed-rail tooltip | dark glass | N |
| Crime menu to the right, notifications panel | light glass, `--lg-fill-solid` | N |
| Header search capsule and bell button | light glass (`--lg-fill`), so the toolbar reads as glass controls on the page | N |
| Narrow tab row (< 900px) | light glass track | N |
| Context bar (content scrolls under it) | a floating light-glass capsule: `top: 10px`, inset 12px from the content column edges, radius 18px, `--lg-fill-solid`. N updates `contextbar.js` `BAR` to the new height + offset (bar 44 + 10 top + 8 air = 62) | T styles (`app.css`), N updates `BAR` |
| Search results, filter popovers, the date/region popovers, `.tip` tooltips | light glass, `--lg-fill-solid` | T (`app.css`) |
| Dialogs (`dialog`, promo confirm) | light glass `--lg-fill-solid` + rim + sheen; backdrop stays | T |
| Hero dock | crimson glass: `--lg-rose-fill`, rim, sheen at 50% strength | T (`hero.css`) |
| Switch knob | while pressed (`:active`) or dragged, the knob becomes a glass droplet: scales to 1.12, fill `rgba(255,255,255,.55)` with `--lg-blur` showing the track through it, rim highlight; back to solid white on release. Reduced motion: no scale. | T (`app.css` switch rules) |

Not glass: content boxes, tables, charts, the promo banner, the hero itself, buttons (they stay solid for contrast).
