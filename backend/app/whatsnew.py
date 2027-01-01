"""GET /api/whatsnew: the items behind the dashboard's "What's new" strip.

  {data_version, as_of, items: [{id, kind, priority, lead, text, cta, route: {page, rest, params}, date}]}

Items are sorted by priority (highest first), then date (newest first). Optional query `since`: an ISO date-time, the
reader's previous visit (the browser keeps it); unparsable or future values are ignored.

Kinds, by priority. Each is emitted only when its data exists; "recent" always means the last days of the DATA (the
database may be days old), never the clock. Only the changelog entry is measured against the real date.

  100 claims-since-visit  leak-site claims discovered after `since`; needs `since` and at least one claim
   80 top-story           the news story with the most distinct outlets whose first document is in the last 7 days of news
   70 surge               the actor whose claims in the last 7 days of claims most exceed the 7 days before (>= 10 and >= 2x);
                          claims that arrived in bulk dumps (queries.bulk_claims) are left out, they are not a trend
   60 big-breach          the largest HHS (individuals) or Washington (residents) record in the last 30 days of that
                          dataset; HHS is preferred, units are never mixed
   50 feature             the changelog below, for 45 days after release

An id is `<kind>:<stable key>`: the same fact keeps its id (a dismissal sticks), a new fact gets a new one.
The answer is memoised per data version (claims, news and the crime tables) and per day.
"""
from __future__ import annotations

import threading
from collections import Counter, OrderedDict
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from . import news_api
from . import queries as Q
from .models import Actor, HealthBreach, StateBreach, Victim
from .params import real_date

RECENT_DAYS = 7              # surge and top story: the last 7 days of the data
BREACH_DAYS = 30             # big breach: the last 30 days of its dataset
SURGE_MIN = 10               # claims in the last week
SURGE_FACTOR = 2             # ... and at least this many times the week before
SINCE_SHARE = 0.3            # one actor named in the since-visit text when it has this share of the new claims
FEATURE_DAYS = 45

# The app's own changelog. `released` is the day it shipped; it is advertised for FEATURE_DAYS by the server's clock.
FEATURES = [
    {"id": "feature:bubbles-2026-12", "released": "2026-12-03", "lead": "New!",
     "text": "The biggest data breaches, year by year: health records, hacked accounts and state notices in one bubble chart.",
     "cta": "Find out more", "route": {"page": "crime", "rest": "breaches", "params": {}}},
]


def parse_since(raw: str | None, now: datetime | None = None) -> datetime | None:
    """The reader's previous visit as an aware UTC datetime, or None when it is missing, unparsable or in the future."""
    if not raw:
        return None
    t = raw.strip()
    if t.endswith(("Z", "z")):
        t = t[:-1] + "+00:00"
    try:
        real_date(t[:10])          # the same days every date parameter takes; beyond them the time zone shift overflows
        d = datetime.fromisoformat(t)
    except ValueError:
        return None
    d = d.replace(tzinfo=timezone.utc) if d.tzinfo is None else d.astimezone(timezone.utc)
    return None if d > (now or datetime.now(timezone.utc)) else d


def compact(n: int, unit: str) -> str:
    """12,300 | 1.2 million | 192.7 million | 1.1 billion, then the unit."""
    if n >= 1_000_000:
        div, word = (1_000_000_000, "billion") if n >= 1_000_000_000 else (1_000_000, "million")
        x = f"{n / div:.1f}".removesuffix(".0")
        return f"{x} {word} {unit}"
    return f"{n:,} {unit}"


def _clip(t: str, n: int) -> str:
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} {d:%b %Y}"


def _shift(iso: str, days: int) -> str:
    return (date.fromisoformat(iso) + timedelta(days=days)).isoformat()


def _item(kind: str, key: str, priority: int, lead: str, text: str, cta: str, page: str, rest: str, day: str,
          params: dict | None = None) -> dict:
    return {"id": f"{kind}:{key}", "kind": kind, "priority": priority, "lead": lead, "text": text, "cta": cta,
            "route": {"page": page, "rest": rest, "params": params or {}}, "date": day}


def _has(s: Session, table: str) -> bool:
    try:
        return inspect(s.get_bind()).has_table(table)
    except Exception:
        return False


# ------------------------------------------------------------------ one function per kind
def claims_since_visit(s: Session, since: datetime, as_of: str) -> dict | None:
    """Claims (one per claim id: the same claim on several leak sites counts once) discovered after `since`."""
    rows = s.execute(select(Victim.id, Victim.claim_id, Victim.actor_id).where(Victim.discovered > since)).all()
    claims: dict[int, str | None] = {}
    for vid, cid, aid in rows:
        k = cid if cid is not None else -vid
        if claims.get(k) is None:
            claims[k] = aid
    n = len(claims)
    if not n:
        return None
    names = dict(s.execute(select(Actor.id, Actor.name)).all())
    by = Counter(a for a in claims.values() if a)
    if by:
        top, k = sorted(by.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        text = (f"{n:,} new leak-site claims, most from {names.get(top, top)} ({k:,})." if k >= SINCE_SHARE * n else
                f"{n:,} new leak-site claims, from {len(by):,} groups.")
    else:
        text = f"{n:,} new leak-site claims."
    if n == 1:
        text = "1 new leak-site claim."
    start = since.date().isoformat()
    return _item("claims-since-visit", f"{start}:{n}", 100, "Since your last visit:", text, "See them", "overview", "", as_of,
                 {"start": start, "end": max(as_of, start)})


def top_story(news) -> dict | None:
    if not news.ready or not news.stories or not news.last:
        return None
    lo = _shift(news.last, -(RECENT_DAYS - 1))
    cand = [st for st in news.stories if st["first_seen"] and st["first_seen"] >= lo and st["outlets"]]
    if not cand:
        return None
    st = sorted(cand, key=lambda x: (-x["outlets"], -x["docs"], _neg(x["first_seen"]), x["id"]))[0]
    n = st["outlets"]
    return _item("top-story", st["id"], 80, "In the news:", f"{_clip(st['title'], 110)} — {n} outlet{'s' if n != 1 else ''}.",
                 "Read the coverage", "news", st["id"], st["first_seen"])


def _neg(iso: str) -> tuple:
    """Sort key that puts later dates first inside an ascending sort."""
    return tuple(-ord(c) for c in iso)


def surge(snap) -> dict | None:
    if not snap.last:
        return None
    end = snap.last
    a0, b1, b0 = _shift(end, -(RECENT_DAYS - 1)), _shift(end, -RECENT_DAYS), _shift(end, -(2 * RECENT_DAYS - 1))
    now, before = Counter(), Counter()
    for c in snap.claims:
        d, cid, actor = c[0], c[1], c[2]
        if not actor or cid in snap.bulk or d < b0:
            continue
        if d >= a0:
            now[actor] += 1
        elif d <= b1:
            before[actor] += 1
    best = [(n - before[a], n, a) for a, n in now.items() if n >= SURGE_MIN and n >= SURGE_FACTOR * before[a]]
    if not best:
        return None
    gain, n, a = sorted(best, key=lambda t: (-t[0], -t[1], t[2]))[0]
    name = (snap.actors.get(a) or {}).get("name") or a
    return _item("surge", f"{a}:{end}", 70, "Rising:",
                 f"{name} posted {n:,} claims in the last 7 days of data, up from {before[a]:,}.", f"Open {name}", "actors", a, end)


def big_breach(s: Session) -> dict | None:
    """HHS first (individuals), else Washington (residents): sizes are only comparable inside one unit."""
    for dataset, model, size, who, unit, label in (
            ("hhs", HealthBreach, HealthBreach.individuals, HealthBreach.entity, "people", "individuals"),
            ("wa", StateBreach, StateBreach.residents, StateBreach.organization, "Washington residents", "residents")):
        if not _has(s, model.__tablename__):
            continue
        last = s.scalar(select(func.max(model.submitted)))
        if not last:
            continue
        lo = _shift(last, -BREACH_DAYS)
        row = s.execute(select(model.id, who, size, model.submitted).where(model.submitted >= lo, model.submitted <= last, size > 0)
                        .order_by(size.desc(), model.submitted.desc(), model.id).limit(1)).first()
        if row:
            rid, name, n, day = row
            return _item("big-breach", f"{dataset}:{rid}", 60, "Breach:",
                         f"{_clip(name, 80)} reported a breach affecting {compact(int(n), unit)} on {_day(day)}.",
                         "See the biggest breaches", "crime", "breaches", day)
    return None


def features(today: date) -> list[dict]:
    out = []
    for f in FEATURES:
        rel = date.fromisoformat(f["released"])
        if rel <= today <= rel + timedelta(days=FEATURE_DAYS):
            out.append(_item(f["id"].split(":", 1)[0], f["id"].split(":", 1)[1], 50, f["lead"], f["text"], f["cta"],
                             f["route"]["page"], f["route"]["rest"], f["released"], dict(f["route"]["params"])))
    return out


# ------------------------------------------------------------------ assembly
def _crime_fingerprint(s: Session) -> tuple:
    out = []
    for m in (HealthBreach, StateBreach):
        out.append((s.scalar(select(func.count()).select_from(m)), s.scalar(select(func.max(m.submitted)))) if _has(s, m.__tablename__) else (0, None))
    return tuple(out)


def _order(items: list[dict]) -> list[dict]:
    return sorted(items, key=lambda i: (-i["priority"], _neg(i["date"] or ""), i["id"]))


_MEMO: "OrderedDict[tuple, list]" = OrderedDict()
_LOCK = threading.Lock()


def _memo(key: tuple, fn):
    with _LOCK:
        if key in _MEMO:
            _MEMO.move_to_end(key)
            return _MEMO[key]
    val = fn()
    with _LOCK:
        _MEMO[key] = val
        while len(_MEMO) > 64:
            _MEMO.popitem(last=False)
    return val


def build(s: Session, since: datetime | None = None, today: date | None = None) -> dict:
    today = today or date.today()
    token = Q.EXCLUDE_BULK.set(False)               # the whole snapshot; surge() leaves the bulk claims out itself
    try:
        snap = Q.DATA.get(s)
    finally:
        Q.EXCLUDE_BULK.reset(token)
    news = news_api.NEWS.get(s)
    version = ".".join(str(x) for x in Q.Data.version(s)) + "|" + ".".join(str(x) for x in news_api.NewsData.version(s))
    as_of = max([d for d in (snap.last, news.last) if d] or [""])
    fp = _crime_fingerprint(s)

    def base() -> list[dict]:
        found = [top_story(news), surge(snap), big_breach(s), *features(today)]
        return [i for i in found if i]

    items = list(_memo((snap.version, news.version, fp, today), base))
    if since is not None and snap.last:
        key = ("since", snap.version, since.isoformat(timespec="seconds"))
        extra = _memo(key, lambda: [i for i in (claims_since_visit(s, since, as_of or snap.last),) if i])
        items += extra
    return {"data_version": version, "as_of": as_of or None, "items": _order(items)}


def make_router(db) -> APIRouter:
    r = APIRouter(prefix="/api", tags=["whatsnew"])

    @r.get("/whatsnew")
    def whatsnew(since: str | None = Query(None, max_length=48), s: Session = Depends(db)):
        return build(s, parse_since(since))

    return r
