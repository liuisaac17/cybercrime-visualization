"""v20 analyst views: /api/insights/calendar, /matrix, /compare, /compare-windows (app/insights_api.py)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import insights_api as I
from app import queries as Q


def iso(d: date) -> str:
    return d.isoformat()


def span(a: str, b: str) -> list[str]:
    x, y = date.fromisoformat(a), date.fromisoformat(b)
    return [iso(x + timedelta(days=i)) for i in range((y - x).days + 1)]


def build(claims, actors=None, days=None, bulk=(), posts=None):
    """days: the days with crawler data (default: every day of the claims' range). posts feeds Q.comparable."""
    claims = sorted(claims, key=lambda c: (c[0], c[1]))
    actors = actors or {a: {"name": a.split(":")[1].title(), "family": None} for a in {c[2] for c in claims if c[2]}}
    days = sorted(days) if days is not None else span(claims[0][0], claims[-1][0])
    posts = posts if posts is not None else [(d, "x") for d in days]
    return Q.Snapshot(version=(1,), dates=[c[0] for c in claims], claims=claims, sources=["x"], actors=actors, posts=sorted(posts),
                      first=claims[0][0], last=claims[-1][0], days=days, runs=Q.crawler_runs(sorted(posts)), bulk=set(bulk))


class Ids:
    def __init__(self):
        self.n = 0

    def claim(self, d, actor="actor:a", country=None, sector=None, org=None):
        self.n += 1
        return (d, self.n, actor, country, sector, f"Victim {self.n}", org, 1, 1)


def client(snap):
    class Fake:
        def get(self, s):
            return Q.without_bulk(snap) if Q.EXCLUDE_BULK.get() else snap

    def no_db():
        yield None

    app = FastAPI()
    app.include_router(I.make_router(no_db, None))
    return TestClient(app), Fake()


@pytest.fixture
def with_snap(monkeypatch):
    def make(snap):
        c, fake = client(snap)
        monkeypatch.setattr(Q, "DATA", fake)
        return c
    return make


# ------------------------------------------------------------------ holiday rules
@pytest.mark.parametrize("year,want", [
    (2025, {"Martin Luther King Jr. Day": "2025-01-20", "Washington's Birthday": "2025-02-17", "Memorial Day": "2025-05-26",
            "Labor Day": "2025-09-01", "Columbus Day": "2025-10-13", "Thanksgiving Day": "2025-11-27"}),
    (2026, {"Martin Luther King Jr. Day": "2026-01-19", "Washington's Birthday": "2026-02-16", "Memorial Day": "2026-05-25",
            "Labor Day": "2026-09-07", "Columbus Day": "2026-10-12", "Thanksgiving Day": "2026-11-26"})])
def test_us_holiday_rules(year, want):
    got = {n: iso(d) for d, n in I.us_holidays(year)}
    for name, d in want.items():
        assert got[name] == d
    assert got["New Year's Day"] == f"{year}-01-01" and got["Independence Day"] == f"{year}-07-04"
    assert got["Veterans Day"] == f"{year}-11-11" and got["Christmas Day"] == f"{year}-12-25"
    assert got["Juneteenth"] == f"{year}-06-19" and len(got) == 11


def test_juneteenth_only_from_2021():
    assert "Juneteenth" not in {n for _, n in I.us_holidays(2020)}
    assert "Juneteenth" in {n for _, n in I.us_holidays(2021)}


def test_russian_new_year_names():
    r = I.ru_holidays(2026)
    assert [iso(d) for d, _ in r] == span("2026-01-01", "2026-01-08")
    assert {n for d, n in r if d.day == 7} == {"Orthodox Christmas"} and {n for d, n in r if d.day == 3} == {"Russian New Year holidays"}


# ------------------------------------------------------------------ calendar
def test_calendar_weekday_means_skip_no_data_and_holidays():
    ids, cl = Ids(), []
    # Mondays 2026-03-02 .. 03-30 (5 of them): 2, 4, 6, 8, 10 claims; the 03-16 Monday has no crawler data
    mondays = ["2026-03-02", "2026-03-09", "2026-03-16", "2026-03-23", "2026-03-30"]
    for d, n in zip(mondays, [2, 4, 6, 8, 10]):
        cl += [ids.claim(d) for _ in range(n)]
    cl += [ids.claim("2026-03-07"), ids.claim("2026-03-08"), ids.claim("2026-03-14")]       # weekend claims
    days = [d for d in span("2026-03-02", "2026-03-30") if d != "2026-03-16"]
    res = I.calendar(build(cl, days=days), "2026-03-02", "2026-03-30")
    mon = res["weekday"][0]
    assert (mon["label"], mon["days"], mon["claims"], mon["mean"]) == ("Monday", 4, 24, 6.0)       # 2+4+8+10, not 30
    assert [w["dow"] for w in res["weekday"]] == list(range(7))
    assert res["weekday"][5]["label"] == "Saturday" and res["weekday"][5]["days"] == 4
    d16 = next(d for d in res["days"] if d["d"] == "2026-03-16")
    assert d16 == {"d": "2026-03-16", "claims": 0, "no_data": True}
    assert len(res["days"]) == 29
    # weekend share: claims on Sat+Sun over claims on data days (the no-data Monday's 6 are left out)
    assert res["weekend_share"] == round(3 / (24 + 3), 4)
    assert res["weekend_expected"] == pytest.approx(2 / 7, abs=1e-4)
    assert res["clipped"] is False


def test_calendar_holidays_expected_and_ratio():
    ids, cl = Ids(), []
    for d in span("2025-11-03", "2025-12-28"):               # 3 claims every day, Thanksgiving gets 1, Christmas 6
        k = 1 if d == "2025-11-27" else 6 if d == "2025-12-25" else 3
        cl += [ids.claim(d) for _ in range(k)]
    res = I.calendar(build(cl), "2025-11-03", "2025-12-28")
    hol = {h["name"]: h for h in res["holidays"]}
    assert set(hol) == {"Veterans Day", "Thanksgiving Day", "Christmas Day"}
    tg = hol["Thanksgiving Day"]
    assert (tg["d"], tg["set"], tg["claims"]) == ("2025-11-27", "us", 1)
    assert tg["expected"] == 3.0 and tg["ratio"] == pytest.approx(0.33, abs=0.01)    # Thursday mean excludes both holidays
    assert hol["Christmas Day"]["ratio"] == 2.0
    us = res["holiday_summary"]["us"]
    assert (us["days"], us["claims"], us["expected"]) == (3, 10, 9.0) and us["ratio"] == pytest.approx(1.11, abs=0.01)
    assert res["holiday_summary"]["ru"] == {"days": 0, "claims": 0, "expected": 0.0, "ratio": None}
    assert "Few holidays fall in this window" in res["note"]
    # Thursday mean: 6 non-holiday Thursdays (27 Nov and 25 Dec left out) of 3 claims each
    assert res["weekday"][3]["days"] == 6 and res["weekday"][3]["mean"] == 3.0 and res["weekday"][3]["claims"] == 18


def test_calendar_jan_first_is_in_both_sets_and_orthodox_christmas():
    ids = Ids()
    cl = [ids.claim(d) for d in span("2026-01-01", "2026-01-12")]
    res = I.calendar(build(cl), "2026-01-01", "2026-01-12")
    jan1 = [h for h in res["holidays"] if h["d"] == "2026-01-01"]
    assert sorted(h["set"] for h in jan1) == ["ru", "us"]
    assert {h["name"] for h in jan1} == {"New Year's Day", "Russian New Year holidays"}
    assert any(h["d"] == "2026-01-07" and h["name"] == "Orthodox Christmas" for h in res["holidays"])
    assert res["holiday_summary"]["ru"]["days"] == 8 and res["holiday_summary"]["us"]["days"] == 1   # Jan 1 only (MLK Day, the 19th, is outside)
    assert [h["d"] for h in res["holidays"]] == sorted(h["d"] for h in res["holidays"])


def test_calendar_holiday_without_data_is_not_listed():
    ids = Ids()
    cl = [ids.claim(d) for d in span("2025-12-20", "2025-12-30") if d != "2025-12-25"]
    days = [d for d in span("2025-12-20", "2025-12-30") if d != "2025-12-25"]
    res = I.calendar(build(cl, days=days), "2025-12-20", "2025-12-30")
    assert res["holidays"] == []


def test_calendar_clips_to_371_days():
    ids = Ids()
    cl = [ids.claim(d) for d in span("2024-01-01", "2026-03-31")]
    snap = build(cl)
    res = I.calendar(snap, "2024-01-01", "2026-03-31")
    assert res["clipped"] is True and len(res["days"]) == 371
    assert res["end"] == "2026-03-31" and res["start"] == iso(date(2026, 3, 31) - timedelta(days=370))
    assert res["days"][0]["d"] == res["start"] and "last 53" in res["note"]
    exact = I.calendar(snap, "2025-03-26", "2026-03-31")
    assert len(exact["days"]) == 371 and exact["clipped"] is False and "last 53" not in exact["note"]


def test_calendar_empty_window_and_no_claims():
    ids = Ids()
    snap = build([ids.claim("2026-03-02")])
    res = I.calendar(snap, "2026-03-10", "2026-03-12")
    assert res["weekend_share"] is None and all(d["no_data"] for d in res["days"])
    assert I.calendar(Q.Snapshot(version=(1,)), None, None)["days"] == []


# ------------------------------------------------------------------ matrix
def matrix_fixture():
    ids = Ids()
    cl = []
    for sector, country, n in [("healthcare", "US", 5), ("healthcare", "DE", 3), ("healthcare", "FR", 1), ("retail", "US", 4),
                               ("retail", "DE", 1), ("tech", "US", 2), ("tech", "FR", 2), ("edu", "GB", 1)]:
        cl += [ids.claim("2026-03-01", "actor:a", country, sector) for _ in range(n)]
    cl += [ids.claim("2026-03-01", "actor:a", "US", None) for _ in range(7)]          # country only: not counted
    cl += [ids.claim("2026-03-01", "actor:a", None, "healthcare") for _ in range(2)]      # sector only: not counted
    cl += [ids.claim("2025-01-01", "actor:a", "US", "healthcare")]                        # outside the window
    return build(cl)


def test_matrix_top_n_totals_and_other():
    res = I.matrix(matrix_fixture(), "2026-03-01", "2026-03-31", rows=2, cols=2)
    assert res["with_both"] == 19 and res["total"] == 28
    assert [r["id"] for r in res["rows"]] == ["healthcare", "retail"] and [r["total"] for r in res["rows"]] == [9, 5]
    assert res["rows"][0]["name"] == "Healthcare"
    assert [c["a2"] for c in res["cols"]] == ["US", "DE"] and [c["total"] for c in res["cols"]] == [11, 4]
    assert res["cols"][0]["name"] == "United States"
    assert res["cells"] == [[5, 3], [4, 1]]
    # row_other: per shown column, claims in sectors not shown; col_other: per shown row, claims in countries not shown
    assert res["other"]["row_other"] == [2, 0] and res["other"]["col_other"] == [1, 0]
    assert "19 of 28" in res["note"] and "ThreatCluster" in res["note"]


def test_matrix_full_and_empty():
    res = I.matrix(matrix_fixture(), "2026-03-01", "2026-03-31", rows=30, cols=30)
    assert [len(r) for r in res["cells"]] == [len(res["cols"])] * len(res["rows"])
    assert sum(map(sum, res["cells"])) == res["with_both"]
    assert res["other"]["row_other"] == [0] * len(res["cols"]) and res["other"]["col_other"] == [0] * len(res["rows"])
    empty = I.matrix(matrix_fixture(), "2026-04-01", "2026-04-02")
    assert empty["with_both"] == 0 and empty["rows"] == [] and empty["cells"] == []


# ------------------------------------------------------------------ compare two groups
def compare_fixture():
    ids = Ids()
    cl = []
    for i, d in enumerate(span("2026-01-05", "2026-02-22")):                  # a: 1 a day over 7 weeks, from 2026-01-05
        cl.append(ids.claim(d, "actor:a", "US" if i % 2 else "DE", "healthcare", f"a{i}"))
    cl += [ids.claim("2026-01-06", "actor:b", "US", "retail", "a1"),          # shared with a (a's claim on 01-06 is "a1")
           ids.claim("2026-02-10", "actor:b", "FR", None, "bonly"),
           ids.claim("2026-02-12", "actor:b", None, None, "a38"),             # shared with a (a's claim on 02-12)
           ids.claim("2025-06-01", "actor:b", None, None, None),
           ids.claim("2026-03-01", "actor:c", "US", "tech", "conly")]
    return build(cl, {"actor:a": {"name": "Alpha", "family": None}, "actor:b": {"name": "Beta", "family": None},
                      "actor:c": {"name": "Gamma", "family": None}, "actor:z": {"name": "Zeta", "family": None}})


def test_compare_groups_series_aligned_and_summary():
    snap = compare_fixture()
    res = I.compare_groups(snap, "actor:a", "actor:b", "2026-01-05", "2026-02-22")
    g = res["granularity"]
    assert g == "day" and res["buckets"] == span("2026-01-05", "2026-02-22")
    a, b = res["groups"]
    assert (a["id"], a["name"], a["claims"]) == ("actor:a", "Alpha", 49)
    assert a["series"] == [1] * 49 and sum(b["series"]) == 3 and len(b["series"]) == len(res["buckets"])
    assert b["series"][res["buckets"].index("2026-02-10")] == 1
    assert a["share"] == round(49 / 52, 4)
    assert (a["first"], a["last"]) == ("2026-01-05", "2026-02-22")
    assert (b["first"], b["last"], b["first_ever"], b["last_ever"]) == ("2026-01-06", "2026-02-12", "2025-06-01", "2026-02-12")
    assert a["status"] == "new" and b["status"] == "active"      # a began 55 days before the data ends
    assert a["sectors"] == [{"id": "healthcare", "name": "Healthcare", "claims": 49}] and b["sectors"][0]["id"] == "retail"
    assert [c["a2"] for c in a["countries"]] == ["DE", "US"] or [c["a2"] for c in a["countries"]] == ["US", "DE"]
    assert (a["with_sector"], a["with_country"], b["with_sector"], b["with_country"]) == (49, 49, 1, 2)
    assert res["note"] == "Claims are statements by criminal groups, not confirmed breaches."


def test_compare_groups_week_buckets_sum_per_week():
    res = I.compare_groups(compare_fixture(), "actor:a", "actor:b", "2026-01-05", "2026-04-05")      # 90 days: weekly
    assert res["granularity"] == "week" and res["buckets"] == Q.buckets("2026-01-05", "2026-04-05", "week")
    a = res["groups"][0]
    assert a["series"][:7] == [7] * 7 and sum(a["series"]) == 49 and len(a["series"]) == len(res["buckets"])


def test_compare_groups_shared_orgs():
    res = I.compare_groups(compare_fixture(), "actor:a", "actor:b", None, None)
    sh = res["shared"]
    assert sh["total"] == 2
    assert [r["a_dates"] for r in sh["rows"]] == [["2026-02-12"], ["2026-01-06"]]       # latest first
    assert [r["b_dates"] for r in sh["rows"]] == [["2026-02-12"], ["2026-01-06"]]
    assert sh["rows"][1]["country"] == "US" and sh["rows"][1]["sector"] == "retail"       # from the latest claim that has one
    none = I.compare_groups(compare_fixture(), "actor:a", "actor:c", None, None)
    assert none["shared"] == {"total": 0, "rows": []}


def test_compare_groups_group_without_claims_in_window():
    res = I.compare_groups(compare_fixture(), "actor:a", "actor:z", "2026-01-05", "2026-01-20")
    z = res["groups"][1]
    assert z["claims"] == 0 and z["first"] is None and z["first_ever"] is None and z["status"] is None
    assert z["series"] == [0] * len(res["buckets"]) and z["share"] == 0.0


def test_compare_endpoint_404_422(with_snap):
    c = with_snap(compare_fixture())
    ok = c.get("/api/insights/compare", params={"a": "actor:a", "b": "actor:b", "start": "2026-01-05", "end": "2026-02-22"})
    assert ok.status_code == 200 and ok.json()["groups"][0]["claims"] == 49
    assert c.get("/api/insights/compare", params={"a": "actor:a", "b": "actor:nope"}).status_code == 404
    assert c.get("/api/insights/compare", params={"a": "actor:nope", "b": "actor:a"}).status_code == 404
    assert c.get("/api/insights/compare", params={"a": "actor:a", "b": "actor:a"}).status_code == 422
    assert c.get("/api/insights/compare", params={"a": "actor:a"}).status_code == 422
    assert c.get("/api/insights/compare", params={"a": "actor:a", "b": "actor:b", "start": "2026-03-01", "end": "2026-01-01"}).status_code == 422


# ------------------------------------------------------------------ compare two windows
def windows_fixture(n_prev=30, n_cur=45, prev_days=None):
    """B = 2026-01-01..01-30, A = 2026-02-01..02-28. actor:old only in B, actor:new only in A, actor:both in both."""
    ids, cl = Ids(), []
    cl += [ids.claim("2026-01-10", "actor:both", "US", "healthcare") for _ in range(n_prev - 5)]
    cl += [ids.claim("2026-01-12", "actor:old", "DE", "retail") for _ in range(5)]
    cl += [ids.claim("2026-02-10", "actor:both", "US", "healthcare") for _ in range(n_cur - 8)]
    cl += [ids.claim("2026-02-11", "actor:new", "FR", "tech") for _ in range(8)]
    return build(cl, {k: {"name": k.split(":")[1].title(), "family": None} for k in ("actor:both", "actor:old", "actor:new")},
                 days=prev_days if prev_days is not None else span("2026-01-01", "2026-02-28"))


def test_compare_windows_counts_changes_and_new_gone():
    res = I.compare_windows(windows_fixture(), ("2026-02-01", "2026-02-28"), ("2026-01-01", "2026-01-30"))
    assert res["a"] == {"start": "2026-02-01", "end": "2026-02-28", "days": 28, "claims": 45, "groups": 2, "countries_known": 2,
                        "per_day": round(45 / 28, 2)}
    assert (res["b"]["claims"], res["b"]["days"], res["b"]["groups"]) == (30, 30, 2)
    assert res["comparable"] is True and res["why_not"] is None
    g = {r["id"]: r for r in res["groups"]}
    assert [r["id"] for r in res["groups"]] == ["actor:both", "actor:new", "actor:old"]       # by A, descending
    assert (g["actor:both"]["a"], g["actor:both"]["b"]) == (37, 25)
    # B has 30 claims in 30 days, A 45 in 28: change is of the daily rate; actor:both is 37/28 against 25/30
    assert g["actor:both"]["change"] == pytest.approx((37 / 28 - 25 / 30) / (25 / 30), abs=1e-3)
    assert g["actor:old"]["change"] is None or g["actor:old"]["b"] < 20                        # b = 5 (< 20): never a percentage
    assert g["actor:old"]["change"] is None and g["actor:new"]["change"] is None
    assert [r["id"] for r in res["sectors"]] == ["healthcare", "tech", "retail"]
    assert [r["a2"] for r in res["countries"]] == ["US", "FR", "DE"] and res["countries"][0]["name"] == "United States"
    assert res["new_groups"] == [{"id": "actor:new", "name": "New", "a": 8}]
    assert res["gone_groups"] == [{"id": "actor:old", "name": "Old", "b": 5}]
    assert "at least 20" in res["note"]


def test_compare_windows_equal_length_change_is_plain_ratio():
    res = I.compare_windows(windows_fixture(), ("2026-02-01", "2026-03-02"), ("2026-01-01", "2026-01-30"))     # both 30 days
    g = next(r for r in res["groups"] if r["id"] == "actor:both")
    assert g["change"] == pytest.approx((37 - 25) / 25, abs=1e-4)


def test_compare_windows_not_comparable_gives_no_change():
    days = [d for d in span("2026-01-01", "2026-02-28") if not "2026-01-05" <= d <= "2026-01-24"]   # 20 of B's 30 days missing
    res = I.compare_windows(windows_fixture(prev_days=days), ("2026-02-01", "2026-02-28"), ("2026-01-01", "2026-01-30"))
    assert res["comparable"] is False and "20 of the 30 days" in res["why_not"]
    assert all(r["change"] is None for r in res["groups"] + res["sectors"] + res["countries"])


def test_compare_windows_different_crawlers_not_comparable():
    snap = windows_fixture()
    posts = [(d, "x") for d in span("2026-01-01", "2026-01-30")] + [(d, "y") for d in span("2026-02-01", "2026-02-28")]
    snap = build(list(snap.claims), snap.actors, posts=posts, days=span("2026-01-01", "2026-02-28"))
    res = I.compare_windows(snap, ("2026-02-01", "2026-02-28"), ("2026-01-01", "2026-01-30"))
    assert res["comparable"] is False and "different crawlers" in res["why_not"]


def test_compare_windows_small_prior_has_no_percentage():
    res = I.compare_windows(windows_fixture(n_prev=19 + 5, n_cur=30), ("2026-02-01", "2026-02-28"), ("2026-01-01", "2026-01-30"))
    assert res["comparable"] is True
    both = next(r for r in res["groups"] if r["id"] == "actor:both")
    assert both["b"] == 19 and both["change"] is None


def test_compare_windows_top_fifteen_union_and_overlap():
    ids, cl = Ids(), []
    for k in range(20):
        cl += [ids.claim("2026-02-10", f"actor:g{k:02d}") for _ in range(30 - k)]        # only in A
    for k in range(20):
        cl += [ids.claim("2026-01-10", f"actor:h{k:02d}") for _ in range(30 - k)]        # only in B
    res = I.compare_windows(build(cl), ("2026-02-01", "2026-02-28"), ("2026-01-01", "2026-01-31"))
    assert len(res["groups"]) == 30 and len(res["new_groups"]) == 20 and len(res["gone_groups"]) == 20
    assert res["groups"][0]["id"] == "actor:g00" and res["groups"][14]["id"] == "actor:g14"
    over = I.compare_windows(build(cl), ("2026-01-01", "2026-02-28"), ("2026-02-01", "2026-02-28"))        # B inside A
    assert over["a"]["days"] == 59 and over["b"]["days"] == 28 and over["gone_groups"] == []


def test_compare_windows_endpoint_validation(with_snap):
    c = with_snap(windows_fixture())
    p = {"start": "2026-02-01", "end": "2026-02-28", "b_start": "2026-01-01", "b_end": "2026-01-30"}
    r = c.get("/api/insights/compare-windows", params=p)
    assert r.status_code == 200 and r.json()["a"]["claims"] == 45
    assert c.get("/api/insights/compare-windows", params={**p, "b_start": "2026-02-01"}).status_code == 422
    assert c.get("/api/insights/compare-windows", params={**p, "b_start": "2026-01-31", "b_end": "2026-01-02"}).status_code == 422
    assert c.get("/api/insights/compare-windows", params={k: v for k, v in p.items() if k != "b_end"}).status_code == 422
    assert c.get("/api/insights/compare-windows", params={**p, "b_end": "2026-13-45"}).status_code == 422
    assert c.get("/api/insights/compare-windows", params={**p, "start": "2026-03-01"}).status_code == 422
    assert c.get("/api/insights/calendar", params={"start": "2026-02-30"}).status_code == 422


# ------------------------------------------------------------------ endpoints and bulk
def test_endpoints_shapes_and_bulk_exclusion(with_snap):
    ids = Ids()
    cl = [ids.claim("2026-03-02", "actor:hot", "US", "healthcare", f"o{i}") for i in range(10)]
    cl += [ids.claim("2026-03-03", "actor:other", "DE", "retail", f"o{i}") for i in range(3)]
    bulk_ids = {c[1] for c in cl[:4]}                                     # four of hot's claims are bulk
    c = with_snap(build(cl, bulk=bulk_ids))
    w = {"start": "2026-03-01", "end": "2026-03-07"}
    cal = c.get("/api/insights/calendar", params=w).json()
    assert cal["days"][1] == {"d": "2026-03-02", "claims": 10, "no_data": False} and len(cal["days"]) == 7
    mat = c.get("/api/insights/matrix", params={**w, "rows": 5, "cols": 5}).json()
    assert mat["with_both"] == 13 and mat["rows"][0]["total"] == 10
    assert c.get("/api/insights/matrix", params={"rows": 0}).status_code == 422
    assert c.get("/api/insights/matrix", params={"cols": 31}).status_code == 422
    cmp_ = c.get("/api/insights/compare", params={"a": "actor:hot", "b": "actor:other", **w}).json()
    assert [g["claims"] for g in cmp_["groups"]] == [10, 3] and cmp_["shared"]["total"] == 3
    win = c.get("/api/insights/compare-windows", params={**w, "b_start": "2026-02-22", "b_end": "2026-02-28"}).json()
    assert win["a"]["claims"] == 13
    tok = Q.EXCLUDE_BULK.set(True)
    try:
        cal2 = c.get("/api/insights/calendar", params=w).json()
        mat2 = c.get("/api/insights/matrix", params=w).json()
        cmp2 = c.get("/api/insights/compare", params={"a": "actor:hot", "b": "actor:other", **w}).json()
        win2 = c.get("/api/insights/compare-windows", params={**w, "b_start": "2026-02-22", "b_end": "2026-02-28"}).json()
    finally:
        Q.EXCLUDE_BULK.reset(tok)
    assert cal2["days"][1]["claims"] == 6 and mat2["with_both"] == 9
    assert [g["claims"] for g in cmp2["groups"]] == [6, 3] and cmp2["shared"]["total"] == 0
    assert win2["a"]["claims"] == 9
