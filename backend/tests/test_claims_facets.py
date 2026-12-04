"""The filter popover's server side: multi-value claim filters, /claims/facets, and the same for News."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import queries as Q

BUNDLED = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"

# (date, claim id, actor, country, sector, victim, org, source mask, posts)
CLAIMS = [
    ("2026-03-01", 1, "actor:a", "DE", "health", "Alpha Klinik", None, 0b01, 1),
    ("2026-03-02", 2, "actor:a", "US", "health", "Beta Hospital", None, 0b11, 1),
    ("2026-03-03", 3, "actor:b", "DE", "retail", "Gamma Markt", None, 0b10, 1),
    ("2026-03-04", 4, "actor:b", None, None, "Delta Unknown", None, 0b01, 1),
    ("2026-03-05", 5, "actor:c", "FR", "retail", "Epsilon Boutique", None, 0b10, 1),
]


@pytest.fixture
def snap():
    return Q.Snapshot(version=(1,), dates=[c[0] for c in CLAIMS], claims=list(CLAIMS), sources=["old", "new"],
                      actors={"actor:a": {"name": "Aaa"}, "actor:b": {"name": "Bbb"}, "actor:c": {"name": "Ccc"}},
                      first="2026-03-01", last="2026-03-05")


W = ("2026-03-01", "2026-03-31")


def titles(res):
    return sorted(r["claim"] for r in res["rows"])


def facet(res, key):
    return next(f for f in res["facets"] if f["key"] == key)


def counts(res, key):
    return {v["v"]: v["n"] for v in facet(res, key)["values"]}


def test_claims_accept_several_values_per_filter(snap):
    assert Q.claims_list(snap, *W, actor="actor:a")["total"] == 2                       # one value still works
    assert Q.claims_list(snap, *W, actor="actor:a,actor:c")["total"] == 3               # any-of within a facet
    assert Q.claims_list(snap, *W, actor="actor:a,actor:b", country="DE")["total"] == 2  # all facets together
    assert Q.claims_list(snap, *W, country="DE,FR")["total"] == 3
    assert Q.claims_list(snap, *W, country="-")["total"] == 1                           # "-" = not recorded
    assert Q.claims_list(snap, *W, country="-,US")["total"] == 2
    assert Q.claims_list(snap, *W, sector="-")["total"] == 1
    assert Q.claims_list(snap, *W, seen="old")["total"] == 3
    assert Q.claims_list(snap, *W, seen="old,new")["total"] == 5                        # seen by any of them
    assert Q.claims_list(snap, *W, seen="new", actor="actor:a")["total"] == 1
    assert Q.claims_list(snap, *W, q="klinik", country="DE,US")["total"] == 1


def test_facet_counts_leave_out_their_own_selection(snap):
    base = Q.claims_facets(snap, *W)
    assert base["total"] == 5
    assert counts(base, "actor") == {"actor:a": 2, "actor:b": 2, "actor:c": 1}
    assert counts(base, "country") == {"DE": 2, "US": 1, "-": 1, "FR": 1}
    assert counts(base, "seen") == {"old": 3, "new": 3}
    assert [f["label"] for f in base["facets"]] == ["group", "country", "sector", "seen by"]
    res = Q.claims_facets(snap, *W, actor="actor:a", country="DE")
    assert res["total"] == 1
    # group counts see the country tick but not the group tick: you can add Bbb and Ccc
    assert counts(res, "actor") == {"actor:a": 1, "actor:b": 1}
    # country counts see the group tick but not the country tick
    assert counts(res, "country") == {"DE": 1, "US": 1}
    assert counts(res, "sector") == {"health": 1}                                       # both ticks apply
    assert facet(res, "actor")["values"][0]["label"] in ("Aaa", "Bbb")
    assert next(v for v in facet(base, "country")["values"] if v["v"] == "-")["label"] == "Not recorded"
    assert next(v for v in facet(base, "country")["values"] if v["v"] == "DE")["label"] == "Germany"


def test_selected_values_with_no_claims_stay_listed(snap):
    res = Q.claims_facets(snap, *W, actor="actor:c", country="DE")                      # Ccc has no German claim
    assert res["total"] == 0
    assert counts(res, "country")["DE"] == 0 and counts(res, "actor")["actor:c"] == 0   # present, count 0, so it can be unticked
    assert "actor:b" in counts(res, "actor")                                            # others still listed with real counts
    other = Q.claims_facets(snap, *W, country="FR")
    assert "actor:a" not in counts(other, "actor")                                      # an unselected zero is left out


def test_facets_apply_the_search_text_and_the_window(snap):
    res = Q.claims_facets(snap, *W, q="markt")
    assert res["total"] == 1 and counts(res, "country") == {"DE": 1}
    res = Q.claims_facets(snap, "2026-03-03", "2026-03-31")
    assert res["total"] == 3 and counts(res, "actor") == {"actor:b": 2, "actor:c": 1}


@pytest.fixture
def client(tmp_path, monkeypatch):
    if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
        pytest.skip("db/cti.sqlite not available")
    db = tmp_path / "cti.sqlite"
    shutil.copy(BUNDLED, db)
    monkeypatch.setenv("NEWS_BOOTSTRAP", "0")
    from app import api
    monkeypatch.setattr(api, "engine", create_engine(f"sqlite:///{db.as_posix()}"))
    with TestClient(api.app, base_url="http://localhost:8000") as c:
        yield c


def test_claims_api_multi_value_and_limits(client):
    w = {"start": "2025-11-28", "end": "2026-11-27"}
    fx = client.get("/api/claims/facets", params=w).json()
    assert fx["total"] > 0 and [f["key"] for f in fx["facets"]] == ["actor", "country", "sector", "seen"]
    top = counts(fx, "actor")
    a, b = sorted(top, key=lambda k: -top[k])[:2]
    one = client.get("/api/claims", params={**w, "actor": a, "limit": 1}).json()["total"]
    two = client.get("/api/claims", params={**w, "actor": f"{a},{b}", "limit": 1}).json()["total"]
    assert one == top[a] and two == top[a] + top[b]
    # the facet counts of a selected facet leave out its own selection
    sel = client.get("/api/claims/facets", params={**w, "actor": a}).json()
    assert counts(sel, "actor")[b] == top[b] and sel["total"] == top[a]
    assert counts(client.get("/api/claims/facets", params={**w, "country": "-"}).json(), "country")["-"] >= 0
    # the limits: at most 60 values of at most 120 characters
    assert client.get("/api/claims", params={**w, "actor": ",".join(f"x{i}" for i in range(61))}).status_code == 422
    assert client.get("/api/claims", params={**w, "actor": ",".join(f"x{i}" for i in range(60))}).status_code == 200
    assert client.get("/api/claims", params={**w, "country": "x" * 121}).status_code == 422
    assert client.get("/api/claims/facets", params={**w, "seen": ",".join(["a"] * 61)}).status_code == 422
