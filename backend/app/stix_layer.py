"""Layer 2: STIX 2.1 standardizer. Every source record -> STIX 2.1 objects, grouped into TAXII
collections (one per source, plus reference / resolved / derived).

Design
- Deterministic ids (UUIDv5 of a stable key), so a rebuild produces the same objects; an object
  only gets a new `modified` time (a new version for TAXII clients) when its content changes.
- Source collections hold what each source said, unresolved. Resolution (layer 3) is published
  separately: canonical intrusion-sets in `resolved`, linked to each source's object with
  `duplicate-of` (same type) or `uses` (an operation and its namesake ransomware), confidence 0-100.
- Talos and Unit 42 publish STIX 2.0; their objects keep their ids and are upgraded to 2.1.
- Bitcoin wallets and transactions have no STIX 2.1 type, so two new SCO types are defined with
  extension-definition objects (schemas in docs/stix-extensions/).
- Everything is public data: marked TLP:CLEAR (TLP 2.0 marking from the OASIS common objects).
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
import zlib
from collections import defaultdict
from datetime import date, datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import (Actor, ActorFact, ActorRecord, Document, ErLink, Extraction, Group, Indicator, Report,
                     Sighting, Source, StixMember, StixObject, Victim, Vulnerability, Wallet, WalletTx)
from .opendata import RAW_DIR

NS = uuid.UUID("6f0a3b1e-6c1d-5b5e-9a43-2f4d0c6b1a77")          # this project's id namespace
SCO_NS = uuid.UUID("00abedb4-aa42-466c-9c01-fed23315a9b7")      # STIX 2.1 SCO namespace (spec 2.9)
TLP_CLEAR = "marking-definition--94868c89-83c2-464b-929b-a1a8aa3c8487"
TLP_EXT = "extension-definition--60a3c5c5-0d10-413e-aab3-9e08dde9e88d"
EPOCH = "2026-01-01T00:00:00.000Z"
# Plain-text pointer (STIX allows a URL or text): the schemas ship with the code and the API serves them.
SCHEMA_BASE = "JSON Schema in docs/stix-extensions/ of this distribution, served at /stix-extensions/"

COLLECTIONS = {
    "reference": "Shared objects: producer, TLP marking, extension definitions, countries",
    "leak-ransomwatch": "Leak-site claims seen by RansomWatch (archive, 2020-2025)",
    "leak-threatcluster": "Leak-site claims in ThreatCluster's open dataset (2024-)",
    "leak-ransomlook": "Leak-site claims pulled from RansomLook",
    "leak-ransomwarelive": "Leak-site claims pulled from Ransomware.live",
    "incidents-threatcluster": "News incident summaries, with entities extracted from the text",
    "web-text": "Cybercrime news articles, research blogs, social and LinkedIn posts from public feeds, with entities extracted",
    "iocs-talos": "Cisco Talos IoC reports (STIX 2.0 upgraded to 2.1)",
    "iocs-unit42": "Palo Alto Unit 42 IoC reports (STIX 2.0 upgraded to 2.1)",
    "iocs-eset": "ESET IoC reports (converted from AsciiDoc tables)",
    "attack-enterprise": "MITRE ATT&CK Enterprise, ransomware slice (native STIX 2.1)",
    "misp-ransomware": "MISP galaxy ransomware families used by this platform",
    "tool-matrix": "Ransomware Tool Matrix: groups and the tools seen in their intrusions",
    "vuln-matrix": "Ransomware Vulnerability Matrix: groups and the CVEs they exploited",
    "cisa-kev": "CISA Known Exploited Vulnerabilities",
    "wallets": "Ransom wallets and the payments into them (new STIX SCO types)",
    "resolved": "Entity resolution: canonical actors and organisations, linked to source objects",
    "derived": "Relationships inferred by this platform (indicator -> actor, wallet -> actor)",
}


def collection_uuid(name: str) -> str:
    return str(uuid.uuid5(NS, f"taxii-collection|{name}"))


def sid(typ: str, key: str) -> str:
    return f"{typ}--{uuid.uuid5(NS, key)}"


def sco_id(typ: str, contrib: dict) -> str:
    return f"{typ}--{uuid.uuid5(SCO_NS, json.dumps(contrib, sort_keys=True, separators=(',', ':')))}"


def ts(v) -> str:
    if v is None:
        return EPOCH
    if isinstance(v, datetime):
        dt = v if v.tzinfo else v.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"
    if isinstance(v, date):
        return f"{v.isoformat()}T00:00:00.000Z"
    s = str(v)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return f"{s}T00:00:00.000Z"
    try:
        return ts(datetime.fromisoformat(s.replace("Z", "+00:00")))
    except ValueError:
        return EPOCH


PRODUCER = sid("identity", "producer")


def clean_url(u: str | None) -> str | None:
    from urllib.parse import quote
    return quote(u.strip(), safe=":/?#[]@!$&'()*+,;=%~") if u else u


def _fix_refs(o: dict) -> None:
    for r in o.get("external_references") or []:
        if r.get("url"):
            r["url"] = clean_url(r["url"])
        if not r.get("source_name"):
            r["source_name"] = "source"


def _declare_props(o: dict) -> None:
    """Our own top-level properties (x_...) are declared through a toplevel-property-extension,
    as STIX 2.1 recommends for custom properties."""
    if any(k.startswith("x_") and not k.startswith("x_mitre") for k in o):
        o.setdefault("extensions", {})[EXT_PROPS] = {"extension_type": "toplevel-property-extension"}


def sdo(typ: str, key: str, created, **props) -> dict:
    c = ts(created)
    o = {"type": typ, "spec_version": "2.1", "id": props.pop("id", None) or sid(typ, key), "created": c, "modified": c,
         "created_by_ref": PRODUCER, "object_marking_refs": [TLP_CLEAR]}
    o.update({k: v for k, v in props.items() if v not in (None, [], "", {})})
    _fix_refs(o)
    _declare_props(o)
    return o


def rel(rtype: str, src: str, dst: str, key: str, created, **props) -> dict:
    return sdo("relationship", key, created, relationship_type=rtype, source_ref=src, target_ref=dst, **props)


def _rank(o: dict) -> tuple:
    return (o.get("created") or "", json.dumps(o, sort_keys=True, default=str))


class Bundle:
    def __init__(self):
        self.objects: dict[str, dict] = {}
        self.members: set[tuple[str, str]] = set()

    def add(self, collection: str, obj: dict) -> str:
        # Several rows can produce the same id (an organisation posted twice). Keep the earliest, ties broken by
        # content, so the result never depends on the order the database returns rows in (SQLite vs PostgreSQL).
        cur = self.objects.get(obj["id"])
        if cur is None:
            self.objects[obj["id"]] = obj
        elif cur is not obj and _rank(obj) < _rank(cur):
            self.objects[obj["id"]] = obj
        self.members.add((collection, obj["id"]))
        return obj["id"]


def location(b: Bundle, a2: str, names: dict[str, str]) -> str:
    return b.add("reference", sdo("location", f"location|{a2}", EPOCH, name=names.get(a2, a2), country=a2))


def vulnerability(b: Bundle, coll: str, cve: str, kev: Vulnerability | None) -> str:
    o = sdo("vulnerability", f"vuln|{cve}", kev.kev_added if kev and kev.kev_added else EPOCH, name=cve,
            description=(kev.name if kev else None),
            external_references=[{"source_name": "cve", "external_id": cve},
                                 {"source_name": "nvd", "url": f"https://nvd.nist.gov/vuln/detail/{cve}"}])
    if kev:
        o["x_kev_date_added"] = kev.kev_added
        o["x_kev_known_ransomware_use"] = kev.kev_ransomware
        o["x_vendor_project"], o["x_product"] = kev.vendor, kev.product
    return b.add(coll, o)


def tool_obj(b: Bundle, coll: str, name: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return b.add(coll, sdo("tool", f"tool|{key}", EPOCH, name=name))


INDICATOR_PATTERN = {
    "sha256": "[file:hashes.'SHA-256' = '{v}']", "sha1": "[file:hashes.'SHA-1' = '{v}']", "md5": "[file:hashes.MD5 = '{v}']",
    "domain": "[domain-name:value = '{v}']", "ipv4": "[ipv4-addr:value = '{v}']", "ipv6": "[ipv6-addr:value = '{v}']",
    "url": "[url:value = '{v}']", "email": "[email-addr:value = '{v}']", "filename": "[file:name = '{v}']",
}


def pattern_for(t: str, v: str) -> str:
    return INDICATOR_PATTERN[t].format(v=v.replace("\\", "\\\\").replace("'", "\\'"))


def wallet_sco(chain: str, address: str) -> dict:
    return {"type": "cryptocurrency-wallet", "spec_version": "2.1",
            "id": sco_id("cryptocurrency-wallet", {"address": address, "chain": chain}),
            "address": address, "chain": chain, "object_marking_refs": [TLP_CLEAR],
            "extensions": {EXT_WALLET: {"extension_type": "new-sco"}}}


EXT_WALLET = sid("extension-definition", "ext|cryptocurrency-wallet")
EXT_TX = sid("extension-definition", "ext|cryptocurrency-transaction")
EXT_PROPS = sid("extension-definition", "ext|cdash-properties")
# STIX 2.1 predefined TLP 1.0 markings (spec section 7.2.1.4); STIX 2.0 bundles carry their own copies
TLP1 = {"white": "marking-definition--613f2e26-407d-48c7-9eca-b8e91df99dc9",
        "green": "marking-definition--34098fce-860f-48ae-8e50-ebd3cc5e41da",
        "amber": "marking-definition--f88d31f6-486f-44da-b317-01333bde0b82",
        "red": "marking-definition--5e57c739-391a-4eb3-b6be-7d15ca92d5ed"}


TOPLEVEL_PROPS = ["x_actor_id", "x_actor_kind", "x_converted_from_spec", "x_delisted", "x_kev_date_added",
                  "x_kev_known_ransomware_use", "x_name_kind", "x_product", "x_published_by_group", "x_source",
                  "x_vendor_project"]


def reference_objects(b: Bundle) -> None:
    b.add("reference", {"type": "identity", "spec_version": "2.1", "id": PRODUCER, "created": EPOCH, "modified": EPOCH,
                        "name": "Cybercrime Visualization Platform (research)", "identity_class": "system",
                        "description": "Standardizes open ransomware and cybercrime data to STIX 2.1."})
    b.add("reference", {"type": "marking-definition", "spec_version": "2.1", "id": TLP_CLEAR,
                        "created": "2022-10-01T00:00:00.000Z", "name": "TLP:CLEAR",
                        "extensions": {TLP_EXT: {"extension_type": "property-extension", "tlp_2_0": "clear"}}})
    for ext_id, name, desc, kind in (
            (EXT_WALLET, "cryptocurrency-wallet", "A cryptocurrency address (chain + address).", "new-sco"),
            (EXT_TX, "cryptocurrency-transaction", "A confirmed payment into a wallet: txid, time, amount, to_ref.", "new-sco"),
            (EXT_PROPS, "cdash-properties", "This platform's top-level properties (x_source, x_kev_*, x_actor_*, "
             "x_name_kind, x_published_by_group, x_delisted, x_converted_from_spec).", "toplevel-property-extension")):
        ext = {"type": "extension-definition", "spec_version": "2.1", "id": ext_id, "created": EPOCH,
               "modified": EPOCH, "created_by_ref": PRODUCER, "name": name, "description": desc,
               "schema": SCHEMA_BASE + f"{name}.json", "version": "1.0.0", "extension_types": [kind]}
        if kind == "toplevel-property-extension":
            ext["extension_properties"] = TOPLEVEL_PROPS
        b.add("reference", ext)


# ------------------------------------------------------------------ STIX 2.0 -> 2.1
def upgrade_20(o: dict) -> dict | None:
    t = o.get("type")
    if t in ("observed-data", "bundle"):
        return None
    if t == "marking-definition" and o.get("definition_type") == "tlp":
        return None                      # replaced by the STIX 2.1 predefined TLP marking (see remap_markings)
    o = dict(o)
    o["spec_version"] = "2.1"
    labels = [l for l in o.get("labels", []) if isinstance(l, str)]
    if t == "indicator":
        o["pattern_type"] = "stix"
        o.setdefault("valid_from", o.get("created"))
        types = [l for l in labels if l in ("malicious-activity", "anomalous-activity", "attribution", "benign",
                                            "compromised", "unknown")]
        if types:
            o["indicator_types"] = types
        if not o.get("name"):
            m = re.search(r"=\s*'((?:[^'\\]|\\.)*)'", o.get("pattern", ""))
            o["name"] = (m.group(1) if m else o["id"])[:250]
    if t == "report":
        o["report_types"] = ["threat-report"]
        o.setdefault("published", o.get("created"))
    if t == "malware":
        o.setdefault("is_family", True)
    for k in o.get("kill_chain_phases") or []:
        k["kill_chain_name"] = re.sub(r"[\s_]+", "-", k.get("kill_chain_name", "").strip().lower())
        k["phase_name"] = re.sub(r"[\s_]+", "-", k.get("phase_name", "").strip().lower())
    if labels:
        o["labels"] = [l.strip()[:200] for l in labels if l.strip()]
    else:
        o.pop("labels", None)
    o["x_converted_from_spec"] = "2.0"
    _fix_refs(o)
    _declare_props(o)
    return o


def remap_markings(objs_raw: list[dict], objs: list[dict]) -> None:
    """Point refs to a bundle's own STIX 2.0 TLP marking objects at the 2.1 predefined ones."""
    tlp = {m["id"]: TLP1.get(str((m.get("definition") or {}).get("tlp", "")).lower())
           for m in objs_raw if m.get("type") == "marking-definition" and m.get("definition_type") == "tlp"}
    for o in objs:
        if o.get("object_marking_refs"):
            o["object_marking_refs"] = sorted({tlp.get(r) or r for r in o["object_marking_refs"] if tlp.get(r, r)})


# ------------------------------------------------------------------ build
def build(s: Session) -> Bundle:
    b = Bundle()
    reference_objects(b)
    country_names = {c["a2"]: c["name"] for c in json.loads((__import__("pathlib").Path(__file__).parent / "data" / "countries.json").read_text(encoding="utf-8"))}
    kev = {v.cve: v for v in s.scalars(select(Vulnerability))}
    src_by_id = {x.id: x for x in s.scalars(select(Source))}
    src_by_name = {x.name: x for x in src_by_id.values()}

    # ---- leak-site claims, one collection per crawler
    for src_name, coll in (("ransomwatch", "leak-ransomwatch"), ("threatcluster", "leak-threatcluster"),
                           ("ransomlook", "leak-ransomlook"), ("ransomwarelive", "leak-ransomwarelive")):
        src = src_by_name.get(src_name)
        if not src:
            continue
        ref = [{"source_name": src.title or src_name, "url": src.base_url}] if src.base_url else []
        rows = s.execute(select(Victim, Group.slug).join(Group, Group.id == Victim.group_id)
                         .join(Sighting, Sighting.victim_id == Victim.id).where(Sighting.source_id == src.id)
                         .order_by(Victim.discovered, Victim.id)).all()
        span: dict[str, list] = defaultdict(list)
        for v, slug in rows:
            span[slug].append(v.discovered)
        iset = {}
        for slug, ds in span.items():
            iset[slug] = b.add(coll, sdo("intrusion-set", f"{src_name}|group|{slug}", min(ds), name=slug,
                                         description=f"Ransomware leak site '{slug}', as tracked by {src.title or src_name}.",
                                         first_seen=ts(min(ds)), last_seen=ts(max(ds)), external_references=ref,
                                         x_source=src_name))
        for v, slug in rows:
            ikey = f"{src_name}|org|{slug}|{v.norm_title}"
            ident = sdo("identity", ikey, v.discovered, name=v.title[:250], identity_class="organization",
                        sectors=[v.sector] if v.sector else None, x_name_kind=v.title_kind, x_source=src_name)
            iid = b.add(coll, ident)
            if v.country:
                lid = location(b, v.country, country_names)
                b.add(coll, rel("located-at", iid, lid, f"{ikey}|located-at|{v.country}", v.discovered))
            r = rel("targets", iset[slug], iid, f"{src_name}|claim|{v.id}", v.discovered,
                    description=f"Listed as a victim on the {slug} leak site.", start_time=ts(v.discovered),
                    external_references=ref, x_source=src_name)
            if v.published:
                r["x_published_by_group"] = v.published
            if v.delisted:
                r["x_delisted"] = True
            b.add(coll, r)

    # ---- news incidents and web text: a report per document + what the text names
    text_sources = [(src_by_name.get("threatcluster-incidents"), "incidents-threatcluster", "incidents")] + \
        [(src_by_name.get(n), "web-text", "web") for n in ("web-news", "web-research", "web-social", "web-linkedin")]
    for inc, coll, prefix in text_sources:
        if not inc:
            continue
        ext = defaultdict(list)
        for e in s.scalars(select(Extraction).join(Document, Document.id == Extraction.document_id)
                           .where(Document.source_id == inc.id, Extraction.valid.is_(True))):
            ext[e.document_id].append(e)
        for d in s.scalars(select(Document).where(Document.source_id == inc.id)):
            refs = []
            for e in ext.get(d.id, []):
                if e.kind == "actor":
                    refs.append(b.add(coll, sdo("intrusion-set", f"incidents|mention|{e.value.lower()}",
                                                EPOCH, name=e.value, x_source="threatcluster-incidents",
                                                description="Name used for an actor in incident reports.")))
                elif e.kind == "cve":
                    refs.append(vulnerability(b, coll, e.norm, kev.get(e.norm)))
                elif e.kind == "country":
                    refs.append(location(b, e.norm, country_names))
                elif e.kind == "btc":
                    refs.append(b.add("wallets", wallet_sco("btc", e.norm)))
            refs = sorted(set(refs))
            if not refs:
                continue
            m = d.meta or {}
            web = prefix == "web"
            b.add(coll, sdo(
                "report", f"{prefix}|{d.source_key}", d.published, name=d.title,
                description=(d.body or "")[:600] if web else d.body,
                published=ts(d.published), report_types=["threat-report"], object_refs=refs,
                labels=(m.get("categories") or None) if web else None,
                external_references=[{"source_name": (m.get("outlet") if web else "ThreatCluster") or inc.name, "url": d.url}] if d.url else None,
                x_source=inc.name))

    # ---- IoC reports
    for src_name, coll in (("talos-iocs", "iocs-talos"), ("unit42-iocs", "iocs-unit42")):
        d = RAW_DIR / src_name
        if not (d / "SOURCE.json").exists():
            continue
        for f in json.loads((d / "SOURCE.json").read_text(encoding="utf-8"))["files"]:
            raw_objs = json.loads((d / f["path"]).read_text(encoding="utf-8")).get("objects", [])
            objs = [o for o in (upgrade_20(o) for o in raw_objs) if o]
            remap_markings(raw_objs, objs)
            keep = {o["id"] for o in objs}
            for o in objs:
                if o["type"] == "report":
                    o["object_refs"] = [r for r in o.get("object_refs", []) if r in keep] or [o.get("created_by_ref") or PRODUCER]
                if o["type"] in ("identity",):
                    b.add(coll, o)
                else:
                    o.setdefault("object_marking_refs", [TLP_CLEAR])
                    b.add(coll, o)
    eset = src_by_name.get("eset-iocs")
    if eset:
        for r in s.scalars(select(Report).where(Report.source_id == eset.id)):
            refs = []
            for ind in s.scalars(select(Indicator).where(Indicator.report_id == r.id)):
                if ind.type not in INDICATOR_PATTERN:
                    continue
                o = sdo("indicator", f"eset|{r.stix_id}|{ind.type}|{ind.value}", r.published, name=ind.value,
                        description=ind.context, pattern=pattern_for(ind.type, ind.value), pattern_type="stix",
                        valid_from=ts(ind.first_seen or r.published), indicator_types=["malicious-activity"])
                refs.append(b.add("iocs-eset", o))
            b.add("iocs-eset", sdo("report", r.stix_id, r.published, id=r.stix_id, name=r.name, published=ts(r.published),
                                   report_types=["threat-report"], object_refs=sorted(set(refs)) or [PRODUCER],
                                   external_references=[{"source_name": "ESET", "url": r.url}]))

    # ---- ATT&CK: native STIX 2.1, as published
    f = RAW_DIR / "mitre-attack" / "enterprise-attack.ransomware-subset.json"
    if f.exists():
        for o in json.loads(f.read_text(encoding="utf-8"))["objects"]:
            b.add("attack-enterprise", o)

    # ---- MISP families that resolution attached to an actor
    misp = src_by_name.get("misp-galaxy")
    if misp:
        for r in s.scalars(select(ActorRecord).where(ActorRecord.source_id == misp.id, ActorRecord.actor_id.is_not(None))):
            mid = b.add("misp-ransomware", sdo("malware", f"misp|{r.source_key}", EPOCH, name=r.name, is_family=True,
                                               malware_types=["ransomware"], aliases=r.aliases or None,
                                               description=r.description or None,
                                               external_references=[{"source_name": "misp-galaxy", "external_id": r.source_key,
                                                                     **({"url": r.url} if r.url else {})}]))
            r.stix_id = mid
        for w in s.scalars(select(Wallet).where(Wallet.source_id == misp.id)):
            wid = b.add("wallets", wallet_sco(w.chain, w.address))
            fam = s.scalar(select(ActorRecord).where(ActorRecord.source_id == misp.id, ActorRecord.name == w.family_raw))
            if fam and fam.stix_id:
                b.add("misp-ransomware", rel("related-to", fam.stix_id, wid, f"misp|wallet|{w.address}", w.first_seen,
                                             description="Payment address quoted in a ransom note."))

    # ---- tool / vulnerability matrices
    for src_name, coll in (("ransomware-tool-matrix", "tool-matrix"), ("ransomware-vuln-matrix", "vuln-matrix")):
        src = src_by_name.get(src_name)
        if not src:
            continue
        for r in s.scalars(select(ActorRecord).where(ActorRecord.source_id == src.id)):
            iid = b.add(coll, sdo("intrusion-set", f"{src_name}|{r.source_key}", EPOCH, name=r.name,
                                  external_references=[{"source_name": src.title, "url": r.url}]))
            r.stix_id = iid
            for fct in s.scalars(select(ActorFact).where(ActorFact.record_id == r.id)):
                ref = [{"source_name": "report", "url": fct.ref_url}] if fct.ref_url else None
                if fct.fact == "tool":
                    tid = tool_obj(b, coll, fct.value)
                    b.add(coll, rel("uses", iid, tid, f"{src_name}|{r.source_key}|tool|{fct.value}", fct.ref_date or EPOCH,
                                    description=f"Observed in intrusions ({fct.category}).", external_references=ref))
                elif fct.fact == "cve":
                    vid = vulnerability(b, coll, fct.value, kev.get(fct.value))
                    b.add(coll, rel("targets", iid, vid, f"{src_name}|{r.source_key}|cve|{fct.value}", EPOCH,
                                    description=f"Exploited for access ({fct.category} {fct.label}).", external_references=ref))

    # ---- KEV: CVEs CISA has seen exploited in ransomware campaigns, plus any already referenced
    for v in kev.values():
        if v.kev_ransomware == "Known" or sid("vulnerability", f"vuln|{v.cve}") in b.objects:
            vulnerability(b, "cisa-kev", v.cve, v)

    # ---- wallets and payments
    for w in s.scalars(select(Wallet)):
        b.add("wallets", wallet_sco(w.chain, w.address))
    for t in s.scalars(select(WalletTx)):
        wid = wallet_sco(t.chain, t.address)["id"]
        b.add("wallets", {"type": "cryptocurrency-transaction", "spec_version": "2.1",
                          "id": sco_id("cryptocurrency-transaction", {"chain": t.chain, "txid": t.txid, "to": t.address}),
                          "chain": t.chain, "txid": t.txid, "time": ts(t.time), "amount": t.amount,
                          **({"amount_usd": round(t.usd, 2)} if t.usd is not None else {}), "to_ref": wid,
                          "object_marking_refs": [TLP_CLEAR], "extensions": {EXT_TX: {"extension_type": "new-sco"}}})

    _resolved(s, b)
    return b


def _resolved(s: Session, b: Bundle) -> None:
    """Canonical intrusion-set per resolved ransomware actor, linked to every source object for it."""
    actors = {a.id: a for a in s.scalars(select(Actor))}
    span = {aid: (lo, hi) for aid, lo, hi in s.execute(
        select(Victim.actor_id, __import__("sqlalchemy").func.min(Victim.discovered),
               __import__("sqlalchemy").func.max(Victim.discovered)).group_by(Victim.actor_id))}
    canon = {}
    for a in actors.values():
        if a.kind not in ("ransomware", "threat-group"):
            continue
        lo, hi = span.get(a.id, (None, None))
        o = sdo("intrusion-set", f"actor|{a.id}", EPOCH, name=a.name, aliases=[x for x in (a.aliases or []) if x != a.name][:40],
                first_seen=ts(lo) if lo else None, last_seen=ts(hi) if hi else None,
                description=f"Canonical actor resolved from {len(a.aliases or [])} names across sources.",
                x_actor_id=a.id, x_actor_kind=a.kind)
        canon[a.id] = b.add("resolved", o)
    conf_of = {}
    for l in s.scalars(select(ErLink).where(ErLink.kind == "actor")):
        for side in (l.a, l.b):
            conf_of[side] = max(conf_of.get(side, 0), l.confidence)
    src_name = dict(s.execute(select(Source.id, Source.name)).all())
    leak_coll = {"ransomwatch": "ransomwatch", "threatcluster": "threatcluster", "ransomlook": "ransomlook",
                 "ransomwarelive": "ransomwarelive"}
    for r in s.scalars(select(ActorRecord).where(ActorRecord.actor_id.is_not(None))):
        cid = canon.get(r.actor_id)
        if not cid:
            continue
        sname = src_name.get(r.source_id)
        member = r.stix_id
        if r.record_kind == "leak-site" and sname in leak_coll:
            member = sid("intrusion-set", f"{sname}|group|{r.source_key}")
        if not member or member not in b.objects:
            continue
        conf = conf_of.get(f"rec:{r.id}", 90)
        mtype = member.split("--")[0]
        rtype = "duplicate-of" if mtype == "intrusion-set" else "uses"
        b.add("resolved", rel(rtype, member if rtype == "duplicate-of" else cid, cid if rtype == "duplicate-of" else member,
                              f"resolved|{sname}|{r.record_kind}|{r.source_key}|{r.actor_id}", EPOCH, confidence=conf,
                              description=("Same actor (entity resolution)." if rtype == "duplicate-of"
                                           else "The operation behind this ransomware (entity resolution).")))
    # names used in news -> canonical
    for l in s.scalars(select(ErLink).where(ErLink.kind == "actor-mention")):
        mid = sid("intrusion-set", f"incidents|mention|{l.a_label.lower()}")
        if mid in b.objects and l.b in canon:
            b.add("resolved", rel("duplicate-of", mid, canon[l.b], f"resolved|mention|{l.a_label.lower()}", EPOCH,
                                  confidence=l.confidence, description="Name used in reports (entity resolution)."))
    # derived: indicator -> actor
    reps = {r.id: r for r in s.scalars(select(Report))}
    from .extract import report_actors
    about = report_actors(s)
    for ind in s.scalars(select(Indicator)):
        aid = ind.context_actor or (about.get(ind.report_id)[0] if len(about.get(ind.report_id) or []) == 1 else None)
        if not aid or aid not in canon:
            continue
        rep = reps[ind.report_id]
        iid = ind.stix_id if ind.stix_id and ind.stix_id in b.objects else sid(
            "indicator", f"eset|{rep.stix_id}|{ind.type}|{ind.value}")
        if iid not in b.objects:
            continue
        conf = 80 if ind.context_actor else 60
        b.add("derived", rel("indicates", iid, canon[aid], f"derived|{iid}|{aid}", ind.first_seen or rep.published,
                             confidence=conf, description=("The report labels this indicator as this actor's."
                                                           if ind.context_actor else "From a report about this actor.")))
    for w in s.scalars(select(Wallet).where(Wallet.actor_id.is_not(None))):
        if w.actor_id in canon:
            wid = wallet_sco(w.chain, w.address)["id"]
            b.add("derived", rel("related-to", canon[w.actor_id], wid, f"derived|wallet|{w.chain}|{w.address}|{w.actor_id}",
                                 w.first_seen, confidence=70, description="Payment address attributed to this actor."))


def _zdict() -> bytes:
    """Preset zlib dictionary: the keys and values almost every object repeats. Small JSON objects
    compress ~3x better with it. Format byte 0x01 marks bodies packed with this exact dictionary,
    so it must never change; a new dictionary needs a new format byte."""
    parts = [
        '"external_references":[{"source_name":"RansomWatch archive","url":"https://github.com/joshhighet/ransomwatch"}]',
        '"external_references":[{"source_name":"ThreatCluster leak-site victims","url":"https://threatcluster.io/datasets"}]',
        '"external_references":[{"source_name":"RansomLook","url":"https://www.ransomlook.io"}]',
        '{"type":"location","spec_version":"2.1","id":"location--","country":"',
        '"identity_class":"organization","sectors":["manufacturing"],"x_name_kind":"org","x_source":"threatcluster"',
        '"description":"Listed as a victim on the ',' leak site.","start_time":"',
        '"relationship_type":"located-at","source_ref":"identity--","target_ref":"location--',
        '"relationship_type":"targets","source_ref":"intrusion-set--","target_ref":"identity--',
        '{"type":"relationship","spec_version":"2.1","id":"relationship--',
        '{"type":"identity","spec_version":"2.1","id":"identity--',
        '"x_source":"ransomwatch","extensions":{"' + EXT_PROPS + '":{"extension_type":"toplevel-property-extension"}}}',
        '"created_by_ref":"' + PRODUCER + '","object_marking_refs":["' + TLP_CLEAR + '"],',
        '.000Z","modified":"', 'T00:00:00.000Z","created":"2025-', '2024-', '2026-',
    ]
    return "".join(parts).encode()


ZDICT = None


def pack(o: dict) -> bytes:
    global ZDICT
    ZDICT = ZDICT or _zdict()
    c = zlib.compressobj(9, zdict=ZDICT)
    return b"\x01" + c.compress(json.dumps(o, separators=(",", ":")).encode()) + c.flush()


def unpack(b: bytes) -> dict:
    global ZDICT
    if b[:1] == b"\x01":
        ZDICT = ZDICT or _zdict()
        d = zlib.decompressobj(zdict=ZDICT)
        return json.loads(d.decompress(b[1:]) + d.flush())
    return json.loads(zlib.decompress(b))


def _content_hash(o: dict) -> str:
    c = {k: v for k, v in o.items() if k not in ("modified",)}
    return hashlib.sha256(json.dumps(c, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def save(s: Session, b: Bundle) -> dict:
    """Upsert with versioning: unchanged objects keep their modified/added times."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    old = {i: (h, m, a) for i, h, m, a in s.execute(select(StixObject.id, StixObject.sha256, StixObject.modified, StixObject.added))}
    new_rows, changed, unchanged = [], 0, 0
    upd = []
    for oid, o in b.objects.items():
        h = _content_hash(o)
        if oid in old and old[oid][0] == h:
            unchanged += 1
            continue
        if oid in old:
            changed += 1
            if "modified" in o:
                o["modified"] = max(now, o.get("created", now))
            upd.append({"id": oid, "type": o["type"], "modified": o.get("modified", now), "added": now, "sha256": h,
                        "body": pack(o)})
        else:
            new_rows.append({"id": oid, "type": o["type"], "modified": o.get("modified", o.get("created", now)), "added": now,
                             "sha256": h, "body": pack(o)})
    gone = set(old) - set(b.objects)
    if gone:
        ids = list(gone)
        for i in range(0, len(ids), 500):
            s.execute(delete(StixObject).where(StixObject.id.in_(ids[i:i + 500])))
    if upd:
        s.bulk_update_mappings(StixObject, upd)
    if new_rows:
        s.bulk_insert_mappings(StixObject, new_rows)
    s.execute(delete(StixMember))
    s.bulk_insert_mappings(StixMember, [{"collection": c, "object_id": i} for c, i in sorted(b.members)])
    s.commit()
    by_coll = defaultdict(int)
    for c, _ in b.members:
        by_coll[c] += 1
    return {"objects": len(b.objects), "new": len(new_rows), "changed": changed, "unchanged": unchanged,
            "removed": len(gone), "by_collection": dict(by_coll)}
