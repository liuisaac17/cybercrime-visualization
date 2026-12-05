# v15: hero without overlap, explore cards, the Bottom line box, switch dimming, a charging loader

Opus design spec, from the user's review of v14. Sonnet agents build; Opus reviews in the browser.
Branch `v12-unslop`, working tree only. **Do not commit, merge, stash, reset or push.**

## 0. Decisions

| User point | Decision |
|---|---|
| Horizontal tab bar (image 5 of v14) on desktop too? | **No new top navigation.** Its look is already used everywhere it fits: presets, the Crime sub-tabs, Chart/Table, and the whole page menu below 900px. A second, horizontal page menu beside the sidebar would duplicate it. |
| The ribbon blocks the big number | The ribbon moves **below** the number, on its own row, full width of the number, still extruded and casting its soft shadow down-right. Nothing overlaps the digits. |
| Different icons, visuals and colours in the hero | Each corner spec gets an icon. Numbers, labels and sentences get distinct, contrast-checked colours (section 2). No stock photos (v13 rule). |
| Individual cards like the previous version (image 1) | "More to explore" goes back to **three separate rounded cards in a row**, thumbnail on top. This reverses v13's "no three cards in a row" at the user's request. |
| Switch on = visible, off = dimmed | Built into `App.switch`, so every switch does it (section 4). |
| Bottom Line Up Front: a box, or only the write-up? | **Both.** A rounded "Bottom line" box straight after the hero, **before** the notes: the bottom line comes first by definition, and the notes are caveats that qualify it. Three or four sentences, every figure from the API. The write-up explains how it is built. |
| Arc reactor "charging" | An **original** segmented charging ring, not the Iron Man arc reactor (no triangle core, no Marvel styling), used where something really charges up: the loading card, whose percentage is the real share of answers received (section 5). |

## 1. Ground rules (all agents)

As in v14: vanilla JS, CSP (no inline script, no `style=""` in markup), keep line endings, ASCII in JS, `node --check`, **no edits to `backend/tests/`**, your own browser tab, fresh `?nc=` query, ports **8061** (H), **8062** (T), **8063** (R); never 8000/8010; stop your server by port. Reduced motion = final state at once. WCAG 2.2 AA (4.5:1 text, 3:1 large text and UI). Report which tests you break and what they should assert.

| Agent | Owns |
|---|---|
| **H (hero)** | `frontend/hero.css`, `frontend/js/hero.js` |
| **T (theme)** | `frontend/app.css`, `frontend/js/switch.js`, `frontend/js/explore.js`, `frontend/js/pages/overview.js`, `scripts/contrast-check.py` |
| **R (reactor loader)** | `frontend/js/workcard.js`, new `frontend/reactor.css`, `frontend/index.html` (add `<link rel="stylesheet" href="reactor.css?v=…">` after `nav.css`, bump every `?v=` to `20261209a`) |

## 2. The hero (agent H)

Layout (12-column grid as now):
1. Row 1: top-left and top-right specs.
2. Row 2: the number, edge to edge (the fit logic stays).
3. **Row 3: the ribbon**, centred under the number, width 60% of the hero's inner width (100% below 640px), height `clamp(56px, 9vw, 120px)`, margin-top 18px. Same three faces and the same light. The soft shadow falls down-right onto the crimson. The first-load rise and the window-change morph stay as they are (the only ambient motion).
4. Row 4: the hero sentence, then row 5: bottom-left spec, the dock, bottom-right spec.
- The number keeps ≤ 46vh; make sure the whole hero fits in about one viewport at 1440×900 (the number may shrink a little to make room; report the heights).

**Icons**: a 22px line icon before each corner label (stroke `currentColor`, 1.75 width, `aria-hidden`), drawn in the label colour: groups posting → the actors icon (`#i-actors` from the sprite in index.html), change on the previous period → a small trend line (new inline SVG in hero.js: a polyline going up when the change is positive, down when negative; no arrowhead), victim countries → a globe (inline SVG: circle plus two meridians and the equator), posted the most → a podium / first-place block (inline SVG: three bars, middle tallest). Use `<svg><use href="#i-actors"/></svg>` for the sprite one.

**Colours** (text on the gradient, each checked against the lightest part of the gradient actually behind it; report every ratio):
| Element | Colour | Note |
|---|---|---|
| Big number | `#FFF5F5` | as now |
| Hero sentence | `#FEE2E2`, weight 700, with the two dates in `#FDE68A` (warm gold) | text vs text |
| Corner labels (`dt`) and icons | `#FECACA` | |
| Corner values (`dd`) | groups `#FFF5F5`; change `#FDE68A`; countries `#FFF5F5`; the top group link `#FDE68A` | numbers vs numbers: the change and the leader are gold, counts are rose-white |
| Corner `small` | `#FECACA` | |
| Ribbon | front `#F87171`, top `#FCA5A5`, side `#DC2626`; the **latest bar** (the most recent week) in gold: front `#FBBF24`, top `#FDE68A`, side `#B45309` | the gold bar ties the ribbon to the gold figures |
Gold must be ≥ 4.5:1 for small text and ≥ 3:1 for the large values; if `#FDE68A` fails anywhere, use `#FEF3C7`.

**Dock**: one row at ≥ 900px (it wraps to two rows at 1440 now; image 2). Shrink padding or let it take columns 3-10 at ≥ 1200px; below 640px wrapping is fine.

## 3. "More to explore" as three cards (agent T)

- `explore.js`: render `ul.xgrid > li > a.xcard` again (three cards in a row ≥ 900px, two then one below; one column below 640px, no carousel). Each card: the existing 360×120 thumbnail on top (its own `--well` rounded 12px area), then the page name (18px, 800) and one sentence (muted). The whole card is one link. Keep `data-page` on the link and the same three-page choice logic.
- `app.css`: each card a white rounded box (`--r-box`, `--box-edge`, `--box-shadow`), padding 16px; hover: lift 2px and a slightly deeper shadow (user-caused, 160ms; none under reduced motion); focus ring. The section itself is no longer a box (only its heading and the grid). Remove the v13 `.xlist/.xrow` rules.

## 4. Switches dim when off (agent T, `switch.js` + `app.css`)

- `App.switch` sets `data-on="true|false"` on its `.switch-row` and, when `describedBy` is given, on that element too (`data-switch-on`). Callers in core.js / overview.js / crime.js already pass the description element or can: T updates overview.js and crime.js to pass `describedBy` (the sentence next to the switch); core.js's two calls (N's file earlier, now nobody's) may be edited by T **only** to pass `describedBy`.
- Off: the switch track and knob at opacity .55, and the label and the described text at opacity .66, transition 200ms (none under reduced motion). On: everything at full opacity.
- Contrast: the dimmed text must still be ≥ 4.5:1 on its real background (ink at .66 on `--select-wash` and on white). If .66 fails, use the largest opacity ≥ .66 that passes, or switch the text colour to `--muted` instead of opacity. Report the ratios. The dimmed switch keeps a 3:1 boundary.

## 5. The Bottom line box (agent T, `overview.js` + `app.css`)

- Right after the hero, before the notes callout: `section.bluf.panel` with `h2` "Bottom line" and 3-4 sentences, built only from data the Overview already fetches (`ov`, `top`, `ctry`, `sect`, `news`):
  1. "Ransomware and extortion groups posted {claims} leak-site claims between {start} and {end}, {up/down} {n}% on the {priorDays} days before." (if not comparable, say so the same way the old lede did)
  2. "{top_actor} posted the most ({n}); among the 15 most active groups, {fastest} grew fastest ({+n%})." (fastest = the largest comparable change among `top` with a prior ≥ 20 claims; omit the second clause if none)
  3. "Where the victim's country is known, {country} accounts for {pct} of claims; {sector} is the most named sector ({n} claims)."
  4. If `news.rows[0]`: "The most covered story: {title} ({outlets} outlets)." as a link.
- Each figure in bold, group and country names as links to their pages. A muted closing line: "Claims are statements by criminal groups, not confirmed breaches."
- No invented numbers, no adjectives the data does not support.

## 6. The charging loader (agent R)

Where: the loading **work card** (`workcard.js`), which appears only when a page takes over a second. Today it shows a 3px rail whose width is the real share of work done (requests answered plus the drawing, with an endowed 8% start). The charging ring shows **the same number**, no fake progress.

- A 56px segmented ring (SVG, `aria-hidden`): 12 arc segments around a small round core, 3px gaps. Segments light in order as the share rises (segment k lit when share ≥ k/12): unlit `#F3E3E3`, lit `--rose-600` `#DC2626`; the core fills from `#FEE2E2` to `#DC2626` at 100%. A thin outer ring in `#FDE68A` (gold) traces the share as an arc (stroke-dasharray). No triangle core, no rivets, no metal, no sparks.
- Beside it, in the card's existing text: "Loading Overview, 58%" (the percentage is the same share; keep "Answers received: n of m" in the line under it). Sentence case, not uppercase.
- At 100%, one 300ms flash of the core (opacity 1 → .6 → 1), then the card closes as it does now. Reduced motion: no flash, segments switch on without transition.
- The strip variant (same page redrawn) keeps the thin rail but in `--rose-600`, with a 16px mini ring at its left end.
- `role="status"`/`aria-live` stays on the card; the percentage is announced at most every 25% (not every frame).
- Styles in `reactor.css`.

## 7. Review checklist (Opus)

Hero at 1440×900 / 1024 / 375: no overlap of ribbon and digits, icons, colours and ratios, gold latest bar, dock one row ≥ 900. Explore cards. Bottom line sentences correct against the API. Switch dimming and its contrast. Loader on a throttled request (Playwright route delay). axe, contrast script, units, e2e.
