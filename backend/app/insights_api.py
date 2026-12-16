"""v19 analyst views, computed from the same in-memory claims snapshot as /overview, /series, /countries, /sectors
and /actors/top (queries.Data): the same resolved claims, the same date field, and the same ?bulk=exclude switch
(Data.get() returns the snapshot without bulk claims, and `cached` keys on it).

  /api/insights/surge          who is rising beyond their usual level (Poisson z-score vs the 12 weeks before)
  /api/insights/lifelines      first/last claim and monthly activity of the biggest groups, over the whole history
  /api/insights/repeat-victims organisations claimed by two or more distinct groups
  /api/insights/calendar       claims per day, weekday profile and holiday ratios (v20)
  /api/insights/matrix         sector x country counts (v20)
  /api/insights/compare        two groups side by side (v20)
  /api/insights/compare-windows two windows side by side (v20)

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


def _check(*dates: str | None) -> None:
    for s in dates:
        if s:
            try:
                date.fromisoformat(s)
            except ValueError:
                raise HTTPException(422, f"{s} is not a date")
    if len(dates) >= 2 and dates[0] and dates[1] and dates[0] > dates[1]:
        raise HTTPException(422, "start is after end")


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


# ------------------------------------------------------------------ v20: posting calendar
CAL_MAX_DAYS = 371               # 53 weeks
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th (1-based) given weekday of a month; n = -1 is the last one."""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))
        return d
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def us_holidays(year: int) -> list[tuple[date, str]]:
    """US federal holidays on their actual dates (not the observed weekday)."""
    out = [(date(year, 1, 1), "New Year's Day"),
           (_nth_weekday(year, 1, 0, 3), "Martin Luther King Jr. Day"),
           (_nth_weekday(year, 2, 0, 3), "Washington's Birthday"),
           (_nth_weekday(year, 5, 0, -1), "Memorial Day")]
    if year >= 2021:
        out.append((date(year, 6, 19), "Juneteenth"))
    out += [(date(year, 7, 4), "Independence Day"),
            (_nth_weekday(year, 9, 0, 1), "Labor Day"),
            (_nth_weekday(year, 10, 0, 2), "Columbus Day"),
            (date(year, 11, 11), "Veterans Day"),
            (_nth_weekday(year, 11, 3, 4), "Thanksgiving Day"),
            (date(year, 12, 25), "Christmas Day")]
    return out


def ru_holidays(year: int) -> list[tuple[date, str]]:
    """Russian New Year holidays, 1 to 8 January (Labour Code art. 112)."""
    return [(date(year, 1, k), "Orthodox Christmas" if k == 7 else "Russian New Year holidays") for k in range(1, 9)]


def _ratio(n: float, expected: float) -> float | None:
    return round(n / expected, 2) if expected else None


def calendar(snap: Q.Snapshot, start: str | None, end: str | None) -> dict:
    s0, e0 = start or snap.first, end or snap.last
    if not s0 or not e0:
        return {"start": None, "end": None, "clipped": False, "days": [], "weekday": [], "weekend_share": None,
                "weekend_expected": round(2 / 7, 4), "holidays": [], "holiday_summary": {},
                "note": "No claims in the data."}
    sd, ed = _d(s0), _d(e0)
    clipped = (ed - sd).days + 1 > CAL_MAX_DAYS
    if clipped:
        sd = ed - timedelta(days=CAL_MAX_DAYS - 1)
    have = set(snap.days)
    per = Counter(r[0] for r in Q.window(snap, _iso(sd), _iso(ed)))
    hol: dict[str, list[tuple[str, str]]] = defaultdict(list)       # date -> [(set, name)]
    for y in range(sd.year, ed.year + 1):
        for st, fn in (("us", us_holidays), ("ru", ru_holidays)):
            for hd, name in fn(y):
                if sd <= hd <= ed:
                    hol[_iso(hd)].append((st, name))
    days, wd_days, wd_claims = [], [0] * 7, [0] * 7
    all_claims = weekend = 0
    d = sd
    while d <= ed:
        k = _iso(d)
        n = per.get(k, 0)
        ok = k in have
        days.append({"d": k, "claims": n if ok else 0, "no_data": not ok})
        if ok:
            all_claims += n
            weekend += n if d.weekday() >= 5 else 0
            if k not in hol:
                wd_days[d.weekday()] += 1
                wd_claims[d.weekday()] += n
        d += timedelta(days=1)
    mean = [wd_claims[i] / wd_days[i] if wd_days[i] else 0.0 for i in range(7)]
    weekday = [{"dow": i, "label": WEEKDAYS[i], "days": wd_days[i], "claims": wd_claims[i], "mean": round(mean[i], 2)}
               for i in range(7)]
    holidays, summ = [], {"us": [0, 0, 0.0], "ru": [0, 0, 0.0]}
    for k in sorted(hol):
        if k not in have:
            continue
        dow, n = _d(k).weekday(), per.get(k, 0)
        for st, name in sorted(hol[k]):
            holidays.append({"d": k, "name": name, "set": st, "claims": n, "expected": round(mean[dow], 2),
                             "ratio": _ratio(n, mean[dow])})
            summ[st][0] += 1
            summ[st][1] += n
            summ[st][2] += mean[dow]
    holiday_summary = {st: {"days": v[0], "claims": v[1], "expected": round(v[2], 2), "ratio": _ratio(v[1], v[2])}
                       for st, v in summ.items()}
    note = ("Days are the UTC day a crawler first saw each post, not the hour a group published it, so a crawler that "
            "runs less at weekends can shift claims to Monday. Days with no crawler data are left out of every average.")
    if clipped:
        note += " The window is longer than 53 weeks, so the calendar shows its last 53."
    if any(v["days"] < 5 for v in holiday_summary.values()):
        note += " Few holidays fall in this window, so treat the holiday ratios as anecdotes."
    return {"start": _iso(sd), "end": _iso(ed), "clipped": clipped, "days": days, "weekday": weekday,
            "weekend_share": round(weekend / all_claims, 4) if all_claims else None,
            "weekend_expected": round(2 / 7, 4), "holidays": holidays, "holiday_summary": holiday_summary, "note": note}


# ------------------------------------------------------------------ v20: sector x country matrix
def matrix(snap: Q.Snapshot, start: str | None, end: str | None, rows: int = 12, cols: int = 10) -> dict:
    claims = Q.window(snap, start, end)
    both = [r for r in claims if r[3] and r[4]]
    sc, cc, cell = Counter(r[4] for r in both), Counter(r[3] for r in both), Counter((r[4], r[3]) for r in both)
    top_r = sorted(sc, key=lambda k: (-sc[k], k))[:rows]
    top_c = sorted(cc, key=lambda k: (-cc[k], k))[:cols]
    return {"total": len(claims), "with_both": len(both),
            "rows": [{"id": k, "name": SECTOR_LABELS.get(k, k), "total": sc[k]} for k in top_r],
            "cols": [{"a2": k, "name": Q.country_name(k), "total": cc[k]} for k in top_c],
            "cells": [[cell.get((rk, ck), 0) for ck in top_c] for rk in top_r],
            "other": {"row_other": [cc[ck] - sum(cell.get((rk, ck), 0) for rk in top_r) for ck in top_c],
                      "col_other": [sc[rk] - sum(cell.get((rk, ck), 0) for ck in top_c) for rk in top_r]},
            "note": (f"Only claims whose victim has both a known sector and a known country ({len(both):,} of {len(claims):,}). "
                     "Sector labels come from ThreatCluster; RansomWatch never recorded either, so older windows have few.")}


# ------------------------------------------------------------------ v20: compare two groups
COMPARE_SHARED_MAX = 25
COMPARE_DATES_MAX = 12


def _top(counter: Counter, label, n: int, key: str) -> list[dict]:
    return [{key: k, "name": label(k), "claims": c} for k, c in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def _group_prior(aid: str, claims: int, p, prior_win, ok: bool, why: str | None) -> dict | None:
    """The same group's claims in the equal-length window before. `change` only when the two windows are comparable
    (same crawlers, data on at least 90% of days) and the earlier count is at least MIN_PRIOR; otherwise null and the
    page says why."""
    if not p or prior_win is None:
        return None
    n = sum(1 for r in prior_win if r[2] == aid)
    change = round((claims - n) / n, 4) if ok and n >= MIN_PRIOR else None
    return {"start": p[0], "end": p[1], "days": _span(p[0], p[1]), "claims": n, "comparable": ok, "why_not": why, "change": change}


def compare_groups(snap: Q.Snapshot, a: str, b: str, start: str | None, end: str | None) -> dict:
    s0, e0 = start or snap.first, end or snap.last
    win = Q.window(snap, s0, e0) if s0 and e0 else []
    g = Q.granularity(s0, e0) if s0 and e0 else "month"
    keys = Q.buckets(s0, e0, g) if s0 and e0 else []
    data_end = snap.claims[-1][0] if snap.claims else None
    # v21: the window of the same length just before, so each group can say who grew (Q.prior is the one /overview uses)
    p = Q.prior(s0, e0, snap) if s0 and e0 else None
    p_ok, p_why = (False, None)
    if p and p[0] >= (snap.first or "") and snap.claims:
        p_ok, p_why = Q.comparable(snap, (s0, e0), p)
    prior_win = Q.window(snap, *p) if p and p[0] >= (snap.first or "") else None
    groups = []
    for aid in (a, b):
        mine = [r for r in win if r[2] == aid]
        ever = [r for r in snap.claims if r[2] == aid]
        per = Counter(Q.bucket(r[0], g) for r in mine)
        first_e, last_e = (ever[0][0], ever[-1][0]) if ever else (None, None)
        groups.append({
            "id": aid, "name": snap.actors[aid].get("name", aid), "claims": len(mine),
            "share": round(len(mine) / len(win), 4) if win else 0.0,
            "first": mine[0][0] if mine else None, "last": mine[-1][0] if mine else None,
            "first_ever": first_e, "last_ever": last_e,
            "status": status_of(first_e, last_e, data_end) if ever else None,
            "series": [per.get(k, 0) for k in keys],
            "sectors": _top(Counter(r[4] for r in mine if r[4]), lambda k: SECTOR_LABELS.get(k, k), TOP_PER_DIM, "id"),
            "countries": _top(Counter(r[3] for r in mine if r[3]), Q.country_name, TOP_PER_DIM, "a2"),
            "with_sector": sum(1 for r in mine if r[4]), "with_country": sum(1 for r in mine if r[3]),
            "prior": _group_prior(aid, len(mine), p, prior_win, p_ok, p_why)})
    by_org: dict[str, dict[str, list]] = defaultdict(lambda: {a: [], b: []})
    for r in snap.claims:
        if r[6] and r[2] in (a, b):
            by_org[r[6]][r[2]].append(r)
    found = []
    for org, m in by_org.items():
        if m[a] and m[b]:
            allr = sorted(m[a] + m[b], key=lambda r: (r[0], r[1]))
            latest = allr[-1]
            found.append((latest[0], org, {
                "org": latest[5] or org,
                "country": next((r[3] for r in reversed(allr) if r[3]), None),
                "sector": next((r[4] for r in reversed(allr) if r[4]), None),
                "a_dates": [r[0] for r in m[a]][:COMPARE_DATES_MAX], "b_dates": [r[0] for r in m[b]][:COMPARE_DATES_MAX]}))
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    return {"granularity": g, "buckets": keys, "groups": groups,
            "shared": {"total": len(found), "rows": [f[2] for f in found[:COMPARE_SHARED_MAX]]},
            "note": "Claims are statements by criminal groups, not confirmed breaches."}


# ------------------------------------------------------------------ v20: compare two windows
MIN_PRIOR = 20                   # a percentage needs at least this many claims in the earlier window
WIN_TOP = 15


def _span(start: str, end: str) -> int:
    return (_d(end) - _d(start)).days + 1


def compare_windows(snap: Q.Snapshot, a: tuple[str | None, str | None], b: tuple[str, str]) -> dict:
    a0, a1 = a[0] or snap.first, a[1] or snap.last
    if not a0 or not a1:
        a0 = a1 = b[0]                                   # an empty snapshot: both windows are empty
    rows_a, rows_b = Q.window(snap, a0, a1), Q.window(snap, *b)
    na, nb = _span(a0, a1), _span(*b)

    def summary(rows, s, e, n):
        return {"start": s, "end": e, "days": n, "claims": len(rows), "groups": len({r[2] for r in rows if r[2]}),
                "countries_known": len({r[3] for r in rows if r[3]}), "per_day": round(len(rows) / n, 2) if n else None}
    ok, why = Q.comparable(snap, (a0, a1), b) if snap.claims else (False, "there is no data")

    def change(x: int, y: int):
        """Change of the daily rate of A against B, so windows of different length compare fairly."""
        if not ok or y < MIN_PRIOR or not nb or not na:
            return None
        rb = y / nb
        return round((x / na - rb) / rb, 4)

    def table(ca: Counter, cb: Counter, label, keyname, top: int | None):
        def best(c):
            return {k for k, _ in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:top]} if top else set(c)
        ks = best(ca) | best(cb)
        return [{keyname: k, "name": label(k), "a": ca.get(k, 0), "b": cb.get(k, 0), "change": change(ca.get(k, 0), cb.get(k, 0))}
                for k in sorted(ks, key=lambda k: (-ca.get(k, 0), -cb.get(k, 0), k))]
    actor = lambda k: snap.actors.get(k, {}).get("name", k)
    ga, gb = Counter(r[2] for r in rows_a if r[2]), Counter(r[2] for r in rows_b if r[2])
    sa, sb = Counter(r[4] for r in rows_a if r[4]), Counter(r[4] for r in rows_b if r[4])
    ca, cb = Counter(r[3] for r in rows_a if r[3]), Counter(r[3] for r in rows_b if r[3])
    new = sorted((k for k in ga if k not in gb), key=lambda k: (-ga[k], k))[:20]
    gone = sorted((k for k in gb if k not in ga), key=lambda k: (-gb[k], k))[:20]
    return {"a": summary(rows_a, a0, a1, na), "b": summary(rows_b, b[0], b[1], nb), "comparable": ok, "why_not": why,
            "groups": table(ga, gb, actor, "id", WIN_TOP),
            "sectors": table(sa, sb, lambda k: SECTOR_LABELS.get(k, k), "id", None),
            "countries": table(ca, cb, Q.country_name, "a2", WIN_TOP),
            "new_groups": [{"id": k, "name": actor(k), "a": ga[k]} for k in new],
            "gone_groups": [{"id": k, "name": actor(k), "b": gb[k]} for k in gone],
            "note": ("Per day figures allow windows of different lengths. A percentage is given only when both windows "
                     "came from the same crawlers with data on at least 90% of their days, and the earlier count is "
                     "at least 20.")}


# ------------------------------------------------------------------ router
def make_router(db, cached=None) -> APIRouter:
    r = APIRouter(prefix="/api/insights", tags=["insights"])

    def window(start: str | None = Query(None, pattern=DATE), end: str | None = Query(None, pattern=DATE)):
        _check(start, end)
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


    @r.get("/calendar")
    def calendar_ep(w=Depends(window), s: Session = Depends(db)):
        return memo(s, f"ins:cal:{w}", lambda: calendar(Q.DATA.get(s), *w))

    @r.get("/matrix")
    def matrix_ep(w=Depends(window), rows: int = Query(12, ge=1, le=30), cols: int = Query(10, ge=1, le=30),
                  s: Session = Depends(db)):
        return memo(s, f"ins:matrix:{w}:{rows}:{cols}", lambda: matrix(Q.DATA.get(s), *w, rows=rows, cols=cols))

    @r.get("/compare")
    def compare_ep(a: str = Query(..., max_length=80), b: str = Query(..., max_length=80), w=Depends(window),
                   s: Session = Depends(db)):
        snap = Q.DATA.get(s)
        for x in (a, b):
            if x not in snap.actors:
                raise HTTPException(404, f"unknown actor {x}")
        if a == b:
            raise HTTPException(422, "pick two different groups")
        return memo(s, f"ins:compare:{a}:{b}:{w}", lambda: compare_groups(snap, a, b, *w))

    @r.get("/compare-windows")
    def compare_windows_ep(w=Depends(window), b_start: str = Query(..., pattern=DATE), b_end: str = Query(..., pattern=DATE),
                           s: Session = Depends(db)):
        _check(b_start, b_end)
        return memo(s, f"ins:cmpwin:{w}:{b_start}:{b_end}", lambda: compare_windows(Q.DATA.get(s), w, (b_start, b_end)))

    return r
