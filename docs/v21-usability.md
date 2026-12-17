# v21: usability evaluation of v20 and the fixes it led to

Evaluated by Opus 5.5 (plan, three evaluators, aggregation); fixes built by Sonnet 5.5 agents from section 4; Opus re-tests.

## 1. Method
- **Build under test:** the v20 ZIP, extracted to `../cybercrime-visualization-v20/` and served from its own folder and
  database (read-only, `NEWS_BOOTSTRAP=0`), 1440×900 and 375×812, window 28 Nov 2025 to 27 Nov 2026.
- **Heuristic evaluation:** Nielsen's 10 usability heuristics (H1 visibility of system status, H2 match with the real
  world, H3 user control and freedom, H4 consistency and standards, H5 error prevention, H6 recognition rather than recall,
  H7 flexibility and efficiency, H8 aesthetic and minimalist design, H9 recover from errors, H10 help and documentation),
  plus WCAG 2.2 AA, Fitts's and Hick's laws, Gestalt grouping, cognitive load and data-visualisation practice.
  Three independent evaluators (two Opus evaluator agents, each on half the pages, plus Opus on cross-cutting issues),
  findings merged and rated on Nielsen's severity scale (4 catastrophe, 3 major, 2 minor, 1 cosmetic).
- **Cognitive walkthroughs:** 14 first-time-visitor tasks (listed with results in section 3).
- **Scripted measurements (no human participants):** a Playwright script ran 10 timed tasks along the most visible route
  and measured every page: time to ready, page length in screens, tab stops before the main content, targets under
  24×24 px, text under 12 px, heading skips, unnamed controls, console errors.
  Limits: automated task runs measure steps and system time, not human comprehension or satisfaction; a study with real
  participants (5 per user group, think-aloud) is the next step for that.

## 2. Measurements (v20)
| Page (1440) | Ready | Screens long (desktop / phone) | Tab stops before main | Targets < 24 px |
|---|---|---|---|---|
| Overview | 1.38 s | 11.4 / 18.8 | 49 | 82 (chart columns) |
| News | 0.25 s | 6.1 / 12.7 | 34 | 76 |
| Timeline | 0.24 s | 3.9 / 7.5 | 35 | 80 (event marks 7×12 px) |
| Actors | 0.20 s | 23.7 / 31.2 | 35 | 8 (1,157 controls) |
| Crime › Breaches | 0.22 s | 12 / 29 | 43 | 41 / 109 phone |
| Sources | 0.82 s | 14 / 22 | 32 | 11 |
| Compare (windows) | 0.05 s | 7.4 / 13.2 | 44 | 59 |
| Glossary | 0.01 s | 7.1 / 12.5 | 32 | 0 |
All pages: one h1, no heading skips, a skip link, no unnamed controls, no console errors; chart axis text is 11 px.

Tasks (scripted, most visible route): most active group in 90 days → profile, 2 steps; CSV of a table, 1; organisations
claimed twice, 0 (on Overview); EPSS meaning via search, 2; hide victim names, 1; claims for top sector × country, 1;
payments to Conti, 2; custom window, 4; **CVE by search + Enter: failed** (Enter does nothing until an option is
highlighted). Compare a group: 2 (selects).

## 3. Findings, merged and rated
Severity 3 (major)
| # | Finding | Heuristics |
|---|---|---|
| 1 | Header search: Enter does nothing without a highlighted option; exact entity matches rank below news ("qilin": the actor is 7th); "lockbit3" misses LockBit 3.0; victim names typed in full return no claim results | H7, H6, H2 |
| 2 | Overview claims filters use replaceState: Back leaves the site instead of undoing the filter | H3, H4 |
| 3 | Graph path inputs and Timeline group input: suggestions not keyboard-operable (WCAG 2.1.1), exact typed names rejected, labels only placeholders, suggestion rows overlap and stay open | H5, H4, WCAG |
| 4 | EPSS shown as "not scored" when the dataset is simply not loaded; the panel title still promises probabilities | H1, H2, H9 |
| 5 | Compare › Two groups cannot say who grew; legends say only "A"/"B"; group pickers are 210-option selects without search and omit groups with no claims in the window | H6, H7, Hick |
| 6 | Conti profile: no ransom total; the wallets panel is ~8,400 px tall beside a 352 px panel | H8, H6, Gestalt |

Severity 2 (minor)
| # | Finding | Heuristics |
|---|---|---|
| 7 | Context bar: page shows through it, the progress fill runs behind its text, the section name lags, a stray space "2026 , 365 days" | H1, H8 |
| 8 | Every chart column is its own tab stop (Overview 53 + more; 100+ Tabs to reach the claims table) | H7, WCAG 2.4.3 |
| 9 | Phone: the first screen is the news strip and the time window; the h1 starts near y=770; header switches lose their labels; search placeholder cut | H8, H6, Fitts |
| 10 | Presets count back from the newest data (27 Nov), not today; staleness only in small sidebar text; "Data charge" meaning only in aria-label | H1, H2 |
| 11 | Developer commands shown to visitors ("run update.bat", "python -m app.crimedata fetch …") | H2, H8 |
| 12 | "About the data" + "Machine access" (21 bullets, ~900 px) repeat under every page | H8 |
| 13 | Unknown routes and tabs silently show Overview/Coverage; "Nothing here." offers no link back | H9 |
| 14 | Actors: h1 "210 groups" but table "518 of 518"; all 518 rows render (21,000 px); unexplained dot and "Check" column; facet group labels lower case; "Neither" ambiguous; focus stays on the Filter button | H4, H8, H2 |
| 15 | Profile has no status (active/quiet/gone) though Lifelines has it; "Victim sectors" lacks its coverage caption | H6, H4 |
| 16 | Country filter on Overview looks page-wide but only filters the Claims table; facet labels lower case ("country: Germany") | H1, H4 |
| 17 | No Watch action where organisations appear | H7 |
| 18 | Health breaches by year: no totals; unlabelled years; legend totals are all-years without saying so | H6 |
| 19 | Headline figures mix window and calendar-year figures without saying so | H2 |
| 20 | Narrow panels (span ≤ 5): Chart/Table/CSV squeeze titles to 4–5 lines; bar labels truncated ("Transportation & lo…") | H8 |
| 21 | Coverage matrix doesn't reflow on phone; right-edge fade hides last column on a 3 px overflow | WCAG 1.4.10, H8 |
| 22 | Sources: the source tables start ~4,200 px down, below the illustration | H7, information scent |
| 23 | Numbers render "31 , 675" (tabular-nums in Schibsted Grotesk spaces punctuation) | H8 |
| 24 | Jargon (BLUF, TLP, KEV, EPSS, IoC, STIX) used without inline help; glossary exists but nothing links to it | H10 |
| 25 | "CISA ransomware flag: Unknown" reads as missing data | H2 |
| 26 | Graph path result unexplained (why connected, how common the shared node is), path not in the URL, raw STIX ids | H1, H10 |
| 27 | News story "52 outlets · 1 document" contradicts itself | H2 |
| 28 | Overview grid leaves ~450 px empty beside the tall "Most active groups" | Gestalt, H8 |
| 29 | Bubble chart month ticks are single letters (J = Jan/Jun/Jul) | H2 |

Severity 1 (cosmetic): CSV writes "—" for empty cells; 11 px axis text; Sankey leaves 2023 and small families unlabelled,
"Unlabeled"/"labelled" spelling; "Extraction" button wording and raw ids in its dialog; filter pill text clips
("Filters:1"); empty charts draw a bare 0–1 axis instead of the recovery callout; time-bar coachmark repeats.

Kept on purpose (user decisions, not changed): the hero's frosted preset dock (user-designed; it duplicates four presets
of the time-window card), the "What's new" close confirmation (user asked for it), the hover arrow on navigation buttons
when Effects are on (one of the v17 button effects the user chose).

Works well (protect): header search ARIA and keys, Ctrl+B and the icon rail, bell focus return, Chart/Table/CSV on every
panel with aria-pressed and CSV filenames with the window, BLUF confidence and caveats, Conti's out-of-window recovery
callout, Lifelines status chips, Compare state in the URL, alias search ("agenda" finds Qilin), glossary filter count,
contrast everywhere, no sideways scroll at 375.

## 4. Fix plan (v21 build spec)

### 0. Ground rules (every agent)
Same as `docs/v20-spec.md` section 0 (branch `v20`, no commits/pushes, ports, CSP, house style, WCAG, never fabricate,
avoid stalls, edit only your files). Ports: 1 → 8071, 2 → 8072, 3 → 8073, 4 → 8074, 5 → 8075. CSS files live at
`frontend/` root. Cache-bust: agent 2 bumps every `?v=20261220b` in index.html to `?v=20261221a`.
Do NOT use `font-variant-numeric: tabular-nums` anywhere (finding 23); remove it from the files you own.
Tests: keep every existing test passing (update assertions your change makes outdated, in your own new test file or in
the file the table gives you); add a new e2e file `backend/tests/test_e2e_v21_<agent>.py` for your fixes
(import fixtures from test_e2e as the v20 files do).

| Agent | Owns |
|---|---|
| 1 search, routing, history, filters | `frontend/js/core.js`, `frontend/js/facets.js`, `backend/app/api.py` (only `/api/search` and what it calls), `backend/app/searchnorm.py`, new `backend/tests/test_search_v21.py`, new `backend/tests/test_e2e_v21_search.py` |
| 2 shell | `frontend/index.html`, `frontend/js/contextbar.js`, `frontend/js/hero.js`, `frontend/hero.css`, `frontend/js/promo.js`, `frontend/js/charge.js`, `frontend/js/timebar.js`, `frontend/js/fx.js`, `frontend/js/sound.js`, `frontend/js/privacy.js`, `frontend/nav.css`, `frontend/fx.css`, `frontend/privacy.css`, new `frontend/shell.css`, new `backend/tests/test_e2e_v21_shell.py` |
| 3 charts and tables | `frontend/js/charts.js`, `frontend/export.css`, `frontend/app.css`, `frontend/js/bubbles.js`, `frontend/js/lifelines.js`, `frontend/lifelines.css`, `frontend/insights.css`, `frontend/reactor.css`, new `backend/tests/test_e2e_v21_charts.py` |
| 4 Overview, Actors, Compare, Watchlist, Glossary | `frontend/js/pages/overview.js`, `frontend/js/insights.js`, `frontend/js/patterns.js`, `frontend/js/pages/actors.js`, `frontend/js/pages/compare.js`, `frontend/compare.css`, `frontend/js/pages/watchlist.js`, `frontend/js/pages/glossary.js`, `frontend/glossary.css`, `backend/app/insights_api.py`, new `backend/tests/test_e2e_v21_pages.py` |
| 5 Crime, Graph, Timeline, News, Sources | `frontend/js/pages/crime.js`, `frontend/js/pages/graph.js`, `frontend/js/pages/timeline.js`, `frontend/js/pages/news.js`, `frontend/js/pages/sources.js`, `backend/app/crime_api.py`, new `frontend/js/combobox.js`, new `frontend/combobox.css`, new `backend/tests/test_e2e_v21_crime.py` |

Shared contracts:
- `index.html` (agent 2) loads `js/combobox.js` right after `js/facets.js`, and `combobox.css` + `shell.css` after the
  existing CSS links.
- `App.term(id, text)` (agent 4, glossary.js; glossary.js must therefore load before the page scripts that call it —
  agent 2 moves its script tag to right after `js/privacy.js`): returns `<a class="term" href="#/glossary?term={id}">text</a>`
  (built with App.h; the visible text is `text`, title "What this means"). Callers write `(App.term ? App.term(id, t) : t)`.
- `App.setParam(k, v, {push: true})` (agent 1): pushState instead of replaceState, so Back undoes it.
- `App.Combobox.mount({input, fetch, onPick, label})` (agent 5, combobox.js): the WAI-ARIA combobox pattern
  (role=combobox, listbox, aria-activedescendant, ArrowUp/Down, Enter picks the highlighted option or the exact
  case-insensitive match or the first option, Escape closes then clears, closes on blur and on pick), one line per option
  with ellipsis, opaque surface. `fetch(q)` returns `[{id, label, kind}]`.

### Agent 1 — search, routing, history, filters (findings 1, 2, 13, 14 facets part, 16 labels)
1. Header search: Enter with no highlighted option opens the first option (if any); with an exact match it opens that.
2. Ranking in `/api/search` and the client grouping: exact name/alias matches of actors, CVEs and wallets first, then
   prefix matches, then leak-site claims (victims) matching the query, then news. Normalise for matching: lower case, strip
   spaces, dots, hyphens and underscores (so "lockbit3" = "LockBit 3.0", "lock bit" = "LockBit"). Victim names typed in full
   must return their claims (check why "Wolters Kluwer" returns none today; fix the query, not the data). Keep the privacy
   rule: no victim results when names are hidden.
3. Routing: an unknown page (`#/foo`) and an unknown Crime tab render the "Nothing here." state (no silent fallback) with
   links: the page list ("Overview", "Actors", "Crime statistics", "Sources & pipeline") and a "Go back" button
   (history.back(), or Overview when there is no history). The existing missing-item state gets the same links plus a
   link to its parent list (e.g. "All actors").
4. `App.setParam(k, v, {push})`; facets.js `onChange` commits use push (typing in search boxes stays replace).
5. facets.js: sentence-case group labels in the popover and in any status text it produces ("Country: Germany");
   focus the first checkbox when the popover opens (Escape returns focus, as now); the pill reads "Filters (n)" and never
   wraps or clips (`white-space: nowrap`); square checkbox styling for multi-select groups (leave radio groups round).
Tests: search ranking/normalisation unit tests; e2e: Enter opens first result, "lockbit3" finds LockBit 3.0, Back undoes a
claims filter, `#/foo` shows Nothing here with links, facet focus.

### Agent 2 — shell (findings 7, 9, 10, 11, 12, cosmetic coachmark)
1. Context bar: opaque background (surface at ≥ 0.96 alpha, keep the blur), text never over the fill: the pour/progress
   becomes a band along the bar's bottom edge (max 4 px tall, the wave crest kept when Effects are on) — the v17 pour
   effect stays, only its height changes. Active section by IntersectionObserver with `rootMargin` at the bar's bottom
   edge; past the last panel the section name clears. Fix "2026 , 365" (tabular-nums / stray space).
   Add an "On this page" button to the bar (pages with ≥ 4 panels): a menu of the page's panel titles; picking one scrolls
   to it and focuses its heading. Keyboard: Enter/Space opens, arrows move, Escape closes.
2. "What's new" strip: render only on Overview and News (the bell keeps every item on every page).
3. Phone (≤ 640 px): the time-window card collapses to one line "28 Nov 2025 to 27 Nov 2026, 365 days" + a "Change"
   button that expands it (state remembered for the session); the three header switches move into a "Display" button that
   opens a small labelled panel with the same switches (same ids so their modules still mount); search placeholder
   becomes "Search" at that width.
4. Freshness: under the preset row add one short line "Presets count back from the newest data, {date}." Make the sidebar
   "Data charge" reachable and explained: a button with the pill tooltip/popover text (the current aria-label text),
   visible on hover and focus.
5. Data notes: wrap "About the data" and "Machine access" in one `<details class="data-notes-box">` closed by default,
   summary "About the data and how to use it", with the three most important bullets ABOVE it, always visible: "A
   leak-site listing is a claim made by a criminal group, not a confirmed breach.", "Leak sites list organisations that did
   not pay, so every count is a floor and the real number is higher.", "Matches between official breach records and
   leak-site claims ... are leads to check and not confirmations." Keep every bullet's text unchanged.
6. Overview hero: the caption line ("leak-site claims between …") must be visible on the first screen at 1440×900 and
   375×812 (place it directly under the number, above the ribbon, if needed). The time-bar coachmark shows once per
   browser (localStorage) — check where it is created (core.js belongs to agent 1: if it lives there, report it).
Tests: bar opaque + label correct when scrolled to a panel, "On this page" jumps and focuses, strip absent on Actors,
phone collapsed window + Display menu with three labelled switches, details closed by default with 3 bullets visible,
hero caption in first viewport at both sizes.

### Agent 3 — charts and tables (findings 8, 20, 21 fade part, 23, 29, cosmetic CSV/axis/Sankey/empty)
1. Roving tabindex for `timeBars` and `stackBars` hit columns (and any other per-mark tab stops in charts.js): the chart is
   one tab stop (the latest column, or the first), Left/Right move, Home/End jump, Enter/Space keep their current action;
   the focused column shows the tooltip as now.
2. Panel head: when a panel is narrower than ~520 px (container query on `.panel`, or a class set from JS), the
   Chart/Table/CSV group drops below the title (title full width, chevron stays with it).
3. `hbars` label column: labels wrap to at most two lines instead of truncating; never cut below 160 px label width.
4. `App.scrollable`/tablewrap edge fade: only add the "more" state when overflow > 8 px (find where it is set; if in
   core.js, report to Opus).
5. CSV: cells whose rendered text is exactly "—" or "–" export as empty.
6. Axis and tick text 12 px (from 11) in charts.js and the chart CSS.
7. bubbles.js month ticks: three-letter months on wide screens, quarters (Q1–Q4) under 600 px; full labels never cut
   mid-word (ellipsis only after a whole word, with the full name in the tooltip/table).
8. `Charts.flows`: label every node ≥ 1% of the total (min node height for labelled nodes 12 px; grow the chart if
   needed); keep smaller ones unlabelled.
9. Empty `timeBars` ("No data in this window.") keeps the existing text and draws no empty axis (check the 0–1 axis case).
10. Remove `tabular-nums` from app.css, insights.css, lifelines.css, reactor.css and charts.js.
Tests: Tab enters a chart once and arrows move; CSV dash → empty; flows labels; no tabular-nums in owned files.

### Agent 4 — Overview, Actors, Compare, Watchlist, Glossary (findings 5, 6, 14, 15, 16 scope, 17, 24, 28, cosmetic)
1. `App.term(id, text)` in glossary.js (contract above). Use it at first mention: Overview BLUF heading ("Bottom line up
   front" links term bluf), the TLP chip (term tlp), Actors profile "Exploit probability (EPSS)" column header text and
   "KEV" where they appear in actors.js, "IoC" in actors.js. Glossary: add a short line at the top "Terms used on this
   dashboard. Linked words on other pages open their entry here."
2. Overview claims panel: the status line says "Filters apply to the claims table only." when any filter is on; a
   "Watch" text button in each claims row (`aria-label="Watch {victim}"`, hidden when victim names are hidden) opens
   `#/watchlist?term={victim}`; watchlist.js prefills its form from `?term=` and focuses the submit button (does not
   submit). Fix the grid gap: "Who led each period" becomes span 12 below the "Most active groups"/map rows, or the grid
   uses `align-items: start` + dense flow — whichever leaves no empty block > 120 px at 1440.
3. Actors list: default the table to actors with claims in the window, status "Showing 210 of 518 actors. Show all";
   render 50 rows and a "Show 50 more" button (plus "Show all"); one tab stop per row (the row link; drop the row's own
   tabindex if the link is in it); rename "Check" → "Needs review"; give the kind dot a legend line ("Dot colour: group /
   operation / malware" using the existing kind chips) or drop it; explain the count under the h1: "518 actors after
   entity resolution (the Sources page counts 530 before the last merge)" — check the real reason for 518 vs 530 in the
   API and state it accurately, or reconcile.
4. Actor profile: a status chip beside the h1 using the lifelines status rules (`insights_api.status_of`; add
   `status`, `first_ever`, `last_ever` to the actor response only if not available — the `/api/actors/{id}` endpoint is in
   api.py, owned by agent 1: if you need a field, compute it client-side from `/api/insights/lifelines` or report it);
   fact "Last claim {date}". "Victim sectors" caption "Where the sector is known ({n} of {m} claims)". Ransom: lead line
   "{money} in {n} payments to {w} wallets, {first year}–{last year} (a floor: reported wallets only)" from the profile's
   wallet/payment data; wallets panel span 12 below the chart, 10 rows + "Show all {n}", addresses middle-truncated
   (`bc1qnj…587c`) with the full address in `title`, the link and the CSV. "Extraction" button → "What was found"; its
   dialog shows "Actor: Qilin" instead of raw ids, with padding. Empty "Claims over time" in the window → the existing
   recovery callout instead of an empty axis.
5. Compare › Two groups: each group card gets "Previous {n} days: {b} → {a} ({change})" from
   `/api/insights/compare-windows`-style logic — add `prior` per group to `/api/insights/compare` in insights_api.py
   (claims in the equal-length window before, plus `comparable`, change only when comparable and prior ≥ 20). Pickers: an
   `<input list>` + `<datalist>` (or `App.Combobox` once agent 5's combobox.js exists) listing every actor, zero-claim
   ones marked "(no claims in this window)". Compare › Two windows: legends and table headers name the periods
   ("28 Nov 2025 to 27 Nov 2026", "the year before"), and the paired bars print the change next to each row when it exists.
Tests: term links, Watch prefill, actors default + paging, profile status chip + ransom lead, compare prior row,
datalist pickers, windows legend text.

### Agent 5 — Crime, Graph, Timeline, News, Sources (findings 3, 4, 11 crime part, 18, 19, 21 matrix, 22, 25, 26, 27)
1. `App.Combobox` (contract above) in combobox.js + combobox.css; use it for Graph "Centre on", "Path from", "To" and
   Timeline's group input, with visible labels ("Centre on", "Path from", "To", "Group"); errors under the field with
   `aria-invalid` + `aria-describedby`.
2. Graph path result: a result card: each step as "{A} — {relationship} — {B}", and for a shared tool/technique the
   number of actors linked to it ("Mimikatz is used by 64 groups, so this link is weak" — only figures from the graph
   API); highlight the path (full opacity) and dim other nodes to 0.25; `?from=&to=` in the URL (push) so the path can
   be shared and restored; hide STIX ids behind a "Technical ids" `<details>`.
3. EPSS not loaded: in crime.js (Exploited tab) and wherever "not scored" is decided, distinguish not loaded (dataset
   missing: drop the column and the "how likely" wording, one line "Exploit probabilities (EPSS) are not in this build;
   see Sources & pipeline.") from not scored (dataset loaded, CVE absent). KEV column: header "Known ransomware use",
   values "Yes" / "Not known" (CISA's "Known"/"Unknown"). First mention "Known Exploited Vulnerabilities (KEV)" and
   EPSS via `(App.term ? App.term(...) : text)`.
4. Developer commands out of the UI: `crime_api.py` `fetch_hint`/`opt_in` texts and crime.js notes say "Not included in
   this build" / "Not loaded yet" + "Why?" link to `#/sources`; Timeline payments "No payment data for this window." +
   link. Put the commands in a "For maintainers" `<details>` on the Sources page.
5. Breaches › health by year: table gets "Total" (and "People affected" if in the response) columns; every year
   labelled (or every other, always the latest two); legend counts say "(all years)". Coverage stats and Overview-style
   headline facts on the Crime page: two subheads "In your window" and "Latest annual figures" (calendar-year sources).
6. Coverage matrix "What covers what": under 900 px, one card per crime type listing "source: count" pairs; on desktop a
   visible "Scroll sideways for {n} more sources" caption when it overflows.
7. Sources: an in-page index right under the h1 linking to Source health, Crawler completeness, Entity resolution,
   Sources list (anchors on their headings) and "Pipeline illustration".
8. News story: "52 outlets, via 1 ThreatCluster digest" wording (whatever the real counts mean: read news.js/news_api
   to word it accurately).
9. Sankey family label "Unlabelled" (crime_api.py) for consistent spelling.
Tests: combobox keyboard pick on Graph and Timeline + exact typed name accepted, path in URL restores, EPSS not-loaded
wording, KEV header, no "python -m"/".bat" text in rendered Crime/Timeline pages, Sources index links, matrix cards at 375.

## 5. Re-test plan (Opus)
Re-run the section 2 script on the v21 build and compare; re-run both evaluators' failed walkthrough steps; full unit +
e2e suites; ESLint; contrast check; axe at 1440 and 375. The v21 ZIP's bundled database gets the EPSS, CISA advisory and
California tables pre-loaded from `data/raw` (the same validated loaders the first start uses), so a read-only copy shows
them too.

## 6. Re-test results (v21, same script, same window)
| Measure | v20 | v21 |
|---|---|---|
| Scripted tasks completed on the most visible route | 8 of 10 (search + Enter failed) | 10 of 10 |
| Actors page length, desktop / phone (screens) | 23.7 / 31.2 | 5.6 / 9.3 |
| Actors page controls | 1,157 | 171 |
| Timeline targets under 24 px | 80 | 3 |
| Tab stops before the content, phone (most pages) | 32-43 | 15-16 |
| Overview length, desktop / phone (screens) | 11.4 / 18.8 | 10.5 / 16.2 |
| Every other page, phone length | | 10-40% shorter |
Crime › Breaches measured longer only because the v21 test database has the California tables the v20 run lacked; the
California list now shows 25 rows with "Show all". Tests: 290 unit + 161 browser tests pass (axe at 1440 and 375,
no console errors); ESLint 0 errors; contrast check passes. The v21 ZIP's database has the EPSS, CISA advisory and
California tables pre-loaded from data/raw (DeFiLlama still excluded).
