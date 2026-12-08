"""Layer 1 loaders: read each open dataset in data/raw/ into the relational tables.

Leak-site posts go through ingest.py (validation, same-day dedup, sightings). Everything else is a
snapshot: a load replaces that source's rows in one transaction, so a re-run is idempotent and a
half-finished load never shows. Every row keeps its source_id, and SOURCE.json keeps the upstream URL,
license and SHA-256 of each file.
"""
from __future__ import annotations

import csv
from collections import Counter
import hashlib
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import cryptoaddr
from .ingest import ingest
from .models import (ActorFact, ActorRecord, Document, Extraction, Group, Indicator, Report, Sighting, Source, Victim,
                     Vulnerability, Wallet)
from .opendata import RAW_DIR
from .sources import RansomWatchArchive, SourceInfo, ThreatClusterVictims

# source name -> (title, layer, homepage, license)
SOURCE_META = {
    "ransomwatch": ("RansomWatch archive", "leak-site", "https://github.com/joshhighet/ransomwatch", "Unlicense"),
    "threatcluster": ("ThreatCluster leak-site victims", "leak-site", "https://threatcluster.io/datasets", "CC BY 4.0"),
    "ransomlook": ("RansomLook", "leak-site", "https://www.ransomlook.io", "CC BY 4.0"),
    "ransomwarelive": ("Ransomware.live", "leak-site", "https://www.ransomware.live", "CC BY 4.0 (see ransomware.live terms)"),
    "threatcluster-incidents": ("ThreatCluster incident clusters (news digests)", "text", "https://threatcluster.io/datasets", "CC BY 4.0"),
    "talos-iocs": ("Cisco Talos IOCs", "ioc", "https://github.com/Cisco-Talos/IOCs", "CC0 1.0"),
    "unit42-iocs": ("Palo Alto Unit 42 IOCs", "ioc", "https://github.com/pan-unit42/iocs", "MIT"),
    "eset-iocs": ("ESET malware IOCs", "ioc", "https://github.com/eset/malware-ioc", "BSD-2-Clause"),
    "threatfox": ("abuse.ch ThreatFox", "ioc", "https://threatfox.abuse.ch", "CC0 (abuse.ch terms)"),
    "misp-galaxy": ("MISP galaxy: ransomware", "knowledge", "https://github.com/MISP/misp-galaxy", "CC0 1.0 / BSD-2"),
    "mitre-attack": ("MITRE ATT&CK Enterprise", "knowledge", "https://attack.mitre.org", "ATT&CK Terms of Use"),
    "ransomware-tool-matrix": ("Ransomware Tool Matrix", "knowledge", "https://github.com/BushidoUK/Ransomware-Tool-Matrix", "CC BY 4.0"),
    "ransomware-vuln-matrix": ("Ransomware Vulnerability Matrix", "knowledge", "https://github.com/BushidoUK/Ransomware-Vulnerability-Matrix", "CC BY 4.0"),
    "cisa-kev": ("CISA Known Exploited Vulnerabilities", "knowledge", "https://www.cisa.gov/known-exploited-vulnerabilities-catalog", "CC0 1.0"),
    "ransomwhere": ("Ransomwhere payments", "ledger", "https://ransomwhe.re", "MIT (code); crowd-sourced data"),
    "hhs-ocr-breaches": ("HHS OCR health-data breach portal", "statistics", "https://ocrportal.hhs.gov/ocr/breach/breach_report_hip.jsf", "Public domain (US government work)"),
    "hibp-breaches": ("Have I Been Pwned breaches", "statistics", "https://haveibeenpwned.com", "CC BY 4.0 (Have I Been Pwned)"),
    "fbi-ic3": ("FBI IC3 annual reports", "statistics", "https://www.ic3.gov/AnnualReport/Reports", "Public domain (US government work)"),
    "jpcert-phishurl": ("JPCERT/CC phishing URL list (counts)", "statistics", "https://github.com/JPCERTCC/phishurl-list", "No licence stated: counts only"),
    "vcdb": ("VERIS Community Database", "statistics", "https://github.com/vz-risk/VCDB", "CC BY-SA 4.0"),
    "wa-ag-breaches": ("Washington AG data breach notices", "statistics", "https://data.wa.gov/d/sb4j-ca4h", "Washington State open data (data.wa.gov terms of use)"),
    "sec-8k-105": ("SEC 8-K Item 1.05 cybersecurity disclosures", "statistics", "https://www.sec.gov/search-filings", "Public domain (US government work)"),
    "ofac-sdn-cyber": ("OFAC SDN list: cyber-related sanctions", "statistics", "https://ofac.treasury.gov/specially-designated-nationals-and-blocked-persons-list-sdn-human-readable-lists", "Public domain (US government work)"),
    "defillama-hacks": ("DeFiLlama hacks", "statistics", "https://defillama.com/hacks", "DeFiLlama terms: non-commercial, no republishing"),
    "eurepoc": ("EuRepoC Global Dataset of Cyber Incidents 1.3", "statistics", "https://zenodo.org/records/14965395", "CC BY-NC 4.0 (non-commercial)"),
    "cafc-fraud": ("Canadian Anti-Fraud Centre reports", "statistics", "https://open.canada.ca/data/en/dataset/6a09c998-cddb-4a22-beff-4dca67ab892f", "Open Government Licence - Canada"),
    "first-epss": ("FIRST EPSS exploit prediction scores", "statistics", "https://www.first.org/epss", "Free, attribution requested: EPSS by FIRST, https://www.first.org/epss"),
    "cisa-stopransomware": ("CISA #StopRansomware advisories", "statistics", "https://www.cisa.gov/stopransomware/official-alerts-statements-cisa", "Public domain (US government work)"),
    "ca-ag-breaches": ("California AG data breach notices", "statistics", "https://oag.ca.gov/privacy/databreach/list", "Public domain (CA DOJ conditions of use)"),
    "ransomlook-crypto": ("RansomLook wallets", "ledger", "https://www.ransomlook.io", "CC BY 4.0"),
    "ledger-btc": ("Bitcoin ledger (Esplora / mempool.space)", "ledger", "https://mempool.space", "public blockchain"),
}


def source(s: Session, name: str, kind: str = "archive") -> Source:
    src = s.scalar(select(Source).where(Source.name == name))
    title, layer, home, lic = SOURCE_META.get(name, (name, None, None, None))
    if not src:
        src = Source(name=name, kind=kind)
        s.add(src)
    src.title, src.layer, src.base_url, src.license = title, layer, src.base_url or home, lic
    s.flush()
    return src


def dataset_sha(ds_dir: Path) -> str:
    """Version of a dataset = hash of its SOURCE.json file list (content hashes)."""
    meta = json.loads((ds_dir / "SOURCE.json").read_text(encoding="utf-8"))
    return hashlib.sha256(json.dumps(sorted((f["path"], f["sha256"]) for f in meta["files"])).encode()).hexdigest()


def _date(v) -> str | None:
    if not v:
        return None
    s = str(v).strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return m.group(1)
    for fmt in ("%d %B %Y", "%d %b %Y", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return None


# ================================================================== leak-site feeds
def load_leak_feeds(s: Session, raw: Path = RAW_DIR) -> dict:
    out = {}
    rw = raw / "ransomwatch"
    if (rw / "posts.json").exists():
        run = ingest(s, RansomWatchArchive(rw / "posts.json", rw / "groups.json"))
        out["ransomwatch"] = (run.status, run.inserted, run.duplicates, run.rejected)
        source(s, "ransomwatch")
    tc = raw / "threatcluster-victims" / "ransomware-leak-site-victims.jsonl"
    if tc.exists():
        run = ingest(s, ThreatClusterVictims(tc))
        out["threatcluster"] = (run.status, run.inserted, run.duplicates, run.rejected)
        source(s, "threatcluster")
    s.commit()
    return out


def load_leak_actor_records(s: Session) -> int:
    """One actor record per (leak-site source, group slug), so resolution can match them."""
    leak = [x for x in s.scalars(select(Source).where(Source.layer == "leak-site"))]
    n = 0
    for src in leak:
        s.execute(delete(ActorRecord).where(ActorRecord.source_id == src.id))
        slugs = s.execute(select(Group.slug, Group.display_name).join(Victim, Victim.group_id == Group.id)
                          .join(Sighting, Sighting.victim_id == Victim.id).where(Sighting.source_id == src.id)
                          .distinct()).all()
        for slug, disp in slugs:
            s.add(ActorRecord(source_id=src.id, source_key=slug, record_kind="leak-site", name=disp or slug,
                              aliases=[], url=src.base_url))
            n += 1
    s.commit()
    return n


# ================================================================== unstructured text
INCIDENT_FILES = ("threat-incident-clusters.cybercrime.jsonl", "threat-incident-clusters.ransomware.jsonl")   # new, then old


def incidents_file(raw: Path = RAW_DIR) -> Path | None:
    return next((raw / "threatcluster-incidents" / n for n in INCIDENT_FILES
                 if (raw / "threatcluster-incidents" / n).exists()), None)


def load_incidents(s: Session, raw: Path = RAW_DIR) -> int:
    """ThreatCluster's incident clusters: each is one story already deduplicated across outlets, with a summary,
    the outlets that reported it and the entities they named."""
    from .taxonomy import classify
    f = incidents_file(raw)
    if not f:
        return 0
    src = source(s, "threatcluster-incidents")
    old = select(Document.id).where(Document.source_id == src.id)
    s.execute(delete(Extraction).where(Extraction.document_id.in_(old)))      # no orphans pointing at reloaded ids
    s.execute(delete(Document).where(Document.source_id == src.id))
    n = 0
    keys: Counter = Counter()
    for line in f.open(encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        ents = r.get("entities") or {}
        keys[r["cluster_id"]] += 1                       # upstream ids are 8 hex digits and do collide (rarely)
        key = r["cluster_id"] if keys[r["cluster_id"]] == 1 else f"{r['cluster_id']}-{keys[r['cluster_id']]}"
        cl = classify(r.get("title") or "", r.get("summary") or "", len(ents.get("ransomware_group") or []))
        s.add(Document(source_id=src.id, source_key=key, kind="incident-report",
                       title=(r.get("title") or "")[:500], body=r.get("summary"), published=_date(r.get("first_reported")),
                       url=r.get("url") or f"https://threatcluster.io/cluster/{r['cluster_id']}",   # the dataset's own link
                       meta={"entities": ents, "keywords": r.get("keywords") or [],
                             "article_count": r.get("article_count"), "last_reported": _date(r.get("last_reported")),
                             "threat_score": r.get("threat_score"), "severity_score": r.get("severity_score"),
                             "urgency": r.get("urgency_level"), "outlets": r.get("sources") or [],
                             "outlet": "ThreatCluster", "categories": cl.as_list(), "primary": cl.primary}))
        n += 1
    src.loaded_sha256 = dataset_sha(raw / "threatcluster-incidents")
    s.commit()
    return n


# ================================================================== malware-analysis IoCs
PATTERN = re.compile(r"([a-z0-9-]+):([a-zA-Z0-9_.'\-]+)\s*=\s*'((?:[^'\\]|\\.)*)'")
PATH_TYPE = {
    ("file", "hashes.'sha-256'"): "sha256", ("file", "hashes.sha256"): "sha256",
    ("file", "hashes.'sha-1'"): "sha1", ("file", "hashes.sha1"): "sha1",
    ("file", "hashes.md5"): "md5", ("file", "hashes.'md5'"): "md5",
    ("domain-name", "value"): "domain", ("ipv4-addr", "value"): "ipv4", ("ipv6-addr", "value"): "ipv6",
    ("url", "value"): "url", ("email-addr", "value"): "email", ("file", "name"): "filename",
}


def refang(v: str) -> str:
    return (v.replace("[.]", ".").replace("(.)", ".").replace("[:]", ":").replace("hxxp", "http")
            .replace("[@]", "@").strip().strip("`+"))


def norm_indicator(t: str, v: str) -> str:
    v = refang(v)
    return v.lower() if t in ("sha256", "sha1", "md5", "domain", "email") else v


def parse_pattern(pattern: str) -> list[tuple[str, str]]:
    out = []
    for obj, prop, val in PATTERN.findall(pattern or ""):
        t = PATH_TYPE.get((obj.lower(), prop.lower()))
        if t:
            out.append((t, norm_indicator(t, val.replace("\\'", "'"))))
    return out


def _add_report(s: Session, src: Source, stix_id: str, name: str, published: str | None, url: str | None,
                body: str | None, meta: dict) -> Report:
    doc = Document(source_id=src.id, source_key=stix_id, kind="ioc-report", title=name[:500], body=body,
                   published=published, url=url, meta=meta)
    s.add(doc); s.flush()
    rep = Report(source_id=src.id, stix_id=stix_id, name=name[:400], published=published, url=url, document_id=doc.id)
    s.add(rep); s.flush()
    return rep


def load_stix_ioc_bundles(s: Session, name: str, raw: Path = RAW_DIR) -> dict:
    """Talos and Unit 42 publish STIX 2.0 bundles (one per report). Keep their ids; layer 2 converts
    them to 2.1."""
    d = raw / name
    if not d.exists():
        return {}
    src = source(s, name)
    _clear_reports(s, src)
    meta = json.loads((d / "SOURCE.json").read_text(encoding="utf-8"))
    n_rep = n_ind = 0
    for f in meta["files"]:
        bundle = json.loads((d / f["path"]).read_text(encoding="utf-8"))
        objs = bundle.get("objects") or []
        reps = [o for o in objs if o.get("type") == "report"]
        rep_obj = reps[0] if reps else None
        title = (rep_obj or {}).get("name") or Path(f["path"]).stem.replace("-", " ")
        published = _date((rep_obj or {}).get("published") or (rep_obj or {}).get("created"))
        refs = [r.get("url") for r in (rep_obj or {}).get("external_references", []) if r.get("url")]
        url = refs[0] if refs else f["upstream_url"]
        rep_id = (rep_obj or {}).get("id") or f"report--{hashlib.md5(f['path'].encode()).hexdigest()}"
        labels = [l.strip() for l in (rep_obj or {}).get("labels", []) if not l.startswith("misp:")]
        rep = _add_report(s, src, rep_id, title, published, url, (rep_obj or {}).get("description"),
                          {"file": f["path"], "labels": labels, "upstream_url": f["upstream_url"]})
        n_rep += 1
        seen = set()
        for o in objs:
            if o.get("type") != "indicator":
                continue
            for t, v in parse_pattern(o.get("pattern", "")):
                if (t, v) in seen:
                    continue
                seen.add((t, v))
                ctx = (o.get("description") or "").strip() or ", ".join(
                    l.strip() for l in o.get("labels", []) if not l.startswith("misp:"))[:300] or None
                s.add(Indicator(report_id=rep.id, stix_id=o["id"], type=t, value=v[:600], context=(ctx or None),
                                first_seen=_date(o.get("valid_from") or o.get("created"))))
                n_ind += 1
    src.loaded_sha256 = dataset_sha(d)
    s.commit()
    return {"reports": n_rep, "indicators": n_ind}


def _clear_reports(s: Session, src: Source) -> None:
    rep_ids = list(s.scalars(select(Report.id).where(Report.source_id == src.id)))
    if rep_ids:
        s.execute(delete(Indicator).where(Indicator.report_id.in_(rep_ids)))
    s.execute(delete(Report).where(Report.source_id == src.id))
    s.execute(delete(Document).where(Document.source_id == src.id))


def _adoc_tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """Parse AsciiDoc |=== tables -> [(header, rows)]."""
    tables, cur, in_t = [], [], False
    for line in text.splitlines():
        if line.strip() == "|===":
            if in_t:
                cells = [c.strip() for c in cur]
                if cells:
                    hdr = [h.strip() for h in cells[0].split("|")[1:]]
                    rows = [[c.strip() for c in row.split("|")[1:]] for row in cells[1:] if row.startswith("|")]
                    tables.append((hdr, rows))
                cur = []
            in_t = not in_t
            continue
        if in_t and line.startswith("|"):
            cur.append(line)
    return tables


def load_eset(s: Session, raw: Path = RAW_DIR) -> dict:
    d = raw / "eset-iocs"
    if not d.exists():
        return {}
    src = source(s, "eset-iocs")
    _clear_reports(s, src)
    meta = json.loads((d / "SOURCE.json").read_text(encoding="utf-8"))
    folders = sorted({f["path"].split("/")[0] for f in meta["files"]})
    n_rep = n_ind = 0
    for fo in folders:
        readme = (d / fo / "README.adoc")
        text = readme.read_text(encoding="utf-8") if readme.exists() else ""
        m = re.search(r"^=+\s*(.+)$", text, re.M)
        title = re.sub(r"\s*[–-]\s*Indicators of Compromise\s*$", "", m.group(1).strip()) if m else fo
        url = (re.search(r"https?://www\.welivesecurity\.com\S+", text) or [None])[0]
        rows_out: list[tuple[str, str, str | None, str | None]] = []
        dates = []
        for hdr, rows in _adoc_tables(text):
            low = [h.lower() for h in hdr]
            for r in rows:
                cell = dict(zip(low, r))
                desc = cell.get("description") or cell.get("details")
                if cell.get("first seen"):
                    dates.append(_date(cell["first seen"]))
                for col, t in (("sha-1", "sha1"), ("sha-256", "sha256"), ("sha256", "sha256"), ("md5", "md5"),
                               ("ip", "ipv4"), ("domain", "domain"), ("url", "url")):
                    v = refang(cell.get(col, "") or "")
                    if v and v.upper() != "N/A":
                        rows_out.append((t, norm_indicator(t, v), (desc or "")[:300] or None, _date(cell.get("first seen"))))
        sha_file = d / fo / "samples.sha256"
        if sha_file.exists():
            for line in sha_file.read_text(encoding="utf-8").splitlines():
                h = line.strip().split()[0] if line.strip() else ""
                if re.fullmatch(r"[0-9a-fA-F]{64}", h):
                    rows_out.append(("sha256", h.lower(), None, None))
        published = max([x for x in dates if x], default=None)
        rep_id = "report--" + str(__import__("uuid").uuid5(__import__("uuid").NAMESPACE_URL, f"eset-iocs/{fo}"))
        rep = _add_report(s, src, rep_id, title, published, url or f"https://github.com/eset/malware-ioc/tree/master/{fo}",
                          None, {"folder": fo, "published_basis": "latest first-seen date in the report" if published else None})
        n_rep += 1
        seen = set()
        for t, v, ctx, fs in rows_out:
            if (t, v) in seen:
                continue
            seen.add((t, v))
            s.add(Indicator(report_id=rep.id, stix_id="", type=t, value=v, context=ctx, first_seen=fs or published))
            n_ind += 1
    src.loaded_sha256 = dataset_sha(d)
    s.commit()
    return {"reports": n_rep, "indicators": n_ind}


# ================================================================== actor knowledge
def _attack_id(o: dict) -> str | None:
    for r in o.get("external_references", []):
        if r.get("source_name") == "mitre-attack":
            return r.get("external_id")
    return None


def _attack_url(o: dict) -> str | None:
    for r in o.get("external_references", []):
        if r.get("source_name") == "mitre-attack":
            return r.get("url")
    return None


def load_attack(s: Session, raw: Path = RAW_DIR) -> dict:
    f = raw / "mitre-attack" / "enterprise-attack.ransomware-subset.json"
    if not f.exists():
        return {}
    src = source(s, "mitre-attack")
    _clear_records(s, src)
    objs = json.loads(f.read_text(encoding="utf-8"))["objects"]
    by_id = {o["id"]: o for o in objs}
    rec_by_stix = {}
    for o in objs:
        if o["type"] in ("intrusion-set", "malware"):
            kind = "attack-group" if o["type"] == "intrusion-set" else "attack-malware"
            aliases = o.get("aliases") or o.get("x_mitre_aliases") or []
            r = ActorRecord(source_id=src.id, source_key=_attack_id(o) or o["id"], record_kind=kind, name=o["name"],
                            aliases=[a for a in aliases if a != o["name"]], description=(o.get("description") or "")[:4000],
                            url=_attack_url(o), stix_id=o["id"])
            s.add(r)
            rec_by_stix[o["id"]] = r
    s.flush()
    n_fact = 0
    for o in objs:
        if o["type"] != "relationship" or o["relationship_type"] != "uses" or o["source_ref"] not in rec_by_stix:
            continue
        tgt = by_id.get(o["target_ref"])
        if not tgt:
            continue
        rec = rec_by_stix[o["source_ref"]]
        if tgt["type"] == "attack-pattern":
            tactics = sorted({k["phase_name"] for k in tgt.get("kill_chain_phases", [])})
            s.add(ActorFact(record_id=rec.id, fact="technique", value=_attack_id(tgt) or tgt["id"], label=tgt["name"],
                            category=",".join(tactics), ref_url=_attack_url(tgt)))
        elif tgt["type"] == "tool":
            s.add(ActorFact(record_id=rec.id, fact="tool", value=tgt["name"], label=tgt["name"], category="ATT&CK software",
                            ref_url=_attack_url(tgt)))
        elif tgt["type"] == "malware" and tgt["id"] in rec_by_stix:
            s.add(ActorFact(record_id=rec.id, fact="malware", value=_attack_id(tgt) or tgt["id"], label=tgt["name"],
                            ref_url=_attack_url(tgt)))
        else:
            continue
        n_fact += 1
    src.loaded_sha256 = dataset_sha(raw / "mitre-attack")
    s.commit()
    return {"records": len(rec_by_stix), "facts": n_fact}


def _clear_records(s: Session, src: Source) -> None:
    ids = list(s.scalars(select(ActorRecord.id).where(ActorRecord.source_id == src.id)))
    if ids:
        s.execute(delete(ActorFact).where(ActorFact.record_id.in_(ids)))
    s.execute(delete(ActorRecord).where(ActorRecord.source_id == src.id))


def load_misp(s: Session, raw: Path = RAW_DIR) -> dict:
    f = raw / "misp-galaxy" / "ransomware.json"
    if not f.exists():
        return {}
    src = source(s, "misp-galaxy")
    _clear_records(s, src)
    s.execute(delete(Wallet).where(Wallet.source_id == src.id))
    data = json.loads(f.read_text(encoding="utf-8"))
    n = 0
    wallets: dict[tuple[str, str], tuple[str, str]] = {}
    rejected = []
    for v in data["values"]:
        meta = v.get("meta") or {}
        refs = meta.get("refs") or []
        s.add(ActorRecord(source_id=src.id, source_key=v["uuid"], record_kind="misp-family", name=v["value"],
                          aliases=meta.get("synonyms") or [], description=(v.get("description") or "")[:4000],
                          url=refs[0] if refs else None))
        n += 1
        notes = meta.get("ransomnotes") or []
        text = " ".join(notes if isinstance(notes, list) else [str(notes)]) + " " + (v.get("description") or "")
        for m in cryptoaddr.BTC_CANDIDATE.finditer(text):
            chain, ok, note = cryptoaddr.classify(m.group(1))
            if chain is None:
                continue
            if ok:
                wallets.setdefault((chain, cryptoaddr.normalize(chain, m.group(1))), (v["value"], _date(meta.get("date"))))
            else:
                rejected.append({"family": v["value"], "address": m.group(1), "reason": note})
    for (chain, addr), (fam, d) in wallets.items():
        s.add(Wallet(source_id=src.id, chain=chain, address=addr, family_raw=fam, first_seen=d,
                     note="address quoted in a ransom note collected by the MISP galaxy"))
    src.loaded_sha256 = dataset_sha(raw / "misp-galaxy")
    s.commit()
    return {"records": n, "wallets": len(wallets), "wallets_rejected": rejected}


def _md_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("|") and not re.fullmatch(r"\|[\s|:-]+\|?", line):
            rows.append([c.strip() for c in line.strip("|").split("|")])
    return rows


def _md_sources(text: str) -> list[tuple[str | None, str]]:
    sec = text.split("#### Sources", 1)
    if len(sec) < 2:
        return []
    out = []
    for r in _md_rows(sec[1]):
        if len(r) >= 2 and r[1].startswith("http"):
            out.append((_date(r[0]), r[1]))
    return out


def _profile_name(text: str, fname: str) -> str:
    m = re.search(r"^#\s+(.+?)['’]s\s", text, re.M)
    if m:
        return m.group(1).strip()
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", Path(fname).stem.replace("_", " "))


def load_tool_matrix(s: Session, raw: Path = RAW_DIR) -> dict:
    d = raw / "ransomware-tool-matrix"
    if not d.exists():
        return {}
    src = source(s, "ransomware-tool-matrix")
    _clear_records(s, src)
    n = nf = 0
    for f in sorted((d / "GroupProfiles").glob("*.md")):
        text = f.read_text(encoding="utf-8")
        name = _profile_name(text, f.name)
        refs = _md_sources(text)
        latest = max(refs, key=lambda x: x[0] or "") if refs else (None, None)
        rec = ActorRecord(source_id=src.id, source_key=f.stem, record_kind="matrix-profile", name=name, aliases=[],
                          url=f"https://github.com/BushidoUK/Ransomware-Tool-Matrix/blob/main/GroupProfiles/{f.name}")
        s.add(rec); s.flush(); n += 1
        body = text.split("#### Sources", 1)[0]
        rows = _md_rows(body)
        if not rows:
            continue
        hdr = rows[0]
        for r in rows[1:]:
            for cat, cell in zip(hdr, r):
                tool = refang(cell.strip())
                if tool:
                    s.add(ActorFact(record_id=rec.id, fact="tool", value=tool, label=tool, category=cat,
                                    ref_url=latest[1], ref_date=latest[0]))
                    nf += 1
    src.loaded_sha256 = dataset_sha(d)
    s.commit()
    return {"records": n, "facts": nf}


def load_vuln_matrix(s: Session, raw: Path = RAW_DIR) -> dict:
    d = raw / "ransomware-vuln-matrix"
    if not d.exists():
        return {}
    src = source(s, "ransomware-vuln-matrix")
    _clear_records(s, src)
    n = nf = 0
    for f in sorted((d / "GroupProfiles").glob("*.md")):
        text = f.read_text(encoding="utf-8")
        name = re.sub(r"['’]s Exploited Vulnerabilities.*$", "", (re.search(r"^#\s+(.+)$", text, re.M) or [None, f.stem])[1]).strip()
        rec = ActorRecord(source_id=src.id, source_key=f.stem, record_kind="matrix-profile", name=name, aliases=[],
                          url=f"https://github.com/BushidoUK/Ransomware-Vulnerability-Matrix/blob/main/GroupProfiles/{f.name}")
        s.add(rec); s.flush(); n += 1
        vendor = None
        seen = set()
        for line in text.splitlines():
            mv = re.match(r"^###\s+`?([^`]+)`?", line)
            if mv:
                vendor = mv.group(1).strip()
                continue
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) < 2:
                continue
            cves = re.findall(r"CVE-\d{4}-\d{4,7}", cells[1], re.I)
            link = re.search(r"\((https?://[^)]+)\)", cells[-1])
            for c in cves:
                c = c.upper()
                if c in seen:
                    continue
                seen.add(c)
                s.add(ActorFact(record_id=rec.id, fact="cve", value=c, label=cells[0], category=vendor,
                                ref_url=link.group(1) if link else None))
                nf += 1
    src.loaded_sha256 = dataset_sha(d)
    s.commit()
    return {"records": n, "facts": nf}


def load_kev(s: Session, raw: Path = RAW_DIR) -> int:
    f = raw / "cisa-kev" / "known_exploited_vulnerabilities.json"
    if not f.exists():
        return 0
    src = source(s, "cisa-kev")
    s.execute(delete(Vulnerability))
    data = json.loads(f.read_text(encoding="utf-8"))
    for v in data["vulnerabilities"]:
        s.add(Vulnerability(cve=v["cveID"].upper(), vendor=v.get("vendorProject"), product=v.get("product"),
                            name=v.get("vulnerabilityName"), kev_added=_date(v.get("dateAdded")),
                            kev_ransomware=v.get("knownRansomwareCampaignUse")))
    src.loaded_sha256 = dataset_sha(raw / "cisa-kev")
    s.commit()
    return len(data["vulnerabilities"])


def load_all(s: Session, raw: Path = RAW_DIR) -> dict:
    stats = {"leak_feeds": load_leak_feeds(s, raw)}
    stats["leak_actor_records"] = load_leak_actor_records(s)
    stats["incidents"] = load_incidents(s, raw)
    for name in ("talos-iocs", "unit42-iocs"):
        stats[name] = load_stix_ioc_bundles(s, name, raw)
    stats["eset-iocs"] = load_eset(s, raw)
    stats["mitre-attack"] = load_attack(s, raw)
    stats["misp-galaxy"] = load_misp(s, raw)
    stats["ransomware-tool-matrix"] = load_tool_matrix(s, raw)
    stats["ransomware-vuln-matrix"] = load_vuln_matrix(s, raw)
    stats["cisa-kev"] = load_kev(s, raw)
    from . import crimedata                      # crime statistics (HHS, HIBP, IC3, JPCERT, VCDB, WA, SEC, OFAC, DeFiLlama, EuRepoC, CAFC); imported here to avoid a cycle
    stats["crimedata"] = crimedata.load_all(s, raw)
    return stats
