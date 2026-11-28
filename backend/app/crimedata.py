"""Crime statistics beyond leak-site claims: five datasets, fetched, kept with provenance, and loaded into tables.

  python -m app.crimedata fetch [--only ID ...] [--from-dir DIR]   # download into data/raw/<id>/ (+ SOURCE.json)
  python -m app.crimedata load [--only ID ...]                     # (re)load the tables from data/raw
  python -m app.crimedata status                                   # rows per table, date range, retrieved_at

  hhs-ocr-breaches  HHS Office for Civil Rights: breaches of health information affecting 500+ people  -> crime_health_breaches
  hibp-breaches     Have I Been Pwned: breaches loaded into the service                                -> crime_credential_breaches
  fbi-ic3           FBI Internet Crime Complaint Center annual reports: complaints and losses by type  -> crime_complaint_stats
  jpcert-phishurl   JPCERT/CC phishing URL list, counted per month and spoofed brand (no URLs kept)    -> crime_phishing_monthly
  vcdb              VERIS Community Database: publicly reported incidents coded in VERIS               -> crime_incidents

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
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .models import CodedIncident, ComplaintStat, CredentialBreach, HealthBreach, PhishingMonthly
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


# id -> (fetch, load, model, date column or None)
DATASETS = {
    "hhs-ocr-breaches": (fetch_hhs, load_hhs, HealthBreach, HealthBreach.submitted),
    "hibp-breaches": (fetch_hibp, load_hibp, CredentialBreach, CredentialBreach.breach_date),
    "fbi-ic3": (fetch_ic3, load_ic3, ComplaintStat, ComplaintStat.year),
    "jpcert-phishurl": (fetch_jpcert, load_jpcert, PhishingMonthly, PhishingMonthly.month),
    "vcdb": (fetch_vcdb, load_vcdb, CodedIncident, CodedIncident.year),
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
            out[ds_id] = f"failed: {e.__class__.__name__}: {str(e)[:160]}"
    return out


MAX_AGE_DAYS = {"fbi-ic3": 30, "vcdb": 7}      # published rarely and big: not re-downloaded on every refresh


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
        if only and ds_id not in only:
            continue
        age = _age_days(raw, ds_id) if respect_age and not from_dir else None
        if age is not None and age < MAX_AGE_DAYS.get(ds_id, 0):
            out[ds_id] = f"kept ({age:.0f} days old)"
            continue
        try:
            out[ds_id] = len(fetch(raw, from_dir)["files"])
        except Exception as e:
            log.warning("%s: fetch failed: %s", ds_id, e)
            out[ds_id] = f"failed: {e.__class__.__name__}: {str(e)[:160]}"
    return out


def update(s: Session, raw: Path = RAW_DIR, skip: set[str] = frozenset()) -> dict:
    """pipeline.update's 'crimedata' stage: fetch every dataset (each independent), then load whatever changed."""
    fetched = fetch_all(raw, {d for d in DATASETS if d not in skip}, respect_age=True)
    return {"fetched": fetched, "loaded": load_all(s, raw, {d for d in DATASETS if d not in skip})}


def status(s: Session, raw: Path = RAW_DIR) -> list[dict]:
    rows = []
    for ds_id, (_, _, model, datecol) in DATASETS.items():
        n = s.scalar(select(func.count()).select_from(model))
        lo, hi = s.execute(select(func.min(datecol), func.max(datecol))).one() if n else (None, None)
        meta = {}
        f = raw / ds_id / "SOURCE.json"
        if f.exists():
            meta = json.loads(f.read_text(encoding="utf-8"))
        rows.append({"id": ds_id, "table": model.__tablename__, "rows": n, "from": lo, "to": hi,
                     "retrieved_at": meta.get("retrieved_at")})
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Crime statistics datasets: fetch, load, status.")
    ap.add_argument("cmd", choices=["fetch", "load", "status"])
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
    from .models import Base
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        if a.cmd == "load":
            for k, v in load_all(s, RAW_DIR, only, force=True).items():
                print(f"{k:18} {v} rows" if isinstance(v, int) else f"{k:18} {v}")
        else:
            print(f"{'dataset':18} {'table':26} {'rows':>7}  {'from':10}  {'to':10}  retrieved_at")
            for r in status(s):
                print(f"{r['id']:18} {r['table']:26} {r['rows']:7}  {str(r['from'] or '-'):10}  {str(r['to'] or '-'):10}  {r['retrieved_at'] or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
