# Accessibility notes (WCAG 2.2, Level AA)

How the dashboard (`frontend/`) meets the WCAG 2.2 success criteria that apply to it, and what to keep in mind when
you change it. The criteria are those of the W3C Recommendation of 12 December 2024. The palette is the blue-grey one introduced with the sidebar layout; three values were darkened or lightened, keeping their hue, to clear the thresholds below. Colour figures were computed with
the WCAG relative-luminance formula (the same one WebAIM's contrast checker uses); re-check with
<https://webaim.org/resources/contrastchecker/> after changing any token in `app.css`.

## Colour and contrast

Text needs 4.5:1 (1.4.3); interface parts and chart marks need 3:1 against what they sit on (1.4.11). Every token pair
the interface uses, against the three backgrounds (`--page`, `--surface`, `--well`):

| Token | Used for | Light, worst case | Dark, worst case | Needs |
|---|---|---|---|---|
| `--ink` | body text | 13.9:1 | 13.3:1 | 4.5 |
| `--ink-2` | secondary text, nav | 6.4:1 | 8.4:1 | 4.5 |
| `--muted` | notes, eyebrows, axis labels | 4.5:1 | 4.9:1 | 4.5 |
| `--link` | links | 6.4:1 | 7.3:1 | 4.5 |
| `--up`, `--down` | change up / down (always with a sign or a glyph, never colour alone) | 5.5:1 | 6.4:1 / 8.2:1 | 4.5 |
| `--select-ink` on the window | window edges and handles | 7.6:1 | 13.0:1 | 4.5 |
| `--edge` | borders of inputs and buttons | 3.8:1 | 5.1:1 | 3 |
| `--axis` | axis lines, bars in the time window | 3.0:1 | 3.0:1 | 3 |
| `--focus` | focus ring | 6.0:1 | 7.3:1 | 3 |
| `--k-actor` ... `--k-place` | entity chips and graph nodes (each kind also has its own shape) | >= 3.0:1 | >= 3.3:1 | 3 |
| `--seq-4` ... `--seq-6` | upper half of the sequential ramp | >= 3.7:1 | >= 4.3:1 | 3 |
| heat-map cell labels | the label takes `--ink` or `--surface`, whichever contrasts more with the cell (`Charts.textOn`) | >= 4.5:1 | >= 4.5:1 | 4.5 |

Two things are deliberately exempt. Hairlines (`--rule`, `--grid`) are decorative separators, which 1.4.11 does not
cover. The pale end of the sequential ramp (`--seq-1` to `--seq-3`) cannot reach 3:1 against the page and still read
as the light end of a ramp; every chart that uses it has a Table view carrying the same numbers, and on the world map
countries with no claims are hatched rather than painted pale, so "no data" is a pattern and not a colour.

Figures are recomputed from `frontend/app.css` with `scripts/contrast-check.py`; rerun it after changing any token.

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
| 1.4.12 Text spacing | AA | No `overflow: hidden` on text, no fixed-height text boxes; tested with the WCAG text-spacing bookmarklet. |
| 1.4.13 Content on hover or focus | AA | Tooltips open on hover *and* focus, stay while the trigger is hovered, never cover the trigger, and **Escape** dismisses them. |
| 2.1.1 Keyboard | A | Every chart hit area, graph node, timeline mark, heat-map row and table row with an action is focusable and works with Enter (Space where it is a button). The time window has keyboard control (below). |
| 2.1.2 No keyboard trap | A | The only modal is a native `dialog`; Escape and **Close** leave it. |
| 2.1.4 Character key shortcuts | A | None. |
| 2.2.1 / 2.2.2 Timing, pause | A | Nothing times out. New data is *announced* (a notice with "Show the new data"); the page never re-renders itself. |
| 2.3.1 Three flashes | A | No animation beyond a 200 ms zoom transition, disabled under `prefers-reduced-motion`. |
| 2.4.1 Bypass blocks | A | "Skip to content" link, first in the tab order. |
| 2.4.2 Page titled | A | `document.title` is "Page · Cybercrime Visualization" for every view. |
| 2.4.3 Focus order | A | Follows the DOM: skip link, masthead, search, theme, nav, time window, page. |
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
| 2.5.8 Target size (minimum) | AA | Buttons ≥ 28–34px tall, nav links 44px, preset chips 32px, graph nodes get an invisible 24px hit circle, time-window handles a 24px grip; table sort buttons are 24px tall. |
| 3.1.1 Language of page | A | `lang="en"`. |
| 3.2.1 / 3.2.2 On focus, on input | A | Nothing changes context on focus. Changing a filter or the window updates the view, which is the stated purpose of the control. |
| 3.2.3 / 3.2.4 Consistent navigation and identification | AA | Same masthead, nav, window strip and footer on every view; "Table" means the same thing everywhere. |
| 3.2.6 Consistent help | A | The footer ("About the data", "Machine access") is in the same place on every view. |
| 3.3.1 / 3.3.3 Error identification and suggestion | A/AA | An end date before the start date is named in text (`role="alert"`), the field is `aria-invalid`, and the message says what to do. |
| 3.3.2 Labels or instructions | A | Labels on every field; the time bar's label explains drag and keys. |
| 3.3.7 Redundant entry | A | The window is in the URL and carried into every link, so it never has to be re-entered. |
| 3.3.8 Accessible authentication | AA | No authentication. |
| 4.1.2 Name, role, value | A | Search is a combobox (`aria-expanded`, `aria-activedescendant`) over a listbox of options; theme and presets are `aria-pressed` buttons; each collapsible panel is a disclosure (`aria-expanded`, `aria-controls`); toggles expose state. |
| 4.1.3 Status messages | AA | One polite live region (`#live`) announces loading, loaded, theme changes, search result counts and graph selections; the "new data" notice and filter notes are `role="status"`. |

Not applicable: 1.2.x (no media), 1.4.2 (no audio), 2.2.x beyond those listed, 2.4.x AAA.

## Keeping it this way

- Add a colour → add it to the table above with its worst-case ratio in both themes.
- Add a chart → give it a `Table` twin and a `role="img"` label; make hover marks focusable when there are fewer than ~120.
- Add a control → visible label or `aria-label`, ≥ 24px target, works with Enter.
- Add something that changes without a click → say it through `App.announce()` or a `role="status"` element, never with focus.
