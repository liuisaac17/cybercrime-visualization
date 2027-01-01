"""Ingest pipeline: source -> raw_records -> validate/normalize -> victims (+ outbox) in Postgres.

Usage:
  python -m app.ingest ransomwatch --posts posts.json --groups groups.json
  python -m app.ingest ransomlook --since 2025-06-01
  python -m app.ingest ransomlook --since auto      # resume from the newest post already stored
"""
from __future__ import annotations

import argparse
import logging
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from .config import settings
from .models import Base, Group, GroupAlias, IngestRun, RawRecord, SearchOutbox, Sighting, Source, Victim
from .normalize import FAMILIES, Rejected, normalize_country, normalize_post, normalize_sector, raw_sha256, slugify_group
from .redact import redact
from .sources import RansomLookAPI, RansomWatchArchive, SourceAdapter

log = logging.getLogger("ingest")


def _utc(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; PostgreSQL returns aware ones. Compare everything as aware UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def get_or_create_source(s: Session, adapter: SourceAdapter) -> Source:
    src = s.scalar(select(Source).where(Source.name == adapter.info.name))
    if not src:
        i = adapter.info
        src = Source(name=i.name, kind=i.kind, base_url=i.base_url, license=i.license)
        s.add(src); s.flush()
    return src


def get_or_create_group(s: Session, cache: dict[str, Group], slug: str) -> Group:
    if slug in cache:
        return cache[slug]
    g = s.scalar(select(Group).where(Group.slug == slug))
    if not g:
        g = Group(slug=slug, display_name=slug)
        s.add(g); s.flush()
        s.add(GroupAlias(alias=slug, group_id=g.id, family=FAMILIES.get(slug)))
    cache[slug] = g
    return g


def upsert_raw(s: Session, sha: str, source_id: int, run_id: int, payload: dict) -> None:
    if s.bind.dialect.name == "postgresql":
        s.execute(pg_insert(RawRecord).values(sha256=sha, source_id=source_id, run_id=run_id, payload=payload)
                  .on_conflict_do_nothing(index_elements=["sha256"]))
    elif not s.get(RawRecord, sha):
        s.add(RawRecord(sha256=sha, source_id=source_id, run_id=run_id, payload=payload))


def ingest(session: Session, adapter: SourceAdapter, batch: int = 1000) -> IngestRun:
    src = get_or_create_source(session, adapter)
    run = IngestRun(source_id=src.id); session.add(run); session.commit()
    groups: dict[str, Group] = {}
    reasons: Counter[str] = Counter()
    # Preload what's already stored: one query instead of one per post.
    seen_fp: dict[str, int] = dict(session.execute(select(Victim.fingerprint, Victim.id)).all())
    have_sighting: set[int] = set(session.scalars(select(Sighting.victim_id).where(Sighting.source_id == src.id)))
    try:
        for g in adapter.fetch_groups():
            grp = get_or_create_group(session, groups, slugify_group(g.get("name", "")))
            grp.captcha = g.get("captcha", grp.captcha)
            grp.js_render = g.get("javascript_render", grp.js_render)
            grp.meta = g.get("meta") or grp.meta
        for n, raw in enumerate(adapter.fetch_posts(), 1):
            run.fetched += 1
            sha = raw_sha256(raw)
            upsert_raw(session, sha, src.id, run.id, raw)
            try:
                p = normalize_post(raw)
            except Rejected as e:
                run.rejected += 1; reasons[str(e).split(":")[0]] += 1
                continue
            vid = seen_fp.get(p.fingerprint)
            if vid:
                run.duplicates += 1
                if raw.get("country") or raw.get("sector"):      # a later source may add enrichment
                    v = session.get(Victim, vid)
                    v.country = v.country or normalize_country(raw.get("country"))
                    v.sector = v.sector or normalize_sector(raw.get("sector"))
            else:
                grp = get_or_create_group(session, groups, p.group_slug)
                v = Victim(fingerprint=p.fingerprint, group_id=grp.id, title=p.title, norm_title=p.norm_title,
                           title_kind="headline" if raw.get("is_headline_style") else p.title_kind,
                           website=p.website, description=p.description, discovered=p.discovered,
                           country=normalize_country(raw.get("country")), sector=normalize_sector(raw.get("sector")),
                           published=(str(raw.get("published"))[:10] if raw.get("published") else None),
                           delisted=raw.get("delisted"))
                session.add(v); session.flush()
                vid = v.id
                # Same transaction as the victim row => outbox and DB can't disagree.
                session.add(SearchOutbox(entity="victim", entity_id=vid, op="upsert"))
                run.inserted += 1
                grp.first_seen = min(filter(None, [_utc(grp.first_seen), p.discovered]))
                grp.last_seen = max(filter(None, [_utc(grp.last_seen), p.discovered]))
            seen_fp[p.fingerprint] = vid
            if vid not in have_sighting:
                have_sighting.add(vid)
                session.add(Sighting(victim_id=vid, source_id=src.id, raw_sha256=sha, first_seen_run=run.id))
            if n % batch == 0:
                session.commit()
        run.status = "ok"
    except Exception as e:  # keep partial progress, record failure
        session.rollback()
        run = session.merge(run); run.status, run.error = "failed", redact(repr(e))[:2000]     # redact, then cut
        log.error("ingest from %s failed: %r", getattr(getattr(adapter, "info", None), "name", "source"), e)
        log.debug("traceback", exc_info=True)
    run.finished_at = datetime.now(timezone.utc)
    if reasons:
        log.info("rejections: %s", dict(reasons))
    session.commit()
    return run


def resume_date(s: Session, source_name: str) -> date:
    """Newest post already stored from this source (minus 2 days of overlap; dedup absorbs repeats).
    If the source has never run, start on the day of the newest post from any source. Victims that two
    crawlers first saw on different days are matched later by entity resolution (resolve.py)."""
    last_src = s.scalar(select(func.max(Victim.discovered)).join(Sighting, Sighting.victim_id == Victim.id)
                        .join(Source, Source.id == Sighting.source_id).where(Source.name == source_name))
    if last_src:
        return (_utc(last_src) - timedelta(days=2)).date()
    last_any = s.scalar(select(func.max(Victim.discovered)))
    return _utc(last_any).date() if last_any else date(2022, 1, 1)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="src", required=True)
    a = sub.add_parser("ransomwatch"); a.add_argument("--posts", type=Path, required=True); a.add_argument("--groups", type=Path)
    b = sub.add_parser("ransomlook", help="pull RansomLook posts; with --since 2020-01-01 --until before-its-data it backfills history")
    b.add_argument("--since", required=True, help="YYYY-MM-DD or 'auto'")
    b.add_argument("--until", help="YYYY-MM-DD (default today); 'existing' = the day before RansomLook's oldest stored post")
    b.add_argument("--delay", type=float, default=2.0, help="seconds between monthly requests (default 2)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        if args.src == "ransomwatch":
            adapter = RansomWatchArchive(args.posts, args.groups)
        else:
            since = resume_date(s, "ransomlook") if args.since == "auto" else date.fromisoformat(args.since)
            until = None
            if args.until == "existing":
                oldest = s.scalar(select(func.min(Victim.discovered)).join(Sighting, Sighting.victim_id == Victim.id)
                                  .join(Source, Source.id == Sighting.source_id).where(Source.name == "ransomlook"))
                until = (_utc(oldest) - timedelta(days=1)).date() if oldest else None
            elif args.until:
                until = date.fromisoformat(args.until)
            log.info("pulling RansomLook posts from %s to %s", since, until or "today")
            adapter = RansomLookAPI(since=since, until=until, delay=args.delay)
        run = ingest(s, adapter)
        log.info("run %s %s fetched=%s inserted=%s dup=%s rejected=%s",
                 run.id, run.status, run.fetched, run.inserted, run.duplicates, run.rejected)
        if run.status != "ok":
            raise SystemExit(f"ingest failed: {run.error}")


if __name__ == "__main__":
    main()
