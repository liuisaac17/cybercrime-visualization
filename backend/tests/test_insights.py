"""v19 analyst views: /api/insights/surge, /lifelines, /repeat-victims (app/insights_api.py)."""
from __future__ import annotations

import math
from datetime import date, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import insights_api as I
from app import queries as Q

END = "2026-11-27"
E = date.fromisoformat(END)


def day(back: int) -> str:
    return (E - timedelta(days=back)).isoformat()


def build(claims, actors=None, bulk=()):
    claims = sorted(claims, key=lambda c: (c[0], c[1]))
    actors = actors or {a: {"name": a.split(":")[1].title(), "family": None} for a in {c[2] for c in claims}}
    return Q.Snapshot(version=(1,), dates=[c[0] for c in claims], claims=claims, sources=["x"], actors=actors,
                      first=claims[0][0], last=claims[-1][0], bulk=set(bulk))


class Ids:
    def __init__(self):
        self.n = 0

    def claim(self, d, actor, country=None, sector=None, org=None):
        self.n += 1
        return (d, self.n, actor, country, sector, f"Victim {self.n}", org, 1, 1)


def test_surge_formula_and_thresholds():
    ids, cl = Ids(), []
    cl += [ids.claim(day(i % 28), "actor:hot", "DE", "health") for i in range(30)]       # 30 recent
    cl += [ids.claim(day(28 + i % 84), "actor:hot", "DE", "health") for i in range(30)]  # 30 baseline -> expected 10
    cl += [ids.claim(day(i % 28), "actor:small") for i in range(7)]                      # below 8 recent: dropped
    cl += [ids.claim(day(i % 28), "actor:steady") for i in range(30)]                    # steady: 30 vs 90 -> z ~ 0
    cl += [ids.claim(day(28 + i % 84), "actor:steady") for i in range(90)]
    res = I.surge(build(cl), None, None)
    assert res["recent"] == {"start": day(27), "end": END}
    assert res["baseline"] == {"start": day(111), "end": day(28)}
    assert set(res["rows"]) == {"actor", "sector", "country"}
    rows = res["rows"]["actor"]
    assert [r["key"] for r in rows] == ["actor:hot"]
    hot = rows[0]
    assert (hot["recent"], hot["baseline"]) == (30, 30)
    assert hot["expected"] == 10.0
    assert hot["z"] == pytest.approx((30 - 10) / math.sqrt(10), abs=0.01)
    assert hot["ratio"] == 3.0
    assert len(hot["weekly"]) == 16 and sum(hot["weekly"][-4:]) == 30 and sum(hot["weekly"]) == 60
    assert res["rows"]["sector"][0]["key"] == "health" and res["rows"]["country"][0]["label"] == "Germany"
    assert "112 days" not in res["note"]


def test_surge_zero_baseline_has_null_ratio_and_min_z():
    ids = Ids()
    cl = [ids.claim(day(i % 28), "actor:new") for i in range(8)]
    r = I.surge(build(cl), None, None)["rows"]["actor"]
    assert r[0]["ratio"] is None and r[0]["expected"] == 0 and r[0]["z"] == 8.0   # (8 - 0) / sqrt(max(0, 1))
    cl = [ids.claim(day(i % 28), "actor:meh") for i in range(10)] + [ids.claim(day(28 + i), "actor:meh") for i in range(60)]
    assert I.surge(build(cl), None, None)["rows"]["actor"] == []                  # expected 20, z < 0


def test_surge_top_six_sorted_and_end_and_short_window():
    ids, cl = Ids(), []
    for k in range(8):
        cl += [ids.claim(day(i % 28), f"actor:g{k}") for i in range(10 + k)]
    res = I.surge(build(cl), day(30), END)
    keys = [r["key"] for r in res["rows"]["actor"]]
    assert keys == [f"actor:g{k}" for k in (7, 6, 5, 4, 3, 2)]
    assert "112 days" in res["note"]
    # an earlier end date moves both windows back
    old = I.surge(build(cl + [ids.claim(day(100), "actor:z")]), None, day(60))
    assert old["recent"]["end"] == day(60)
    assert old["rows"]["actor"] == []


def test_surge_unknown_sector_and_country_are_left_out():
    ids = Ids()
    cl = [ids.claim(day(i % 28), "actor:a") for i in range(20)]
    rows = I.surge(build(cl), None, None)["rows"]
    assert rows["sector"] == [] and rows["country"] == [] and len(rows["actor"]) == 1


@pytest.mark.parametrize("first_back,last_back,want", [
    (90, 0, "new"), (91, 0, "active"), (500, 30, "active"), (500, 31, "quiet"), (500, 180, "quiet"),
    (500, 181, "gone"), (60, 200, "new")])
def test_status_boundaries(first_back, last_back, want):
    assert I.status_of(day(first_back), day(last_back), END) == want


def test_lifelines_shape_families_and_order():
    ids, cl = Ids(), []
    cl += [ids.claim("2024-01-05", "actor:old"), ids.claim("2024-01-20", "actor:old"), ids.claim("2024-03-02", "actor:old")]
    cl += [ids.claim("2024-02-01", "actor:fam1"), ids.claim("2025-06-01", "actor:fam1")]
    cl += [ids.claim(day(200), "actor:fam2"), ids.claim(END, "actor:fam2")]
    cl += [ids.claim(day(10), "actor:solo")]
    actors = {"actor:old": {"name": "Old", "family": None}, "actor:fam1": {"name": "Fam One", "family": "fam"},
              "actor:fam2": {"name": "Fam Two", "family": "fam"}, "actor:solo": {"name": "Solo", "family": "lonely"}}
    res = I.lifelines(build(cl, actors), 40)
    assert res["data_end"] == END
    assert res["months"][0] == "2024-01" and res["months"][-1] == "2026-11"
    assert [r["id"] for r in res["rows"]] == ["actor:old", "actor:fam1", "actor:fam2", "actor:solo"]   # by first claim
    old = res["rows"][0]
    assert (old["first"], old["last"], old["total"]) == ("2024-01-05", "2024-03-02", 3)
    assert len(old["monthly"]) == len(res["months"]) and old["monthly"][:3] == [2, 0, 1] and sum(old["monthly"]) == 3
    assert [r["status"] for r in res["rows"]] == ["gone", "gone", "active", "new"]
    assert res["rows"][3]["family"] == "lonely"
    assert res["families"] == [{"family": "fam", "members": ["actor:fam1", "actor:fam2"]}]   # 2+ members only


def test_lifelines_limit_takes_the_biggest():
    ids = Ids()
    cl = [ids.claim("2025-01-01", "actor:big") for _ in range(10)] + [ids.claim("2025-01-02", "actor:mid") for _ in range(5)]
    cl += [ids.claim("2025-02-01", "actor:small")]
    res = I.lifelines(build(cl), 2)
    assert [r["id"] for r in res["rows"]] == ["actor:big", "actor:mid"]


def repeat_fixture():
    ids = Ids()
    return [
        ids.claim("2026-02-01", "actor:a", "US", "health", "acme"), ids.claim("2026-03-15", "actor:b", "US", "health", "acme"),
        ids.claim("2025-01-01", "actor:a", None, None, "oldco"), ids.claim("2025-01-20", "actor:b", "FR", "retail", "oldco"),
        ids.claim("2026-04-01", "actor:a", "DE", None, "same"), ids.claim("2026-04-09", "actor:a", "DE", None, "same"),   # one actor twice
        ids.claim("2026-05-01", "actor:c", None, None, None),                                                              # no org
        ids.claim("2026-06-01", "actor:a", "GB", None, "trio"), ids.claim("2026-06-11", "actor:b", None, None, "trio"),
        ids.claim("2026-06-12", "actor:c", None, None, "trio"),
    ]


def test_repeat_victims_distinct_actors_window_and_sort():
    res = I.repeat_victims(build(repeat_fixture()), "2026-01-01", "2026-12-31")
    assert res["total"] == 2                                      # acme, trio; not same (one actor), not oldco (outside)
    assert [r["org"] for r in res["rows"]] == ["Victim 10", "Victim 2"]    # newest claim first; title of the latest claim
    trio = res["rows"][0]
    assert trio["days_between"] == 10 and trio["country"] == "GB" and len(trio["claims"]) == 3
    assert trio["claims"][0] == {"actor_id": "actor:a", "actor": "A", "date": "2026-06-01"}
    assert res["rows"][1]["days_between"] == 42 and res["rows"][1]["sector"] == "health"
    assert res["median_days_between"] == 26.0                     # median(10, 42)
    full = I.repeat_victims(build(repeat_fixture()), None, None)
    assert full["total"] == 3 and I.repeat_victims(build(repeat_fixture()), "2026-01-01", "2026-12-31", limit=1)["rows"][0]["days_between"] == 10
    assert I.repeat_victims(build(repeat_fixture()), "2027-01-01", "2027-02-01") == {"total": 0, "median_days_between": None, "rows": []}


def test_endpoints_shapes_window_and_bulk():
    ids = Ids()
    cl = [ids.claim(day(i % 28), "actor:hot", "US", "health", f"o{i}") for i in range(30)]
    cl += [ids.claim(day(i % 28), "actor:other", "US", "health", f"o{i}") for i in range(3)]
    bulk_ids = {c[1] for c in cl[:3]}                           # hot's o0..o2: the claims shared with `other`
    snap = build(cl, bulk=bulk_ids)

    class Fake:
        def __init__(self):
            self.token = None

        def get(self, s):
            return Q.without_bulk(snap) if Q.EXCLUDE_BULK.get() else snap

    app = FastAPI()
    def no_db():
        yield None

    app.include_router(I.make_router(no_db, None))
    orig = Q.DATA
    Q.DATA = Fake()
    try:
        c = TestClient(app)
        s1 = c.get("/api/insights/surge", params={"end": END}).json()
        assert s1["rows"]["actor"][0]["key"] == "actor:hot" and s1["rows"]["actor"][0]["recent"] == 30
        assert c.get("/api/insights/surge", params={"start": "2026-12-01", "end": "2026-11-01"}).status_code == 422
        tok = Q.EXCLUDE_BULK.set(True)
        try:
            s2 = c.get("/api/insights/surge", params={"end": END}).json()
            life = c.get("/api/insights/lifelines").json()
            rep = c.get("/api/insights/repeat-victims").json()
        finally:
            Q.EXCLUDE_BULK.reset(tok)
        assert s2["rows"]["actor"][0]["recent"] == 27          # the 3 bulk claims are gone
        assert next(r for r in life["rows"] if r["id"] == "actor:hot")["total"] == 27
        assert rep["total"] == 0                               # the three shared orgs lost their second group
        assert c.get("/api/insights/lifelines?limit=1").json()["rows"][0]["id"] == "actor:hot"
        full = c.get("/api/insights/repeat-victims").json()
        assert full["total"] == 3 and full["rows"][0]["claims"][0]["actor"] in {"Hot", "Other"}
    finally:
        Q.DATA = orig
