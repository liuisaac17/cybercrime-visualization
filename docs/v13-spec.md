# v13: monumental Overview hero, and the last of the AI-slop tells

Opus design spec. Sonnet agents build from it; Opus reviews in the browser afterwards.
Branch `v12-unslop`, working tree only. **Do not commit, merge or push.**

## 0. Ground rules (all agents)

- Vanilla JS, `App.h`, CSP: no inline `<script>` and no `style=""` attributes in markup. `el.style.setProperty(...)` from JS is fine.
- Keep each file's line endings (most are CRLF; `timeline.js` is LF). Write ASCII in JS; use `\u` escapes for non-ASCII.
- Never use ports 8000 or 8010. Agent H tests on **8048**, agent S on **8049**:
  `NEWS_BOOTSTRAP=0 backend/.venv/Scripts/python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8048 --app-dir backend` (run in background; stop by port with PowerShell when done).
- `node --check` every JS file you touch. Run `backend/.venv/Scripts/python.exe scripts/contrast-check.py` after colour changes; it must end "all token pairs pass".
- Do **not** edit `backend/tests/test_e2e.py`; a later pass updates the tests. Report in your final message which existing tests your change will break and what each should now assert.
- Every number on screen comes from the API. No invented figures, no placeholder stats.
- Reduced motion (`App.motion.ok()` false) means no animation at all, and the final state is drawn at once.

### File ownership (disjoint)

| Agent | Owns |
|---|---|
| **H (hero)** | new `frontend/js/hero.js`, new `frontend/hero.css`, `frontend/js/pages/overview.js`, `frontend/index.html` |
| **S (system)** | `frontend/app.css`, `frontend/alive.css`, `frontend/js/alive.js`, `charts.js`, `core.js`, `contextbar.js`, `motion.js`, `facets.js`, `promo.js`, `bubbles.js`, `explore.js`, `workcard.js`, `timebar.js`, every `js/pages/*.js` **except** `overview.js`, `scripts/contrast-check.py` |

If you need a change in a file you do not own, put it in your final report instead of making it.

## 1. The banned list (applies everywhere)

| Tell | Where it is now | Do this |
|---|---|---|
| Arrows in buttons/links | `"← All actors"` (actors.js), promo pager `‹` `›` (promo.js), `previewLabel("→ …")` (core.js) | Text only: "All actors"; pager buttons read "Previous" / "Next" (`btn secondary small`); preview label "Preview: 1 Jan 2026 to 31 Mar 2026 (90 days)". The `↗` after inline external text links stays: it is a functional new-tab cue on links, not a button ornament. |
| Little dots between words | every `" · "` in JS and HTML: story-meta lines (news, actors, watchlist, overview), news author/similarity, crime.js publisher/program lists, sources.js dialog line, bubbles.js meta, contextbar `#ctx-win`, core.js `parts.join(" · ")` (freshness) and `document.title`, facets `filter-sep` "·", workcard line, overview status line, index.html `.ctx-sep` | Commas in running text ("28 Nov 2026, 12 outlets, 30 documents"). `document.title` = "Overview – Cybercrime Visualization" (en dash). Filter button: "Filter" / "Filters: 3". ctxbar: page name and section name are two spans separated by CSS `gap: 12px`, the section in `--muted` weight 500; no glyph. Freshness: sentences joined with ". ". |
| Eyebrows / small caps labels over headings | `.ft-h` in the data notes is a real heading, keep; check for any remaining uppercase/letter-spaced micro-labels | None may remain (`text-transform: uppercase` banned; `letter-spacing > .02em` on small text banned). |
| Italics | `font-style: italic` in app.css (`.crawler-change text`, `.timebar .nocover text`, `#window-span.ghost`, `#window-ghost`, `.find .results .grp.norm`); `h("i", { text: "Updated …" })` in bubbles.js | Remove every italic. Use `--muted` colour for the quieter text instead. `h("i")` used as an empty icon element (kindChip, typeChip, workcard rail, skeleton) is fine. |
| Sparkle icons | check `✦ ✧ ★ ✨` and sparkle SVGs | None. |
| Everything in a card | `.panel` (white box, border, 3px ink top), `.facts.region`, `.xcard`, `.srccard`, `.side`, `.filters`, `.graph-canvas`, `.window`, `.callout`, `.notice` | **Swiss sheet, not cards.** Content sits on the page. A section is marked by a **1px ink rule across its top** (`border-top: 1px solid var(--ink)`), `padding-top: 14px`, no background, no side/bottom borders, no radius, no shadow. Grid gaps grow to `40px 32px` so whitespace separates sections. Keep a surface only where something truly floats or must be read against white: popovers, dialogs, search results, the `.find` input, tables (`--well` stripes are fine), the graph canvas (white plot area, no border), the bubble chart plot. |
| Numbered sections | ctxbar `"Section 3 of 8"` (`#ctx-k`) | Remove the counter text entirely (the 2px progress rail stays). Ranked lists (`ol.news-mini`, top-N tables) keep their numbers: they are rankings, not section numbers. |
| Pulsing / status dots | `.fresh .dot` green/red/yellow dot in the sidebar | Remove the dot. Freshness is words only: "Updated 6 minutes ago" / "Not updating: the crawler stopped 2 days ago" (the text already carries the meaning). Keep the yellow warn state as text weight 700 on the rail, no dot. |
| Blurry glows behind the hero | none yet | The hero light (section 2) is a directional linear falloff, never a radial blob. |
| Instrument Serif | not used | Keep it that way. One typeface: Schibsted Grotesk. Plex Mono only for hashes, IoCs, CVE ids, wallet addresses, code. Chart tick labels switch from mono to Schibsted with `font-variant-numeric: tabular-nums`. |
| Coloured left borders | `.ttp li` (tool green), `.layer` (sources pipeline), `.callout`/line ~348 (`--select` left bar), `.caveat` | No left stripes. `.callout`, `.notice`, `.caveat`: full-width block with `--select-wash` background, 1px `--select-ink` top rule, a bold lead word ("Note.", "Watchlist."). `.layer`: 1px ink top rule like any section. `.ttp li`: plain list, `padding-left: 0`, tool name in bold. Segmented-control dividers between buttons are fine. |
| Three icon cards in a row | `.explore` / `.xgrid` / `.xcard` | Becomes an **index list**: full-width rows separated by 1px ink rules; each row = page name (20px, 800) + one sentence (muted) on the left, its thumbnail (existing SVG, 160×64) on the right, the whole row one link. No card box, no lift/shadow on hover; hover underlines the page name. Below 640px the thumbnail drops under the text. |
| Pills above headlines | check promo, watchlist, news story headers, actor profile | No chip/tag/badge sits above a heading. Tags after a title in a meta line are fine. |
| The word "real" | `sources.js`: "one entity per real-world thing" | "one entity per group, organisation, indicator or wallet". Search all user-visible strings (not comments) for `real`. Quoted data ("Real Estate…") stays. |
| Made-up statistics | — | Confirm none in static copy; every figure from the API. |
| Two-word sentences | scan visible copy | No sentence of two words or fewer in prose ("Not loaded." → "This section did not load."). Button labels are not sentences. |
| Sections fading on scroll | `Charts.reveal` (IntersectionObserver bar grow, v12), `main.enter` page fade (`enter-below/above/left/right`), explore thumbnails' first-view `th-play`, the timebar demo glide | **Remove all of it.** Charts appear drawn. Pages swap without a fade. Thumbnails are static. `Charts.reveal` stays exported as a no-op so callers do not break (or remove the callers in files you own). |
| Dithered photos | none | Keep it that way. |

### Motion budget after v13

Only **one** ambient motion: the hero moment (section 2). What stays because the user causes it: hover/focus colour changes, the nav pill sliding when you change page, the timebar brush following a drag, popover open/close, KPI numbers updating on a window change (they may count over ≤320ms), the promo strip's morph when new data is applied. What goes: page-enter fades, scroll reveals, owl auto-blink and auto-hop (the owl still glances left on footer hover), the search placeholder typewriter (placeholder becomes static: `Search stories, actors, victims, CVEs and indicators, e.g. Qilin`), the timebar tip's pixel-hand glide (the tip text and its Dismiss button stay, static).

## 2. The Overview hero (agent H)

The Overview opens with one monumental number: the leak-site claims in the selected window, set edge to edge.

### Structure

`index.html`: add `<section class="hero hidden" id="hero" aria-labelledby="hero-h"></section>` as the **first child of `.content`**, before `#notice` and `.window`. `hero.js` exports `App.hero = { render(data), hide() }`. Overview calls `render`; on every other page `hide()` runs (hook it into `App.onRender` or call it from core's page switch through `App.onRender(page => page !== "overview" && App.hero.hide())`; `App.onRender` exists in core.js; read it).

```
<section class="hero" id="hero">                         Swiss grid: 12 columns, gutter 24px
  <h1 id="hero-h" class="hero-h">                         spans columns 1-12
    <span class="hero-num" data-key="kpi-claims">12,499</span>
    <span class="hero-line">leak-site claims between 28 Nov 2025 and 27 Nov 2026</span>
  </h1>
  <svg class="hero-obj" aria-hidden="true">…</svg>      absolutely centred on .hero-num
  <dl class="hero-spec tl">  <dt>Groups posting</dt><dd>210</dd>  </dl>
  <dl class="hero-spec tr">  <dt>On the previous 365 days</dt><dd class="up">+19%</dd> </dl>
  <dl class="hero-spec bl">  <dt>Victim countries</dt><dd>139</dd> <small>known for 55% of claims</small></dl>
  <dl class="hero-spec br">  <dt>Posted the most</dt><dd><a href="#/actors/…">Qilin</a></dd> <small>1,431 claims</small></dl>
  <div class="hero-dock" role="group" aria-label="Time window">  presets + "Custom dates" </div>
</section>
```

Sentence, corners and their sources (all from `/overview` and `/series`, already fetched in overview.js):
- `hero-line`: `leak-site claims between {start} and {end}` (dates with `fmt.date`).
- TL: `ov.actors`, label "Groups posting" (1 → "Group posting").
- TR: change vs prior: `fmt.change(...)`. Value `+19%` with class `up`/`down` colour; label `On the previous {n} days ({prior claims})`. If not comparable: value = prior claims, label "Previous {n} days, not comparable". If no prior: omit the corner (the grid keeps its place).
- BL: `ov.countries`, "Victim countries", small: `known for {pct} of claims`.
- BR: `ov.top_actor.name` as a link, "Posted the most", small `{n} claims`. Omit if none.
- Then the old `.facts` row on Overview is **removed** (the hero carries claims, groups, change, countries, top group). `seen_by_2plus_sources` moves into the notes callout below the hero as a sentence: "6,114 of these claims were seen by two crawlers." Keep the `data-key="kpi-…"` attributes on the hero values so the existing KPI count on window change still works (check how core.js finds `[data-key][data-num]`).
- Remove `App.head(main, "Bottom Line Up Front", …)` on Overview: the hero `h1` is the page's only `h1`. Make sure no other `h1` remains on Overview.

### 1) One bold typeface, edge to edge

`.hero-num`: Schibsted Grotesk, `font-weight: 900`, `letter-spacing: -0.055em`, `line-height: .78`, `font-variant-numeric: lining-nums proportional-nums`, colour `--ink`, `white-space: nowrap`, `display: block`.
Fit to the content width with JS (not vw): render at 100px, measure `getBoundingClientRect().width`, set `font-size = 100 * targetWidth / measured` where targetWidth = hero inner width (hero padding 0 24px). Cap so the number's height ≤ 46vh. Re-fit on `ResizeObserver` (rAF-throttled) and after `document.fonts.ready`. Set the font-size with `el.style.setProperty("--num-size", px)` and CSS `font-size: var(--num-size)`.
`.hero-line`: `display: block`, 22–28px (`clamp(20px, 1.9vw, 28px)`), weight 700, `--ink`, max-width 32ch, margin-top 18px, left aligned to column 1.

### 2) The hero object, dead centre over the number

`svg.hero-obj`: the weekly shape of the window as a **solid extruded bar ribbon**: the data is `ser.buckets` (aggregate to at most 52 bars: sum consecutive buckets). Box: width 44% of the hero, height 30% of the number's rendered height; positioned `position: absolute` with its centre exactly on the centre of `.hero-num`'s box (compute in the same fit pass; set `--obj-x`, `--obj-y`, `--obj-w`, `--obj-h`).
Each bar is three faces, lit from the top-left:
- front: `#E5751F` (VT burnt orange, `--cta`)
- top face (parallelogram, depth 6px up-right): `#F6A867`
- right side face: `#A9500F`
Bars sit on a common baseline; heights scaled to the max bucket; min visible height 2px for non-zero; gap 22% of the bar pitch.
It is `aria-hidden="true"` (decorative; the same series is the "Claims over time" chart below).

### 3) One directional studio light

Light comes from the top-left, everywhere in the hero, and nowhere else:
- Hero background: `linear-gradient(122deg, #fbfaf6 0%, #f4f2ec 42%, #e4dfd3 100%)` (a falloff, not a glow; no radial gradients, no blur).
- The object casts one shadow down-right: `filter: drop-shadow(22px 26px 0 rgba(11,13,16,.10)) drop-shadow(10px 12px 14px rgba(11,13,16,.22))` (a crisp contact shadow plus a soft one, same direction).
- The dock's shadow also falls down-right (see 5). Nothing else in the hero has a shadow.

### 4) Swiss grid, specs pinned to the corners, 60% empty

`.hero`: `display: grid; grid-template-columns: repeat(12, minmax(0, 1fr)); grid-template-rows: auto 1fr auto auto; column-gap: 24px; min-height: clamp(560px, calc(100vh - var(--bar-h) - 40px), 900px); padding: 28px 24px 32px; position: relative; overflow: hidden; margin: 0 0 32px; border-bottom: 1px solid var(--ink);`
- `.tl` row 1, columns 1–3; `.tr` row 1, columns 10–12, right aligned.
- `h1` row 2, columns 1–12, `align-self: center`.
- `.bl` row 3, columns 1–3; `.br` row 3, columns 10–12, right aligned.
- dock row 3 (or 4 below 900px), columns 4–9, centred.
- `.hero-spec dt`: 13px, weight 600, `--muted`, no uppercase, no letter-spacing. `dd`: 30px, weight 800, `--ink`, tabular numbers, margin 0. `small`: 13px `--muted`. `.up` uses `--up`, `.down` uses `--down`.
- At least 60% of the hero's area is empty: no texture, no icons, no extra copy.
- 900px and below: corners become a 2×2 grid **under** the number (row 3), dock below them, number still edge to edge. 640px and below: hero `min-height: auto`, padding `20px 14px`, specs 2×2 with `dd` 24px.

### 5) One quiet frosted glass control dock

`.hero-dock`: the only control in the hero.
- Contents: the preset windows (reuse the same preset list and handler as `#presets` in core.js: read how presets are built and call the same `App.setWindow`/preset function; buttons get `aria-pressed`) plus one `Custom dates` button that scrolls `.window` into view and focuses `#d-start`.
- Look: `display: inline-flex; gap: 2px; padding: 5px; border-radius: 14px; background: rgba(255,255,255,.62); backdrop-filter: blur(18px) saturate(1.5); -webkit-backdrop-filter: same; border: 1px solid rgba(255,255,255,.75); box-shadow: inset 0 1px 0 rgba(255,255,255,.9), inset 0 -1px 0 rgba(11,13,16,.06), 8px 12px 28px rgba(11,13,16,.14);` (shadow down-right, matching the light).
- Buttons inside: transparent, 36px tall, `padding: 0 14px`, radius 10px, weight 650, `--ink`. Pressed: background `--ink`, colour `#fff`. Hover: `rgba(11,13,16,.07)`. Focus ring stays visible (`--focus`).
- It sits only over the light paper (never over the number or the object), so ink text keeps ≥ 7:1. Verify in the browser at 1440, 1024, 375.
- The old `.window` panel stays below the hero (it holds the timebar brush and the date inputs; the ctxbar watches it).

### 6) Motion: one living hero moment

The only ambient animation in the dashboard:
- **On first load of the Overview:** the bars rise from the baseline, left to right, 40ms stagger capped at 700ms total, each 420ms `var(--ease-settle)`, and the number counts from the previous period's count (or 0) to the current, 900ms `var(--ease-out)`, both via Web Animations / rAF. Plays once per page load.
- **On every window change while on the Overview:** the ribbon morphs from the old bar heights to the new ones (keep the last heights in a module variable in hero.js; if the bar count differs, resample old to new length), 480ms, and the number counts old to new, 480ms.
- Reduced motion: final state at once, no count.
- Nothing loops, nothing runs longer than 1.2s (WCAG 2.2.2).

### Overview after the hero

- Remove the `" · "` separators in overview.js (news-mini meta, status line) per section 1.
- The `notes` callout, watchlist callout, "Beyond leak sites" and the grid follow the hero unchanged in content; their card-to-sheet restyle is agent S's CSS.
- `index.html` also: drop the `<span class="ctx-sep">` and `<span class="ctx-k">` from the ctxbar markup; drop the `.fresh .dot` span from `#fresh`; change the search placeholder to `Search stories, actors, victims, CVEs and indicators, e.g. Qilin`; `<title>` "Overview – Cybercrime Visualization"; add `hero.css` after `alive.css` and `js/hero.js` before `js/pages/overview.js` (check load order: it must load after core.js); bump every `?v=20261206a` to `?v=20261207a`.

## 3. Review checklist (Opus, afterwards)

1. Overview at 1440×900, 1024×768, 375×812: number edge to edge, object centred on it, corners pinned, dock over paper only, ≥ 60% empty, no overlap or clipping, no horizontal scroll.
2. Window change: morph + count, then still. Reduced motion: none.
3. Every page: no `·` between words, no italics, no left stripes, no card boxes, no "Section n of m", no status dot, no arrows on buttons, no scroll fades.
4. axe: no serious/critical violations; contrast script passes; `node --check` all JS; pytest units; e2e after the test update pass.
