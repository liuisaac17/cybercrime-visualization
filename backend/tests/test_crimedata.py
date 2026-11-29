"""The crime-statistics datasets (app/crimedata.py, scripts/extract_ic3.py) with tiny inline fixtures, no network:
HHS, HIBP, IC3, JPCERT and VCDB parsing and loading, provenance files, and the identity-theft / harassment taxonomy."""
from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import crimedata as cd
from app.models import (Base, CodedIncident, ComplaintStat, CredentialBreach, HealthBreach, PhishingMonthly, Source)
from app.taxonomy import classify

SHIPPED = Path(__file__).resolve().parents[2] / "data" / "raw"


@pytest.fixture
def s():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as ses:
        yield ses


def _commit(raw: Path, ds_id: str, files: dict[str, bytes]) -> None:
    cd.commit_dataset(raw, ds_id, {"title": ds_id, "files": [cd.file_entry(n, b) for n, b in files.items()]}, files)


# ------------------------------------------------------------------ HHS
HHS_HEAD = ('"javax.faces.component.UIPanel@4186d5ef","State","Covered Entity Type","Individuals Affected","Breach Submission Date",'
            '"Type of Breach","Location of Breached Information","javax.faces.component.UIPanel@7371f82b","Web Description"\n')
HHS_OPEN = HHS_HEAD + ('"Lisa Jo Adornetto, DDS, PA","NC","Healthcare Provider","2000","10/15/2026","Unauthorized Access/Disclosure","Email, Other","No",""\n'
                       '"Nabi Health, Inc.","CA","Business Associate","783","10/06/2026","Hacking/IT Incident","Network Server","Yes",""\n')
HHS_ARCHIVE = HHS_HEAD + ('"Old Clinic","TX","Healthcare Provider","1,200","01/05/2021","Hacking/IT Incident","Network Server","No",'
                          '"A ransomware attack encrypted files after a phishing email; a threat actor tried extortion. No identity theft was reported."\n')


def test_hhs_parse_junk_headers_dates_status_mentions(s, tmp_path):
    rows = cd.parse_hhs(HHS_OPEN.encode(), "under-investigation")
    assert [r["entity"] for r in rows] == ["Lisa Jo Adornetto, DDS, PA", "Nabi Health, Inc."]
    assert rows[0]["submitted"] == "2026-10-15" and rows[0]["individuals"] == 2000 and rows[0]["state"] == "NC"
    assert rows[0]["business_associate"] is False and rows[1]["business_associate"] is True
    assert rows[0]["status"] == "under-investigation" and rows[0]["mentions"] == [] and rows[0]["description"] is None
    arch = cd.parse_hhs(HHS_ARCHIVE.encode(), "archive")[0]
    assert arch["individuals"] == 1200 and arch["submitted"] == "2021-01-05"
    assert arch["mentions"] == ["ransomware", "phishing", "extortion", "identity-theft"]

    _commit(tmp_path, "hhs-ocr-breaches", {"under_investigation.csv": HHS_OPEN.encode(), "archive.csv": HHS_ARCHIVE.encode()})
    assert cd.load_hhs(s, tmp_path) == 3
    assert {r.status for r in s.scalars(select(HealthBreach))} == {"under-investigation", "archive"}
    assert cd.load_hhs(s, tmp_path) == 3                      # reload replaces, never duplicates
    assert len(s.scalars(select(HealthBreach)).all()) == 3
    assert s.scalar(select(Source).where(Source.name == "hhs-ocr-breaches")).loaded_sha256


def test_hhs_export_validation_refuses_a_bad_file():
    with pytest.raises(ValueError):
        cd.check_hhs_csv(b"<html>maintenance</html>", "x")
    with pytest.raises(ValueError):                                   # right header, too few rows
        cd.check_hhs_csv(HHS_OPEN.encode(), "x")
    big = HHS_HEAD + "".join(f'"E{i}","NC","Healthcare Provider","600","10/15/2026","Theft","Paper","No",""\n' for i in range(600))
    assert cd.check_hhs_csv(big.encode(), "x") == 600


# ------------------------------------------------------------------ HIBP
HIBP = [
    {"Name": "Example", "Title": "Example Site", "Domain": "example.com", "BreachDate": "2020-03-22",
     "AddedDate": "2020-11-15T00:59:50Z", "PwnCount": 8661578,
     "Description": 'In March 2020, <a href="https://x.test/a" target="_blank">Example</a> was breached &amp; data was leaked.<br/>Names &amp; emails.',
     "DataClasses": ["Email addresses", "Passwords"], "IsVerified": True, "IsFabricated": False, "IsSensitive": True,
     "IsRetired": False, "IsSpamList": False, "IsMalware": False, "IsStealerLog": True},
    {"Name": "Fake", "Title": "Fake", "Domain": "", "BreachDate": "2019-01-01", "AddedDate": "2019-02-01T00:00:00Z",
     "PwnCount": 5, "Description": "", "DataClasses": [], "IsVerified": False, "IsFabricated": True, "IsSpamList": True},
]


def test_hibp_html_stripped_and_flags(s, tmp_path):
    assert cd.plain_text('<p>A &amp; B <b>bold</b>.</p> <a href="u">link</a>, more') == "A & B bold. link, more"
    _commit(tmp_path, "hibp-breaches", {"breaches.json": json.dumps(HIBP).encode()})
    assert cd.load_hibp(s, tmp_path) == 2
    ex = s.get(CredentialBreach, "Example")
    assert ex.description == "In March 2020, Example was breached & data was leaked. Names & emails."
    assert "<" not in ex.description and "&amp;" not in ex.description
    assert (ex.breach_date, ex.added_date, ex.pwn_count) == ("2020-03-22", "2020-11-15", 8661578)
    assert ex.is_verified and ex.is_sensitive and ex.is_stealer_log and not ex.is_fabricated
    fk = s.get(CredentialBreach, "Fake")
    assert fk.is_fabricated and fk.is_spam_list and fk.description is None and fk.domain is None


# ------------------------------------------------------------------ IC3
def _ic3():
    return cd._ic3_script()


PAGE_ALL = """Three Year Complaint Count Comparison
Crime Type 2025 2024 2023
Ransomware 3,611 3,156 2,825
BEC/EAC 24,768 21,442 21,489
Denial of Service/TDoS * 12 14
Other 20,000 12,318 8,808
"""
PAGE_60 = """Three Year Complaint Count Comparison, 60+
Crime Type 2025 2024 2023
Ransomware 99 98 97
"""
LOSS_ALL = """THREE YEAR COMPLAINT LOSS COMPARISON
Crime Type 2025 2024 2023
Ransomware $32,320,105 $12,000,000 $59,641,384
BEC/EAC $3,046,598,558 $2,770,151,146 $2,946,830,270
"""


def test_ic3_parse_first_table_of_each_kind_and_aliases():
    ex = _ic3()
    cells = ex.parse_report_text("\f".join([PAGE_ALL, PAGE_60, LOSS_ALL]), 2025)
    assert cells[(2025, "Ransomware", "count")] == 3611                 # the 60+ page (99) is skipped
    assert cells[(2025, "BEC", "count")] == 24768 and cells[(2025, "BEC", "loss")] == 3046598558
    assert (2025, "Denial of Service/TDoS", "count") not in cells        # "*" = not reported
    assert cells[(2023, "Denial of Service/TDoS", "count")] == 14


def test_ic3_conflicting_figures_are_refused():
    ex = _ic3()
    a = {(2024, "Ransomware", "count"): 3156, (2024, "BEC", "count"): 1}
    b = {(2024, "Ransomware", "count"): 3157, (2024, "BEC", "count"): 1}
    cells, conflicts = ex.merge({2024: a, 2025: b})
    assert [k for k, _ in conflicts] == [(2024, "Ransomware", "count")]
    assert ex.merge({2024: a, 2025: dict(a)})[1] == []
    rows = ex.rows_from(ex.merge({2024: a, 2025: dict(a)})[0])
    assert rows[0]["reports"] == "2024 2025"


def test_ic3_family_map():
    f = _ic3().FAMILY
    assert f["Phishing/Spoofing"] == f["Spoofing"] == f["Phishing/Vishing/Smishing/Pharming"] == "phishing"
    assert f["Harassment/Stalking"] == f["Threats of Violence"] == "harassment"
    assert f["SIM Swap"] == f["Identity Theft"] == "identity-theft"
    assert f["Denial of Service/TDoS"] == "dos" and f["Corporate Data Breach"] == "data-breach"
    assert f["BEC"] == f["Investment"] == f["Re-Shipping"] == "fraud"
    assert all(v in cd.FAMILIES for v in f.values())
    assert "Other" not in f and "Gambling" not in f and "Crimes Against Children" not in f


def test_ic3_shipped_csv_matches_the_pdfs_and_loads(s):
    for ds in ("fbi-ic3",):
        assert (SHIPPED / ds / "SOURCE.json").exists()
    assert cd.load_ic3(s, SHIPPED) > 200
    get = lambda y, t: s.scalar(select(ComplaintStat).where(ComplaintStat.year == y, ComplaintStat.crime_type == t))
    assert (get(2025, "Identity Theft").complaints, get(2025, "Identity Theft").losses_usd) == (31675, 185832657)
    assert (get(2025, "Harassment/Stalking").complaints, get(2025, "Harassment/Stalking").losses_usd) == (21557, 27707167)
    assert get(2024, "Phishing/Spoofing").complaints == 193407 and get(2023, "Phishing/Spoofing").complaints == 298878
    assert [get(y, "Denial of Service/TDoS").complaints for y in (2018, 2019, 2020, 2021)] == [1799, 1353, 2018, 1104]
    assert (get(2025, "Ransomware").complaints, get(2025, "Ransomware").losses_usd) == (3611, 32320105)
    assert get(2025, "BEC").losses_usd == 3046598558
    assert get(2025, "Ransomware").family == "ransomware" and get(2025, "Other").family is None
    assert 2020 in get(2019, "Denial of Service/TDoS").reports


# ------------------------------------------------------------------ JPCERT
JP_201910 = ("date,URL,description\n"
             "2019/10/01 09:45:00,http://amaz0n-login.example.test/a,Amazon\n"
             "2019/10/01 11:30:00,http://amaz0n-login.example.test/b,Amazon\n"
             "2019/10/02 08:00:00,https://other.example.test/x,Amazon\n"
             "2019/10/03 08:00:00,hxxp://bank[.]example[.]test/p,\n")
JP_201911 = ("date,URL,description\n"
             "2019/11/01 09:45:00,http://amaz0n-login.example.test/c,  Amazon \n")


def test_jpcert_aggregation_counts_urls_and_hosts():
    a = cd.aggregate_phishurl("2019-10", JP_201910.encode())
    assert a["Amazon"]["urls"] == 3 and len(a["Amazon"]["hosts"]) == 2
    assert a["(not stated)"]["urls"] == 1 and a["(not stated)"]["hosts"] == {"bank.example.test"}
    assert cd.aggregate_phishurl("2019-11", JP_201911.encode())["Amazon"]["urls"] == 1


def test_jpcert_fetch_and_load_store_no_urls(s, tmp_path):
    tree = [{"path": f"2019/2019{m:02d}.csv", "type": "blob"} for m in range(1, 13)] + [{"path": "README.md", "type": "blob"}]
    files = {"2019/201910.csv": JP_201910, "2019/201911.csv": JP_201911}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.github.com":
            return httpx.Response(200, json={"truncated": False, "tree": tree})
        return httpx.Response(200, content=files.get(req.url.path.split("/main/")[1], "date,URL,description\n").encode())

    meta = cd.fetch_jpcert(tmp_path, client=httpx.Client(transport=httpx.MockTransport(handler)), delay=0)
    text = (tmp_path / "jpcert-phishurl" / "phishing_monthly.csv").read_text(encoding="utf-8")
    assert "http" not in text and "example.test" not in text            # only counts are kept
    stored = [f for f in meta["files"] if f.get("stored", True)]
    assert [f["path"] for f in stored] == ["phishing_monthly.csv"]
    assert any(f["path"] == "2019/201910.csv" and f["upstream_sha256"] and f["stored"] is False for f in meta["files"])
    assert cd.load_jpcert(s, tmp_path) == 3
    r = s.scalar(select(PhishingMonthly).where(PhishingMonthly.month == "2019-10", PhishingMonthly.brand == "Amazon"))
    assert (r.urls, r.hosts) == (3, 2)
    for row in s.scalars(select(PhishingMonthly)):
        assert "http" not in row.brand and "example.test" not in row.brand


# ------------------------------------------------------------------ VCDB
VC_COLS = ["incident_id", "summary", "reference", "timeline.incident.year", "timeline.incident.month", "victim.industry2",
           "victim.country.US", "victim.country.JP", "victim.country.Unknown", "actor.External", "actor.Internal", "actor.Partner",
           "action.Hacking", "action.Malware", "action.Social", "action.Misuse", "action.Physical", "action.Error",
           "action.Environmental", "action.malware.variety.Ransomware", "action.malware.variety.Trojan",
           "action.malware.variety.Unknown", "action.social.variety.Phishing", "action.social.variety.Scam",
           "action.hacking.variety.DoS", "action.hacking.variety.Exploit vuln", "action.hacking.variety.Use of stolen creds",
           "action.misuse.variety.Privilege abuse", "attribute.confidentiality.data_disclosure.Yes",
           "attribute.confidentiality.data_total", "plus.sub_source", "plus.attribute.confidentiality.data_abuse.Yes - Data ransomed"]


def _vc_row(**kw) -> dict:
    row = {c: "FALSE" for c in VC_COLS if c.startswith(("victim.country", "actor.", "action.", "attribute.", "plus.attribute"))}
    row.update({"incident_id": "A", "summary": "x", "reference": "NA", "timeline.incident.year": "2024",
                "timeline.incident.month": "NA", "victim.industry2": "62", "attribute.confidentiality.data_total": "NA",
                "plus.sub_source": "NA"})
    row.update(kw)
    return row


def _vc_csv(rows: list[dict]) -> io.StringIO:
    buf = io.StringIO()
    w = csv.DictWriter(buf, VC_COLS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return io.StringIO(buf.getvalue())


def test_vcdb_reduction_columns_families_and_duplicates(s, tmp_path):
    rows = [
        _vc_row(incident_id="R1", summary="Hospital  hit\nby ransomware " + "y" * 700, reference="https://a.test/1; https://b.test/2",
                **{"victim.country.US": "TRUE", "actor.External": "TRUE", "action.Malware": "TRUE", "action.Social": "TRUE",
                   "action.malware.variety.Ransomware": "TRUE", "action.malware.variety.Unknown": "TRUE",
                   "action.social.variety.Phishing": "TRUE", "attribute.confidentiality.data_disclosure.Yes": "TRUE",
                   "attribute.confidentiality.data_total": "68212", "plus.sub_source": "phidbr",
                   "timeline.incident.month": "8"}),
        _vc_row(incident_id="D1", **{"victim.country.JP": "TRUE", "victim.country.Unknown": "TRUE", "actor.External": "TRUE",
                                     "action.Hacking": "TRUE", "action.hacking.variety.DoS": "TRUE", "victim.industry2": "92"}),
        _vc_row(incident_id="M1", **{"action.Malware": "TRUE", "action.malware.variety.Trojan": "TRUE",
                                     "action.Hacking": "TRUE", "action.hacking.variety.Exploit vuln": "TRUE",
                                     "action.hacking.variety.Use of stolen creds": "TRUE"}),
        _vc_row(incident_id="I1", **{"actor.Internal": "TRUE", "action.Misuse": "TRUE", "action.misuse.variety.Privilege abuse": "TRUE"}),
        _vc_row(incident_id="S1", **{"action.Social": "TRUE", "action.social.variety.Scam": "TRUE"}),
        _vc_row(incident_id="X1", **{"action.Social": "TRUE", "plus.attribute.confidentiality.data_abuse.Yes - Data ransomed": "TRUE"}),
        _vc_row(incident_id="D1"),                                       # reused id: kept, suffixed
    ]
    out = list(csv.DictReader(io.StringIO(cd.reduce_vcdb(_vc_csv(rows)).decode())))
    by = {r["incident_id"]: r for r in out}
    assert list(by) == ["R1", "D1", "M1", "I1", "S1", "X1", "D1-2"]
    r1 = by["R1"]
    assert (r1["year"], r1["month"], r1["country"], r1["industry"]) == ("2024", "8", "US", "Health Care and Social Assistance")
    assert r1["actors"] == "External" and r1["actions"] == "Malware|Social" and r1["varieties"] == "Ransomware|Phishing"
    assert r1["families"].split("|") == ["ransomware", "phishing", "data-breach"]      # ransomware is not also "malware"
    assert r1["data_total"] == "68212" and r1["sub_source"] == "phidbr" and r1["reference"] == "https://a.test/1"
    assert len(r1["summary"]) == 600 and "\n" not in r1["summary"]
    assert by["D1"]["country"] == "JP" and by["D1"]["industry"] == "Public Administration"   # "Unknown" country ignored
    assert by["D1"]["families"] == "dos"
    assert set(by["M1"]["families"].split("|")) == {"malware", "exploitation"}
    assert "Use of stolen creds" in by["M1"]["varieties"] and "identity-theft" not in by["M1"]["families"]
    assert by["I1"]["families"] == "insider" and by["S1"]["families"] == "fraud"
    assert by["X1"]["families"] == "extortion"

    data = cd.reduce_vcdb(_vc_csv(rows))
    _commit(tmp_path, "vcdb", {"vcdb_reduced.csv": data})
    assert cd.load_vcdb(s, tmp_path) == 7
    inc = s.get(CodedIncident, "R1")
    assert inc.families == ["ransomware", "phishing", "data-breach"] and inc.records == 68212 and inc.month == 8
    assert inc.actors == ["External"] and inc.varieties == ["Ransomware", "Phishing"] and inc.sub_source == "phidbr"
    assert s.get(CodedIncident, "I1").sub_source is None and s.get(CodedIncident, "I1").country is None


def test_vcdb_layout_change_is_detected():
    with pytest.raises(ValueError):
        cd.reduce_vcdb(io.StringIO("a,b\n1,2\n"))


def test_vcdb_zip_reading(tmp_path):
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as z:
        z.writestr("vcdb.csv", _vc_csv([_vc_row(incident_id=f"I{i}") for i in range(5001)]).getvalue())
    p = tmp_path / "open"
    p.mkdir()
    (p / "vcdb.csv.zip").write_bytes(zbuf.getvalue())
    (tmp_path / "raw").mkdir()
    meta = cd.fetch_vcdb(tmp_path / "raw", from_dir=tmp_path)
    assert [f["path"] for f in meta["files"]] == ["vcdb_reduced.csv", "vcdb.csv.zip"]
    assert meta["files"][1]["stored"] is False and meta["files"][1]["upstream_sha256"]
    assert "CC BY-SA 4.0" in meta["license"] and meta["caveats"]


# ------------------------------------------------------------------ wiring
def test_missing_raw_dirs_load_nothing(s, tmp_path):
    assert cd.load_all(s, tmp_path, force=True) == {d: 0 for d in cd.DATASETS}


def test_load_all_skips_unchanged_and_isolates_failures(s, tmp_path):
    _commit(tmp_path, "hibp-breaches", {"breaches.json": json.dumps(HIBP).encode()})
    _commit(tmp_path, "vcdb", {"vcdb_reduced.csv": b"not,the,expected,columns\n1,2,3,4\n"})
    out = cd.load_all(s, tmp_path)
    assert out["hibp-breaches"] == 2 and str(out["vcdb"]).startswith("failed")
    assert cd.load_all(s, tmp_path, only={"hibp-breaches"})["hibp-breaches"] == 0        # unchanged: left alone
    assert cd.load_all(s, tmp_path, only={"hibp-breaches"}, force=True)["hibp-breaches"] == 2


def test_families_and_source_meta():
    from app.loaders import SOURCE_META
    assert list(cd.FAMILIES) == ["ransomware", "phishing", "data-breach", "identity-theft", "harassment", "dos",
                                 "extortion", "malware", "fraud", "exploitation", "insider"]
    for ds in cd.DATASETS:
        assert SOURCE_META[ds][1] == "statistics"
    assert SOURCE_META["ransomwhere"][3] == "MIT (code); crowd-sourced data"


# ------------------------------------------------------------------ taxonomy
def test_identity_theft_category():
    c = classify("Victims of identity theft and SIM swapping lose millions", "")
    assert "identity-theft" in c.categories and c.relevant and c.primary == "identity-theft"
    assert "fraud" not in classify("SIM swap attack drains accounts after account takeover", "").categories


def test_harassment_category_needs_cyber_context():
    c = classify("Cyberstalking app stalkerware found on phones", "")
    assert c.categories.get("harassment", 0) >= 2 and c.primary == "harassment"
    assert "harassment" not in classify("Company settles workplace harassment lawsuit", "The company agreed to pay.").categories
    assert "harassment" in classify("Online harassment campaign doxxing journalists", "").categories
    assert "extortion" in classify("Sextortion scheme targets teens", "").categories


def test_every_shipped_source_file_names_its_upstream():
    """api.py's /sources listing reads upstream_url from every file entry of every SOURCE.json. Opt-in datasets
    (crimedata.OPT_IN) are never shipped: their raw folders are gitignored and absent from a fresh checkout."""
    for ds in sorted(set(cd.DATASETS) - cd.OPT_IN):
        meta = json.loads((SHIPPED / ds / "SOURCE.json").read_text(encoding="utf-8"))
        assert meta["license"] and meta["caveats"] and meta["what_it_is"] and meta["publisher"]
        assert all(f.get("upstream_url") and f["sha256"] for f in meta["files"]), ds
        for f in meta["files"]:
            assert (SHIPPED / ds / f["path"]).exists() == f.get("stored", True), (ds, f["path"])
