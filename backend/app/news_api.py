"""Layer 4 for text: the News & clusters API.

  GET /api/news/summary     counts, coverage over time by source type, categories, actors and outlets in the window
  GET /api/news/stories     story clusters in the window, ranked (score | recent | coverage), filterable
  GET /api/news/stories/ID  one story: every member document, its outlets, entities and how it was grouped
  GET /api/news/articles    the documents themselves, newest first, filterable
  GET /api/news/feeds       configured web feeds and how their last fetch went

  GET /api/news/facets      the filter popover's options: per facet the values and how many stories each would leave

Every endpoint takes start/end (YYYY-MM-DD). A story is in the window when it overlaps it (first seen on or before
the end, last seen on or after the start). Filters: type (digest | news | research | social | linkedin), category
(taxonomy.py ids), actor (actor id), q (words in the title or summary). type, category and actor each take one value or a
comma-separated list (at most 30): any-of within a field, all fields together.

Like queries.py, everything is computed from one in-memory snapshot that reloads when the data version changes.
"""
from __future__ import annotations

import re
import threading
from bisect import bisect_left, bisect_right
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from .redact import redact
from .params import MAX_NAME, MAX_OFFSET, Day
from .models import Actor, Document, Extraction, PipelineRun, StoryCluster, StoryMember
from .stories import SOURCE_TYPE, TEXT_KINDS, TYPE_ORDER, outlet_key
from .queries import NEWS_STAGES
from .snapcache import Snapshots
from .taxonomy import LABELS

TYPE_LABEL = {"digest": "ThreatCluster digests", "news": "News articles", "research": "Research blogs & advisories",
              "social": "Social posts", "linkedin": "LinkedIn"}
MAX_VALUES = 30


@dataclass
class NewsSnap:
    version: tuple
    ready: bool = False
    stories: list[dict] = field(default_factory=list)         # sorted by first_seen
    by_id: dict[str, dict] = field(default_factory=dict)
    docs: list[dict] = field(default_factory=list)            # text documents, sorted by published
    doc_dates: list[str] = field(default_factory=list)
    doc_by_id: dict[int, dict] = field(default_factory=dict)
    members: dict[str, list[dict]] = field(default_factory=dict)      # story id -> its documents
    actor_names: dict[str, str] = field(default_factory=dict)
    first: str | None = None
    last: str | None = None
    last_by_type: dict[str, str] = field(default_factory=dict)
    first_by_type: dict[str, str] = field(default_factory=dict)
    dead_links: set = field(default_factory=set)


class NewsData:
    """The news snapshot; rebuilt in the background when documents, stories or actor names change (snapcache.py).
    Leak-post refreshes don't touch it."""

    def __init__(self):
        self._cache = Snapshots("news", self.version, load)

    @staticmethod
    def version(s: Session) -> tuple:
        if not _has_tables(s):
            return (0, 0, 0, 0, 0, 0)
        return (s.scalar(select(func.count(Document.id))) or 0, s.scalar(select(func.max(Document.id))) or 0,
                s.scalar(select(func.count()).select_from(StoryCluster)) or 0,
                s.scalar(select(func.max(PipelineRun.id)).where(PipelineRun.stage.in_(NEWS_STAGES + ("extract", "resolve-actors")))) or 0,
                s.scalar(select(func.count(Actor.id))) or 0,
                s.execute(text("select count(*) from link_checks where verdict = 'not-found'")).scalar()
                if inspect(s.get_bind()).has_table("link_checks") else 0)

    def get(self, s: Session) -> NewsSnap:
        return self._cache.get(s)

    def warm(self, s: Session) -> None:
        self._cache.warm(s)


def _has_tables(s: Session) -> bool:
    try:
        return inspect(s.get_bind()).has_table("story_clusters")
    except Exception:
        return False


def load(s: Session, version: tuple) -> NewsSnap:
    snap = NewsSnap(version=version)
    snap.actor_names = dict(s.execute(select(Actor.id, Actor.name)).all())
    if not _has_tables(s):
        return snap
    # links the link checker (linkcheck.py) found dead: shown as text with a note, never as a link to nowhere
    dead = set()
    if inspect(s.get_bind()).has_table("link_checks"):
        dead = {u for (u,) in s.execute(text("select url from link_checks where verdict = 'not-found'"))}
    snap.dead_links = dead
    story_of = dict(s.execute(select(StoryMember.document_id, StoryMember.story_id)).all())
    sim_of = dict(s.execute(select(StoryMember.document_id, StoryMember.similarity)).all())
    actors_of = defaultdict(set)
    for doc_id, norm in s.execute(select(Extraction.document_id, Extraction.norm).where(Extraction.kind == "actor", Extraction.valid.is_(True))):
        actors_of[doc_id].add(norm)
    for d in s.execute(select(Document.id, Document.kind, Document.published, Document.title, Document.url, Document.meta,
                              Document.body).where(Document.kind.in_(TEXT_KINDS), Document.published.is_not(None))
                       .order_by(Document.published, Document.id)):
        m = d.meta or {}
        t = SOURCE_TYPE[d.kind]
        snap.docs.append({"id": d.id, "type": t, "date": d.published, "title": d.title, "url": d.url,
                          "outlet": m.get("outlet") or ("ThreatCluster" if t == "digest" else None),
                          "outlets": _dedup_outlets(m.get("outlets") or []), "author": m.get("author"), "feed": m.get("feed_title"),
                          "categories": m.get("categories") or [], "primary": m.get("primary"),
                          "estimated": bool(m.get("date_estimated")), "story": story_of.get(d.id),
                          "similarity": sim_of.get(d.id), "actors": sorted(actors_of.get(d.id, ())),
                          "excerpt": _excerpt(d.body), "_text": f"{d.title}\n{d.body or ''}".lower()})
        snap.last_by_type[t] = d.published
        snap.first_by_type.setdefault(t, d.published)
    snap.doc_dates = [d["date"] for d in snap.docs]
    snap.doc_by_id = {d["id"]: d for d in snap.docs}
    for d in snap.docs:
        if d["story"]:
            snap.members.setdefault(d["story"], []).append(d)
    if snap.docs:
        snap.first, snap.last = snap.docs[0]["date"], snap.docs[-1]["date"]
    for r in s.scalars(select(StoryCluster).order_by(StoryCluster.first_seen, StoryCluster.id)):
        st = {"id": r.id, "title": r.title, "summary": r.summary, "first_seen": r.first_seen, "last_seen": r.last_seen,
              "docs": r.docs, "outlets": r.outlets, "score": r.score, "primary": r.primary, "kinds": r.kinds or {},
              "categories": r.categories or [], "actors": r.actors or [], "cves": r.cves or [], "countries": r.countries or [],
              "outlet_names": r.outlet_names or [], "lead_doc_id": r.lead_doc_id,
              "_text": f"{r.title}\n{r.summary or ''}".lower()}
        snap.stories.append(st)
        snap.by_id[r.id] = st
    snap.ready = bool(snap.stories) or not snap.docs
    return snap


NEWS = NewsData()

# Results per snapshot version and parameters: the dashboard asks the same questions over and over (every page
# load, every window change back and forth), and the answer can only change with the snapshot.
_MEMO: "OrderedDict[tuple, object]" = OrderedDict()
_MEMO_LOCK = threading.Lock()


def memo(snap: NewsSnap, key: tuple, fn):
    k = (snap.version, key)
    with _MEMO_LOCK:
        if k in _MEMO:
            _MEMO.move_to_end(k)
            return _MEMO[k]
    val = fn()
    with _MEMO_LOCK:
        _MEMO[k] = val
        while len(_MEMO) > 400:
            _MEMO.popitem(last=False)
    return val


def _dedup_outlets(names: list[str]) -> list[str]:
    seen, out = set(), []
    for o in names:
        k = outlet_key(o)
        if k and k not in seen:
            seen.add(k)
            out.append(o)
    return out


def _excerpt(body: str | None, n: int = 280) -> str | None:
    if not body:
        return None
    b = re.sub(r"\s+", " ", body).strip()
    return b if len(b) <= n else b[: n - 1].rsplit(" ", 1)[0] + "…"


# ------------------------------------------------------------------ filtering
@dataclass
class F:
    start: str | None
    end: str | None
    type: tuple = ()                                        # each of type / category / actor: any-of within the field
    category: tuple = ()
    actor: tuple = ()
    q: str | None = None


def _csv(name: str, v: str | None, ok=None) -> tuple:
    """One value or a comma-separated list -> a tuple of at most MAX_VALUES distinct values, each checked by `ok`."""
    if not v:
        return ()
    out = tuple(dict.fromkeys(x.strip() for x in v.split(",") if x.strip()))
    if len(out) > MAX_VALUES:
        raise HTTPException(422, f"{name}: at most {MAX_VALUES} values")
    for x in out:
        if ok and not ok(x):
            raise HTTPException(422, f"{name}: unknown value {x[:40]}")
    return out


def filters(start: Day | None = Query(None), end: Day | None = Query(None),
            type: str | None = Query(None, max_length=200), category: str | None = Query(None, max_length=400),
            actor: str | None = Query(None, max_length=4000), q: str | None = Query(None, max_length=100)) -> F:
    if start and end and start > end:
        raise HTTPException(422, "start is after end")
    return F(start, end, _csv("type", type, lambda x: x in TYPE_LABEL), _csv("category", category, lambda x: x in LABELS),
             _csv("actor", actor, lambda x: len(x) <= 120), (q or "").strip().lower() or None)


def _words(q: str) -> list[str]:
    return [w for w in re.split(r"\s+", q) if w]


def stories_in(snap: NewsSnap, f: F, start: str | None = None, end: str | None = None) -> list[dict]:
    start = start if start is not None else f.start
    end = end if end is not None else f.end
    words = _words(f.q) if f.q else []
    out = []
    for st in snap.stories:
        if end and st["first_seen"] > end:
            break                                           # sorted by first_seen
        if start and st["last_seen"] < start:
            continue
        if f.type and not any(st["kinds"].get(t) for t in f.type):
            continue
        if f.category and not any(c in st["categories"] for c in f.category):
            continue
        if f.actor and not any(a in st["actors"] for a in f.actor):
            continue
        if words and not all(w in st["_text"] for w in words):
            continue
        out.append(st)
    return out


def docs_in(snap: NewsSnap, f: F) -> list[dict]:
    lo = 0 if not f.start else bisect_left(snap.doc_dates, f.start)
    hi = len(snap.docs) if not f.end else bisect_right(snap.doc_dates, f.end)
    words = _words(f.q) if f.q else []
    out = []
    for d in snap.docs[lo:hi]:
        if f.type and d["type"] not in f.type:
            continue
        if f.category and not any(c in d["categories"] for c in f.category):
            continue
        if f.actor and not any(a in d["actors"] for a in f.actor):
            continue
        if words and not all(w in d["_text"] for w in words):
            continue
        out.append(d)
    return out


def comparable(snap: NewsSnap, cur: tuple[str, str], prev: tuple[str, str]) -> tuple[bool, str | None]:
    """Whether a change in story counts between two windows means anything: every source type with documents in
    either window must have been collected through both of them. The ThreatCluster archive ends on 5 Sep 2026 and
    the web feeds started later, so "down 58%" or "up 755%" across those dates measures the sources, not the news."""
    lo, hi = bisect_left(snap.doc_dates, prev[0]), bisect_right(snap.doc_dates, cur[1])
    types = {d["type"] for d in snap.docs[lo:hi]}
    edge = min(cur[1], snap.last or cur[1])
    for t in TYPE_ORDER:
        if t not in types:
            continue
        f, l = snap.first_by_type.get(t), snap.last_by_type.get(t)
        if f and f > prev[0]:
            return False, f"{TYPE_LABEL[t].lower()} only start on {f}"
        if l and (date.fromisoformat(edge) - date.fromisoformat(l)).days > 3:
            return False, f"{TYPE_LABEL[t].lower()} end on {l}"
    return True, None


def granularity(start: str, end: str) -> str:
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    return "day" if days <= 92 else "week" if days <= 900 else "month"


def bucket(d: str, g: str) -> str:
    if g == "day":
        return d
    if g == "month":
        return d[:7]
    x = date.fromisoformat(d)
    return (x - timedelta(days=x.weekday())).isoformat()


def buckets(start: str, end: str, g: str) -> list[str]:
    out, x, e = [], date.fromisoformat(start), date.fromisoformat(end)
    if g == "week":
        x -= timedelta(days=x.weekday())
    if g == "month":
        x = x.replace(day=1)
    while x <= e:
        out.append(bucket(x.isoformat(), g))
        x = (x + timedelta(days=1)) if g == "day" else (x + timedelta(days=7)) if g == "week" else \
            (x.replace(year=x.year + 1, month=1) if x.month == 12 else x.replace(month=x.month + 1))
    return out


def _story_row(snap: NewsSnap, st: dict, lead: bool = True) -> dict:
    r = {k: v for k, v in st.items() if not k.startswith("_")}
    r["summary"] = _excerpt(st["summary"], 420)
    r["actors"] = [{"id": a, "name": snap.actor_names.get(a, a.split(":", 1)[-1])} for a in st["actors"][:8]]
    r["categories"] = [{"id": c, "label": LABELS.get(c, c)} for c in st["categories"][:6]]
    r["outlet_names"] = st["outlet_names"][:8]
    if lead:
        d = snap.doc_by_id.get(st["lead_doc_id"])
        r["lead"] = {"url": d["url"], "outlet": d["outlet"], "type": d["type"],
                     "link_dead": d["url"] in snap.dead_links} if d else None
    return r


def _doc_row(snap: NewsSnap, d: dict) -> dict:
    r = {k: v for k, v in d.items() if not k.startswith("_")}
    r["actors"] = [{"id": a, "name": snap.actor_names.get(a, a)} for a in d["actors"][:6]]
    r["categories"] = [{"id": c, "label": LABELS.get(c, c)} for c in d["categories"][:5]]
    r["story_title"] = snap.by_id.get(d["story"], {}).get("title") if d["story"] else None
    r["link_dead"] = d["url"] in snap.dead_links
    return r


# ------------------------------------------------------------------ routes
def make_router(db, cached, public: bool = False) -> APIRouter:
    r = APIRouter(prefix="/api/news", tags=["news"])

    @r.get("/summary")
    def summary(f: F = Depends(filters), s: Session = Depends(db)):
        snap = NEWS.get(s)
        return memo(snap, ("summary", f.start, f.end, f.type, f.category, f.actor, f.q), lambda: _summary(snap, f))

    def _summary(snap: NewsSnap, f: F) -> dict:
        start = f.start or snap.first or date.today().isoformat()
        end = f.end or snap.last or date.today().isoformat()
        sts = stories_in(snap, f)
        docs = docs_in(snap, f)
        g = granularity(start, end)
        series = {b: Counter() for b in buckets(start, end, g)}
        for d in docs:
            series.setdefault(bucket(d["date"], g), Counter())[d["type"]] += 1
        span = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
        pe = (date.fromisoformat(start) - timedelta(days=1)).isoformat()
        ps = (date.fromisoformat(start) - timedelta(days=span)).isoformat()
        prior = stories_in(snap, f, ps, pe)
        cmp_ok, cmp_why = comparable(snap, (start, end), (ps, pe))
        cat_now, cat_prior = Counter(), Counter()
        for st in sts:
            cat_now.update(st["categories"])
        for st in prior:
            cat_prior.update(st["categories"])
        act = Counter(a for st in sts for a in st["actors"])
        act_prior = Counter(a for st in prior for a in st["actors"])
        outlets: dict[str, Counter] = defaultdict(Counter)
        shown: dict[str, str] = {}                           # outlet key -> the first spelling seen
        for d in docs:
            for o, t in ([(o, "digest") for o in d["outlets"]] if d["type"] == "digest" else [(d["outlet"], d["type"])]):
                k = outlet_key(o or "")
                if k:
                    shown.setdefault(k, o)
                    outlets[k][t] += 1
        top_outlets = sorted(((shown[k], c) for k, c in outlets.items()), key=lambda kv: (-sum(kv[1].values()), kv[0].lower()))[:25]
        return {
            "start": start, "end": end, "ready": snap.ready,
            "data": {"first": snap.first, "last": snap.last, "last_by_type": snap.last_by_type},
            "totals": {"stories": len(sts), "documents": len(docs), "multi_source": sum(1 for st in sts if st["outlets"] >= 2),
                       "outlets": len(outlets), "prior_stories": len(prior),
                       "prior_comparable": cmp_ok, "prior_why_not": cmp_why,
                       "by_type": {t: sum(1 for d in docs if d["type"] == t) for t in TYPE_ORDER}},
            "prior": {"start": ps, "end": pe},
            "types": [{"id": t, "label": TYPE_LABEL[t]} for t in TYPE_ORDER],
            "series": {"granularity": g, "buckets": [{"t": b, "total": sum(c.values()), "by_type": {t: c.get(t, 0) for t in TYPE_ORDER}}
                                                     for b, c in sorted(series.items())]},
            "categories": [{"id": c, "label": LABELS[c], "stories": cat_now[c], "prior": cat_prior.get(c, 0)}
                           for c in sorted(LABELS, key=lambda c: -cat_now[c]) if cat_now[c]],
            "actors": [{"id": a, "name": snap.actor_names.get(a, a), "stories": n, "prior": act_prior.get(a, 0)}
                       for a, n in act.most_common(15)],
            "outlets": [{"name": o, "documents": sum(c.values()), "by_type": dict(c)} for o, c in top_outlets],
        }

    @r.get("/facets")
    def facets(f: F = Depends(filters), s: Session = Depends(db)):
        """The filter popover on News & clusters. Counts are stories in the window (and matching q); each facet counts the
        stories that pass every OTHER facet's selection but not its own, so a reader can add to a facet. A value with no
        stories is listed only when it is ticked, so it can be unticked."""
        snap = NEWS.get(s)
        return memo(snap, ("facets", f.start, f.end, f.type, f.category, f.actor, f.q), lambda: _facets(snap, f))

    def _facets(snap: NewsSnap, f: F) -> dict:
        def count(own: str, vals):
            sts = stories_in(snap, replace(f, **{own: ()}))
            return Counter(v for st in sts for v in vals(st))
        by_type = count("type", lambda st: [t for t in TYPE_ORDER if st["kinds"].get(t)])
        by_cat = count("category", lambda st: st["categories"])
        by_actor = count("actor", lambda st: st["actors"])

        def rows(c: Counter, ticked: tuple, label) -> list[dict]:
            vs = {v for v, n in c.items() if n} | set(ticked)
            out = [{"v": v, "label": label(v), "n": c.get(v, 0)} for v in vs]
            out.sort(key=lambda x: (-x["n"], x["label"].lower()))
            return out
        types = rows(by_type, f.type, lambda v: TYPE_LABEL.get(v, v))
        types.sort(key=lambda x: TYPE_ORDER.index(x["v"]) if x["v"] in TYPE_ORDER else 99)     # source types keep their fixed order
        return {"total": len(stories_in(snap, f)), "facets": [
            {"key": "type", "label": "source", "values": types},
            {"key": "category", "label": "category", "values": rows(by_cat, f.category, lambda v: LABELS.get(v, v))},
            {"key": "actor", "label": "group", "values": rows(by_actor, f.actor, lambda v: snap.actor_names.get(v, v.split(":", 1)[-1]))}]}

    @r.get("/volume")
    def volume(s: Session = Depends(db)):
        """Documents per week over all the news there is: the time bar draws it on the News page, so the reader sees
        where news coverage starts instead of leak-site claims that go back years further."""
        snap = NEWS.get(s)
        return memo(snap, ("volume",), lambda: _volume(snap))

    def _volume(snap: NewsSnap) -> dict:
        c = Counter(bucket(d["date"], "week") for d in snap.docs)
        return {"first": snap.first, "last": snap.last, "ready": snap.ready,
                "buckets": [{"t": b, "documents": c.get(b, 0)} for b in buckets(snap.first, snap.last, "week")]
                if snap.first and snap.last else []}

    @r.get("/stories")
    def stories(f: F = Depends(filters), sort: str = Query("score", pattern="^(score|recent|coverage)$"),
                limit: int = Query(20, ge=1, le=200), offset: int = Query(0, ge=0, le=MAX_OFFSET), s: Session = Depends(db)):
        snap = NEWS.get(s)
        return memo(snap, ("stories", f.start, f.end, f.type, f.category, f.actor, f.q, sort, limit, offset),
                    lambda: _stories(snap, f, sort, limit, offset))

    def _stories(snap: NewsSnap, f: F, sort: str, limit: int, offset: int) -> dict:
        sts = stories_in(snap, f)
        key = {"score": lambda x: (-x["score"], x["id"]), "recent": lambda x: (x["last_seen"], x["score"]),
               "coverage": lambda x: (-x["outlets"], -x["docs"], x["id"])}[sort]
        sts = sorted(sts, key=key, reverse=(sort == "recent")) if sort == "recent" else sorted(sts, key=key)
        return {"total": len(sts), "ready": snap.ready, "rows": [_story_row(snap, st) for st in sts[offset:offset + limit]]}

    @r.get("/stories/{story_id}")
    def story(story_id: str = Path(..., max_length=MAX_NAME), s: Session = Depends(db)):
        snap = NEWS.get(s)
        st = snap.by_id.get(story_id)
        if not st:
            raise HTTPException(404, f"no story {story_id}")
        members = snap.members.get(story_id, [])
        out = _story_row(snap, st)
        out["summary"] = st["summary"]
        out["actors"] = [{"id": a, "name": snap.actor_names.get(a, a)} for a in st["actors"]]
        out["categories"] = [{"id": c, "label": LABELS.get(c, c)} for c in st["categories"]]
        out["outlet_names"] = st["outlet_names"]
        out["members"] = [_doc_row(snap, d) for d in sorted(members, key=lambda d: (d["date"], TYPE_ORDER.index(d["type"])))]
        days = Counter(d["date"] for d in members)
        out["by_day"] = [{"date": k, "documents": v} for k, v in sorted(days.items())]
        return out

    @r.get("/articles")
    def articles(f: F = Depends(filters), limit: int = Query(50, ge=1, le=200),
                 offset: int = Query(0, ge=0, le=MAX_OFFSET), s: Session = Depends(db)):
        snap = NEWS.get(s)
        docs = docs_in(snap, f)
        docs = docs[::-1]                                   # newest first
        return {"total": len(docs), "rows": [_doc_row(snap, d) for d in docs[offset:offset + limit]]}

    @r.get("/feeds")
    def feeds(s: Session = Depends(db)):
        from . import news
        try:
            rows = news.feed_status(s)
        except Exception as e:                              # a broken news_feeds.json must not break the page
            return {"feeds": [], "error": None if public else redact(f"{e.__class__.__name__}: {e}")}
        if public:                                          # a fetch error can quote a proxy or a host name
            rows = [{**r, "error": None} for r in rows]
        return {"feeds": rows, "types": [{"id": t, "label": TYPE_LABEL[t]} for t in TYPE_ORDER], "file": str(news.FEEDS_FILE.name)}

    return r


def meta(s: Session) -> dict:
    snap = NEWS.get(s)
    return {"version": ".".join(str(x) for x in snap.version), "first": snap.first, "last": snap.last, "stories": len(snap.stories), "documents": len(snap.docs),
            "last_by_type": snap.last_by_type, "ready": snap.ready}


def search(s: Session, q: str, limit: int = 8) -> list[dict]:
    snap = NEWS.get(s)
    words = _words(q.lower())
    hits = [st for st in snap.stories if all(w in st["_text"] for w in words)]
    hits.sort(key=lambda st: (-st["score"], st["id"]))
    return [{"id": st["id"], "title": st["title"], "first_seen": st["first_seen"], "outlets": st["outlets"], "docs": st["docs"]}
            for st in hits[:limit]]


def timeline_lane(s: Session, start: str, end: str, actor: str | None) -> list[dict]:
    """The Timeline page's news lane: one mark per story, on the day it was first reported."""
    snap = NEWS.get(s)
    return memo(snap, ("timeline", start, end, actor), lambda: _timeline_lane(snap, start, end, actor))


def _timeline_lane(snap: NewsSnap, start: str, end: str, actor: str | None) -> list[dict]:
    out = []
    for st in stories_in(snap, F(start, end, actor=(actor,) if actor else ())):
        if st["first_seen"] < start:
            continue
        d = snap.doc_by_id.get(st["lead_doc_id"])
        out.append({"date": st["first_seen"], "label": st["title"], "id": st["id"], "story": st["id"],
                    "url": d["url"] if d else None, "docs": st["docs"], "outlets": st["outlets"],
                    "source": f"{st['outlets']} outlet{'s' if st['outlets'] != 1 else ''}, {st['docs']} document{'s' if st['docs'] != 1 else ''}"})
    return out
