"""Validation + normalization: the 'verify' step before anything reaches the DB.

Every raw post either becomes a NormalizedPost or is rejected with a reason.
The fingerprint is how separate sources (RansomLook, RansomWatch, later others)
agree that they saw the SAME victim — it's the cross-database join key."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone

IP_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?$")
DOMAIN_RE = re.compile(r"^(?:https?://)?(?:www\.)?([a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,})/?$", re.I)
# Status tags groups prepend when they re-post a victim: "[DISCLOSED]Acme", "(UPDATE) Acme", "NEW: Acme"
STATUS_TAG = re.compile(r"^(?:\s*(?:\[[^\]]{1,20}\]|\((?:disclosed|leaked|published|update|updated|new|full leak|part \d+)\)|(?:new|update|updated|leaked)\s*[:\-]))+\s*", re.I)
CORP_SUFFIX = re.compile(r"\b(inc|llc|ltd|limited|corp|corporation|co|gmbh|s\.?a|plc|ag|srl|bv)\.?$", re.I)

# Rebrands -> family. "*-lineage" entries are publicly REPORTED links (shared
# members/code), not confirmed — cite a source (Malpedia, MITRE ATT&CK, vendor
# reports) before showing them as fact in the UI.
FAMILIES = {
    "lockbit": "lockbit", "lockbit2": "lockbit", "lockbit3": "lockbit", "lockbit5": "lockbit",
    "alphv": "alphv", "blackcat": "alphv",
    "conti": "conti", "blackbasta": "conti-lineage", "royal": "conti-lineage", "blacksuit": "conti-lineage",
    "hive": "hive", "hunters": "hive-lineage",
}


class Rejected(ValueError):
    pass


@dataclass(frozen=True)
class NormalizedPost:
    group_slug: str
    title: str
    norm_title: str
    title_kind: str
    website: str | None
    description: str | None
    discovered: datetime
    fingerprint: str


def raw_sha256(payload: dict) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def slugify_group(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "", s)


def normalize_title(title: str) -> tuple[str, str]:
    t = unicodedata.normalize("NFKC", title).strip()
    t = STATUS_TAG.sub("", t).strip() or t
    low = t.lower()
    if IP_RE.match(low):
        return low.split(":")[0], "ip"
    m = DOMAIN_RE.match(low)
    if m:
        return m.group(1), "domain"
    low = re.sub(r"[\s,]+", " ", low)
    low = CORP_SUFFIX.sub("", low).strip(" .,-")
    return low, ("org" if low else "other")


def parse_ts(value: str) -> datetime:
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.replace("Z", ""), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    raise Rejected(f"unparseable timestamp: {value!r}")


def normalize_post(raw: dict, now: datetime | None = None) -> NormalizedPost:
    now = now or datetime.now(timezone.utc)
    title = (raw.get("post_title") or "").strip()
    group = slugify_group(raw.get("group_name") or "")
    if not title:
        raise Rejected("empty post_title")
    if not group:
        raise Rejected("missing group_name")
    if len(title) > 512:
        raise Rejected("post_title > 512 chars (likely scraped page junk)")
    discovered = parse_ts(str(raw.get("discovered") or ""))
    if discovered.year < 2019 or discovered > now:
        raise Rejected(f"discovered out of range: {discovered.isoformat()}")
    norm, kind = normalize_title(title)
    # Day-level fingerprint: the same victim re-posted on the same leak site the
    # same day is one event; different groups claiming one victim stay separate
    # (that's a real signal: affiliates moving / re-extortion).
    fp = hashlib.sha256(f"{group}|{norm}|{discovered:%Y-%m-%d}".encode()).hexdigest()
    website = (raw.get("website") or "").strip() or None
    desc = (raw.get("description") or "").strip() or None
    return NormalizedPost(group, title, norm, kind, website, desc, discovered, fp)


# ThreatCluster's sector labels -> STIX 2.1 industry-sector-ov where one fits, else a custom
# open-vocabulary value. Labels that are not a sector (blank, "Not Found", or model output text
# such as 'Real Estate is not on the list...') -> None.
SECTORS = {
    "manufacturing": "manufacturing", "manufacturer": "manufacturing",
    "business services": "business-services", "professional services": "professional-services",
    "consumer services": "consumer-services", "legal": "legal",
    "technology": "technology", "healthcare": "healthcare", "healtcare": "healthcare",
    "transportation/logistics": "transportation", "transportation": "transportation",
    "financial services": "financial-services", "financial": "financial-services",
    "agriculture and food production": "agriculture", "food and agriculture": "agriculture",
    "education": "education", "construction": "construction",
    "hospitality and tourism": "hospitality-leisure", "hospitality": "hospitality-leisure",
    "energy": "energy", "energy & utilities": "energy",
    "public sector": "government", "government": "government", "government & defense": "government",
    "telecommunication": "telecommunications", "communication": "telecommunications",
    "retail & e-commerce": "retail", "retail": "retail", "real estate": "real-estate",
    "entertainment": "entertainment", "other": "other",
}
SECTOR_LABELS = {
    "manufacturing": "Manufacturing", "business-services": "Business services",
    "professional-services": "Professional services", "consumer-services": "Consumer services",
    "legal": "Legal", "technology": "Technology", "healthcare": "Healthcare",
    "transportation": "Transportation & logistics", "financial-services": "Financial services",
    "agriculture": "Agriculture & food", "education": "Education", "construction": "Construction",
    "hospitality-leisure": "Hospitality & tourism", "energy": "Energy & utilities", "government": "Government & public sector",
    "telecommunications": "Telecommunications", "retail": "Retail & e-commerce", "real-estate": "Real estate",
    "entertainment": "Entertainment", "other": "Other",
}


def normalize_sector(label: str | None) -> str | None:
    if not label:
        return None
    t = label.strip().lower()
    if t in SECTORS:
        return SECTORS[t]
    # "Business Services, Technology" -> first listed sector
    first = t.split(",")[0].strip()
    return SECTORS.get(first)


# Country codes as sources write them -> ISO 3166-1 alpha-2. Corrections are the unambiguous ones
# seen in ThreatCluster's data (UK, a Canadian province, US states, common slips); anything else
# that isn't an ISO code (EU, ??) is dropped rather than guessed.
COUNTRY_FIX = {"UK": "GB", "QC": "CA", "NY": "US", "NJ": "US", "ND": "US", "SP": "ES", "VZ": "VE", "EL": "GR"}
_ISO2: set[str] | None = None


def normalize_country(code: str | None) -> str | None:
    global _ISO2
    if not code:
        return None
    if _ISO2 is None:
        import json as _j
        from pathlib import Path as _P
        _ISO2 = {c["a2"] for c in _j.loads((_P(__file__).parent / "data" / "countries.json").read_text(encoding="utf-8"))}
    c = code.strip().upper()
    c = COUNTRY_FIX.get(c, c)
    return c if c in _ISO2 else None
