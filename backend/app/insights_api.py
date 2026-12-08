"""v19 analyst views, computed from the same in-memory claims snapshot as /overview, /series, /countries, /sectors
and /actors/top (queries.Data): the same resolved claims, the same date field, and the same ?bulk=exclude switch
(Data.get() returns the snapshot without bulk claims, and `cached` keys on it).

  /api/insights/surge          who is rising beyond their usual level (Poisson z-score vs the 12 weeks before)
  /api/insights/lifelines      first/last claim and monthly activity of the biggest groups, over the whole history
  /api/insights/repeat-victims organisations claimed by two or more distinct groups

Everything is a claim by a criminal group, not a confirmed breach."""
from __future__ import annotations

import math
import statistics
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from . import queries as Q
from .normalize import SECTOR_LABELS

DATE = r"^\d{4}-\d{2}-\d{2}$"

RECENT_DAYS = 28
BASELINE_DAYS = 84
WEEKS = 16                       # sparkline: 16 consecutive 7-day buckets ending at `end` (the last 4 are `recent`)
MIN_RECENT = 8
MIN_Z = 3.0
TOP_PER_DIM = 6

NEW_DAYS = 90                    # first claim within this many days of the newest claim in the data
ACTIVE_DAYS = 30                 # last claim within this many days
QUIET_DAYS = 180                 # last claim within this many days (else gone)

MAX_CLAIMS_PER_ORG = 12


def _d(s: str) -> date:
    return date.fromisoformat(s)


def _iso(d: date) -> str:
    return d.isoformat()


# ------------------------------------------------------------------ surge
def surge_z(recent: int, baseline: int) -> tuple[float, float, float | None]:
    """(expected, z, ratio): expected = baseline / 3 (84 days -> 28), Poisson z, recent / expected."""
    expected = baseline / (BASELINE_DAYS / RECENT_DAYS)
    z = (recent - expected) / math.sqrt(max(expected, 1))
    return expected, z, (recent / expected if expected > 0 else None)


def surge(snap: Q.Snapshot, start: str | None, end: str | None) -> dict:
    e0 = end or snap.last
    if not e0:
        return {"recent": None, "baseline": None, "rows": {"actor": [], "sector": [], "country": []},
                "note": "No claims in the data."}
    ed = _d(e0)
    r_start = ed - timedelta(days=RECENT_DAYS - 1)
    b_end = r_start - timedelta(days=1)
    b_start = b_end - timedelta(days=BASELINE_DAYS - 1)
    w_start = ed - timedelta(days=WEEKS * 7 - 1)            # the 112 days the comparison needs (= b_start)
    rs, bs, be = _iso(r_start), _iso(b_start), _iso(b_end)

    rows = Q.window(snap, bs, e0)
    dims = {"actor": lambda r: r[2], "sector": lambda r: r[4], "country": lambda r: r[3]}
    recent = {k: Counter() for k in dims}
    base = {k: Counter() for k in dims}
    weekly: dict[str, dict] = {k: defaultdict(lambda: [0] * WEEKS) for k in dims}
    for r in rows:
        in_recent = r[0] >= rs
        wk = (_d(r[0]) - w_start).days // 7
        for k, f in dims.items():
            v = f(r)
            if not v:
                continue
            (recent if in_recent else base)[k][v] += 1
            if 0 <= wk < WEEKS:
                weekly[k][v][wk] += 1

    def label(k: str, v: str) -> str:
        if k == "actor":
            return snap.actors.get(v, {}).get("name", v)
        return SECTOR_LABELS.get(v, v) if k == "sector" else Q.country_name(v)

    out = {}
    for k in dims:
        cand = []
        for v, n in recent[k].items():
            if n < MIN_RECENT:
                continue
            expected, z, ratio = surge_z(n, base[k][v])
            if z < MIN_Z:
                continue
            cand.append({"key": v, "label": label(k, v), "recent": n, "baseline": base[k][v],
                         "expected": round(expected, 2), "z": round(z, 2),
                         "ratio": round(ratio, 2) if ratio is not None else None, "weekly": weekly[k][v]})
        cand.sort(key=lambda x: (-x["z"], -x["recent"], x["key"]))
        out[k] = cand[:TOP_PER_DIM]

    note = ("Recent = the last 28 days; expected = a third of the 84 days before, as if the rate had not changed. "
            "A surge is at least 8 claims in the recent window and at least 3 standard deviations above expected "
            "(Poisson approximation).")
    s0 = start or snap.first
    if s0 and (ed - _d(s0)).days + 1 < WEEKS * 7:
        note += " The chosen window is shorter than 112 days, so the comparison uses the 112 days ending at its end date."
    return {"recent": {"start": rs, "end": e0}, "baseline": {"start": bs, "end": be}, "rows": out, "note": note}


# ------------------------------------------------------------------ lifelines
def status_of(first: str, last: str, data_end: str) -> str:
    de = _d(data_end)
    if (de - _d(first)).days <= NEW_DAYS:
        return "new"
    since = (de - _d(last)).days
    return "active" if since <= ACTIVE_DAYS else "quiet" if since <= QUIET_DAYS else "gone"


def _months(a: str, b: str) -> list[str]:
    y, m = int(a[:4]), int(a[5:7])
    out = []
    while f"{y:04d}-{m:02d}" <= b[:7]:
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def lifelines(snap: Q.Snapshot, limit: int = 40) -> dict:
    if not snap.claims:
        return {"data_end": None, "months": [], "rows": [], "families": []}
    data_end = snap.claims[-1][0]
    per: dict[str, dict] = {}
    for r in snap.claims:
        a = r[2]
        if not a:
            continue
        p = per.get(a)
        if p is None:
            p = per[a] = {"first": r[0], "last": r[0], "total": 0, "m": Counter()}
        p["last"] = r[0]                       # claims are sorted by date
        p["total"] += 1
        p["m"][r[0][:7]] += 1
    top = sorted(per.items(), key=lambda kv: (-kv[1]["total"], kv[0]))[:limit]
    top.sort(key=lambda kv: (kv[1]["first"], kv[0]))
    months = _months(min((p["first"] for _, p in top), default=data_end), data_end)
    rows = []
    for a, p in top:
        info = snap.actors.get(a, {})
        rows.append({"id": a, "name": info.get("name", a), "family": info.get("family") or None,
                     "first": p["first"], "last": p["last"], "total": p["total"],
                     "monthly": [p["m"].get(m, 0) for m in months],
                     "status": status_of(p["first"], p["last"], data_end)})
    fam: dict[str, list[str]] = defaultdict(list)
    for r in rows:                              # rows are ordered by first claim, so members are too
        if r["family"]:
            fam[r["family"]].append(r["id"])
    return {"data_end": data_end, "months": months, "rows": rows,
            "families": [{"family": f, "members": m} for f, m in sorted(fam.items()) if len(m) >= 2]}


# ------------------------------------------------------------------ repeat victims
def repeat_victims(snap: Q.Snapshot, start: str | None, end: str | None, limit: int = 50) -> dict:
    by_org: dict[str, list] = defaultdict(list)
    for r in snap.claims:                       # sorted by date, so each org's list is too
        if r[6] and r[2]:
            by_org[r[6]].append(r)
    found = []
    for org, cl in by_org.items():
        if len({r[2] for r in cl}) < 2:
            continue
        if not any((not start or r[0] >= start) and (not end or r[0] <= end) for r in cl):
            continue
        first_actor = cl[0][2]
        second = next(r for r in cl if r[2] != first_actor)
        gap = (_d(second[0]) - _d(cl[0][0])).days
        latest = cl[-1]
        found.append((latest[0], org, {
            "org": latest[5] or org,
            "country": next((r[3] for r in reversed(cl) if r[3]), None),
            "sector": next((r[4] for r in reversed(cl) if r[4]), None),
            "claims": [{"actor_id": r[2], "actor": snap.actors.get(r[2], {}).get("name", r[2]), "date": r[0]}
                       for r in cl[:MAX_CLAIMS_PER_ORG]],
            "days_between": gap}))
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    gaps = [f[2]["days_between"] for f in found]
    return {"total": len(found), "median_days_between": statistics.median(gaps) if gaps else None,
            "rows": [f[2] for f in found[:limit]]}


# ------------------------------------------------------------------ router
def make_router(db, cached=None) -> APIRouter:
    r = APIRouter(prefix="/api/insights", tags=["insights"])

    def window(start: str | None = Query(None, pattern=DATE), end: str | None = Query(None, pattern=DATE)):
        if start and end and start > end:
            raise HTTPException(422, "start is after end")
        return start, end

    def memo(s: Session, key: str, fn):
        return cached(s, key, fn) if cached else fn()

    @r.get("/surge")
    def surge_ep(w=Depends(window), s: Session = Depends(db)):
        return memo(s, f"ins:surge:{w}", lambda: surge(Q.DATA.get(s), *w))

    @r.get("/lifelines")
    def lifelines_ep(limit: int = Query(40, ge=1, le=200), s: Session = Depends(db)):
        return memo(s, f"ins:life:{limit}", lambda: lifelines(Q.DATA.get(s), limit))

    @r.get("/repeat-victims")
    def repeat_ep(w=Depends(window), limit: int = Query(50, ge=1, le=500), s: Session = Depends(db)):
        return memo(s, f"ins:repeat:{w}:{limit}", lambda: repeat_victims(Q.DATA.get(s), *w, limit=limit))

    return r
