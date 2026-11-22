"""Layer 2 (unstructured -> structured): find entities in free text.

Actors      dictionary of every known actor name/alias. Names that are also ordinary words
            ("Play", "Agenda", "Royal", "Embargo"...) only count when written as a name and followed by
            ransomware / group / gang / operators / affiliates / RaaS / leak site.
CVEs        CVE-YYYY-NNNN
Wallets     Bitcoin (Base58Check / Bech32 checksums), Ethereum (EIP-55), Monero; known example
            addresses rejected (cryptoaddr.py)
IoCs        IPv4, domains, URLs, e-mails, including defanged forms (example[.]com, hxxp://)
Amounts     money ("$10.7 million") and data volume ("3.1 terabytes", "500GB")
Countries   ISO-3166 names and common short names

Each match keeps its character span, so the UI can show the evidence in context.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from . import cryptoaddr
from .models import Actor, Document, Extraction, Indicator, Report
from .resolve import lookup_keys

DATA = Path(__file__).parent / "data"

# Actor names that are also everyday words or common product names.
AMBIGUOUS = {
    "play", "nova", "storm", "payload", "genesis", "chaos", "beast", "pear", "everest", "hunters", "fog", "cuba",
    "lynx", "embargo", "kraken", "nitrogen", "insomnia", "anubis", "warlock", "agenda", "royal", "hive", "maze",
    "cactus", "termite", "orion", "phoenix", "trinity", "blackout", "eldorado", "cicada", "helldown", "monti",
    "medusa", "akira", "dragon", "gentlemen", "apt", "j", "ra", "vice", "mars", "atlas", "argonauts", "apos",
    "money message", "space bears", "spacebears", "darkness", "arcus", "crypto", "babuk", "ghost", "brain",
    "brain cipher", "global", "rabbit", "underground", "valencia", "werewolves", "dispossessor", "ransomexx",
    "qiulong", "frag", "interlock", "safepay", "devman", "sinobi", "rhysida", "lockbit", "blacklock", "worldleaks",
    "data", "leaks", "group", "team", "ransomware", "black", "dark", "silent", "kill", "secp0", "medusalocker",
}
CONTEXT_AFTER = re.compile(r"^[\s'’s\-]*(ransomware|ransom|group|gang|operators?|operation|affiliates?|raas|extortion|"
                           r"crew|cartel|leak site|data leak|threat actors?|actors?|encryptor|locker|variant)\b", re.I)
CONTEXT_BEFORE = re.compile(r"\b(ransomware|group|gang|actor|operator|affiliate)s?\s+(called|named|dubbed|known as)\s*$", re.I)

CVE_RE = re.compile(r"\bCVE-(\d{4})-(\d{4,7})\b", re.I)
IPV4_RE = re.compile(r"\b((?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\[?\.\]?(?:25[0-5]|2[0-4]\d|1?\d?\d)){3})\b")
DOMAIN_DEFANGED = re.compile(r"\b((?:[a-z0-9-]+(?:\[\.\]|\(\.\)|\[dot\]))+[a-z]{2,24})\b", re.I)
URL_RE = re.compile(r"\b(?:hxxps?|https?)(?:\[:\]|:)//(?:\[\.\]|\(\.\)|[^\s<>\"'()\[\]])+", re.I)
EMAIL_RE = re.compile(r"\b[a-z0-9._%+-]+(?:@|\[@\]|\[at\])[a-z0-9.-]+(?:\.|\[\.\])[a-z]{2,24}\b", re.I)
MONEY_RE = re.compile(r"(?:(?:US)?\$|USD\s?|€|£)\s?(\d+(?:[.,]\d+)?)\s?(million|billion|thousand|[mbk]n?)?\b"
                      r"|(\d+(?:[.,]\d+)?)\s?(million|billion)\s?(?:dollars|usd|euros?)\b", re.I)
VOLUME_RE = re.compile(r"\b(\d+(?:[.,]\d+)?)\s?(tb|gb|pb|terabytes?|gigabytes?|petabytes?)\b", re.I)
PRIVATE_IP = re.compile(r"^(10\.|127\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|0\.|255\.)")


@dataclass
class Hit:
    kind: str
    value: str
    norm: str
    start: int
    end: int
    valid: bool = True
    note: str | None = None


class Gazetteer:
    """Actor names -> actor id, as one compiled pattern (longest names first)."""

    def __init__(self, names: dict[str, str]):
        self.names = {n.lower(): a for n, a in names.items() if len(n) >= 3 and not n.isdigit()}
        alts = sorted(self.names, key=len, reverse=True)
        self.rx = re.compile(r"(?<![\w-])(" + "|".join(re.escape(n) for n in alts) + r")(?![\w-])", re.I) if alts else None

    @classmethod
    def from_db(cls, s: Session) -> "Gazetteer":
        names: dict[str, str] = {}
        for a in s.scalars(select(Actor).where(Actor.kind.in_(("ransomware", "threat-group")))):
            for n in [a.name] + list(a.aliases or []):
                n = n.strip()
                # slugs without spaces that never appear in prose ("silentransomgroup") are harmless
                names.setdefault(n, a.id)
        return cls(names)

    def find(self, text: str) -> list[Hit]:
        if not self.rx or not text:
            return []
        out = []
        for m in self.rx.finditer(text):
            surf = m.group(1)
            key = surf.lower()
            aid = self.names.get(key)
            if not aid:
                continue
            ambiguous = key in AMBIGUOUS or len(key) <= 4
            if ambiguous:
                if surf[0].islower():
                    continue
                after, before = text[m.end():m.end() + 40], text[max(0, m.start() - 40):m.start()]
                if not (CONTEXT_AFTER.match(after) or CONTEXT_BEFORE.search(before)):
                    continue
            out.append(Hit("actor", surf, aid, m.start(), m.end()))
        return out


@lru_cache(maxsize=1)
def countries() -> tuple[dict[str, str], re.Pattern]:
    rows = json.loads((DATA / "countries.json").read_text(encoding="utf-8"))
    names = {}
    skip = {"georgia", "jordan", "chad", "niger", "guinea", "turkey", "us", "uk", "u.s.", "usa", "u.s.a.", "china"}
    for r in rows:
        for n in [r["name"]] + r.get("alt", []):
            if n and n.lower() not in skip and len(n) >= 4:
                names[n.lower()] = r["a2"]
    for n, a2 in {"United States": "US", "U.S.": "US", "USA": "US", "UK": "GB", "Britain": "GB", "China": "CN",
                  "Russia": "RU", "South Korea": "KR", "North Korea": "KP", "Iran": "IR", "Taiwan": "TW",
                  "Vietnam": "VN", "Turkey": "TR", "Türkiye": "TR", "Czech Republic": "CZ"}.items():
        names[n.lower()] = a2
    alts = sorted(names, key=len, reverse=True)
    return names, re.compile(r"(?<![\w.])(" + "|".join(re.escape(n) for n in alts) + r")(?![\w])", re.I)


def find_countries(text: str) -> list[Hit]:
    names, rx = countries()
    out = []
    for m in rx.finditer(text or ""):
        if not m.group(1)[0].isupper():
            continue
        out.append(Hit("country", m.group(1), names[m.group(1).lower()], m.start(), m.end()))
    return out


def find_patterns(text: str) -> list[Hit]:
    if not text:
        return []
    out: list[Hit] = []
    for m in CVE_RE.finditer(text):
        out.append(Hit("cve", m.group(0), f"CVE-{m.group(1)}-{m.group(2)}", m.start(), m.end()))
    for rx in (cryptoaddr.BTC_CANDIDATE, cryptoaddr.ETH_CANDIDATE, cryptoaddr.XMR_CANDIDATE):
        for m in rx.finditer(text):
            a = m.group(1) if m.groups() else m.group(0)
            chain, ok, note = cryptoaddr.classify(a)
            if chain:
                out.append(Hit(chain, a, cryptoaddr.normalize(chain, a), m.start(), m.end(), ok, note))
    for m in IPV4_RE.finditer(text):
        ip = m.group(1).replace("[.]", ".").replace("[", "").replace("]", "")
        if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip):
            # bare dotted numbers in prose are usually versions ("7.24.2.1"); require a defang or IP-ish context
            defanged = "[" in m.group(1)
            ctx = text[max(0, m.start() - 25):m.start()].lower()
            if defanged or re.search(r"\b(ip|address|server|host|c2|c&c)\b", ctx):
                out.append(Hit("ipv4", m.group(1), ip, m.start(), m.end(), not PRIVATE_IP.match(ip),
                               "private/reserved address" if PRIVATE_IP.match(ip) else None))
    for m in DOMAIN_DEFANGED.finditer(text):
        d = re.sub(r"\[\.\]|\(\.\)|\[dot\]", ".", m.group(1), flags=re.I).lower()
        out.append(Hit("domain", m.group(1), d, m.start(), m.end()))
    for m in URL_RE.finditer(text):
        u = re.sub(r"^hxxp", "http", m.group(0), flags=re.I).replace("[:]", ":").replace("[.]", ".").replace("(.)", ".").rstrip(".,;")
        out.append(Hit("url", m.group(0), u, m.start(), m.end()))
    for m in EMAIL_RE.finditer(text):
        e = re.sub(r"\[@\]|\[at\]", "@", m.group(0), flags=re.I).replace("[.]", ".").lower()
        out.append(Hit("email", m.group(0), e, m.start(), m.end()))
    for m in MONEY_RE.finditer(text):
        num = float((m.group(1) or m.group(3)).replace(",", ""))
        unit = (m.group(2) or m.group(4) or "").lower()
        mult = {"million": 1e6, "m": 1e6, "mn": 1e6, "billion": 1e9, "b": 1e9, "bn": 1e9, "thousand": 1e3, "k": 1e3}.get(unit, 1)
        out.append(Hit("money", m.group(0).strip(), f"{num * mult:.0f}", m.start(), m.end()))
    for m in VOLUME_RE.finditer(text):
        num = float(m.group(1).replace(",", ""))
        unit = m.group(2).lower()[0]
        gb = num * {"t": 1024, "g": 1, "p": 1024 * 1024}[unit]
        out.append(Hit("volume", m.group(0), f"{gb:.0f}", m.start(), m.end(), note="gigabytes"))
    return out


def extract(text: str, gaz: Gazetteer) -> list[Hit]:
    hits = gaz.find(text) + find_patterns(text) + find_countries(text)
    # drop matches nested inside a longer match of another kind (e.g. a "domain" inside a URL)
    hits.sort(key=lambda h: (h.start, -(h.end - h.start)))
    out, last_end, last_kind = [], -1, None
    for h in hits:
        if h.start < last_end and h.kind in ("domain", "ipv4", "country") and last_kind in ("url", "email", "actor"):
            continue
        out.append(h)
        if h.end > last_end:
            last_end, last_kind = h.end, h.kind
    return out


def run(s: Session) -> dict:
    """Extract from every document; record agreement with the source's own tags where it has them."""
    gaz = Gazetteer.from_db(s)
    s.execute(delete(Extraction))
    by_kind = Counter()
    invalid = Counter()
    agree = defaultdict(lambda: Counter())   # kind -> tp/fp/fn
    actor_names = {}
    for a in s.scalars(select(Actor)):
        actor_names[a.id] = a.name
    from .models import Actor as _A  # noqa
    key_to_actor = {}
    for a in s.scalars(select(_A)):
        for n in [a.name] + list(a.aliases or []):
            for k in lookup_keys(n)[:1]:
                key_to_actor.setdefault(k, a.id)
    rows = []
    for d in s.scalars(select(Document)):
        text = (d.title or "") + "\n" + (d.body or "")
        if d.kind == "ioc-report":
            text += "\n" + " ".join((d.meta or {}).get("labels") or [])
        hits = extract(text, gaz)
        for h in hits:
            rows.append({"document_id": d.id, "kind": h.kind, "value": h.value[:300], "norm": h.norm[:300],
                         "start": h.start, "end": h.end, "valid": h.valid, "note": h.note})
            by_kind[h.kind] += 1
            if not h.valid:
                invalid[h.kind] += 1
        # agreement with ThreatCluster's own entity tags
        ents = (d.meta or {}).get("entities") if d.kind == "incident-report" else None
        if ents is not None:
            theirs_actor = set()
            for n in ents.get("ransomware_group") or []:
                k = next((k for k in lookup_keys(n) if k in key_to_actor), None)
                if k:
                    theirs_actor.add(key_to_actor[k])
            mine_actor = {h.norm for h in hits if h.kind == "actor"}
            _score(agree["actor"], mine_actor, theirs_actor)
            _score(agree["cve"], {h.norm for h in hits if h.kind == "cve"}, {c.upper() for c in ents.get("cve") or []})
            _score(agree["btc"], {h.norm for h in hits if h.kind == "btc" and h.valid},
                   {cryptoaddr.normalize("btc", b) for b in ents.get("btc") or [] if cryptoaddr.classify(b)[1]})
    s.bulk_insert_mappings(Extraction, rows)
    # indicator context -> actor (e.g. ESET "Play encryptor" inside a RansomHub report)
    n_ctx = 0
    for ind in s.scalars(select(Indicator).where(Indicator.context.is_not(None))):
        a = [h.norm for h in gaz.find(ind.context) if h.kind == "actor"]
        if not a:
            # contexts are terse ("RansomHub encryptor"); allow ambiguous names when followed by a payload word
            m = re.match(r"^\s*([\w .-]{3,40}?)\s+(encryptor|ransomware|locker|payload)\b", ind.context, re.I)
            if m:
                k = next((k for k in lookup_keys(m.group(1)) if k in key_to_actor), None)
                a = [key_to_actor[k]] if k else []
        ind.context_actor = a[0] if len(set(a)) == 1 else None
        n_ctx += ind.context_actor is not None
    s.commit()
    quality = {k: {"agreed": c["tp"], "only_ours": c["fp"], "only_theirs": c["fn"],
                   "precision_vs_tags": round(c["tp"] / (c["tp"] + c["fp"]), 3) if c["tp"] + c["fp"] else None,
                   "recall_vs_tags": round(c["tp"] / (c["tp"] + c["fn"]), 3) if c["tp"] + c["fn"] else None}
               for k, c in agree.items()}
    return {"extractions": dict(by_kind), "rejected": dict(invalid), "indicator_context_actors": n_ctx,
            "agreement_with_source_tags": quality}


def run_for(s: Session, doc_ids: list[int], gaz: "Gazetteer | None" = None) -> int:
    """Extract from just these documents (the live news tier, and the first start after an upgrade), replacing
    whatever was extracted from them before. The full pipeline's run() redoes everything instead."""
    if not doc_ids:
        return 0
    gaz = gaz or Gazetteer.from_db(s)
    n = 0
    for i in range(0, len(doc_ids), 500):
        chunk = doc_ids[i:i + 500]
        s.execute(delete(Extraction).where(Extraction.document_id.in_(chunk)))
        rows = []
        for d in s.scalars(select(Document).where(Document.id.in_(chunk))):
            for h in extract((d.title or "") + "\n" + (d.body or ""), gaz):
                rows.append({"document_id": d.id, "kind": h.kind, "value": h.value[:300], "norm": h.norm[:300],
                             "start": h.start, "end": h.end, "valid": h.valid, "note": h.note})
        s.bulk_insert_mappings(Extraction, rows)
        n += len(rows)
    s.commit()
    return n


def _score(c: Counter, mine: set, theirs: set) -> None:
    c["tp"] += len(mine & theirs)
    c["fp"] += len(mine - theirs)
    c["fn"] += len(theirs - mine)


def report_actors(s: Session) -> dict[int, list[str]]:
    """Actors a report is about: those named in its title or labels (not every passing mention)."""
    out: dict[int, list[str]] = {}
    gaz = Gazetteer.from_db(s)
    for r in s.scalars(select(Report)):
        doc = s.get(Document, r.document_id) if r.document_id else None
        text = r.name + " " + " ".join(((doc.meta or {}).get("labels") or []) if doc else [])
        hits = [h.norm for h in gaz.find(text)]
        if not hits and doc and (doc.meta or {}).get("folder"):
            hits = [h.norm for h in gaz.find((doc.meta["folder"]).replace("-", " ").title() + " ransomware")]
        out[r.id] = sorted(set(hits))
    return out
