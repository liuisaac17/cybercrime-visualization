"""How Postgres (system of record) and Elasticsearch (search/analytics copy) talk
and verify each other.

  1. SYNC   — outbox worker: reads pending search_outbox rows, bulk-pushes the
              current Postgres row to ES, marks the outbox row processed.
              Idempotent (ES doc _id = victim.id), so retries are safe.
  2. VERIFY — reconciliation: compares per-day doc counts in both stores; for
              any day that disagrees, diffs the id sets and repairs (re-enqueue
              missing, delete orphans). Run on a schedule (e.g. hourly).

Usage:
  python -m app.search_sync sync
  python -m app.search_sync reconcile --since 2024-01-01
"""
from __future__ import annotations

import argparse
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Iterable, Protocol

from sqlalchemy import Date, cast, create_engine, func, select
from sqlalchemy.orm import Session

from .redact import redact
from .config import settings
from .models import Group, SearchOutbox, Victim

log = logging.getLogger("search_sync")

INDEX_MAPPING = {
    "mappings": {"properties": {
        "title": {"type": "text", "fields": {"raw": {"type": "keyword"}}},
        "norm_title": {"type": "keyword"},
        "title_kind": {"type": "keyword"},
        "group": {"type": "keyword"},
        "website": {"type": "keyword"},
        "description": {"type": "text"},
        "country": {"type": "keyword"},
        "sector": {"type": "keyword"},
        "discovered": {"type": "date"},
    }}
}


class SearchIndex(Protocol):
    def bulk_upsert(self, docs: list[dict]) -> None: ...
    def delete(self, ids: Iterable[int]) -> None: ...
    def count_by_day(self, since: date) -> dict[date, int]: ...
    def ids_for_day(self, day: date) -> set[int]: ...


class ElasticIndex:
    def __init__(self, url: str = settings.elastic_url, index: str = settings.elastic_index):
        from elasticsearch import Elasticsearch, helpers
        self.es, self.helpers, self.index = Elasticsearch(url), helpers, index
        if not self.es.indices.exists(index=index):
            self.es.indices.create(index=index, **INDEX_MAPPING)

    def bulk_upsert(self, docs: list[dict]) -> None:
        self.helpers.bulk(self.es, ({"_index": self.index, "_id": d["id"], "_source": d} for d in docs), refresh=False)

    def delete(self, ids: Iterable[int]) -> None:
        self.helpers.bulk(self.es, ({"_op_type": "delete", "_index": self.index, "_id": i} for i in ids),
                          raise_on_error=False)

    def count_by_day(self, since: date) -> dict[date, int]:
        self.es.indices.refresh(index=self.index)
        r = self.es.search(index=self.index, size=0, query={"range": {"discovered": {"gte": since.isoformat()}}},
                           aggs={"d": {"date_histogram": {"field": "discovered", "calendar_interval": "day",
                                                          "min_doc_count": 1}}})
        return {date.fromisoformat(b["key_as_string"][:10]): b["doc_count"] for b in r["aggregations"]["d"]["buckets"]}

    def ids_for_day(self, day: date) -> set[int]:
        q = {"range": {"discovered": {"gte": day.isoformat(), "lt": day.isoformat() + "||+1d"}}}
        return {int(h["_id"]) for h in self.helpers.scan(self.es, index=self.index, query={"query": q}, _source=False)}


class InMemoryIndex:
    """Stand-in for tests and for running without Elasticsearch."""
    def __init__(self):
        self.docs: dict[int, dict] = {}

    def bulk_upsert(self, docs):
        for d in docs:
            self.docs[d["id"]] = d

    def delete(self, ids):
        for i in ids:
            self.docs.pop(i, None)

    def count_by_day(self, since):
        out: dict[date, int] = {}
        for d in self.docs.values():
            day = date.fromisoformat(d["discovered"][:10])
            if day >= since:
                out[day] = out.get(day, 0) + 1
        return out

    def ids_for_day(self, day):
        return {i for i, d in self.docs.items() if d["discovered"][:10] == day.isoformat()}


def to_doc(v: Victim, group_slug: str) -> dict:
    return {"id": v.id, "title": v.title, "norm_title": v.norm_title, "title_kind": v.title_kind,
            "group": group_slug, "website": v.website, "description": v.description,
            "country": v.country, "sector": v.sector,
            "discovered": v.discovered.astimezone(timezone.utc).isoformat()}


def sync_outbox(s: Session, index: SearchIndex, batch: int = 500) -> int:
    done = 0
    while True:
        q = (select(SearchOutbox).where(SearchOutbox.processed_at.is_(None)).order_by(SearchOutbox.id).limit(batch))
        if s.bind.dialect.name == "postgresql":
            q = q.with_for_update(skip_locked=True)   # many workers can run safely in parallel
        rows = s.scalars(q).all()
        if not rows:
            return done
        ids = [r.entity_id for r in rows if r.op == "upsert"]
        victims = s.execute(select(Victim, Group.slug).join(Group).where(Victim.id.in_(ids))).all()
        now = datetime.now(timezone.utc)
        try:
            index.bulk_upsert([to_doc(v, slug) for v, slug in victims])
            index.delete([r.entity_id for r in rows if r.op == "delete"])
            for r in rows:
                r.processed_at, r.attempts = now, r.attempts + 1
        except Exception as e:
            for r in rows:
                r.attempts, r.last_error = r.attempts + 1, redact(repr(e))[:1000]
            s.commit()
            raise
        s.commit()
        done += len(rows)


def pg_count_by_day(s: Session, since: date) -> dict[date, int]:
    day = cast(func.timezone("UTC", Victim.discovered), Date) if s.bind.dialect.name == "postgresql" \
        else func.date(Victim.discovered)
    rows = s.execute(select(day, func.count()).where(Victim.discovered >= since).group_by(day)).all()
    return {(d if isinstance(d, date) else date.fromisoformat(d)): n for d, n in rows}


def reconcile(s: Session, index: SearchIndex, since: date) -> dict:
    pg, es = pg_count_by_day(s, since), index.count_by_day(since)
    bad_days = sorted(d for d in set(pg) | set(es) if pg.get(d, 0) != es.get(d, 0))
    missing = orphans = 0
    for d in bad_days:
        start = datetime(d.year, d.month, d.day, tzinfo=timezone.utc)
        pg_ids = set(s.scalars(select(Victim.id).where(Victim.discovered >= start,
                                                       Victim.discovered < start + timedelta(days=1))))
        es_ids = index.ids_for_day(d)
        for vid in pg_ids - es_ids:
            s.add(SearchOutbox(entity="victim", entity_id=vid, op="upsert")); missing += 1
        if es_ids - pg_ids:
            index.delete(es_ids - pg_ids); orphans += len(es_ids - pg_ids)
    s.commit()
    report = {"days_checked": len(set(pg) | set(es)), "days_mismatched": len(bad_days),
              "pg_total": sum(pg.values()), "index_total": sum(es.values()),
              "requeued_missing": missing, "deleted_orphans": orphans}
    log.info("reconcile %s", report)
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sync", "reconcile"])
    ap.add_argument("--since", type=date.fromisoformat, default=date(2019, 1, 1))
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    with Session(create_engine(settings.database_url)) as s:
        idx = ElasticIndex()
        if a.cmd == "sync":
            log.info("synced %d outbox rows", sync_outbox(s, idx))
        else:
            reconcile(s, idx, a.since)
            sync_outbox(s, idx)


if __name__ == "__main__":
    main()
