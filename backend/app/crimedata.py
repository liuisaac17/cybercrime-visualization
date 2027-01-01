"""Crime statistics beyond leak-site claims: fourteen datasets, fetched, kept with provenance, and loaded into tables.

  python -m app.crimedata fetch [--only ID ...] [--from-dir DIR]   # download into data/raw/<id>/ (+ SOURCE.json)
  python -m app.crimedata load [--only ID ...]                     # (re)load the tables from data/raw
  python -m app.crimedata status                                   # rows per table, date range, retrieved_at

  hhs-ocr-breaches  HHS Office for Civil Rights: breaches of health information affecting 500+ people  -> crime_health_breaches
  hibp-breaches     Have I Been Pwned: breaches loaded into the service                                -> crime_credential_breaches
  fbi-ic3           FBI Internet Crime Complaint Center annual reports: complaints and losses by type  -> crime_complaint_stats
  jpcert-phishurl   JPCERT/CC phishing URL list, counted per month and spoofed brand (no URLs kept)    -> crime_phishing_monthly
  vcdb              VERIS Community Database: publicly reported incidents coded in VERIS               -> crime_incidents
  wa-ag-breaches    Washington Attorney General data breach notices (500+ residents)                   -> crime_state_breaches
  sec-8k-105        SEC 8-K Item 1.05 material cybersecurity incident filings (set SEC_USER_AGENT)     -> crime_sec_disclosures
  ofac-sdn-cyber    US Treasury OFAC cyber-related sanctions (CYBER2/3/4) and their crypto addresses   -> crime_sanctions, wallets
  defillama-hacks   DeFiLlama crypto hacks (non-commercial terms)                                      -> crime_crypto_hacks
  eurepoc           EuRepoC politically relevant cyber incidents (CC BY-NC 4.0)                        -> crime_political_incidents
  cafc-fraud        Canadian Anti-Fraud Centre reports, aggregated per month/category/method/region    -> crime_fraud_reports
  first-epss        FIRST EPSS exploit-prediction scores for the CVEs the dashboard shows              -> crime_epss
  cisa-stopransomware CISA #StopRansomware joint advisories (code, title, release date, STIX link)      -> crime_advisories
  ca-ag-breaches    California Attorney General data breach notices                                    -> crime_ca_breaches

After a load, `link_actors` (sanctions, political incidents, hacks, OFAC wallets) and `rebuild_org_matches` (HHS/WA/SEC
records vs leak-site claims) run; both are leads, not confirmations. `python -m app.crimedata link` runs only these.

`--from-dir DIR` reads files already downloaded into DIR (hhs/*.csv, open/hibp_breaches.json, open/vcdb.csv.zip,
ic3/ic3_<year>.pdf) instead of using the network, where the dataset allows it. Raw files are written to a temporary
directory and swapped in only when complete and valid, so a failed fetch leaves the previous copy alone. Anything
downloaded is treated as data: it is parsed, never executed.

Every data/raw/<id>/SOURCE.json has the shape opendata.refresh writes (id, title, homepage, license, license_url,
retrieved_at, files[{path, bytes, sha256, upstream_url, upstream_sha256?, filter?}]) plus publisher, what_it_is and
caveats. A file entry with "stored": false names an upstream file that was read but is not kept (a PDF, a 16 MB zip).
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import importlib.util
import io
import json
import logging
import os
import re
import shutil
import sys
import time
import zipfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import delete, func, inspect, select
from sqlalchemy.orm import Session

from .models import (Actor, Advisory, Base, CaBreach, CodedIncident, ComplaintStat, CredentialBreach, CryptoHack, Epss, FraudReportStat, HealthBreach, OrgMatch,
                     PhishingMonthly, PoliticalIncident, Sanction, SecDisclosure, Source, StateBreach)
from .redact import redact
from .opendata import RAW_DIR

log = logging.getLogger("crimedata")

UA = {"User-Agent": "cybercrime-dashboard-research/0.3 (academic research on public data)"}

# family id -> label. Order is the display order.
FAMILIES: dict[str, str] = {
    "ransomware": "Ransomware",
    "phishing": "Phishing & spoofing",
    "data-breach": "Data breaches",
    "identity-theft": "Identity theft & account takeover",
    "harassment": "Cyberstalking, harassment & threats",
    "dos": "Denial of service",
    "extortion": "Extortion & sextortion",
    "malware": "Malware & botnets",
    "fraud": "Fraud & scams",
    "exploitation": "Exploited vulnerabilities",
    "insider": "Insider misuse",
}

HHS_URL = "https://ocrportal.hhs.gov/ocr/breach/breach_report_hip.jsf"
HIBP_URL = "https://haveibeenpwned.com/api/v3/breaches"
IC3_URL = "https://www.ic3.gov/AnnualReport/Reports/{year}_IC3Report.pdf"
IC3_YEARS = range(2020, 2026)
JP_REPO, JP_BRANCH = "JPCERTCC/phishurl-list", "main"
VCDB_REPO, VCDB_BRANCH, VCDB_PATH = "vz-risk/VCDB", "master", "data/csv/vcdb.csv.zip"
JP_DELAY = 0.3


# ================================================================== raw-directory writing
def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def file_entry(path: str, data: bytes, upstream_url: str | None = None, upstream_sha256: str | None = None,
               filter: str | None = None, stored: bool = True) -> dict:
    e = {"path": path, "bytes": len(data), "sha256": sha256_bytes(data)}
    if upstream_url:
        e["upstream_url"] = upstream_url
    if upstream_sha256:
        e["upstream_sha256"] = upstream_sha256
    if filter:
        e["filter"] = filter
    if not stored:
        e["stored"] = False
    return e


def commit_dataset(raw: Path, ds_id: str, meta: dict, files: dict[str, bytes]) -> dict:
    """Write `files` and SOURCE.json into a temporary directory and swap it in for data/raw/<id>."""
    out_dir, tmp = raw / ds_id, raw / f".{ds_id}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    for name, data in files.items():
        (tmp / name).write_bytes(data)
    meta = {"id": ds_id, **meta, "retrieved_at": _now()}
    (tmp / "SOURCE.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    tmp.rename(out_dir)
    return meta


def _client() -> httpx.Client:
    return httpx.Client(timeout=120, headers=UA, follow_redirects=True)


def _staged(from_dir: Path | None, *candidates: str) -> Path | None:
    """A file already downloaded into `from_dir` (tried as given, then by bare name)."""
    if not from_dir:
        return None
    for c in candidates:
        for p in (from_dir / c, from_dir / Path(c).name):
            if p.is_file():
                return p
    return None


# ================================================================== a) HHS OCR breach portal
HHS_META = dict(
    title="HHS OCR breach portal: breaches of unsecured protected health information (500+ individuals)",
    publisher="U.S. Department of Health and Human Services, Office for Civil Rights",
    homepage="https://ocrportal.hhs.gov/ocr/breach/breach_report_hip.jsf",
    license="Public domain (US federal government work)",
    license_url="https://www.hhs.gov/about/website-policies/index.html",
    what_it_is="Every breach of health information that HIPAA-covered entities and their business associates reported to OCR as affecting 500 or more people.",
    caveats=[
        "Only breaches affecting 500 or more people are listed; smaller breaches are reported to OCR but not published here.",
        "The 'under investigation' list covers roughly the last 24 months; closed cases move to the archive.",
        "Descriptions are written by OCR when a case closes, so only archive rows have one.",
        "Individuals affected is the covered entity's own estimate and is often revised.",
    ])
HHS_FILES = (("under_investigation.csv", "under-investigation"), ("archive.csv", "archive"))


def check_hhs_csv(data: bytes, name: str = "") -> int:
    """Rows in an HHS export, or ValueError if it does not look like one."""
    text = data.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    hdr = rows[0] if rows else []
    if len(hdr) < 9 or hdr[1:7] != ["State", "Covered Entity Type", "Individuals Affected", "Breach Submission Date",
                                    "Type of Breach", "Location of Breached Information"] or hdr[8] != "Web Description":
        raise ValueError(f"{name}: unexpected header {hdr[:9]}")
    if len(rows) - 1 <= 500:
        raise ValueError(f"{name}: only {len(rows) - 1} rows")
    return len(rows) - 1


def hhs_download(client: httpx.Client) -> dict[str, bytes]:
    """The portal is a JSF/PrimeFaces page: read the form state and element ids from the page, export the open cases,
    switch to the archive tab with the same ajax call the browser sends, and export that. Ids are read from the page,
    never assumed."""
    r = client.get(HHS_URL)
    r.raise_for_status()
    page = r.text
    vs = re.search(r'name="javax.faces.ViewState"[^>]*value="([^"]+)"', page)
    tv = re.search(r'PrimeFaces.cw\("TabView","[^"]+",\{id:"([^"]+)"', page)
    csv_id = re.search(r"\{'(ocrForm:[^']+)':'[^']+'\},''\);return false\"[^>]*>\s*<img[^>]*Export as CSV", page)
    if not (vs and tv and csv_id):
        raise RuntimeError("HHS portal page layout changed: could not find the form state, tab view or CSV button")
    vs, tv, csv_id = vs.group(1), tv.group(1), csv_id.group(1)

    def export(index: str, state: str) -> bytes:
        r = client.post(HHS_URL, data={"ocrForm": "ocrForm", f"{tv}_activeIndex": index, csv_id: csv_id,
                                       "javax.faces.ViewState": state}, timeout=180)
        r.raise_for_status()
        return r.content

    out = {"under_investigation.csv": export("0", vs)}
    tab = {"javax.faces.partial.ajax": "true", "javax.faces.source": tv, "javax.faces.partial.execute": tv,
           "javax.faces.partial.render": "ocrForm:breachReports ocrForm:results",
           "javax.faces.behavior.event": "tabChange", "javax.faces.partial.event": "tabChange",
           f"{tv}_newTab": f"{tv}:archiveTab", f"{tv}_tabindex": "1", "ocrForm": "ocrForm",
           f"{tv}_activeIndex": "1", "javax.faces.ViewState": vs}
    r = client.post(HHS_URL, data=tab, headers={"Faces-Request": "partial/ajax", "X-Requested-With": "XMLHttpRequest"})
    r.raise_for_status()
    m = re.search(r"ViewState[^>]*><!\[CDATA\[([^\]]+)\]\]>", r.text)
    out["archive.csv"] = export("1", m.group(1) if m else vs)
    return out


def fetch_hhs(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    staged = {n: _staged(from_dir, f"hhs/{n}") for n, _ in HHS_FILES}
    if from_dir and all(staged.values()):
        data = {n: p.read_bytes() for n, p in staged.items()}
    else:
        data = hhs_download(client or _client())
    for n, b in data.items():
        check_hhs_csv(b, n)                                  # a bad export must not replace a good copy
    files = [file_entry(n, b, HHS_URL) for n, b in data.items()]
    return commit_dataset(raw, "hhs-ocr-breaches", {**HHS_META, "files": files}, data)


_MENTIONS = {"ransomware": re.compile(r"\bransom", re.I), "phishing": re.compile(r"phish", re.I),
             "malware": re.compile(r"malware|\bvirus\b|trojan", re.I), "extortion": re.compile(r"extort", re.I),
             "identity-theft": re.compile(r"identity theft", re.I)}


def hhs_mentions(text: str | None) -> list[str]:
    return [k for k, rx in _MENTIONS.items() if text and rx.search(text)]


def _iso_us(v: str | None) -> str | None:
    try:
        return datetime.strptime((v or "").strip(), "%m/%d/%Y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _int(v) -> int | None:
    try:
        return int(float(str(v).replace(",", "").replace("$", "").strip()))
    except (ValueError, TypeError):
        return None


def parse_hhs(data: bytes, status: str) -> list[dict]:
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace"))))
    out = []
    for r in rows[1:]:
        if len(r) < 7 or not r[0].strip():
            continue
        r = r + [""] * (9 - len(r))
        desc = r[8].strip() or None
        out.append({"entity": r[0].strip()[:300], "state": (r[1].strip() or None) and r[1].strip()[:2],
                    "entity_type": r[2].strip() or None, "individuals": _int(r[3]), "submitted": _iso_us(r[4]),
                    "breach_type": r[5].strip() or None, "location": r[6].strip()[:200] or None,
                    "business_associate": {"yes": True, "no": False}.get(r[7].strip().lower()),
                    "description": desc, "status": status, "mentions": hhs_mentions(desc)})
    return out


# ================================================================== b) Have I Been Pwned
HIBP_META = dict(
    title="Have I Been Pwned: breaches",
    publisher="Have I Been Pwned (Troy Hunt)",
    homepage="https://haveibeenpwned.com",
    license="CC BY 4.0 (attribution: Have I Been Pwned)",
    license_url="https://haveibeenpwned.com/API/v3#License",
    what_it_is="Every data breach loaded into Have I Been Pwned, with the number of accounts, the kinds of data exposed and the breach date.",
    caveats=[
        "Counts are accounts (usually email addresses), not people: one person can be in a breach many times.",
        "The breach date is when it happened, often years before the data was loaded; the added date is when HIBP loaded it.",
        "Fabricated breaches and spam lists are flagged (is_fabricated, is_spam_list), not removed.",
        "Only breaches that reached HIBP are listed: this is not a count of all breaches.",
    ])


def fetch_hibp(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    p = _staged(from_dir, "open/hibp_breaches.json")
    if p:
        data = p.read_bytes()
    else:
        r = (client or _client()).get(HIBP_URL)
        r.raise_for_status()
        data = r.content
    arr = json.loads(data)
    if not isinstance(arr, list) or len(arr) < 100 or not all("Name" in b and "PwnCount" in b for b in arr[:50]):
        raise ValueError("HIBP: unexpected response shape")
    return commit_dataset(raw, "hibp-breaches", {**HIBP_META, "files": [file_entry("breaches.json", data, HIBP_URL)]},
                          {"breaches.json": data})


_TAGS = re.compile(r"<[^>]*>")


def plain_text(s: str | None) -> str | None:
    """HIBP descriptions are HTML: drop tags, decode entities, collapse whitespace."""
    if not s:
        return None
    return re.sub(r"\s+", " ", html.unescape(_TAGS.sub(" ", s))).replace(" .", ".").replace(" ,", ",").strip() or None


def _day(v) -> str | None:
    m = re.match(r"(\d{4}-\d{2}-\d{2})", str(v or ""))
    return m.group(1) if m else None


# ================================================================== c) FBI IC3
IC3_META = dict(
    title="FBI IC3 annual reports: complaints and reported losses by crime type",
    publisher="Federal Bureau of Investigation, Internet Crime Complaint Center (IC3)",
    homepage="https://www.ic3.gov/AnnualReport/Reports",
    license="Public domain (US federal government work)",
    license_url="https://www.fbi.gov/policies/privacy-policy",
    what_it_is="The three-year comparison tables of complaints and reported losses per crime type from the IC3 annual reports 2020-2025, covering 2018-2025.",
    caveats=[
        "Complaints are what victims chose to report to IC3; under-reporting is large, so these are not crime counts.",
        "Crime-type names and definitions changed between reports (phishing and spoofing were merged; harassment and threats of violence were split in 2021), so series breaks are shown, not merged.",
        "Where two reports print the same year the figures agree (the extraction refuses to write otherwise); the reports column lists which reports print each figure.",
        "The PDFs are not stored here; ic3_crime_types.csv is the artefact, rebuilt by scripts/extract_ic3.py.",
    ])


def _ic3_script():
    p = Path(__file__).resolve().parents[2] / "scripts" / "extract_ic3.py"
    spec = importlib.util.spec_from_file_location("extract_ic3", p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("extract_ic3", mod)
    spec.loader.exec_module(mod)
    return mod


def fetch_ic3(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    """Rebuild the CSV from the reports when pdftotext is available (PDFs from --from-dir, else downloaded). Without
    pdftotext the shipped CSV is kept and this says so."""
    ex = _ic3_script()
    if not shutil.which("pdftotext"):
        old = raw / "fbi-ic3" / "SOURCE.json"
        if not old.exists():
            raise RuntimeError("pdftotext is not on PATH and there is no shipped fbi-ic3 CSV")
        log.warning("fbi-ic3: pdftotext is not on PATH, so ic3_crime_types.csv was kept as shipped")
        return json.loads(old.read_text(encoding="utf-8"))
    tmp = raw / ".fbi-ic3.pdfs"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    try:
        pdfs, entries = [], []
        for y in IC3_YEARS:
            src = _staged(from_dir, f"ic3/ic3_{y}.pdf", f"{y}_IC3Report.pdf")
            if src:
                data = src.read_bytes()
            else:
                r = (client or _client()).get(IC3_URL.format(year=y), timeout=180)
                r.raise_for_status()
                data = r.content
            if not data.startswith(b"%PDF"):
                raise ValueError(f"IC3 {y}: not a PDF")
            dest = tmp / f"{y}_IC3Report.pdf"
            dest.write_bytes(data)
            pdfs.append(dest)
            entries.append(file_entry(f"{y}_IC3Report.pdf", data, IC3_URL.format(year=y), sha256_bytes(data), stored=False))
        rows, _ = ex.extract(pdfs)                           # raises ConflictError rather than choose between figures
        ex.write_csv(rows, tmp / "ic3_crime_types.csv")
        csv_bytes = (tmp / "ic3_crime_types.csv").read_bytes()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    files = [file_entry("ic3_crime_types.csv", csv_bytes, "https://www.ic3.gov/AnnualReport/Reports",
                        filter="crime-type tables extracted from the PDFs below by scripts/extract_ic3.py")] + entries
    return commit_dataset(raw, "fbi-ic3", {**IC3_META, "files": files}, {"ic3_crime_types.csv": csv_bytes})


# ================================================================== d) JPCERT/CC phishing URLs
JP_META = dict(
    title="JPCERT/CC phishing URL list: counts per month and spoofed brand",
    publisher="JPCERT/CC (Japan Computer Emergency Response Team Coordination Center)",
    homepage="https://github.com/JPCERTCC/phishurl-list",
    license="No licence stated by the publisher: only aggregate counts are stored, never the URLs",
    license_url="https://github.com/JPCERTCC/phishurl-list",
    what_it_is="How many phishing URLs, and on how many distinct host names, JPCERT/CC confirmed each month for each spoofed brand.",
    caveats=[
        "These are URLs JPCERT/CC confirmed, mostly targeting Japan: not phishing worldwide.",
        "Counts reflect JPCERT/CC's collection effort, not all phishing; a change in a month may be a change in effort.",
        "One campaign can register many URLs, so URL counts overstate the number of campaigns (hosts is closer).",
        "The repository states no licence, so the URLs themselves are not stored or shown, only counts.",
    ])
_JP_FILE = re.compile(r"^(20\d\d)/(20\d\d)(\d\d)\.csv$")


def host_of(url: str) -> str | None:
    u = (url or "").strip().replace("[.]", ".").replace("hxxp", "http")
    if not u:
        return None
    if "://" not in u:
        u = "//" + u
    try:
        return (urlsplit(u).hostname or "").lower() or None
    except ValueError:
        return None


def aggregate_phishurl(month: str, data: bytes) -> dict[str, dict]:
    """{brand: {"urls": n, "hosts": set()}} for one month's CSV (columns date,URL,description). The URLs are
    counted and reduced to host names for the distinct count; nothing returned contains a URL."""
    out: dict[str, dict] = defaultdict(lambda: {"urls": 0, "hosts": set()})
    for row in csv.DictReader(io.StringIO(data.decode("utf-8-sig", errors="replace"))):
        row = {(k or "").strip().lower(): (v or "") for k, v in row.items()}
        url = row.get("url", "").strip()
        if not url:
            continue
        brand = re.sub(r"\s+", " ", row.get("description", "")).strip()[:120] or "(not stated)"
        out[brand]["urls"] += 1
        h = host_of(url)
        if h:
            out[brand]["hosts"].add(h)
    return out


def fetch_jpcert(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None,
                 delay: float = JP_DELAY) -> dict:
    c = client or _client()
    r = c.get(f"https://api.github.com/repos/{JP_REPO}/git/trees/{JP_BRANCH}?recursive=1")
    r.raise_for_status()
    tree = r.json()
    if tree.get("truncated"):
        raise RuntimeError("JPCERT file list was truncated by the GitHub API")
    paths = sorted(t["path"] for t in tree["tree"] if t["type"] == "blob" and _JP_FILE.match(t["path"]))
    if len(paths) < 12:
        raise RuntimeError(f"JPCERT: only {len(paths)} month files found")
    agg: dict[tuple[str, str], dict] = {}
    entries = []
    for i, p in enumerate(paths):
        if i:
            time.sleep(delay)
        rr = c.get(f"https://raw.githubusercontent.com/{JP_REPO}/{JP_BRANCH}/{p}")
        rr.raise_for_status()
        m = _JP_FILE.match(p)
        month = f"{m.group(2)}-{m.group(3)}"
        for brand, v in aggregate_phishurl(month, rr.content).items():
            agg[(month, brand)] = {"urls": v["urls"], "hosts": len(v["hosts"])}
        entries.append(file_entry(p, rr.content, f"https://github.com/{JP_REPO}/blob/{JP_BRANCH}/{p}",
                                  sha256_bytes(rr.content), stored=False))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["month", "brand", "urls", "hosts"])
    for (month, brand), v in sorted(agg.items()):
        w.writerow([month, brand, v["urls"], v["hosts"]])
    data = buf.getvalue().encode("utf-8")
    files = [file_entry("phishing_monthly.csv", data, f"https://github.com/{JP_REPO}", filter=f"aggregated from the {len(paths)} monthly files below: URLs per "
                        "month and brand, and distinct host names; the URLs themselves are not kept")] + entries
    return commit_dataset(raw, "jpcert-phishurl", {**JP_META, "repo": JP_REPO, "branch": JP_BRANCH, "files": files},
                          {"phishing_monthly.csv": data})


# ================================================================== e) VERIS Community Database
VCDB_META = dict(
    title="VERIS Community Database (VCDB): publicly reported security incidents, coded in VERIS",
    publisher="VERIS Community / Verizon (vz-risk)",
    homepage="https://github.com/vz-risk/VCDB",
    license="CC BY-SA 4.0 (LICENSE.txt in the repository; GitHub's licence detector reports 'Other')",
    license_url="https://github.com/vz-risk/VCDB/blob/master/LICENSE.txt",
    what_it_is="Incidents reported publicly (news, regulators, breach notices) and coded in the VERIS schema by volunteers: who did what to whom and what was lost.",
    caveats=[
        "Incidents are coded from public reports, not measured; coding quality varies.",
        "Not a random sample: healthcare incidents (sub_source 'phidbr') and 'priority' incidents were selected on purpose.",
        "Counts by year reflect coding effort and what was reported, not crime trends.",
        "vcdb_reduced.csv is an adaptation (a subset of columns, summaries cut to 600 characters) of the CC BY-SA 4.0 original and carries the same licence.",
        "The upstream file reuses some incident_id values for many incidents; duplicates are kept and given a -2, -3 suffix.",
    ])

NAICS2 = {
    "11": "Agriculture, Forestry, Fishing and Hunting", "21": "Mining, Quarrying, and Oil and Gas Extraction",
    "22": "Utilities", "23": "Construction", "31": "Manufacturing", "32": "Manufacturing", "33": "Manufacturing",
    "31_33": "Manufacturing", "42": "Wholesale Trade", "44": "Retail Trade", "45": "Retail Trade", "44_45": "Retail Trade",
    "48": "Transportation and Warehousing", "49": "Transportation and Warehousing",
    "48_49": "Transportation and Warehousing", "51": "Information", "52": "Finance and Insurance",
    "53": "Real Estate and Rental and Leasing", "54": "Professional, Scientific, and Technical Services",
    "55": "Management of Companies and Enterprises", "56": "Administrative and Support Services",
    "61": "Educational Services", "62": "Health Care and Social Assistance", "71": "Arts, Entertainment, and Recreation",
    "72": "Accommodation and Food Services", "81": "Other Services", "92": "Public Administration",
}
ACTIONS = ("Hacking", "Malware", "Social", "Misuse", "Physical", "Error", "Environmental")
ACTORS = ("External", "Internal", "Partner")
_SKIP_VARIETY = {"Unknown", "Other", "NA"}
VCDB_COLUMNS = ["incident_id", "year", "month", "country", "industry", "actors", "actions", "varieties", "families",
                "data_total", "summary", "reference", "sub_source"]


def _t(row: dict, col: str) -> bool:
    return (row.get(col) or "").strip().upper() == "TRUE"


def _na(v: str | None) -> str | None:
    v = (v or "").strip()
    return None if v in ("", "NA") else v


def veris_families(row: dict) -> list[str]:
    """Families a VCDB incident belongs to, from its VERIS columns (an incident can be in several)."""
    v = lambda cat, name: _t(row, f"action.{cat}.variety.{name}")
    f = []
    if v("malware", "Ransomware"):
        f.append("ransomware")
    if v("social", "Phishing") or v("social", "Pretexting"):
        f.append("phishing")
    if _t(row, "attribute.confidentiality.data_disclosure.Yes"):
        f.append("data-breach")
    if v("hacking", "DoS"):
        f.append("dos")
    if v("social", "Extortion") or _t(row, "plus.attribute.confidentiality.data_abuse.Yes - Data ransomed"):
        f.append("extortion")
    if _t(row, "action.Malware") and not v("malware", "Ransomware"):
        f.append("malware")
    if v("social", "Scam"):
        f.append("fraud")
    if v("hacking", "Exploit vuln"):
        f.append("exploitation")
    if _t(row, "action.Misuse"):
        f.append("insider")
    return [k for k in FAMILIES if k in f]


def reduce_vcdb_row(row: dict, country_cols: list[str], variety_cols: list[tuple[str, str]]) -> dict:
    cc = sorted(c.rsplit(".", 1)[1] for c in country_cols if _t(row, c))
    cc = [c for c in cc if c not in ("Other", "Unknown")]
    vs = []
    for col, name in variety_cols:
        if _t(row, col) and name not in vs:
            vs.append(name)
    ind = (row.get("victim.industry2") or "").strip()
    return {
        "incident_id": (row.get("incident_id") or "").strip(),
        "year": _int(_na(row.get("timeline.incident.year"))), "month": _int(_na(row.get("timeline.incident.month"))),
        "country": cc[0] if cc else "", "industry": NAICS2.get(ind, ""),
        "actors": "|".join(a for a in ACTORS if _t(row, f"actor.{a}")),
        "actions": "|".join(a for a in ACTIONS if _t(row, f"action.{a}")),
        "varieties": "|".join(vs), "families": "|".join(veris_families(row)),
        "data_total": _int(_na(row.get("attribute.confidentiality.data_total"))),
        "summary": re.sub(r"\s+", " ", row.get("summary") or "").strip()[:600],
        "reference": (_na((row.get("reference") or "").split(";")[0].strip()) or "")[:500],
        "sub_source": _na(row.get("plus.sub_source")) or "",
    }


def reduce_vcdb(text_stream) -> bytes:
    """The 2,683-column VCDB export -> vcdb_reduced.csv (one row per incident, the columns the dashboard uses)."""
    csv.field_size_limit(1 << 24)
    rd = csv.DictReader(text_stream)
    cols = rd.fieldnames or []
    country_cols = [c for c in cols if c.startswith("victim.country.")]
    variety_cols = [(c, c.split(".variety.", 1)[1]) for c in cols
                    if re.match(r"action\.[a-z]+\.variety\.", c) and c.split(".variety.", 1)[1] not in _SKIP_VARIETY]
    for need in ("incident_id", "timeline.incident.year", "summary", "action.Hacking"):
        if need not in cols:
            raise ValueError(f"VCDB: column {need!r} missing; the export layout changed")
    buf = io.StringIO()
    w = csv.DictWriter(buf, VCDB_COLUMNS, lineterminator="\n")
    w.writeheader()
    seen: Counter = Counter()
    for row in rd:
        r = reduce_vcdb_row(row, country_cols, variety_cols)
        if not r["incident_id"]:
            continue
        seen[r["incident_id"]] += 1
        if seen[r["incident_id"]] > 1:
            r["incident_id"] = f"{r['incident_id']}-{seen[r['incident_id']]}"
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def fetch_vcdb(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    url = f"https://github.com/{VCDB_REPO}/blob/{VCDB_BRANCH}/{VCDB_PATH}"
    p = _staged(from_dir, "open/vcdb.csv.zip")
    if p:
        zdata = p.read_bytes()
    else:
        r = (client or _client()).get(f"https://raw.githubusercontent.com/{VCDB_REPO}/{VCDB_BRANCH}/{VCDB_PATH}", timeout=300)
        r.raise_for_status()
        zdata = r.content
    with zipfile.ZipFile(io.BytesIO(zdata)) as z:
        name = next((n for n in z.namelist() if n == "vcdb.csv"), None) or next(
            (n for n in z.namelist() if n.endswith("vcdb.csv")), None)
        if not name:
            raise ValueError("VCDB: no vcdb.csv in the zip")
        with z.open(name) as f:
            reduced = reduce_vcdb(io.TextIOWrapper(f, encoding="utf-8", newline=""))
    if reduced.count(b"\n") < 5000:
        raise ValueError("VCDB: far fewer incidents than expected")
    files = [file_entry("vcdb_reduced.csv", reduced, url, filter="one row per incident with the columns the dashboard uses; "
                        "families derived from the VERIS action/variety columns (see app/crimedata.py veris_families)"),
             file_entry("vcdb.csv.zip", zdata, url, sha256_bytes(zdata), stored=False)]
    return commit_dataset(raw, "vcdb", {**VCDB_META, "repo": VCDB_REPO, "branch": VCDB_BRANCH, "files": files},
                          {"vcdb_reduced.csv": reduced})


# ================================================================== batch 2: six more datasets
UA_PLAIN = "cybercrime-research-dashboard/1.0"       # the only identity the new fetchers send (no browser impersonation)
MORE_CHECK_DELAY = 1.0


def _plain_client(ua: str | None = None) -> httpx.Client:
    return httpx.Client(timeout=180, headers={"User-Agent": ua or UA_PLAIN}, follow_redirects=True)


def _staged_glob(from_dir: Path | None, sub: str, pattern: str) -> Path | None:
    """The newest file matching `pattern` in from_dir/sub or from_dir itself (names sort by date)."""
    if not from_dir:
        return None
    for d in (from_dir / sub, from_dir):
        found = sorted(p for p in d.glob(pattern) if p.is_file()) if d.is_dir() else []
        if found:
            return found[-1]
    return None


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ------------------------------------------------------------------ 1) Washington State AG data breach notices
WA_URL = "https://data.wa.gov/resource/sb4j-ca4h.json"
WA_META = dict(
    title="Washington State Attorney General: data breach notifications affecting Washington residents",
    publisher="Washington State Office of the Attorney General (via data.wa.gov)",
    homepage="https://data.wa.gov/d/sb4j-ca4h",
    license="Washington State open data (data.wa.gov terms of use)",
    license_url="https://data.wa.gov/api/views/sb4j-ca4h.json",
    what_it_is="Every data breach notice an organisation filed with the Washington Attorney General because it affected 500 or more Washington residents, with the attack type, dates, industry and residents affected.",
    caveats=[
        "Only notices affecting 500 or more Washingtonians are filed; the residents counted are Washington residents only, not everyone affected.",
        "The attack type is as reported by the organisation (Ransomware, Malware, Phishing, Skimmers, Other, Unclear/unknown, or blank when the cause was not a cyberattack).",
        "The portal's own 'year' field is Washington's fiscal year (notices submitted from July 2026 say 2027): it is never used here, dates come from the submission date.",
        "data.wa.gov's metadata names no licence; the data is Washington State open data published under the portal's terms of use.",
    ])
WA_FAMILY = {"Ransomware": "ransomware", "Phishing": "phishing", "Malware": "malware", "Skimmers": "fraud"}


def check_wa(arr) -> int:
    if not isinstance(arr, list) or len(arr) < 500 or not all("name" in r and "datesubmitted" in r for r in arr[:50]):
        raise ValueError("Washington breach notices: unexpected response shape")
    return len(arr)


def fetch_wa(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    p = _staged(from_dir, "wa/breaches.json", "wa_breaches_all.json")
    if p:
        data = p.read_bytes()
    else:
        c, page, rows, content = client or _plain_client(), 50000, [], b""
        while True:
            r = c.get(WA_URL, params={"$limit": page, "$offset": len(rows), "$order": "id"})
            r.raise_for_status()
            part = r.json()
            rows += part
            content = r.content
            if len(part) < page:
                break
            time.sleep(0.5)
        data = content if len(rows) == len(json.loads(content)) else json.dumps(rows, ensure_ascii=False).encode("utf-8")
    check_wa(json.loads(data))
    return commit_dataset(raw, "wa-ag-breaches", {**WA_META, "files": [file_entry("breaches.json", data, WA_URL + "?$limit=50000")]},
                          {"breaches.json": data})


def parse_wa(arr: list[dict]) -> list[dict]:
    out, seen = [], set()
    for x in arr:
        rid, name = str(x.get("id") or "").strip(), (x.get("name") or "").strip()
        if not rid or not name or rid in seen:
            continue
        seen.add(rid)
        ind = " / ".join(v for v in ((x.get("industrytype") or "").strip(), (x.get("businesstype") or "").strip()) if v)
        atk = (x.get("cyberattacktype") or "").strip() or None
        fam = ["data-breach"]
        if WA_FAMILY.get(atk) and WA_FAMILY[atk] not in fam:
            fam.insert(0, WA_FAMILY[atk])
        out.append({"id": f"WA:{rid}"[:40], "state": "WA", "organization": name[:300], "submitted": _day(x.get("datesubmitted")),
                    "aware": _day(x.get("dateaware")), "started": _day(x.get("datestart")), "ended": _day(x.get("dateend")),
                    "cause": (x.get("databreachcause") or "").strip()[:60] or None, "attack_type": atk and atk[:60],
                    "residents": _int(x.get("washingtoniansaffected")), "industry": ind[:80] or None,
                    "days_to_identify": _int(x.get("daystoidentifybreach")), "days_to_notify": _int(x.get("dayselapsedbeforenotification")),
                    "families": fam})
    return out


# ------------------------------------------------------------------ 2) SEC 8-K Item 1.05
SEC_URL = "https://efts.sec.gov/LATEST/search-index"
SEC_QUERIES = ('"Item 1.05"', '"material cybersecurity incident"')
SEC_FORMS = ("8-K", "8-K/A")
SEC_START = "2023-12-18"
SEC_DELAY = 0.25                                      # at most 4 requests per second (SEC allows 10)
SEC_META = dict(
    title="SEC Form 8-K Item 1.05 (Material Cybersecurity Incidents) filings",
    publisher="U.S. Securities and Exchange Commission (EDGAR full-text search)",
    homepage="https://www.sec.gov/search-filings",
    license="Public domain (US federal government work)",
    license_url="https://www.sec.gov/privacy.htm#copyright",
    what_it_is="Form 8-K and 8-K/A filings that declare Item 1.05, the disclosure a listed US company must file within four business days of deciding a cybersecurity incident is material (required since 18 December 2023).",
    caveats=[
        "Only incidents the company judged material, or filed under Item 1.05 voluntarily, appear: most incidents are never disclosed this way.",
        "An 8-K/A amends or updates an earlier filing about the same incident, so filings are not incidents.",
        "Found with EDGAR full-text search (queries: the phrase \"Item 1.05\" and the phrase \"material cybersecurity incident\", forms 8-K and 8-K/A, since 2023-12-18), keeping hits whose Items list contains 1.05; the search index may miss a filing.",
        "The filing text is not stored: only the company, dates, items and the link to the filing on sec.gov.",
    ])


def sec_user_agent() -> str:
    """SEC's fair-access policy asks automated clients to say who they are: the user's SEC_USER_AGENT
    ("Your Lab Name your-email@domain"), else the plain dashboard name. No contact is ever invented."""
    return (os.environ.get("SEC_USER_AGENT") or "").strip() or UA_PLAIN


def _sec_hits(obj) -> list[dict]:
    h = obj.get("hits") if isinstance(obj, dict) else obj
    if isinstance(h, dict):
        h = h.get("hits")
    if not isinstance(h, list):
        raise ValueError("SEC full-text search: unexpected response shape")
    return h


def _slim_sec(hit: dict) -> dict:
    s = hit.get("_source") or {}
    return {"_id": hit.get("_id"), "_source": {k: s.get(k) for k in ("adsh", "display_names", "ciks", "file_date", "form", "items")}}


def sec_search(client: httpx.Client, q: str, form: str, start: str, end: str, delay: float = SEC_DELAY) -> list[dict]:
    hits, frm = [], 0
    while True:
        r = client.get(SEC_URL, params={"q": q, "forms": form, "dateRange": "custom", "startdt": start, "enddt": end, "from": frm})
        if r.status_code in (401, 403, 429):
            raise RuntimeError(f"SEC refused the request (HTTP {r.status_code}): set the SEC_USER_AGENT environment variable to "
                               "'Your Lab Name your-email@domain' as SEC's fair-access policy asks, or pass a downloaded sec_all.json with --from-dir")
        r.raise_for_status()
        j = r.json()
        part = _sec_hits(j)
        hits += part
        frm += len(part)
        if not part or frm >= j["hits"]["total"]["value"] or frm >= 10000:
            return hits
        time.sleep(delay)


def fetch_sec(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None,
              delay: float = SEC_DELAY, today: str | None = None) -> dict:
    p = _staged(from_dir, "sec/filings.json", "sec_all.json")
    queries = list(SEC_QUERIES)
    if p:
        hits = _sec_hits(json.loads(p.read_bytes()))
        queries = ["(staged file; queries unknown)"]
    else:
        c = client or _plain_client(sec_user_agent())
        end = today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        hits = []
        for q in SEC_QUERIES:
            for form in SEC_FORMS:
                hits += sec_search(c, q, form, SEC_START, end, delay)
                time.sleep(delay)
    keep: dict[str, dict] = {}
    for h in hits:
        slim = _slim_sec(h)
        src = slim["_source"]
        if "1.05" in (src.get("items") or []) and src.get("adsh") and ":" in (slim["_id"] or ""):
            keep.setdefault(src["adsh"], slim)
    if not keep:
        raise ValueError("SEC full-text search returned no Item 1.05 filings")
    doc = {"queries": queries, "forms": list(SEC_FORMS), "since": SEC_START,
           "hits": sorted(keep.values(), key=lambda x: (x["_source"]["file_date"] or "", x["_source"]["adsh"]))}
    data = json.dumps(doc, ensure_ascii=False, indent=1).encode("utf-8")
    return commit_dataset(raw, "sec-8k-105", {**SEC_META, "files": [file_entry(
        "filings.json", data, SEC_URL, filter="EDGAR full-text hits whose items list contains 1.05, de-duplicated by accession number; "
        "only the fields used are kept")]}, {"filings.json": data})


_CIK = re.compile(r"\(CIK\s*(\d+)\)")
_TICKER = re.compile(r"\(([A-Z0-9][A-Z0-9.\-, ]*)\)")


def split_display_name(name: str) -> tuple[str, str | None, str | None]:
    """'BRANDYWINE REALTY TRUST  (BDN)  (CIK 0000790816)' -> (company, ticker, cik)."""
    m = _CIK.search(name)
    cik = m.group(1) if m else None
    rest = _CIK.sub("", name)
    t = _TICKER.search(rest)
    ticker = t.group(1).split(",")[0].strip() or None if t else None
    if t:
        rest = rest[:t.start()] + rest[t.end():]
    return re.sub(r"\s+", " ", rest).strip(" ,"), ticker, cik


def parse_sec(doc: dict) -> list[dict]:
    out, seen = [], set()
    for h in doc.get("hits") or []:
        s = h.get("_source") or {}
        adsh, items = s.get("adsh"), s.get("items") or []
        if not adsh or adsh in seen or "1.05" not in items or ":" not in (h.get("_id") or ""):
            continue
        seen.add(adsh)
        names = s.get("display_names") or []
        company, ticker, cik = split_display_name(names[0]) if names else ("", None, None)
        cik = cik or ((s.get("ciks") or [None])[0])
        if not company or not cik or not s.get("file_date"):
            continue
        fname = h["_id"].split(":", 1)[1]
        out.append({"accession": adsh, "company": company[:300], "ticker": ticker and ticker[:20], "cik": cik[:12],
                    "form": (s.get("form") or "8-K")[:12], "filed": s["file_date"][:10], "items": items,
                    "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{adsh.replace('-', '')}/{fname}"})
    return out


# ------------------------------------------------------------------ 3) OFAC SDN list, cyber programmes
OFAC_URL = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/{}.CSV"
CYBER_TAGS = {"CYBER2", "CYBER3", "CYBER4"}
OFAC_COLS = {"SDN": ["ent_num", "sdn_name", "sdn_type", "program", "title", "call_sign", "vess_type", "tonnage", "grt", "vess_flag",
                     "vess_owner", "remarks"],
             "ALT": ["ent_num", "alt_num", "alt_type", "alt_name", "alt_remarks"],
             "ADD": ["ent_num", "add_num", "address", "city_state_zip", "country", "add_remarks"]}
OFAC_META = dict(
    title="US Treasury OFAC Specially Designated Nationals list: cyber-related sanctions (CYBER2, CYBER3, CYBER4)",
    publisher="U.S. Department of the Treasury, Office of Foreign Assets Control (OFAC)",
    homepage="https://ofac.treasury.gov/specially-designated-nationals-and-blocked-persons-list-sdn-human-readable-lists",
    license="Public domain (US federal government work)",
    license_url="https://ofac.treasury.gov/faqs/topic/1646",
    what_it_is="People and organisations the US Treasury designated under its cyber-related sanctions programmes (malicious cyber-enabled activity, election interference), with aliases, nationality, linked entities and the digital-currency addresses OFAC listed.",
    caveats=[
        "A designation is a legal and policy action by the US government, not a conviction or a court finding.",
        "Only current designations are in the list: someone removed from it is not shown.",
        "Only entries carrying a CYBER2, CYBER3 or CYBER4 programme tag are kept (about 370 of some 18,000); an entry designated mainly under another programme is kept only if it also has one of these tags.",
        "The three source files (SDN.CSV, ALT.CSV, ADD.CSV) are not stored whole: sdn_cyber.csv, alt_cyber.csv and add_cyber.csv hold only the rows of the kept entries.",
        "Digital-currency addresses are as OFAC lists them in the remarks; they are not checked against any blockchain.",
    ])


def ofac_rows(data: bytes) -> list[list[str]]:
    """OFAC's CSVs are Windows-1252, unquoted headers absent; '-0-' stands for empty."""
    return [r for r in csv.reader(io.StringIO(data.decode("cp1252", errors="replace"))) if r]


def _z(v) -> str:
    v = (v or "").strip()
    return "" if v == "-0-" else v


def program_tags(p: str | None) -> list[str]:
    return [t.strip(" []") for t in re.split(r"\]\s*\[", _z(p)) if t.strip(" []")]


def filter_ofac(sdn: list[list[str]], alt: list[list[str]], add: list[list[str]]) -> dict[str, list[list[str]]]:
    keep = {r[0].strip() for r in sdn if len(r) >= 12 and CYBER_TAGS & set(program_tags(r[3]))}
    return {"SDN": [r for r in sdn if len(r) >= 12 and r[0].strip() in keep],
            "ALT": [r for r in alt if r and r[0].strip() in keep], "ADD": [r for r in add if r and r[0].strip() in keep]}


def _csv_bytes(header: list[str], rows: list[list[str]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    for r in rows:
        w.writerow([c.strip() for c in r])
    return buf.getvalue().encode("utf-8")


def fetch_ofac(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    full: dict[str, bytes] = {}
    for i, kind in enumerate(("SDN", "ALT", "ADD")):
        p = _staged(from_dir, f"ofac/{kind.lower()}.csv", f"ofac_{kind.lower()}.csv", f"{kind}.CSV")
        if p:
            full[kind] = p.read_bytes()
        else:
            if i:
                time.sleep(MORE_CHECK_DELAY)
            r = (client or _plain_client()).get(OFAC_URL.format(kind))
            r.raise_for_status()
            full[kind] = r.content
    sdn = ofac_rows(full["SDN"])
    if len(sdn) < 5000 or any(len(r) != 12 for r in sdn[:200]):
        raise ValueError("OFAC SDN.CSV: unexpected layout")
    kept = filter_ofac(sdn, ofac_rows(full["ALT"]), ofac_rows(full["ADD"]))
    if len(kept["SDN"]) < 100:
        raise ValueError(f"OFAC SDN.CSV: only {len(kept['SDN'])} cyber-programme entries; the file layout may have changed")
    files, out = [], {}
    for kind in ("SDN", "ALT", "ADD"):
        b = _csv_bytes(OFAC_COLS[kind], kept[kind])
        out[f"{kind.lower()}_cyber.csv"] = b
        files.append(file_entry(f"{kind.lower()}_cyber.csv", b, OFAC_URL.format(kind), sha256_bytes(full[kind]),
                                filter="rows of the entries whose program field has a CYBER2, CYBER3 or CYBER4 tag" if kind == "SDN"
                                else "rows of the entries kept in sdn_cyber.csv"))
    return commit_dataset(raw, "ofac-sdn-cyber", {**OFAC_META, "files": files}, out)


_COUNTRIES: dict[str, str] | None = None
_COUNTRY_EXTRA = {"korea, north": "KP", "korea, south": "KR", "burma": "MM", "russia": "RU", "iran": "IR", "syria": "SY",
                  "venezuela": "VE", "vietnam": "VN", "taiwan": "TW", "laos": "LA", "moldova": "MD", "bolivia": "BO",
                  "tanzania": "TZ", "brunei": "BN", "czech republic": "CZ", "united states": "US", "united kingdom": "GB",
                  "uk": "GB", "usa": "US", "uae": "AE", "hong kong": "HK", "macau": "MO", "cote d'ivoire": "CI",
                  "turkey": "TR", "turkiye": "TR", "ukraine": "UA", "belarus": "BY", "china": "CN", "cuba": "CU"}


def country_iso(name: str | None) -> str | None:
    global _COUNTRIES
    if _COUNTRIES is None:
        data = json.loads((Path(__file__).parent / "data" / "countries.json").read_text(encoding="utf-8"))
        _COUNTRIES = {}
        for c in data:
            for n in [c["name"], *(c.get("alt") or [])]:
                _COUNTRIES.setdefault(n.lower(), c["a2"])
    k = (name or "").strip().lower().rstrip(".")
    return _COUNTRIES.get(k) or _COUNTRY_EXTRA.get(k)


_CRYPTO = re.compile(r"Digital Currency Address\s*-\s*([A-Z0-9]{2,8})\s+([A-Za-z0-9]+)")
_NATIONAL = re.compile(r"^\s*(?:alt\.\s*)?(?:nationality|citizen)\s+(?:of\s+)?(.+?)\.?\s*$", re.I)


def parse_ofac_remarks(remarks: str) -> dict:
    segs = [x.strip() for x in remarks.split(";")]
    linked, countries = [], []
    for seg in segs:
        m = re.match(r"^(?:alt\.\s*)?Linked To:\s*(.+?)\.?\s*$", seg, re.I)
        if m and m.group(1) not in linked:
            linked.append(m.group(1))
        m = _NATIONAL.match(seg)
        iso = country_iso(m.group(1)) if m else None
        if iso and iso not in countries:
            countries.append(iso)
    crypto = []
    for cur, addr in _CRYPTO.findall(remarks):
        item = {"currency": cur, "address": addr}
        if item not in crypto:
            crypto.append(item)
    return {"linked_to": linked, "countries": countries, "crypto_addresses": crypto}


def parse_ofac(sdn_csv: bytes, alt_csv: bytes, add_csv: bytes) -> list[dict]:
    """Rows from the three filtered files fetch_ofac writes (utf-8, with a header row)."""
    rd = lambda b: list(csv.DictReader(io.StringIO(b.decode("utf-8-sig"))))
    aliases: dict[str, list[str]] = defaultdict(list)
    for r in rd(alt_csv):
        n = _z(r.get("alt_name"))
        if n and n not in aliases[r["ent_num"]]:
            aliases[r["ent_num"]].append(n)
    addr_countries: dict[str, list[str]] = defaultdict(list)
    for r in rd(add_csv):
        iso = country_iso(_z(r.get("country")))
        if iso and iso not in addr_countries[r["ent_num"]]:
            addr_countries[r["ent_num"]].append(iso)
    out = []
    for r in rd(sdn_csv):
        tags = program_tags(r["program"])
        if not CYBER_TAGS & set(tags):
            continue
        remarks = _z(r.get("remarks"))
        info = parse_ofac_remarks(remarks)
        name = _z(r["sdn_name"])
        al = list(aliases.get(r["ent_num"], []))
        for m in re.findall(r"a\.k\.a\.\s*'([^']+)'", remarks):
            if m not in al:
                al.append(m)
        al = [a for a in al if a.lower() != name.lower()]
        countries = list(info["countries"])
        countries += [c for c in addr_countries.get(r["ent_num"], []) if c not in countries]
        out.append({"uid": int(r["ent_num"]), "name": name[:300], "kind": _z(r["sdn_type"]).lower() or "entity", "programs": tags,
                    "aliases": al, "linked_to": info["linked_to"], "crypto_addresses": info["crypto_addresses"],
                    "countries": sorted(countries), "remarks": remarks or None})
    return out


# ------------------------------------------------------------------ 4) DeFiLlama hacks
LLAMA_URL = "https://api.llama.fi/hacks"
LLAMA_META = dict(
    title="DeFiLlama hacks: exploits of crypto protocols, bridges and exchanges",
    publisher="DeFiLlama",
    homepage="https://defillama.com/hacks",
    license="DeFiLlama terms of use: personal/non-commercial, no republishing",
    license_url="https://defillama.com/terms",
    what_it_is="Hacks and exploits of crypto protocols, bridges and exchanges since 2011: date, amount, chains, the weakness exploited and a short description.",
    caveats=[
        "Amounts are US dollars at the time of the hack as estimated by DeFiLlama.",
        "Funds returned are partial and often unknown (blank means not recorded, not zero).",
        "DeFi-protocol coverage is better than coverage of centralised exchanges, and losses that were never made public are missing.",
        "DeFiLlama's terms (https://defillama.com/terms, 24 June 2025) allow its official public API to be used programmatically and grant a personal, non-commercial licence; they forbid republishing the data in any form without permission. No open licence is stated, so check with DeFiLlama before showing this dataset publicly or commercially.",
    ])
_RUG = re.compile(r"rug|exit scam|\bscam\b", re.I)


def check_llama(arr) -> int:
    if not isinstance(arr, list) or len(arr) < 200 or not all("name" in h and "date" in h for h in arr[:50]):
        raise ValueError("DeFiLlama hacks: unexpected response shape")
    return len(arr)


def fetch_llama(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    p = _staged(from_dir, "defillama/hacks.json", "defillama_hacks.json")
    if p:
        data = p.read_bytes()
    else:
        r = (client or _plain_client()).get(LLAMA_URL)
        r.raise_for_status()
        data = r.content
    check_llama(json.loads(data))
    return commit_dataset(raw, "defillama-hacks", {**LLAMA_META, "files": [file_entry("hacks.json", data, LLAMA_URL)]},
                          {"hacks.json": data})


def slug(name: str) -> str:
    from .resolve import ascii_lower
    return re.sub(r"[^a-z0-9]+", "-", ascii_lower(name)).strip("-") or "unknown"


def parse_llama(arr: list[dict]) -> list[dict]:
    rows = []
    for h in arr:
        ts, name = h.get("date"), (h.get("name") or "").strip()
        if not isinstance(ts, (int, float)) or not name:
            continue
        rows.append((datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d"), name, h))
    rows.sort(key=lambda t: (t[0], t[1], str(t[2].get("defillamaId") or "")))
    out, used = [], Counter()
    for date, name, h in rows:
        base = f"{date}:{slug(name)}"
        used[base] += 1
        hid = base if used[base] == 1 else f"{base}-{used[base]}"
        cls, tech = (h.get("classification") or "").strip(), (h.get("technique") or "").strip()
        chains = h.get("chain")
        chains = [chains] if isinstance(chains, str) else [c for c in (chains or []) if isinstance(c, str)]
        ref = (h.get("source") or "").strip()
        num = lambda v: float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        out.append({"id": hid[:80], "date": date, "name": name[:200], "classification": cls[:80] or None, "technique": tech[:120] or None,
                    "amount_usd": num(h.get("amount")), "returned_usd": num(h.get("returnedFunds")), "chains": chains,
                    "bridge": bool(h.get("bridgeHack")), "target_type": (h.get("targetType") or "")[:60] or None,
                    "reference": ref[:500] if re.match(r"https?://", ref, re.I) else None,
                    "description": (h.get("description") or "").strip() or None,
                    "families": ["fraud"] if (cls == "Rugpull" or _RUG.search(tech)) else []})
    return out


# ------------------------------------------------------------------ 5) EuRepoC
EUREPOC_FILE = "eurepoc_global_dataset_1_3.csv"
EUREPOC_URL = "https://zenodo.org/records/14965395/files/{}?download=1"
EUREPOC_META = dict(
    title="EuRepoC Global Dataset of Cyber Incidents 1.3: politically relevant cyber incidents",
    publisher="European Repository of Cyber Incidents (EuRepoC): Zettl-Schabath, K., Bund, J., Müller, M., Borrett, C., Hemmelskamp, J., Alibegovic, A., Bajra, E., Jazxhi, A., Kellenter, E., Sachs, A., Shelley, C.",
    homepage="https://zenodo.org/records/14965395",
    license="CC BY-NC 4.0: non-commercial use only (attribution required)",
    license_url="https://creativecommons.org/licenses/by-nc/4.0/",
    citation="Zettl-Schabath, K., Bund, J., Müller, M., Borrett, C., Hemmelskamp, J., Alibegovic, A., Bajra, E., Jazxhi, A., Kellenter, E., Sachs, A., Shelley, C. (2025). Global Dataset of Cyber Incidents, version 1.3.2. EuRepoC. Zenodo. https://doi.org/10.5281/zenodo.14965395",
    what_it_is="Cyber incidents with political relevance (state-linked operations, hacktivism, DDoS, disruptive and data-theft attacks, ransomware against critical targets), coded by researchers from public sources: dates, targets, attributed initiators, incident types.",
    caveats=[
        "NON-COMMERCIAL: the data is CC BY-NC 4.0 (the licence was changed to non-commercial on 2 April 2025). Do not use this dataset in a commercial product or service; cite the authors.",
        "Only politically relevant incidents are coded, so this is not a count of cyber incidents or of crime.",
        "Attribution is as coded from public sources and is often contested or unknown; 'attributed' means someone attributed the incident, not that the attribution is right.",
        "Coverage runs to the release date given in this file's 'coverage' entry: the last months are incomplete.",
        "eurepoc_incidents.csv is an adaptation (one row per incident, a subset of columns, descriptions cut to 500 characters, families derived from incident type and the MITRE impact column) and carries the same licence.",
    ])
EU_COLUMNS = ["incident_id", "name", "start_date", "end_date", "incident_types", "receiver_countries", "receiver_categories",
              "initiator_names", "initiator_countries", "initiator_categories", "attributed", "families", "description"]
_EU_EMPTY = {"", "not available", "unknown", "#n/a", "n/a", "not attributed"}


def _eu_date(v: str | None) -> str | None:
    try:
        return datetime.strptime((v or "").strip(), "%d.%m.%Y").strftime("%Y-%m-%d")
    except ValueError:
        return _day(v)


def _eu_list(v: str | None, strip_paren: bool = False) -> list[str]:
    out = []
    for x in (v or "").split(";"):
        x = re.sub(r"\s*\(.*?\)", "", x).strip() if strip_paren else x.strip()
        if x.lower() in _EU_EMPTY or x in out:
            continue
        out.append(x)
    return out


def eurepoc_families(types: list[str], impact: list[str]) -> list[str]:
    f = []
    if "Ransomware" in types:
        f.append("ransomware")
    if any("Denial of Service" in i for i in impact):
        f.append("dos")
    if any(t.startswith("Data theft") for t in types):
        f.append("data-breach")
    if any(i in ("Data Destruction", "Disk Wipe", "Firmware Corruption") for i in impact):
        f.append("malware")
    return [k for k in FAMILIES if k in f]


def reduce_eurepoc(data: bytes) -> bytes:
    """Global dataset -> eurepoc_incidents.csv: one row per incident_id (repeated rows are merged, lists unioned)."""
    csv.field_size_limit(1 << 24)
    groups: dict[str, list[dict]] = {}
    rd = csv.DictReader(io.StringIO(data.decode("utf-8-sig", errors="replace"), newline=""))
    for need in ("incident_id", "name", "start_date", "incident_type", "initiator_name", "mitre_impact"):
        if need not in (rd.fieldnames or []):
            raise ValueError(f"EuRepoC: column {need!r} missing; the layout changed")
    for r in rd:
        if (r.get("incident_id") or "").strip():
            groups.setdefault(r["incident_id"].strip(), []).append(r)
    buf = io.StringIO()
    w = csv.DictWriter(buf, EU_COLUMNS, lineterminator="\n")
    w.writeheader()

    def union(rows, col, strip_paren=False):
        out = []
        for r in rows:
            out += [x for x in _eu_list(r.get(col), strip_paren) if x not in out]
        return out

    for iid, rows in sorted(groups.items(), key=lambda kv: (len(kv[0]), kv[0])):
        r0 = rows[0]
        types, impact = union(rows, "incident_type"), union(rows, "mitre_impact")
        raw_names = [n.strip() for r in rows for n in (r.get("initiator_name") or "").split(";") if n.strip()]
        starts = sorted(d for d in (_eu_date(r.get("start_date")) for r in rows) if d)
        ends = sorted(d for d in (_eu_date(r.get("end_date")) for r in rows) if d)
        w.writerow({
            "incident_id": iid, "name": re.sub(r"\s+", " ", r0.get("name") or "").strip()[:400],
            "start_date": starts[0] if starts else "", "end_date": ends[-1] if ends else "",
            "incident_types": "|".join(types), "receiver_countries": "|".join(x for x in union(rows, "receiver_country_alpha_2_code") if len(x) == 2),
            "receiver_categories": "|".join(union(rows, "receiver_category", True)),
            "initiator_names": "|".join(union(rows, "initiator_name")),
            "initiator_countries": "|".join(x for x in union(rows, "initiator_alpha_2") if len(x) == 2),
            "initiator_categories": "|".join(union(rows, "initiator_category")),
            "attributed": "1" if any(n.lower() not in ("not attributed", "not available") for n in raw_names) else "0",
            "families": "|".join(eurepoc_families(types, impact)),
            "description": re.sub(r"\s+", " ", r0.get("description") or "").strip()[:500]})
    return buf.getvalue().encode("utf-8")


def fetch_eurepoc(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    p = _staged(from_dir, f"eurepoc/{EUREPOC_FILE}", EUREPOC_FILE)
    if p:
        src = p.read_bytes()
    else:
        r = (client or _plain_client()).get(EUREPOC_URL.format(EUREPOC_FILE), timeout=300)
        r.raise_for_status()
        src = r.content
    reduced = reduce_eurepoc(src)
    rows = list(csv.DictReader(io.StringIO(reduced.decode("utf-8"))))
    if len(rows) < 1000:
        raise ValueError(f"EuRepoC: only {len(rows)} incidents")
    if len(reduced) > 4_000_000:
        raise ValueError("EuRepoC: reduced file over 4 MB")
    dates = sorted(r["start_date"] for r in rows if r["start_date"])
    cov = {"release": "Global Dataset 1.3 (Zenodo version 1.3.2, 2025-03-04)", "first_start_date": dates[0], "last_start_date": dates[-1]}
    return commit_dataset(raw, "eurepoc", {**EUREPOC_META, "coverage": cov, "files": [file_entry(
        "eurepoc_incidents.csv", reduced, EUREPOC_URL.format(EUREPOC_FILE), sha256_bytes(src),
        filter="one row per incident id with 13 of the 80 columns; description cut to 500 characters; families derived (see app/crimedata.py)")]},
        {"eurepoc_incidents.csv": reduced})


# ------------------------------------------------------------------ 6) Canadian Anti-Fraud Centre
CAFC_PAGE = "https://open.canada.ca/data/en/dataset/6a09c998-cddb-4a22-beff-4dca67ab892f"
CAFC_API = "https://open.canada.ca/data/api/action/package_show?id=6a09c998-cddb-4a22-beff-4dca67ab892f"
CAFC_MAX_ROWS = 150_000
CAFC_META = dict(
    title="Canadian Anti-Fraud Centre: fraud and cybercrime reports, monthly counts and losses",
    publisher="Canadian Anti-Fraud Centre (Royal Canadian Mounted Police, Competition Bureau, Ontario Provincial Police) via open.canada.ca",
    homepage=CAFC_PAGE,
    license="Open Government Licence - Canada",
    license_url="https://open.canada.ca/en/open-government-licence-canada",
    what_it_is="Reports of fraud and cybercrime made to the Canadian Anti-Fraud Centre since 2021, counted per month, thematic category, solicitation method, Canadian province (or outside Canada) and whether the person was a victim, with victims and dollar losses.",
    caveats=[
        "Only reported fraud is counted: CAFC estimates that 5 to 10 percent of fraud is reported, so these are reports, not crimes.",
        "The latest months are incomplete: reports arrive late, so the last months look lower than they are.",
        "Categories are assigned by CAFC (and can be reassigned); a person can report an attempt without a loss (complaint type Attempt).",
        "Losses are in Canadian dollars as reported by the victim.",
        "The per-report file (75 MB) is not stored: cafc_monthly.csv holds counts aggregated by month, category, method, province and complaint type, with no report-level rows.",
    ])
CAFC_NEED = ("Date Received", "Country", "Province/State", "Fraud and Cybercrime Thematic Categories", "Solicitation Method",
             "Complaint Type", "Number of Victims", "Dollar Loss")
CAFC_COLUMNS = ["month", "category", "method", "region", "complaint_type", "reports", "victims", "loss_cad"]


def cafc_family(category: str) -> str:
    c = category.strip().lower()
    if c in ("identity fraud", "personal info", "personal information"):
        return "identity-theft"
    if c == "phishing":
        return "phishing"
    if c == "extortion":
        return "extortion"
    return "fraud"


def _cents(v: str | None) -> int:
    t = re.sub(r"[^0-9.\-]", "", v or "")
    try:
        return round(float(t) * 100) if t not in ("", "-", ".") else 0
    except ValueError:
        return 0


def aggregate_cafc(lines, max_rows: int = CAFC_MAX_ROWS) -> tuple[bytes, dict]:
    """Per-report CSV (an iterable of text lines) -> cafc_monthly.csv bytes and a small stats dict. The English half of
    each bilingual header is used."""
    rd = csv.reader(lines)
    hdr = next(rd, [])
    col = {re.split(r"\s+/", h.lstrip("﻿"), maxsplit=1)[0].strip(): i for i, h in enumerate(hdr)}
    miss = [n for n in CAFC_NEED if n not in col]
    if miss:
        raise ValueError(f"CAFC: columns {miss} missing; the file layout changed")
    ix = [col[n] for n in CAFC_NEED]
    agg: dict[tuple, list[int]] = {}
    n_in = 0
    for row in rd:
        if len(row) <= max(ix):
            continue
        date, country, prov, cat, meth, ctype, vic, loss = (row[i].strip() for i in ix)
        if not re.match(r"\d{4}-\d{2}", date):
            continue
        n_in += 1
        ct = ctype.title() if ctype.lower() in ("victim", "attempt") else "Other"
        region = (prov or "Not specified") if country.lower() == "canada" else "Outside Canada"
        key = (date[:7], cat or "Not specified", meth or "Not specified", region, ct)
        a = agg.setdefault(key, [0, 0, 0])
        a[0] += 1
        a[1] += _int(vic) or 0
        a[2] += _cents(loss)
    dropped = False
    if len(agg) > max_rows:                                  # keep the file small: attempts do not need the method
        merged: dict[tuple, list[int]] = {}
        for k, v in agg.items():
            k2 = k if k[4] != "Attempt" else (k[0], k[1], "(not kept for attempts)", k[3], k[4])
            m = merged.setdefault(k2, [0, 0, 0])
            for j in range(3):
                m[j] += v[j]
        agg, dropped = merged, True
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(CAFC_COLUMNS)
    for k in sorted(agg):
        v = agg[k]
        w.writerow([*k, v[0], v[1], f"{v[2] // 100}.{v[2] % 100:02d}"])
    months = sorted({k[0] for k in agg})
    return buf.getvalue().encode("utf-8"), {"reports": n_in, "rows": len(agg), "method_dropped_for_attempts": dropped,
                                           "first_month": months[0] if months else None, "last_month": months[-1] if months else None}


def cafc_refused(url: str) -> RuntimeError:
    return RuntimeError(f"download {url} in your browser and run: python -m app.crimedata fetch --only cafc-fraud --from-dir <folder>")


def cafc_resource_url(client: httpx.Client) -> str:
    r = client.get(CAFC_API)
    r.raise_for_status()
    res = [x for x in r.json()["result"]["resources"] if str(x.get("url", "")).lower().endswith(".csv")
           and "cafc" in str(x.get("url", "")).lower()]
    if not res:
        raise ValueError("CAFC: no CSV resource in the dataset")
    return sorted(res, key=lambda x: (re.findall(r"\d{4}-\d{2}-\d{2}", x["url"])[-1:] or [""], x.get("last_modified") or ""))[-1]["url"]


def fetch_cafc(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    p = _staged_glob(from_dir, "cafc", "*cafc*.csv")
    url = CAFC_PAGE
    if p:
        with p.open(encoding="utf-8-sig", newline="") as f:
            data, stats = aggregate_cafc(f)
        up_sha, name = _sha256_file(p), p.name
    else:
        c = client or _plain_client()
        try:
            url = cafc_resource_url(c)
            r = c.get(url)
        except httpx.HTTPError as e:
            raise cafc_refused(CAFC_PAGE) from e
        if r.status_code != 200:
            raise cafc_refused(url)
        data, stats = aggregate_cafc(io.StringIO(r.content.decode("utf-8-sig"), newline=""))
        up_sha, name = sha256_bytes(r.content), url.rsplit("/", 1)[-1]
    if stats["rows"] < 1000:
        raise ValueError(f"CAFC: only {stats['rows']} aggregate rows")
    note = (f"aggregated from {name} ({stats['reports']:,} reports) by month, category, method, region and complaint type"
            + ("; the solicitation method is not kept for Attempt rows to keep the file small" if stats["method_dropped_for_attempts"] else ""))
    cov = {"first_month": stats["first_month"], "last_month": stats["last_month"], "source_file": name, "reports": stats["reports"]}
    return commit_dataset(raw, "cafc-fraud", {**CAFC_META, "coverage": cov, "files": [file_entry(
        "cafc_monthly.csv", data, url, up_sha, filter=note)]}, {"cafc_monthly.csv": data})


# ================================================================== loaders
def _loaders():
    from . import loaders
    return loaders


def _begin(s: Session, raw: Path, ds_id: str, model, force: bool):
    """(source, dir) to load, or None when the raw directory is missing or (unless force) already loaded."""
    d = raw / ds_id
    if not (d / "SOURCE.json").exists():
        return None
    ld = _loaders()
    src = ld.source(s, ds_id)
    if not force and src.loaded_sha256 == ld.dataset_sha(d) and s.scalar(select(func.count()).select_from(model)):
        return None
    return src, d


def _finish(s: Session, src, d: Path) -> None:
    src.loaded_sha256 = _loaders().dataset_sha(d)
    s.commit()


def load_hhs(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "hhs-ocr-breaches", HealthBreach, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(HealthBreach))
    n = 0
    for name, status in HHS_FILES:
        f = d / name
        if f.exists():
            for r in parse_hhs(f.read_bytes(), status):
                s.add(HealthBreach(source_id=src.id, **r))
                n += 1
    _finish(s, src, d)
    return n


def load_hibp(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "hibp-breaches", CredentialBreach, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(CredentialBreach))
    seen, n = set(), 0
    for x in json.loads((d / "breaches.json").read_text(encoding="utf-8")):
        name = x.get("Name")
        if not name or name in seen:
            continue
        seen.add(name)
        s.add(CredentialBreach(
            name=name[:120], title=(x.get("Title") or name)[:200], domain=(x.get("Domain") or None) and x["Domain"][:200],
            breach_date=_day(x.get("BreachDate")), added_date=_day(x.get("AddedDate")), pwn_count=int(x.get("PwnCount") or 0),
            data_classes=x.get("DataClasses") or [], description=plain_text(x.get("Description")),
            is_verified=bool(x.get("IsVerified")), is_fabricated=bool(x.get("IsFabricated")),
            is_sensitive=bool(x.get("IsSensitive")), is_spam_list=bool(x.get("IsSpamList")),
            is_malware=bool(x.get("IsMalware")), is_stealer_log=bool(x.get("IsStealerLog")),
            is_retired=bool(x.get("IsRetired")), source_id=src.id))
        n += 1
    _finish(s, src, d)
    return n


def load_ic3(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "fbi-ic3", ComplaintStat, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(ComplaintStat))
    n = 0
    for r in csv.DictReader((d / "ic3_crime_types.csv").open(encoding="utf-8", newline="")):
        s.add(ComplaintStat(year=int(r["year"]), crime_type=r["crime_type"], family=r.get("family") or None,
                            complaints=_int(r.get("complaints")), losses_usd=_int(r.get("losses_usd")),
                            reports=[int(x) for x in (r.get("reports") or "").split()], source_id=src.id))
        n += 1
    _finish(s, src, d)
    return n


def load_jpcert(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "jpcert-phishurl", PhishingMonthly, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(PhishingMonthly))
    n = 0
    for r in csv.DictReader((d / "phishing_monthly.csv").open(encoding="utf-8", newline="")):
        s.add(PhishingMonthly(month=r["month"], brand=r["brand"], urls=int(r["urls"]), hosts=int(r["hosts"]),
                              source_id=src.id))
        n += 1
    _finish(s, src, d)
    return n


def load_vcdb(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "vcdb", CodedIncident, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(CodedIncident))
    split = lambda v: [x for x in (v or "").split("|") if x]
    seen, n = set(), 0
    for r in csv.DictReader((d / "vcdb_reduced.csv").open(encoding="utf-8", newline="")):
        if r["incident_id"] in seen:
            continue
        seen.add(r["incident_id"])
        s.add(CodedIncident(id=r["incident_id"][:64], year=_int(r["year"]), month=_int(r["month"]),
                            country=r["country"] or None, industry=r["industry"] or None, actors=split(r["actors"]),
                            actions=split(r["actions"]), varieties=split(r["varieties"]), families=split(r["families"]),
                            records=_int(r["data_total"]), summary=r["summary"] or None, reference=r["reference"] or None,
                            sub_source=r["sub_source"] or None, source_id=src.id))
        n += 1
    _finish(s, src, d)
    return n


def load_wa(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "wa-ag-breaches", StateBreach, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(StateBreach))
    rows = parse_wa(json.loads((d / "breaches.json").read_text(encoding="utf-8")))
    for r in rows:
        s.add(StateBreach(source_id=src.id, **r))
    _finish(s, src, d)
    return len(rows)


def load_sec(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "sec-8k-105", SecDisclosure, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(SecDisclosure))
    rows = parse_sec(json.loads((d / "filings.json").read_text(encoding="utf-8")))
    for r in rows:
        s.add(SecDisclosure(source_id=src.id, **r))
    _finish(s, src, d)
    return len(rows)


OFAC_CHAIN = {"XBT": "btc", "ETH": "eth", "XMR": "xmr"}


def load_ofac(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "ofac-sdn-cyber", Sanction, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(Sanction))
    rows = parse_ofac(*((d / f"{k}_cyber.csv").read_bytes() for k in ("sdn", "alt", "add")))
    for r in rows:
        s.add(Sanction(source_id=src.id, **r))
    s.flush()
    add_ofac_wallets(s, src.id, rows)
    _finish(s, src, d)
    return len(rows)


def add_ofac_wallets(s: Session, src_id: int, rows: list[dict]) -> int:
    """The digital-currency addresses OFAC lists go into the wallets table (bitcoin, ether, monero: what it supports)."""
    from . import live
    from .models import Wallet
    s.execute(delete(Wallet).where(Wallet.source_id == src_id))
    n = 0
    for r in rows:
        for c in r["crypto_addresses"]:
            chain = OFAC_CHAIN.get(c["currency"])
            if chain:
                w = live._add_wallet(s, src_id, chain, c["address"], r["name"][:120], None,
                                     f"address listed by OFAC for {r['name']} ({', '.join(r['programs'])})"[:300])
                n += w is not None
    return n


def load_llama(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "defillama-hacks", CryptoHack, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(CryptoHack))
    rows = parse_llama(json.loads((d / "hacks.json").read_text(encoding="utf-8")))
    for r in rows:
        s.add(CryptoHack(source_id=src.id, **{k: v for k, v in r.items() if k != "families"}))
    _finish(s, src, d)
    return len(rows)


def load_eurepoc(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "eurepoc", PoliticalIncident, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(PoliticalIncident))
    split = lambda v: [x for x in (v or "").split("|") if x]
    n = 0
    for r in csv.DictReader((d / "eurepoc_incidents.csv").open(encoding="utf-8", newline="")):
        s.add(PoliticalIncident(
            id=r["incident_id"][:40], name=r["name"], start_date=r["start_date"] or None, end_date=r["end_date"] or None,
            incident_types=split(r["incident_types"]), receiver_countries=split(r["receiver_countries"]),
            receiver_categories=split(r["receiver_categories"]), initiator_countries=split(r["initiator_countries"]),
            initiator_categories=split(r["initiator_categories"]), attributed=r["attributed"] == "1",
            families=split(r["families"]), description=r["description"] or None, source_id=src.id))
        n += 1
    _finish(s, src, d)
    return n


def load_cafc(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    b = _begin(s, raw, "cafc-fraud", FraudReportStat, force)
    if not b:
        return 0
    src, d = b
    s.execute(delete(FraudReportStat))
    n = 0
    for r in csv.DictReader((d / "cafc_monthly.csv").open(encoding="utf-8", newline="")):
        s.add(FraudReportStat(month=r["month"], category=r["category"][:80], family=cafc_family(r["category"]),
                              method=r["method"][:60], region=r["region"][:60], complaint_type=r["complaint_type"],
                              reports=int(r["reports"]), victims=int(r["victims"]), loss_cad=float(r["loss_cad"]), source_id=src.id))
        n += 1
        if n % 20000 == 0:
            s.flush()
    _finish(s, src, d)
    return n


# ================================================================== batch 3: EPSS, CISA #StopRansomware advisories, California AG notices
CISA_MIN_ADVISORIES = 10                               # the list page names 22 today; fewer means the page changed
CISA_DELAY = 1.0                                       # at most 1 request per second to cisa.gov (23 requests)

# ------------------------------------------------------------------ 1) FIRST EPSS
EPSS_URL = "https://epss.empiricalsecurity.com/epss_scores-current.csv.gz"
EPSS_FILE = "epss_scores.csv.gz"
EPSS_MIN_ROWS = 100_000
EPSS_META = dict(
    title="FIRST EPSS: Exploit Prediction Scoring System scores",
    publisher="FIRST (Forum of Incident Response and Security Teams), Empirical Security",
    homepage="https://www.first.org/epss",
    license="Published freely by FIRST, no registration; attribution requested: \"EPSS by FIRST, https://www.first.org/epss\"",
    license_url="https://www.first.org/epss/faq",
    what_it_is="For every published CVE, the modelled probability (0 to 1) that it will be exploited in the wild in the next 30 days, and its percentile among all scored CVEs. Re-scored daily. Only the CVEs the dashboard shows (CISA KEV and the actor profiles) are loaded.",
    caveats=[
        "EPSS is a prediction of exploitation, not evidence of it: a low score does not mean a vulnerability is safe, and the score changes every day.",
        "Only CVEs already in the dashboard (the CISA KEV catalogue and CVEs named in actor profiles) are loaded; the raw file holds all scored CVEs.",
        "Attribution: EPSS by FIRST, https://www.first.org/epss",
    ])
_EPSS_HEAD = re.compile(r"^#model_version:(v[\w.\-]+),score_date:(\d{4}-\d{2}-\d{2})T[\d:.]+Z?\s*$")
_CVE = re.compile(r"^CVE-\d{4}-\d{4,}$")


def parse_epss(gz: bytes, wanted: set[str] | None = None) -> tuple[list[dict], dict]:
    """(rows, {model_version, score_date, total}) from the gzipped EPSS file. The whole file is validated first: the
    '#model_version:...,score_date:...' line, the header cve,epss,percentile, at least EPSS_MIN_ROWS rows, every CVE id
    well formed and every score and percentile a number in [0, 1]; otherwise ValueError. `wanted` limits the returned
    rows to those CVE ids (upper case)."""
    import gzip
    try:
        text = gzip.decompress(gz).decode("utf-8")
    except (OSError, EOFError, UnicodeDecodeError) as e:
        raise ValueError(f"EPSS: not a valid gzip text file ({e})") from e
    lines = text.splitlines()
    m = _EPSS_HEAD.match(lines[0]) if lines else None
    if not m:
        raise ValueError("EPSS: first line is not '#model_version:...,score_date:...'")
    if len(lines) < 2 or [c.strip() for c in lines[1].split(",")] != ["cve", "epss", "percentile"]:
        raise ValueError("EPSS: header is not cve,epss,percentile")
    version, day = m.group(1), m.group(2)
    out, n = [], 0
    for ln in lines[2:]:
        if not ln.strip():
            continue
        parts = ln.split(",")
        cve = parts[0].strip().upper()
        if len(parts) != 3 or not _CVE.match(cve):
            raise ValueError(f"EPSS: malformed row {ln[:60]!r}")
        try:
            e, p = float(parts[1]), float(parts[2])
        except ValueError:
            raise ValueError(f"EPSS: non-numeric score in {ln[:60]!r}") from None
        if not (0 <= e <= 1 and 0 <= p <= 1):
            raise ValueError(f"EPSS: score outside [0, 1] in {ln[:60]!r}")
        n += 1
        if wanted is None or cve in wanted:
            out.append({"cve": cve, "epss": e, "percentile": p, "score_date": day, "model_version": version})
    if n < EPSS_MIN_ROWS:
        raise ValueError(f"EPSS: only {n} rows (expected at least {EPSS_MIN_ROWS})")
    return out, {"model_version": version, "score_date": day, "total": n}


def fetch_epss(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    p = _staged(from_dir, "epss/epss_scores.csv.gz", "epss_scores-current.csv.gz")
    url = EPSS_URL
    if p:
        data = p.read_bytes()
    else:
        r = (client or _plain_client()).get(EPSS_URL)
        r.raise_for_status()
        data, url = r.content, str(r.url)
    _, info = parse_epss(data, wanted=set())             # validates the whole file; a bad file never replaces the old one
    meta = {**EPSS_META, "model_version": info["model_version"], "score_date": info["score_date"], "rows_in_file": info["total"],
            "files": [file_entry(EPSS_FILE, data, url)]}
    return commit_dataset(raw, "first-epss", meta, {EPSS_FILE: data})


def epss_wanted(s: Session) -> set[str]:
    """CVE ids the dashboard shows: the KEV catalogue plus CVEs named in actor profiles."""
    from .models import ActorFact, Vulnerability
    ids = {c.upper() for c in s.scalars(select(Vulnerability.cve))}
    ids |= {v.upper() for v in s.scalars(select(ActorFact.value).where(ActorFact.fact == "cve"))}
    return {i for i in ids if _CVE.match(i)}


def load_epss(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    d = raw / "first-epss"
    if not (d / "SOURCE.json").exists():
        return 0
    Base.metadata.create_all(s.connection(), tables=[Epss.__table__])
    ld = _loaders()
    wanted = epss_wanted(s)
    version = hashlib.sha256((ld.dataset_sha(d) + "|" + ",".join(sorted(wanted))).encode()).hexdigest()
    src = ld.source(s, "first-epss")
    if not force and src.loaded_sha256 == version and s.scalar(select(func.count()).select_from(Epss)):
        return 0
    rows, _ = parse_epss((d / EPSS_FILE).read_bytes(), wanted)      # validated before anything is deleted
    s.execute(delete(Epss))
    for r in rows:
        s.add(Epss(source_id=src.id, **r))
    src.loaded_sha256 = version
    s.commit()
    return len(rows)


# ------------------------------------------------------------------ 2) CISA #StopRansomware advisories
CISA_HOST = "https://www.cisa.gov"
CISA_LIST_URL = CISA_HOST + "/stopransomware/official-alerts-statements-cisa"
CISA_ADV_URL = CISA_HOST + "/news-events/cybersecurity-advisories/{}"
CISA_META = dict(
    title="CISA #StopRansomware joint cybersecurity advisories",
    publisher="US Cybersecurity and Infrastructure Security Agency (with FBI and partners)",
    homepage=CISA_LIST_URL,
    license="Public domain (US government work)",
    license_url="https://www.cisa.gov/news-events/cybersecurity-advisories",
    what_it_is="Every advisory CISA lists on its #StopRansomware page: its alert code, title, release date, last revision and the link to its STIX file. The raw files are CISA's list page and each advisory page.",
    caveats=[
        "The list page also holds advisories that are not about ransomware (for example one about an Iranian state actor): they are kept and only linked to an actor when the title names one exactly.",
        "Older advisory pages show only 'Last Revised'; their release date is the 'Initial version' line of the page's own version history.",
        "An advisory is linked to a dashboard actor only when the actor's name or alias equals a name in the title; most advisories name no single group and stay unlinked.",
    ])
CODE_RE = re.compile(r"^AA\d{2}-\d{3}[A-Z]?$")
_ADV_LINK = re.compile(r'href="/news-events/cybersecurity-advisories/(aa\d{2}-\d{3}[a-z]?)"', re.I)
_ADV_FIELD = re.compile(r'c-field__label">\s*(Release Date|Last Revised)\s*</div>\s*<div\s+class="c-field__content">\s*<time datetime="(\d{4}-\d{2}-\d{2})', re.I)
_ADV_ALERT = re.compile(r'c-field__label">\s*Alert Code\s*</div>\s*<div\s+class="c-field__content">\s*([^<\s]+)\s*<', re.I)
_ADV_STIX = re.compile(r'href="(/sites/default/files/[^"]*?\.stix\.(?:json|xml))"', re.I)
_ADV_INITIAL = re.compile(r"(?:([A-Z][a-z]+ \d{1,2}, \d{4})\s*:\s*Initial (?:version|release)|Initial (?:version|release)\s*:\s*([A-Z][a-z]+ \d{1,2}, \d{4}))", re.I)
_ADV_LONG_DATE = re.compile(r"[A-Z][a-z]+ \d{1,2}, \d{4}")


def _us_long(v: str) -> str | None:
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(v.strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


def cisa_advisory_codes(list_html: str) -> list[str]:
    """Advisory codes linked from the #StopRansomware list page, upper case, in page order, no repeats."""
    out: list[str] = []
    for c in _ADV_LINK.findall(list_html):
        if c.upper() not in out:
            out.append(c.upper())
    return out


def parse_advisory_page(html_text: str, code: str) -> dict:
    """{code, title, released, updated, url, stix_url} from one advisory page; ValueError when the code, title or a
    release date cannot be read. The release date is the page's 'Release Date' field, else (older pages, which show
    only 'Last Revised') the 'Initial version' entry of its version history or revisions list. Nothing is inferred from the alert code."""
    if not CODE_RE.match(code):
        raise ValueError(f"CISA: bad advisory code {code!r}")
    alert = _ADV_ALERT.search(html_text)
    if not alert or alert.group(1).upper() != code:
        raise ValueError(f"CISA {code}: the page's alert code is {alert.group(1) if alert else None!r}")
    t = re.search(r"<title>(.*?)</title>", html_text, re.S)
    title = re.sub(r"\s*\|\s*CISA\s*$", "", html.unescape(re.sub(r"\s+", " ", t.group(1)).strip())) if t else ""
    if not title:
        raise ValueError(f"CISA {code}: no title")
    fields = {k.lower(): v for k, v in _ADV_FIELD.findall(html_text)}
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", html_text)))
    released = fields.get("release date")
    if not released:
        m = _ADV_INITIAL.search(text)
        released = _us_long(m.group(1) or m.group(2)) if m else None
    if not released:
        raise ValueError(f"CISA {code}: no parsable release date")
    updated = fields.get("last revised")
    if not updated:
        low = text.lower()
        i = max(low.rfind("version history"), low.rfind("revisions "))
        days = [d for d in (_us_long(x) for x in _ADV_LONG_DATE.findall(text[i:i + 3000])) if d] if i >= 0 else []
        updated = max(days) if days and max(days) > released else None
    stix = _ADV_STIX.findall(html_text)
    stix = next((x for x in stix if x.lower().endswith(".json")), stix[0] if stix else None)
    return {"code": code, "title": title[:300], "released": released, "updated": updated,
            "url": CISA_ADV_URL.format(code.lower()), "stix_url": CISA_HOST + stix if stix else None}


_GENERIC_TAIL = ("ransomware", "group", "gang", "team", "actors", "actor", "extortion", "data", "operation")


def cisa_name_candidates(title: str) -> list[str]:
    """Group names a #StopRansomware title spells out: '#StopRansomware: Ghost (Cring) Ransomware' -> Ghost, Cring.
    Only the prefix and generic trailing words (ransomware, data extortion group, ...) are removed; nothing is guessed."""
    t = re.sub(r"^\s*#?StopRansomware\s*:?\s*", "", title, flags=re.I)
    parts = re.findall(r"\(([^)]*)\)", t) + [re.sub(r"\([^)]*\)", " ", t)]
    out = []
    for p in parts:
        for piece in re.split(r"\s*(?:,|/|\band\b|\baka\b)\s*", p, flags=re.I):
            words = piece.split()
            while len(words) > 1 and words[-1].lower() in _GENERIC_TAIL:
                words.pop()
            name = " ".join(words).strip(" -:")
            if name and name not in out:
                out.append(name)
    return out


def parse_cisa(files: dict[str, bytes]) -> list[dict]:
    """Advisory rows (see parse_advisory_page) from the raw files {list.html, aaYY-NNNx.html, ...}, in release order;
    ValueError if the list page names fewer than CISA_MIN_ADVISORIES advisories, a listed page is missing, or any page does not parse."""
    if "list.html" not in files:
        raise ValueError("CISA: list.html missing")
    codes = cisa_advisory_codes(files["list.html"].decode("utf-8", "replace"))
    if len(codes) < CISA_MIN_ADVISORIES:
        raise ValueError(f"CISA: the list page links only {len(codes)} advisories")
    rows = []
    for c in codes:
        name = f"{c.lower()}.html"
        if name not in files:
            raise ValueError(f"CISA: {name} missing")
        rows.append(parse_advisory_page(files[name].decode("utf-8", "replace"), c))
    return sorted(rows, key=lambda r: (r["released"], r["code"]))


def fetch_cisa(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None,
               delay: float = CISA_DELAY) -> dict:
    files: dict[str, bytes] = {}
    staged = from_dir / "cisa" if from_dir and (from_dir / "cisa").is_dir() else from_dir
    if staged and (staged / "list.html").is_file():
        for p in sorted(staged.glob("*.html")):
            files[p.name] = p.read_bytes()
    else:
        c = client or _plain_client()
        r = c.get(CISA_LIST_URL)
        if r.status_code == 403:
            raise RuntimeError("CISA blocks automated downloads; the shipped advisories are kept (to refresh by hand, save the list "
                               "page and each advisory page into a folder and run: python -m app.crimedata fetch "
                               "--only cisa-stopransomware --from-dir FOLDER)")
        r.raise_for_status()
        files["list.html"] = r.content
        codes = cisa_advisory_codes(r.content.decode("utf-8", "replace"))
        if len(codes) < CISA_MIN_ADVISORIES:
            raise ValueError(f"CISA: the list page links only {len(codes)} advisories")
        for code in codes:
            time.sleep(delay)
            pr = c.get(CISA_ADV_URL.format(code.lower()))
            pr.raise_for_status()
            files[f"{code.lower()}.html"] = pr.content
    rows = parse_cisa(files)                             # validates every advisory; a bad fetch never replaces the old files
    entries = [file_entry(n, b, CISA_LIST_URL if n == "list.html" else CISA_ADV_URL.format(Path(n).stem)) for n, b in files.items()]
    return commit_dataset(raw, "cisa-stopransomware", {**CISA_META, "advisories": len(rows), "files": entries}, files)


def load_cisa(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    d = raw / "cisa-stopransomware"
    if not (d / "SOURCE.json").exists():
        return 0
    Base.metadata.create_all(s.connection(), tables=[Advisory.__table__])
    ld = _loaders()
    src = ld.source(s, "cisa-stopransomware")
    if not force and src.loaded_sha256 == ld.dataset_sha(d) and s.scalar(select(func.count()).select_from(Advisory)):
        return 0
    rows = parse_cisa({p.name: p.read_bytes() for p in d.glob("*.html")})   # validated before anything is deleted
    s.execute(delete(Advisory))
    for r in rows:
        s.add(Advisory(source_id=src.id, actor_ids=[], **r))
    s.flush()
    link_advisories(s)
    _finish(s, src, d)
    return len(rows)


def link_advisories(s: Session) -> dict[str, list[str]]:
    """Set Advisory.actor_ids: the dashboard actors whose name or alias equals a name in the advisory title (exact keys
    only, via match_actor). Reruns on every load because the actors table is rebuilt by the pipeline."""
    if "crime_advisories" not in inspect(s.connection()).get_table_names():
        return {}
    idx = actor_key_index(s)
    out: dict[str, list[str]] = {}
    for a in s.scalars(select(Advisory)):
        ids = []
        for n in cisa_name_candidates(a.title):
            aid = match_actor(s, n, index=idx)
            if aid and aid not in ids:
                ids.append(aid)
        a.actor_ids = ids
        if ids:
            out[a.code] = ids
    s.commit()
    return out


# ------------------------------------------------------------------ 3) California Attorney General data breach notices
CA_URL = "https://oag.ca.gov/privacy/databreach/list-export"
CA_FILE = "breaches.csv"
CA_MIN_ROWS = 4000
CA_HEADER = ["Organization Name", "Date(s) of Breach (if known)", "Reported Date"]     # compared with runs of spaces collapsed
CA_META = dict(
    title="California Attorney General: data breach notices",
    publisher="California Department of Justice, Office of the Attorney General",
    homepage="https://oag.ca.gov/privacy/databreach/list",
    license="Public domain: the CA DOJ conditions of use consider the content to be in the public domain",
    license_url="https://oag.ca.gov/conditions",
    what_it_is="Every organisation that notified the California Attorney General of a data breach affecting more than 500 California residents: its name, the breach date(s) it reported and the date the notice was reported.",
    caveats=[
        "The list gives no attack type, no count of people affected and no notice text: it shows that a notice was filed, not what happened.",
        "Notices are required only when more than 500 California residents are affected; the breach date field is blank when the organisation did not report one.",
        "'Date(s) of Breach' can list several dates; the earliest and latest are kept as started and ended, the field as published is kept too.",
    ])


def _ca_rows(data: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))


def check_ca(data: bytes) -> int:
    """Rows in a California breach list CSV; ValueError unless the header is the three expected columns (runs of spaces
    aside), there are at least CA_MIN_ROWS rows of three cells and every Reported Date is MM/DD/YYYY."""
    rows = _ca_rows(data)
    if not rows or [re.sub(r"\s+", " ", c).strip() for c in rows[0]] != CA_HEADER:
        raise ValueError(f"California AG: unexpected header {rows[0] if rows else None}")
    body = [r for r in rows[1:] if r]
    if len(body) < CA_MIN_ROWS:
        raise ValueError(f"California AG: only {len(body)} rows (expected at least {CA_MIN_ROWS})")
    for r in body:
        if len(r) != 3 or not _iso_us(r[2]):
            raise ValueError(f"California AG: bad row {r[:3]!r}")
    return len(body)


def fetch_ca(raw: Path = RAW_DIR, from_dir: Path | None = None, client: httpx.Client | None = None) -> dict:
    p = _staged(from_dir, "ca/breaches.csv", "ca_breaches.csv")
    if p:
        data = p.read_bytes()
    else:
        r = (client or _plain_client()).get(CA_URL)
        r.raise_for_status()
        data = r.content
    n = check_ca(data)
    return commit_dataset(raw, "ca-ag-breaches", {**CA_META, "rows_in_file": n, "files": [file_entry(CA_FILE, data, CA_URL)]},
                          {CA_FILE: data})


def parse_ca(data: bytes) -> list[dict]:
    """Rows for crime_ca_breaches from the raw CSV (validated by check_ca). Ids are 'CA:' + a hash of the row; identical
    rows (the list repeats some) get a -2, -3 suffix so every named row of the file is kept; rows with a blank
    organisation name are skipped."""
    check_ca(data)
    out, seen = [], Counter()
    for r in _ca_rows(data)[1:]:
        if not r:
            continue
        org, dates, rep = r[0].strip(), r[1].strip(), r[2].strip()
        if not org:                                      # a few rows have no organisation name: nothing to show, nothing invented
            continue
        h = hashlib.sha1(f"{org}|{dates}|{rep}".encode("utf-8")).hexdigest()[:12]
        seen[h] += 1
        days = sorted(d for d in (_iso_us(x) for x in dates.split(",")) if d)
        out.append({"id": f"CA:{h}" + (f"-{seen[h]}" if seen[h] > 1 else ""), "organization": org[:300],
                    "submitted": _iso_us(rep), "breach_dates": dates[:400] or None, "started": days[0] if days else None,
                    "ended": days[-1] if len(days) > 1 else None, "families": ["data-breach"]})
    return out


def load_ca(s: Session, raw: Path = RAW_DIR, force: bool = True) -> int:
    if not (raw / "ca-ag-breaches" / "SOURCE.json").exists():
        return 0
    Base.metadata.create_all(s.connection(), tables=[CaBreach.__table__])
    b = _begin(s, raw, "ca-ag-breaches", CaBreach, force)
    if not b:
        return 0
    src, d = b
    rows = parse_ca((d / CA_FILE).read_bytes())          # validated before anything is deleted
    s.execute(delete(CaBreach))
    for r in rows:
        s.add(CaBreach(source_id=src.id, **r))
    _finish(s, src, d)
    return len(rows)


# ================================================================== linking
# 1) names -> dashboard actors (exact alias-key matches only)
MIN_KEY = 4


def actor_key_index(s: Session) -> dict[str, str | None]:
    """name key (resolve.name_keys of an actor's name or alias) -> actor id; None where two actors share the key."""
    from .resolve import name_keys
    idx: dict[str, str | None] = {}
    for a in s.scalars(select(Actor)):
        for nm in [a.name, *(a.aliases or [])]:
            for k in name_keys(nm or ""):
                if len(k) >= MIN_KEY:
                    idx[k] = a.id if idx.get(k, a.id) == a.id else None
    return idx


def match_actor(s: Session, *names: str | None, index: dict | None = None) -> str | None:
    """The dashboard actor all the given names point at, or None. Exact key matches only (the keys resolve.py uses to
    say two names are the same actor, at least 4 characters long): no prefix or fuzzy matching. If the names point at
    two actors, or a key is shared by two actors, the answer is None."""
    from .resolve import name_keys
    idx = actor_key_index(s) if index is None else index
    hits = {idx[k] for n in names if n for k in name_keys(n) if idx.get(k)}
    return next(iter(hits)) if len(hits) == 1 else None


def _eu_name_parts(name: str) -> list[str]:
    """An EuRepoC initiator is 'Name/alias/alias fka old (unit) < parent': the group itself is what precedes '<'."""
    head = name.split("<")[0]
    return [p.strip() for p in re.split(r"/| fka |\(|\)", head) if p.strip()]


def _word_index(s: Session, kinds=("threat-group",), min_len: int = 5) -> tuple[dict[tuple, set], int]:
    from .resolve import ascii_lower
    idx: dict[tuple, set] = defaultdict(set)
    longest = 1
    for a in s.scalars(select(Actor).where(Actor.kind.in_(kinds))):
        for nm in [a.name, *(a.aliases or [])]:
            nm = (nm or "").strip()
            words = tuple(re.findall(r"[a-z0-9]+", ascii_lower(nm)))
            if len(nm) >= min_len and words:
                idx[words].add(a.id)
                longest = max(longest, len(words))
    return idx, longest


def actors_named_in(text: str, widx: dict, longest: int) -> set[str]:
    from .resolve import ascii_lower
    words = re.findall(r"[a-z0-9]+", ascii_lower(text))
    hits = set()
    for n in range(1, longest + 1):
        for i in range(len(words) - n + 1):
            ids = widx.get(tuple(words[i:i + n]))
            if ids and len(ids) == 1:
                hits |= ids
    return hits


LAST_LINKS: dict = {}
# Exact alias keys can still join two different things that share a name. Checked by hand and refused:
# HYDRA MARKET (a Russian darknet market, OFAC CYBER2) is not the BianLian ransomware group, which carries "Hydra" as an alias.
NOT_LINKED = {("HYDRA MARKET", "actor:bianlian")}


def link_actors(s: Session, raw: Path = RAW_DIR) -> dict:
    """Fill actor_id on sanctions (name, aliases, 'Linked To'), political incidents (initiator names, read from the
    reduced EuRepoC file) and crypto hacks (an actor named as a whole word in the description), and on the wallets
    OFAC lists. Reruns on every load because the actors table is rebuilt by the pipeline."""
    idx = actor_key_index(s)
    out = {"sanctions": {}, "political": {}, "hacks": {}}
    for r in s.scalars(select(Sanction)):
        r.actor_id = match_actor(s, r.name, *(r.aliases or []), *(r.linked_to or []), index=idx)
        if (r.name.upper(), r.actor_id) in NOT_LINKED:
            r.actor_id = None
        if r.actor_id:
            out["sanctions"][r.name] = r.actor_id
    names: dict[str, list[str]] = {}
    f = raw / "eurepoc" / "eurepoc_incidents.csv"
    if f.exists():
        for r in csv.DictReader(f.open(encoding="utf-8", newline="")):
            names[r["incident_id"]] = [p for n in (r["initiator_names"] or "").split("|") for p in _eu_name_parts(n)]
    for r in s.scalars(select(PoliticalIncident)):
        r.actor_id = match_actor(s, *names.get(r.id, []), index=idx) if r.id in names else r.actor_id
        if r.actor_id:
            out["political"].setdefault(r.actor_id, 0)
            out["political"][r.actor_id] += 1
    widx, longest = _word_index(s)
    for r in s.scalars(select(CryptoHack)):
        ids = actors_named_in(r.description or "", widx, longest)
        r.actor_id = next(iter(ids)) if len(ids) == 1 else None
        if r.actor_id:
            out["hacks"][r.name] = r.actor_id
    from .models import Wallet
    osrc = s.scalar(select(Source.id).where(Source.name == "ofac-sdn-cyber"))
    if osrc:
        by_name = {r.name[:120]: r.actor_id for r in s.scalars(select(Sanction)) if r.actor_id}
        for w in s.scalars(select(Wallet).where(Wallet.source_id == osrc)):
            w.actor_id = by_name.get(w.family_raw)
    s.commit()
    LAST_LINKS["actors"] = out
    return out


# 2) official breach records <-> leak-site claims naming the same organisation
ORG_WINDOW_DAYS = 365
ORG_MIN_KEY = 6
ORG_STOP_KEYS = {"medicalcenter", "healthsystem", "healthcenter", "healthcare", "healthservices", "dentalgroup", "dentalcare",
                 "dentalassociates", "familydental", "familymedicine", "medicalgroup", "medicalassociates", "communityhospital",
                 "communityhealth", "schooldistrict", "publicschools", "cityof", "countyof", "townof", "villageof", "stateof",
                 "countygovernment", "cityhall", "universityof", "collegeof", "regionalmedicalcenter", "urgentcare", "physicians",
                 "pediatrics", "orthopedics", "cardiology", "pharmacy", "homehealth", "behavioralhealth", "mentalhealth"}
ORG_GENERIC_WORDS = {"the", "of", "and", "a", "an", "for", "in", "at", "medical", "center", "centre", "health", "healthcare", "dental",
                     "hospital", "hospitals", "county", "city", "town", "village", "state", "school", "schools", "district", "public",
                     "community", "family", "group", "services", "service", "clinic", "clinics", "care", "associates", "association",
                     "university", "college", "regional", "physicians", "physician", "pharmacy", "system", "systems", "network",
                     "partners", "management", "solutions", "holdings", "company", "foundation", "institute", "department",
                     "american", "national", "united", "first", "general", "new", "north", "south", "east", "west", "central"}
ORG_DATASETS = {"hhs-ocr-breaches": "US only", "wa-ag-breaches": "US only", "ca-ag-breaches": "US only", "sec-8k-105": "any"}


def org_key_of(name: str | None) -> str | None:
    """The key resolve_victims gives a victim title: normalize_title, then org_compact; None for generic or short names."""
    from .normalize import normalize_title
    from .resolve import ascii_lower, org_compact
    if not name or not name.strip():
        return None
    norm, kind = normalize_title(name)
    key = org_compact(norm, kind)
    if not key or len(key) < ORG_MIN_KEY or key in ORG_STOP_KEYS:
        return None
    if kind != "domain" and all(w in ORG_GENERIC_WORDS for w in re.findall(r"[a-z0-9]+", ascii_lower(norm))):
        return None
    return key


def _victim_claim_date(published: str | None, discovered) -> str | None:
    if published and re.match(r"\d{4}-\d{2}-\d{2}$", published):
        return published
    return discovered.strftime("%Y-%m-%d") if discovered else None


def rebuild_org_matches(s: Session, window_days: int = ORG_WINDOW_DAYS) -> dict:
    """Rebuild crime_org_matches: HHS, Washington and SEC records whose organisation key equals a leak-site victim's
    org_key and whose dates are within `window_days`. Leads, not confirmations. Also sets SecDisclosure.actor_id from
    the closest match. Returns {dataset: rows}."""
    from .models import Victim
    victims: dict[str, list] = defaultdict(list)
    tabs = set(inspect(s.connection()).get_table_names())
    for vid, title, key, pub, disc, country, aid in s.execute(
            select(Victim.id, Victim.title, Victim.org_key, Victim.published, Victim.discovered, Victim.country, Victim.actor_id)
            .where(Victim.org_key.is_not(None))):
        victims[key].append((vid, title, _victim_claim_date(pub, disc), country, aid))
    s.execute(delete(OrgMatch))
    sources = (("hhs-ocr-breaches", select(HealthBreach.id, HealthBreach.entity, HealthBreach.submitted)),
               ("wa-ag-breaches", select(StateBreach.id, StateBreach.organization, StateBreach.submitted)),
               ("ca-ag-breaches", select(CaBreach.id, CaBreach.organization, CaBreach.submitted)),
               ("sec-8k-105", select(SecDisclosure.accession, SecDisclosure.company, SecDisclosure.filed)))
    counts, closest = {}, {}
    for ds, q in sources:
        n = 0
        if ds == "ca-ag-breaches" and (CaBreach.__tablename__ not in tabs or not s.scalar(select(func.count()).select_from(CaBreach))):
            continue                                       # a database that predates (or has not loaded) the California notices
        for ref, name, rdate in s.execute(q):
            key = org_key_of(name)
            if not key or not rdate or f"org:{key}" not in victims:
                continue
            r_day = datetime.strptime(rdate, "%Y-%m-%d").date()
            for vid, title, cdate, country, aid in victims[f"org:{key}"]:
                if not cdate or (ds != "sec-8k-105" and country not in (None, "US")):
                    continue
                days = (datetime.strptime(cdate, "%Y-%m-%d").date() - r_day).days
                if abs(days) > window_days:
                    continue
                s.add(OrgMatch(dataset=ds, record_ref=str(ref), record_name=name[:300], record_date=rdate, victim_id=vid,
                               victim_title=title[:512], claim_date=cdate, actor_id=aid, org_key=f"org:{key}", days_apart=days))
                n += 1
                if ds == "sec-8k-105" and aid and (ref not in closest or abs(days) < closest[ref][0]):
                    closest[ref] = (abs(days), aid)
        counts[ds] = n
    for r in s.scalars(select(SecDisclosure)):
        r.actor_id = closest[r.accession][1] if r.accession in closest else None
    s.commit()
    LAST_LINKS["org_matches"] = counts
    return counts


# 3) FBI IC3: crime-type names that overlap in a year (a type that contains another one is not summed with it)
SUPERSEDED: dict[str, tuple[str, ...]] = {
    "Phishing": ("Phishing/Spoofing",),
    "Spoofing": ("Phishing/Spoofing",),
    "Phishing/Vishing/Smishing/Pharming": ("Phishing/Spoofing", "Phishing"),
    "Corporate Data Breach": ("Data Breach",),
    "Credit Card Fraud": ("Credit Card/Check Fraud",),
    "Harassment/Threats of Violence": ("Harassment/Stalking",),
    # 2019-2020: this type is Harassment/Threats of Violence plus the (unassigned) Terrorism type, printed side by side
    "Terrorism/Threats of Violence": ("Harassment/Threats of Violence",),
}


def complaint_family_series(s: Session) -> dict:
    """IC3 complaints and losses per family and year with overlapping crime types counted once: a type listed in
    SUPERSEDED is dropped in a year when a type that contains it is also printed that year. Each value has
    `types`, the crime types actually summed. None when no included type has a figure."""
    rows = list(s.scalars(select(ComplaintStat)))
    present: dict[int, set[str]] = defaultdict(set)
    for r in rows:
        present[r.year].add(r.crime_type)
    fam: dict[str, dict[int, dict]] = {}
    for r in sorted(rows, key=lambda r: (r.year, r.crime_type)):
        if not r.family or any(x in present[r.year] for x in SUPERSEDED.get(r.crime_type, ())):
            continue
        cell = fam.setdefault(r.family, {}).setdefault(r.year, {"complaints": None, "losses_usd": None, "types": []})
        for k, v in (("complaints", r.complaints), ("losses_usd", r.losses_usd)):
            if v is not None:
                cell[k] = (cell[k] or 0) + v
        cell["types"].append(r.crime_type)
    return {"years": sorted(present), "families": fam}


# id -> (fetch, load, model, date column or None)
DATASETS = {
    "hhs-ocr-breaches": (fetch_hhs, load_hhs, HealthBreach, HealthBreach.submitted),
    "hibp-breaches": (fetch_hibp, load_hibp, CredentialBreach, CredentialBreach.breach_date),
    "fbi-ic3": (fetch_ic3, load_ic3, ComplaintStat, ComplaintStat.year),
    "jpcert-phishurl": (fetch_jpcert, load_jpcert, PhishingMonthly, PhishingMonthly.month),
    "vcdb": (fetch_vcdb, load_vcdb, CodedIncident, CodedIncident.year),
    "wa-ag-breaches": (fetch_wa, load_wa, StateBreach, StateBreach.submitted),
    "sec-8k-105": (fetch_sec, load_sec, SecDisclosure, SecDisclosure.filed),
    "ofac-sdn-cyber": (fetch_ofac, load_ofac, Sanction, None),
    "defillama-hacks": (fetch_llama, load_llama, CryptoHack, CryptoHack.date),
    "eurepoc": (fetch_eurepoc, load_eurepoc, PoliticalIncident, PoliticalIncident.start_date),
    "cafc-fraud": (fetch_cafc, load_cafc, FraudReportStat, FraudReportStat.month),
    "first-epss": (fetch_epss, load_epss, Epss, Epss.score_date),
    "cisa-stopransomware": (fetch_cisa, load_cisa, Advisory, Advisory.released),
    "ca-ag-breaches": (fetch_ca, load_ca, CaBreach, CaBreach.submitted),
}


def load_all(s: Session, raw: Path = RAW_DIR, only: set[str] | None = None, force: bool = False) -> dict:
    """{dataset id: rows loaded}. A dataset that is unchanged since its last load (same file hashes, rows present) is
    left alone unless `force`; a missing raw directory loads 0; one failing dataset never stops the others."""
    out = {}
    for ds_id, (_, load, _, _) in DATASETS.items():
        if only and ds_id not in only:
            continue
        try:
            out[ds_id] = load(s, raw, force)
        except Exception as e:
            s.rollback()
            log.error("%s: load failed: %s", ds_id, e)
            out[ds_id] = f"failed: {e.__class__.__name__}: {redact(str(e))[:160]}"
    if not only or only & set(DATASETS):          # links are derived from the tables: rebuilt on every load, cheap
        for name, fn in (("actor links", lambda: link_actors(s, raw)), ("advisory links", lambda: link_advisories(s)),
                         ("org matches", lambda: rebuild_org_matches(s))):
            try:
                fn()
            except Exception as e:
                s.rollback()
                log.error("%s failed: %s", name, e)
    return out


# The datasets added after the first published release database: a database that predates them has no table or no rows.
LATE_DATASETS = ("first-epss", "cisa-stopransomware", "ca-ag-breaches")


def missing_datasets(s: Session, raw: Path = RAW_DIR) -> list[str]:
    """Ids of LATE_DATASETS whose table is missing or empty while their raw files (SOURCE.json) exist: the ones a first
    start should load. Empty once they are filled, so it never reloads on every start."""
    tabs = set(inspect(s.connection()).get_table_names())
    out = []
    for ds_id in LATE_DATASETS:
        model = DATASETS[ds_id][2]
        if not (raw / ds_id / "SOURCE.json").exists():
            continue
        if model.__tablename__ not in tabs or not s.scalar(select(func.count()).select_from(model)):
            out.append(ds_id)
    return out


def bootstrap(s: Session, raw: Path = RAW_DIR) -> dict:
    """Load the missing LATE_DATASETS from data/raw (offline, the same validated loaders; a corrupt or missing file just
    skips its dataset), then relink advisories to actors and rebuild the organisation matches. One log line per dataset."""
    todo = missing_datasets(s, raw)
    out = {}
    for ds_id in todo:
        try:
            out[ds_id] = DATASETS[ds_id][1](s, raw, True)
            log.info("%s: loaded %s rows from data/raw", ds_id, out[ds_id])
        except Exception as e:
            s.rollback()
            out[ds_id] = f"skipped: {e.__class__.__name__}: {redact(str(e))[:160]}"
            log.warning("%s: not loaded: %s", ds_id, e)
    try:
        if isinstance(out.get("cisa-stopransomware"), int):
            link_advisories(s)
        if isinstance(out.get("ca-ag-breaches"), int):
            rebuild_org_matches(s)
    except Exception as e:
        s.rollback()
        log.warning("linking after the first load failed: %s", e)
    return out


# Datasets whose terms don't allow redistribution: never fetched unless asked for by name (`fetch --only ID`), and
# their raw files are kept out of git (.gitignore) and out of the published database. DeFiLlama's terms grant a
# personal, non-commercial licence and forbid republishing the data, so each user fetches it for themselves.
OPT_IN = {"defillama-hacks"}

MAX_AGE_DAYS = {"fbi-ic3": 30, "vcdb": 7, "cafc-fraud": 7, "eurepoc": 30,
                "wa-ag-breaches": 1, "sec-8k-105": 1, "ofac-sdn-cyber": 1, "defillama-hacks": 1,
                "first-epss": 1, "cisa-stopransomware": 7, "ca-ag-breaches": 1}   # rarely changing or big: not re-downloaded on every refresh


def _age_days(raw: Path, ds_id: str) -> float | None:
    try:
        t = json.loads((raw / ds_id / "SOURCE.json").read_text(encoding="utf-8"))["retrieved_at"]
        return (datetime.now(timezone.utc) - datetime.fromisoformat(t)).total_seconds() / 86400
    except (OSError, KeyError, ValueError):
        return None


def fetch_all(raw: Path = RAW_DIR, only: set[str] | None = None, from_dir: Path | None = None,
              respect_age: bool = False) -> dict:
    """{dataset id: files written | 'failed: ...'}. One unreachable source never stops the others. With `respect_age`
    (the scheduled refresh) the rarely changing datasets are only re-fetched after MAX_AGE_DAYS."""
    out = {}
    for ds_id, (fetch, _, _, _) in DATASETS.items():
        if (only and ds_id not in only) or (ds_id in OPT_IN and not (only and ds_id in only and not respect_age)):
            continue
        age = _age_days(raw, ds_id) if respect_age and not from_dir else None
        if age is not None and age < MAX_AGE_DAYS.get(ds_id, 0):
            out[ds_id] = f"kept ({age:.0f} days old)"
            continue
        try:
            out[ds_id] = len(fetch(raw, from_dir)["files"])
        except Exception as e:
            log.warning("%s: fetch failed: %s", ds_id, e)
            out[ds_id] = f"failed: {e.__class__.__name__}: {redact(str(e))[:160]}"
    return out


def update(s: Session, raw: Path = RAW_DIR, skip: set[str] = frozenset()) -> dict:
    """pipeline.update's 'crimedata' stage: fetch every dataset (each independent), then load whatever changed."""
    fetched = fetch_all(raw, {d for d in DATASETS if d not in skip}, respect_age=True)
    return {"fetched": fetched, "loaded": load_all(s, raw, {d for d in DATASETS if d not in skip})}


def status(s: Session, raw: Path = RAW_DIR) -> list[dict]:
    rows = []
    for ds_id, (_, _, model, datecol) in DATASETS.items():
        n = s.scalar(select(func.count()).select_from(model))
        lo, hi = s.execute(select(func.min(datecol), func.max(datecol))).one() if n and datecol is not None else (None, None)
        meta = {}
        f = raw / ds_id / "SOURCE.json"
        if f.exists():
            meta = json.loads(f.read_text(encoding="utf-8"))
        rows.append({"id": ds_id, "table": model.__tablename__, "rows": n, "from": lo, "to": hi,
                     "retrieved_at": meta.get("retrieved_at")})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Crime statistics datasets: fetch, load, status.")
    ap.add_argument("cmd", choices=["fetch", "load", "status", "link", "bootstrap"])
    ap.add_argument("--only", action="append", choices=list(DATASETS), help="dataset id (repeatable)")
    ap.add_argument("--from-dir", type=Path, help="fetch: use files already downloaded into this directory")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    only = set(a.only) if a.only else None
    if a.cmd == "fetch":
        res = fetch_all(RAW_DIR, only, a.from_dir)
        for k, v in res.items():
            print(f"{k:18} {v}")
        return 1 if any(isinstance(v, str) and v.startswith("failed") for v in res.values()) else 0
    from sqlalchemy import create_engine
    from .config import settings
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        if a.cmd == "load":
            for k, v in load_all(s, RAW_DIR, only, force=True).items():
                print(f"{k:18} {v} rows" if isinstance(v, int) else f"{k:18} {v}")
            print("org matches:", LAST_LINKS.get("org_matches"))
        elif a.cmd == "bootstrap":
            for k, v in bootstrap(s, RAW_DIR).items():
                print(f"{k:20} {v}")
        elif a.cmd == "link":
            print(link_actors(s, RAW_DIR))
            print(link_advisories(s))
            print(rebuild_org_matches(s))
        else:
            print(f"{'dataset':18} {'table':26} {'rows':>7}  {'from':10}  {'to':10}  retrieved_at")
            for r in status(s):
                print(f"{r['id']:18} {r['table']:26} {r['rows']:7}  {str(r['from'] or '-'):10}  {str(r['to'] or '-'):10}  {r['retrieved_at'] or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
