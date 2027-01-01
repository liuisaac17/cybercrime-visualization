"""Canonical relational model (PostgreSQL = system of record).

Layering:
  sources      -> where data came from (RansomLook, RansomWatch archive, ...)
  ingest_runs  -> one row per pull, so every fact is traceable to a run
  raw_records  -> immutable payloads exactly as received, keyed by sha256
  groups       -> threat actors (one row per actor, aliases kept separately)
  victims      -> one row per leak-site post, deduplicated by fingerprint
  sightings    -> which source saw which victim (many sources can agree)
  search_outbox-> rows waiting to be pushed to the search index (Elasticsearch)

Future cybercrime domains (phishing, DDoS, botnets, crypto wallets, CVEs)
get their own tables and join back through `groups` and `sources`.
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import urlsplit

from sqlalchemy import (
    JSON, BigInteger, Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint, func, Index,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, validates


class Base(DeclarativeBase):
    pass


def web_url(u: str | None) -> str | None:
    """`u` when it is an http(s) address with a host, else None: links that came from other people are stored only
    as web links ("javascript:" and "data:" run code when clicked)."""
    if not u or not u.strip().lower().startswith(("http://", "https://")):
        return None
    try:
        return u.strip() if urlsplit(u.strip()).hostname else None
    except ValueError:                        # e.g. an unclosed "[" where an IPv6 address should be
        return None


class Source(Base):
    __tablename__ = "sources"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)       # "ransomlook"
    kind: Mapped[str] = mapped_column(String(32))                     # "api" | "archive"
    base_url: Mapped[str | None] = mapped_column(String(255))
    license: Mapped[str | None] = mapped_column(String(64))
    title: Mapped[str | None] = mapped_column(String(200))
    layer: Mapped[str | None] = mapped_column(String(24))             # leak-site|text|ioc|ledger|knowledge
    loaded_sha256: Mapped[str | None] = mapped_column(String(64))     # dataset version last loaded


class IngestRun(Base):
    __tablename__ = "ingest_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="running")   # running|ok|failed
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    inserted: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    rejected: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class RawRecord(Base):
    __tablename__ = "raw_records"
    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    run_id: Mapped[int] = mapped_column(ForeignKey("ingest_runs.id"))
    payload: Mapped[dict] = mapped_column(JSON)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Group(Base):
    __tablename__ = "groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)      # normalized: "lockbit3"
    display_name: Mapped[str] = mapped_column(String(128))
    captcha: Mapped[bool | None] = mapped_column(Boolean)
    js_render: Mapped[bool | None] = mapped_column(Boolean)
    meta: Mapped[str | None] = mapped_column(Text)
    first_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    victims: Mapped[list["Victim"]] = relationship(back_populates="group")


class GroupAlias(Base):
    """Rebrands/aliases -> one actor (e.g. 'lockbit2', 'lockbit3' can roll up to family 'lockbit')."""
    __tablename__ = "group_aliases"
    alias: Mapped[str] = mapped_column(String(64), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"))
    family: Mapped[str | None] = mapped_column(String(64))


class Victim(Base):
    __tablename__ = "victims"
    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64), unique=True)   # sha256(group|norm_title|date)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"))
    title: Mapped[str] = mapped_column(String(512))
    norm_title: Mapped[str] = mapped_column(String(512), index=True)
    title_kind: Mapped[str] = mapped_column(String(16))                 # org | domain | ip | other
    website: Mapped[str | None] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text)
    country: Mapped[str | None] = mapped_column(String(2))              # enrichment, ISO-3166 alpha-2
    sector: Mapped[str | None] = mapped_column(String(64))              # normalized sector slug
    discovered: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    published: Mapped[str | None] = mapped_column(String(10))           # date the group says it posted
    delisted: Mapped[bool | None] = mapped_column(Boolean)
    # Filled by entity resolution (resolve.py); a rebuild recomputes them from scratch.
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)   # canonical actor
    claim_id: Mapped[int | None] = mapped_column(Integer, index=True)     # same claim across sources
    org_key: Mapped[str | None] = mapped_column(String(200), index=True)  # same organisation across actors
    group: Mapped[Group] = relationship(back_populates="victims")
    __table_args__ = (Index("ix_victims_group_discovered", "group_id", "discovered"),)


class Sighting(Base):
    __tablename__ = "sightings"
    victim_id: Mapped[int] = mapped_column(ForeignKey("victims.id"), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), primary_key=True)
    raw_sha256: Mapped[str] = mapped_column(ForeignKey("raw_records.sha256"))
    first_seen_run: Mapped[int] = mapped_column(ForeignKey("ingest_runs.id"))


class SearchOutbox(Base):
    """Transactional outbox: written in the SAME transaction as the victim row,
    so Postgres and Elasticsearch can never silently diverge — a crash leaves
    pending outbox rows that the sync worker retries."""
    __tablename__ = "search_outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(32))     # "victim"
    entity_id: Mapped[int] = mapped_column(Integer)
    op: Mapped[str] = mapped_column(String(8))          # upsert | delete
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


# ============================================================ layer 1: other source records
class Document(Base):
    """Unstructured text: news incident summaries, IoC report descriptions, leak-post descriptions."""
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    source_key: Mapped[str] = mapped_column(String(200))               # upstream id (cluster_id, report id...)
    kind: Mapped[str] = mapped_column(String(24))                      # incident-report | ioc-report | leak-post
    title: Mapped[str] = mapped_column(String(500))
    body: Mapped[str | None] = mapped_column(Text)
    published: Mapped[str | None] = mapped_column(String(10), index=True)
    url: Mapped[str | None] = mapped_column(String(2048))
    meta: Mapped[dict | None] = mapped_column(JSON)                     # source's own structured tags
    __table_args__ = (UniqueConstraint("source_id", "source_key"),)

    @validates("url")
    def _web_only(self, _key, value):
        return web_url(value)


class Extraction(Base):
    """One entity found in a document by the text extractor (extract.py)."""
    __tablename__ = "extractions"
    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)          # actor|cve|btc|eth|xmr|ipv4|domain|...
    value: Mapped[str] = mapped_column(String(300))                    # as written
    norm: Mapped[str] = mapped_column(String(300), index=True)         # normalized / resolved id
    start: Mapped[int] = mapped_column(Integer)
    end: Mapped[int] = mapped_column(Integer)
    valid: Mapped[bool] = mapped_column(Boolean, default=True)         # failed checksum / known example -> False
    note: Mapped[str | None] = mapped_column(String(200))


class Report(Base):
    """A malware-analysis IoC report (Talos, Unit 42, ESET...)."""
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    stix_id: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(400))
    published: Mapped[str | None] = mapped_column(String(10), index=True)
    url: Mapped[str | None] = mapped_column(String(2048))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))

    @validates("url")
    def _web_only(self, _key, value):
        return web_url(value)


class Indicator(Base):
    __tablename__ = "indicators"
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id"), index=True)
    stix_id: Mapped[str] = mapped_column(String(80), index=True)
    type: Mapped[str] = mapped_column(String(16), index=True)          # sha256|sha1|md5|domain|ipv4|url|email
    value: Mapped[str] = mapped_column(String(600), index=True)        # normalized (lowercase, refanged)
    context: Mapped[str | None] = mapped_column(Text)           # what the report says it is
    context_actor: Mapped[str | None] = mapped_column(String(80))      # actor named in that context, if any
    first_seen: Mapped[str | None] = mapped_column(String(10))
    __table_args__ = (UniqueConstraint("report_id", "type", "value"),)


class Wallet(Base):
    __tablename__ = "wallets"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    chain: Mapped[str] = mapped_column(String(16))                     # btc | eth | xmr
    address: Mapped[str] = mapped_column(String(120), index=True)
    family_raw: Mapped[str | None] = mapped_column(String(120))        # family/group as the source labels it
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)
    first_seen: Mapped[str | None] = mapped_column(String(10))
    note: Mapped[str | None] = mapped_column(String(300))
    __table_args__ = (UniqueConstraint("source_id", "chain", "address"),)


class WalletTx(Base):
    """A payment into a wallet, from a public ledger (Esplora/mempool.space) or Ransomwhere."""
    __tablename__ = "wallet_txs"
    id: Mapped[int] = mapped_column(primary_key=True)
    chain: Mapped[str] = mapped_column(String(16))
    address: Mapped[str] = mapped_column(String(120), index=True)
    txid: Mapped[str] = mapped_column(String(100))
    time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    amount: Mapped[float] = mapped_column()                            # native units received (BTC)
    usd: Mapped[float | None] = mapped_column()                        # at the day's close price
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    __table_args__ = (UniqueConstraint("chain", "address", "txid"),)


class Vulnerability(Base):
    __tablename__ = "vulnerabilities"
    cve: Mapped[str] = mapped_column(String(24), primary_key=True)
    vendor: Mapped[str | None] = mapped_column(String(120))
    product: Mapped[str | None] = mapped_column(String(500))
    name: Mapped[str | None] = mapped_column(String(300))
    kev_added: Mapped[str | None] = mapped_column(String(10))
    kev_ransomware: Mapped[str | None] = mapped_column(String(16))     # Known | Unknown (CISA's flag)


class ActorRecord(Base):
    """Anything that names an actor, before resolution: leak-site group slugs, ATT&CK groups and
    software, MISP families, tool/vulnerability-matrix profiles, names found in reports."""
    __tablename__ = "actor_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    source_key: Mapped[str] = mapped_column(String(200))
    record_kind: Mapped[str] = mapped_column(String(24))   # leak-site|attack-group|attack-malware|misp-family|matrix-profile|mention
    name: Mapped[str] = mapped_column(String(200))
    aliases: Mapped[list | None] = mapped_column(JSON)
    description: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(2048))
    stix_id: Mapped[str | None] = mapped_column(String(80))
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)   # filled by resolution
    __table_args__ = (UniqueConstraint("source_id", "source_key"),)

    @validates("url")
    def _web_only(self, _key, value):
        return web_url(value)


class ActorFact(Base):
    """A typed fact about an actor record: uses tool X, exploits CVE Y, uses technique Z."""
    __tablename__ = "actor_facts"
    id: Mapped[int] = mapped_column(primary_key=True)
    record_id: Mapped[int] = mapped_column(ForeignKey("actor_records.id"), index=True)
    fact: Mapped[str] = mapped_column(String(16))                      # tool | cve | technique | malware | group
    value: Mapped[str] = mapped_column(String(200))                    # tool name, CVE id, T-id, stix id
    label: Mapped[str | None] = mapped_column(String(300))
    category: Mapped[str | None] = mapped_column(String(80))           # tool category, tactic, vendor
    ref_url: Mapped[str | None] = mapped_column(String(2048))
    ref_date: Mapped[str | None] = mapped_column(String(10))

    @validates("ref_url")
    def _web_only(self, _key, value):
        return web_url(value)


# ============================================================ layer 2: STIX 2.1
class StixObject(Base):
    """Every record above, standardized to STIX 2.1. TAXII serves straight from this table."""
    __tablename__ = "stix_objects"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    type: Mapped[str] = mapped_column(String(40), index=True)
    modified: Mapped[str] = mapped_column(String(30))
    added: Mapped[str] = mapped_column(String(30), index=True)          # when this version entered the store
    sha256: Mapped[str] = mapped_column(String(64))                     # content hash -> new version on change
    body: Mapped[bytes] = mapped_column(LargeBinary)                    # the STIX JSON, zlib-compressed


class StixMember(Base):
    """TAXII collection membership: one object (a location, a CVE) can belong to several collections."""
    __tablename__ = "stix_members"
    collection: Mapped[str] = mapped_column(String(48), primary_key=True)
    object_id: Mapped[str] = mapped_column(String(80), primary_key=True)


# ============================================================ layer 3: resolution + graph
class Actor(Base):
    __tablename__ = "actors"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)        # "actor:lockbit3"
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(24))      # ransomware (operation/brand) | threat-group | malware
    aliases: Mapped[list | None] = mapped_column(JSON)
    family: Mapped[str | None] = mapped_column(String(80))
    review: Mapped[str | None] = mapped_column(String(300))             # why a person should check this cluster


class ErLink(Base):
    """One resolution decision, with the evidence behind it. Also exported as STIX duplicate-of."""
    __tablename__ = "er_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)          # actor | claim | org | indicator | wallet
    a: Mapped[str] = mapped_column(String(200))
    b: Mapped[str] = mapped_column(String(200))
    a_label: Mapped[str | None] = mapped_column(String(300))
    b_label: Mapped[str | None] = mapped_column(String(300))
    method: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[int] = mapped_column(Integer, index=True)       # 0-100, STIX confidence scale
    evidence: Mapped[str | None] = mapped_column(Text)


class KgNode(Base):
    __tablename__ = "kg_nodes"
    id: Mapped[str] = mapped_column(String(220), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)
    label: Mapped[str] = mapped_column(String(300), index=True)
    first_seen: Mapped[str | None] = mapped_column(String(10))
    last_seen: Mapped[str | None] = mapped_column(String(10))
    props: Mapped[dict | None] = mapped_column(JSON)
    stix_ids: Mapped[list | None] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))


class KgEdge(Base):
    __tablename__ = "kg_edges"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)        # sha of src|type|dst
    src: Mapped[str] = mapped_column(String(220), index=True)
    dst: Mapped[str] = mapped_column(String(220), index=True)
    type: Mapped[str] = mapped_column(String(24), index=True)
    first_seen: Mapped[str | None] = mapped_column(String(10), index=True)
    last_seen: Mapped[str | None] = mapped_column(String(10))
    weight: Mapped[int] = mapped_column(Integer, default=1)
    confidence: Mapped[int | None] = mapped_column(Integer)
    sources: Mapped[list | None] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))


class GraphOutbox(Base):
    """Changes to kg_nodes/kg_edges waiting to be applied to Neo4j (same pattern as search_outbox)."""
    __tablename__ = "graph_outbox"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(8))                      # node | edge
    key: Mapped[str] = mapped_column(String(220))
    op: Mapped[str] = mapped_column(String(8))                          # upsert | delete
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


class PipelineRun(Base):
    __tablename__ = "pipeline_runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    stage: Mapped[str] = mapped_column(String(24))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(12), default="running")
    stats: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)


# ============================================================ news & web: feeds, articles, story clusters
class FeedState(Base):
    """One row per configured web feed (data/news_feeds.json): conditional-GET validators and the last result, so a
    refresh re-downloads only what changed and the Sources page can say which feeds work."""
    __tablename__ = "feed_state"
    feed_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    etag: Mapped[str | None] = mapped_column(String(300))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    last_fetch: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_ok: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str | None] = mapped_column(String(16))           # ok | not-modified | failed | skipped
    error: Mapped[str | None] = mapped_column(Text)
    items: Mapped[int] = mapped_column(Integer, default=0)            # entries in the last response
    kept: Mapped[int] = mapped_column(Integer, default=0)             # of those, about cybercrime
    inserted: Mapped[int] = mapped_column(Integer, default=0)         # of those, new
    total: Mapped[int] = mapped_column(Integer, default=0)            # documents from this feed, all time


class StoryCluster(Base):
    """One story: every article, blog post, social post and ThreatCluster digest about the same event, grouped by
    stories.py. Rebuilt from documents each time (deterministic); ids stay stable while the earliest member does."""
    __tablename__ = "story_clusters"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)              # "story:<12 hex>"
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str | None] = mapped_column(Text)
    first_seen: Mapped[str | None] = mapped_column(String(10), index=True)
    last_seen: Mapped[str | None] = mapped_column(String(10), index=True)
    docs: Mapped[int] = mapped_column(Integer, default=0)
    outlets: Mapped[int] = mapped_column(Integer, default=0)
    score: Mapped[float] = mapped_column(default=0.0)
    lead_doc_id: Mapped[int | None] = mapped_column(Integer)
    primary: Mapped[str | None] = mapped_column(String(24), index=True)        # main category (taxonomy.py)
    kinds: Mapped[dict | None] = mapped_column(JSON)                           # source type -> documents
    categories: Mapped[list | None] = mapped_column(JSON)
    actors: Mapped[list | None] = mapped_column(JSON)                          # actor ids, most mentioned first
    cves: Mapped[list | None] = mapped_column(JSON)
    countries: Mapped[list | None] = mapped_column(JSON)
    outlet_names: Mapped[list | None] = mapped_column(JSON)


class StoryMember(Base):
    __tablename__ = "story_members"
    document_id: Mapped[int] = mapped_column(Integer, primary_key=True)       # a document is in exactly one story
    story_id: Mapped[str] = mapped_column(String(40), index=True)
    similarity: Mapped[float] = mapped_column(default=1.0)                     # to the story when it joined (1 = founder)


# ---------------------------------------------------------------- crime statistics (crimedata.py)
# Official and community datasets beyond leak-site claims: breach reports, complaint statistics, phishing sightings and
# coded incidents. Each table is reloaded whole from data/raw/<dataset>/ (SOURCE.json records where it came from).
# `families` / `family` use crimedata.FAMILIES: ransomware, phishing, data-breach, identity-theft, harassment, dos,
# extortion, malware, fraud, exploitation, insider.

class HealthBreach(Base):
    """A breach of unsecured protected health information affecting 500+ people, as reported to HHS OCR
    (https://ocrportal.hhs.gov/ocr/breach). One row per report; the portal lists open cases and an archive."""
    __tablename__ = "crime_health_breaches"
    id: Mapped[int] = mapped_column(primary_key=True)
    entity: Mapped[str] = mapped_column(String(300))                   # name of covered entity
    state: Mapped[str | None] = mapped_column(String(2), index=True)
    entity_type: Mapped[str | None] = mapped_column(String(60))        # Healthcare Provider | Health Plan | Business Associate | ...
    individuals: Mapped[int | None] = mapped_column(BigInteger)
    submitted: Mapped[str | None] = mapped_column(String(10), index=True)   # YYYY-MM-DD
    breach_type: Mapped[str | None] = mapped_column(String(120))       # as published, e.g. "Hacking/IT Incident"
    location: Mapped[str | None] = mapped_column(String(200))          # e.g. "Email, Network Server"
    business_associate: Mapped[bool | None] = mapped_column(Boolean)   # "Business Associate Present"
    description: Mapped[str | None] = mapped_column(Text)              # OCR's web description (archive only)
    status: Mapped[str] = mapped_column(String(20))                    # under-investigation | archive
    mentions: Mapped[list | None] = mapped_column(JSON)                # families named in the description (keyword match)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class CredentialBreach(Base):
    """A breach loaded into Have I Been Pwned (https://haveibeenpwned.com/api/v3/breaches, CC BY 4.0)."""
    __tablename__ = "crime_credential_breaches"
    name: Mapped[str] = mapped_column(String(120), primary_key=True)   # HIBP's stable name
    title: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str | None] = mapped_column(String(200))
    breach_date: Mapped[str | None] = mapped_column(String(10), index=True)
    added_date: Mapped[str | None] = mapped_column(String(10))
    pwn_count: Mapped[int] = mapped_column(BigInteger, default=0)      # accounts
    data_classes: Mapped[list | None] = mapped_column(JSON)
    description: Mapped[str | None] = mapped_column(Text)              # plain text (HIBP's HTML stripped)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    is_fabricated: Mapped[bool] = mapped_column(Boolean, default=False)
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    is_spam_list: Mapped[bool] = mapped_column(Boolean, default=False)
    is_malware: Mapped[bool] = mapped_column(Boolean, default=False)
    is_stealer_log: Mapped[bool] = mapped_column(Boolean, default=False)
    is_retired: Mapped[bool] = mapped_column(Boolean, default=False)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class ComplaintStat(Base):
    """FBI IC3 annual report figures: complaints and reported losses per crime type and year, as printed in the
    reports' three-year comparison tables. Crime types keep the report's own names (they changed over the years)."""
    __tablename__ = "crime_complaint_stats"
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer, index=True)
    crime_type: Mapped[str] = mapped_column(String(80))
    family: Mapped[str | None] = mapped_column(String(24), index=True)
    complaints: Mapped[int | None] = mapped_column(Integer)
    losses_usd: Mapped[int | None] = mapped_column(BigInteger)
    reports: Mapped[list | None] = mapped_column(JSON)                 # report years that print this figure (all agree)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    __table_args__ = (UniqueConstraint("year", "crime_type"),)


class PhishingMonthly(Base):
    """Phishing URLs confirmed by JPCERT/CC (https://github.com/JPCERTCC/phishurl-list), counted per month and
    spoofed brand. Only counts are stored, not the URLs."""
    __tablename__ = "crime_phishing_monthly"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)          # YYYY-MM
    brand: Mapped[str] = mapped_column(String(120))                    # JPCERT's description ("Apple ID", ...)
    urls: Mapped[int] = mapped_column(Integer, default=0)
    hosts: Mapped[int] = mapped_column(Integer, default=0)             # distinct host names among those URLs
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    __table_args__ = (UniqueConstraint("month", "brand"),)


class CodedIncident(Base):
    """A publicly reported security incident coded in VERIS by the VERIS Community Database
    (https://github.com/vz-risk/VCDB). Not a random sample: healthcare and 'priority' incidents were selected on
    purpose (sub_source = phidbr | priority)."""
    __tablename__ = "crime_incidents"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)      # VCDB incident_id
    year: Mapped[int | None] = mapped_column(Integer, index=True)
    month: Mapped[int | None] = mapped_column(Integer)
    country: Mapped[str | None] = mapped_column(String(2), index=True) # victim country, ISO 3166-1 alpha-2
    industry: Mapped[str | None] = mapped_column(String(80))           # NAICS sector label
    actors: Mapped[list | None] = mapped_column(JSON)                  # External | Internal | Partner
    actions: Mapped[list | None] = mapped_column(JSON)                 # Hacking | Malware | Social | Misuse | Physical | Error | Environmental
    varieties: Mapped[list | None] = mapped_column(JSON)               # e.g. "DoS", "Phishing", "Ransomware", "Use of stolen creds"
    families: Mapped[list | None] = mapped_column(JSON)
    records: Mapped[int | None] = mapped_column(BigInteger)            # records exposed, when known
    summary: Mapped[str | None] = mapped_column(Text)
    reference: Mapped[str | None] = mapped_column(String(500))         # first public source URL
    sub_source: Mapped[str | None] = mapped_column(String(30))
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class StateBreach(Base):
    """A data breach notice filed with a US state attorney general. Washington State publishes its notices as open
    data with the attack type (https://data.wa.gov/d/sb4j-ca4h). Only notices affecting 500+ residents are filed."""
    __tablename__ = "crime_state_breaches"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)      # "<state>:<source id>"
    state: Mapped[str] = mapped_column(String(2), index=True)
    organization: Mapped[str] = mapped_column(String(300))
    submitted: Mapped[str | None] = mapped_column(String(10), index=True)   # notice filed (YYYY-MM-DD)
    aware: Mapped[str | None] = mapped_column(String(10))              # organisation became aware
    started: Mapped[str | None] = mapped_column(String(10))            # breach began
    ended: Mapped[str | None] = mapped_column(String(10))
    cause: Mapped[str | None] = mapped_column(String(60))              # Cyberattack | Unauthorized Access | Theft or Mistake
    attack_type: Mapped[str | None] = mapped_column(String(60))        # Ransomware | Malware | Phishing | Skimmers | Other | Unclear/unknown
    residents: Mapped[int | None] = mapped_column(BigInteger)          # state residents affected
    industry: Mapped[str | None] = mapped_column(String(80))
    days_to_identify: Mapped[int | None] = mapped_column(Integer)
    days_to_notify: Mapped[int | None] = mapped_column(Integer)
    families: Mapped[list | None] = mapped_column(JSON)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class SecDisclosure(Base):
    """A Form 8-K (or 8-K/A) filed under Item 1.05 'Material Cybersecurity Incidents' (required since 18 Dec 2023),
    found with SEC EDGAR full-text search."""
    __tablename__ = "crime_sec_disclosures"
    accession: Mapped[str] = mapped_column(String(30), primary_key=True)   # EDGAR accession number (adsh)
    company: Mapped[str] = mapped_column(String(300))
    ticker: Mapped[str | None] = mapped_column(String(20))
    cik: Mapped[str | None] = mapped_column(String(12), index=True)
    form: Mapped[str] = mapped_column(String(12))                      # 8-K | 8-K/A
    filed: Mapped[str] = mapped_column(String(10), index=True)
    items: Mapped[list | None] = mapped_column(JSON)                   # all items in the filing, e.g. ["1.05", "9.01"]
    url: Mapped[str] = mapped_column(String(400))                      # the filing document on sec.gov
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)   # leak-site actor naming the same company, if matched
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class Sanction(Base):
    """A person or entity on the US Treasury OFAC SDN list under a cyber-related programme (CYBER2/CYBER3/CYBER4)."""
    __tablename__ = "crime_sanctions"
    uid: Mapped[int] = mapped_column(Integer, primary_key=True)        # OFAC entity number
    name: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str | None] = mapped_column(String(20))               # individual | entity | vessel | aircraft
    programs: Mapped[list | None] = mapped_column(JSON)                # every programme tag, e.g. ["CYBER2", "RUSSIA-EO14024"]
    aliases: Mapped[list | None] = mapped_column(JSON)
    linked_to: Mapped[list | None] = mapped_column(JSON)               # "Linked To:" names in OFAC's remarks
    crypto_addresses: Mapped[list | None] = mapped_column(JSON)        # [{"currency": "XBT", "address": "..."}]
    countries: Mapped[list | None] = mapped_column(JSON)               # nationality / citizenship / address countries
    remarks: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)   # dashboard actor this designation names, if matched
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class CryptoHack(Base):
    """A hack or exploit of a crypto protocol, bridge or exchange, from DeFiLlama's hacks dataset
    (https://defillama.com/hacks, API https://api.llama.fi/hacks)."""
    __tablename__ = "crime_crypto_hacks"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)      # "<date>:<slug of name>"
    date: Mapped[str] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(200))
    classification: Mapped[str | None] = mapped_column(String(80))     # e.g. Access Control, Key Compromise
    technique: Mapped[str | None] = mapped_column(String(120))
    amount_usd: Mapped[float | None] = mapped_column()
    returned_usd: Mapped[float | None] = mapped_column()
    chains: Mapped[list | None] = mapped_column(JSON)
    bridge: Mapped[bool] = mapped_column(Boolean, default=False)
    target_type: Mapped[str | None] = mapped_column(String(60))
    reference: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)   # e.g. Lazarus, when the description names a known actor
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class PoliticalIncident(Base):
    """A politically relevant cyber incident coded by the European Repository of Cyber Incidents (EuRepoC, Global
    Dataset 1.3, CC BY-NC 4.0): state-linked operations, hacktivism, DDoS and disruptive attacks."""
    __tablename__ = "crime_political_incidents"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)      # EuRepoC incident id
    name: Mapped[str] = mapped_column(String(400))
    start_date: Mapped[str | None] = mapped_column(String(10), index=True)
    end_date: Mapped[str | None] = mapped_column(String(10))
    incident_types: Mapped[list | None] = mapped_column(JSON)          # e.g. ["DDoS", "Data theft", "Ransomware"]
    receiver_countries: Mapped[list | None] = mapped_column(JSON)      # ISO2 where known
    receiver_categories: Mapped[list | None] = mapped_column(JSON)     # e.g. ["Critical infrastructure", "State institutions"]
    initiator_countries: Mapped[list | None] = mapped_column(JSON)     # attributed country (ISO2), as coded
    initiator_categories: Mapped[list | None] = mapped_column(JSON)    # e.g. ["State", "Non-state-group"]
    attributed: Mapped[bool | None] = mapped_column(Boolean)
    families: Mapped[list | None] = mapped_column(JSON)
    description: Mapped[str | None] = mapped_column(Text)
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class FraudReportStat(Base):
    """Monthly counts of fraud and cybercrime reports to the Canadian Anti-Fraud Centre (open.canada.ca, Open
    Government Licence - Canada), aggregated from the per-report open data. No report-level rows are stored."""
    __tablename__ = "crime_fraud_reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    month: Mapped[str] = mapped_column(String(7), index=True)          # YYYY-MM
    category: Mapped[str] = mapped_column(String(80))                  # e.g. Identity Fraud, Phishing, Extortion
    family: Mapped[str | None] = mapped_column(String(24), index=True)
    method: Mapped[str] = mapped_column(String(60))                    # solicitation method, e.g. Email, Text message
    region: Mapped[str] = mapped_column(String(60))                    # Canadian province/territory, or "Outside Canada"
    complaint_type: Mapped[str] = mapped_column(String(20))            # Victim | Attempt | Other
    reports: Mapped[int] = mapped_column(Integer, default=0)
    victims: Mapped[int] = mapped_column(Integer, default=0)
    loss_cad: Mapped[float] = mapped_column(default=0.0)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))
    __table_args__ = (UniqueConstraint("month", "category", "method", "region", "complaint_type"),)


class Epss(Base):
    """FIRST EPSS (Exploit Prediction Scoring System): the modelled probability that a CVE is exploited in the next 30
    days, and its percentile among all scored CVEs. Only CVEs the dashboard already shows (the KEV catalogue and the
    actor profiles) are kept. https://www.first.org/epss"""
    __tablename__ = "crime_epss"
    cve: Mapped[str] = mapped_column(String(24), primary_key=True)
    epss: Mapped[float] = mapped_column(Float)                         # probability, 0..1
    percentile: Mapped[float] = mapped_column(Float)                   # 0..1
    score_date: Mapped[str | None] = mapped_column(String(10))         # the day the scores were computed (YYYY-MM-DD)
    model_version: Mapped[str | None] = mapped_column(String(24))      # e.g. v2026.06.15
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class Advisory(Base):
    """A CISA #StopRansomware joint cybersecurity advisory (code AAYY-NNNx). `actor_ids` are the dashboard actors the
    advisory's title or alias names match exactly (resolve.name_keys), never a guess; unmatched advisories are kept."""
    __tablename__ = "crime_advisories"
    code: Mapped[str] = mapped_column(String(12), primary_key=True)    # AA22-152A
    title: Mapped[str] = mapped_column(String(300))
    released: Mapped[str] = mapped_column(String(10), index=True)
    updated: Mapped[str | None] = mapped_column(String(10))            # last revised
    url: Mapped[str] = mapped_column(String(400))
    stix_url: Mapped[str | None] = mapped_column(String(400))
    actor_ids: Mapped[list | None] = mapped_column(JSON)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class CaBreach(Base):
    """A data breach notice filed with the California Attorney General (organisation, breach dates, date reported). The
    list has no attack type, no count of residents and no id, so it sits beside the Washington table rather than in it.
    `id` is a hash of the row (with a counter for identical rows)."""
    __tablename__ = "crime_ca_breaches"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)      # "CA:<hash>"
    organization: Mapped[str] = mapped_column(String(300))
    submitted: Mapped[str | None] = mapped_column(String(10), index=True)   # Reported Date (YYYY-MM-DD)
    breach_dates: Mapped[str | None] = mapped_column(String(400))      # the field as published, e.g. "10/05/2026, 10/12/2026"
    started: Mapped[str | None] = mapped_column(String(10))            # earliest date listed
    ended: Mapped[str | None] = mapped_column(String(10))              # latest date listed, when more than one
    families: Mapped[list | None] = mapped_column(JSON)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"))


class OrgMatch(Base):
    """A POSSIBLE match between an official breach record (HHS OCR, a state AG notice, an SEC 8-K Item 1.05 filing)
    and a leak-site claim naming the same organisation: same resolver org_key (resolve.org_compact) and dates close
    together. A lead to check, not a confirmation: names collide, and leak sites post claims."""
    __tablename__ = "crime_org_matches"
    id: Mapped[int] = mapped_column(primary_key=True)
    dataset: Mapped[str] = mapped_column(String(40), index=True)       # hhs-ocr-breaches | wa-ag-breaches | sec-8k-105
    record_ref: Mapped[str] = mapped_column(String(80))                # HealthBreach.id / StateBreach.id / SecDisclosure.accession
    record_name: Mapped[str] = mapped_column(String(300))
    record_date: Mapped[str | None] = mapped_column(String(10))
    victim_id: Mapped[int] = mapped_column(ForeignKey("victims.id"), index=True)
    victim_title: Mapped[str] = mapped_column(String(512))
    claim_date: Mapped[str | None] = mapped_column(String(10))
    actor_id: Mapped[str | None] = mapped_column(String(80), index=True)
    org_key: Mapped[str] = mapped_column(String(200), index=True)
    days_apart: Mapped[int | None] = mapped_column(Integer)            # claim date minus record date

