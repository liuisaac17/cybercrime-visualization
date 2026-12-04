"""Read models for the API. Claims (resolved leak-site posts) are small enough - tens of thousands of
rows - to hold in memory, so every date-filtered aggregate is computed from one cached snapshot that
reloads when the pipeline produces a new data version. Same results on SQLite and PostgreSQL.
"""
from __future__ import annotations

import json
import threading
from bisect import bisect_left, bisect_right
from contextvars import ContextVar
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
    days: list[str] = field(default_factory=list)            # days on which any crawler recorded a post, sorted
    runs: dict[str, list[tuple]] = field(default_factory=dict)   # crawler -> [(from, to)] periods it was running
    bulk: set = field(default_factory=set)                   # claim ids posted in a bulk dump (see BULK_*)
    full: "Snapshot | None" = None                            # set on the without-bulk view: the whole snapshot


# Set per request from ?bulk=exclude (api.py middleware): every aggregate then leaves out claims that arrived in bulk.
EXCLUDE_BULK: ContextVar[bool] = ContextVar("exclude_bulk", default=False)
_VIEW_LOCK = threading.Lock()
_VIEW: dict = {}


def without_bulk(snap: Snapshot) -> Snapshot:
    """The snapshot minus bulk claims, built once per data version. `full` keeps the original for the counts of
    what was left out."""
    with _VIEW_LOCK:
        if _VIEW.get("of") is not snap:
            keep = [c for c in snap.claims if c[1] not in snap.bulk]
            _VIEW.update(of=snap, view=Snapshot(version=snap.version, dates=[c[0] for c in keep], claims=keep,
                                                sources=snap.sources, posts=snap.posts, actors=snap.actors,
                                                first=snap.first, last=snap.last, days=snap.days, runs=snap.runs,
                                                bulk=set(), full=snap))
        return _VIEW["view"]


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
        snap = self._cache.get(s)
        return without_bulk(snap) if EXCLUDE_BULK.get() else snap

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
                        first=claims[0][0] if claims else None, last=claims[-1][0] if claims else None,
                        days=sorted({d for d, _ in posts if d}), runs=crawler_runs(posts), bulk=bulk_claims(claims))


# ------------------------------------------------------------------ coverage: which crawler ran when
RUN_GAP_DAYS = 21          # a crawler silent this long has stopped (its run ends); shorter silences are outages


def crawler_runs(posts: list[tuple]) -> dict[str, list[tuple]]:
    """crawler -> [(first day, last day)] of each period it was running. The crawlers took over from each other
    (RansomWatch to mid-2025, ThreatCluster 2024 to Sep 2026, RansomLook since), so a change between two periods can
    be a change of crawler rather than of criminal activity."""
    by: dict[str, list[str]] = defaultdict(list)
    for d, n in posts:
        if d and (not by[n] or by[n][-1] != d):
            by[n].append(d)
    out = {}
    for n, ds in by.items():
        runs, a, prev = [], ds[0], ds[0]
        for d in ds[1:]:
            if (date.fromisoformat(d) - date.fromisoformat(prev)).days > RUN_GAP_DAYS:
                runs.append((a, prev))
                a = d
            prev = d
        runs.append((a, prev))
        out[n] = runs
    return out


def data_days(snap: Snapshot, start: str, end: str) -> int:
    """Days in [start, end] on which any crawler recorded anything."""
    return bisect_right(snap.days, end) - bisect_left(snap.days, start)


def main_crawlers(snap: Snapshot, start: str, end: str) -> list[str]:
    """Crawlers behind at least a tenth of the posts in the window."""
    lo, hi = bisect_left(snap.posts, (start, "")), bisect_right(snap.posts, (end, "￿"))
    c = Counter(n for _, n in snap.posts[lo:hi])
    tot = sum(c.values())
    return sorted(n for n, k in c.items() if tot and k >= 0.1 * tot)


def comparable(snap: Snapshot, cur: tuple[str, str], prev: tuple[str, str]) -> tuple[bool, str | None]:
    """Whether a change between two windows can be read as a trend: the same crawlers behind both, and data on at
    least 90% of the days of each. Otherwise the difference may be a change of crawler or an outage, and the reason
    is returned for the page to show instead of a percentage."""
    a, b = main_crawlers(snap, *cur), main_crawlers(snap, *prev)
    if a != b:
        return False, (f"different crawlers: {', '.join(b) or 'none'} then, {', '.join(a) or 'none'} now")
    for (s, e), label in ((cur, "this window"), (prev, "the window before")):
        n = (date.fromisoformat(e) - date.fromisoformat(s)).days + 1
        missing = n - data_days(snap, s, e)
        if missing > 0.1 * n:
            return False, f"the crawlers recorded nothing on {missing} of the {n} days of {label}"
    return True, None


QUIET_DAYS = 2             # a live leak-site crawler with nothing new for longer than this is a problem: groups post daily


def crawler_health(snap: Snapshot, live: set[str], today: str) -> list[dict]:
    """Per leak-site crawler: when it last recorded a post and whether that is a problem. A live crawler (pulled by the
    refresh) silent for more than QUIET_DAYS has broken or been blocked, or the refresh isn't running; an archive
    (RansomWatch, ThreatCluster) simply ended, which the charts already mark."""
    out = []
    for n in snap.sources:
        runs = snap.runs.get(n) or []
        last = runs[-1][1] if runs else None
        silent = (date.fromisoformat(today) - date.fromisoformat(last)).days if last else None
        out.append({"crawler": n, "live": n in live, "first": runs[0][0] if runs else None, "last": last,
                    "days_silent": silent,
                    "status": ("quiet" if silent is None or silent > QUIET_DAYS else "ok") if n in live else "archive"})
    return out


# ------------------------------------------------------------------ bulk dumps
BULK_MIN = 40              # claims by one group first seen on one day


def bulk_claims(claims: list[tuple]) -> set:
    """Claim ids that arrived in bulk: one group, at least BULK_MIN claims first seen on the same day (a busy group
    posts a few a day). Some are real campaigns posted in one go (Clop's mass-exploitation victims), some are
    re-posted old breaches or padding, some are a crawler catching up after an outage; either way they bend counts
    and trends, so the page says how many there are and lets the reader leave them out."""
    per_day: dict[tuple, list] = defaultdict(list)
    for r in claims:
        per_day[(r[2], r[0])].append(r[1])
    return {i for ids in per_day.values() if len(ids) >= BULK_MIN for i in ids}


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
    s0, e0 = start or snap.first, end or snap.last
    ok, why = comparable(snap, (s0, e0), p) if prev is not None and p and s0 and e0 else (False, None)
    full = snap.full or snap
    bulk_in = sum(1 for r in window(full, start, end) if r[1] in full.bulk)
    n_days = (date.fromisoformat(e0) - date.fromisoformat(s0)).days + 1 if s0 and e0 else 0
    return {"start": s0, "end": e0, "claims": len(rows),
            "bulk": {"claims": bulk_in, "excluded": snap.full is not None, "min_per_day": BULK_MIN},
            "no_data_days": n_days - data_days(snap, s0, e0) if n_days else 0,
            "crawlers": main_crawlers(snap, s0, e0) if s0 and e0 else [],
            "posts": sum(r[8] for r in rows), "actors": len(by_actor),
            "countries": len({r[3] for r in rows if r[3]}), "with_country": sum(1 for r in rows if r[3]),
            "with_sector": sum(1 for r in rows if r[4]), "seen_by_2plus_sources": multi,
            "by_source": dict(by_src), "top_actor": {"id": top[0][0], "name": snap.actors.get(top[0][0], {}).get("name", top[0][0]),
                                                      "claims": top[0][1]} if top else None,
            "prior": {"start": p[0], "end": p[1], "claims": len(prev), "comparable": ok, "why_not": why,
                      "crawlers": main_crawlers(snap, *p)} if prev is not None and p else None,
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
    # a period in which no crawler recorded anything is missing data, not a quiet spell (leak sites post every day)
    have = Counter(bucket(d, g) for d in snap.days[bisect_left(snap.days, s0):bisect_right(snap.days, e0)])
    return {"granularity": g, "buckets": [{"t": k, "claims": total.get(k, 0), "no_data": not have.get(k),
                                           **({"by_source": {n: c.get(k, 0) for n, c in per_src.items()}} if not actor else {})}
                                          for k in keys],
            "events": [e for e in EVENTS if s0 <= e["date"] <= e0 and (not actor or e["actor"] == actor)],
            "runs": [{"crawler": n, "from": max(a, s0), "to": min(b, e0), "starts": a > s0, "stops": b < e0}
                     for n, rs in sorted(snap.runs.items()) for a, b in rs if a <= e0 and b >= s0]}


def top_actors(snap: Snapshot, start, end, limit=15) -> list[dict]:
    rows = window(snap, start, end)
    p = prior(start, end, snap)
    prev = Counter(r[2] for r in window(snap, *p)) if p else Counter()
    s0, e0 = start or snap.first, end or snap.last
    ok = comparable(snap, (s0, e0), p)[0] if p and s0 and e0 else False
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
                    "share": round(n / tot, 4), "first": first[aid], "last": last[aid], "prior": prev.get(aid, 0),
                    "comparable": ok})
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


NOT_RECORDED = "-"           # the filter value for "no country" / "no sector recorded"


def _sel(v) -> frozenset | None:
    """One value, a comma-separated string or a list of values -> a set (None when nothing is selected)."""
    if v is None:
        return None
    parts = v.split(",") if isinstance(v, str) else v
    s = frozenset(x.strip() for x in parts if x and x.strip())
    return s or None


def _hit(sel: frozenset | None, v) -> bool:
    return sel is None or v in sel or (NOT_RECORDED in sel and not v)


def _claim_filters(snap: Snapshot, actor, country, sector, seen) -> tuple:
    """(actors, countries, sectors, source-mask of the selected crawlers): any-of within a field, all fields together."""
    names = _sel(seen)
    mask = None if names is None else sum(1 << i for i, n in enumerate(snap.sources) if n in names)
    return _sel(actor), _sel(country), _sel(sector), mask


def _claim_oks(r: tuple, flt: tuple) -> tuple[bool, bool, bool, bool]:
    a, c, s, m = flt
    return _hit(a, r[2]), _hit(c, r[3]), _hit(s, r[4]), m is None or bool(r[7] & m)


def claims_list(snap: Snapshot, start, end, actor=None, country=None, sector=None, q=None, limit=100, offset=0, seen=None) -> dict:
    flt = _claim_filters(snap, actor, country, sector, seen)
    ql = q.lower() if q else None
    rows = [r for r in window(snap, start, end) if all(_claim_oks(r, flt)) and (not ql or ql in (r[5] or "").lower())]
    rows.reverse()
    page = rows[offset:offset + limit]
    return {"total": len(rows), "rows": [{"date": r[0], "claim": r[1], "actor": r[2],
                                          "actor_name": snap.actors.get(r[2], {}).get("name", r[2]), "victim": r[5],
                                          "country": r[3], "sector": r[4], "org": r[6], "sources": srcs(snap, r[7]),
                                          "posts": r[8]} for r in page]}


def claims_facets(snap: Snapshot, start, end, actor=None, country=None, sector=None, q=None, seen=None) -> dict:
    """The filter popover's options for the claims list. Each facet counts the claims in the window (and matching `q`) that
    pass every OTHER facet's selection but not its own, so a reader can add to a facet without it collapsing to what is
    already ticked. A value with no claims is listed only when it is ticked (so it can be unticked)."""
    flt = _claim_filters(snap, actor, country, sector, seen)
    ql = q.lower() if q else None
    keys = ("actor", "country", "sector", "seen")
    counts = {k: Counter() for k in keys}
    total = 0
    for r in window(snap, start, end):
        if ql and ql not in (r[5] or "").lower():
            continue
        ok = _claim_oks(r, flt)
        if all(ok):
            total += 1
        vals = ((r[2],), (r[3] or NOT_RECORDED,), (r[4] or NOT_RECORDED,), srcs(snap, r[7]))
        for i, k in enumerate(keys):
            if all(ok[j] for j in range(4) if j != i):
                counts[k].update(vals[i])
    names = _sel(seen) or frozenset()
    ticked = {"actor": flt[0] or frozenset(), "country": flt[1] or frozenset(), "sector": flt[2] or frozenset(), "seen": names}
    label = {"actor": lambda v: snap.actors.get(v, {}).get("name", v),
             "country": lambda v: "Not recorded" if v == NOT_RECORDED else country_name(v),
             "sector": lambda v: "Not recorded" if v == NOT_RECORDED else SECTOR_LABELS.get(v, v),
             "seen": lambda v: v}
    heads = {"actor": "group", "country": "country", "sector": "sector", "seen": "seen by"}
    out = []
    for k in keys:
        vs = {v for v, n in counts[k].items() if n} | set(ticked[k])
        rows = [{"v": v, "label": label[k](v), "n": counts[k].get(v, 0)} for v in vs]
        rows.sort(key=lambda x: (-x["n"], x["label"].lower()))
        out.append({"key": k, "label": heads[k], "values": rows})
    return {"total": total, "facets": out}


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
