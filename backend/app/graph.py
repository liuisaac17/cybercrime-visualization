"""Layer 3b: knowledge graph.

Built from the resolved records (one node per canonical entity); every node keeps the STIX ids it
was standardized from, so the graph is traceable to layer 2.

Two interchangeable backends behind one small interface (`neighbors`, `nodes`, `search`, `counts`):
  SqlGraph    kg_nodes / kg_edges tables - works everywhere (SQLite on a laptop, PostgreSQL)
  CypherGraph Neo4j through the official driver (docker-compose); the same Cypher also runs on
              FalkorDB, which the tests use as an embedded stand-in
Higher-level queries (neighbourhood, path) are written once, on top of `neighbors`.

Neo4j stays consistent with the SQL tables the same way Elasticsearch does: every change to
kg_nodes/kg_edges is queued in graph_outbox in the same transaction; `sync` applies the queue with
idempotent MERGEs; `reconcile` compares counts per kind/type and node-id sets, and repairs drift.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from typing import Iterable, Protocol

from sqlalchemy import delete, func, or_, select, tuple_
from sqlalchemy.orm import Session

from .redact import redact
from .config import settings
from .models import (Actor, ActorFact, ActorRecord, Document, ErLink, Extraction, GraphOutbox, Indicator, KgEdge,
                     KgNode, Report, Source, Victim, Vulnerability, Wallet, WalletTx)
from .normalize import SECTOR_LABELS
from .resolve import compact
from .stix_layer import sid, wallet_sco

NODE_KINDS = ("actor", "group", "malware", "victim", "country", "sector", "technique", "tool", "cve", "indicator",
              "report", "wallet")
EDGE_TYPES = ("CLAIMED", "LOCATED_IN", "IN_SECTOR", "USES", "EXPLOITS", "INDICATES", "CONTAINS", "ABOUT", "MENTIONS",
              "RECEIVED_AT", "VARIANT_OF")
DATED = {"CLAIMED", "MENTIONS", "ABOUT", "INDICATES", "CONTAINS", "RECEIVED_AT"}
NO_PATH_KINDS = {"country", "sector", "technique"}         # hubs that make every path meaningless


def _h(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


def _d(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d")
    return str(v)[:10]


class Builder:
    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.edges: dict[str, dict] = {}

    def node(self, nid: str, kind: str, label: str, first=None, last=None, stix=None, **props) -> str:
        n = self.nodes.get(nid)
        if not n:
            n = self.nodes[nid] = {"id": nid, "kind": kind, "label": label[:300], "first_seen": None, "last_seen": None,
                                   "props": {}, "stix_ids": []}
        f, l = _d(first), _d(last or first)
        if f and (not n["first_seen"] or f < n["first_seen"]):
            n["first_seen"] = f
        if l and (not n["last_seen"] or l > n["last_seen"]):
            n["last_seen"] = l
        for s in ([stix] if isinstance(stix, str) else (stix or [])):
            if s and s not in n["stix_ids"]:
                n["stix_ids"].append(s)
        n["props"].update({k: v for k, v in props.items() if v is not None})
        return nid

    def edge(self, src: str, typ: str, dst: str, first=None, last=None, weight: int = 1, confidence: int | None = None,
             source: str | None = None) -> None:
        if src not in self.nodes or dst not in self.nodes or src == dst:
            return
        eid = hashlib.sha1(f"{src}|{typ}|{dst}".encode()).hexdigest()
        e = self.edges.get(eid)
        if not e:
            e = self.edges[eid] = {"id": eid, "src": src, "dst": dst, "type": typ, "first_seen": None, "last_seen": None,
                                   "weight": 0, "confidence": confidence, "sources": []}
        e["weight"] += weight
        f, l = _d(first), _d(last or first)
        if f and (not e["first_seen"] or f < e["first_seen"]):
            e["first_seen"] = f
        if l and (not e["last_seen"] or l > e["last_seen"]):
            e["last_seen"] = l
        if confidence is not None:
            e["confidence"] = max(e["confidence"] or 0, confidence)
        if source and source not in e["sources"]:
            e["sources"].append(source)


def build(s: Session) -> Builder:
    g = Builder()
    from .extract import report_actors
    src_name = dict(s.execute(select(Source.id, Source.name)).all())
    countries = {c["a2"]: c for c in json.loads((__import__("pathlib").Path(__file__).parent / "data" / "countries.json")
                                                .read_text(encoding="utf-8"))}

    from .queries import country_name as country_label

    # actors
    kind_map = {"ransomware": "actor", "threat-group": "group", "malware": "malware"}
    actors = {a.id: a for a in s.scalars(select(Actor))}
    recs_by_actor = defaultdict(list)
    for r in s.scalars(select(ActorRecord).where(ActorRecord.actor_id.is_not(None)).order_by(ActorRecord.id)):
        recs_by_actor[r.actor_id].append(r)
    for a in actors.values():
        stix = [sid("intrusion-set", f"actor|{a.id}")] if a.kind != "malware" else []
        stix += [r.stix_id for r in recs_by_actor[a.id] if r.stix_id]
        g.node(a.id, kind_map[a.kind], a.name, stix=stix, aliases=(a.aliases or [])[:30], family=a.family,
               review=a.review, sources=sorted({src_name[r.source_id] for r in recs_by_actor[a.id]}))

    # victims: one node per organisation (or per claim when the name is too generic to merge)
    vrows = s.execute(select(Victim.id, Victim.actor_id, Victim.claim_id, Victim.org_key, Victim.title, Victim.discovered,
                             Victim.country, Victim.sector, Victim.title_kind).order_by(Victim.discovered, Victim.id)).all()
    claims_seen = set()
    for vid, aid, cid, okey, title, disc, ctry, sector, tkind in vrows:
        if aid not in g.nodes:
            g.node(aid, "actor", aid.split(":", 1)[1])
        nid = okey or f"claim:{cid}"
        g.node(nid, "victim", title, disc, disc, country=ctry, sector=sector, name_kind=tkind)
        new_claim = cid not in claims_seen
        claims_seen.add(cid)
        g.edge(aid, "CLAIMED", nid, disc, disc, weight=1 if new_claim else 0, confidence=95)
        if ctry:
            g.node(f"country:{ctry}", "country", country_label(ctry), stix=sid("location", f"location|{ctry}"), code=ctry)
            g.edge(nid, "LOCATED_IN", f"country:{ctry}")
        if sector:
            g.node(f"sector:{sector}", "sector", SECTOR_LABELS.get(sector, sector))
            g.edge(nid, "IN_SECTOR", f"sector:{sector}")
    # facts: techniques, tools, CVEs, malware used
    kev = {v.cve: v for v in s.scalars(select(Vulnerability))}
    attack_malware_actor = {r.source_key: r.actor_id for r in s.scalars(
        select(ActorRecord).where(ActorRecord.record_kind == "attack-malware", ActorRecord.actor_id.is_not(None)))}
    for f, r in s.execute(select(ActorFact, ActorRecord).join(ActorRecord, ActorRecord.id == ActorFact.record_id)
                          .where(ActorRecord.actor_id.is_not(None)).order_by(ActorFact.id)):
        a = r.actor_id
        sname = src_name[r.source_id]
        if f.fact == "technique":
            tid = f"tech:{f.value}"
            g.node(tid, "technique", f"{f.value} {f.label}", tactics=f.category, url=f.ref_url)
            g.edge(a, "USES", tid, confidence=90, source=sname)
        elif f.fact == "tool":
            key = compact(f.value)
            if not key:
                continue
            g.node(f"tool:{key}", "tool", f.value, category=f.category)
            g.edge(a, "USES", f"tool:{key}", f.ref_date, f.ref_date, confidence=80, source=sname)
        elif f.fact == "cve":
            v = kev.get(f.value)
            g.node(f"cve:{f.value}", "cve", f.value, stix=sid("vulnerability", f"vuln|{f.value}"),
                   name=(v.name if v else f.label), vendor=(v.vendor if v else f.category),
                   kev_added=(v.kev_added if v else None), kev_ransomware=(v.kev_ransomware if v else None))
            g.edge(a, "EXPLOITS", f"cve:{f.value}", confidence=80, source=sname)
        elif f.fact == "malware":
            target = attack_malware_actor.get(f.value)
            if target and target != a:
                g.edge(a, "USES", target, confidence=90, source=sname)

    # reports: IoC reports and news; indicators
    about = report_actors(s)
    rep_node = {}                                     # report node ids use the STIX id: stable across reloads
    for r in s.scalars(select(Report).order_by(Report.id)):
        rid = rep_node[r.id] = f"report:{r.stix_id}"
        g.node(rid, "report", r.name, r.published, r.published, stix=r.stix_id, url=r.url, source=src_name[r.source_id],
               report_kind="ioc")
        for a in about.get(r.id, []):
            g.edge(rid, "ABOUT", a, r.published, r.published, confidence=85, source=src_name[r.source_id])
    for ind in s.scalars(select(Indicator).order_by(Indicator.id)):
        rep_nid = rep_node.get(ind.report_id, f"report:{ind.report_id}")
        nid = f"ioc:{ind.type}:{ind.value}"
        g.node(nid, "indicator", ind.value if len(ind.value) <= 64 else ind.value[:61] + "…", ind.first_seen, ind.first_seen,
               stix=ind.stix_id or None, ioc_type=ind.type, value=ind.value, context=ind.context)
        g.edge(rep_nid, "CONTAINS", nid, ind.first_seen, ind.first_seen)
        ab = about.get(ind.report_id) or []
        target = ind.context_actor or (ab[0] if len(ab) == 1 else None)
        if target:
            g.edge(nid, "INDICATES", target, ind.first_seen, ind.first_seen, confidence=80 if ind.context_actor else 60)
        if ind.context:
            for tool_key, tool_nid in _tool_index(g).items():
                if len(tool_key) >= 5 and tool_key in compact(ind.context):
                    g.edge(nid, "INDICATES", tool_nid, ind.first_seen, ind.first_seen, confidence=60)
                    break
    # news incidents and web text (articles, blogs, social and LinkedIn posts): entities the text names
    text_src = dict(s.execute(select(Source.id, Source.name).where(
        or_(Source.name == "threatcluster-incidents", Source.name.like("web-%")))).all())
    if text_src:
        docs = {d.id: d for d in s.scalars(select(Document).where(Document.source_id.in_(list(text_src)),
                                                                  Document.kind != "ioc-report"))}
        rkind = {"incident-report": "news", "news-article": "news", "blog-post": "blog", "social-post": "social",
                 "linkedin-post": "linkedin"}
        for e in s.scalars(select(Extraction).where(Extraction.document_id.in_(list(docs)), Extraction.valid.is_(True),
                                                     Extraction.kind.in_(("actor", "cve", "btc"))).order_by(Extraction.id)):
            d = docs[e.document_id]
            web = d.kind != "incident-report"
            rid = f"news:{d.source_key}" if not web else f"web:{d.source_key}"
            g.node(rid, "report", d.title, d.published, (d.meta or {}).get("last_reported") or d.published,
                   stix=sid("report", f"incidents|{d.source_key}" if not web else f"web|{d.source_key}"), url=d.url,
                   source=text_src[d.source_id], report_kind=rkind.get(d.kind, "news"), outlet=(d.meta or {}).get("outlet"))
            if e.kind == "actor" and e.norm in g.nodes:
                g.edge(rid, "MENTIONS", e.norm, d.published, d.published, confidence=70)
            elif e.kind == "cve":
                v = kev.get(e.norm)
                g.node(f"cve:{e.norm}", "cve", e.norm, stix=sid("vulnerability", f"vuln|{e.norm}"),
                       name=v.name if v else None, kev_added=v.kev_added if v else None,
                       kev_ransomware=v.kev_ransomware if v else None)
                g.edge(rid, "MENTIONS", f"cve:{e.norm}", d.published, d.published, confidence=90)
            elif e.kind == "btc":
                g.node(f"wallet:btc:{e.norm}", "wallet", e.norm, stix=wallet_sco("btc", e.norm)["id"], chain="btc")
                g.edge(rid, "MENTIONS", f"wallet:btc:{e.norm}", d.published, d.published, confidence=90)

    # wallets and payments
    pay = defaultdict(lambda: [None, None, 0, 0.0, 0.0])
    for t in s.scalars(select(WalletTx).order_by(WalletTx.id)):
        p = pay[(t.chain, t.address)]
        d = _d(t.time)
        p[0] = min(filter(None, [p[0], d])) if d else p[0]
        p[1] = max(filter(None, [p[1], d])) if d else p[1]
        p[2] += 1
        p[3] += t.amount or 0
        p[4] += t.usd or 0
    for w in s.scalars(select(Wallet).order_by(Wallet.id)):
        nid = f"wallet:{w.chain}:{w.address}"
        p = pay.get((w.chain, w.address))
        g.node(nid, "wallet", w.address, (p[0] if p else w.first_seen), (p[1] if p else w.first_seen),
               stix=wallet_sco(w.chain, w.address)["id"], chain=w.chain,
               payments=p[2] if p else 0, received=round(p[3], 8) if p else 0, received_usd=round(p[4], 2) if p else 0)
        if w.actor_id and w.actor_id in g.nodes:
            g.edge(w.actor_id, "RECEIVED_AT", nid, p[0] if p else w.first_seen, p[1] if p else w.first_seen,
                   weight=max(1, p[2] if p else 1), confidence=70, source=src_name[w.source_id])

    # variants (lockbit2/lockbit3/lockbit5)
    for l in s.scalars(select(ErLink).where(ErLink.kind == "actor-variant").order_by(ErLink.id)):
        g.edge(l.b, "VARIANT_OF", l.a, confidence=l.confidence)

    # drop malware nodes nothing connects to (ATT&CK software only used by groups we didn't keep)
    degree = Counter()
    for e in g.edges.values():
        degree[e["src"]] += 1
        degree[e["dst"]] += 1
    for nid in [n for n, v in g.nodes.items() if v["kind"] in ("malware", "group") and degree[n] == 0]:
        del g.nodes[nid]
    return g


_TOOL_CACHE: dict[int, dict[str, str]] = {}


def _tool_index(g: Builder) -> dict[str, str]:
    k = id(g)
    if k not in _TOOL_CACHE:
        _TOOL_CACHE.clear()
        _TOOL_CACHE[k] = {nid.split(":", 1)[1]: nid for nid, n in g.nodes.items() if n["kind"] == "tool"}
    return _TOOL_CACHE[k]


def save(s: Session, g: Builder, queue_outbox: bool | None = None) -> dict:
    """Write the graph; queue Neo4j changes (diff against what's stored) if a graph DB is configured."""
    queue = settings.neo4j_uri if queue_outbox is None else queue_outbox
    old_n = dict(s.execute(select(KgNode.id, KgNode.sha256)).all())
    old_e = dict(s.execute(select(KgEdge.id, KgEdge.sha256)).all())
    nrows, erows = [], []
    for n in g.nodes.values():
        n["stix_ids"] = sorted(set(n["stix_ids"]))        # independent of row order (SQLite vs PostgreSQL)
        n["sha256"] = _h(n)
        nrows.append(n)
    for e in g.edges.values():
        e["sources"] = sorted(set(e["sources"]))
        e["sha256"] = _h(e)
        erows.append(e)
    s.execute(delete(KgEdge))
    s.execute(delete(KgNode))
    s.bulk_insert_mappings(KgNode, nrows)
    s.bulk_insert_mappings(KgEdge, erows)
    outbox = []
    if queue:
        new_n = {n["id"]: n["sha256"] for n in nrows}
        new_e = {e["id"]: e["sha256"] for e in erows}
        outbox += [{"entity": "node", "key": k, "op": "upsert"} for k, h in new_n.items() if old_n.get(k) != h]
        outbox += [{"entity": "edge", "key": k, "op": "upsert"} for k, h in new_e.items() if old_e.get(k) != h]
        outbox += [{"entity": "edge", "key": k, "op": "delete"} for k in old_e if k not in new_e]
        outbox += [{"entity": "node", "key": k, "op": "delete"} for k in old_n if k not in new_n]
        s.bulk_insert_mappings(GraphOutbox, outbox)
    s.commit()
    return {"nodes": len(nrows), "edges": len(erows), "queued_for_graph_db": len(outbox),
            "by_kind": dict(Counter(n["kind"] for n in nrows)), "by_type": dict(Counter(e["type"] for e in erows))}


# ===================================================================== query backends
class GraphStore(Protocol):
    name: str
    def neighbors(self, ids: list[str], start: str | None, end: str | None) -> list[dict]: ...
    def nodes(self, ids: Iterable[str]) -> dict[str, dict]: ...
    def search(self, q: str, kinds: list[str] | None, limit: int) -> list[dict]: ...
    def counts(self) -> dict: ...


def _in_window(e: dict, start: str | None, end: str | None) -> bool:
    if e["type"] not in DATED or (not start and not end):
        return True
    f, l = e.get("first_seen"), e.get("last_seen") or e.get("first_seen")
    if not f:
        return True
    return not ((end and f > end) or (start and l < start))


def _node_dict(n: KgNode) -> dict:
    return {"id": n.id, "kind": n.kind, "label": n.label, "first_seen": n.first_seen, "last_seen": n.last_seen,
            "props": n.props or {}, "stix_ids": n.stix_ids or []}


def _edge_dict(e) -> dict:
    return {"id": e.id, "src": e.src, "dst": e.dst, "type": e.type, "first_seen": e.first_seen, "last_seen": e.last_seen,
            "weight": e.weight, "confidence": e.confidence, "sources": e.sources or []}


class SqlGraph:
    name = "sql"

    def __init__(self, s: Session):
        self.s = s

    def neighbors(self, ids, start=None, end=None):
        out = []
        for i in range(0, len(ids), 400):
            chunk = ids[i:i + 400]
            q = select(KgEdge).where(or_(KgEdge.src.in_(chunk), KgEdge.dst.in_(chunk)))
            if start or end:
                q = q.where(or_(KgEdge.type.not_in(DATED), KgEdge.first_seen.is_(None),
                                (KgEdge.first_seen <= (end or "9999")) & (func.coalesce(KgEdge.last_seen, KgEdge.first_seen) >= (start or "0000"))))
            out += [_edge_dict(e) for e in self.s.scalars(q)]
        return out

    def nodes(self, ids):
        ids = list(ids)
        out = {}
        for i in range(0, len(ids), 500):
            for n in self.s.scalars(select(KgNode).where(KgNode.id.in_(ids[i:i + 500]))):
                out[n.id] = _node_dict(n)
        return out

    def search(self, q, kinds=None, limit=20):
        like = f"%{q.lower()}%"
        qq = select(KgNode).where(func.lower(KgNode.label).like(like)).order_by(KgNode.id)
        if kinds:
            qq = qq.where(KgNode.kind.in_(kinds))
        rows = list(self.s.scalars(qq.limit(400)))
        rank = {"actor": 0, "group": 1, "malware": 2, "cve": 3, "tool": 4, "wallet": 5, "indicator": 6, "victim": 7}
        rows.sort(key=lambda n: (n.label.lower() != q.lower(), not n.label.lower().startswith(q.lower()),
                                 rank.get(n.kind, 9), len(n.label), n.id))
        return [_node_dict(n) for n in rows[:limit]]

    def counts(self):
        return {"nodes": dict(self.s.execute(select(KgNode.kind, func.count()).group_by(KgNode.kind)).all()),
                "edges": dict(self.s.execute(select(KgEdge.type, func.count()).group_by(KgEdge.type)).all())}


class CypherGraph:
    """Neo4j (or any Bolt/Cypher store). Queries stick to a portable Cypher subset; the test suite
    runs the same strings on FalkorDB. `run` must return a list of row lists."""
    name = "neo4j"

    def __init__(self, run):
        self.run = run

    @classmethod
    def neo4j(cls, uri: str, user: str, password: str):
        from neo4j import GraphDatabase
        drv = GraphDatabase.driver(uri, auth=(user, password))

        def run(q, params=None):
            with drv.session() as ses:
                return [list(r.values()) for r in ses.run(q, params or {})]
        g = cls(run)
        g.driver = drv
        return g

    N_FIELDS = "n.id, n.kind, n.label, n.first_seen, n.last_seen, n.props, n.stix_ids"

    @staticmethod
    def _node(row) -> dict:
        return {"id": row[0], "kind": row[1], "label": row[2], "first_seen": row[3], "last_seen": row[4],
                "props": json.loads(row[5] or "{}"), "stix_ids": json.loads(row[6] or "[]")}

    def neighbors(self, ids, start=None, end=None):
        rows = self.run(
            "UNWIND $ids AS i MATCH (a:Entity {id: i})-[e]-(b:Entity) "
            "RETURN e.key, startNode(e).id, endNode(e).id, type(e), e.first_seen, e.last_seen, e.weight, e.confidence, e.sources",
            {"ids": list(ids)})
        out, seen = [], set()
        for r in rows:
            if r[0] in seen:
                continue
            seen.add(r[0])
            e = {"id": r[0], "src": r[1], "dst": r[2], "type": r[3], "first_seen": r[4], "last_seen": r[5],
                 "weight": r[6], "confidence": r[7], "sources": json.loads(r[8] or "[]")}
            if _in_window(e, start, end):
                out.append(e)
        return out

    def nodes(self, ids):
        rows = self.run(f"UNWIND $ids AS i MATCH (n:Entity {{id: i}}) RETURN {self.N_FIELDS}", {"ids": list(ids)})
        return {r[0]: self._node(r) for r in rows}

    def search(self, q, kinds=None, limit=20):
        rows = self.run(f"MATCH (n:Entity) WHERE toLower(n.label) CONTAINS $q "
                        f"{'AND n.kind IN $kinds ' if kinds else ''}RETURN {self.N_FIELDS} ORDER BY n.id LIMIT 400",
                        {"q": q.lower(), "kinds": kinds or []})
        res = [self._node(r) for r in rows]
        rank = {"actor": 0, "group": 1, "malware": 2, "cve": 3, "tool": 4, "wallet": 5, "indicator": 6, "victim": 7}
        res.sort(key=lambda n: (n["label"].lower() != q.lower(), not n["label"].lower().startswith(q.lower()),
                                rank.get(n["kind"], 9), len(n["label"]), n["id"]))
        return res[:limit]

    def counts(self):
        nodes = {k: c for k, c in self.run("MATCH (n:Entity) RETURN n.kind, count(n)")}
        edges = {k: c for k, c in self.run("MATCH ()-[e]->() RETURN type(e), count(e)")}
        return {"nodes": nodes, "edges": edges}

    # ---- writes (sync)
    def ensure_schema(self, dialect: str = "neo4j") -> None:
        if dialect == "neo4j":
            self.run("CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (n:Entity) REQUIRE n.id IS UNIQUE")
        else:
            try:
                self.run("CREATE INDEX FOR (n:Entity) ON (n.id)")
            except Exception:
                pass

    def upsert_nodes(self, rows: list[dict]) -> None:
        by_kind = defaultdict(list)
        for n in rows:
            by_kind[n["kind"]].append({"id": n["id"], "kind": n["kind"], "label": n["label"],
                                       "first_seen": n["first_seen"], "last_seen": n["last_seen"],
                                       "props": json.dumps(n["props"] or {}), "stix_ids": json.dumps(n["stix_ids"] or [])})
        for kind, batch in by_kind.items():
            if kind not in NODE_KINDS:
                raise ValueError(kind)
            label = kind.capitalize()
            for i in range(0, len(batch), 2000):
                self.run(f"UNWIND $rows AS r MERGE (n:Entity {{id: r.id}}) SET n:{label}, n.kind = r.kind, n.label = r.label, "
                         "n.first_seen = r.first_seen, n.last_seen = r.last_seen, n.props = r.props, n.stix_ids = r.stix_ids",
                         {"rows": batch[i:i + 2000]})

    def upsert_edges(self, rows: list[dict]) -> None:
        by_type = defaultdict(list)
        for e in rows:
            by_type[e["type"]].append({"key": e["id"], "src": e["src"], "dst": e["dst"], "first_seen": e["first_seen"],
                                       "last_seen": e["last_seen"], "weight": e["weight"], "confidence": e["confidence"],
                                       "sources": json.dumps(e["sources"] or [])})
        for typ, batch in by_type.items():
            if typ not in EDGE_TYPES:
                raise ValueError(typ)
            for i in range(0, len(batch), 2000):
                self.run(f"UNWIND $rows AS r MATCH (a:Entity {{id: r.src}}), (b:Entity {{id: r.dst}}) "
                         f"MERGE (a)-[e:{typ} {{key: r.key}}]->(b) SET e.first_seen = r.first_seen, e.last_seen = r.last_seen, "
                         "e.weight = r.weight, e.confidence = r.confidence, e.sources = r.sources",
                         {"rows": batch[i:i + 2000]})

    def delete_edges(self, keys: list[str]) -> None:
        for i in range(0, len(keys), 2000):
            self.run("UNWIND $keys AS k MATCH ()-[e {key: k}]->() DELETE e", {"keys": keys[i:i + 2000]})

    def delete_nodes(self, ids: list[str]) -> None:
        for i in range(0, len(ids), 2000):
            self.run("UNWIND $ids AS i MATCH (n:Entity {id: i}) DETACH DELETE n", {"ids": ids[i:i + 2000]})

    def node_ids(self, kind: str) -> set[str]:
        return {r[0] for r in self.run("MATCH (n:Entity {kind: $k}) RETURN n.id", {"k": kind})}

    def edge_keys(self, typ: str) -> set[str]:
        if typ not in EDGE_TYPES:
            raise ValueError(typ)
        return {r[0] for r in self.run(f"MATCH ()-[e:{typ}]->() RETURN e.key")}


def sync(s: Session, cg: CypherGraph, batch: int = 20000) -> int:
    """Drain graph_outbox into the Cypher store (idempotent; safe to retry)."""
    done = 0
    while True:
        rows = list(s.scalars(select(GraphOutbox).where(GraphOutbox.processed_at.is_(None)).order_by(GraphOutbox.id).limit(batch)))
        if not rows:
            return done
        try:
            nup = [r.key for r in rows if r.entity == "node" and r.op == "upsert"]
            eup = [r.key for r in rows if r.entity == "edge" and r.op == "upsert"]
            if nup:
                cg.upsert_nodes([_node_dict(n) for n in s.scalars(select(KgNode).where(KgNode.id.in_(nup)))]
                                if len(nup) < 30000 else [_node_dict(n) for n in s.scalars(select(KgNode)) if n.id in set(nup)])
            if eup:
                eset = set(eup)
                cg.upsert_edges([_edge_dict(e) for e in s.scalars(select(KgEdge)) if e.id in eset])
            cg.delete_edges([r.key for r in rows if r.entity == "edge" and r.op == "delete"])
            cg.delete_nodes([r.key for r in rows if r.entity == "node" and r.op == "delete"])
            now = datetime.now(timezone.utc)
            for r in rows:
                r.processed_at, r.attempts = now, r.attempts + 1
        except Exception as e:
            for r in rows:
                r.attempts, r.last_error = r.attempts + 1, redact(repr(e))[:1000]
            s.commit()
            raise
        s.commit()
        done += len(rows)


def reconcile(s: Session, cg: CypherGraph) -> dict:
    """Compare SQL graph and Cypher store per node kind / edge type; queue repairs for any drift."""
    sql = SqlGraph(s).counts()
    other = cg.counts()
    bad_kinds = [k for k in set(sql["nodes"]) | set(other["nodes"]) if sql["nodes"].get(k, 0) != other["nodes"].get(k, 0)]
    bad_types = [t for t in set(sql["edges"]) | set(other["edges"]) if sql["edges"].get(t, 0) != other["edges"].get(t, 0)]
    missing = orphans = 0
    for k in bad_kinds:
        want = set(s.scalars(select(KgNode.id).where(KgNode.kind == k)))
        have = cg.node_ids(k)
        s.bulk_insert_mappings(GraphOutbox, [{"entity": "node", "key": i, "op": "upsert"} for i in want - have])
        s.bulk_insert_mappings(GraphOutbox, [{"entity": "node", "key": i, "op": "delete"} for i in have - want])
        missing += len(want - have)
        orphans += len(have - want)
    for t in bad_types:
        want = set(s.scalars(select(KgEdge.id).where(KgEdge.type == t)))
        have = cg.edge_keys(t)
        s.bulk_insert_mappings(GraphOutbox, [{"entity": "edge", "key": i, "op": "upsert"} for i in want - have])
        s.bulk_insert_mappings(GraphOutbox, [{"entity": "edge", "key": i, "op": "delete"} for i in have - want])
        missing += len(want - have)
        orphans += len(have - want)
    s.commit()
    return {"node_kinds_mismatched": sorted(bad_kinds), "edge_types_mismatched": sorted(bad_types),
            "requeued_missing": missing, "queued_orphan_deletes": orphans,
            "sql_nodes": sum(sql["nodes"].values()), "graph_db_nodes": sum(other["nodes"].values()),
            "sql_edges": sum(sql["edges"].values()), "graph_db_edges": sum(other["edges"].values())}


# ===================================================================== traversal (backend-agnostic)
DEFAULT_CAPS = {"victim": 25, "indicator": 12, "report": 12, "technique": 20, "tool": 20, "cve": 15, "wallet": 10,
                "country": 12, "sector": 10, "actor": 25, "group": 10, "malware": 12}


def neighborhood(gs: GraphStore, node_id: str, start: str | None = None, end: str | None = None,
                 caps: dict | None = None, expand: list[str] | None = None) -> dict:
    """The node, its neighbours (capped per kind, most relevant first) and the edges among them.
    For each capped kind, how many more there are, so the UI can say "and 812 more victims"."""
    caps = {**DEFAULT_CAPS, **(caps or {})}
    centre = [node_id] + list(expand or [])
    edges = gs.neighbors(centre, start, end)
    by_kind: dict[str, list[tuple]] = defaultdict(list)
    nbr_ids = {e["dst"] if e["src"] in centre else e["src"] for e in edges}
    meta = gs.nodes(set(nbr_ids) | set(centre))
    score = defaultdict(lambda: [0, ""])
    for e in edges:
        other = e["dst"] if e["src"] in centre else e["src"]
        sc = score[other]
        sc[0] += e.get("weight") or 1
        sc[1] = max(sc[1], e.get("last_seen") or "")
    for nid in nbr_ids:
        if nid in meta and nid not in centre:
            by_kind[meta[nid]["kind"]].append((score[nid][1], score[nid][0], nid))
    keep, more = set(centre), {}
    for kind, items in by_kind.items():
        # victims/reports/indicators: most recent first; everything else: most connected first
        items.sort(key=(lambda x: (x[0], x[1])) if kind in ("victim", "report", "indicator", "wallet") else (lambda x: (x[1], x[0])),
                   reverse=True)
        cap = caps.get(kind, 15)
        keep.update(i[2] for i in items[:cap])
        if len(items) > cap:
            more[kind] = len(items) - cap
    out_edges = [e for e in edges if e["src"] in keep and e["dst"] in keep]
    return {"center": node_id, "nodes": [meta[i] for i in keep if i in meta], "edges": out_edges, "more": more,
            "totals": {k: len(v) for k, v in by_kind.items()}}


def shortest_path(gs: GraphStore, a: str, b: str, max_hops: int = 5, start=None, end=None,
                  max_frontier: int = 4000) -> dict:
    """Bidirectional BFS. Skips hub kinds (countries, sectors, techniques): "both are in the US" is not
    a connection worth showing. Returns the node path and the edges along it."""
    if a == b:
        return {"found": True, "nodes": list(gs.nodes([a]).values()), "edges": []}
    kinds_cache: dict[str, str] = {}

    def kind(i):
        if i not in kinds_cache:
            kinds_cache.update({k: v["kind"] for k, v in gs.nodes([i]).items()})
        return kinds_cache.get(i)

    prev_a, prev_b = {a: None}, {b: None}
    edge_of: dict[tuple[str, str], dict] = {}
    fa, fb = [a], [b]
    meet = None
    for _ in range(max_hops):
        if not fa or not fb:
            break
        expand_a = len(fa) <= len(fb)
        front, prev, other = (fa, prev_a, prev_b) if expand_a else (fb, prev_b, prev_a)
        nxt = []
        edges = gs.neighbors(front[:max_frontier], start, end)
        nb_ids = {e["dst"] for e in edges} | {e["src"] for e in edges}
        kinds_cache.update({k: v["kind"] for k, v in gs.nodes(nb_ids - set(kinds_cache)).items()})
        for e in edges:
            for x, y in ((e["src"], e["dst"]), (e["dst"], e["src"])):
                if x in prev and y not in prev and x in front:
                    if kinds_cache.get(y) in NO_PATH_KINDS and y != b and y != a:
                        continue
                    prev[y] = x
                    edge_of[(x, y)] = edge_of[(y, x)] = e
                    nxt.append(y)
                    if y in other:
                        meet = y
                        break
            if meet:
                break
        if meet:
            break
        if expand_a:
            fa = nxt
        else:
            fb = nxt
    if not meet:
        return {"found": False, "nodes": [], "edges": []}
    left, x = [], meet
    while x is not None:
        left.append(x)
        x = prev_a[x]
    right, x = [], prev_b[meet]
    while x is not None:
        right.append(x)
        x = prev_b[x]
    path = list(reversed(left)) + right
    nodes = gs.nodes(path)
    return {"found": True, "nodes": [nodes[i] for i in path if i in nodes],
            "edges": [edge_of[(path[i], path[i + 1])] for i in range(len(path) - 1)]}


_neo = {"g": None, "ok": False, "checked": 0.0, "error": None}


def store(s: Session) -> GraphStore:
    """Neo4j when NEO4J_URI is set, reachable and populated; otherwise the SQL tables (same data, same queries).
    One driver is shared by all requests; reachability is re-checked at most once a minute."""
    if settings.neo4j_uri:
        now = time.monotonic()
        if now - _neo["checked"] > 60:
            _neo["checked"] = now
            try:
                if _neo["g"] is None:
                    _neo["g"] = CypherGraph.neo4j(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password)
                _neo["g"].driver.verify_connectivity()
                _neo["ok"] = bool(_neo["g"].run("MATCH (n:Entity) RETURN n.id LIMIT 1"))
                _neo["error"] = None if _neo["ok"] else "Neo4j is empty; run: python -m app.pipeline graph-sync"
            except Exception as e:          # down, wrong password, not started yet
                _neo["ok"], _neo["error"] = False, redact(f"{type(e).__name__}: {e}")[:300]
        if _neo["ok"]:
            return _neo["g"]
    return SqlGraph(s)


def store_status() -> dict:
    return {"configured": bool(settings.neo4j_uri), "connected": _neo["ok"], "error": _neo["error"]}
