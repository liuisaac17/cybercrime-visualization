"""Batch 2 of the crime-statistics datasets (app/crimedata.py): Washington AG breach notices, SEC 8-K Item 1.05, OFAC
cyber sanctions, DeFiLlama hacks, EuRepoC, CAFC, and the links between them (actors, organisations, IC3 families).
Inline fixtures, no network."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import crimedata as cd
from app.models import (Actor, Base, ComplaintStat, CryptoHack, FraudReportStat, Group, HealthBreach, OrgMatch,
                        PoliticalIncident, Sanction, SecDisclosure, Source, StateBreach, Victim, Wallet)


@pytest.fixture
def s():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as ses:
        yield ses


def _commit(raw, ds_id, files):
    cd.commit_dataset(raw, ds_id, {"title": ds_id, "files": [cd.file_entry(n, b) for n, b in files.items()]}, files)


# ------------------------------------------------------------------ Washington
WA = [{"id": "1", "name": "Acme Corp", "datesubmitted": "2026-07-14T00:00:00.000", "dateaware": "2026-06-30T00:00:00.000",
       "datestart": "2026-06-01T00:00:00.000", "dateend": "2026-06-20T00:00:00.000", "databreachcause": "Cyberattack",
       "cyberattacktype": "Ransomware", "washingtoniansaffected": "1234", "industrytype": "Business", "businesstype": "Software",
       "year": "2027", "daystoidentifybreach": "29", "dayselapsedbeforenotification": "14"},
      {"id": "2", "name": "Skim Shop", "datesubmitted": "2025-01-02T00:00:00.000", "databreachcause": "Cyberattack",
       "cyberattacktype": "Skimmers", "washingtoniansaffected": "600", "industrytype": "Retail", "year": "2025"},
      {"id": "3", "name": "Lost Laptop LLC", "datesubmitted": "2025-03-04T00:00:00.000", "databreachcause": "Theft or Mistake",
       "washingtoniansaffected": "not a number"},
      {"id": "1", "name": "Duplicate", "datesubmitted": "2025-03-04T00:00:00.000"},
      {"name": "No id"}]


def test_wa_fiscal_year_trap_and_fields():
    rows = {r["id"]: r for r in cd.parse_wa(WA)}
    assert set(rows) == {"WA:1", "WA:2", "WA:3"}
    r = rows["WA:1"]
    assert r["submitted"] == "2026-07-14"                    # not the fiscal "year" 2027
    assert (r["aware"], r["started"], r["ended"]) == ("2026-06-30", "2026-06-01", "2026-06-20")
    assert r["residents"] == 1234 and r["industry"] == "Business / Software" and r["organization"] == "Acme Corp"
    assert r["families"] == ["ransomware", "data-breach"] and r["days_to_identify"] == 29 and r["days_to_notify"] == 14
    assert rows["WA:2"]["families"] == ["fraud", "data-breach"] and rows["WA:2"]["industry"] == "Retail"
    assert rows["WA:3"]["families"] == ["data-breach"] and rows["WA:3"]["residents"] is None and rows["WA:3"]["attack_type"] is None
    assert not any("year" in k for k in r)


def test_wa_load_and_provenance(s, tmp_path):
    arr = [{"id": str(i), "name": f"Org {i}", "datesubmitted": "2025-01-01T00:00:00.000"} for i in range(600)]
    _commit(tmp_path, "wa-ag-breaches", {"breaches.json": json.dumps(arr).encode()})
    assert cd.load_wa(s, tmp_path) == 600 and cd.load_wa(s, tmp_path) == 600
    assert len(s.scalars(select(StateBreach)).all()) == 600
    assert s.scalar(select(Source).where(Source.name == "wa-ag-breaches")).layer == "statistics"
    with pytest.raises(ValueError):
        cd.check_wa([{"name": "x"}])
    assert "never used" in " ".join(cd.WA_META["caveats"]) and "500" in " ".join(cd.WA_META["caveats"])


# ------------------------------------------------------------------ SEC
def _hit(adsh, fid, names, items, form="8-K", date="2024-05-28", ciks=("0000790816",)):
    return {"_id": f"{adsh}:{fid}", "_source": {"adsh": adsh, "display_names": names, "ciks": list(ciks), "file_date": date,
                                               "form": form, "items": items}}


SEC_DOC = {"hits": [
    _hit("0001193125-24-147625", "d774339d8ka.htm", ["BRANDYWINE REALTY TRUST  (BDN)  (CIK 0000790816)", "OTHER LP  (CIK 0001060386)"],
         ["1.05"], "8-K/A"),
    _hit("0001193125-24-147625", "d774339d8ka.htm", ["BRANDYWINE REALTY TRUST  (BDN)  (CIK 0000790816)"], ["1.05"], "8-K/A"),
    _hit("0000000000-24-000002", "x.htm", ["Not Material Inc  (CIK 0000000002)"], ["8.01", "9.01"]),
    _hit("0000000000-24-000003", "y.htm", ["Plain Co  (CIK 0000000003)"], ["1.05", "9.01"], date="2024-02-01", ciks=("0000000003",)),
    _hit("0000000000-24-000004", "z.htm", ["Multi Class Inc  (ABC, ABCD)  (CIK 0000000004)"], ["1.05"], date="2024-03-01"),
]}


def test_sec_parse_items_filter_url_cik_ticker():
    assert cd.split_display_name("BRANDYWINE REALTY TRUST  (BDN)  (CIK 0000790816)") == ("BRANDYWINE REALTY TRUST", "BDN", "0000790816")
    assert cd.split_display_name("Plain Co  (CIK 0000000003)") == ("Plain Co", None, "0000000003")
    rows = {r["accession"]: r for r in cd.parse_sec(SEC_DOC)}
    assert set(rows) == {"0001193125-24-147625", "0000000000-24-000003", "0000000000-24-000004"}      # no 8.01, deduped
    r = rows["0001193125-24-147625"]
    assert (r["company"], r["ticker"], r["cik"], r["form"], r["filed"]) == ("BRANDYWINE REALTY TRUST", "BDN", "0000790816", "8-K/A", "2024-05-28")
    assert r["url"] == "https://www.sec.gov/Archives/edgar/data/790816/000119312524147625/d774339d8ka.htm"
    assert rows["0000000000-24-000003"]["items"] == ["1.05", "9.01"] and rows["0000000000-24-000004"]["ticker"] == "ABC"


def test_sec_fetch_user_agent_paths_and_refusal(tmp_path, monkeypatch):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers["user-agent"])
        part = [SEC_DOC["hits"][0]] if req.url.params["forms"] == "8-K" and "Item" in req.url.params["q"] else []
        return httpx.Response(200, json={"hits": {"total": {"value": len(part)}, "hits": part}})

    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    assert cd.sec_user_agent() == "cybercrime-research-dashboard/1.0"
    monkeypatch.setenv("SEC_USER_AGENT", "Some Lab research@example.org")
    assert cd.sec_user_agent() == "Some Lab research@example.org"
    client = httpx.Client(transport=httpx.MockTransport(handler), headers={"User-Agent": cd.sec_user_agent()})
    meta = cd.fetch_sec(tmp_path, client=client, delay=0)
    assert set(seen) == {"Some Lab research@example.org"} and len(seen) == 4        # two queries x two forms
    assert json.loads((tmp_path / "sec-8k-105" / "filings.json").read_text())["hits"][0]["_id"].startswith("0001193125")
    assert meta["files"][0]["upstream_url"].startswith("https://efts.sec.gov")

    refuse = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403)))
    with pytest.raises(RuntimeError, match="SEC_USER_AGENT"):
        cd.fetch_sec(tmp_path / "other", client=refuse, delay=0)


def test_sec_load(s, tmp_path):
    _commit(tmp_path, "sec-8k-105", {"filings.json": json.dumps(SEC_DOC).encode()})
    assert cd.load_sec(s, tmp_path) == 3
    assert s.get(SecDisclosure, "0000000000-24-000003").cik == "0000000003"


# ------------------------------------------------------------------ OFAC
BTC = "1BoatSLRHtKNngkdXEeobR76b53LETtpyT"
ETH = "0xde0b295669a9fd93d5f28d9ec85e40f4cb697bae"
SDN_ROWS = [
    ["21324", "BELAN, Aleksey", "individual", "CYBER2", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-",
     f"DOB 27 Jun 1987; nationality Latvia; a.k.a. 'Mag'; Digital Currency Address - XBT {BTC}; alt. Digital Currency Address - ETH {ETH}; "
     "Digital Currency Address - USDT TXyz123abc; Linked To: EVIL CORP; Linked To: SOME FIRM, INC.."],
    ["21171", "PRIGOZHIN, Yevgeniy", "individual", "UKRAINE-EO13661] [CYBER3] [RUSSIA-EO14024", "-0-", "-0-", "-0-", "-0-", "-0-",
     "-0-", "-0-", "nationality Russia; Linked To: INTERNET RESEARCH AGENCY LLC."],
    ["15766", "IRANIAN CYBER POLICE", "-0-", "IRAN-TRA", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-", "Website http://x.ir"],
    ["30001", "EVIL CORP", "-0-", "CYBER2", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-"],
    ["40000", "OLD PROGRAM", "individual", "CYBER", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-", "-0-"],
]
ALT_ROWS = [["21324", "1", "aka", "ABYRVALG", "-0- "], ["15766", "2", "aka", "CYBERPOLICE", "-0- "], ["30001", "3", "aka", "Indrik Spider", "-0- "]]
ADD_ROWS = [["21324", "9", "-0- ", "Riga", "Latvia", "-0- "], ["21324", "10", "-0- ", "Moscow", "Russia", "-0- "],
            ["15766", "11", "-0- ", "Tehran", "Iran", "-0- "]]


def _ofac_parse():
    kept = cd.filter_ofac(SDN_ROWS, ALT_ROWS, ADD_ROWS)
    files = {f"{k.lower()}_cyber.csv": cd._csv_bytes(cd.OFAC_COLS[k], kept[k]) for k in ("SDN", "ALT", "ADD")}
    return kept, files, cd.parse_ofac(files["sdn_cyber.csv"], files["alt_cyber.csv"], files["add_cyber.csv"])


def test_ofac_cyber_filter_programs_linked_to_crypto():
    kept, _, rows = _ofac_parse()
    assert [r[0] for r in kept["SDN"]] == ["21324", "21171", "30001"]            # IRAN-TRA and plain CYBER are not kept
    assert [r[0] for r in kept["ALT"]] == ["21324", "30001"] and [r[0] for r in kept["ADD"]] == ["21324", "21324"]
    by = {r["uid"]: r for r in rows}
    b = by[21324]
    assert b["programs"] == ["CYBER2"] and by[21171]["programs"] == ["UKRAINE-EO13661", "CYBER3", "RUSSIA-EO14024"]
    assert b["kind"] == "individual" and by[30001]["kind"] == "entity"
    assert b["crypto_addresses"] == [{"currency": "XBT", "address": BTC}, {"currency": "ETH", "address": ETH},
                                     {"currency": "USDT", "address": "TXyz123abc"}]
    assert b["linked_to"] == ["EVIL CORP", "SOME FIRM, INC."] and by[21171]["linked_to"] == ["INTERNET RESEARCH AGENCY LLC"]
    assert b["aliases"] == ["ABYRVALG", "Mag"] and b["countries"] == ["LV", "RU"] and by[21171]["countries"] == ["RU"]
    assert by[30001]["aliases"] == ["Indrik Spider"] and by[30001]["remarks"] is None


def test_ofac_load_wallets_and_actor_links(s, tmp_path):
    _, files, _ = _ofac_parse()
    _commit(tmp_path, "ofac-sdn-cyber", files)
    s.add(Actor(id="actor:evil", name="Evil Corp", kind="threat-group", aliases=["Evil Corp", "Indrik Spider"]))
    s.commit()
    assert cd.load_ofac(s, tmp_path) == 3 and cd.load_ofac(s, tmp_path) == 3
    ws = s.scalars(select(Wallet)).all()
    assert {(w.chain, w.address) for w in ws} == {("btc", BTC), ("eth", ETH)}      # USDT is not a supported chain
    assert ws[0].family_raw == "BELAN, Aleksey" and "OFAC" in ws[0].note and "CYBER2" in ws[0].note
    links = cd.link_actors(s, tmp_path)["sanctions"]
    assert links == {"BELAN, Aleksey": "actor:evil", "EVIL CORP": "actor:evil"}      # name or "Linked To", exact only
    assert s.get(Sanction, 21171).actor_id is None
    assert {w.actor_id for w in s.scalars(select(Wallet))} == {"actor:evil"}


# ------------------------------------------------------------------ DeFiLlama
LLAMA = [
    {"date": 1647475200, "name": "ApeCoin", "classification": "Governance", "technique": "Flashloan Governance Attack", "amount": 820000,
     "chain": ["Ethereum"], "bridgeHack": False, "targetType": "Token", "source": "https://example.org/post", "returnedFunds": None,
     "description": "Flash loan."},
    {"date": 1647475200 + 3600, "name": "ApeCoin", "classification": "Rugpull", "technique": "Liquidity Rug", "amount": None,
     "chain": ["BSC", "Ethereum"], "bridgeHack": True, "targetType": "CEX", "source": "javascript:alert(1)", "returnedFunds": 50.5},
    {"date": 1647475200 + 7200, "name": "Ape Coin!", "classification": "Social Engineering", "technique": "Impersonation Scam",
     "amount": 1, "chain": None, "bridgeHack": False},
    {"date": 1647475200, "name": "Plain Hack", "classification": "Access Control", "technique": "Improper Access Control", "amount": 5},
    {"name": "no date"}]


def test_llama_row_ids_dates_families():
    rows = {r["id"]: r for r in cd.parse_llama(LLAMA)}
    assert set(rows) == {"2022-03-17:apecoin", "2022-03-17:apecoin-2", "2022-03-17:ape-coin", "2022-03-17:plain-hack"}
    a = rows["2022-03-17:apecoin"]
    assert a["date"] == "2022-03-17" and a["amount_usd"] == 820000.0 and a["returned_usd"] is None and a["chains"] == ["Ethereum"]
    assert a["bridge"] is False and a["reference"] == "https://example.org/post" and a["families"] == []
    b = rows["2022-03-17:apecoin-2"]
    assert b["families"] == ["fraud"] and b["reference"] is None and b["returned_usd"] == 50.5 and b["bridge"] is True
    assert rows["2022-03-17:ape-coin"]["families"] == ["fraud"] and rows["2022-03-17:ape-coin"]["chains"] == []
    assert rows["2022-03-17:plain-hack"]["families"] == []


def test_llama_load_actor_whole_word(s, tmp_path):
    arr = [{"date": 1700000000 + i, "name": f"P{i}", "amount": 1, "chain": ["Ethereum"],
            "description": d} for i, d in enumerate([
                "Funds were laundered by the Lazarus Group after the key leak.", "Hacked by LazarusGroupie fans.",
                "The royal family was not involved.", "A group called Medusa drained it."])]
    arr += [{"date": 1600000000 + i, "name": f"Q{i}", "amount": 1} for i in range(250)]
    _commit(tmp_path, "defillama-hacks", {"hacks.json": json.dumps(arr).encode()})
    s.add_all([Actor(id="actor:lazarus", name="Lazarus Group", kind="threat-group", aliases=["Lazarus Group"]),
               Actor(id="actor:royal", name="Royal", kind="ransomware", aliases=["Royal"]),
               Actor(id="actor:medusa", name="Medusa", kind="ransomware", aliases=["Medusa"])])
    s.commit()
    assert cd.load_llama(s, tmp_path) == 254
    cd.link_actors(s, tmp_path)
    got = {h.name: h.actor_id for h in s.scalars(select(CryptoHack)) if h.actor_id}
    assert got == {"P0": "actor:lazarus"}        # whole word only; threat-group kind only (ransomware names are common words)


# ------------------------------------------------------------------ EuRepoC
def _eu_row(**kw):
    base = {c: "" for c in ["incident_id", "name", "description", "start_date", "end_date", "incident_type", "receiver_country_alpha_2_code",
                            "receiver_category", "initiator_name", "initiator_alpha_2", "initiator_category", "mitre_impact"]}
    base.update(kw)
    return base


EU_ROWS = [
    _eu_row(incident_id="10", name=" DDoS on a  ministry ", description="x" * 900, start_date="19.12.2024", end_date="20.12.2024",
            incident_type="Disruption", receiver_country_alpha_2_code="UA", receiver_category="State institutions / political system",
            initiator_name="NoName057(16)", initiator_alpha_2="RU", initiator_category="Non-state-group", mitre_impact="Network Denial of Service"),
    _eu_row(incident_id="10", start_date="Not available", incident_type="Data theft;Ransomware", receiver_country_alpha_2_code="PL;UA",
            receiver_category="Corporate Targets (corporate targets only coded if not CI)", initiator_name="Unknown", mitre_impact="Data Destruction"),
    _eu_row(incident_id="11", name="Quiet one", start_date="Not available", incident_type="Data theft & Doxing", receiver_country_alpha_2_code="#N/A",
            initiator_name="Not attributed", initiator_alpha_2="Not available", initiator_category="Not attributed", mitre_impact="Not available"),
]


def test_eurepoc_aggregation_one_row_per_incident():
    buf = io.StringIO()
    w = csv.DictWriter(buf, list(EU_ROWS[0]))
    w.writeheader()
    w.writerows(EU_ROWS)
    out = {r["incident_id"]: r for r in csv.DictReader(io.StringIO(cd.reduce_eurepoc(buf.getvalue().encode()).decode()))}
    assert set(out) == {"10", "11"}
    a = out["10"]
    assert a["name"] == "DDoS on a ministry" and a["start_date"] == "2024-12-19" and a["end_date"] == "2024-12-20" and len(a["description"]) == 500
    assert a["incident_types"] == "Disruption|Data theft|Ransomware" and a["receiver_countries"] == "UA|PL"
    assert a["receiver_categories"] == "State institutions / political system|Corporate Targets"
    assert a["initiator_names"] == "NoName057(16)" and a["initiator_countries"] == "RU" and a["attributed"] == "1"
    assert a["families"] == "ransomware|data-breach|dos|malware"
    b = out["11"]
    assert b["start_date"] == "" and b["attributed"] == "0" and b["families"] == "data-breach" and b["receiver_countries"] == ""


def test_eurepoc_load_licence_and_actor(s, tmp_path):
    rows = [{"incident_id": str(i), "name": f"n{i}", "start_date": "2024-01-01", "end_date": "", "incident_types": "Ransomware",
             "receiver_countries": "DE|FR", "receiver_categories": "Media", "initiator_names": "LockBit" if i == 0 else "Unknown",
             "initiator_countries": "", "initiator_categories": "Non-state-group", "attributed": "1", "families": "ransomware",
             "description": "d"} for i in range(3)]
    buf = io.StringIO()
    w = csv.DictWriter(buf, cd.EU_COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    _commit(tmp_path, "eurepoc", {"eurepoc_incidents.csv": buf.getvalue().encode()})
    s.add(Actor(id="actor:lockbit3", name="LockBit", kind="ransomware", aliases=["LockBit", "LockBit 3.0"]))
    s.commit()
    assert cd.load_eurepoc(s, tmp_path) == 3
    cd.link_actors(s, tmp_path)
    got = {p.id: p.actor_id for p in s.scalars(select(PoliticalIncident))}
    assert got == {"0": "actor:lockbit3", "1": None, "2": None}
    p0 = s.get(PoliticalIncident, "0")
    assert p0.receiver_countries == ["DE", "FR"] and p0.attributed is True
    assert "NON-COMMERCIAL" in " ".join(cd.EUREPOC_META["caveats"]) and "BY-NC" in cd.EUREPOC_META["license"]
    assert "Zettl-Schabath" in cd.EUREPOC_META["citation"]


def test_eurepoc_name_parts():
    parts = cd._eu_name_parts("Andariel/APT45/Onyx Sleet fka PLUTONIUM (x, y) < Lazarus Group/HIDDEN COBRA")
    assert parts == ["Andariel", "APT45", "Onyx Sleet", "PLUTONIUM", "x, y"]


# ------------------------------------------------------------------ CAFC
CAFC_HEAD = ("Number ID,Date Received / Date reçue,Complaint Received Type,Type de plainte reçue,Country,Pays,Province/State,Province/État,"
             "Fraud and Cybercrime Thematic Categories,Catégories,Solicitation Method,Méthode,Gender,Genre,Language of Correspondence,Langue,"
             "Victim Age Range / Tranche,Complaint Type,Type de plainte,Number of Victims / Nombre de victimes,Dollar Loss /pertes financières\n")


def _cafc_line(date, country, prov, cat, meth, ctype, vic, loss):
    return f"1,{date},Phone,Tel,{country},x,{prov},y,{cat},c,{meth},m,F,F,English,A,'30 - 39,{ctype},t,{vic},{loss}\n"


CAFC = CAFC_HEAD + "".join([
    _cafc_line("2025-09-29", "Canada", "Ontario", "Phishing", "Email", "Victim", 1, '"$1,234.56"'),
    _cafc_line("2025-09-30", "Canada", "Ontario", "Phishing", "Email", "Victim", 1, "$0.50"),
    _cafc_line("2025-09-01", "Canada", "Ontario", "Phishing", "Email", "Attempt", 0, "$0.00"),
    _cafc_line("2025-09-02", "United States", "Texas", "Identity Fraud", "Other/unknown", "Unknown", 0, ""),
    _cafc_line("2025-08-02", "Canada", "Quebec", "Extortion", "Text message", "Incomplete", 2, "$10.00"),
    _cafc_line("2025-08-03", "Canada", "Quebec", "Romance", "Online dating", "Victim", 1, "$99.99"),
    "garbage,line\n"])


def test_cafc_aggregation_money_region_complaint_type():
    data, stats = cd.aggregate_cafc(io.StringIO(CAFC))
    rows = {(r["month"], r["category"], r["method"], r["region"], r["complaint_type"]): r for r in csv.DictReader(io.StringIO(data.decode()))}
    v = rows[("2025-09", "Phishing", "Email", "Ontario", "Victim")]
    assert (v["reports"], v["victims"], v["loss_cad"]) == ("2", "2", "1235.06")
    assert rows[("2025-09", "Phishing", "Email", "Ontario", "Attempt")]["loss_cad"] == "0.00"
    assert ("2025-09", "Identity Fraud", "Other/unknown", "Outside Canada", "Other") in rows          # Unknown -> Other, US -> outside
    assert ("2025-08", "Extortion", "Text message", "Quebec", "Other") in rows                         # Incomplete -> Other
    assert stats == {"reports": 6, "rows": 5, "method_dropped_for_attempts": False, "first_month": "2025-08", "last_month": "2025-09"}
    assert cd.cafc_family("Identity Fraud") == "identity-theft" and cd.cafc_family("Personal Info") == "identity-theft"
    assert cd.cafc_family("Phishing") == "phishing" and cd.cafc_family("Extortion") == "extortion" and cd.cafc_family("Romance") == "fraud"


def test_cafc_drops_method_for_attempts_when_too_big():
    lines = "".join(_cafc_line("2025-09-01", "Canada", "Ontario", "Phishing", f"Method {i}", "Attempt", 0, "$0") for i in range(10))
    data, stats = cd.aggregate_cafc(io.StringIO(CAFC_HEAD + lines), max_rows=3)
    assert stats["method_dropped_for_attempts"] and stats["rows"] == 1 and stats["reports"] == 10
    assert "(not kept for attempts)" in data.decode()


def test_cafc_load_and_missing_columns(s, tmp_path):
    data, _ = cd.aggregate_cafc(io.StringIO(CAFC))
    _commit(tmp_path, "cafc-fraud", {"cafc_monthly.csv": data})
    assert cd.load_cafc(s, tmp_path) == 5
    r = s.scalars(select(FraudReportStat).where(FraudReportStat.category == "Identity Fraud")).one()
    assert r.family == "identity-theft" and r.region == "Outside Canada" and r.loss_cad == 0.0
    with pytest.raises(ValueError, match="columns"):
        cd.aggregate_cafc(io.StringIO("a,b\n1,2\n"))


def test_cafc_refused_message_and_staged_file(tmp_path):
    def refuse(req):
        return httpx.Response(200, json={"result": {"resources": [
            {"url": "https://x.example/cafc-2020.csv"}, {"url": "https://x.example/cafc-2025.csv"}]}}) if "package_show" in str(req.url) \
            else httpx.Response(403)
    c = httpx.Client(transport=httpx.MockTransport(refuse))
    with pytest.raises(RuntimeError, match=r"download https://x\.example/cafc-2025\.csv in your browser and run: python -m app\.crimedata "
                                           r"fetch --only cafc-fraud --from-dir <folder>"):
        cd.fetch_cafc(tmp_path, client=c)
    rows = "".join(_cafc_line(f"2024-{1 + i % 12:02d}-05", "Canada", "Ontario", f"Cat {i}", f"M{i}", "Victim", 1, "$1") for i in range(1200))
    (tmp_path / "in" / "cafc").mkdir(parents=True)
    (tmp_path / "in" / "cafc" / "cafc-open-gouv-database-x.csv").write_text(CAFC_HEAD + rows, encoding="utf-8")
    meta = cd.fetch_cafc(tmp_path / "raw", from_dir=tmp_path / "in")
    assert meta["files"][0]["upstream_sha256"] and meta["coverage"]["reports"] == 1200 and "Open Government Licence" in meta["license"]


# ------------------------------------------------------------------ match_actor
def test_match_actor_exact_keys_only(s):
    s.add_all([Actor(id="actor:evil", name="Evil Corp", kind="threat-group", aliases=["Evil Corp", "Indrik Spider"]),
               Actor(id="actor:a", name="Alpha Gang", kind="ransomware", aliases=["Shared Name"]),
               Actor(id="actor:b", name="Beta Gang", kind="ransomware", aliases=["Shared Name"]),
               Actor(id="actor:ra", name="RA", kind="ransomware", aliases=[])])
    s.commit()
    assert cd.match_actor(s, "EVIL CORP") == "actor:evil"
    assert cd.match_actor(s, "nobody", "Indrik Spider") == "actor:evil"
    assert cd.match_actor(s, "Evil Corporation") is None and cd.match_actor(s, "Evil") is None and cd.match_actor(s, "Indrik") is None
    assert cd.match_actor(s, "Shared Name") is None                          # two actors share the key
    assert cd.match_actor(s, "Alpha Gang", "Evil Corp") is None              # the names disagree
    assert cd.match_actor(s, "RA") is None and cd.match_actor(s, "", None) is None   # keys under 4 characters never match


# ------------------------------------------------------------------ org matching
def _victim(s, g, title, disc, published=None, country=None, actor="actor:x", n=[0]):
    from app.normalize import normalize_title
    from app.resolve import org_compact
    norm, kind = normalize_title(title)
    key = org_compact(norm, kind)
    n[0] += 1
    s.add(Victim(fingerprint=f"fp{n[0]}", group_id=g.id, title=title, norm_title=norm, title_kind=kind, discovered=disc, published=published,
                 country=country, actor_id=actor, org_key=f"org:{key}" if key else None))


def test_org_matches_window_stoplist_short_keys_and_country(s):
    g = Group(slug="x", display_name="X")
    s.add(g)
    s.flush()
    d = lambda y, m, dd: datetime(y, m, dd, tzinfo=timezone.utc)
    _victim(s, g, "Riverside Dental Group, LLC", d(2024, 5, 1), "2024-04-20", "US", "actor:a")            # 15 days before the HHS date
    _victim(s, g, "Riverside Dental Group", d(2026, 5, 1), None, None, "actor:b")                         # two years away: out of window
    _victim(s, g, "Medical Center", d(2024, 5, 1))                                                       # generic
    _victim(s, g, "Acme", d(2024, 5, 1))                                                                 # key under 6 characters
    _victim(s, g, "Northwind Clinic", d(2024, 5, 2), None, "DE", "actor:c")                              # known non-US country
    _victim(s, g, "Contoso Holdings Plc", d(2024, 5, 3), None, "GB", "actor:d")                          # SEC accepts any country
    s.add_all([HealthBreach(entity="Riverside Dental Group", submitted="2024-05-05", status="archive", source_id=1),
               HealthBreach(entity="Medical Center", submitted="2024-05-05", status="archive", source_id=1),
               HealthBreach(entity="Acme Inc", submitted="2024-05-05", status="archive", source_id=1),
               HealthBreach(entity="Northwind Clinic", submitted="2024-05-05", status="archive", source_id=1),
               StateBreach(id="WA:1", state="WA", organization="Riverside Dental Group", submitted="2024-05-05", source_id=1),
               SecDisclosure(accession="0001-24-1", company="CONTOSO HOLDINGS PLC", cik="1", form="8-K", filed="2024-05-04", items=["1.05"],
                             url="u", source_id=1)])
    s.commit()
    counts = cd.rebuild_org_matches(s)
    assert counts == {"hhs-ocr-breaches": 1, "wa-ag-breaches": 1, "sec-8k-105": 1}
    m = s.scalars(select(OrgMatch).where(OrgMatch.dataset == "hhs-ocr-breaches")).one()
    assert (m.victim_title, m.claim_date, m.record_date, m.days_apart, m.actor_id) == ("Riverside Dental Group, LLC", "2024-04-20", "2024-05-05", -15, "actor:a")
    assert m.org_key == "org:riversidedentalgroup" and m.record_ref
    assert s.scalar(select(SecDisclosure.actor_id)) == "actor:d"
    assert cd.rebuild_org_matches(s) == counts and len(s.scalars(select(OrgMatch)).all()) == 3          # a rebuild replaces
    assert cd.org_key_of("City of") is None and cd.org_key_of("School District") is None and cd.org_key_of("Acme Inc") is None


# ------------------------------------------------------------------ IC3 families
def test_complaint_family_series_supersession(s):
    def add(year, t, fam, c, loss=None):
        s.add(ComplaintStat(year=year, crime_type=t, family=fam, complaints=c, losses_usd=loss, reports=[year], source_id=1))
    for t, c in (("Phishing", 323972), ("Phishing/Spoofing", 342494), ("Phishing/Vishing/Smishing/Pharming", 323972), ("Spoofing", 18522)):
        add(2021, t, "phishing", c, c * 10)
    add(2020, "Phishing", "phishing", 241342)
    add(2020, "Phishing/Vishing/Smishing/Pharming", "phishing", 241342)
    add(2020, "Spoofing", "phishing", 28218)
    add(2019, "Phishing/Vishing/Smishing/Pharming", "phishing", 114702)
    add(2019, "Spoofing", "phishing", 25789)
    add(2021, "Corporate Data Breach", "data-breach", 1287)
    add(2021, "Data Breach", "data-breach", 1287)
    add(2021, "Personal Data Breach", "data-breach", 51829)
    add(2021, "Credit Card Fraud", "fraud", 16750)
    add(2021, "Credit Card/Check Fraud", "fraud", 16750)
    add(2021, "BEC", "fraud", 19954)
    add(2022, "Harassment/Threats of Violence", "harassment", 10)
    add(2022, "Harassment/Stalking", "harassment", 20)
    add(2019, "Harassment/Threats of Violence", "harassment", 15502)
    add(2019, "Terrorism/Threats of Violence", "harassment", 15563)
    add(2021, "Terrorism/Threats of Violence", "harassment", 12346)
    add(2021, "Other", None, 5)                                   # no family: not in any series
    add(2022, "Extortion", "extortion", None, None)               # a year with no figure at all
    s.commit()
    r = cd.complaint_family_series(s)
    assert r["years"] == [2019, 2020, 2021, 2022]
    f = r["families"]
    assert f["phishing"][2021] == {"complaints": 342494 + 0, "losses_usd": 3424940, "types": ["Phishing/Spoofing"]}
    assert f["phishing"][2020] == {"complaints": 241342 + 28218, "losses_usd": None, "types": ["Phishing", "Spoofing"]}
    assert f["phishing"][2019]["complaints"] == 114702 + 25789
    assert f["data-breach"][2021]["complaints"] == 1287 + 51829 and f["data-breach"][2021]["types"] == ["Data Breach", "Personal Data Breach"]
    assert f["fraud"][2021]["types"] == ["BEC", "Credit Card/Check Fraud"]
    assert f["harassment"][2022]["types"] == ["Harassment/Stalking"]
    assert f["harassment"][2019]["types"] == ["Harassment/Threats of Violence"] and f["harassment"][2021]["types"] == ["Terrorism/Threats of Violence"]
    assert f["extortion"][2022] == {"complaints": None, "losses_usd": None, "types": ["Extortion"]}
    assert "None" not in f and set(cd.SUPERSEDED) >= {"Phishing", "Spoofing", "Corporate Data Breach", "Credit Card Fraud"}


# ------------------------------------------------------------------ wiring
def test_new_datasets_registered_everywhere(s, tmp_path):
    from app.loaders import SOURCE_META
    new = {"wa-ag-breaches", "sec-8k-105", "ofac-sdn-cyber", "defillama-hacks", "eurepoc", "cafc-fraud"}
    assert new <= set(cd.DATASETS)
    for ds in new:
        assert SOURCE_META[ds][1] == "statistics"
    assert cd.MAX_AGE_DAYS["cafc-fraud"] == 7 and cd.MAX_AGE_DAYS["eurepoc"] == 30 and cd.MAX_AGE_DAYS["sec-8k-105"] == 1
    assert {r["id"] for r in cd.status(s, tmp_path)} >= new
    assert cd.load_all(s, tmp_path, force=True)["cafc-fraud"] == 0


def test_opt_in_dataset_is_fetched_only_when_named(tmp_path, monkeypatch):
    """DeFiLlama's terms forbid republishing: it is never fetched by a plain or scheduled fetch, only by name."""
    called = []
    fake = {ds: (lambda raw, fd, ds=ds: called.append(ds) or {"files": []}, *rest)
            for ds, (_, *rest) in cd.DATASETS.items()}
    monkeypatch.setattr(cd, "DATASETS", fake)
    cd.fetch_all(tmp_path)
    assert "defillama-hacks" not in called and "hhs-ocr-breaches" in called
    called.clear()
    cd.fetch_all(tmp_path, set(fake), respect_age=True)            # the scheduled refresh asks for everything
    assert "defillama-hacks" not in called
    called.clear()
    cd.fetch_all(tmp_path, {"defillama-hacks"})
    assert called == ["defillama-hacks"]


def test_hydra_market_is_not_bianlian():
    assert ("HYDRA MARKET", "actor:bianlian") in cd.NOT_LINKED


def test_publish_db_leaves_out_every_opt_in_dataset():
    """scripts/publish_db.py strips the opt-in datasets from a published database; its list must match crimedata's."""
    import importlib.util
    from pathlib import Path
    from app.models import Base as ModelsBase
    p = Path(__file__).resolve().parents[2] / "scripts" / "publish_db.py"
    spec = importlib.util.spec_from_file_location("publish_db", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert set(mod.OPT_IN_TABLES) == cd.OPT_IN
    assert all(t in ModelsBase.metadata.tables for t in mod.OPT_IN_TABLES.values())
