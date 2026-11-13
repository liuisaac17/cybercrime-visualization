# Cybercrime Visualization Platform v0.4 (ransomware)

A ransomware intelligence dashboard built only on open-source data, structured in four layers so it can grow into a full-stack cybercrime platform:

```
 1  SOURCES                     2  STANDARDIZE                3  RESOLVE + GRAPH                     4  SERVE
 leak-site feeds (2 crawlers) ┐                               entity resolution                      dashboard (this folder)
 news text (unstructured)     ├─► extraction ─► STIX 2.1 ───► actors, claims, orgs, wallets ─► KG ─► REST API  /api
 malware-analysis IoCs        │   (actors, CVEs,  objects +   (every merge recorded with a     SQL + TAXII 2.1 /taxii2/
 blockchain wallets + ledger  │    wallets, IoCs) TAXII 2.1   rule, confidence and evidence)  Neo4j  (OpenCTI, MISP, ...)
 ATT&CK, MISP, KEV, matrices  ┘                   collections
```

Everything runs on your computer: code, raw data, database and dashboard. No account or API key is needed.

## Quick start (Windows, only Python needed)

1. Install **Python 3.10+** from https://www.python.org/downloads/ (tick **Add python.exe to PATH**).
2. Extract the zip (right-click, *Extract All*). Don't run it from inside the zip.
3. Double-click **`start.bat`**. The first run installs packages (1 to 2 minutes); later runs start in seconds.
4. The browser opens **http://localhost:8000**. API docs: http://localhost:8000/docs. TAXII: http://localhost:8000/taxii2/

Stop with **Ctrl+C** in the server window. macOS/Linux: `./start.sh`.

To keep the data fresh while the dashboard runs, double-click **`refresh.bat`** in a second window: new leak-site posts every 10 minutes and the whole pipeline once a day, without stopping the dashboard. See [Keeping the data fresh](#keeping-the-data-fresh). (`update.bat` still does a one-off full refresh.)

If start.bat fails: move the folder out of OneDrive/Documents (e.g. `C:\cybercrime-dashboard`), or delete `backend\.venv`, `backend\.pydeps` and `backend\.python-path.txt` and run it again. Every setup step is logged to `backend\setup.log`.

## Using the dashboard

Every page follows one **time window**, set at the top: preset buttons (30 days to All), two date inputs, or drag/resize the yellow window on the bar of weekly claims. The window is in the URL, so a link or a reload keeps it. Every chart has a **Table** button with the numbers behind it.

| Page | What it answers |
|---|---|
| **Overview** | How many claims, by whom, where, which sectors, compared with the previous period of the same length. Click a bar to zoom the window, a country or sector to list its claims, a group for its profile. |
| **Timeline** | Everything dated on one axis: claims, news that names a group, malware IoC reports, CVEs added to CISA KEV (ransomware use), and payments into attributed wallets. Pick a group to see only what touches it. |
| **Graph** | The knowledge graph around any entity (group, victim, CVE, tool, wallet, IoC, report), with "+N more" nodes that expand, details with STIX ids, and *Find connection* (shortest path between two entities, e.g. two groups that claimed the same victim). |
| **Actors** | Directory of resolved actors, and a profile per actor: claims over time, victim countries and sectors, ATT&CK techniques by tactic, tools, exploited CVEs with KEV status, IoCs, reports (open one to see what the extractor found in it), wallets and payments, related actors, and how the actor was resolved from its source records. |
| **Sources & pipeline** | The four layers with live counts, crawler completeness (capture–recapture), extraction quality, the entity-resolution review queue, data problems found, the last pipeline run, and every source with license, retrieval date and its TAXII collection. |

## What's in the folder

| Path | What it is |
|---|---|
| `start.bat` / `start.ps1` / `start.sh` | Installs packages once, then serves the dashboard and API on port 8000 (or the next free port) |
| `update.bat` / `update.ps1` / `update.sh` | One-off refresh of all sources and rebuild of layers 2 and 3 (`python -m app.pipeline update`) |
| `refresh.bat` / `refresh.ps1` / `refresh.sh` | Keeps the database updating in the background while the dashboard runs (`python -m app.scheduler`) |
| `scripts/install-refresh-task.ps1` | Registers `refresh.ps1` as a Windows Task Scheduler job that starts at logon (`-Remove` to undo) |
| `frontend/` | Dashboard: plain HTML/CSS/JS with vendored d3 7.9.0, topojson, world map and fonts. Works offline; light, dark or system theme; phone width; WCAG 2.2 AA (see `docs/accessibility.md`) |
| `backend/app/` | Python, one module per layer (below) |
| `backend/tests/` | `pip install -r requirements-full.txt`, then `pytest -q` |
| `db/cti.sqlite` | **The built database** (all layers, about 135 MB). What start.bat uses |
| `data/raw/<source>/` | Every dataset exactly as downloaded, with `SOURCE.json` (upstream URL, commit or date, SHA-256 of each file, license) |
| `docs/stix-extensions/` | JSON Schemas for this platform's STIX extensions (also served at `/stix-extensions/`) |
| `docker-compose.yml`, `backend/Dockerfile` | Full stack: PostgreSQL, Neo4j, Elasticsearch, Kibana, Redis, API |

| Layer | Module | Does |
|---|---|---|
| 1 Sources | `opendata.py` | Downloads the GitHub datasets (or reads local clones) into `data/raw/` with checksums |
| | `loaders.py` | Loads each dataset into tables, recording what was loaded from which version |
| | `sources.py`, `live.py` | Live adapters: RansomLook and Ransomware.live posts, RansomLook wallets, Ransomwhere, Bitcoin ledger (mempool.space Esplora API), ThreatFox |
| | `cryptoaddr.py` | Bitcoin Base58Check and Bech32/Bech32m, Ethereum EIP-55 (own Keccak-256); rejects documentation example addresses |
| 2 Standardize | `extract.py` | Finds actors, CVEs, wallets, IPs, domains, URLs (defanged or not), emails, ransom amounts, data volumes and countries in prose |
| | `stix_layer.py` | Builds STIX 2.1 with deterministic ids (UUIDv5), upgrades Talos/Unit 42 STIX 2.0, versions objects by content hash |
| | `taxii.py` | Read-only TAXII 2.1 server: discovery, collections, objects (paging, `added_after`, `match[type]`, `match[id]`), manifest, versions |
| 3 Resolve + graph | `resolve.py` | Actors (union-find over names and aliases, with guards), claims across crawlers, organisations, wallets |
| | `graph.py` | Builds the knowledge graph; serves it from SQL or Neo4j; outbox sync and reconciliation with Neo4j |
| | `pipeline.py` | Runs and records every stage (`build`, `derive`, `update`, `graph-sync`) |
| | `scheduler.py` | Live refresh: new posts every few minutes into the running database, the full pipeline on a schedule on a copy that is swapped in atomically |
| 4 Serve | `api.py`, `queries.py` | REST API (every endpoint takes `start`/`end`) and static dashboard |
| Storage | `models.py`, `dbcopy.py` | 25 tables; copy between SQLite and PostgreSQL with row-count verification |

## Data

| Source | Layer | Loaded | License |
|---|---|---|---|
| [RansomWatch archive](https://github.com/joshhighet/ransomwatch) | leak-site posts | 16,012 posts, Sep 2021 to Jun 2025 | Unlicense |
| [ThreatCluster victims](https://threatcluster.io/datasets) | leak-site posts | 20,624 posts, Jan 2024 to Sep 2026, with country and sector | CC BY 4.0 |
| [ThreatCluster incidents](https://threatcluster.io/datasets) | unstructured text | 1,650 ransomware news summaries, Oct 2025 to Sep 2026 | CC BY 4.0 |
| [Cisco Talos IOCs](https://github.com/Cisco-Talos/IOCs), [Unit 42](https://github.com/pan-unit42/iocs), [ESET](https://github.com/eset/malware-ioc) | malware analysis | 27 ransomware reports, 413 IoCs | CC0, MIT, BSD-2 |
| [MITRE ATT&CK](https://attack.mitre.org) | actor knowledge | ransomware software and the groups that use it, with techniques | ATT&CK Terms of Use |
| [MISP galaxy](https://github.com/MISP/misp-galaxy) | actor knowledge, wallets | ransomware families and aliases; 17 validated wallets | CC0 / BSD-2 |
| [Ransomware Tool](https://github.com/BushidoUK/Ransomware-Tool-Matrix) and [Vulnerability](https://github.com/BushidoUK/Ransomware-Vulnerability-Matrix) Matrices | actor knowledge | tools and CVEs per group | CC BY 4.0 |
| [CISA KEV](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) | vulnerabilities | 1,748 CVEs with the ransomware-use flag | CC0 |
| BTC-USD daily close | ledger | for valuing payments | public market data |
| **Live, via update.bat** | | | |
| [RansomLook](https://www.ransomlook.io) | leak-site posts, wallets | new posts since the newest stored one; Bitcoin wallets | CC BY 4.0 |
| [Ransomware.live](https://www.ransomware.live) | leak-site posts | new posts, with country and sector; only with a free `RANSOMWARELIVE_API_KEY` from https://my.ransomware.live (the keyless API was retired) | CC BY 4.0 |
| [Ransomwhere](https://ransomwhe.re) | wallets, payments | crowd-sourced ransom addresses with transactions | see site |
| Bitcoin ledger ([mempool.space](https://mempool.space) API) | payments | incoming payments into known wallets, valued in USD | public blockchain |
| [ThreatFox](https://threatfox.abuse.ch) | IoCs | only with a free `ABUSECH_AUTH_KEY` | CC0 |

The bundled database has no Ransomwhere, RansomLook or ledger data (they can only be fetched live), so the payments lane is empty until you run update.bat. Sophos IoCs are not included because that repository has no license.

## Keeping the data fresh

`refresh.bat` keeps the database updating while the dashboard is running; the header shows "updated N min ago" and a notice appears on the page when new data has arrived (nothing re-renders behind your back).

```
refresh.bat                                  new leak-site posts every 10 min, full pipeline every 24 h
refresh.bat --posts-every 2m --full-every 6h
refresh.bat --posts-every 30s                as often as you like (RansomLook asks for about one request a minute)
refresh.bat --full-every 0                   posts only, never the full rebuild
refresh.bat --once posts                     one incremental pull, then exit (for cron or Task Scheduler)
refresh.bat --once full --no-opendata        one full refresh without stopping the dashboard
```

Two tiers, because the full rebuild takes minutes and new posts arrive all day:

| Tier | What | How often | How it stays safe |
|---|---|---|---|
| posts | New posts from RansomLook (and Ransomware.live with a key), straight into the live database, each given its actor from the last resolution | every minute if you like; one or two HTTP requests | Append-only. The SQLite file is switched to write-ahead logging, so readers are never blocked |
| full | `update.bat`'s whole pipeline: datasets, wallets, ledger, ThreatFox, extraction, resolution, STIX, graph | hourly to daily | Runs on a copy of the database; the copy replaces the live file in one SQLite online-backup transaction only if every stage succeeded. A failed run changes nothing |

Status goes to `db/refresh-status.json` and `/api/meta`. To run it without a console window on Windows:

```
powershell -ExecutionPolicy Bypass -File scripts\install-refresh-task.ps1 -PostsEvery 5m -FullEvery 12h
```

With Docker, the `updater` service in `docker-compose.yml` does the same against PostgreSQL. On Linux, a cron line such as `*/10 * * * * /path/to/refresh.sh --once posts` and a nightly `refresh.sh --once full` work too.

### One-off update

```
update.bat                       everything (several minutes)
update.bat --no-opendata         skip re-downloading the GitHub datasets
update.bat --skip ledger-btc     skip a live step: ransomlook, ransomwarelive, ransomwhere, ransomlook-crypto, threatfox, ledger-btc
```

Each step is recorded on the *Sources & pipeline* page; a failing source doesn't stop the others. Rebuilding is deterministic: running it twice changes nothing, and SQLite and PostgreSQL produce byte-identical STIX objects and graph rows.

## Full stack with Docker (PostgreSQL + Neo4j)

```bash
docker compose up -d --build
```

On first start the api container copies `db/cti.sqlite` into PostgreSQL (`app.dbcopy ensure`, about 30 seconds, row counts verified), then pushes the knowledge graph into Neo4j and reconciles the two (`app.pipeline graph-sync`). Then:

- Dashboard: http://localhost:8000 (the *Sources & pipeline* page says whether the graph is served from Neo4j)
- Neo4j Browser: http://localhost:7474, user `neo4j`, password `cybercrime-dashboard`. Try `MATCH p=(a:Actor {label:'Akira'})-[:CLAIMED]->(:Victim)<-[:CLAIMED]-(b:Actor) RETURN p LIMIT 50`
- Update inside Docker: `docker compose exec api python -m app.pipeline update` (the `updater` service also does this on a schedule)
- Start again from scratch: `docker compose down -v`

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
- RansomWatch stopped in June 2025; ThreatCluster starts in 2024. Between them, capture–recapture estimates the two crawlers together saw about 83% of claims in their overlap (Jan 2024 to Jun 2025). Country and sector exist only in ThreatCluster.
- Crypto: only Bitcoin payments can be traced from public data. Monero is opaque, attribution of a wallet to a group comes from crowd-sourced or vendor reports, and a payment into a wallet isn't proof that a victim paid.
- Text extraction is pattern-based. Compared with ThreatCluster's own tags it agrees on most actor names it finds, but misses many tags taken from full articles it doesn't see (the extraction panel shows the numbers).

## Accessibility and design

The dashboard follows WCAG 2.2 Level AA: every colour pair is at or above 4.5:1 for text and 3:1 for interface parts in both themes, every chart has a table twin, every pointer action has a keyboard and non-drag equivalent (the time window answers to the arrow keys, the graph has zoom buttons), the theme switch is three labelled buttons (light, dark, system), and status changes are announced to screen readers. The full checklist, with the contrast table, is in [`docs/accessibility.md`](docs/accessibility.md).

## Licenses

Code: yours. Data: see the table above (credit RansomLook and Ransomware.live when their posts are shown) and each `data/raw/<source>/SOURCE.json`; credit CC BY 4.0 sources (ThreatCluster, RansomLook, BushidoToken's matrices) wherever you publish figures. d3 and topojson: ISC/BSD; world-atlas: ISC; Schibsted Grotesk and IBM Plex Mono: SIL OFL (license files in `frontend/vendor/`). Never visit leak sites or download leaked files; this project only uses aggregator metadata.
