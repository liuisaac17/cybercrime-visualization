"""FIRST EPSS, CISA #StopRansomware advisories and California AG breach notices (app/crimedata.py, app/crime_api.py).
The fixtures in tests/data/ are copies of real rows and real page excerpts from the downloaded files; no network."""
from __future__ import annotations

import gzip
import json
import shutil
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import crime_api, crimedata as cd
from app.models import (Actor, ActorFact, ActorRecord, Advisory, Base, CaBreach, Epss, Group, OrgMatch, Source, Victim, Vulnerability)

DATA = Path(__file__).parent / "data"
SHIPPED = Path(__file__).resolve().parents[2] / "data" / "raw"


@pytest.fixture
def s():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as ses:
        yield ses


def _commit(raw: Path, ds_id: str, files: dict[str, bytes]) -> None:
    cd.commit_dataset(raw, ds_id, {"title": ds_id, "files": [cd.file_entry(n, b) for n, b in files.items()]}, files)


def make_app(s: Session) -> TestClient:
    def db():
        yield s
    app = FastAPI()
    app.include_router(crime_api.make_router(db, lambda s, k, fn: fn()))
    return TestClient(app)


def _epss_gz(lines: list[str]) -> bytes:
    return gzip.compress(("\n".join(lines) + "\n").encode(), mtime=0)


# ------------------------------------------------------------------ EPSS
def test_epss_parse_real_rows_and_filter(monkeypatch):
    monkeypatch.setattr(cd, "EPSS_MIN_ROWS", 5)
    gz = (DATA / "epss_scores-current.csv.gz").read_bytes()
    rows, info = cd.parse_epss(gz, {"CVE-2024-3400", "CVE-2021-44228", "CVE-9999-0001"})
    assert info == {"model_version": "v2026.06.15", "score_date": "2026-12-08", "total": 6}
    by = {r["cve"]: r for r in rows}
    assert set(by) == {"CVE-2024-3400", "CVE-2021-44228"}                    # only wanted CVEs; unknown ones are not invented
    assert by["CVE-2024-3400"]["epss"] == 0.99999 and by["CVE-2024-3400"]["percentile"] == 1.0
    assert by["CVE-2024-3400"]["score_date"] == "2026-12-08" and by["CVE-2024-3400"]["model_version"] == "v2026.06.15"
    assert len(cd.parse_epss(gz)[0]) == 6


def test_epss_validation_rejects_bad_files(monkeypatch):
    monkeypatch.setattr(cd, "EPSS_MIN_ROWS", 2)
    head = ["#model_version:v2026.06.15,score_date:2026-12-08T12:00:19Z", "cve,epss,percentile"]
    ok = ["CVE-1999-0001,0.04753,0.92157", "CVE-1999-0002,0.27858,0.98148"]
    assert len(cd.parse_epss(_epss_gz(head + ok))[0]) == 2
    bad = {"no comment line": _epss_gz(head[1:] + ok), "wrong header": _epss_gz([head[0], "cve,score,pct"] + ok),
           "score above 1": _epss_gz(head + ok + ["CVE-1999-0003,1.5,0.5"]), "negative": _epss_gz(head + ok + ["CVE-1999-0003,-0.1,0.5"]),
           "not a number": _epss_gz(head + ok + ["CVE-1999-0003,high,0.5"]), "bad cve id": _epss_gz(head + ok + ["NOTACVE,0.1,0.5"]),
           "not gzip": b"cve,epss\n", "too few rows": _epss_gz(head + ok[:1])}
    for name, data in bad.items():
        with pytest.raises(ValueError):
            cd.parse_epss(data)
        assert name


def test_epss_default_threshold_is_100k():
    with pytest.raises(ValueError, match="rows"):
        cd.parse_epss((DATA / "epss_scores-current.csv.gz").read_bytes())


def test_epss_fetch_from_dir_load_and_a_bad_file_keeps_the_old_data(s, tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "EPSS_MIN_ROWS", 5)
    s.add_all([Vulnerability(cve="CVE-2024-3400", vendor="Palo Alto", product="PAN-OS", kev_added="2024-04-12"),
               Vulnerability(cve="CVE-2021-44228", vendor="Apache", product="Log4j2", kev_added="2021-12-10")])
    rec = ActorRecord(source_id=1, source_key="x", record_kind="matrix-profile", name="X")
    s.add(rec)
    s.flush()
    s.add(ActorFact(record_id=rec.id, fact="cve", value="CVE-2017-0144"))          # an actor CVE that is not in KEV is kept too
    s.commit()
    raw = tmp_path / "raw"
    meta = cd.fetch_epss(raw, DATA)
    assert meta["id"] == "first-epss" and meta["model_version"] == "v2026.06.15" and meta["score_date"] == "2026-12-08"
    assert meta["files"][0]["sha256"] and meta["license"] and "EPSS by FIRST" in meta["license"]
    assert (raw / "first-epss" / "SOURCE.json").exists()
    assert cd.load_epss(s, raw) == 3
    got = {e.cve: e for e in s.scalars(select(Epss))}
    assert set(got) == {"CVE-2024-3400", "CVE-2021-44228", "CVE-2017-0144"} and got["CVE-2017-0144"].epss == 0.9923
    assert cd.load_epss(s, raw) == 3 and len(s.scalars(select(Epss)).all()) == 3     # reload replaces, never duplicates
    assert cd.load_epss(s, raw, force=False) == 0                                   # unchanged: left alone
    s.add(Vulnerability(cve="CVE-1999-0002", vendor="v", product="p", kev_added="2024-01-01"))
    s.commit()
    assert cd.load_epss(s, raw, force=False) == 4                                   # a new KEV entry triggers a reload
    # a corrupt replacement is refused at fetch, and a corrupt file already on disk is refused at load: old rows stay
    junk = tmp_path / "junk"
    junk.mkdir()
    (junk / "epss_scores-current.csv.gz").write_bytes(_epss_gz(["#model_version:v1,score_date:2026-01-01T00:00:00Z", "cve,epss,percentile", "CVE-1999-0001,9,9"]))
    with pytest.raises(ValueError):
        cd.fetch_epss(raw, junk)
    assert cd.parse_epss((raw / "first-epss" / "epss_scores.csv.gz").read_bytes())[1]["total"] == 6    # still the good file
    (raw / "first-epss" / "epss_scores.csv.gz").write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        cd.load_epss(s, raw)
    s.rollback()
    assert len(s.scalars(select(Epss)).all()) == 4
    assert cd.load_all(s, raw, {"first-epss"}, force=True)["first-epss"].startswith("failed")      # load_all reports, never raises


# ------------------------------------------------------------------ CISA advisories
def _page(code: str) -> str:
    return (DATA / f"cisa_{code}.html").read_text(encoding="utf-8")


def test_cisa_list_codes():
    codes = cd.cisa_advisory_codes((DATA / "cisa_list.html").read_text(encoding="utf-8"))
    assert codes == ["AA22-152A", "AA21-287A"] or codes == ["AA21-287A", "AA22-152A"]


def test_cisa_pages_title_release_and_update_dates():
    a = cd.parse_advisory_page(_page("aa22-152a"), "AA22-152A")
    assert a["title"] == "Karakurt Data Extortion Group"
    assert a["released"] == "2022-06-01" and a["updated"] == "2023-12-12"          # released from "June 01, 2022: Initial version"
    assert a["url"] == "https://www.cisa.gov/news-events/cybersecurity-advisories/aa22-152a"
    assert a["stix_url"] == "https://www.cisa.gov/sites/default/files/publications/AA22-152A.stix.xml"
    b = cd.parse_advisory_page(_page("aa21-287a"), "AA21-287A")                    # "Initial Version: October 14, 2021"
    assert b["released"] == "2021-10-14" and b["updated"] == "2021-10-25" and b["stix_url"] is None
    c = cd.parse_advisory_page(_page("aa25-071a"), "AA25-071A")                    # a page with a "Release Date" field
    assert c["title"] == "#StopRansomware: Medusa Ransomware" and c["released"] == "2025-03-12"
    d = cd.parse_advisory_page(_page("aa18-337a"), "AA18-337A")
    assert d["title"] == "SamSam Ransomware" and d["released"] == "2018-12-03"


def test_cisa_validation_rejects_bad_pages_and_codes():
    ok = _page("aa22-152a")
    with pytest.raises(ValueError, match="bad advisory code"):
        cd.parse_advisory_page(ok, "XX22-152A")
    with pytest.raises(ValueError, match="alert code"):
        cd.parse_advisory_page(ok, "AA22-153A")                                     # the page is for another advisory
    with pytest.raises(ValueError, match="release date"):
        cd.parse_advisory_page(ok.replace("Initial version", "Updated"), "AA22-152A")
    with pytest.raises(ValueError, match="title"):
        cd.parse_advisory_page(ok.replace("Karakurt Data Extortion Group | CISA", ""), "AA22-152A")


def test_cisa_name_candidates_never_guess():
    f = cd.cisa_name_candidates
    assert f("#StopRansomware: Medusa Ransomware") == ["Medusa"]
    assert f("Karakurt Data Extortion Group") == ["Karakurt"]
    assert f("#StopRansomware: Ghost (Cring) Ransomware") == ["Cring", "Ghost"]
    assert f("#StopRansomware: Interlock") == ["Interlock"]
    assert f("2021 Top Malware Strains") == ["2021 Top Malware Strains"]


def test_cisa_fetch_parse_load_and_actor_links(s, tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "CISA_MIN_ADVISORIES", 2)
    stage = tmp_path / "stage"
    stage.mkdir()
    shutil.copy(DATA / "cisa_list.html", stage / "list.html")
    for c in ("aa22-152a", "aa21-287a"):
        shutil.copy(DATA / f"cisa_{c}.html", stage / f"{c}.html")
    raw = tmp_path / "raw"
    meta = cd.fetch_cisa(raw, stage)
    assert meta["advisories"] == 2 and {f["path"] for f in meta["files"]} == {"list.html", "aa22-152a.html", "aa21-287a.html"}
    assert all(f["upstream_url"].startswith("https://www.cisa.gov/") and f["sha256"] for f in meta["files"])
    assert meta["license"].startswith("Public domain")
    s.add_all([Actor(id="actor:karakurt", name="Karakurt", kind="ransomware", aliases=["Karakurt Lair"]),
               Actor(id="actor:medusa", name="Medusa", kind="ransomware", aliases=[])])
    s.commit()
    assert cd.load_cisa(s, raw) == 2
    rows = {a.code: a for a in s.scalars(select(Advisory))}
    assert rows["AA22-152A"].released == "2022-06-01" and rows["AA22-152A"].actor_ids == ["actor:karakurt"]
    assert rows["AA21-287A"].actor_ids == []                                       # names no group: kept, unlinked
    assert cd.load_cisa(s, raw) == 2 and len(s.scalars(select(Advisory)).all()) == 2
    # a fetch whose pages do not parse is refused and the previous files stay
    bad = tmp_path / "bad"
    shutil.copytree(stage, bad)
    (bad / "aa22-152a.html").write_text("<html><title>x | CISA</title></html>", encoding="utf-8")
    with pytest.raises(ValueError):
        cd.fetch_cisa(raw, bad)
    assert json.loads((raw / "cisa-stopransomware" / "SOURCE.json").read_text(encoding="utf-8"))["advisories"] == 2
    # a list page with too few advisories, or a missing page, is refused
    monkeypatch.setattr(cd, "CISA_MIN_ADVISORIES", 10)
    with pytest.raises(ValueError, match="links only"):
        cd.parse_cisa({"list.html": (DATA / "cisa_list.html").read_bytes()})
    monkeypatch.setattr(cd, "CISA_MIN_ADVISORIES", 2)
    with pytest.raises(ValueError, match="missing"):
        cd.parse_cisa({"list.html": (DATA / "cisa_list.html").read_bytes(), "aa22-152a.html": (DATA / "cisa_aa22-152a.html").read_bytes()})
    # when the actor is renamed, the next link run drops the link (links are derived, never stored by guess)
    s.get(Actor, "actor:karakurt").name = "Other"
    s.get(Actor, "actor:karakurt").aliases = []
    s.commit()
    cd.link_advisories(s)
    assert s.get(Advisory, "AA22-152A").actor_ids == []


def test_cisa_403_says_what_to_do(tmp_path):
    import httpx
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(403, text="denied")))
    with pytest.raises(RuntimeError, match="--from-dir"):
        cd.fetch_cisa(tmp_path / "raw", None, client)


# ------------------------------------------------------------------ California AG
def test_ca_parse_real_rows(monkeypatch):
    monkeypatch.setattr(cd, "CA_MIN_ROWS", 5)
    data = (DATA / "ca_breaches.csv").read_bytes()
    assert cd.check_ca(data) == 11
    rows = cd.parse_ca(data)
    assert len(rows) == 9                                                          # two rows with no organisation name are skipped
    first = rows[0]
    assert first["organization"] == "Maritz Holdings, Inc." and first["submitted"] == "2026-12-04"
    assert first["started"] == "2026-10-05" and first["ended"] == "2026-10-12" and first["breach_dates"] == "10/05/2026, 10/12/2026"
    assert rows[1]["ended"] is None and rows[1]["started"] == "2026-10-31"
    assert [r["organization"] for r in rows if r["organization"].startswith("Volt")] == ["Volt Information Sciences, Inc."] * 2
    ids = [r["id"] for r in rows]
    assert len(set(ids)) == len(ids) and ids[-3].endswith("-1") is False and ids[-1].endswith("-3") and ids[-2].endswith("-2")   # identical rows all kept
    assert all(r["families"] == ["data-breach"] for r in rows)


def test_ca_validation_rejects_bad_files(monkeypatch):
    good = (DATA / "ca_breaches.csv").read_text(encoding="utf-8")
    monkeypatch.setattr(cd, "CA_MIN_ROWS", 5)
    assert cd.check_ca(good.encode()) == 11
    assert cd.check_ca(good.replace("Date(s) of Breach  (if known)", "Date(s) of Breach (if known)").encode()) == 11    # spacing aside
    for name, text in {"header": good.replace("Reported Date", "Filed"), "reported date": good.replace('"12/04/2026"', '"2026-12-04"'),
                       "short row": good + '"Org","01/01/2026"\n'}.items():
        with pytest.raises(ValueError):
            cd.check_ca(text.encode())
        assert name
    monkeypatch.setattr(cd, "CA_MIN_ROWS", 4000)
    with pytest.raises(ValueError, match="rows"):
        cd.check_ca(good.encode())


def test_ca_fetch_load_and_matching_with_leak_site_claims(s, tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "CA_MIN_ROWS", 5)
    raw = tmp_path / "raw"
    meta = cd.fetch_ca(raw, DATA)
    assert meta["id"] == "ca-ag-breaches" and meta["rows_in_file"] == 11 and "public domain" in meta["license"].lower()
    assert cd.load_ca(s, raw) == 9
    assert s.scalar(select(Source).where(Source.name == "ca-ag-breaches")).loaded_sha256
    assert cd.load_ca(s, raw) == 9 and len(s.scalars(select(CaBreach)).all()) == 9     # reload replaces
    assert cd.load_ca(s, raw, force=False) == 0
    # a leak-site claim naming the same organisation within a year becomes a possible match, dataset "ca-ag-breaches"
    from datetime import datetime, timezone
    g = Group(slug="akira", display_name="Akira")
    s.add(g)
    s.flush()
    s.add(Victim(fingerprint="f1", group_id=g.id, title="Dorsata", norm_title="dorsata", title_kind="org", published="2026-11-20",
                 discovered=datetime(2026, 11, 20, tzinfo=timezone.utc), actor_id="actor:akira", org_key="org:dorsata", country="US"))
    s.commit()
    counts = cd.rebuild_org_matches(s)
    assert counts["ca-ag-breaches"] == 1
    m = s.scalars(select(OrgMatch).where(OrgMatch.dataset == "ca-ag-breaches")).one()
    assert m.record_name == "Dorsata, Inc." and m.record_date == "2026-12-02" and m.days_apart == -12 and m.actor_id == "actor:akira"
    # a bad replacement file never replaces the old one
    junk = tmp_path / "junk"
    junk.mkdir()
    (junk / "breaches.csv").write_text('"A","B","C"\n"x","y","z"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        cd.fetch_ca(raw, junk)
    assert cd.parse_ca((raw / "ca-ag-breaches" / "breaches.csv").read_bytes())


def test_datasets_registered_with_licences(s):
    for ds_id in ("first-epss", "cisa-stopransomware", "ca-ag-breaches"):
        assert ds_id in cd.DATASETS
        src = _src(s, ds_id)
        assert src.license and src.layer == "statistics" and src.title
    assert "EPSS by FIRST" in _src(s, "first-epss").license
    assert {"first-epss", "cisa-stopransomware", "ca-ag-breaches"}.isdisjoint(cd.OPT_IN)        # all three may be shipped


def _src(s, ds_id):
    from app import loaders
    return loaders.source(s, ds_id)


def test_a_failed_dataset_never_stops_the_others(s, tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "CA_MIN_ROWS", 5)
    raw = tmp_path / "raw"
    cd.fetch_ca(raw, DATA)
    _commit(raw, "first-epss", {"epss_scores.csv.gz": b"corrupt"})
    out = cd.load_all(s, raw, {"first-epss", "ca-ag-breaches"})
    assert out["first-epss"].startswith("failed") and out["ca-ag-breaches"] == 9


def test_shipped_raw_files_validate():
    """The raw files kept in data/raw (the real downloads) pass the same validation the loader applies."""
    ca = SHIPPED / "ca-ag-breaches" / "breaches.csv"
    if ca.exists():
        assert cd.check_ca(ca.read_bytes()) >= 4000
    ep = SHIPPED / "first-epss" / "epss_scores.csv.gz"
    if ep.exists():
        assert cd.parse_epss(ep.read_bytes(), set())[1]["total"] >= 100_000
    d = SHIPPED / "cisa-stopransomware"
    if d.exists():
        rows = cd.parse_cisa({p.name: p.read_bytes() for p in d.glob("*.html")})
        assert len(rows) >= 10 and all(cd.CODE_RE.match(r["code"]) and r["released"] for r in rows)


# ------------------------------------------------------------------ API
@pytest.fixture
def api(tmp_path):
    eng = create_engine(f"sqlite:///{(tmp_path / 'api.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        src = Source(name="fixture", kind="archive", layer="statistics")
        s.add(src)
        s.flush()
        sid = src.id
        s.add_all([Actor(id="actor:karakurt", name="Karakurt", kind="ransomware", aliases=[]),
                   Vulnerability(cve="CVE-2024-3400", vendor="Palo Alto Networks", product="PAN-OS", name="GlobalProtect command injection",
                                 kev_added="2024-04-12", kev_ransomware="Unknown"),
                   Vulnerability(cve="CVE-2021-44228", vendor="Apache", product="Log4j2", name="Log4Shell", kev_added="2021-12-10", kev_ransomware="Known"),
                   Vulnerability(cve="CVE-2024-9", vendor="X", product="Y", name="No score", kev_added="2024-05-01", kev_ransomware="Unknown")])
        s.add_all([Epss(cve="CVE-2024-3400", epss=0.99999, percentile=1.0, score_date="2026-12-08", model_version="v2026.06.15", source_id=sid),
                   Epss(cve="CVE-2021-44228", epss=0.99999, percentile=1.0, score_date="2026-12-08", model_version="v2026.06.15", source_id=sid)])
        s.add_all([Advisory(code="AA22-152A", title="Karakurt Data Extortion Group", released="2022-06-01", updated="2023-12-12",
                            url="https://www.cisa.gov/news-events/cybersecurity-advisories/aa22-152a",
                            stix_url="https://www.cisa.gov/sites/default/files/publications/AA22-152A.stix.xml", actor_ids=["actor:karakurt"], source_id=sid),
                   Advisory(code="AA21-287A", title="Ongoing Cyber Threats to U.S. Water and Wastewater Systems", released="2021-10-14", updated="2021-10-25",
                            url="javascript:alert(1)", stix_url=None, actor_ids=[], source_id=sid)])
        s.add_all([CaBreach(id="CA:1", organization="Maritz Holdings, Inc.", submitted="2026-12-04", breach_dates="10/05/2026, 10/12/2026",
                            started="2026-10-05", ended="2026-10-12", families=["data-breach"], source_id=sid),
                   CaBreach(id="CA:2", organization="Old Co", submitted="2022-01-04", breach_dates="", families=["data-breach"], source_id=sid)])
        s.commit()
        c = make_app(s)
        c.session = s
        yield c


def get(c, name, **params):
    r = c.get(f"/api/crime/{name}", params=params)
    assert r.status_code == 200, (name, r.text[:300])
    return r.json()


def test_exploited_rows_carry_epss(api):
    j = get(api, "exploited", start="2021-01-01", end="2026-12-31")
    assert j["epss"] == {"model_version": "v2026.06.15", "score_date": "2026-12-08", "url": "https://www.first.org/epss",
                         "attribution": "EPSS by FIRST, https://www.first.org/epss"}
    assert j["loaded"] == {"cisa-kev": True, "first-epss": True} and "first-epss" in j["sources"]
    by = {r["cve"]: r for r in j["recent"]}
    assert by["CVE-2024-3400"]["epss"] == 0.99999 and by["CVE-2024-3400"]["epss_percentile"] == 1.0
    assert by["CVE-2024-9"]["epss"] is None and by["CVE-2024-9"]["epss_percentile"] is None        # no score: null, never made up


def test_epss_helpers(api):
    s = api.session
    assert crime_api.epss_for(s, ["cve-2024-3400", "CVE-2024-9", None]) == {"CVE-2024-3400": {"epss": 0.99999, "percentile": 1.0}}
    assert crime_api.epss_meta(s)["model_version"] == "v2026.06.15"


def test_advisories_endpoint(api):
    j = get(api, "advisories", start="2022-01-01", end="2022-12-31")
    assert j["total"] == 2 and j["window"] == {"advisories": 1, "linked_to_actor": 1}
    assert [r["code"] for r in j["rows"]] == ["AA22-152A", "AA21-287A"]                # newest first
    a = j["rows"][0]
    assert a["released"] == "2022-06-01" and a["updated"] == "2023-12-12" and a["in_window"] is True
    assert a["actors"] == [{"id": "actor:karakurt", "name": "Karakurt"}] and a["stix_url"].endswith("AA22-152A.stix.xml")
    b = j["rows"][1]
    assert b["in_window"] is False and b["url"] is None and b["actors"] == []            # a non-http link never leaves the API
    assert j["by_year"] == [{"year": 2021, "advisories": 1}, {"year": 2022, "advisories": 1}]
    assert j["loaded"] == {"cisa-stopransomware": True}


def test_breaches_include_california(api):
    j = get(api, "breaches", start="2026-01-01", end="2026-12-31")
    ca = j["ca"]
    assert ca["total"] == 2 and ca["window"] == {"notices": 1, "matched_to_leak_site": 0}
    assert ca["rows"][0]["organization"] == "Maritz Holdings, Inc." and ca["rows"][0]["started"] == "2026-10-05"
    assert ca["by_year"] == [{"year": 2022, "notices": 1}, {"year": 2026, "notices": 1}]
    assert j["loaded"]["ca-ag-breaches"] is True and "ca-ag-breaches" in j["sources"]
    assert j["wa"]["window"] is None                                                       # Washington is untouched by California rows


def test_summary_cards_headline_and_coverage(api):
    j = get(api, "summary", start="2022-01-01", end="2026-12-31")
    cards = {c["id"]: c for c in j["cards"]}
    for ds_id, rows in (("first-epss", 2), ("cisa-stopransomware", 2), ("ca-ag-breaches", 2)):
        assert cards[ds_id]["rows"] == rows and cards[ds_id]["loaded"] is True
    assert cards["first-epss"]["unit"] == "scores" and cards["cisa-stopransomware"]["unit"] == "advisories"
    assert j["headline"]["ca"] == {"notices": 2} and j["headline"]["advisories"] == {"advisories": 1, "total": 2}
    assert j["coverage"]["cells"]["exploitation"]["first-epss"] == 2 and j["coverage"]["cells"]["ransomware"]["cisa-stopransomware"] == 2


def test_actor_extras_lists_its_advisories(api):
    x = crime_api.actor_extras(api.session, "actor:karakurt", "2022-01-01", "2022-12-31")
    assert [a["code"] for a in x["advisories"]] == ["AA22-152A"]
    assert x["advisories"][0]["actors"] == [{"id": "actor:karakurt", "name": "Karakurt"}]
    assert crime_api.actor_extras(api.session, "actor:nobody", None, None)["advisories"] == []


def test_old_database_without_the_new_tables(tmp_path):
    """A release database that predates these tables: every endpoint still answers, with the new parts empty."""
    eng = create_engine(f"sqlite:///{(tmp_path / 'old.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    for t in (Epss, Advisory, CaBreach):
        t.__table__.drop(eng)
    with Session(eng) as s:
        s.add(Vulnerability(cve="CVE-2024-3400", vendor="v", product="p", name="n", kev_added="2024-04-12", kev_ransomware="Unknown"))
        s.commit()
        c = make_app(s)
        for name in ("summary", "breaches", "matches", "exploited", "advisories"):
            assert c.get(f"/api/crime/{name}").status_code == 200, name
        ex = get(c, "exploited")
        assert ex["epss"] is None and ex["recent"][0]["epss"] is None
        assert get(c, "advisories")["rows"] == [] and get(c, "breaches")["ca"]["window"] is None
        assert crime_api.epss_for(s, ["CVE-2024-3400"]) == {} and crime_api.actor_extras(s, "actor:x", None, None)["advisories"] == []


def test_old_database_load_creates_tables(tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "CA_MIN_ROWS", 5)
    eng = create_engine(f"sqlite:///{(tmp_path / 'old2.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    for t in (Epss, Advisory, CaBreach):
        t.__table__.drop(eng)
    raw = tmp_path / "raw"
    cd.fetch_ca(raw, DATA)
    with Session(eng) as s:
        assert cd.load_all(s, raw, {"ca-ag-breaches"})["ca-ag-breaches"] == 9
        assert cd.rebuild_org_matches(s)["ca-ag-breaches"] == 0


# ------------------------------------------------------------------ first start on a database that predates the tables
def test_missing_datasets_decision_and_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setattr(cd, "CA_MIN_ROWS", 5)
    raw = tmp_path / "raw"
    cd.fetch_ca(raw, DATA)
    _commit(raw, "first-epss", {"epss_scores.csv.gz": b"corrupt"})                 # present but corrupt
    eng = create_engine(f"sqlite:///{(tmp_path / 'rel.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    for t in (Epss, Advisory, CaBreach):                                           # a release database made before these tables
        t.__table__.drop(eng)
    with Session(eng) as s:
        assert cd.missing_datasets(s, tmp_path / "none") == []                     # no raw files: nothing to load
        assert cd.missing_datasets(s, raw) == ["first-epss", "ca-ag-breaches"]     # cisa has no raw files here
        out = cd.bootstrap(s, raw)
        assert out["ca-ag-breaches"] == 9 and out["first-epss"].startswith("skipped")   # corrupt file skipped, others loaded
        assert cd.missing_datasets(s, raw) == ["first-epss"]                       # filled tables are never reloaded
        s.add(CaBreach(id="CA:mine", organization="Kept", source_id=1))
        s.commit()
        assert cd.bootstrap(s, raw) == {"first-epss": out["first-epss"]} and s.get(CaBreach, "CA:mine") is not None
