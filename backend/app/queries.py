"""Read models for the API. Claims (resolved leak-site posts) are small enough - tens of thousands of
rows - to hold in memory, so every date-filtered aggregate is computed from one cached snapshot that
reloads when the pipeline produces a new data version. Same results on SQLite and PostgreSQL.
"""
from __future__ import annotations

import json
import threading
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import (Actor, ActorFact, ActorRecord, Document, ErLink, Extraction, Group, Indicator, KgEdge, KgNode,
                     PipelineRun, Report, Sighting, Source, StixMember, Victim, Vulnerability, Wallet, WalletTx)
from .normalize import SECTOR_LABELS
from .snapcache import Snapshots

# Leak-site crawlers whose sightings count as claims (bit i of a claim's source mask = LEAK_SOURCES order).
LEAK_SOURCES = ("ransomwatch", "threatcluster", "ransomlook", "ransomwarelive")

COUNTRIES = {c["a2"]: c for c in json.loads((Path(__file__).parent / "data" / "countries.json").read_text(encoding="utf-8"))}


COMMON_NAMES = {"GB": "United Kingdom", "US": "United States", "RU": "Russia", "KR": "South Korea", "KP": "North Korea",
                "IR": "Iran", "TW": "Taiwan", "VN": "Vietnam", "BO": "Bolivia", "VE": "Venezuela", "TZ": "Tanzania",
                "SY": "Syria", "LA": "Laos", "MD": "Moldova", "CZ": "Czechia", "AE": "United Arab Emirates", "PS": "Palestine"}


def country_name(a2: str) -> str:
    if a2 in COMMON_NAMES:
        return COMMON_NAMES[a2]
    c = COUNTRIES.get(a2) or {}
    short = [a for a in c.get("alt", []) if "," not in a and not a.isupper() and len(a) < len(c.get("name", ""))]
    return (sorted(short, key=len)[0] if short else c.get("name")) or a2


# Dated reference events drawn on charts (curated; each has a primary source).
EVENTS = [
    {"date": "2023-01-26", "label": "Hive infrastructure seized", "actor": "actor:hive",
     "url": "https://www.justice.gov/opa/pr/us-department-justice-disrupts-hive-ransomware-variant"},
    {"date": "2023-10-20", "label": "Ragnar Locker takedown", "actor": "actor:ragnarlocker",
     "url": "https://www.europol.europa.eu/media-press/newsroom/news/ragnar-locker-ransomware-gang-taken-down-international-police-swoop"},
    {"date": "2024-02-20", "label": "Operation Cronos (LockBit)", "actor": "actor:lockbit3",
     "url": "https://www.nationalcrimeagency.gov.uk/news/international-investigation-disrupts-the-world-s-most-harmful-cyber-crime-group"},
]


def ymd(v) -> str | None:
    if v is None:
        return None
    return v.strftime("%Y-%m-%d") if isinstance(v, (datetime, date)) else str(v)[:10]


@dataclass
class Snapshot:
    version: tuple
    dates: list[str] = field(default_factory=list)          # claims sorted by date
    claims: list[tuple] = field(default_factory=list)       # (date, claim_id, actor, country, sector, title, org, srcmask, posts)
    sources: list[str] = field(default_factory=list)        # bit i -> source name
    posts: list[tuple] = field(default_factory=list)        # (date, source) per sighting, sorted
    actors: dict[str, dict] = field(default_factory=dict)
    first: str | None = None
    last: str | None = None


# Pipeline stages that only touch news text: they don't change claims, so they don't rebuild the claims snapshot.
NEWS_STAGES = ("news-live", "news-bootstrap", "news", "stories")


class Data:
    """The claims snapshot. Built once, then rebuilt in the background when the data changes (snapcache.py), so a
    refresh never makes a request wait."""

    def __init__(self):
        self._cache = Snapshots("claims", self.version, self._load)

    @staticmethod
    def version(s: Session) -> tuple:
        return (s.scalar(select(func.max(PipelineRun.id)).where(PipelineRun.stage.not_in(NEWS_STAGES))) or 0,
                s.scalar(select(func.count(Victim.id))) or 0, s.scalar(select(func.max(Victim.id))) or 0)

    def get(self, s: Session) -> Snapshot:
        return self._cache.get(s)

    def warm(self, s: Session) -> None:
        self._cache.warm(s)

    def _load(self, s: Session, v: tuple) -> Snapshot:
        src_names = {i: n for i, n in s.execute(select(Source.id, Source.name))}
        leak_ids = sorted(i for i, n in src_names.items() if n in LEAK_SOURCES)
        bit = {sid: 1 << k for k, sid in enumerate(leak_ids)}
        vsrc = defaultdict(int)
        posts = []
        for vid, sid, disc in s.execute(select(Sighting.victim_id, Sighting.source_id, Victim.discovered)
                                        .join(Victim, Victim.id == Sighting.victim_id)):
            if sid in bit:
                vsrc[vid] |= bit[sid]
                posts.append((ymd(disc), src_names[sid]))
        posts.sort()
        agg: dict[int, list] = {}
        for vid, cid, aid, disc, ctry, sec, title, org in s.execute(
                select(Victim.id, Victim.claim_id, Victim.actor_id, Victim.discovered, Victim.country, Victim.sector,
                       Victim.title, Victim.org_key)):
            d = ymd(disc)
            if cid is None:
                cid = -vid
            a = agg.get(cid)
            if a is None:
                agg[cid] = [d, cid, aid, ctry, sec, title, org, vsrc[vid], 1]
            else:
                if d < a[0]:
                    a[0] = d
                a[3] = a[3] or ctry
                a[4] = a[4] or sec
                a[7] |= vsrc[vid]
                a[8] += 1
        claims = sorted((tuple(x) for x in agg.values()), key=lambda r: (r[0], r[1]))
        actors = {a.id: {"id": a.id, "name": a.name, "kind": a.kind, "aliases": a.aliases or [], "family": a.family,
                         "review": a.review} for a in s.scalars(select(Actor))}
        return Snapshot(version=v, dates=[c[0] for c in claims], claims=claims,
                        sources=[src_names[i] for i in leak_ids], posts=posts, actors=actors,
                        first=claims[0][0] if claims else None, last=claims[-1][0] if claims else None)


DATA = Data()


def window(snap: Snapshot, start: str | None, end: str | None) -> list[tuple]:
    lo = bisect_left(snap.dates, start) if start else 0
    hi = bisect_right(snap.dates, end) if end else len(snap.dates)
    return snap.claims[lo:hi]


def prior(start: str | None, end: str | None, snap: Snapshot) -> tuple[str, str] | None:
    """The window of the same length immediately before [start, end]."""
    s0 = start or snap.first
    e0 = end or snap.last
    if not s0 or not e0:
        return None
    a, b = date.fromisoformat(s0), date.fromisoformat(e0)
    n = (b - a).days + 1
    return ((a - timedelta(days=n)).isoformat(), (a - timedelta(days=1)).isoformat())


def srcs(snap: Snapshot, mask: int) -> list[str]:
    return [n for i, n in enumerate(snap.sources) if mask & (1 << i)]


# ------------------------------------------------------------------ aggregates
def overview(snap: Snapshot, start, end) -> dict:
    rows = window(snap, start, end)
    p = prior(start, end, snap)
    prev = window(snap, *p) if p and p[0] >= (snap.first or "") else None
    by_actor = Counter(r[2] for r in rows)
    multi = sum(1 for r in rows if bin(r[7]).count("1") > 1)
    top = by_actor.most_common(1)
    by_src = Counter()
    for r in rows:
        for n in srcs(snap, r[7]):
            by_src[n] += 1
    return {"start": start or snap.first, "end": end or snap.last, "claims": len(rows),
            "posts": sum(r[8] for r in rows), "actors": len(by_actor),
            "countries": len({r[3] for r in rows if r[3]}), "with_country": sum(1 for r in rows if r[3]),
            "with_sector": sum(1 for r in rows if r[4]), "seen_by_2plus_sources": multi,
            "by_source": dict(by_src), "top_actor": {"id": top[0][0], "name": snap.actors.get(top[0][0], {}).get("name", top[0][0]),
                                                      "claims": top[0][1]} if top else None,
            "prior": {"start": p[0], "end": p[1], "claims": len(prev)} if prev is not None and p else None,
            "data_first": snap.first, "data_last": snap.last}


def granularity(start: str, end: str) -> str:
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    return "day" if days <= 62 else "week" if days <= 400 else "month"


def bucket(d: str, g: str) -> str:
    if g == "month":
        return d[:7]
    if g == "week":
        dt = date.fromisoformat(d)
        return (dt - timedelta(days=dt.weekday())).isoformat()
    return d


def buckets(start: str, end: str, g: str) -> list[str]:
    out, d = [], date.fromisoformat(start)
    e = date.fromisoformat(end)
    if g == "month":
        y, m = d.year, d.month
        while (y, m) <= (e.year, e.month):
            out.append(f"{y:04d}-{m:02d}")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return out
    if g == "week":
        d = d - timedelta(days=d.weekday())
    step = timedelta(days=7 if g == "week" else 1)
    while d <= e:
        out.append(d.isoformat())
        d += step
    return out


def series(snap: Snapshot, start, end, actor=None, g=None) -> dict:
    s0, e0 = start or snap.first, end or snap.last
    g = g or granularity(s0, e0)
    rows = [r for r in window(snap, s0, e0) if not actor or r[2] == actor]
    keys = buckets(s0, e0, g)
    total = Counter(bucket(r[0], g) for r in rows)
    # posts as each crawler saw them (before cross-source merging)
    per_src = {n: Counter() for n in snap.sources}
    if not actor:
        lo, hi = bisect_left(snap.posts, (s0, "")), bisect_right(snap.posts, (e0, "￿"))
        for d, n in snap.posts[lo:hi]:
            per_src[n][bucket(d, g)] += 1
    return {"granularity": g, "buckets": [{"t": k, "claims": total.get(k, 0),
                                           **({"by_source": {n: c.get(k, 0) for n, c in per_src.items()}} if not actor else {})}
                                          for k in keys],
            "events": [e for e in EVENTS if s0 <= e["date"] <= e0 and (not actor or e["actor"] == actor)]}


def top_actors(snap: Snapshot, start, end, limit=15) -> list[dict]:
    rows = window(snap, start, end)
    p = prior(start, end, snap)
    prev = Counter(r[2] for r in window(snap, *p)) if p else Counter()
    c = Counter(r[2] for r in rows)
    first, last = {}, {}
    for r in rows:
        first.setdefault(r[2], r[0])
        last[r[2]] = r[0]
    tot = len(rows) or 1
    out = []
    for aid, n in c.most_common(limit):
        a = snap.actors.get(aid, {"name": aid, "kind": "ransomware", "family": None})
        out.append({"id": aid, "name": a["name"], "kind": a["kind"], "family": a.get("family"), "claims": n,
                    "share": round(n / tot, 4), "first": first[aid], "last": last[aid], "prior": prev.get(aid, 0)})
    return out


def actor_matrix(snap: Snapshot, start, end, top=12) -> dict:
    s0, e0 = start or snap.first, end or snap.last
    days = (date.fromisoformat(e0) - date.fromisoformat(s0)).days
    g = "year" if days > 3 * 366 else "quarter" if days > 400 else "month"

    def per(d):
        return d[:4] if g == "year" else f"{d[:4]}-Q{(int(d[5:7]) - 1) // 3 + 1}" if g == "quarter" else d[:7]
    rows = window(snap, s0, e0)
    ids = [a for a, _ in Counter(r[2] for r in rows).most_common(top)]
    cols = sorted({per(r[0]) for r in rows})
    m = Counter((r[2], per(r[0])) for r in rows if r[2] in ids)
    return {"granularity": g, "columns": cols,
            "rows": [{"id": a, "name": snap.actors.get(a, {}).get("name", a), "cells": [m.get((a, c), 0) for c in cols]} for a in ids],
            "partial_last": e0 < (date.fromisoformat(e0).replace(month=12, day=31).isoformat() if g == "year" else e0)}


def countries(snap: Snapshot, start, end, actor=None) -> dict:
    rows = [r for r in window(snap, start, end) if not actor or r[2] == actor]
    c = Counter(r[3] for r in rows if r[3])
    return {"total": len(rows), "with_country": sum(c.values()),
            "rows": [{"a2": k, "num": COUNTRIES.get(k, {}).get("num"), "name": country_name(k), "claims": n}
                     for k, n in c.most_common()]}


def sectors(snap: Snapshot, start, end, actor=None) -> dict:
    rows = [r for r in window(snap, start, end) if not actor or r[2] == actor]
    c = Counter(r[4] for r in rows if r[4])
    return {"total": len(rows), "with_sector": sum(c.values()),
            "rows": [{"id": k, "name": SECTOR_LABELS.get(k, k), "claims": n} for k, n in c.most_common()]}


def claims_list(snap: Snapshot, start, end, actor=None, country=None, sector=None, q=None, limit=100, offset=0) -> dict:
    rows = [r for r in window(snap, start, end) if (not actor or r[2] == actor) and (not country or r[3] == country)
            and (not sector or r[4] == sector) and (not q or q.lower() in (r[5] or "").lower())]
    rows.reverse()
    page = rows[offset:offset + limit]
    return {"total": len(rows), "rows": [{"date": r[0], "claim": r[1], "actor": r[2],
                                          "actor_name": snap.actors.get(r[2], {}).get("name", r[2]), "victim": r[5],
                                          "country": r[3], "sector": r[4], "org": r[6], "sources": srcs(snap, r[7]),
                                          "posts": r[8]} for r in page]}


def coverage(snap: Snapshot, start, end) -> dict:
    """How complete are the leak-site crawlers? In a window both cover, a claim seen by both is a
    'recapture'; Lincoln-Petersen N = n1*n2/m estimates how many claims existed in total (including
    ones neither saw). Assumes the crawlers miss posts independently - treat it as a rough guide."""
    if len(snap.sources) < 2:
        return {}
    rows = window(snap, start, end)
    out = []
    for i in range(len(snap.sources)):
        for j in range(i + 1, len(snap.sources)):
            bi, bj = 1 << i, 1 << j
            # only the period both crawlers were running
            span_i = [r[0] for r in snap.claims if r[7] & bi]
            span_j = [r[0] for r in snap.claims if r[7] & bj]
            if not span_i or not span_j:
                continue
            lo, hi = max(span_i[0], span_j[0]), min(span_i[-1], span_j[-1])
            w = [r for r in rows if lo <= r[0] <= hi]
            n1 = sum(1 for r in w if r[7] & bi)
            n2 = sum(1 for r in w if r[7] & bj)
            m = sum(1 for r in w if r[7] & bi and r[7] & bj)
            if not (n1 and n2 and m):
                continue
            n_hat = n1 * n2 / m
            out.append({"a": snap.sources[i], "b": snap.sources[j], "from": max(lo, start or lo), "to": min(hi, end or hi),
                        "seen_by_a": n1, "seen_by_b": n2, "seen_by_both": m, "union": n1 + n2 - m,
                        "estimated_total": round(n_hat), "coverage_a": round(n1 / n_hat, 3), "coverage_b": round(n2 / n_hat, 3),
                        "coverage_union": round((n1 + n2 - m) / n_hat, 3)})
    return {"pairs": out}
