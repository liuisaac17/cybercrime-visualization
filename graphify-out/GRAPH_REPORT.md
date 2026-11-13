# Graph Report - cybercrime-dashboard  (2026-11-12)

## Corpus Check
- 53 files · ~58,506 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 16 file(s) not represented in the graph (top: .csv 7, (none) 4, .bat 3)

## Summary
- 768 nodes · 2156 edges · 35 communities (28 shown, 7 thin omitted)
- Extraction: 88% EXTRACTED · 12% INFERRED · 0% AMBIGUOUS · INFERRED: 262 edges (avg confidence: 0.92)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- Post ingest and normalization
- STIX 2.1 object building
- Pipeline orchestration and store sync
- REST API and graph serving
- Extraction and entity resolution
- Dataset loaders
- Graph stores and layer tests
- Window queries and overview
- TAXII 2.1 server
- Wallets, ledger and IoC feeds
- Ransomware.live adapter
- Dataset download and checksums
- Core entities and victim assignment
- Accessible front-end shell
- Refresh loop and status
- Atomic rebuild and swap
- Source adapter setup
- Windows launch scripts
- Docker updater service
- Docker service dependencies
- API container environment
- Neo4j container
- PostgreSQL container
- API and Redis containers
- Container health checks
- Actors page
- Docker volumes
- Elasticsearch container
- Kibana container
- Sources page
- Unix refresh script
- Unix start script
- Unix update script

## God Nodes (most connected - your core abstractions)
1. `Base` - 43 edges
2. `Victim` - 35 edges
3. `ingest()` - 33 edges
4. `build()` - 32 edges
5. `ActorRecord` - 31 edges
6. `Source` - 30 edges
7. `build()` - 27 edges
8. `Actor` - 24 edges
9. `resolve_actors()` - 24 edges
10. `Document` - 23 edges

## Surprising Connections (you probably didn't know these)
- `One polite live region` --rationale_for--> `App`  [EXTRACTED]
  docs/accessibility.md → frontend/js/core.js
- `Freshness status line` --shares_data_with--> `refresh_status()`  [EXTRACTED]
  frontend/index.html → backend/app/api.py
- `Freshness status line` --shares_data_with--> `meta()`  [EXTRACTED]
  frontend/index.html → backend/app/api.py
- `RansomLook` --references--> `pull_ransomlook_posts()`  [EXTRACTED]
  README.md → backend/app/live.py
- `Ransomware.live` --references--> `pull_ransomwarelive_posts()`  [EXTRACTED]
  README.md → backend/app/live.py

## Import Cycles
- None detected.

## Hyperedges (group relationships)
- **Live refresh flow** — backend_app_scheduler, backend_app_pipeline, backend_app_live, backend_app_api_refresh_status, frontend_index_freshness_line [EXTRACTED 1.00]
- **WCAG 2.2 AA conformance** — docs_accessibility_wcag_22_aa, frontend_js_core_app, frontend_js_charts_charts, frontend_js_timebar_timebar, frontend_index_theme_switch [EXTRACTED 1.00]
- **The four layers** — backend_app_opendata, backend_app_loaders, backend_app_stix_layer, backend_app_resolve, backend_app_graph, backend_app_api [EXTRACTED 1.00]

## Communities (35 total, 7 thin omitted)

### Community 0 - "Post ingest and normalization"
Cohesion: 0.06
Nodes (36): get_or_create_group(), get_or_create_source(), ingest(), main(), resume_date(), upsert_raw(), _utc(), pull_ransomlook_posts() (+28 more)

### Community 1 - "STIX 2.1 object building"
Cohesion: 0.08
Nodes (42): sources(), report_actors(), build(), Builder, _d(), save(), _tool_index(), Document (+34 more)

### Community 2 - "Pipeline orchestration and store sync"
Cohesion: 0.06
Nodes (26): v0.3 architecture and runbook (superseded), _env(), Settings, copy(), ensure(), _fit(), _brief(), build() (+18 more)

### Community 3 - "REST API and graph serving"
Cohesion: 0.07
Nodes (34): actor_profile(), actors(), actors_matrix(), actors_top(), cached(), claims(), countries(), coverage() (+26 more)

### Community 4 - "Extraction and entity resolution"
Cohesion: 0.07
Nodes (32): _b58decode(), _bech32_polymod(), classify(), keccak256(), normalize(), valid_base58check(), valid_bech32(), valid_eth() (+24 more)

### Community 5 - "Dataset loaders"
Cohesion: 0.10
Nodes (36): _h(), _add_report(), _adoc_tables(), _attack_id(), _attack_url(), _clear_records(), _clear_reports(), dataset_sha() (+28 more)

### Community 6 - "Graph stores and layer tests"
Cohesion: 0.08
Nodes (23): inwin(), CypherGraph, run(), _edge_dict(), _in_window(), _node_dict(), reconcile(), SqlGraph (+15 more)

### Community 7 - "Window queries and overview"
Cohesion: 0.12
Nodes (18): actor_matrix(), bucket(), buckets(), claims_list(), countries(), country_name(), coverage(), Data (+10 more)

### Community 8 - "TAXII 2.1 server"
Cohesion: 0.18
Nodes (19): StixMember, StixObject, collection_uuid(), unpack(), _accept(), api_root(), _coll_doc(), collection() (+11 more)

### Community 9 - "Wallets, ledger and IoC feeds"
Cohesion: 0.13
Nodes (14): _add_tx(), _add_wallet(), _prices(), pull_ransomlook_crypto(), pull_ransomwhere(), pull_threatfox(), refresh_ledger(), usd_on() (+6 more)

### Community 10 - "Ransomware.live adapter"
Cohesion: 0.14
Nodes (9): pull_ransomwarelive_posts(), RansomwareLiveAPI, _client(), s(), test_pull_ransomwarelive_ingests(), test_pull_ransomwarelive_is_skipped_without_key(), test_ransomwarelive_maps_to_post_shape_and_dedups(), test_ransomwarelive_walks_months_when_resuming_far_back() (+1 more)

### Community 11 - "Dataset download and checksums"
Cohesion: 0.14
Nodes (9): _attack_subset(), Dataset, Fetcher, is_ransomware_path(), main(), path_tokens(), refresh(), sha256_bytes() (+1 more)

### Community 12 - "Core entities and victim assignment"
Cohesion: 0.18
Nodes (8): Actor, ActorRecord, Group, Victim, resolve_victims(), save_actors(), assign_new_victims(), test_assign_new_victims_uses_last_resolution_or_provisional_actor()

### Community 13 - "Accessible front-end shell"
Cohesion: 0.12
Nodes (8): Combobox search, Skip to content link, Charts, App, render(), draw(), select(), Timebar

### Community 14 - "Refresh loop and status"
Cohesion: 0.15
Nodes (8): now_iso(), pull_posts(), run(), tick_full(), tick_posts(), Status, test_pull_posts_records_a_run_only_when_something_arrived(), test_status_file_is_written_atomically()

### Community 15 - "Atomic rebuild and swap"
Cohesion: 0.18
Nodes (7): copy_sqlite(), enable_wal(), full_refresh(), remove_sqlite(), sqlite_path(), test_full_refresh_failure_leaves_live_untouched(), test_full_refresh_swaps_the_rebuilt_copy_in_atomically()

### Community 17 - "Windows launch scripts"
Cohesion: 0.29
Nodes (8): Find-SystemPython(), Get-FreePort(), Get-VenvPython(), Invoke-Logged(), Resolve-Runtime(), Show-SetupHelp(), Test-AppImports(), Write-Log()

### Community 18 - "Docker updater service"
Cohesion: 0.20
Nodes (11): build, condition, context, dockerfile, api, updater, build, command (+3 more)

### Community 19 - "Docker service dependencies"
Cohesion: 0.22
Nodes (9): depends_on, elasticsearch, neo4j, postgres, redis, condition, condition, condition (+1 more)

### Community 20 - "API container environment"
Cohesion: 0.33
Nodes (9): environment, DATABASE_URL, ELASTIC_URL, NEO4J_PASSWORD, NEO4J_URI, NEO4J_USER, REDIS_URL, REFRESH_STATUS_PATH (+1 more)

### Community 21 - "Neo4j container"
Cohesion: 0.25
Nodes (8): NEO4J_AUTH, NEO4J_server_memory_heap_max__size, NEO4J_server_memory_pagecache_size, environment, image, ports, volumes, neo4j

### Community 22 - "PostgreSQL container"
Cohesion: 0.25
Nodes (8): POSTGRES_DB, POSTGRES_PASSWORD, POSTGRES_USER, environment, image, ports, volumes, postgres

### Community 23 - "API and Redis containers"
Cohesion: 0.29
Nodes (7): ports, volumes, image, ports, services, api, redis

### Community 24 - "Container health checks"
Cohesion: 0.47
Nodes (6): interval, retries, start_period, test, healthcheck, healthcheck

### Community 25 - "Actors page"
Cohesion: 0.53
Nodes (5): directory(), profile(), render(), showDoc(), TACTICS

### Community 26 - "Docker volumes"
Cohesion: 0.40
Nodes (4): volumes, esdata, neo4jdata, pgdata

### Community 27 - "Elasticsearch container"
Cohesion: 0.40
Nodes (5): environment, image, ports, volumes, elasticsearch

### Community 28 - "Kibana container"
Cohesion: 0.40
Nodes (5): depends_on, environment, image, ports, kibana

## Knowledge Gaps
- **11 isolated node(s):** `RansomWatch archive`, `RansomLook`, `mempool.space Bitcoin ledger`, `ThreatFox`, `MITRE ATT&CK` (+6 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 241 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **7 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Victim` connect `Core entities and victim assignment` to `Post ingest and normalization`, `STIX 2.1 object building`, `Pipeline orchestration and store sync`, `REST API and graph serving`, `Extraction and entity resolution`, `Dataset loaders`, `Window queries and overview`, `Wallets, ledger and IoC feeds`, `Ransomware.live adapter`?**
  _High betweenness centrality (0.055) - this node is a cross-community bridge._
- **Are the 9 inferred relationships involving `Base` (e.g. with `copy()` and `ensure()`) actually correct?**
  _`Base` has 9 INFERRED edges - model-reasoned connections that need verification._
- **What connects `RansomWatch archive`, `RansomLook`, `mempool.space Bitcoin ledger` to the rest of the system?**
  _11 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Post ingest and normalization` be split into smaller, more focused modules?**
  _Cohesion score 0.05974124809741248 - nodes in this community are weakly interconnected._
- **Why does `Two-tier live refresh` connect `Refresh loop and status` to `Core entities and victim assignment`?**
  _High betweenness centrality (0.050) - this node is a cross-community bridge._
- **Are the 18 inferred relationships involving `Victim` (e.g. with `ensure()` and `build()`) actually correct?**
  _`Victim` has 18 INFERRED edges - model-reasoned connections that need verification._
- **Should `STIX 2.1 object building` be split into smaller, more focused modules?**
  _Cohesion score 0.07544757033248081 - nodes in this community are weakly interconnected._