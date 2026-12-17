# v20: the planned list, built — build spec

Designed by Opus 5.5. Sonnet 5.5 agents build; Opus reviews. Build exactly this; report every deviation with the reason.

v20 builds everything the v19 write-up left as "planned" or "continued development":
1. Posting calendar (do groups post on weekends or holidays?)
2. Sector × country matrix
3. CSV export on every chart's table
4. Glossary page
5. Ransom-payment flow chart (family → year)
6. Compare mode (two groups, or two windows)
7. Sound off by default
8. An option that hides victim names

## 0. Ground rules (every agent)
- Repo `D:\VT Downloaded Student Google Drive\RESEARCH LABS\TECH FOR HUMANITY LAB\Ransomware\cybercrime-dashboard`, branch `v20`
  (checked out, from main 33e6dd9). **Do NOT commit, push, merge or switch branch.** Never touch `CLAUDE.md`.
- Windows, Git Bash. `node --check file.js` works. Venv `backend/.venv`; run pytest FROM `backend/`:
  `.venv/Scripts/python.exe -m pytest -q tests/<file>`. Keep the line endings each file already has.
- Servers: only your own port (A 8051, B 8052, C 8053, D 8054, E 8055), started from the repo root as
  `NEWS_BOOTSTRAP=0 backend/.venv/Scripts/python.exe -m uvicorn app.api:app --host 127.0.0.1 --port <p> --app-dir backend`
  in the background. There is no `--reload`: restart it to pick up backend changes. Stop it by port with PowerShell
  `Get-NetTCPConnection -LocalPort <p> | % { Stop-Process -Id $_.OwningProcess -Force }`. Never use ports 8000 or 8010.
- CSP: `script-src 'self'; style-src 'self'; img-src 'self' data:`. No inline scripts and no `style=""` in HTML
  (JS `el.style.x` / `style.setProperty` is fine). Data-derived text only via `textContent` / `h(..., {text})`.
- Reuse `App.h`, `App.api`, `App.win()`, `App.href`, `App.go`, `App.setParam`, `App.announce`, `App.switch`, `App.motion`,
  `App.fmt`, `Charts.panel`, `Charts.renderTable`, `Charts.hbars`, `Charts.timeBars`. Look at `js/insights.js` +
  `css/insights.css` (v19) for the house style of a new panel.
- House style (the user's standing rules): sentence case everywhere, no uppercase eyebrows, no italics, no arrows inside
  buttons, no dots between words, no coloured left stripes, no pills above headings, no entrance/scroll fades, no
  "Section n of m", no pulsing dots, no made-up numbers. Every figure comes from the data; if the data can't support
  a statement, the page says so instead.
- WCAG 2.2 AA: text ≥ 4.5:1, non-text ≥ 3:1, every chart has a Table twin, everything works by keyboard, focus visible,
  `prefers-reduced-motion` honoured. Report any NEW colour pair (text/background) you introduce so Opus adds it to
  `scripts/contrast-check.py`.
- **Never fabricate data.** Only the database. Test fixtures are synthetic and stay inside tests.
- **Avoid stalls:** never run a command that stays silent for more than ~4 minutes. Run unit tests and e2e separately;
  e2e with `-k` and `-v`, one pytest at a time, each with a timeout.
- Only edit the files your section owns. If you need a change in someone else's file, put it in your report.
- Cache-bust: agent D bumps every `?v=20261219b` in index.html to `?v=20261220a`.

## File ownership
| Agent | Owns (edit/create) |
|---|---|
| A backend | `backend/app/insights_api.py`, `backend/app/crime_api.py`, new `backend/tests/test_insights_v20.py`, new `backend/tests/test_payment_flows.py` |
| B charts + CSV | `frontend/js/charts.js`, new `frontend/css/export.css`, new `backend/tests/test_e2e_v20_csv.py` |
| C patterns + flows UI | `frontend/js/pages/overview.js`, `frontend/js/pages/crime.js`, new `frontend/js/patterns.js`, new `frontend/css/patterns.css`, new `backend/tests/test_e2e_v20_patterns.py` |
| D shell, compare, glossary | `frontend/index.html`, `frontend/js/core.js`, `frontend/js/sidebar.js`, `frontend/js/explore.js`, `frontend/css/nav.css` (only if needed), new `frontend/js/pages/compare.js`, new `frontend/css/compare.css`, new `frontend/js/pages/glossary.js`, new `frontend/css/glossary.css`, `backend/tests/test_e2e.py`, new `backend/tests/test_e2e_v20_compare.py` |
| E privacy + sound | new `frontend/js/privacy.js`, new `frontend/css/privacy.css`, `frontend/js/sound.js`, `frontend/js/fx.js` (only if needed), `frontend/css/fx.css` (only if needed), `frontend/js/pages/actors.js`, `frontend/js/insights.js`, `frontend/js/pages/graph.js`, `frontend/js/pages/watchlist.js`, new `backend/tests/test_e2e_v20_privacy.py` |

Shared contracts every agent can rely on:
- `index.html` (agent D) loads, in this order after `js/sound.js`: `js/privacy.js`; after `js/insights.js`: `js/patterns.js`;
  after `js/pages/sources.js`: `js/pages/compare.js`, `js/pages/glossary.js`. CSS `<link>`s for `export.css`,
  `patterns.css`, `compare.css`, `glossary.css`, `privacy.css`, placed after the existing CSS links.
- `App.victimName(name)` (agent E, privacy.js) → the string to show for a **leak-site victim** name: the name itself, or
  `"Name hidden"` when hiding is on. `App.victimsHidden()` → boolean. Callers outside privacy.js write
  `(App.victimName || String)(x)` so a missing script never breaks a page.
- New e2e test files import the fixtures: `from test_e2e import base_url, browser, _open, _until, AXE_TAGS  # noqa: F401`
  (module-scoped fixtures, each file starts its own server).

---

## A. Backend (agent A)

All new insights endpoints use the claims snapshot exactly as the v19 ones do (`Q.DATA.get(s)`, so `?bulk=exclude`
applies; `memo()` caching keyed on every parameter; the `window` dependency for start/end validation).
Snapshot claim tuple: `(date, claim_id, actor, country, sector, title, org, srcmask, posts)`; `snap.days` = days on which
any crawler recorded a post (a day outside it is **no data**, not zero).

### A1. `GET /api/insights/calendar?start&end`
```
{ "start": "...", "end": "...",            # the days actually drawn (see clipping)
  "clipped": bool,                         # window longer than 371 days: only its last 371 days are drawn
  "days": [{"d": "2026-01-05", "claims": 12, "no_data": false}, ...],   # every day start..end, in order
  "weekday": [{"dow": 0, "label": "Monday", "days": 52, "claims": 640, "mean": 12.31}, ... 7 rows, Monday first],
  "weekend_share": 0.21,                   # claims on Sat+Sun / all claims, over days with data; null if no claims
  "weekend_expected": 0.2857,              # 2/7
  "holidays": [{"d": "2025-12-25", "name": "Christmas Day", "set": "us", "claims": 3, "expected": 11.2, "ratio": 0.27}, ...],
  "holiday_summary": {"us": {"days": 10, "claims": 40, "expected": 98.5, "ratio": 0.41},
                      "ru": {"days": 8, "claims": 61, "expected": 84.0, "ratio": 0.73}},
  "note": "..." }
```
- Weekday = ISO weekday of the claim's date (the UTC day a crawler first saw the post). Monday = 0.
- `days`/`mean` count only days that have data (in `snap.days`) and are not holidays of either set.
- Holidays: dates inside the drawn range that have data. `expected` = that weekday's `mean`; `ratio = claims / expected`
  (null when expected is 0). Two sets, computed by rule (no dataset needed):
  - `us` (US federal holidays, actual date not the observed day): New Year's Day 1 Jan; Martin Luther King Jr. Day
    3rd Monday of Jan; Washington's Birthday 3rd Monday of Feb; Memorial Day last Monday of May; Juneteenth 19 Jun
    (from 2021 only); Independence Day 4 Jul; Labor Day 1st Monday of Sep; Columbus Day 2nd Monday of Oct; Veterans
    Day 11 Nov; Thanksgiving Day 4th Thursday of Nov; Christmas Day 25 Dec.
  - `ru` (Russian New Year holidays, Labour Code art. 112): 1–8 January, each named "Russian New Year holidays"
    (7 Jan named "Orthodox Christmas"). 1 January belongs to both sets: list it once per set.
- Clipping: if the window is longer than 371 days, draw (and compute everything on) its last 371 days, `clipped: true`.
- `note`: "Days are the UTC day a crawler first saw each post, not the hour a group published it, so a crawler that runs
  less at weekends can shift claims to Monday. Days with no crawler data are left out of every average."
  + when clipped: " The window is longer than 53 weeks, so the calendar shows its last 53."
  + when any holiday set has < 5 days with data: " Few holidays fall in this window, so treat the holiday ratios as anecdotes."

### A2. `GET /api/insights/matrix?start&end&rows=12&cols=10`
`rows` 1–30, `cols` 1–30. Only claims with both a sector and a country count.
```
{ "total": 4210,          # claims in window
  "with_both": 1830,      # claims with sector and country known
  "rows": [{"id": "health", "name": "Healthcare", "total": 300}, ...],    # top `rows` sectors by with-both claims
  "cols": [{"a2": "US", "name": "United States", "total": 900}, ...],      # top `cols` countries by with-both claims
  "cells": [[n, ...], ...],           # rows × cols counts
  "other": {"row_other": [n per col], "col_other": [n per row]},   # claims in the top rows/cols but outside the shown others
  "note": "..." }
```
Sector labels via `SECTOR_LABELS`, country names via `Q.country_name`. `note`: "Only claims whose victim has both a known
sector and a known country ({with_both} of {total}). Sector labels come from ThreatCluster; RansomWatch never recorded
either, so older windows have few."

### A3. `GET /api/insights/compare?a=<actor_id>&b=<actor_id>&start&end` (two groups)
404 if either actor id is unknown (not in `snap.actors`); 422 if a == b.
```
{ "granularity": "week",          # queries.granularity(start, end)
  "buckets": ["2025-12-01", ...], # the same bucket keys /series uses (queries.bucket)
  "groups": [  # a then b
    {"id": "actor:qilin", "name": "Qilin", "claims": 410, "share": 0.097,      # share of all claims in window
     "first": "...", "last": "...",           # first/last claim in window (null if none)
     "first_ever": "...", "last_ever": "...", "status": "active",   # over the whole data; status = insights_api.status_of
     "series": [n per bucket],
     "sectors": [{"id","name","claims"} top 6], "countries": [{"a2","name","claims"} top 6],
     "with_sector": n, "with_country": n} ],
  "shared": {"total": 3, "rows": [{"org": "...", "country": "US", "sector": "health",
             "a_dates": ["..."], "b_dates": ["..."]}]},    # orgs (org_key) claimed by both groups, ever; latest first; max 25 rows
  "note": "Claims are statements by criminal groups, not confirmed breaches." }
```

### A4. `GET /api/insights/compare-windows?start&end&b_start&b_end` (two windows)
A = start..end, B = b_start..b_end (both required, each validated; 422 if b_start > b_end).
```
{ "a": {"start","end","days","claims","groups","countries_known","per_day"},
  "b": {...same...},
  "comparable": true|false, "why_not": "..."|null,        # queries.comparable(snap, (a), (b))
  "groups": [{"id","name","a","b","change"}],   # union of the top 15 of each window, sorted by a desc; change = (a-b)/b when
                                                # comparable and b >= 20, else null
  "sectors": [{"id","name","a","b","change"}],  # every sector with a or b > 0, sorted by a desc (same change rule)
  "countries": [{"a2","name","a","b","change"}],  # top 15 of each, union
  "new_groups": [{"id","name","a"}],    # claims in A, none in B, sorted by a desc, max 20
  "gone_groups": [{"id","name","b"}],   # claims in B, none in A, max 20
  "note": "Per day figures allow windows of different lengths. A percentage is given only when both windows came from the same crawlers with data on at least 90% of their days, and the earlier count is at least 20." }
```
Windows may overlap or differ in length; per_day = claims / days.

### A5. `GET /api/crime/payment-flows` (in crime_api.py, same router as /api/crime/crypto; whole history, no window)
Reuse the wallet de-duplication of `_payments` (one family/actor per address, actor-linked label wins). Count each
`wallet_txs` row once.
```
{ "loaded": true|false,
  "first": "2012-03-09", "last": "2024-09-17",        # earliest/latest payment date
  "total_usd": 1.0e9, "total_payments": 19261,
  "families": [{"key": "actor:conti", "label": "Conti", "actor_id": "actor:conti", "usd": ..., "payments": ...}, ...],
      # the top 8 labelled families/actors by USD, then {"key":"other","label":"Other labelled families", ...} (all remaining
      # labelled ones, with "count": how many families), then {"key":"unlabeled","label":"Unlabeled", ...}.
      # Label = the actor's name when the wallet is linked to an actor, else family_raw. family_raw null, "" or
      # "Unlabeled" (any case) counts as unlabeled.
  "years": [{"year": 2013, "usd": ..., "payments": ...}, ...],     # every year with payments, ascending
  "links": [{"family": "actor:conti", "year": 2021, "usd": ..., "payments": ...}, ...],   # only usd > 0
  "unlabeled_share": 0.67,           # unlabeled usd / total usd
  "recent": {"since": 2023, "payments": 38, "usd": ...},   # payments dated in or after the latest year minus one
  "caveats": ["Ransomwhere lists only payments into wallets that victims or researchers reported, so every figure is a floor.",
              "Dollar values use each day's closing price.",
              "The data ends {last}: Ransomwhere has received few new reports since 2022, so recent years look smaller than they were."] }
```
`loaded: false` and empty lists when there are no payments. Families with usd 0 are dropped.

### A6. Tests
- `test_insights_v20.py`: synthetic snapshots (copy `build`/`Ids` from test_insights.py) proving: weekday means skip
  no-data days and holidays; every US rule for two years (e.g. 2025 and 2026: MLK 2025-01-20, 2026-01-19; Memorial
  2025-05-26, 2026-05-25; Labor 2025-09-01, 2026-09-07; Columbus 2025-10-13, 2026-10-12; Thanksgiving 2025-11-27,
  2026-11-26; Washington 2025-02-17, 2026-02-16); Juneteenth absent in 2020; Jan 1 in both sets; clipping at 371 days;
  matrix top-N and with_both; compare 404/422, shared orgs, series aligned to buckets; compare-windows change only when
  comparable and b ≥ 20, new/gone groups; bulk exclusion changes the counts (mirror the v19 bulk test).
- `test_payment_flows.py`: an in-memory SQLite (see how test_crime_api.py builds one) with wallets + txs proving:
  de-duplication by address, actor label wins over family_raw, "Unlabeled"/null/"" pooled, top-8 + other with count,
  links sum to totals, empty DB → loaded false.

---

## B. Charts: CSV export + three primitives (agent B, charts.js)

### B1. CSV export on every panel that has a table
In `panel()`, when `table` is given, add a third control after the Chart | Table segment: a secondary small button
"CSV" (`class="btn secondary small csv-btn"`, `aria-label="Download {title} as CSV"`). It is a plain button, never a
segment of the view toggle. On click: `const t = table()`, build CSV, download, `App.announce("Downloaded {filename}.")`.
- Columns: `t.columns` labels as the header row. Cell value: if the column has `render`, use the rendered node's
  `textContent` (string → itself) — this is what makes hidden victim names stay hidden; else if `fmt`, use the RAW value
  `r[c.key]` (numbers stay numbers, unformatted: 1234.5 not "$1,235") — except dates stay ISO; else `r[c.key]`.
  null/undefined → empty.
- Escaping (RFC 4180): wrap in double quotes when the value contains `,` `"` CR or LF; double inner quotes.
  Formula-injection guard: a text cell starting with `=`, `+`, `-`, `@`, tab or CR gets a leading `'` (numbers are not
  touched).
- File: UTF-8 with BOM, CRLF line ends, via `Blob` + `URL.createObjectURL` + a temporary `<a download>` (revoke after).
  Name: `cybercrime-{page}-{slug(title)}-{start}-to-{end}.csv` (slug: lowercase, non-alphanumerics → `-`, trimmed,
  max 60 chars); pages with no window in use still use `App.state.start/end`.
- Also export a helper `Charts.downloadCSV(filename, columns, rows)` and `Charts.toCSV(columns, rows)` (pure, testable).
- `renderTable` gains an optional `csv: "<title>"` option: when given, a "CSV" button (same look) is placed above the
  table and exports exactly the rows passed in (used by the Overview claims list — agent C passes it).
- If `App.sound` exists, play `"tick"` on download.
- `css/export.css`: the button sits at the end of `.panel-head`, same height as the segment control, 8px gap; at
  ≤ 640px it may wrap under the title. Use existing button tokens; no new colours.

### B2. `Charts.calendar(el, data, {onPick})` — the posting calendar heatmap
`data` is the /api/insights/calendar response. SVG: 7 rows (Mon..Sun, labels "Mon" "Wed" "Fri" on the left), one column
per ISO week (Monday start), month labels above the first column of each month. Cell size fits the width (min 9px, max
16px, 2px gap); when it won't fit at 9px the SVG keeps its natural width inside `.scroll` (App.scrollable).
Fill: `--seq-1..6` quantized on claims (1..max); 0 claims with data → `var(--well)`; no data → the hatch pattern used by
`worldMap` (copy the pattern code). Holidays: a 1.5px `var(--ink)` outline on the cell. Tooltip per cell (tip.show):
"Monday 5 January 2026", "12 claims" (+ "No crawler data" / + holiday name). The SVG is `role="img"` with an aria-label
summarising: "{n} days, {claims} claims; busiest weekday {label} ({mean} a day); weekends {pct} of claims". No per-cell
tab stops (the Table twin lists the days). `onPick(d)` on click narrows the window to that day (optional).
Under the SVG: a colour key like `heat()`'s `.scale`, plus swatches for "No crawler data" (hatch) and "Holiday" (outline).

### B3. `Charts.matrix(el, data, {href, label})` — sector × country
HTML, not SVG: a `<table class="matrix">` inside `.tablewrap` (App.scrollable), first column the sector names (th
scope=row), header row the country names (th scope=col, may wrap to 2 lines), then each cell a link (`href(row, col)`)
showing the count, background from `--seq-1..6` by count (log-ish: use `d3.scaleQuantize` on `Math.log10(n+1)`), text
colour via `textOn()`. 0 → "–" on `var(--well)`, not a link. A row-total column and a column-total row in bold. Each link
`aria-label="{sector}, {country}: {n} claims ({share of sector}% of the sector's). Opens the claims."`. Tooltip on hover:
same text. Colour key under the table (`.scale`).

### B4. `Charts.flows(el, data, {href})` — family → year ribbons (a two-column Sankey, no library)
`data` = /api/crime/payment-flows. Left column: families in the API order (top 8, other, unlabeled); right column: years
ascending top to bottom. Node heights ∝ usd, 6px gaps, node bars 10px wide (`var(--k-wallet)` left, `var(--ink-2)`
right), ribbons as cubic Bézier bands from family to year, fill `var(--k-wallet)` at 0.28 opacity (0.6 on hover/focus),
"Unlabeled" ribbons in `var(--muted)` at 0.22. Labels: left of the left nodes "{label} {money}" (right-aligned), right of
the right nodes "{year} {money}"; hide a label when its node is < 9px tall (its value stays in the tooltip and table).
Families with an `actor_id` are links (`href(actor_id)`). Each ribbon is focusable only if there are ≤ 60 links
(tabindex 0, role="img", aria-label "{family} in {year}: {money} in {n} payments"); hover/focus shows the tooltip.
Money format: `$1.2M`, `$350K`, `$900`. Height: max(320, 22 × max(families, years)). Under 640px wide: labels shrink
to 11px and money moves into the tooltip only.

### B5. Tests
`test_e2e_v20_csv.py`: on Overview, open "Most active groups", click its CSV button; capture the download
(`page.expect_download()`), assert the filename pattern, BOM, header row = the table's column labels, a numeric column
holds plain numbers; unit-check `Charts.toCSV` through `page.evaluate` with values `=1+1`, `a,b`, `he said "x"`, `-3`
(number) → `'=1+1`, `"a,b"`, `"he said ""x"""`, `-3`; axe clean on Overview with the button present.

---

## C. Patterns on Overview + payment flows on Crime (agent C)

### C1. `js/patterns.js` → `App.patterns = { calendar(grid, data), matrix(grid, data) }`, `css/patterns.css`
Overview calls them (fail soft: a null response leaves the panel out), placed right after "Claims over time" and the v19
insights panels: calendar first, then the matrix after the "Sectors" panel (so the order is map, sectors, matrix,
claims).

**"When claims appear"** (Charts.panel, span 12, collapsible, open by default):
- note: `data.note`.
- a takeaway line (`p.take`, bold first sentence) built only from the numbers: "Weekends carried {pct} of claims, against
  {28.6%} if every day were alike." then "The busiest weekday was {label}, {mean} a day; the quietest was {label}, {mean}."
  then, per holiday set with days > 0: "On US federal holidays there were {ratio}× the usual claims for that weekday ({n}
  days)." / same for "the Russian New Year holidays". Round ratios to 2 significant figures; say "about the same as
  usual" when 0.9 ≤ ratio ≤ 1.1.
- `Charts.calendar(body, data, {onPick: (d) => App.setWindow(d, d)})`.
- a 7-bar weekday profile under it (Charts.hbars, rows Monday..Sunday, value = mean rounded to 1 decimal, kind "victim").
- Table twin: weekday rows (Weekday, Days with data, Claims, Mean per day) followed by holiday rows (Date, Holiday,
  Set, Claims, Usual for that weekday, Ratio). Because the Table/CSV take one table, use one combined column set:
  `Kind` ("Weekday"/"Holiday"), `Day`, `Days with data`, `Claims`, `Mean or usual`, `Ratio`.

**"Sectors by country"** (span 12, collapsible, open by default):
- note: `data.note`. Takeaway: "{top cell sector} in {top cell country} is the largest pairing: {n} claims." and "The
  top {cols} countries hold {pct} of claims with both known."
- `Charts.matrix(body, data, {href: (r, c) => App.href("overview", "", {sector: r.id, country: c.a2})})`.
- Table twin: long form (Sector, Country, Claims, Share of sector).
- If `with_both` is 0: the panel shows "No claim in this window has both a sector and a country." and no matrix.

### C2. Overview edits
- Fetch `/insights/calendar` and `/insights/matrix` (rows 12, cols 10) in the same `Promise.all` as surge/repeat, with `w`.
- Claims list: victim column renders `(App.victimName || String)(r.victim)`; pass `csv: "Claims"` to its renderTable call.
  When `App.victimsHidden && App.victimsHidden()`, the victim search box placeholder becomes "search victims (names are
  hidden, matches still apply)…".
- Keep everything else as it is.

### C3. Crime → Crypto & sanctions: "Where ransom payments went"
New panel right after "Ransom payments into known wallets, by year", span 12, using the tab's `box()` helper (sources
["ransomwhere"]), from `api("/crime/payment-flows")` (fail soft; not loaded → the tab's usual not-loaded note).
- take: "{money total} in {n} payments from {first year} to {last year}. {pct unlabeled} went to wallets with no family
  label. The largest labelled family is {label} ({money})."
- caveat: `data.caveats.join(" ")`.
- `Charts.flows(body, data, {href: (id) => App.href("actors", id)})`.
- table: Family, Year, Payments, USD (long form, sorted by USD desc).
- `crime.js` line ~730 (matches tab, "Leak-site claim" column): render `(App.victimName || String)(r.victim_title)`.

### C4. Tests (`test_e2e_v20_patterns.py`)
Overview: both panels render; calendar SVG has an aria-label with "weekday"; a matrix link's href carries both `sector=`
and `country=` and following it filters the claims list (status line names both). Crime crypto tab: the flows panel has
ribbons and its Table lists Family/Year rows; axe clean on both pages at 1440 and 375 wide; no sideways overflow at 375.

---

## D. Shell, Compare page, Glossary page (agent D)

### D1. index.html
- Sidebar: two new links after "Sources & pipeline": "Compare" (`#/compare`, icon `#i-compare`: two offset rounded
  rectangles) and "Glossary" (`#/glossary`, icon `#i-glossary`: an open book). Draw the two symbols in the existing
  sprite in the same stroke style as the others (1.6–1.8 stroke, round caps, 24 viewBox). Collapsed-rail tooltips must
  work for them (sidebar.js builds them from the links: check).
- Footer "Dashboard" column: add Compare and Glossary.
- Header: a third switch slot after the sound slot: `<span class="fx-toggle privacy-toggle" id="privacy-toggle"></span>`.
- Scripts and CSS links as listed in "Shared contracts". Bump `?v=` to `20261220a` everywhere.
- Data notes: add a bullet "Victim names can be hidden with the Victim names switch in the header; this changes what the
  screen and the CSV downloads show, not the data the server holds."

### D2. core.js
- `PAGE_TITLE`: compare "Compare", glossary "Glossary". Any page list used by search, ctx bar or time-bar folding must
  include them: Glossary has no time window (hide `section.window` and `#ctx-change` on it, the same way Sources does via
  `body[data-page]` — put that CSS in glossary.css); Compare keeps the window.
- Global search: victim results show `(App.victimName || String)(c.victim)`; when `App.victimsHidden()` is true, leave
  victim results out of the list entirely (a hidden name should not be findable by typing it).
- Global search: when the query matches a glossary term (case-insensitive, whole term or alias, ≥ 3 chars), add one
  option "Glossary: {term}" that opens `#/glossary?term={id}`. Read terms from `App.glossary.TERMS` (glossary.js) if
  present.

### D3. Compare page (`js/pages/compare.js`, `css/compare.css`)
`App.pages.compare.render(main, st)`. `App.head(main, "Compare", "Two groups side by side, or this window against another.")`.
A two-segment control (`.seg`, aria-pressed): "Two groups" | "Two windows", stored in the URL param `mode`
(`groups` default | `windows`) via `App.setParam` + re-render.

**Two groups** (params `a`, `b` = actor ids):
- Two pickers: `<label>Group A</label><select>` and Group B, options = `/api/actors` with the current window (name +
  claims in window), sorted by claims desc, only actors with claims > 0 in the window plus the currently chosen ones.
  Default: the top two. Changing one sets the param and re-renders. A "Swap" button.
- Then from `/api/insights/compare`: a two-column summary (one column per group, group name as h2 linking to its
  profile): Claims (and share of the window), First/last in window, Active span over all data with status, Known sector
  / country coverage.
- "Claims over time": paired bars per bucket (A in `var(--k-actor)`, B in `var(--ink-2)`), drawn with d3 like timeBars
  (copy its axis style), with a legend; Table twin lists bucket, A, B.
- "Top sectors" and "Top countries": two `Charts.hbars` side by side per heading (same max for both so bars compare).
- "Claimed by both": list orgs (names through `(App.victimName || String)`), dates by each group, or "No organisation
  was claimed by both groups." Note: "An organisation claimed by two groups may have been attacked twice, had its data
  resold, or been posted by an affiliate who changed brands."
- Validation: a == b → a message "Pick two different groups." with the pickers still there.

**Two windows** (A = the global window; B = params `b_start`, `b_end`, default = the previous period of the same
length, ending the day before A starts, clamped to the data's first day):
- B's two date inputs (labelled "Compare with: From / to") with the same validation as the main window; a button "Use the
  same period a year earlier".
- From `/api/insights/compare-windows`: summary row (A and B: claims, per day, groups, countries known) and a
  comparability line: when `comparable` false, "No percentage change is shown: {why_not}."
- Tables (each a Charts.panel with chart + table twin; chart = paired hbars A/B): "Groups", "Sectors", "Countries",
  columns Name, A, B, Change (fmt.change-like: "+12%", or "—" when null).
- "New in A" and "Gone since B" lists (group links).
- Sound/effects: none needed beyond what the shared controls already do.

### D4. Glossary page (`js/pages/glossary.js`, `css/glossary.css`)
`App.glossary = { TERMS }` and `App.pages.glossary.render`. Layout: `App.head(main, "Glossary", "What the words on this
dashboard mean.")`, a filter box ("Filter terms", type=search, filters as you type, announces "{n} terms"), then a `<dl>`
in alphabetical order, each term an `<dt id="term-{id}">` with the definition `<dd>`; "See" links between related
terms where listed. `?term=id` scrolls to and briefly outlines that term (2px `var(--ink)` outline, no animation if
reduced motion; outline only, no fade). The text below is final: use it verbatim (`id: term — definition`).

- claim: Claim — A post on a ransomware or data-extortion group's leak site naming an organisation the group says it attacked. A claim is the group's statement, not a confirmed breach. When several crawlers saw the same post, the dashboard counts it once. See: leak-site, floor.
- leak-site: Leak site — A website, usually on Tor, where a criminal group lists organisations it says it breached, to push them to pay or to publish their stolen data. The dashboard reads leak sites only through aggregators' metadata and never visits them or downloads leaked files.
- ransomware: Ransomware — Malicious software that encrypts a victim's files or systems and demands payment for the key. Most groups now also steal data before encrypting it. See: double-extortion.
- data-extortion: Data extortion — Demanding payment not to publish stolen data, with or without encrypting anything.
- double-extortion: Double extortion — Encrypting a victim's systems and also threatening to publish the data stolen from them.
- raas: Ransomware as a service (RaaS) — A business model in which a ransomware's developers lease it to affiliates, who carry out the attacks and share the ransom with them. See: affiliate.
- affiliate: Affiliate — A criminal who attacks victims with someone else's ransomware under a RaaS arrangement. Affiliates can move between brands, which is one reason an organisation can be claimed by two groups.
- group-actor: Group and actor — A group is the name a leak site uses. An actor is the dashboard's resolved identity for it, which joins a group's aliases and renamed brands into one profile.
- family: Family — Ransomware brands that share code or people, such as a brand and its renamed successor. The dashboard shows family links from MITRE ATT&CK and the MISP galaxy as possible successors, not proof.
- crawler: Crawler — A service that watches leak sites and records their posts: RansomWatch, ThreatCluster, RansomLook and Ransomware.live. A claim's date is the day a crawler first saw the post.
- no-data: No data — A period in which no crawler recorded anything. The charts mark it as missing rather than drawing it as zero.
- bulk-dump: Bulk dump — A day on which one group posted 40 or more claims. Some are campaigns posted at once, some are old breaches posted again. The Count bulk dumps switch on the Overview leaves them out of every count.
- floor: Floor — A lower bound. Leak sites list only organisations that did not pay, and payment records hold only wallets someone reported, so the real numbers are higher.
- comparable: Comparable period — Two windows whose change can be read as a trend: the same crawlers covered both, with data on at least 90% of the days of each. Otherwise the dashboard shows the counts without a percentage.
- surge: Surge — On this dashboard, at least 8 claims in the last 28 days and at least 3 standard deviations above the rate of the 84 days before (a Poisson approximation).
- lifeline-status: New, active, quiet, gone — A group's status on its lifeline: new if its first claim is within 90 days of the newest claim in the data, active if its last claim is within 30 days, quiet within 180 days, and gone after that.
- re-extortion: Claimed more than once — An organisation listed by two or more groups. It may mean a second attack, data resold or posted again, or an affiliate who moved to another brand.
- sector: Sector — The victim's industry, from ThreatCluster's labels mapped to the STIX industry-sector vocabulary.
- bluf: BLUF — Bottom line up front: the judgment first, then the evidence for it. The Overview's summary uses the US intelligence community's form: judgment, key points, then confidence.
- confidence: Confidence — How far the Overview's bottom line can be trusted, set by fixed rules: High when the earlier period is comparable, at least 30% of claims were seen by two crawlers and the country is known for at least 60%; Moderate when it is comparable but one of those tests fails; Low when it is not comparable.
- tlp: TLP — The Traffic Light Protocol (FIRST, version 2.0) says how far information may be shared: TLP:RED, TLP:AMBER, TLP:GREEN or TLP:CLEAR. TLP:CLEAR means it may be shared freely.
- cve: CVE — Common Vulnerabilities and Exposures: the public identifier for a known software flaw, such as CVE-2024-21762.
- kev: KEV — CISA's Known Exploited Vulnerabilities catalogue: flaws with reliable evidence of exploitation in the wild. It also flags the ones known to be used in ransomware campaigns.
- epss: EPSS — The Exploit Prediction Scoring System by FIRST: the estimated probability that a CVE will be exploited in the wild in the next 30 days. Its percentile ranks a CVE against every scored CVE.
- ioc: Indicator of compromise (IoC) — A technical trace of an attack, such as a file hash, an IP address, a domain or a URL.
- attack: MITRE ATT&CK — A public knowledge base of attackers' tactics and techniques. Technique IDs look like T1486, Data Encrypted for Impact.
- stix: STIX 2.1 — An OASIS standard JSON format for threat-intelligence objects such as actors, indicators and relationships. The dashboard serves its data in it.
- taxii: TAXII 2.1 — An OASIS standard HTTPS interface for serving STIX. The dashboard's is read-only, at /taxii2/.
- wallet: Wallet — A cryptocurrency address. Ransom wallets here come from Ransomwhere, the MISP galaxy and US Treasury OFAC listings.
- ransomwhere: Ransomwhere — An open, crowdsourced dataset of ransomware payments to Bitcoin addresses that victims and researchers reported. Its records here end in 2024.
- ofac: OFAC SDN list — The US Treasury's Specially Designated Nationals list. US persons may not deal with those on it, which can include paying them a ransom.
- ic3: FBI IC3 — The FBI's Internet Crime Complaint Center. Its annual reports count complaints and reported losses by type of crime.
- hhs-ocr: HHS OCR breach portal — US health-data breaches affecting 500 or more people, which HIPAA-covered entities must report to the HHS Office for Civil Rights.
- sec-8k: SEC Form 8-K Item 1.05 — Since December 2023, US public companies must disclose a material cybersecurity incident within four business days of deciding that it is material.
- state-ag: State attorney-general notices — Breach notices that organisations must file with a state attorney general when residents are affected. The dashboard holds Washington's and California's, both of which apply when more than 500 residents are affected.
- stopransomware: #StopRansomware advisory — A joint advisory from CISA, the FBI and partner agencies describing one ransomware variant's techniques and indicators.
- hibp: Have I Been Pwned — Troy Hunt's service that collects breached account data. Its counts are accounts (email addresses) in each breach.
- match: Match — An official breach record and a leak-site claim that name the same organisation. A match is a lead to check, not a confirmation.
- entity-resolution: Entity resolution — The step that decides that two names, posts or records refer to the same thing, such as one group's two aliases.
- calendar-holidays: Holidays on the calendar — US federal holidays on their actual dates, and the Russian New Year holidays of 1 to 8 January set by the Russian Labour Code. Many ransomware groups are Russian-speaking, which is why the second set is shown.

### D5. Other shell work
- `explore.js`: if it lists pages with thumbnails, add Compare and Glossary with simple thumbnails in the same grammar
  (two paired bar columns; a page of lines). If it picks three cards per page from a fixed list, make sure the new pages
  get cards and appear in others' rotations.
- `test_e2e.py`: add "compare" and "glossary" to `PAGES` and fix any assertion that enumerates the pages (around lines
  409 and 965); keep every existing test passing.
- `test_e2e_v20_compare.py`: two-groups mode renders both columns and paired bars; swapping works; a == b shows the
  message; two-windows mode with explicit b_start/b_end shows both summaries; glossary filter narrows the list and
  `?term=kev` targets #term-kev; global search "epss" offers the glossary option; axe clean on both pages (1440, 375).

---

## E. Privacy and sound (agent E)

### E1. Sound off by default (`sound.js`)
Default when nothing is saved becomes **off**. A saved "1"/"0" still wins. Update the header comment. Check nothing
else assumes default-on (tests: search `sound` in backend/tests and report any that need changing; you may edit
assertions about the sound default inside test_e2e.py ONLY if agent D has finished — otherwise list them).

### E2. `js/privacy.js` → victim names
- `localStorage "victim-names"`: "hide" or absent (shown). Default shown.
- Mount `App.switch({label: "Victim names", checked: !hidden, id: "privacy-switch", onchange})` into `#privacy-toggle`
  (same pattern as fx.js/sound.js mount, including their handling of the slot's margin so the three switches sit
  together on the right). On change: save, `App.announce("Victim names hidden." | "Victim names shown.")`,
  `App.rerender()`.
- `App.victimName(name)` → `hidden ? "Name hidden" : name`. `App.victimsHidden()`.
- Header fit: at 375px the header must not overflow sideways with three switches; if needed, at ≤ 640px the switches'
  visible labels shrink to icons-only with the label kept as the accessible name (privacy.css / fx.css). Check 320px too.
- Apply in the files you own: actors.js (profile claims table, line ~259), insights.js (repeat-victims `r.org`), graph.js
  (nodes of kind "victim": node label, tooltip, side panel h2, search-result labels, aria-labels), watchlist.js ("Victim
  as posted" column). Official breach records (HHS, state AG, SEC, HIBP, bubbles) are organisations' own public filings
  and stay named.
- Tests `test_e2e_v20_privacy.py`: switch off → Overview claims victim cells all read "Name hidden", a profile's claims
  too, global search for a victim name offers no victim option, the CSV of the claims list has no names; switch on
  restores; the setting survives reload; Sound switch reads unchecked on a fresh context; axe clean with three switches
  at 1440, 375, and no overflow at 320.

---

## Done criteria (each agent)
`node --check` on every JS file you touched; your new tests pass; the existing suites you could affect pass
(`tests/test_insights.py`, `tests/test_crime_api.py` for A; your e2e files plus `-k "every_page or axe"` from
test_e2e.py once D's PAGES change is in). Report: files changed, deviations with reasons, new colour pairs, anything you
need from another agent.
