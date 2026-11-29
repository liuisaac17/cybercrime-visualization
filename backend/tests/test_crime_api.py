"""The crime statistics API (app/crime_api.py): shapes, windows, empty tables, no double counting, safe links."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import crime_api, crimedata
from app.models import (Actor, Base, CodedIncident, ComplaintStat, CredentialBreach, CryptoHack, FraudReportStat, Group, HealthBreach,
                        OrgMatch, PhishingMonthly, PoliticalIncident, Sanction, SecDisclosure, Source, StateBreach, Victim,
                        Vulnerability, Wallet, WalletTx)

ENDPOINTS = ["summary", "complaints", "breaches", "phishing", "attacks", "crypto", "sanctions", "matches", "exploited"]
WINDOW = {"start": "2024-01-01", "end": "2024-12-31"}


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
        s.add_all([Actor(id="actor:lazarus", name="Lazarus", kind="threat-group", aliases=[]),
                   Actor(id="actor:akira", name="Akira", kind="ransomware", aliases=[])])
        ic3 = [(2021, "Phishing", "phishing", 100, 10), (2021, "Spoofing", "phishing", 50, 5), (2021, "Phishing/Spoofing", "phishing", 140, 14),
               (2025, "Phishing/Spoofing", "phishing", 200, 20), (2024, "Identity Theft", "identity-theft", 300, 3000),
               (2025, "Identity Theft", "identity-theft", 400, 4000), (2025, "Harassment/Stalking", "harassment", 70, 700),
               (2020, "DoS/TDoS", "dos", 1000, 10), (2021, "DoS/TDoS", "dos", 900, 9), (2025, "Other", None, 5, 50)]
        s.add_all(ComplaintStat(year=y, crime_type=t, family=f, complaints=c, losses_usd=loss, reports=[y], source_id=sid) for y, t, f, c, loss in ic3)
        long_text = "Ransomware attack. " + "word " * 200
        hhs = [("Change Healthcare", "MN", "Business Associate", 192_700_000, "2024-07-19", "Hacking/IT Incident", "Network Server", "archive", long_text, ["ransomware"]),
               ("Small Clinic", "TX", "Healthcare Provider", 1_000, "2024-03-01", "Theft", "Laptop", "archive", "A laptop was stolen.", []),
               ("Old Plan", "CA", "Health Plan", 5_000, "2023-05-05", "Hacking/IT Incident", "Email", "under-investigation", None, None),
               ("Ancient", "NY", "Healthcare Provider", 700, "2019-02-02", "Loss", "Paper/Films", "archive", "Lost.", ["phishing"])]
        for i, (e, st, et, n, d, bt, loc, status, desc, m) in enumerate(hhs, 1):
            s.add(HealthBreach(id=i, entity=e, state=st, entity_type=et, individuals=n, submitted=d, breach_type=bt, location=loc,
                               business_associate=False, description=desc, status=status, mentions=m, source_id=sid))
        for name, d, n, fab, spam in (("Real", "2024-02-01", 1_000_000, False, False), ("Fake", "2024-06-01", 5_000_000, True, False),
                                      ("Spam", "2024-09-09", 9_000_000, False, True), ("Older", "2022-01-01", 50, False, False)):
            s.add(CredentialBreach(name=name, title=name, domain=f"{name.lower()}.example", breach_date=d, added_date=d, pwn_count=n,
                                   data_classes=["Email addresses", "Passwords"], description="x", is_verified=True, is_fabricated=fab,
                                   is_spam_list=spam, source_id=sid))
        s.add_all([StateBreach(id="WA:1", state="WA", organization="Org A", submitted="2024-04-01", attack_type="Ransomware", residents=3000,
                               days_to_identify=10, days_to_notify=40, cause="Cyberattack", families=["ransomware"], source_id=sid),
                   StateBreach(id="WA:2", state="WA", organization="Org B", submitted="2024-05-01", attack_type="Phishing", residents=500,
                               days_to_identify=30, days_to_notify=50, families=["phishing"], source_id=sid),
                   StateBreach(id="WA:3", state="WA", organization="Org C", submitted="2022-05-01", attack_type="Phishing", residents=9, source_id=sid)])
        s.add_all([SecDisclosure(accession="0001-24-000001", company="Acme Corp", ticker="ACME", cik="1", form="8-K", filed="2024-05-10",
                                 items=["1.05"], url="https://www.sec.gov/Archives/edgar/data/1/x.htm", actor_id="actor:akira", source_id=sid),
                   SecDisclosure(accession="0001-24-000002", company="Evil Link Inc", form="8-K/A", filed="2023-05-10", items=["1.05"],
                                 url="javascript:alert(1)", source_id=sid)])
        s.add_all([Sanction(uid=1, name="Ivan Bad", kind="individual", programs=["CYBER2", "RUSSIA-EO14024"], aliases=["i"], linked_to=["Akira"],
                            crypto_addresses=[{"currency": "XBT", "address": "bc1x"}, {"currency": "ETH", "address": "0x1"}],
                            countries=["RU"], remarks="r", actor_id="actor:akira", source_id=sid),
                   Sanction(uid=2, name="Bad Co", kind="entity", programs=["CYBER2"], crypto_addresses=[], source_id=sid)])
        s.add_all([CryptoHack(id="2024-02-21:bybit", date="2024-02-21", name="Bybit", classification="Key Compromise", technique="Phishing",
                              amount_usd=1.5e9, returned_usd=1e6, chains=["Ethereum"], bridge=False, reference="https://example.org/bybit",
                              actor_id="actor:lazarus", source_id=sid),
                   CryptoHack(id="2024-03-01:bridge", date="2024-03-01", name="Bridge X", classification="Bridge", technique="Exploit",
                              amount_usd=2e6, returned_usd=0, bridge=True, reference="ftp://not-web", source_id=sid),
                   CryptoHack(id="2020-03-01:old", date="2020-03-01", name="Old", amount_usd=10, source_id=sid)])
        s.add_all([PoliticalIncident(id="e1", name="DDoS on ministry", start_date="2024-03-05", incident_types=["DDoS"], receiver_countries=["UA", "PL"],
                                     receiver_categories=["State institutions"], initiator_categories=["Non-state-group"], attributed=True,
                                     description="d", actor_id="actor:lazarus", source_id=sid),
                   PoliticalIncident(id="e2", name="Espionage", start_date="2024-06-05", incident_types=["Data theft"], receiver_countries=["UA"],
                                     attributed=False, source_id=sid),
                   PoliticalIncident(id="e3", name="Old DDoS", start_date="2019-06-05", incident_types=["DDoS"], receiver_countries=["DE"], source_id=sid)])
        s.add_all([FraudReportStat(month="2024-01", category="Phishing", family="phishing", method="Email", region="Ontario", complaint_type="Victim",
                                   reports=10, victims=8, loss_cad=100.0, source_id=sid),
                   FraudReportStat(month="2024-02", category="Identity Fraud", family="identity-theft", method="Text message", region="Quebec",
                                   complaint_type="Victim", reports=5, victims=5, loss_cad=50.0, source_id=sid),
                   FraudReportStat(month="2022-02", category="Phishing", family="phishing", method="Email", region="Ontario", complaint_type="Attempt",
                                   reports=99, victims=0, loss_cad=0.0, source_id=sid)])
        s.add_all([PhishingMonthly(month="2024-01", brand="Apple ID", urls=100, hosts=40, source_id=sid),
                   PhishingMonthly(month="2024-02", brand="Apple ID", urls=50, hosts=20, source_id=sid),
                   PhishingMonthly(month="2024-02", brand="Amazon", urls=70, hosts=30, source_id=sid),
                   PhishingMonthly(month="2020-02", brand="Old Brand", urls=7, hosts=3, source_id=sid)])
        s.add_all([CodedIncident(id="v1", year=2024, month=3, country="US", industry="Retail", actors=["External"], actions=["Hacking"],
                                 varieties=["DoS"], families=["dos"], summary="DoS on a shop", reference="https://example.org/v1", sub_source=None, source_id=sid),
                   CodedIncident(id="v2", year=2024, month=4, families=["data-breach"], varieties=[], reference="javascript:x", sub_source="phidbr", source_id=sid),
                   CodedIncident(id="v3", year=2018, families=["ransomware", "data-breach"], sub_source="priority", source_id=sid)])
        s.add_all([Vulnerability(cve="CVE-2024-1", vendor="Ivanti", product="Connect", kev_added="2024-02-02", kev_ransomware="Known"),
                   Vulnerability(cve="CVE-2024-2", vendor="Ivanti", product="Other", kev_added="2024-03-02", kev_ransomware="Unknown"),
                   Vulnerability(cve="CVE-2022-3", vendor="Microsoft", product="Win", kev_added="2022-03-02", kev_ransomware="Unknown")])
        s.add_all([Wallet(source_id=sid, chain="btc", address="bc1abc", family_raw="Akira", actor_id="actor:akira"),
                   WalletTx(chain="btc", address="bc1abc", txid="t1", time=datetime(2023, 5, 1, tzinfo=timezone.utc), amount=1, usd=30000.0, source_id=sid),
                   WalletTx(chain="btc", address="bc1abc", txid="t2", time=datetime(2024, 5, 1, tzinfo=timezone.utc), amount=2, usd=120000.0, source_id=sid)])
        g = Group(slug="akira", display_name="Akira")
        s.add(g)
        s.flush()
        v = Victim(fingerprint="f1", group_id=g.id, title="Acme Corp", norm_title="acme corp", title_kind="org", discovered=datetime(2024, 5, 12, tzinfo=timezone.utc),
                   published="2024-05-12", actor_id="actor:akira", org_key="acme")
        s.add(v)
        s.flush()
        s.add(OrgMatch(dataset="sec-8k-105", record_ref="0001-24-000001", record_name="Acme Corp", record_date="2024-05-10", victim_id=v.id,
                       victim_title="Acme Corp", claim_date="2024-05-12", actor_id="actor:akira", org_key="acme", days_apart=2))
        s.commit()
        yield make_app(s)


def get(c, name, **params):
    r = c.get(f"/api/crime/{name}", params=params)
    assert r.status_code == 200, (name, r.text[:300])
    return r.json()


# ------------------------------------------------------------------ shapes
def test_every_endpoint_answers_with_its_shape(loaded):
    for name in ENDPOINTS:
        j = get(loaded, name, **WINDOW)
        assert isinstance(j["sources"], list) and j["sources"], name
    cx = get(loaded, "complaints", **WINDOW)
    assert {"ic3", "cafc", "loaded", "caveats"} <= set(cx) and cx["ic3"]["families"] and cx["cafc"]["window"]["by_family"]
    b = get(loaded, "breaches", **WINDOW)
    assert {"hhs", "wa", "hibp", "sec", "caveats"} <= set(b) and b["hhs"]["by_year_type"] and b["wa"]["by_year_attack"]
    a = get(loaded, "attacks", **WINDOW)
    assert {"eurepoc", "vcdb", "ic3_dos"} <= set(a)
    c = get(loaded, "crypto", **WINDOW)
    assert {"defillama", "ransomwhere", "ofac"} <= set(c)
    s = get(loaded, "summary", **WINDOW)
    assert {"cards", "coverage", "headline"} <= set(s)


def test_start_after_end_is_refused(loaded):
    assert loaded.get("/api/crime/summary", params={"start": "2024-12-31", "end": "2024-01-01"}).status_code == 422
    assert loaded.get("/api/crime/summary", params={"start": "nope"}).status_code == 422


# ------------------------------------------------------------------ windows
def test_window_figures_follow_the_window_and_series_keep_history(loaded):
    b = get(loaded, "breaches", **WINDOW)
    assert b["hhs"]["window"]["breaches"] == 2 and b["hhs"]["window"]["individuals"] == 192_701_000
    assert [r["year"] for r in b["hhs"]["individuals_by_year"]] == [2019, 2023, 2024]          # all history, whatever the window
    top = b["hhs"]["largest"][0]
    assert top["entity"] == "Change Healthcare" and top["individuals"] == 192_700_000 and top["submitted"] == "2024-07-19"
    assert len(top["description"]) <= 600 and top["description"].endswith("…")
    assert [r["entity"] for r in b["hhs"]["largest"]] == ["Change Healthcare", "Small Clinic"]   # 2023 and 2019 are outside
    assert b["hhs"]["window"]["by_state"][0]["state"] in ("MN", "TX")
    whole = get(loaded, "breaches")
    assert whole["hhs"]["window"]["breaches"] == 4
    narrow = get(loaded, "breaches", start="2019-01-01", end="2019-12-31")
    assert narrow["hhs"]["window"]["breaches"] == 1
    # Washington
    assert b["wa"]["window"]["notices"] == 2 and b["wa"]["window"]["median_days_identify"] == 20 and b["wa"]["window"]["median_days_notify"] == 45
    # SEC: only the filing inside the window
    assert [r["company"] for r in b["sec"]["rows"]] == ["Acme Corp"] and b["sec"]["window"]["filings"] == 1
    # JPCERT, CAFC, EuRepoC, DeFiLlama, KEV
    p = get(loaded, "phishing", **WINDOW)
    assert p["jpcert"]["window"]["urls"] == 220 and p["jpcert"]["top_brands"][0] == {"brand": "Apple ID", "urls": 150}
    assert p["jpcert"]["top_brands_all"][-1]["brand"] == "Old Brand" and len(p["jpcert"]["monthly"]) == 3
    cx = get(loaded, "complaints", **WINDOW)
    assert cx["cafc"]["window"]["reports"] == 15 and cx["cafc"]["window"]["loss_cad"] == 150.0
    assert len(cx["cafc"]["monthly"]) == 3
    at = get(loaded, "attacks", **WINDOW)
    assert at["eurepoc"]["window"]["incidents"] == 2 and [d["id"] for d in at["eurepoc"]["ddos"]] == ["e1"]
    assert {r["a2"]: r["incidents"] for r in at["eurepoc"]["window"]["by_country"]} == {"UA": 2, "PL": 1}
    assert at["vcdb"]["window"]["incidents"] == 2 and [d["id"] for d in at["vcdb"]["dos"]] == ["v1"]
    assert {r["sub_source"] for r in at["vcdb"]["sub_source"]} == {"general", "phidbr", "priority"}
    assert [r["year"] for r in at["ic3_dos"]] == [2020, 2021]
    cr = get(loaded, "crypto", **WINDOW)
    assert cr["defillama"]["window"]["hacks"] == 2 and cr["defillama"]["largest"][0]["name"] == "Bybit"
    assert cr["defillama"]["largest"][0]["actor_name"] == "Lazarus"
    assert [r["year"] for r in cr["defillama"]["by_year"]] == [2020, 2024]
    assert cr["ransomwhere"]["window"] == {"payments": 1, "usd": 120000.0} and [r["year"] for r in cr["ransomwhere"]["by_year"]] == [2023, 2024]
    assert cr["ransomwhere"]["by_actor"][0]["name"] == "Akira" and cr["ofac"]["crypto_addresses"] == 2
    ex = get(loaded, "exploited", **WINDOW)
    assert ex["window"] == {"added": 2, "ransomware_known": 1} and ex["top_vendors"][0] == {"vendor": "Ivanti", "added": 2}


def test_hibp_leaves_out_fabricated_and_spam_lists_unless_asked(loaded):
    h = get(loaded, "breaches", **WINDOW)["hibp"]
    assert h["window"]["breaches"] == 1 and h["window"]["accounts"] == 1_000_000
    assert h["window"]["excluded"]["breaches"] == 2 and "fabricated" in h["window"]["excluded"]["why"]
    assert [r["title"] for r in h["largest"]] == ["Real"]
    h = get(loaded, "breaches", include_flagged="true", **WINDOW)["hibp"]
    assert h["window"]["breaches"] == 3 and h["window"]["accounts"] == 15_000_000
    assert "fabricated" in next(r for r in h["largest"] if r["title"] == "Fake")["flags"]


# ------------------------------------------------------------------ IC3 without double counting
def test_ic3_family_series_never_adds_overlapping_types(loaded):
    fams = {f["id"]: f for f in get(loaded, "complaints")["ic3"]["families"]}
    ph = {r["year"]: r for r in fams["phishing"]["series"]}
    assert ph[2021]["complaints"] == 140 and ph[2021]["types"] == ["Phishing/Spoofing"]       # not 100 + 50 + 140
    assert ph[2021]["losses_usd"] == 14 and ph[2025]["complaints"] == 200
    assert {r["crime_type"] for r in get(loaded, "complaints")["ic3"]["types"] if r["year"] == 2021} >= {"Phishing", "Spoofing"}   # still listed alone
    assert fams["identity-theft"]["series"][-1] == {"year": 2025, "complaints": 400, "losses_usd": 4000, "types": ["Identity Theft"]}
    assert None not in fams and "Other" not in str(fams)                                  # crime types with no family are not a family


def test_the_overlap_free_fallback_matches_when_crimedata_has_no_series_function(loaded, monkeypatch):
    monkeypatch.delattr(crimedata, "complaint_family_series", raising=False)
    j = get(loaded, "complaints")
    assert j["ic3"]["method"] == "overlap-free fallback"
    ph = {r["year"]: r for r in next(f for f in j["ic3"]["families"] if f["id"] == "phishing")["series"]}
    assert ph[2021]["complaints"] == 140 and ph[2021]["types"] == ["Phishing/Spoofing"]


def test_a_family_series_marks_where_crime_types_changed(loaded):
    ph = next(f for f in get(loaded, "complaints")["ic3"]["families"] if f["id"] == "phishing")
    assert ph["breaks"] == [] or all("year" in b for b in ph["breaks"])
    rows = [(2020, "Harassment/Stalking", "harassment", 10, 1), (2021, "Harassment/Stalking", "harassment", 11, 1),
            (2021, "Threats of Violence", "harassment", 5, 1)]
    fs = crime_api._fallback_family_series(rows)
    assert fs["families"]["harassment"][2021]["complaints"] == 16 and fs["years"] == [2020, 2021]


# ------------------------------------------------------------------ links, URLs
def test_only_http_links_and_no_phishing_urls(loaded):
    b = get(loaded, "breaches")
    assert [r["url"] for r in b["sec"]["rows"]] == ["https://www.sec.gov/Archives/edgar/data/1/x.htm", None]    # javascript: dropped
    a = get(loaded, "attacks")
    assert next(d for d in a["vcdb"]["dos"] if d["id"] == "v1")["reference"] == "https://example.org/v1"
    cr = get(loaded, "crypto")
    assert next(r for r in cr["defillama"]["largest"] if r["name"] == "Bridge X")["reference"] is None   # ftp: dropped
    # nothing in any response looks like a phishing URL: the table has no URL column, and no string value is a web address
    assert [c.name for c in PhishingMonthly.__table__.columns if "url" in c.name] == ["urls"]
    p = get(loaded, "phishing")

    def walk(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                yield from walk(v, f"{path}.{k}")
        elif isinstance(o, list):
            for v in o:
                yield from walk(v, path)
        elif isinstance(o, str):
            yield path, o
    assert not [(p_, v) for p_, v in walk(p) if v.lower().startswith(("http:", "https:", "ftp:", "javascript:"))]
    s = get(loaded, "summary")
    assert all(c["homepage"] is None or c["homepage"].startswith(("http://", "https://")) for c in s["cards"])


# ------------------------------------------------------------------ summary
def test_summary_cards_coverage_and_headline(loaded):
    s = get(loaded, "summary", **WINDOW)
    cards = {c["id"]: c for c in s["cards"]}
    assert cards["eurepoc"]["noncommercial"] is True and cards["fbi-ic3"]["noncommercial"] is False
    assert cards["hhs-ocr-breaches"]["rows"] == 4 and cards["hhs-ocr-breaches"]["first"] == "2019-02-02" and cards["hhs-ocr-breaches"]["last"] == "2024-07-19"
    assert cards["fbi-ic3"]["first"] == "2020-01-01" or cards["fbi-ic3"]["first"].startswith("2020")
    assert cards["hhs-ocr-breaches"]["loaded"] and "leak-sites" in cards and "cisa-kev" in cards and "ransomwhere" in cards
    cov = s["coverage"]
    assert [f["id"] for f in cov["families"]][:2] == ["ransomware", "phishing"] and "crypto-theft" in [f["id"] for f in cov["families"]]
    assert cov["cells"]["identity-theft"]["fbi-ic3"] == 2 and cov["cells"]["phishing"]["jpcert-phishurl"] == 4
    assert cov["cells"]["crypto-theft"]["defillama-hacks"] == 3
    h = s["headline"]
    assert h["ic3"]["latest_year"] == 2025 and h["ic3"]["identity_theft"]["series"][-1]["complaints"] == 400
    assert h["hhs"] == {"breaches": 2, "individuals": 192_701_000} and h["hibp"] == {"breaches": 1, "accounts": 1_000_000}
    assert h["sec"] == {"filings": 1} and h["matches"] == {"matches": 1} and h["sanctions"] == {"designations": 2}
    assert h["crypto"]["hacks"] == 2 and h["political"] == {"incidents": 2}


# ------------------------------------------------------------------ sanctions, matches
def test_sanctions_and_matches(loaded):
    sa = get(loaded, "sanctions")
    assert sa["total"] == 2 and sa["by_program"][0] == {"program": "CYBER2", "designations": 2}
    ivan = next(r for r in sa["rows"] if r["name"] == "Ivan Bad")
    assert ivan["crypto_addresses"] == 2 and ivan["actor_name"] == "Akira"
    m = get(loaded, "matches", **WINDOW)
    assert m["total"] == 1 and m["rows"][0]["record_name"] == "Acme Corp" and m["rows"][0]["actor_name"] == "Akira" and "check" in m["note"].lower()
    assert get(loaded, "matches", start="2023-01-01", end="2023-12-31")["total"] == 0


def test_official_helpers(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'h.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        s.add(Actor(id="actor:akira", name="Akira", kind="ransomware", aliases=[]))
        s.add(SecDisclosure(accession="a1", company="Acme Corp", form="8-K", filed="2024-05-10", items=["1.05"], url="https://sec.gov/x", actor_id="actor:akira", source_id=1))
        s.add(HealthBreach(id=1, entity="Big Hospital", individuals=500_000, submitted="2024-05-11", breach_type="Hacking/IT Incident", status="archive", source_id=1))
        s.add(OrgMatch(dataset="sec-8k-105", record_ref="a1", record_name="Acme Corp", record_date="2024-05-10", victim_id=1, victim_title="Acme Corp",
                       claim_date="2024-05-12", actor_id="actor:akira", org_key="acme", days_apart=2))
        s.commit()
        rows = [{"actor": "actor:akira", "victim": "Acme Corp"}, {"actor": "actor:akira", "victim": "Other"}]
        crime_api.official_for_claims(s, rows)
        assert rows[0]["official"] == [{"dataset": "sec-8k-105", "record_name": "Acme Corp", "record_date": "2024-05-10"}] and rows[1]["official"] == []
        lane = crime_api.official_lane(s, "2024-01-01", "2024-12-31")
        assert [e["id"] for e in lane] == ["sec:a1", "hhs:1"]
        assert [e["id"] for e in crime_api.official_lane(s, "2024-01-01", "2024-12-31", "actor:akira")] == ["sec:a1"]
        x = crime_api.actor_extras(s, "actor:akira", "2024-01-01", "2024-12-31")
        assert x["sec_filings"][0]["company"] == "Acme Corp" and x["official_matches"][0]["days_apart"] == 2 and x["sanctions"] == []


# ------------------------------------------------------------------ nothing loaded
def test_empty_tables_answer_honestly(empty):
    for name in ENDPOINTS:
        j = get(empty, name, **WINDOW)
        assert "sources" in j
    assert get(empty, "complaints")["loaded"] == {"fbi-ic3": False, "cafc-fraud": False}
    b = get(empty, "breaches")
    assert b["hhs"]["window"] is None and b["hibp"]["window"] is None and b["wa"]["by_year_attack"] == [] and b["sec"]["rows"] == []
    assert get(empty, "attacks")["ic3_dos"] == [] and get(empty, "attacks")["eurepoc"]["window"] is None
    assert get(empty, "crypto")["ofac"] == {"crypto_addresses": 0, "designations": 0}
    s = get(empty, "summary")
    assert all(not c["loaded"] for c in s["cards"] if c["table"]) and s["headline"]["ic3"] is None and s["headline"]["hhs"] is None
    assert "crimedata fetch" in s["fetch_hint"] and get(empty, "matches")["rows"] == []


def test_missing_tables_do_not_break_the_api(tmp_path):
    """A database made before the newest tables existed: the endpoints answer from what is there."""
    eng = create_engine(f"sqlite:///{(tmp_path / 'old.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    for t in (OrgMatch, FraudReportStat, Sanction):
        t.__table__.drop(eng)
    with Session(eng) as s:
        c = make_app(s)
        for name in ENDPOINTS:
            assert c.get(f"/api/crime/{name}").status_code == 200, name


def test_opt_in_source_says_how_to_get_it_when_empty(empty, loaded):
    """DeFiLlama's terms forbid republishing, so the published database ships its table empty: say why and how."""
    assert "defillama-hacks" in crimedata.OPT_IN
    c = get(empty, "crypto")
    hint = c["opt_in"]["defillama-hacks"]
    assert "non-commercial" in hint and "forbid republishing" in hint
    assert "fetch --only defillama-hacks" in hint and "load --only defillama-hacks" in hint
    card = next(x for x in get(empty, "summary")["cards"] if x["id"] == "defillama-hacks")
    assert card["opt_in"] is True and card["loaded"] is False and "fetch --only defillama-hacks" in card["opt_in_hint"]
    # once the user has loaded it, no hint
    assert get(loaded, "crypto")["opt_in"] == {}
    assert next(x for x in get(loaded, "summary")["cards"] if x["id"] == "defillama-hacks")["opt_in_hint"] is None
