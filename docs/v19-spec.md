# v19: three analyst views the data already supports

Opus design spec. Sonnet agents build; Opus reviews. Branch `v18-exploded`, working tree only. **No commits, merges or pushes** (the user runs a ZIP locally first).

## 0. Brainstorm and evaluation

Scored on: does the database already hold the data (no new sources), does it answer a question an analyst, journalist or policy reader actually asks, is it new (not a re-draw of an existing panel), and effort.

| # | Idea | Question it answers | Data | New? | Effort | Verdict |
|---|---|---|---|---|---|---|
| 1 | **Surge detector** | Which groups, sectors and countries are rising right now, beyond their normal level? | claims by actor/sector/country per week | Yes: today the dashboard shows totals and a % change, not significance against a baseline | M | **Build** |
| 2 | **Group lifelines** | Who is new, who went quiet, who disappeared, which groups share a family (possible successors)? | claims per actor per month, `actors.family` | Yes: the heatmap shows the top 12 in a window, not lifecycles over the whole history | M | **Build** |
| 3 | **Claimed more than once** | Which organisations were claimed by two or more groups, and how far apart? (re-extortion, data resale, affiliates switching brands) | `victims.org_key` with distinct `actor_id` | Yes: only counted in the pipeline stats, never shown | S-M | **Build** |
| 4 | Posting calendar (day-of-week × week heatmap) | Do groups post on weekends or holidays? | claims per day | Yes | S | Next round |
| 5 | Sector × country matrix | Who gets hit where? | victims.sector × country | Partly (two separate charts exist) | S | Next round |
| 6 | Ransom payment flows (Sankey family → year → amount) | Where does the money go? | wallets, wallet_txs | Partly (Crypto tab) | M | Later, needs a check of payment coverage |
| 7 | Compare mode (two windows or two groups side by side) | How did X change? | all | Yes | L | Later |
| 8 | CSV export on every chart's table | Can I take the numbers away? | all | Utility | S | Later (small, but touches every panel) |
| 9 | Glossary (claim, leak site, KEV, STIX, TLP) | What do these words mean? | static | Yes | S | Later |
| 10 | Disclosure lag (claim vs official filing) | How long until a breach is on record? | crime_org_matches | Exists on the Crime tab | - | No |

Picked: **1, 2, 3**. All three come from tables already loaded, each answers a distinct question, and together they turn the dashboard from "what happened" into "what is changing, who is who, and what keeps happening".

## 1. Ground rules

As before: vanilla JS, CSP, line endings, ASCII in JS, `node --check`, **agents do not edit `backend/tests/test_e2e.py`** (Opus does), ports K **8101**, L **8102**, M **8103**, never 8000/8010, stop servers by port, Playwright for checks (screenshots in the scratchpad, Read them). Charts follow the existing chart system (`Charts.panel`, the `Table` toggle with an accessible table for every chart, the kind colours, `--rose`/ink palette, no invented numbers). Respect `?bulk=exclude` and the window (`start`, `end`) exactly as the existing claim endpoints do (read `backend/app/api.py` `dates`, the bulk middleware around line 173, and `backend/app/queries.py`). Every claim is a claim by a criminal group, not a confirmed breach: say so where a list names organisations.

| Agent | Owns |
|---|---|
| **K (backend)** | new `backend/app/insights_api.py` (`make_router(db, cached)`), the one `include_router` line in `backend/app/api.py`, new `backend/tests/test_insights.py` |
| **L (Overview panels)** | `frontend/js/pages/overview.js`, new `frontend/js/insights.js`, new `frontend/insights.css`, `frontend/index.html` (tags: `insights.css` after `exploded.css`, `js/insights.js` before `js/pages/overview.js`, bump `?v=` to `20261219a`) |
| **M (Actors lifelines)** | `frontend/js/pages/actors.js`, new `frontend/js/lifelines.js` (L adds its tag before `js/pages/actors.js`) |

## 2. API contracts (agent K; L and M code against these)

All under `/api/insights/`, cached like the other endpoints (`cached(...)` keyed by data version, window and bulk), JSON:

**`GET /api/insights/surge?start&end`**
Recent = the last 28 days of the window (ending at `end`); baseline = the 84 days before that. Per dimension (`actor`, `sector`, `country`):
```
{ "recent": {"start","end"}, "baseline": {"start","end"},
  "rows": { "actor": [ {"key","label","recent":int,"baseline":int,"expected":float,"z":float,"ratio":float|null,"weekly":[int x16]} ], "sector": [...], "country": [...] },
  "note": "..." }
```
`expected = baseline / 3` (84 days → 28), `z = (recent - expected) / sqrt(max(expected, 1))` (Poisson approximation), `ratio = recent / expected` (null if expected is 0). Keep rows with `recent >= 8` and `z >= 3`, sorted by z, top 6 per dimension. `weekly` = the 16 ISO weeks ending at `end` (oldest first) for a sparkline. Sector and country only where known. If the window is shorter than 112 days, still compute against the 112 days ending at `end` (say so in `note`).

**`GET /api/insights/lifelines?limit=40`** (whole history, not windowed; bulk-aware)
```
{ "data_end": "YYYY-MM-DD", "months": ["YYYY-MM", ...],
  "rows": [ {"id","name","family":str|null,"first":"YYYY-MM-DD","last":"YYYY-MM-DD","total":int,
             "monthly":[int per month in months],"status":"new|active|quiet|gone"} ],
  "families": [ {"family", "members":[actor ids ordered by first claim]} ] }
```
Top `limit` actors by total claims. Status relative to `data_end` (the newest claim date in the data): **new** first claim within 90 days of it; **active** a claim within the last 30 days; **quiet** last claim 31-180 days before; **gone** more than 180 days. `families` lists families with 2+ members among the rows (from `actors.family`), described in the UI as "same family (MISP/ATT&CK)", never as a confirmed rebrand.

**`GET /api/insights/repeat-victims?start&end&limit=50`**
Organisations (`victims.org_key`, non-empty) claimed by 2+ distinct actors, where at least one of those claims falls in the window:
```
{ "total": int, "median_days_between": float|null,
  "rows": [ {"org","country","sector","claims":[{"actor_id","actor","date"}...],"days_between":int} ] }
```
`days_between` = days between the first and second distinct-actor claim. Sorted by the most recent claim, newest first. Use the display title the claims table uses for `org`.

Tests (`backend/tests/test_insights.py`, the existing unit-test style with the test database): shapes, the z formula on a hand-built case, thresholds, statuses at the boundaries, family grouping, repeat-victims distinct-actor logic, bulk exclusion changes counts, window respected.

## 3. Overview panels (agent L)

Placed in the Overview grid after "Claims over time" and before "In the news":
- **"Surging now"** (`span: 12`): three columns (Groups, Sectors, Countries); each row: name (groups and countries link to their pages/filters like the existing charts do), "{recent} claims in 4 weeks vs {expected:.0f} expected", a `×{ratio}` badge in `--rose-600` (≥ 4.5:1), and a 16-week sparkline (SVG, the latest 4 weeks drawn in `--rose-600`, earlier in `--axis`). Note line: how surge is defined in one sentence ("At least 8 claims in the last 4 weeks and at least 3 standard deviations above the previous 12 weeks' rate."). Empty state per column: "Nothing above its usual level." Table toggle lists all rows. Plays well with OODA ghost (no ghost needed here).
- **"Claimed more than once"** (`span: 12`, collapsible like other panels): a one-sentence takeaway ("{total} organisations claimed by two or more groups in this window; median {n} days between the first two claims."), then a list (top 12) of rows: organisation, country, sector, and a mini timeline (SVG, one dot per claim coloured by actor kind colour, connected by a line, the gap labelled "{d} days"); actor names link to their profiles. Caveat line: "Claims are statements by criminal groups. A second claim can mean re-extortion, resale of stolen data, an affiliate posting under a new brand, or a mistaken match." Table toggle lists all rows.
- Both honour Effects (sparklines draw in once on first view only when Effects are on; otherwise static), the window and bulk switch (re-fetch on change like the other panels), and the Bottom line stays as it is.

## 4. Actors lifelines (agent M)

On the Actors list page (not the profile), a panel **"Lifelines"** above the existing list/table:
- One row per group (40), sorted by first claim (oldest at top). Each row: the name (link to the profile), a status chip after the name (New / Active / Quiet / Gone; colours with ≥ 4.5:1 text, not red-vs-green only: also a glyph or the word), and a horizontal strip across the shared time axis (years) where each month is a small cell whose opacity follows that month's claims (ink at 0.08-1.0), first and last claim marked by short ticks.
- **Families**: rows of the same family get a thin connector bracket at the left and a small "same family" label on hover/focus; a filter row of chips lets the reader show All / Active / New / Quiet / Gone.
- Hover/focus a row: an OODA-ghost-style readout ("LockBit 3.0: 1,234 claims, first 12 Jul 2022, last 27 Nov 2026, active").
- Accessible: the visual is `aria-hidden`; a table toggle gives Group, Family, First, Last, Total, Status; rows are keyboard-focusable links.
- Below 640px: name, status and a compact strip (last 24 months), horizontally scrollable axis not allowed (fit the width).

## 5. Review checklist (Opus)

Numbers against direct SQL for two windows; z and thresholds; status boundaries; families; repeat-victim pairs spot-checked; contrast; axe; 1440/375; console; unit and e2e suites; ZIP.

## 6. Three new verified open datasets (user-approved 2026-12-08)

Verified by Opus against the live official sources on 2026-12-08 before approval (see the session notes): never fabricate rows, never fill gaps with guesses; every figure comes from the downloaded files.

| Dataset | URL | Verified | Licence / terms | Use |
|---|---|---|---|---|
| **FIRST EPSS scores** | `https://epss.empiricalsecurity.com/epss_scores-current.csv.gz` (redirects to the dated file); API `https://api.first.org/data/v1/epss` | 421,025 rows, header comment `#model_version:v2026.06.15,score_date:2026-12-08T12:00:19Z`, columns `cve,epss,percentile` | FIRST EPSS FAQ: published freely, no registration; attribution requested ("EPSS by FIRST, https://www.first.org/epss") | Exploit probability for the dashboard's CVEs (only keep rows for CVEs already in `vulnerabilities`; record the model version and score date) |
| **CISA #StopRansomware advisories** | list page `https://www.cisa.gov/stopransomware/official-alerts-statements-cisa` (22 advisory links `/news-events/cybersecurity-advisories/aaYY-NNNx`); each advisory page has the title, a **Release Date**, and a STIX file (`/sites/default/files/publications/AAYY-NNNX.stix.xml`, newer ones also `.json`) | sample AA22-152A "Karakurt Data Extortion Group" with `AA22-152A.stix.xml` | US Government work: public domain | Advisory events per group (code, title, release date, last updated, URL); match to actors by name/alias with the existing resolver, never by guessing; keep unmatched advisories (some are not about ransomware, e.g. an Iranian APT advisory) |
| **California AG data-breach notices** | CSV `https://oag.ca.gov/privacy/databreach/list-export` | 5,484 data rows 2012 → 2026-12-04, columns `Organization Name`, `Date(s) of Breach (if known)`, `Reported Date` | CA DOJ conditions of use (`https://oag.ca.gov/conditions`): content "considered in the public domain" | Official breach notices (state "CA"), alongside the Washington AG data; included in the official-records matching against leak-site claims |

Implementation rules (agent D):
- Follow `backend/app/crimedata.py` exactly: `fetch_*` writes the raw file(s) with `commit_dataset` (SOURCE.json: upstream URL, retrieval time, SHA-256, licence), `parse_*` reads only the raw file, the loader writes tables in one transaction, `update()` calls them, and a failure in one dataset never breaks the others. Be polite: a real User-Agent naming the project generically (no personal data), timeouts, ≤ 1 request/second to cisa.gov (23 requests).
- Validation on load (reject the file, keep the previous data, report why): EPSS header and ≥ 100,000 rows and scores in [0, 1]; CISA advisory codes match `AA\d{2}-\d{3}[A-Z]?` and each has a parsable release date; CA CSV header exactly as above, ≥ 4,000 rows, reported dates parse.
- Tables via the existing models pattern (`backend/app/models.py`): `crime_epss (cve PK, epss, percentile, score_date, model_version, source_id)`, `crime_advisories (code PK, title, released, updated, url, stix_url, actor_ids JSON, source_id)`; California rows go into the existing state-breach table if its columns fit (state "CA"), otherwise a sibling table; add all three to `sources` with licence text.
- API: extend the existing crime/vulnerability endpoints rather than new pages: EPSS score and percentile on every CVE row the API returns (`/crime/exploited`, actor CVE tables); `GET /api/crime/advisories` (list) and the advisories for an actor in the actor endpoint; California notices in the breaches endpoints and the official-records matching.
- Tests in the existing unit-test style with small fixture files (copies of real rows from the downloaded files, a handful each, saved under `backend/tests/data/`), covering parse, validation rejects, matching and the API fields.
- Run the fetch for real once, load into the local database, and report the loaded counts and a few spot-checked rows against the source files.
- Report how a fresh ZIP user gets this data (the bundled release database predates it): which pipeline step/command loads it, and whether shipping the raw files in `data/raw` lets the app load them on first start without network access.
