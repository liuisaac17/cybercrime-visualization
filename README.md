# Cybercrime Visualization Platform v0.5 (cybercrime news + ransomware)

A cybercrime intelligence dashboard built only on open-source data: cybercrime news, research blogs, social and LinkedIn posts grouped into story clusters, and ransomware leak-site claims, actors, indicators, wallets and vulnerabilities, structured in four layers:

```
 1  SOURCES                     2  STANDARDIZE                3  RESOLVE + GRAPH                     4  SERVE
 leak-site feeds (2 crawlers) ┐                               entity resolution                      dashboard (this folder)
 news text (unstructured)     ├─► extraction ─► STIX 2.1 ───► actors, claims, orgs, wallets ─► KG ─► REST API  /api
 news/blog/social/LinkedIn RSS│   + cybercrime  objects +    story clusters (threat clusters)
                              │   categories
 malware-analysis IoCs        │   (actors, CVEs,  objects +   (every merge recorded with a     SQL + TAXII 2.1 /taxii2/
 blockchain wallets + ledger  │    wallets, IoCs) TAXII 2.1   rule, confidence and evidence)  Neo4j  (OpenCTI, MISP, ...)
 ATT&CK, MISP, KEV, matrices  ┘                   collections
```

Everything runs on your computer: code, raw data, database and dashboard. No account or API key is needed.

## Quick start (Windows, only Python needed)

1. Install **Python 3.10+** from https://www.python.org/downloads/ (tick **Add python.exe to PATH**).
2. Extract the zip (right-click, *Extract All*). Don't run it from inside the zip.
3. Double-click **`start.bat`**. The first run installs packages (1 to 2 minutes); later runs start in about 3 seconds.
4. The browser opens **http://localhost:8000** as soon as the dashboard answers. API docs: http://localhost:8000/docs. TAXII: http://localhost:8000/taxii2/

start.bat also keeps the data fresh in the background: new leak-site posts every 10 minutes, news, blog and social feeds every 30 minutes, and the whole pipeline once a day (log: `backend
efresh.log`). The refresh stops when the dashboard stops. `start.bat -NoRefresh` serves the data as it is. Double-clicking start.bat while the dashboard is already running just opens it.

Stop with **Ctrl+C** in the server window. macOS/Linux: `./start.sh` (`NO_REFRESH=1 ./start.sh` without the refresh).

**Always on:** double-click **`autostart.bat`** once, and the dashboard and its refresh start hidden every time you sign in to Windows; the dashboard is then always at http://localhost:8000. `autostart.bat off` turns it off.

**Updating:** keep one folder, the git clone, and update it with `git pull`. Your database stays (the refresh keeps it current); to replace it with the newest published one, stop the dashboard and run `python -m app.dbsetup --update` in `backend`. A new folder for every version reinstalls the packages each time, which is the slow part of a first start. See [Keeping the data fresh](#keeping-the-data-fresh). (`update.bat` still does a one-off full refresh.)

**Where the database comes from.** The database (about 260 MB, 112 MB packed) is not in git: it is published as a file on the repository's GitHub *Releases* page, and `db/DATABASE.json` says which one, with its SHA-256. On the first start, start.bat downloads it, checks both hashes and only then uses it (one-off, about a minute). The repository is public, so no GitHub sign-in is needed. Without internet, start.bat builds the database from the datasets in `data/raw/` instead (a few minutes, once); a built database lacks the leak-site posts pulled from RansomLook, which the refresh fetches again. To publish a new database: `python scripts/publish_db.py --upload`, then commit `db/DATABASE.json`.

If start.bat fails: move the folder out of OneDrive/Documents (e.g. `C:\cybercrime-dashboard`), or delete `backend\.venv`, `backend\.pydeps` and `backend\.python-path.txt` and run it again. Every setup step is logged to `backend\setup.log`.

## Using the dashboard

Every page follows one **time window**, set at the top: preset buttons (30 days to All), two date inputs, or drag/resize the yellow window on the bar of weekly claims. The window is in the URL, so a link or a reload keeps it. Every chart has a **Table** button with the numbers behind it.

| Page | What it answers |
|---|---|
| **Watchlist** | Names, domains and keywords you care about (your organisation, suppliers, a product like MOVEit), searched in every leak-site claim and news document for the window. Names match whole words, domains include subdomains. The Overview says when a watched term appears, and new matches brought in by the background refresh show as a count next to Watchlist in the menu (and as a browser notification, if you allow it on the Watchlist page). A match is a lead to check, not a confirmed breach. |
| **News & clusters** | What is being reported about cybercrime: every article, research post, Mastodon/Reddit post, LinkedIn article and ThreatCluster digest about one event grouped into a **story**, ranked by how many outlets covered it. Coverage over time by source type, categories (ransomware, breaches, fraud, phishing, malware, arrests, crypto theft, DDoS...), the groups named most, outlets, and the latest items. Filter by source type, category, group or words. Open a story to see every document in it, why each joined, and what was extracted. |
| **Overview** | How many claims, by whom, where, which sectors, compared with the previous period of the same length. Click a bar to zoom the window, a country or sector to list its claims, a group for its profile. |
| **Timeline** | Everything dated on one axis: claims, news stories (each story once, on the day it was first reported), malware IoC reports, CVEs added to CISA KEV (ransomware use), and payments into attributed wallets. Pick a group to see only what touches it. |
| **Graph** | The knowledge graph around any entity (group, victim, CVE, tool, wallet, IoC, report), with "+N more" nodes that expand, details with STIX ids, and *Find connection* (shortest path between two entities, e.g. two groups that claimed the same victim). |
| **Actors** | Directory of resolved actors, and a profile per actor: claims over time, victim countries and sectors, ATT&CK techniques by tactic, tools, exploited CVEs with KEV status, IoCs, reports (open one to see what the extractor found in it), wallets and payments, related actors, and how the actor was resolved from its source records. |
| **Sources & pipeline** | The four layers with live counts, crawler completeness (capture–recapture), extraction quality, the entity-resolution review queue, data problems found, the last pipeline run, and every source with license, retrieval date and its TAXII collection. |

## What's in the folder

| Path | What it is |
|---|---|
| `start.bat` / `start.ps1` / `start.sh` | Installs packages once, then serves the dashboard and API on port 8000 (or the next free port), with the live refresh in the background |
| `update.bat` / `update.ps1` / `update.sh` | One-off refresh of all sources and rebuild of layers 2 and 3 (`python -m app.pipeline update`) |
| `check-feeds.bat` / `check-feeds.ps1` / `check-feeds.sh` | Checks every news feed URL and says which work (`python -m app.news check`) |
| `check-links.bat` / `check-links.ps1` / `check-links.sh` | Opens every link the dashboard shows (14,000+: stories, articles, reports, references) and records which pages still exist; dead ones are then shown as text marked "original page not found". Writes `db\link-report.csv` (`python -m app.linkcheck`) |
| `refresh.bat` / `refresh.ps1` / `refresh.sh` | Keeps the database updating in the background while the dashboard runs (`python -m app.scheduler`) |
| `autostart.bat` / `scripts/install-dashboard-task.ps1` | Starts the dashboard and its refresh hidden at every Windows sign-in (`autostart.bat off` to undo) |
| `scripts/install-refresh-task.ps1` | Registers `refresh.ps1` as a Windows Task Scheduler job that starts at logon (`-Remove` to undo) |
| `frontend/` | Dashboard: plain HTML/CSS/JS with vendored d3 7.9.0, topojson, world map and fonts. Works offline; one light theme; phone width; WCAG 2.2 AA (see `docs/accessibility.md`) |
| `backend/app/data/news_feeds.json` | The web feeds the news layer reads (edit to add or drop one) |
| `backend/app/` | Python, one module per layer (below) |
| `backend/tests/` | `pip install -r requirements-full.txt`, then `pytest -q` |
| `db/cti.sqlite` | **The database** (all layers, about 260 MB; not in git). Downloaded by start.bat from the release `db/DATABASE.json` names, or built from `data/raw/` |
| `db/DATABASE.json`, `scripts/publish_db.py` | Which published database to download, and its SHA-256; the script that packs and publishes a new one |
| `.github/workflows/`, `eslint.config.js`, `backend/requirements-dev.txt` | Checks run on every pull request (see [Development](#development)) |
| `data/raw/<source>/` | Every dataset exactly as downloaded, with `SOURCE.json` (upstream URL, commit or date, SHA-256 of each file, license) |
| `docs/stix-extensions/` | JSON Schemas for this platform's STIX extensions (also served at `/stix-extensions/`) |
| `docker-compose.yml`, `backend/Dockerfile` | Server stack: PostgreSQL, the API and the live refresh; `docker-compose.graph.yml`, `.search.yml`, `.cache.yml` add Neo4j, Elasticsearch + Kibana, Redis |

| Layer | Module | Does |
|---|---|---|
| 1 Sources | `opendata.py` | Downloads the GitHub datasets (or reads local clones) into `data/raw/` with checksums |
| | `loaders.py` | Loads each dataset into tables, recording what was loaded from which version |
| | `sources.py`, `live.py` | Live adapters: RansomLook and Ransomware.live posts, RansomLook wallets, Ransomwhere, Bitcoin ledger (mempool.space Esplora API), ThreatFox |
| | `news.py` | News, research blogs, advisories, Mastodon/Reddit and LinkedIn (via search-engine RSS): fetch with conditional GETs, parse RSS/Atom safely, keep what is about cybercrime, dedupe, read article pages where robots.txt allows |
| | `cryptoaddr.py` | Bitcoin Base58Check and Bech32/Bech32m, Ethereum EIP-55 (own Keccak-256); rejects documentation example addresses |
| 2 Standardize | `taxonomy.py` | Cybercrime categories for any text (ransomware, data breach, extortion, phishing, fraud, malware, crypto theft, arrests, DDoS, underground markets, intrusions); decides what counts as cybercrime |
| | `extract.py` | Finds actors, CVEs, wallets, IPs, domains, URLs (defanged or not), emails, ransom amounts, data volumes and countries in prose |
| | `stix_layer.py` | Builds STIX 2.1 with deterministic ids (UUIDv5), upgrades Talos/Unit 42 STIX 2.0, versions objects by content hash |
| | `taxii.py` | Read-only TAXII 2.1 server: discovery, collections, objects (paging, `added_after`, `match[type]`, `match[id]`), manifest, versions |
| 3 Resolve + graph | `resolve.py` | Actors (union-find over names and aliases, with guards), claims across crawlers, organisations, wallets |
| | `stories.py` | Groups every text document into stories (threat clusters): rare shared title words, CVEs, a 4-day window; deterministic |
| | `graph.py` | Builds the knowledge graph; serves it from SQL or Neo4j; outbox sync and reconciliation with Neo4j |
| | `pipeline.py` | Runs and records every stage (`build`, `derive`, `update`, `graph-sync`) |
| | `scheduler.py` | Live refresh: new posts every few minutes into the running database, the full pipeline on a schedule on a copy that is swapped in atomically |
| 4 Serve | `api.py`, `queries.py`, `news_api.py` | REST API (every endpoint takes `start`/`end`; news under `/api/news/`) and static dashboard |
| Storage | `models.py`, `dbcopy.py` | 25 tables; copy between SQLite and PostgreSQL with row-count verification |

## Data

| Source | Layer | Loaded | License |
|---|---|---|---|
| [RansomWatch archive](https://github.com/joshhighet/ransomwatch) | leak-site posts | 16,012 posts, Sep 2021 to Jun 2025 | Unlicense |
| [ThreatCluster victims](https://threatcluster.io/datasets) | leak-site posts | 20,624 posts, Jan 2024 to Sep 2026, with country and sector | CC BY 4.0 |
| [ThreatCluster incidents](https://threatcluster.io/datasets) | unstructured text | 6,914 cybercrime story digests (of 19,205; the rest are patch notes, product news and geopolitics), Oct 2025 to Sep 2026, each with the outlets that reported it | CC BY 4.0 |
| [Cisco Talos IOCs](https://github.com/Cisco-Talos/IOCs), [Unit 42](https://github.com/pan-unit42/iocs), [ESET](https://github.com/eset/malware-ioc) | malware analysis | 27 ransomware reports, 413 IoCs | CC0, MIT, BSD-2 |
| [MITRE ATT&CK](https://attack.mitre.org) | actor knowledge | ransomware software and the groups that use it, with techniques | ATT&CK Terms of Use |
| [MISP galaxy](https://github.com/MISP/misp-galaxy) | actor knowledge, wallets | ransomware families and aliases; 17 validated wallets | CC0 / BSD-2 |
| [Ransomware Tool](https://github.com/BushidoUK/Ransomware-Tool-Matrix) and [Vulnerability](https://github.com/BushidoUK/Ransomware-Vulnerability-Matrix) Matrices | actor knowledge | tools and CVEs per group | CC BY 4.0 |
| [CISA KEV](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) | vulnerabilities | 1,808 CVEs with the ransomware-use flag | CC0 |
| BTC-USD daily close | ledger | for valuing payments | public market data |
| **Live, via update.bat** | | | |
| [RansomLook](https://www.ransomlook.io) | leak-site posts, wallets | new posts since the newest stored one; Bitcoin wallets | CC BY 4.0 |
| [Ransomware.live](https://www.ransomware.live) | leak-site posts | new posts, with country and sector; only with a free `RANSOMWARELIVE_API_KEY` from https://my.ransomware.live (the keyless API was retired) | CC BY 4.0 |
| [Ransomwhere](https://ransomwhe.re) | wallets, payments | crowd-sourced ransom addresses with transactions | MIT (code); crowd-sourced data |
| Bitcoin ledger ([mempool.space](https://mempool.space) API) | payments | incoming payments into known wallets, valued in USD | public blockchain |
| [ThreatFox](https://threatfox.abuse.ch) | IoCs | only with a free `ABUSECH_AUTH_KEY` | CC0 |
| **News feeds** (26 enabled in `news_feeds.json`) | unstructured text | BleepingComputer, The Record, The Hacker News, Krebs, Dark Reading, SecurityWeek, Help Net Security, CyberScoop, The Register, Infosecurity, DataBreaches.net, Google News searches; Talos, Unit 42, ESET, Sophos, Microsoft, Check Point, Securelist, DFIR Report, Malwarebytes, SANS ISC, CISA advisories; infosec.exchange hashtags, r/cybersecurity; LinkedIn articles and posts found by Bing search | each publisher's; headlines and short excerpts only, linked to the original |

The bundled database has Ransomwhere addresses and payments (11,203 wallets, 19,261 transactions), but no RansomLook or ledger data (they can only be fetched live), so the ledger-checked payments stay empty until you run update.bat. Sophos IoCs are not included because that repository has no license.

### Crime statistics

Besides leak-site claims, eleven real-world datasets cover other kinds of cybercrime: the HHS OCR health-data breach portal, Have I Been Pwned breaches, the FBI IC3 annual reports (complaints and losses by crime type, 2018 to 2025), JPCERT/CC phishing URL counts per month and brand, the VERIS Community Database of coded incidents, Washington State Attorney General breach notices, SEC 8-K Item 1.05 cybersecurity disclosures, OFAC cyber-related sanctions (their crypto addresses also join the wallets table), DeFiLlama crypto hacks, the EuRepoC Global Dataset of politically relevant cyber incidents and Canadian Anti-Fraud Centre reports. Two carry licence limits: EuRepoC is CC BY-NC 4.0 (non-commercial use only) and DeFiLlama's terms allow personal, non-commercial use and forbid republishing without permission, so DeFiLlama is opt-in: it is not in git or in the published database, and the scheduled refresh skips it; fetch it for your own use with `python -m app.crimedata fetch --only defillama-hacks` then `python -m app.crimedata load --only defillama-hacks`. Official breach records are paired with leak-site claims that name the same organisation within a year, and sanctions, political incidents and hacks with the actor they name, as leads rather than confirmations (`docs/datasets.md`, "Linking the datasets"). SEC's fair-access policy asks automated clients to identify themselves: set the environment variable `SEC_USER_AGENT` to "Your Lab Name your-email@domain" before the SEC dataset is fetched (without it the plain `cybercrime-research-dashboard/1.0` is sent, and a refusal is reported with this advice). They are partial views, not crime counts. `docs/datasets.md` says for each one what it is, what it is not, its licence, row counts and caveats, plus a table of which source covers which crime type and the datasets that were checked and rejected. From `backend/`: `python -m app.crimedata fetch` downloads them into `data/raw/<id>/` with a `SOURCE.json` (upstream URL, licence, SHA-256), `python -m app.crimedata load` fills the tables, `python -m app.crimedata status` shows rows and dates; `update.bat` does fetch and load as the `crimedata` stage (`--skip crimedata` to leave it out). After changing `taxonomy.py`, `python -m app.news reclassify` recomputes the news categories and stories.

## News, blogs, social and LinkedIn posts

The **News & clusters** page needs text that is current. Two sources feed it:

1. **ThreatCluster's incident clusters** (bundled, offline). Each is one story already deduplicated across outlets,
   with a summary and the outlets that reported it. The archive ends in September 2026.
2. **Web feeds** (live, `refresh.bat` or `python -m app.news refresh`). The publishers' own RSS/Atom feeds, read every
   30 minutes. Only items about cybercrime are kept (`taxonomy.py`), article pages are read for a short excerpt where
   `robots.txt` allows it, and every new item goes through the same entity extraction as the rest of the text.

Then `stories.py` regroups everything into stories: the BleepingComputer article, the Register piece, a Mastodon
thread, a LinkedIn post and the ThreatCluster digest about the same breach become one story with five documents
from five outlets. Stories are what the page ranks and counts.

```
python -m app.news refresh                     read every enabled feed now (also part of refresh.bat and update.bat)
python -m app.news refresh --only therecord    one feed
python -m app.news feeds                       which feeds answered, how many items were kept, errors
python -m app.news check                       fetch every feed URL now and say which work (check-feeds.bat does the same)
python -m app.news cluster                     rebuild the story clusters from what is stored
```

**LinkedIn**: LinkedIn has no public feed and its `robots.txt` forbids crawling, so the dashboard never requests a
linkedin.com page. Public LinkedIn articles and posts are found through Bing's and Google News's RSS search results
(`site:linkedin.com/pulse ransomware` and similar); only the public title, snippet and link are kept, and the date is
when the result was first seen (marked ≈). Edit the queries in `news_feeds.json`. A Google News search for
LinkedIn is in the file but disabled: Google News does not index LinkedIn, so it returns nothing.

**Checking the feed URLs**: double-click **`check-feeds.bat`** (or run `./check-feeds.sh`). It fetches every URL in
`news_feeds.json` and prints one line per URL: `OK` with the item count and newest date, `EMPTY`, `NOT-A-FEED`
(an HTML or block page), `HTTP-ERROR` or `UNREACHABLE`, plus where a moved feed now redirects. Each feed's `checked`
field records the last manual check. On 21 Nov 2026, 26 URLs (19 feeds and all 8 Google News searches) were
confirmed working. The Sophos URL was updated after the old one returned a permanent redirect. Six hosts could not
be reached from the test machine and are unverified: SANS ISC, CISA, infosec.exchange, Reddit, Bing (the LinkedIn
search) and the new Sophos and The Register locations. Run the check once on your machine to settle them.

**If no news shows up**: the *Sources & pipeline* page has a **Web feeds** table with each feed's last result. "Never
read" means the refresh hasn't run yet; "failed" shows the reason (no internet, a proxy, a feed that moved). The
News page also says how far the stored news reaches and offers to jump the window to it. On the first start after
upgrading, the dashboard loads the wider ThreatCluster set and builds the clusters in the background (about half a
minute); the sidebar says "preparing news clusters" meanwhile.

## Keeping the data fresh

start.bat runs the refresh below for you (`refresh.bat` runs it on its own, with options). Only one refresh runs per database: a second one sees the first and exits, so start.bat, refresh.bat and the sign-in task never pull the same posts twice. It keeps the database updating while the dashboard is running; the header shows "updated N min ago" and a notice appears on the page when new data has arrived (nothing re-renders behind your back).

```
refresh.bat                                  posts every 10 min, news feeds every 30 min, full pipeline every 24 h
refresh.bat --news-every 15m                 read the news feeds more often (--no-enrich: feeds only, no article pages)
refresh.bat --once news                      one pass over the news feeds, then exit
refresh.bat --posts-every 2m --full-every 6h
refresh.bat --posts-every 30s                as often as you like (RansomLook asks for about one request a minute)
refresh.bat --full-every 0                   posts only, never the full rebuild
refresh.bat --once posts                     one incremental pull, then exit (for cron or Task Scheduler)
refresh.bat --once full --no-opendata        one full refresh without stopping the dashboard
```

Three tiers, because the full rebuild takes minutes and new posts and articles arrive all day:

| Tier | What | How often | How it stays safe |
|---|---|---|---|
| posts | New posts from RansomLook (and Ransomware.live with a key), straight into the live database, each given its actor from the last resolution | every minute if you like; one or two HTTP requests | Append-only. The SQLite file is switched to write-ahead logging, so readers are never blocked |
| news | Every feed in `news_feeds.json`, conditional GETs (an unchanged feed costs a 304), only items about cybercrime, then re-clustering | every 30 min by default | Documents are append-only; the two story tables are replaced in one transaction |
| full | `update.bat`'s whole pipeline: datasets, wallets, ledger, ThreatFox, extraction, resolution, STIX, graph | hourly to daily | Runs on a copy of the database; the copy replaces the live file in one SQLite online-backup transaction only if every stage succeeded. A failed run changes nothing |

Status goes to `db/refresh-status.json` and `/api/meta`. To run the dashboard and the refresh without a console window whenever you sign in to Windows, use `autostart.bat` (above). For the refresh alone, with your own intervals:

```
powershell -ExecutionPolicy Bypass -File scripts\install-refresh-task.ps1 -PostsEvery 5m -FullEvery 12h
```

With Docker, the `updater` service in `docker-compose.yml` does the same against PostgreSQL. On Linux, a cron line such as `*/10 * * * * /path/to/refresh.sh --once posts` and a nightly `refresh.sh --once full` work too.

### One-off update

```
update.bat                       everything (several minutes)
update.bat --no-opendata         skip re-downloading the GitHub datasets
update.bat --skip ledger-btc     skip a live step: ransomlook, ransomwarelive, ransomwhere, ransomlook-crypto, threatfox, ledger-btc, news
```

Each step is recorded on the *Sources & pipeline* page; a failing source doesn't stop the others. Rebuilding is deterministic: running it twice changes nothing, and SQLite and PostgreSQL produce byte-identical STIX objects and graph rows.

## Server stack with Docker

```bash
docker compose up -d --build
```

The core is three containers: PostgreSQL, the dashboard/API, and the `updater` (the live refresh). On first start the api container copies `db/cti.sqlite` into PostgreSQL (`app.dbcopy ensure`, about 30 seconds, row counts verified). Then:

- Dashboard: http://localhost:8000
- Update inside Docker: `docker compose exec api python -m app.pipeline update` (the `updater` service also does this on a schedule)
- Start again from scratch: `docker compose down -v`

Add-ons, each in its own file and never needed by the core (ports are bound to this machine only):

| File | Adds | Why you might want it |
|---|---|---|
| `docker-compose.graph.yml` | Neo4j | Cypher queries over the knowledge graph; the api pushes the graph into Neo4j and reconciles the two (`app.pipeline graph-sync`). Neo4j Browser at http://localhost:7474, user `neo4j`, password `cybercrime-dashboard`. Try `MATCH p=(a:Actor {label:'Akira'})-[:CLAIMED]->(:Victim)<-[:CLAIMED]-(b:Actor) RETURN p LIMIT 50` |
| `docker-compose.search.yml` | Elasticsearch + Kibana | Ad-hoc analysis of the claims in Kibana (http://localhost:5601); fill the index with `docker compose exec api python -m app.search_sync sync` |
| `docker-compose.cache.yml` | Redis | A shared response cache when the API runs several workers |

```bash
docker compose -f docker-compose.yml -f docker-compose.graph.yml up -d --build      # core + Neo4j
```

Neo4j without Docker: set `NEO4J_URI=bolt://localhost:7687` (and `NEO4J_USER`, `NEO4J_PASSWORD`), run `python -m app.pipeline graph-sync`, then start the dashboard. If Neo4j becomes unreachable the dashboard falls back to the SQL copy of the graph and says so.

## How the stores stay consistent

| Concern | Mechanism |
|---|---|
| Provenance | Raw payloads kept with SHA-256; every dataset's version recorded in `SOURCE.json` and `sources.loaded_sha256`; every row links to its source |
| Validation | Posts are schema-checked; crypto addresses must pass their checksum; country codes and sector labels are normalized or dropped |
| Entity resolution | Every merge is an `er_links` row with rule, confidence (STIX 0 to 100) and evidence. Guards refuse merges that would join two leak sites from the same crawler or two ATT&CK groups; refused merges go to a review queue |
| STIX versioning | Ids are derived from content keys, so the same thing always gets the same id; an object whose content changes gets a new `modified` and `added` date, so TAXII clients polling with `added_after` pick up exactly what changed (only the latest version is kept) |
| SQL to Neo4j | Graph changes are diffed and written to a transactional outbox; `graph-sync` drains it idempotently, then reconciles per node kind and edge type and re-queues anything missing or orphaned |
| SQL to Elasticsearch | Same outbox + reconciliation pattern (`app.search_sync`) |
| SQLite to PostgreSQL | `app.dbcopy` copies with ids preserved, verifies row counts per table, resets sequences |

Tested here: the test suite (resolution guards, extraction, address checksums, STIX packing, ledger and Ransomwhere adapters on recorded responses, TAXII paging, API); STIX output validated with the OASIS `stix2-validator`; the TAXII server with the OASIS `taxii2-client`; the Cypher graph code on FalkorDB (same results as SQL, drift repaired); PostgreSQL 16 via `dbcopy` and a full rebuild. Not run here: Neo4j itself and Docker (the session couldn't download them), and the live services (they need your internet connection).

## Known data limits

- Leak sites list organisations that didn't pay or weren't settled, and groups lie or repost. Every count is a floor and every listing is a **claim**, not a confirmed breach.
- Dates are when a crawler first saw a post. RansomWatch's 2021-09-09 backfill inflates that month; start trends in Oct 2021.
- RansomWatch stopped in June 2025; ThreatCluster runs from 2024 to 5 Sep 2026; RansomLook is pulled live, and its history back to 2020 is loaded too (`python -m app.ingest ransomlook --since 2020-01-01 --until existing`, about 80 requests two seconds apart, then a full refresh to merge it). With RansomLook across all years, a claim can be checked against a second crawler: in the bundled data about half the claims of 2025–26 and 61% of 2024's are seen by two crawlers (a quarter of 2022's), against 15 of 10,414 before the backfill. That is what the capture–recapture estimates and the "seen by two crawlers" count rest on. Country and sector exist only in ThreatCluster. A second live crawler: put `RANSOMWARELIVE_API_KEY=...` (free key from my.ransomware.live) in a file named `.env` in the dashboard folder (see `.env.example`).
- Crypto: only Bitcoin payments can be traced from public data. Monero is opaque, attribution of a wallet to a group comes from crowd-sourced or vendor reports, and a payment into a wallet isn't proof that a victim paid.
- News categories and story clusters are rule-based (`taxonomy.py`, `stories.py`): a story can be split in two when outlets word it very differently, and categories follow the words used. ThreatCluster's summaries are model-generated. Coverage (outlets, documents) measures attention, not severity.
- Text extraction is pattern-based. Compared with ThreatCluster's own tags it agrees on most actor names it finds, but misses many tags taken from full articles it doesn't see (the extraction panel shows the numbers).

## Development

Changes go to `main` through a pull request, and GitHub runs three checks on each one (`.github/workflows/ci.yml`); a pull request can be merged only when all pass:

| Check | What it runs |
|---|---|
| tests | every Python test (`backend/tests`), on Python 3.11 and 3.13 |
| browser | every page in headless Chromium at desktop and phone width: no script errors, no failed views, nothing wider than the screen; then the axe-core WCAG 2.2 A/AA audit of every page |
| frontend | ESLint on `frontend/js` (undefined names, duplicate keys, unreachable code), and the colour-contrast check of the stylesheet |

Run them on your own computer:

```
cd backend
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m playwright install chromium
.venv\Scripts\python -m pytest -q
```

A weekly job (`links.yml`) checks a sample of the links the dashboard shows and keeps the report as a download; `check-links.bat` checks them all.

**Source health.** The header warns when a live leak-site crawler has brought nothing new for more than two days (the crawler broke, blocks us, or the refresh isn't running), and when news feeds fail; the Sources page lists every crawler with its first and latest post, live or archive. The refresh writes the same warning to `backend\refresh.log`.

## Accessibility and design

The dashboard has one light theme and follows WCAG 2.2 Level AA: every colour pair is at or above 4.5:1 for text and 3:1 for interface parts and chart marks (including the five source-type colours of the news charts, which were also checked as a colour-blind-safe set), every chart has a table twin, every pointer action has a keyboard and non-drag equivalent (the time window answers to the arrow keys, the graph has zoom buttons), and status changes are announced to screen readers. The full checklist, with the contrast table, is in [`docs/accessibility.md`](docs/accessibility.md).

## Truthfulness and security

- **Links come from the data, and are checked.** Each ThreatCluster story links to the address the dataset gives for it (`threatcluster.io/cluster/<id>`); databases from before 27 Nov 2026 used an invented `/threats/<id>` path that leads to "Not Found" and are corrected on the next start. `check-links.bat` opens every link and marks the dead ones in the dashboard instead of linking to nowhere.
- **Numbers say what they can support.** A change is shown as a percentage only when the earlier figure is 20 or more; below that the dashboard shows the earlier count ("was 5"), because "+300%" from 2 to 8 says little.
- **A change of source is not a trend.** The leak-site crawlers took over from each other (RansomWatch to mid-2025, ThreatCluster 2024 to Sep 2026, RansomLook since, at different volumes), and the news sources too (ThreatCluster digests end on 5 Sep 2026; the web feeds began later). A change against the previous period is given as a percentage only when the same sources cover both periods and data exists on at least 90% of the days; otherwise the page shows the earlier count and says why ("different crawlers: ... then, ... now"). Charts draw periods in which no crawler recorded anything as *no data*, not as zero, and mark where a crawler starts or stops.
- **Bulk dumps are flagged.** When one group has 40 or more claims first seen on one day (a campaign posted at once, re-posted old breaches, or a crawler catching up), the Overview says how many such claims the window holds, and **Leave them out** removes them from every count and chart until **Count them again** (the choice is kept on this computer).
- **Story ranking is fair to recent news.** A ThreatCluster digest lists every outlet it grouped (up to 1,400), so outlets count up to 50 in a story's score, and the Timeline shows the most covered stories of each period rather than of the whole window.
- **Text from the web can't run code.** Only `http`/`https` links are accepted from feeds and shown on the page (a `javascript:` link in a feed is dropped), page text is always inserted as text, and a strict Content-Security-Policy forbids scripts, styles and connections from anywhere but the dashboard itself. Other headers: `nosniff`, `Referrer-Policy: no-referrer` (opening an article doesn't tell the site about the dashboard), no framing.
- **Other web pages can't change your data.** The watchlist accepts changes only as JSON from the dashboard's own origin, so a page elsewhere can't add or remove terms through the local server.

## Before publishing: security checks

Double-click **`security-check.bat`**: it looks for keys and personal paths in the files, the git history and the database, runs the security tests, and audits the npm and Python packages. GitHub repeats the scans and audits on every pull request and every Monday, and `python scripts/secret_scan.py --install-hook` scans each push before it leaves your computer. If a key ever gets out, revoke it first. Details, and what is not covered: [`docs/security.md`](docs/security.md). To put a read-only copy online for others, see [`docs/public-hosting.md`](docs/public-hosting.md).

## Licenses

Code: yours. Data: see the table above (credit RansomLook and Ransomware.live when their posts are shown) and each `data/raw/<source>/SOURCE.json`; credit CC BY 4.0 sources (ThreatCluster, RansomLook, BushidoToken's matrices) wherever you publish figures. d3 and topojson: ISC/BSD; world-atlas: ISC; Schibsted Grotesk and IBM Plex Mono: SIL OFL (license files in `frontend/vendor/`). Never visit leak sites or download leaked files; this project only uses aggregator metadata.
