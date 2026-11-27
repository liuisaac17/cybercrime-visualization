# Accessibility notes (WCAG 2.2, Level AA)

How the dashboard (`frontend/`) meets the WCAG 2.2 success criteria that apply to it, and what to keep in mind when
you change it. The criteria are those of the W3C Recommendation of 12 December 2024. Colour figures were computed with
the WCAG relative-luminance formula (the same one WebAIM's contrast checker uses); re-check with
<https://webaim.org/resources/contrastchecker/> after changing any token in `app.css`.

## Colour and contrast

There is one colour theme, light: warm off-white page (`--page` #f6f6f3), white panels (`--surface`), a pale well
(`--well` #f0f0ec) and near-black ink. There is no dark mode and no theme switch: one palette is easier to keep
accessible, prints the same, and charts are validated against exactly the surfaces they appear on.

Text needs 4.5:1 (1.4.3); interface parts and chart marks need 3:1 against what they sit on (1.4.11). Every token pair
the interface uses, worst case against the three backgrounds (`--page`, `--surface`, `--well`):

| Token | Used for | Worst case | Needs |
|---|---|---|---|
| `--ink` | body text | 15.6:1 | 4.5 |
| `--ink-2` | secondary text, nav | 8.4:1 | 4.5 |
| `--muted` | notes, eyebrows, axis labels | 5.6:1 | 4.5 |
| `--link` | links | 6.6:1 | 4.5 |
| `--up`, `--down` | change up / down (always with a sign or a glyph, never colour alone) | 5.7:1 | 4.5 |
| `--select-ink` on the window | window edges and handles | 7.9:1 | 4.5 |
| `--edge` | borders of inputs, buttons and tags | 3.8:1 | 3 |
| `--axis` | axis lines, bars in the time window | 3.6:1 | 3 |
| `--focus` | focus ring | 6.3:1 | 3 |
| `--k-actor` ... `--k-place` | entity chips and graph nodes (each kind also has its own shape) | >= 3.7:1 | 3 |
| `--seq-4` ... `--seq-6` | upper half of the sequential ramp | >= 3.9:1 | 3 |
| `--s-news`, `--s-research`, `--s-social`, `--s-linkedin`, `--s-digest` | source type of a news document (stacked coverage chart, chips) | >= 3.6:1 | 3 |
| heat-map cell labels | the label takes `--ink` or `--surface`, whichever contrasts more with the cell (`Charts.textOn`) | >= 4.5:1 | 4.5 |

The five source-type colours are a categorical set used in one fixed order (news, research, social, LinkedIn,
digest; never re-assigned by rank or when a filter hides a type). Besides clearing 3:1 each, the set was checked as a
palette: every pair that sits next to each other in the stacked bars stays distinguishable under protanopia,
deuteranopia and tritanopia (worst adjacent pair ΔE 8.5 in OKLab ×100) and for normal vision (worst 25.8). Identity is
never colour alone: the chart has a legend with names and totals and a Table view, segments are separated by a
surface gap, and the chips beside documents carry the type's name and a distinct shape (square, ring for digests,
dot for social posts).

Two things are deliberately exempt. Hairlines (`--rule`, `--grid`) are decorative separators, which 1.4.11 does not
cover. The pale end of the sequential ramp (`--seq-1` to `--seq-3`) cannot reach 3:1 against the page and still read
as the light end of a ramp; every chart that uses it has a Table view carrying the same numbers, and on the world map
countries with no claims are hatched rather than painted pale, so "no data" is a pattern and not a colour.

Figures are recomputed from `frontend/app.css` with `python scripts/contrast-check.py frontend/app.css`; rerun it
after changing any token.

## Automated audit

Every page is checked with [axe-core](https://github.com/dequelabs/axe-core) 4.10 against WCAG 2.0, 2.1 and 2.2 at
levels A and AA, at desktop (1400 px) and phone (390 px) width, with every collapsible panel open, plus the search
results list and the extraction dialog: Overview, News & clusters, a story, Timeline, Graph, Actors, an actor profile,
Sources & pipeline. Result (27 Nov 2026): no violations. What the audit led to:

- Charts with keyboard-reachable bars are `role="group"`, not `role="img"` (an image's children are hidden from
  assistive technology); each reachable bar is a `button` when it acts, otherwise an `img` carrying its value.
- Every box that scrolls (`.scroll`, a sideways-scrolling table, the timeline's event list) is focusable and named
  (`role="region"`), so keyboard users can scroll it. A table inside a scrolling box doesn't scroll on its own.
- The graph's zoom buttons sit above the drawing, so their full 34 px target is reachable on phones.

Automated checks find about a third of real problems; the checklist below covers the rest by hand.

## News & clusters page

- Filters are one labelled row (`role="search"`) above everything they change, and live in the URL like the window.
- Stories are an ordered list (`ol`) so the rank is announced; each title is an `h3` link to the story.
- Long summaries are clamped to three lines in the list; the full text is on the story page, one link away.
- Dates that are estimates (the source gave none, e.g. LinkedIn results) are marked "≈" in text, not by colour.
- Category and change figures use the same `hbars` pattern as the Overview, with a Table view.

## Checklist by success criterion

| SC | Level | How it is met |
|---|---|---|
| 1.1.1 Non-text content | A | Charts are `role="img"` with a label and have a Table twin (the **Table** button) with every value. Entity chips carry their kind as text; the shape glyph is `aria-hidden`. |
| 1.3.1 Info and relationships | A | One `h1` per view, `h2` per section (panels are `section`s labelled by their heading, and a collapsible panel's `h2` holds the disclosure button), key figures are a `dl`, legends are lists, the four layers are an `ol`, tables have `th scope="col"` and `aria-sort`. |
| 1.3.2 Meaningful sequence | A | DOM order is reading order; the "value above label" look of the key figures is CSS (`column-reverse`), the DOM has term then value. |
| 1.3.3 Sensory characteristics | A | Instructions name controls, not positions or colours ("the **Table** button", not "the button on the right"). |
| 1.3.4 Orientation | AA | No orientation lock. |
| 1.3.5 Identify input purpose | AA | No personal-data inputs. |
| 1.4.1 Use of colour | A | Kinds = colour + shape; change = colour + sign; status = colour + ✓/✕; the current window = amber fill + darker bars + the dates in text. |
| 1.4.3 Contrast (minimum) | AA | Table above. |
| 1.4.4 Resize text | AA | Everything is in rem/em/px type with no fixed heights on text containers; tested at 200%. |
| 1.4.10 Reflow | AA | Single column under 1100px, 14px gutters at phone width, no horizontal page scroll at 375px; data tables scroll sideways inside their own box (the two-dimensional exception). |
| 1.4.11 Non-text contrast | AA | Table above (`--edge`, `--axis`, kinds, focus ring). |
| 1.4.12 Text spacing | AA | No fixed-height text boxes; tested with the WCAG text-spacing bookmarklet. The only clipped text is the three-line story summary in the News list, whose full text is on the story page. |
| 1.4.13 Content on hover or focus | AA | Tooltips open on hover *and* focus, stay while the trigger is hovered, never cover the trigger, and **Escape** dismisses them. |
| 2.1.1 Keyboard | A | Every chart hit area, graph node, timeline mark, heat-map row and table row with an action is focusable and works with Enter (Space where it is a button). The time window has keyboard control (below). |
| 2.1.2 No keyboard trap | A | The only modal is a native `dialog`; Escape and **Close** leave it. |
| 2.1.4 Character key shortcuts | A | None. |
| 2.2.1 / 2.2.2 Timing, pause | A | Nothing times out. New data is *announced* (a notice with "Show the new data"); the page never re-renders itself. |
| 2.3.1 Three flashes | A | No animation beyond a 200 ms zoom transition, disabled under `prefers-reduced-motion`. |
| 2.4.1 Bypass blocks | A | "Skip to content" link, first in the tab order. |
| 2.4.2 Page titled | A | `document.title` is "Page · Cybercrime Visualization" for every view. |
| 2.4.3 Focus order | A | Follows the DOM: skip link, masthead, search, nav, time window, page. |
| 2.4.4 Link purpose | A | Links read as their destination; external links say "(opens in a new tab)". Buttons repeated per panel ("Table", "Extraction") carry the panel or report title in `aria-label`. |
| 2.4.5 Multiple ways | AA | Nav, search, and the graph. |
| 2.4.6 Headings and labels | AA | Every field has a visible or `sr-only` label; headings describe the section. |
| 2.4.7 Focus visible | AA | 2px `--focus` ring with offset everywhere (the old `outline: none` on suggestion lists is gone); inverted controls use the amber ring. |
| 2.4.11 Focus not obscured (minimum) | AA | Sticky table headers are one row tall; the tooltip is `pointer-events: none` and positioned above the trigger; nothing else is fixed. |
| 2.5.1 Pointer gestures | A | Zoom and pan on the graph have buttons (+, −, fit); the time window has presets, date fields and keys. |
| 2.5.2 Pointer cancellation | A | Actions fire on click/pointer-up; a click on the time bar without a drag changes nothing. |
| 2.5.3 Label in name | A | Visible button text starts the accessible name. |
| 2.5.4 Motion actuation | A | None. |
| 2.5.7 Dragging movements | AA | Time window: presets, two date inputs, or the keyboard (← → move a week, Shift+← → move the end, Alt+← → move the start, Home/End). Graph: zoom buttons; dragging nodes only rearranges. |
| 2.5.8 Target size (minimum) | AA | Buttons ≥ 28–34px tall, filter fields 34px, tags 24px, nav links 44px, preset chips 32px, graph nodes get an invisible 24px hit circle, time-window handles a 24px grip; table sort buttons are 24px tall. |
| 3.1.1 Language of page | A | `lang="en"`. |
| 3.2.1 / 3.2.2 On focus, on input | A | Nothing changes context on focus. Changing a filter or the window updates the view, which is the stated purpose of the control. |
| 3.2.3 / 3.2.4 Consistent navigation and identification | AA | Same masthead, nav, window strip and footer on every view; "Table" means the same thing everywhere. |
| 3.2.6 Consistent help | A | The footer ("About the data", "Machine access") is in the same place on every view. |
| 3.3.1 / 3.3.3 Error identification and suggestion | A/AA | An end date before the start date is named in text (`role="alert"`), the field is `aria-invalid`, and the message says what to do. |
| 3.3.2 Labels or instructions | A | Labels on every field; the time bar's label explains drag and keys. |
| 3.3.7 Redundant entry | A | The window is in the URL and carried into every link, so it never has to be re-entered. |
| 3.3.8 Accessible authentication | AA | No authentication. |
| 4.1.2 Name, role, value | A | Search is a combobox (`aria-expanded`, `aria-activedescendant`) over a listbox of options; presets are `aria-pressed` buttons; each collapsible panel is a disclosure (`aria-expanded`, `aria-controls`); toggles expose state. |
| 4.1.3 Status messages | AA | One polite live region (`#live`) announces loading, loaded, search result counts and graph selections; the "new data" notice and filter notes are `role="status"`. |

Not applicable: 1.2.x (no media), 1.4.2 (no audio), 2.2.x beyond those listed, 2.4.x AAA.

## Keeping it this way

- Add a colour → add it to the table above with its worst-case ratio, and to `scripts/contrast-check.py`.
- Add a chart → give it a `Table` twin and a `role="img"` label; make hover marks focusable when there are fewer than ~120.
- Add a control → visible label or `aria-label`, ≥ 24px target, works with Enter.
- Add something that changes without a click → say it through `App.announce()` or a `role="status"` element, never with focus.
