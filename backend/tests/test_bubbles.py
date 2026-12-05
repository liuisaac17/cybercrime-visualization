"""GET /api/crime/bubbles: the biggest breaches per year, for the bubble chart on the Breaches tab."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import crime_api
from app.models import (Actor, Base, CredentialBreach, Group, HealthBreach, OrgMatch, Source, StateBreach, Victim)

ALL = {"start": "2000-01-01", "end": "2030-12-31"}


def make_app(s: Session) -> TestClient:
    def db():
        yield s
    app = FastAPI()
    app.include_router(crime_api.make_router(db, lambda s, k, fn: fn()))
    return TestClient(app)


@pytest.fixture
def empty(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'empty.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield make_app(s)


@pytest.fixture
def loaded(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'full.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        src = Source(name="fixture", kind="archive", layer="statistics")
        s.add(src)
        s.flush()
        sid = src.id
        s.add(Actor(id="actor:akira", name="Akira", kind="ransomware", aliases=[]))
        hhs = [("Change Healthcare", "Business Associate", 192_700_000, "2024-07-19", "Hacking/IT Incident", "Network Server"),
               ("Small Clinic", "Healthcare Provider", 1_000, "2024-03-01", "Theft", "Laptop"),
               ("Mid Plan", "Health Plan", 50_000, "2024-05-05", "Hacking/IT Incident", "Email"),
               ("Zero Size", "Healthcare Provider", 0, "2024-06-06", "Loss", "Paper"),
               ("No Size", None, None, "2024-06-07", None, None),
               ("Ancient", "Healthcare Provider", 700, "2019-02-02", "Loss", "Paper/Films")]
        for i, (e, et, n, d, bt, loc) in enumerate(hhs, 1):
            s.add(HealthBreach(id=i, entity=e, state="MN", entity_type=et, individuals=n, submitted=d, breach_type=bt, location=loc,
                               status="archive", source_id=sid))
        s.add_all([StateBreach(id="WA:1", state="WA", organization="Org A", submitted="2024-04-01", attack_type="Ransomware", residents=3000,
                               industry="Retail", cause="Cyberattack", source_id=sid),
                   StateBreach(id="WA:2", state="WA", organization="Org B", submitted="2024-05-01", attack_type=None, residents=500,
                               cause="Theft or Mistake", source_id=sid),
                   StateBreach(id="WA:3", state="WA", organization="Org C", submitted="2022-05-01", attack_type="Phishing", residents=9,
                               source_id=sid)])
        s.add_all([
            CredentialBreach(name="Real", title="Real Site", domain="real.example", breach_date="2024-02-01", pwn_count=1_000_000,
                             data_classes=["Email addresses", "Passwords"], is_verified=True, source_id=sid),
            CredentialBreach(name="Fake", title="Fake", breach_date="2024-06-01", pwn_count=5_000_000, data_classes=["Email addresses"],
                             is_verified=True, is_fabricated=True, source_id=sid),
            CredentialBreach(name="Spam", title="Spam", breach_date="2024-09-09", pwn_count=9_000_000, data_classes=["Email addresses"],
                             is_verified=True, is_spam_list=True, source_id=sid),
            CredentialBreach(name="Steal", title="Stealer", breach_date="2024-10-01", pwn_count=2_000, data_classes=["Passwords"],
                             is_verified=False, is_stealer_log=True, source_id=sid),
            CredentialBreach(name="Sens", title="Sensitive", breach_date="2024-11-01", pwn_count=3_000, data_classes=["Emails"],
                             is_verified=True, is_sensitive=True, source_id=sid),
            CredentialBreach(name="Unv", title="Unverified", breach_date="2023-01-01", pwn_count=40, data_classes=[], is_verified=False,
                             source_id=sid)])
        g = Group(slug="akira", display_name="Akira")
        s.add(g)
        s.flush()
        v = Victim(fingerprint="f1", group_id=g.id, title="Change Healthcare", norm_title="change healthcare", title_kind="org",
                   discovered=datetime(2024, 4, 8, tzinfo=timezone.utc), actor_id="actor:akira")
        s.add(v)
        s.flush()
        s.add_all([OrgMatch(dataset="hhs-ocr-breaches", record_ref="1", record_name="Change Healthcare", record_date="2024-07-19",
                            victim_id=v.id, victim_title="Change Healthcare", claim_date="2024-04-08", actor_id="actor:akira",
                            org_key="changehealthcare", days_apart=-100),
                   OrgMatch(dataset="wa-ag-breaches", record_ref="WA:1", record_name="Org A", victim_id=v.id, victim_title="x",
                            claim_date="2024-04-02", actor_id="actor:akira", org_key="orga")])
        s.commit()
        yield make_app(s)


def get(c, **p):
    r = c.get("/api/crime/bubbles", params={**ALL, **p})
    assert r.status_code == 200, r.text
    return r.json()


def test_hhs_ordering_and_totals(loaded):
    d = get(loaded)
    assert d["source"] == "hhs" and d["loaded"] is True
    assert d["unit"] == "people affected" and d["unit_short"] == "people"
    assert d["updated"] == "2024-07-19"
    assert [y["year"] for y in d["years"]] == [2024, 2019]
    y24 = d["years"][0]
    assert [i["name"] for i in y24["items"]] == ["Change Healthcare", "Mid Plan", "Small Clinic"]   # size desc, zero and null left out
    assert y24["count"] == 5 and y24["records"] == 192_700_000 + 50_000 + 1_000
    assert "500 or more" in d["caveat"]


def test_per_year_cap(loaded):
    d = get(loaded, per_year=2)
    assert [i["name"] for i in d["years"][0]["items"]] == ["Change Healthcare", "Mid Plan"]
    assert d["years"][0]["count"] == 5                      # the cap limits items, not the year's totals
    assert loaded.get("/api/crime/bubbles", params={**ALL, "per_year": 41}).status_code == 422
    assert loaded.get("/api/crime/bubbles", params={**ALL, "per_year": 0}).status_code == 422


def test_window_filters_years_and_records(loaded):
    d = get(loaded, start="2024-04-01", end="2024-12-31")
    assert [y["year"] for y in d["years"]] == [2024]
    assert [i["name"] for i in d["years"][0]["items"]] == ["Change Healthcare", "Mid Plan"]
    assert d["updated"] == "2024-07-19"                      # latest record in the table, not in the window
    assert get(loaded, start="2010-01-01", end="2010-12-31")["years"] == []


def test_hhs_facets_and_leak_site(loaded):
    d = get(loaded)
    f = {x["key"]: x for x in d["facets"]}
    assert f["sector"]["label"] == "organisation" and f["method"]["label"] == "method"
    assert set(f["sector"]["values"]) == {"Business Associate", "Health Plan", "Healthcare Provider"}
    assert f["method"]["values"][0] == "Hacking/IT Incident"            # most items first
    top = d["years"][0]["items"][0]
    assert top["id"] == "1" and top["sector"] == "Business Associate" and top["method"] == "Hacking/IT Incident"
    assert top["detail"] == "Network Server" and top["date"] == "2024-07-19" and top["size"] == 192_700_000
    assert top["leak_site"] == {"actor_id": "actor:akira", "actor_name": "Akira", "claim_date": "2024-04-08"}
    assert d["years"][0]["items"][1]["leak_site"] is None


def test_wa_mapping_and_leak_site_uses_its_own_dataset(loaded):
    d = get(loaded, source="wa")
    assert d["unit"] == "Washington residents" and "Washington residents" in d["caveat"]
    items = d["years"][0]["items"]
    assert [i["name"] for i in items] == ["Org A", "Org B"]
    assert items[0]["method"] == "Ransomware" and items[0]["sector"] == "Retail" and items[0]["detail"] == "Cyberattack"
    assert items[1]["method"] == "Theft or Mistake" and items[1]["sector"] == "Unknown"     # attack type missing: the cause
    assert items[0]["leak_site"]["claim_date"] == "2024-04-02"                              # the wa-ag-breaches match, not the hhs one
    assert items[1]["leak_site"] is None
    assert [f["label"] for f in d["facets"]] == ["industry", "method"]


def test_hibp_facets_and_flagged_exclusion(loaded):
    d = get(loaded, source="hibp")
    assert d["unit"] == "accounts"
    names = [i["name"] for y in d["years"] for i in y["items"]]
    assert "Fake" not in names and "Spam" not in names
    y24 = d["years"][0]
    assert y24["count"] == 3 and y24["records"] == 1_000_000 + 2_000 + 3_000    # flagged rows are not counted at all
    kinds = {i["name"]: (i["sector"], i["method"]) for y in d["years"] for i in y["items"]}
    assert kinds["Real Site"] == ("Verified breach", "Passwords exposed")
    assert kinds["Stealer"] == ("Stealer log", "Passwords exposed")
    assert kinds["Sensitive"] == ("Sensitive", "No passwords")
    assert kinds["Unverified"] == ("Unverified", "No passwords")
    assert d["years"][0]["items"][0]["id"] == "Real" and d["years"][0]["items"][0]["detail"] == "real.example"
    assert all(i["leak_site"] is None for y in d["years"] for i in y["items"])
    assert [f["label"] for f in d["facets"]] == ["kind", "passwords"]
    flagged = get(loaded, source="hibp", include_flagged="true")
    assert [i["name"] for i in flagged["years"][0]["items"]][:2] == ["Spam", "Fake"]


def test_default_and_bad_source(loaded):
    assert get(loaded)["source"] == "hhs"
    assert loaded.get("/api/crime/bubbles", params={**ALL, "source": "nope"}).status_code == 422
    assert loaded.get("/api/crime/bubbles", params={"start": "2025-01-01", "end": "2024-01-01"}).status_code == 422


@pytest.mark.parametrize("source", ["hhs", "wa", "hibp"])
def test_empty_table_shape(empty, source):
    d = get(empty, source=source)
    assert d["loaded"] is False and d["years"] == [] and d["facets"] == [] and d["source"] == source
    assert d["unit"] and d["caveat"] and d["title"]
