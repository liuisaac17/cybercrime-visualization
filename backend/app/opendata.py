"""Open datasets hosted on GitHub: download (or copy from local clones), filter to what
the platform uses, and record provenance (upstream URL, license, SHA-256) next to each file.

  python -m app.opendata refresh                      # download everything from GitHub
  python -m app.opendata refresh --only cisa-kev      # one dataset
  python -m app.opendata refresh --from-clones DIR    # use local `git clone`s instead of downloading

Output: data/raw/<dataset-id>/... plus data/raw/<dataset-id>/SOURCE.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import httpx

RAW_DIR = Path(__file__).resolve().parents[2] / "data" / "raw"
UA = {"User-Agent": "cybercrime-dashboard-research/0.3 (+https://github.com)"}

# Tokens that mark an IoC file/report as ransomware-related (matched on whole path tokens,
# so "Playful-Taurus" does not match "play" and "continues" does not match "conti").
RANSOM_TOKENS = {
    "ransom", "ransomware", "lockbit", "lockbit3", "akira", "qilin", "agenda", "play", "blackbasta", "basta",
    "alphv", "blackcat", "clop", "cl0p", "rhysida", "medusa", "medusalocker", "bianlian", "8base", "phobos",
    "royal", "blacksuit", "conti", "hive", "cactus", "lynx", "incransom", "dragonforce", "safepay", "hunters",
    "ransomhouse", "vice", "cuba", "ragnar", "ragnarlocker", "blackbyte", "interlock", "kraken", "gentlemen",
    "warlock", "embargo", "deadlock", "chaos", "yashma", "ghostlocker", "ghostlocker2", "avoslocker",
    "mortalkombat", "fog", "lorenz", "revil", "sodinokibi", "darkside", "babuk", "ryuk", "mallox", "trigona",
    "noescape", "nitrogen", "sinobi", "ech0raix", "01flip", "ransomhub", "ra",
}


def path_tokens(p: str) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", p.lower()) if t}


def is_ransomware_path(p: str) -> bool:
    toks = path_tokens(p)
    if "ra" in toks and "group" not in toks:      # "ra-group-ransomware" only
        toks.discard("ra")
    if "silent" in toks:                          # Silent Lynx is an espionage actor, not the Lynx ransomware group
        toks.discard("lynx")
    return bool(toks & RANSOM_TOKENS)


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


@dataclass
class Dataset:
    id: str
    title: str
    homepage: str
    license: str
    license_url: str
    repo: str                       # owner/name on GitHub
    branch: str
    files: list[str] = field(default_factory=list)          # exact paths in the repo
    tree_filter: Callable[[str], bool] | None = None         # select paths from the repo tree
    transform: Callable[[str, bytes], tuple[str, bytes, str] | None] | None = None
    note: str = ""


# ---------------------------------------------------------------- transforms
def _keep(path: str, data: bytes) -> tuple[str, bytes, str]:
    return path, data, ""


def _threatcluster_incidents(path: str, data: bytes):
    """Keep the clusters about cybercrime (ransomware, breaches, fraud, phishing, malware, arrests, ...): the
    taxonomy in taxonomy.py decides, the same rules the live news feeds go through. Patch notes, product launches
    and geopolitics are dropped."""
    from .taxonomy import classify
    kept = []
    total = 0
    for line in data.splitlines():
        if not line.strip():
            continue
        total += 1
        row = json.loads(line)
        ents = row.get("entities") or {}
        if classify(row.get("title") or "", row.get("summary") or "", len(ents.get("ransomware_group") or [])).relevant:
            kept.append(line)
    out = b"\n".join(kept) + b"\n"
    return "threat-incident-clusters.cybercrime.jsonl", out, (
        f"filtered {len(kept)} of {total} clusters: about cybercrime by the rules in backend/app/taxonomy.py "
        "(a crime category in the title or twice in the summary, or a ransomware group tagged)")


def _attack_subset(path: str, data: bytes):
    """ATT&CK Enterprise -> the slice about ransomware: ransomware software, the groups that use it,
    the techniques and tools either uses, and the relationships between them."""
    bundle = json.loads(data)
    objs = [o for o in bundle["objects"] if not o.get("revoked") and not o.get("x_mitre_deprecated")]
    by_id = {o["id"]: o for o in objs}
    rels = [o for o in objs if o["type"] == "relationship"]
    ransomware = {o["id"] for o in objs if o["type"] == "malware"
                  and re.search(r"\bransomware\b", o.get("description", ""), re.I)}
    groups = {r["source_ref"] for r in rels if r["relationship_type"] == "uses" and r["target_ref"] in ransomware
              and r["source_ref"].startswith(("intrusion-set--", "campaign--"))}
    actors = ransomware | groups
    keep = set(actors)
    for r in rels:
        if r["relationship_type"] == "uses" and r["source_ref"] in actors and \
                r["target_ref"].split("--")[0] in ("attack-pattern", "tool", "malware"):
            keep.add(r["target_ref"])
    keep_rels = [r for r in rels if r["source_ref"] in keep and r["target_ref"] in keep
                 and r["relationship_type"] in ("uses", "attributed-to", "subtechnique-of")]
    # parent techniques of kept sub-techniques, so tactics roll up
    for r in rels:
        if r["relationship_type"] == "subtechnique-of" and r["source_ref"] in keep:
            keep.add(r["target_ref"])
            keep_rels.append(r)
    support = [o for o in objs if o["type"] in ("identity", "marking-definition", "x-mitre-tactic")]
    out_objs = support + [by_id[i] for i in sorted(keep) if i in by_id] + list({r["id"]: r for r in keep_rels}.values())
    out = json.dumps({"type": "bundle", "id": bundle["id"], "objects": out_objs}, separators=(",", ":")).encode()
    return "enterprise-attack.ransomware-subset.json", out, (
        f"subset: {len(ransomware)} ransomware software, {len(groups)} groups/campaigns using them, "
        f"{len(keep) - len(actors)} techniques/tools they use, {len(keep_rels)} relationships "
        f"(from {len(objs)} non-revoked objects)")


DATASETS: list[Dataset] = [
    Dataset("threatcluster-victims", "ThreatCluster: ransomware leak-site victims", "https://threatcluster.io/datasets",
            "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/", "Jam0k/Threat-Intelligence-Datasets", "main",
            files=["ransomware-leak-site-victims/data.jsonl"],
            transform=lambda p, d: ("ransomware-leak-site-victims.jsonl", d, "")),
    Dataset("threatcluster-incidents", "ThreatCluster: threat incident clusters (news summaries)",
            "https://threatcluster.io/datasets", "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/",
            "Jam0k/Threat-Intelligence-Datasets", "main", files=["threat-incident-clusters/data.jsonl"],
            transform=_threatcluster_incidents),
    Dataset("mitre-attack", "MITRE ATT&CK Enterprise (STIX 2.1)", "https://attack.mitre.org",
            "ATT&CK Terms of Use (royalty-free, attribution)", "https://attack.mitre.org/resources/legal-and-branding/terms-of-use/",
            "mitre-attack/attack-stix-data", "master", files=["enterprise-attack/enterprise-attack.json"],
            transform=_attack_subset),
    Dataset("misp-galaxy", "MISP galaxy: ransomware clusters", "https://github.com/MISP/misp-galaxy",
            "CC0 1.0 / BSD-2-Clause", "https://github.com/MISP/misp-galaxy/blob/main/LICENSE.md",
            "MISP/misp-galaxy", "main", files=["clusters/ransomware.json"],
            transform=lambda p, d: ("ransomware.json", d, "")),
    Dataset("cisa-kev", "CISA Known Exploited Vulnerabilities", "https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
            "CC0 1.0", "https://github.com/cisagov/kev-data/blob/main/LICENSE", "cisagov/kev-data", "main",
            files=["known_exploited_vulnerabilities.json"]),
    Dataset("ransomware-tool-matrix", "Ransomware Tool Matrix (BushidoToken)", "https://github.com/BushidoUK/Ransomware-Tool-Matrix",
            "CC BY 4.0", "https://creativecommons.org/licenses/by/4.0/", "BushidoUK/Ransomware-Tool-Matrix", "main",
            tree_filter=lambda p: (p.startswith("GroupProfiles/") and p.endswith(".md")) or p == "Tools/AllTools.csv"),
    Dataset("ransomware-vuln-matrix", "Ransomware Vulnerability Matrix (BushidoToken)",
            "https://github.com/BushidoUK/Ransomware-Vulnerability-Matrix", "CC BY 4.0",
            "https://creativecommons.org/licenses/by/4.0/", "BushidoUK/Ransomware-Vulnerability-Matrix", "main",
            tree_filter=lambda p: p.startswith("GroupProfiles/") and p.endswith(".md")),
    Dataset("talos-iocs", "Cisco Talos IOCs (STIX bundles, ransomware reports)", "https://github.com/Cisco-Talos/IOCs",
            "CC0 1.0", "https://github.com/Cisco-Talos/IOCs/blob/main/LICENSE", "Cisco-Talos/IOCs", "main",
            tree_filter=lambda p: p.endswith(".json") and is_ransomware_path(p)),
    Dataset("unit42-iocs", "Palo Alto Unit 42 IOCs (STIX bundles, ransomware reports)", "https://github.com/pan-unit42/iocs",
            "MIT", "https://github.com/pan-unit42/iocs/blob/master/LICENSE", "pan-unit42/iocs", "master",
            tree_filter=lambda p: p.startswith("stix2-reports/report_json/") and p.endswith(".json") and is_ransomware_path(p)),
    Dataset("eset-iocs", "ESET malware IOCs (ransomware families)", "https://github.com/eset/malware-ioc",
            "BSD-2-Clause", "https://github.com/eset/malware-ioc/blob/master/LICENSE", "eset/malware-ioc", "master",
            tree_filter=lambda p: p.count("/") == 1 and p.split("/")[1] in ("README.adoc", "samples.sha256")
            and is_ransomware_path(p.split("/")[0])),
    Dataset("btc-usd", "BTC-USD daily prices (from the Ransomwhere project)", "https://github.com/cablej/ransomwhere",
            "MIT", "https://github.com/cablej/ransomwhere/blob/main/LICENSE", "cablej/ransomwhere", "main",
            files=["backend/BTC-USD.csv"], transform=lambda p, d: ("BTC-USD.csv", d, "")),
]
BY_ID = {d.id: d for d in DATASETS}


class Fetcher:
    """Reads repo files either from GitHub (raw + tree API) or from local clones."""
    def __init__(self, clones: Path | None = None, client: httpx.Client | None = None):
        self.clones = clones
        self.client = client or httpx.Client(timeout=120, headers=UA, follow_redirects=True)

    def _clone(self, repo: str) -> Path | None:
        """A local clone if one exists for this repo, else None (-> download from GitHub)."""
        if not self.clones:
            return None
        for name in (repo.replace("/", "_"), repo.split("/")[1]):
            p = self.clones / name
            if p.is_dir():
                return p
        return None

    def tree(self, ds: Dataset) -> list[str]:
        c = self._clone(ds.repo)
        if c:
            return sorted(str(p.relative_to(c)).replace("\\", "/") for p in c.rglob("*")
                          if p.is_file() and ".git" not in p.parts)
        r = self.client.get(f"https://api.github.com/repos/{ds.repo}/git/trees/{ds.branch}?recursive=1")
        r.raise_for_status()
        return sorted(t["path"] for t in r.json()["tree"] if t["type"] == "blob")

    def read(self, ds: Dataset, path: str) -> bytes:
        c = self._clone(ds.repo)
        if c:
            return (c / path).read_bytes()
        r = self.client.get(f"https://raw.githubusercontent.com/{ds.repo}/{ds.branch}/{path}")
        r.raise_for_status()
        return r.content


def refresh(ds: Dataset, fetcher: Fetcher, raw_dir: Path = RAW_DIR) -> dict:
    paths = list(ds.files) if ds.files else [p for p in fetcher.tree(ds) if ds.tree_filter and ds.tree_filter(p)]
    if not paths:
        raise RuntimeError(f"{ds.id}: no files matched")
    out_dir = raw_dir / ds.id
    tmp = raw_dir / f".{ds.id}.tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    files = []
    for p in paths:
        data = fetcher.read(ds, p)
        res = (ds.transform or _keep)(p, data)
        if res is None:
            continue
        out_name, out_bytes, note = res
        dest = tmp / out_name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(out_bytes)
        files.append({"path": out_name, "bytes": len(out_bytes), "sha256": sha256_bytes(out_bytes),
                      "upstream_path": p, "upstream_url": f"https://github.com/{ds.repo}/blob/{ds.branch}/{p}",
                      "upstream_sha256": sha256_bytes(data), **({"filter": note} if note else {})})
    meta = {"id": ds.id, "title": ds.title, "homepage": ds.homepage, "license": ds.license,
            "license_url": ds.license_url, "repo": ds.repo, "branch": ds.branch,
            "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "files": files}
    (tmp / "SOURCE.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    tmp.rename(out_dir)
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["refresh", "list"])
    ap.add_argument("--only", action="append", help="dataset id (repeatable)")
    ap.add_argument("--from-clones", type=Path, help="directory of local git clones (owner_repo or repo names)")
    a = ap.parse_args()
    if a.cmd == "list":
        for d in DATASETS:
            print(f"{d.id:24} {d.license:22} {d.title}")
        return
    f = Fetcher(a.from_clones)
    failed = []
    for d in DATASETS:
        if a.only and d.id not in a.only:
            continue
        try:
            m = refresh(d, f)
            print(f"{d.id:24} {len(m['files']):4} files  {sum(x['bytes'] for x in m['files'])/1e6:7.2f} MB")
        except Exception as e:   # keep going: one unreachable source must not block the rest
            failed.append(d.id)
            print(f"{d.id:24} FAILED: {e.__class__.__name__}: {str(e)[:160]}")
    if failed:
        raise SystemExit(f"{len(failed)} dataset(s) failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
