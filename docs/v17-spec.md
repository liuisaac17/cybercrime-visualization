# v17: effects that fit a cybercrime dashboard, buttons with character, an Intelligence Community BLUF

Opus design spec. Sonnet agents build; Opus reviews. Branch `v12-unslop`, working tree only. **Do not commit, merge, stash, reset or push.**

## 0. Decisions

The two Instagram reels could not be watched from here (video behind a login). The effects are designed from the user's descriptions of them.

| Effect asked for | Where it goes, and why |
|---|---|
| **Glass shatter** page transition | Named **Breach**. Only on deliberate drill-downs: the hero's crime icons and the "More to explore" cards. Cracks run out from the point you clicked, then the page falls away in shards and the next page is already behind it. A break-in is this dashboard's subject. Not on the sidebar, Back/Forward or anything you do often: a shatter on every click would be slow and tiring. |
| **Pour scroll** | The page-progress fill. The floating glass context bar fills with a rose liquid as you read down the page, its surface sloshing with your scroll speed and settling when you stop. The hero's bottom edge is a liquid surface that ripples as you scroll from the hero into the content. A wave filling a glass is a progress gauge, which a long dashboard needs. |
| **Follow text** | Named **OODA ghost** (Observe, Orient: the readout that tells you what you are looking at). Over a time chart and over the hero ribbon, a readout follows the pointer with a short spring lag: "Week of 12 Oct 2026: 287 claims". In the hero the big number and the corner figures lean a few pixels toward the pointer, like a magnet. It is never on body text. |
| **Liquid glass menu that splits light when scrolling** | The floating context bar and the phone tab row bend what scrolls under them and split it into red, green and blue at the edges. The split grows with scroll speed and relaxes when you stop. This is real refraction of the page underneath (an SVG displacement backdrop filter, Chromium); other browsers keep the plain glass. |
| **Buttons** (11 from the second reel) | One effect per **kind** of button, so the behaviour stays learnable (section 5). Seven are used. Not used: Bouncy (it breaks the no-bounce motion rule), Liquid arrow, Side swap and Dock (they overlap with the ones chosen). Arrows appear **only on hover and focus**, so buttons at rest keep v13's "no arrows in buttons". |
| **More, from Opus** | **Decrypt**: when the time window changes, the Bottom line text resolves from scrambled glyphs, like a file being decrypted (≤ 600 ms). **Target lock**: investigate-type buttons get viewfinder brackets. **Redaction** (suggested, not built): victim names in claim tables shown as black bars that wipe off on hover or focus. This is a privacy choice the lab should make, so it is offered rather than built. |
| **BLUF** | Rewritten in the Intelligence Community's Bottom Line Up Front form: the judgment first, then key points, then confidence and gaps, with a TLP:CLEAR marking (section 6). |
| **shadcn MCP** | Queried from this session (it is a stdio MCP server): its `button` source gives the button system's variants (default, secondary, outline, ghost, link, destructive), sizes (xs, sm, default, lg, icon) and focus ring (3px ring at 50%). Section 5 builds on that taxonomy with `data-variant` and `data-size` attributes. |

### The safety rails for every effect
- **One switch turns them all off**: "Effects" in the header (`App.switch`), saved in `localStorage["fx"]`. It starts **off** when the reader prefers reduced motion, otherwise on. Every effect checks `App.fx.on()`.
- Reduced motion or Effects off: no shatter (plain navigation), no waves (a still fill), no follow lag (the readout snaps), no lean, no split, no scramble, buttons change colour only.
- Nothing moves by itself: every effect is caused by a click, a scroll or the pointer, and settles within 1.2 s (WCAG 2.2.2). No loops; `requestAnimationFrame` only while something is settling.
- No layout shift: only `transform`, `opacity`, `clip-path` and filters.
- Keyboard: anything a hover shows, focus shows too. Every link still works with JavaScript effects failing.
- Text contrast holds in every frame: no text sits on a moving colour unless both states pass 4.5:1.

## 1. Ground rules

Vanilla JS, CSP (`script-src 'self'`, `style-src 'self'`, `img-src 'self' data:`: no inline script, no `style=""` in markup; `setProperty` and SVG attributes are fine), keep line endings, ASCII in JS, `node --check`, **no edits to `backend/tests/`**, ports X **8081**, P **8082**, F **8083**, B **8084**, never 8000/8010, stop your server by port. Test with Playwright scripts (backend/.venv), screenshots in `C:\Users\hongj\AppData\Local\Temp\claude\s\415463004521\scratchpad`, Read them. Report the tests you break and what they should assert.

| Agent | Owns |
|---|---|
| **X (fx core + Breach)** | new `js/fx.js`, new `js/fx-shatter.js`, new `fx.css` |
| **P (pour + split + page wiring)** | `index.html`, `js/contextbar.js`, new `js/fx-pour.js`, new `js/fx-split.js`, new `pour.css` |
| **F (OODA ghost + Decrypt + BLUF)** | `js/charts.js`, `js/hero.js`, new `js/fx-decrypt.js`, `js/pages/overview.js`, and in `app.css` only the `.bluf` rules |
| **B (buttons)** | new `js/fx-buttons.js`, new `buttons-fx.css` |

`index.html` (P) loads, in this order: `fx.css`, `pour.css`, `buttons-fx.css` after `glass.css`; `js/fx.js` and `js/fx-decrypt.js` right after `js/switch.js`; `js/fx-shatter.js`, `js/fx-pour.js`, `js/fx-split.js`, `js/fx-buttons.js` right before `js/boot.js`. Adds the mount `<span class="fx-toggle" id="fx-toggle"></span>` in the header just before the bell. Bumps every `?v=` to `20261211a`.

`App.fx` (X, `fx.js`): `{ on(): boolean, set(bool), onChange(fn), reduced: boolean }`. It renders the header switch into `#fx-toggle` (label "Effects") and fires `onChange` listeners; other modules subscribe.

## 2. Breach (agent X)

- Triggers: clicks (and Enter) on `#hero a.hero-art-link` and `#explore a.xcard` (select them yourself; no edits to their files). Modifier clicks and middle clicks navigate normally.
- On trigger with `App.fx.on()`: prevent the default, build the shards, then set `location.hash` to the link's href at once, so the next page renders underneath while the shards fall.
- Shards: take a snapshot of what is on screen by cloning `.main-col` once per shard (8 to 12 shards: measure; drop to 8 if building takes over 40 ms), each clone `position: fixed` at the same place, `inert`, `aria-hidden`, ids removed, canvases copied with `drawImage`, and clipped to one shard polygon (`clip-path: polygon(...)`). The polygons come from a radial crack pattern around the click point: 5-7 rays plus one ring, so pieces near the impact are small.
- Sequence: 0-90 ms white crack lines (an SVG overlay, 1.5px `#FFF5F5` with a dark 1px shadow) run out from the impact; 90-700 ms the shards fall with gravity, a small random rotation (≤ 18°) and a push away from the impact; they fade out over the last 200 ms. Then everything is removed. One `requestAnimationFrame` timeline or Web Animations, nothing left behind.
- Focus goes to the new page's `main` as normal; `#live` announces the new page as it does now.
- Reduced motion or Effects off: plain navigation.

## 3. Pour and split (agent P)

**Pour, context bar** (`contextbar.js`, `fx-pour.js`, `pour.css`): replace the 2px progress rail inside the floating glass context bar with a liquid fill behind its content: height of the bar, width = progress (as now), filled `#FEE2E2`→`#FCA5A5` with a 2px `#DC2626` crest line on its leading edge drawn as a wave (SVG path, 2 sine terms). Wave amplitude follows scroll velocity (spring-damped, settles in ≤ 1.2 s, max 4px), and the surface tilts slightly in the scroll direction. Ink text on `#FCA5A5` is about 9:1; check every state.
**Pour, hero edge**: the hero box's bottom edge becomes a liquid surface: a wave clip that is flat at rest and ripples (amplitude from scroll velocity, ≤ 10px, damped) while you scroll past the hero. Do not cut into the dock or the bottom specs (keep 16px clear).
**Split** (`fx-split.js`): inject into `index.html` an SVG `<filter id="lg-split">`: a displacement map (`feImage` with a data-URL lens map: neutral grey in the middle, a gradient at the edges), three `feDisplacementMap`s on the source isolated per channel (`feColorMatrix`), scales `k`, `1.1k`, `1.2k`, recombined with `feBlend mode="screen"`. Apply it as `backdrop-filter: url(#lg-split) blur(10px) saturate(160%)` to `#ctxbar` and the phone tab row when `CSS.supports('backdrop-filter','url(#lg-split)')` is true and Chromium renders it (verify in a screenshot); else leave the v14 glass. `k` rests at 6 and rises with scroll velocity to 24, decaying over 400 ms (set the attributes only while it changes). Under reduced transparency, more contrast, reduced motion or Effects off: no filter (v14 glass, or solid).

## 4. OODA ghost, Decrypt, and the BLUF (agent F)

**OODA ghost** (`charts.js`, `hero.js`): over `Charts.timeBars` charts and the hero ribbon, a readout follows the pointer with a spring (stiffness 0.18, damping 0.75 per frame; settles), plus a 1px crosshair at the bar under the pointer. Text: "Week of 12 Oct 2026: 287 claims" (use the chart's granularity: Day of / Week of / Month of). Style: 13px, `#FFF5F5` on `rgba(17,20,24,.92)` with a radius 8px, `aria-hidden` (the charts' tables and existing tooltips stay the accessible path). It flips side near the edges and never leaves the chart. Touch: shows on tap, no follow. Reduced motion / Effects off: it snaps to the pointer with no lag.
**Lean** (`hero.js`): the hero's big number, the four corner values and the ribbon translate toward the pointer by up to 6px (number), 3px (corners), spring-eased; back to rest on leave. The fit and the morph are untouched.
**Decrypt** (`fx-decrypt.js`): `App.decrypt(el)` resolves the element's text from random glyphs (`A-Z0-9#%$&@` and box characters) left to right in ≤ 600 ms. The real text is in the DOM from the start (screen readers get it at once); the animation runs on an `aria-hidden` overlay copy. Used on the Bottom line box and the hero sentence **when the window changes** (not on first load). Reduced motion / Effects off: none.

**BLUF** (`overview.js`, `.bluf` rules in `app.css`), Intelligence Community style:
```
Bottom line up front                              TLP:CLEAR   As of 27 Nov 2026
BLUF: Ransomware and data-extortion activity rose 19% in the 365 days to 27 Nov 2026:
12,499 leak-site claims by 210 groups, led by Qilin. Named victims were most often in the
United States and in manufacturing.
Key points
• Trend: 12,499 claims, up 19% on 10,530 in the previous 365 days.
• Actors: Qilin posted the most (1,421); The Gentlemen grew fastest among the 15 most active (+1,659%).
• Targeting: where the country is known (50% of claims), the United States accounts for 40%; manufacturing is the most named sector (911).
• Reporting: the most covered story was "Ransomware Attack Disrupts University of Mississippi Medical Center Operations" (52 outlets).
Confidence: Moderate. The trend compares like with like, but leak sites list only organisations that did not pay, so counts are floors, and the country is known for only half of the claims.
```
- The BLUF sentence is bold; it leads with the judgment (direction and size of the change), then the scale, then the leader and the main targets. "rose / fell / was level (within ±2%)". If the prior period is not comparable: "Ransomware and data-extortion activity cannot be compared with the previous period (different sources); …" and say what can be said.
- **Confidence** uses IC terms and fixed rules, never a guess: **High** when the prior period is comparable, at least 30% of claims were seen by two crawlers, and the country is known for at least 60%; **Moderate** when the prior period is comparable but either coverage test fails; **Low** when it is not comparable or there is no prior period. The sentence names which tests failed.
- **TLP:CLEAR** (FIRST Traffic Light Protocol 2.0: may be shared freely; the data is open source) as a small tag: black text on white with a 1px ink border, per the TLP colour guidance for CLEAR. "As of" uses the window's end date.
- Every figure from the API the Overview already fetches; names are links as now; no predictions.

## 5. Buttons (agent B)

`fx-buttons.js` adds `data-variant`/`data-size` to existing buttons by selector (shadcn taxonomy: `.btn` → default, `.btn.secondary` → secondary, `.toggle` → ghost, `.btn.small` → sm) and adds the decorative parts (all `aria-hidden`) to buttons as they appear (a `MutationObserver` on `document.body`, cheap: only new `button`/`a.btn`). When a button's label text changes later (e.g. "Filter" → "Filters: 3"), the effect copies update from the live label (observe `characterData`/`childList` on decorated buttons); the visible label is always the real text node.

| Kind | Selector (examples) | Effect | From the reel |
|---|---|---|---|
| Primary actions | `.btn` (not secondary), e.g. "Count bulk dumps" row buttons, "Apply", "Find connection" | **Rollover**: the label rolls up and a fresh copy rolls in from below while the fill deepens `#DC2626` → `#7F1D1D` (white text passes on both) | #10 |
| Secondary actions | `.btn.secondary`, pagers | **Pixel dissolve**: the button fills `--rose-900` through a 6×3 grid of cells in a fixed random order (300 ms), text turns white when ≥ 50% filled; reverses on leave | #6, ties to the footer pixel field |
| Navigation CTAs | buttons and `a.btn` that go somewhere: "Read the coverage", "Change window", "Show the new data", "See the matches" | **Arrow shift**: an arrow slides in from the left and pushes the label right; on leave it slides out to the right | #5 |
| Investigate | "Find connection", "Centre here", `#hero a.hero-art-link` icons, `#explore a.xcard` | **Target lock (viewfinder)**: four corner brackets open outward from the centre, the colour shifts to `--rose-600`, and (cards and buttons only) a small arrow slides through | #8 |
| Fast actions | "Show the new data" (`#notice-apply`), "Next"/"Older" pagers | **Fast forward**: a small square of chevrons stretches across the button and back | #3 |
| Glass controls | hero dock buttons; "Custom dates" | **Liquid glass**: for "Custom dates", a calendar glyph slides out left and an arrow slides in right; the preset buttons get the glass sheen sweep under the pointer only | #11 |
| Reveal | the bell, `#side-toggle` | **Arrow reveal**: a small round glyph grows out of the side, then tucks back | #7 |

All: `transform`/`opacity`/`clip-path` only, 180-320 ms `var(--ease-out)`, `:hover` and `:focus-visible` both, touch on `:active`; reduced motion / Effects off: colour change only. Focus ring: keep the existing one (it already matches shadcn's ring). No effect on disabled buttons. Check contrast of every label in its rest, mid and end frames.

## 6. Review checklist (Opus)

Breach on a card and an icon (mouse and keyboard), timing, no leftovers, focus. Pour waves settle; hero edge never cuts content. Split visible in Chromium and absent under the fallbacks. OODA ghost readout values correct against the data. Lean and Decrypt. BLUF text and confidence rule against the API. Every button kind at rest, hover, focus, reduced motion. Effects switch off = calm page. axe, contrast, units, e2e.

## 7. Sound effects (added at the user's request)

Short interface sounds for each kind of interaction. **No music, no loops, no ambient sound.** All sounds are **synthesised with the Web Audio API** in one small file (`js/sound.js`): no audio files to license or load, nothing fetched, nothing autoplayed (a browser only lets audio start after a click or key press, and every sound here answers one).

**Control**: a "Sound" switch in the header next to "Effects" (`App.switch`, `localStorage["sound"]`, default **on** because the user asked for sound; for a public release, default off is the kinder choice and is one constant). Sound off = silence. Master volume low (peak around -18 dBFS, gain ≈ 0.12), every sound ≤ 250 ms except the Breach shatter (≤ 700 ms, it matches the visual). Sounds are supplementary: every action still has its visual and text feedback (WCAG 1.4.2 is about audio that starts by itself; these do not).

**The palette** (one voice per kind, so the ear learns them; pitched to sit together, all soft attack-decay envelopes, no clipping):
| Interaction | Sound | How (Web Audio) |
|---|---|---|
| Click a button or link | soft tick | 6 ms band-passed noise burst at ~3 kHz + a 1.8 kHz sine blip, 30 ms |
| Navigate to another page or sub-tab | low two-tone "slide" | sine glide 320 → 520 Hz, 140 ms, light low-pass |
| Switch on / off | rising / falling two-note blip | triangle 660 → 990 Hz (on), 990 → 660 Hz (off), 2 × 45 ms |
| Select: preset, segmented tab, checkbox, radio, option, menu item, table sort | pluck | triangle 880 Hz with a 60 ms exponential decay; checkbox off: 660 Hz |
| Move: dragging the time window, a slider, keyboard arrows on the timebar | granular ticks | 3 ms clicks, one per step (rate-limited to 25/s), pitch rising with the position (400–1200 Hz) |
| Open a panel, popover, menu, dialog, disclosure | pop up | sine 420 → 700 Hz, 70 ms |
| Close one | pop down | sine 700 → 420 Hz, 70 ms |
| New notification arrives (the bell count goes up) | two soft chimes | sine 1320 then 1760 Hz, 2 × 90 ms, quieter than the rest |
| Error (an invalid date, a refused watchlist term) | low buzz | square 140 Hz through a low-pass, 120 ms |
| Breach shatter | glass crack then falling shards | a sharp high-passed noise crack, then 6-10 short random high pings (2–6 kHz) over 600 ms, panned by where the pieces fly |
| Decrypt | fast data ticks | 12 tiny ticks over 400 ms, quiet |

**Rules**: only trusted user events trigger sounds (`event.isTrusted`), never programmatic changes or page loads; one sound per gesture (a click that both selects and navigates plays the navigation sound only); global rate limit (no more than one sound per 40 ms, moves excepted); the context starts on the first gesture and suspends when the tab is hidden; nothing plays while Sound is off. Respect `prefers-reduced-motion` only for the shatter's long sound (use the click instead).
