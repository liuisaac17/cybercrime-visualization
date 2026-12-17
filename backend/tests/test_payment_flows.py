"""GET /api/crime/payment-flows (app/crime_api.py): family -> year flows from Ransomwhere payments."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import crime_api
from app.models import Actor, Base, Source, Wallet, WalletTx


def make_app(s: Session) -> TestClient:
    def db():
        yield s
    app = FastAPI()
    app.include_router(crime_api.make_router(db, lambda s, k, fn: fn()))
    return TestClient(app)


@pytest.fixture
def session(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'pf.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        src = Source(name="fixture", kind="archive", layer="statistics")
        s.add(src)
        s.flush()
        s.info = {"sid": src.id}
        yield s


_tx = iter(range(10 ** 6))


def tx(s, addr, year, usd, month=6):
    s.add(WalletTx(chain="btc", address=addr, txid=f"t{next(_tx)}", time=datetime(year, month, 15, tzinfo=timezone.utc),
                   amount=1, usd=usd, source_id=s.info["sid"]))


def wallet(s, addr, family=None, actor=None, source_id=None):
    s.add(Wallet(source_id=source_id or s.info["sid"], chain="btc", address=addr, family_raw=family, actor_id=actor))


def get(s):
    return make_app(s).get("/api/crime/payment-flows")


def test_empty_database_is_not_loaded(session):
    r = get(session)
    assert r.status_code == 200
    d = r.json()
    assert d["loaded"] is False and d["families"] == [] and d["years"] == [] and d["links"] == []
    assert d["total_usd"] == 0 and d["total_payments"] == 0 and d["unlabeled_share"] is None and d["recent"] is None
    assert d["caveats"][0].startswith("Ransomwhere lists only payments")


def test_dedup_by_address_actor_label_wins_and_unlabeled_pooled(session):
    s = session
    s.add_all([Actor(id="actor:conti", name="Conti", kind="ransomware", aliases=[]),
               Actor(id="actor:akira", name="Akira", kind="ransomware", aliases=[])])
    other = Source(name="second", kind="archive", layer="statistics")
    s.add(other)
    s.flush()
    wallet(s, "w1", family="conti-raw")                                   # same address listed twice: the actor-linked row wins
    wallet(s, "w1", family="Conti", actor="actor:conti", source_id=other.id)
    wallet(s, "w2", family="Akira Group")                                 # not linked: family_raw is the label
    wallet(s, "w3", family="Unlabeled")
    wallet(s, "w4", family="  unlabeled ")
    wallet(s, "w5", family="")
    wallet(s, "w6", family=None)
    # w7 has payments but no wallet row at all
    for addr, usd in [("w1", 100.0), ("w1", 50.0), ("w2", 30.0), ("w3", 10.0), ("w4", 5.0), ("w5", 3.0), ("w6", 2.0), ("w7", 8.0)]:
        tx(s, addr, 2021, usd)
    tx(s, "w1", 2022, 200.0)
    s.commit()
    d = get(s).json()
    assert d["loaded"] is True and d["total_payments"] == 9 and d["total_usd"] == pytest.approx(408.0)
    fam = {f["key"]: f for f in d["families"]}
    assert fam["actor:conti"] == {"key": "actor:conti", "label": "Conti", "actor_id": "actor:conti", "usd": 350.0, "payments": 3}
    assert fam["family:Akira Group"]["label"] == "Akira Group" and fam["family:Akira Group"]["actor_id"] is None
    assert "family:conti-raw" not in fam                                  # de-duplicated: one label per address
    un = fam["unlabeled"]
    assert un["label"] == "Unlabelled" and un["usd"] == pytest.approx(28.0) and un["payments"] == 5      # Unlabeled, blank, null, no wallet
    assert d["unlabeled_share"] == pytest.approx(28 / 408)
    assert [f["key"] for f in d["families"]] == ["actor:conti", "family:Akira Group", "unlabeled"]     # usd desc, unlabeled last
    assert (d["first"], d["last"]) == ("2021-06-15", "2022-06-15")
    assert [(y["year"], y["payments"]) for y in d["years"]] == [(2021, 8), (2022, 1)]


def test_top_eight_other_with_count_and_links_sum_to_totals(session):
    s = session
    for i in range(11):
        wallet(s, f"f{i}", family=f"Family {i:02d}")
        tx(s, f"f{i}", 2020 + i % 3, 1000.0 - i * 10)                      # usd strictly decreasing with i
        tx(s, f"f{i}", 2023, 1.0)
    wallet(s, "zero", family="Zero dollars")
    tx(s, "zero", 2020, 0.0)                                                # usd 0: dropped from families and links
    tx(s, "ghost", 2019, 7.0)                                               # unlabeled, in a year of its own
    s.commit()
    d = get(s).json()
    keys = [f["key"] for f in d["families"]]
    assert keys[:8] == [f"family:Family {i:02d}" for i in range(8)] and keys[8:] == ["other", "unlabeled"]
    other = d["families"][8]
    assert other["label"] == "Other labelled families" and other["count"] == 3 and other["actor_id"] is None
    assert other["usd"] == pytest.approx(sum(1001.0 - i * 10 for i in (8, 9, 10))) and other["payments"] == 6
    assert "Zero dollars" not in [f["label"] for f in d["families"]]
    assert d["total_payments"] == 11 * 2 + 2
    assert sum(f["usd"] for f in d["families"]) == pytest.approx(d["total_usd"])
    assert sum(l["usd"] for l in d["links"]) == pytest.approx(d["total_usd"])
    assert sum(l["payments"] for l in d["links"]) == sum(f["payments"] for f in d["families"])
    assert all(l["usd"] > 0 for l in d["links"]) and {l["family"] for l in d["links"]} <= set(keys)
    for f in d["families"]:                                                 # each family's links add up to the family
        assert sum(l["usd"] for l in d["links"] if l["family"] == f["key"]) == pytest.approx(f["usd"])
    assert [y["year"] for y in d["years"]] == [2019, 2020, 2021, 2022, 2023]
    assert sum(y["usd"] for y in d["years"]) == pytest.approx(d["total_usd"])


def test_recent_and_caveats(session):
    s = session
    wallet(s, "a", family="Alpha")
    tx(s, "a", 2018, 10.0)
    tx(s, "a", 2023, 20.0)
    tx(s, "a", 2024, 30.0, month=9)
    s.commit()
    d = get(s).json()
    assert d["recent"] == {"since": 2023, "payments": 2, "usd": pytest.approx(50.0)}
    assert d["last"] == "2024-09-15" and d["caveats"][-1].startswith("The data ends 2024-09-15:")
    assert len(d["caveats"]) == 3 and "closing price" in d["caveats"][1]


def test_no_unlabeled_family_when_all_labelled(session):
    s = session
    wallet(s, "a", family="Alpha")
    tx(s, "a", 2022, 10.0)
    s.commit()
    d = get(s).json()
    assert [f["key"] for f in d["families"]] == ["family:Alpha"] and d["unlabeled_share"] == 0.0
