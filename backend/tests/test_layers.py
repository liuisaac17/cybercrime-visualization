"""Tests for the four layers added on top of the leak-site pipeline: address validation, text
extraction, entity resolution, STIX 2.1 packing, the knowledge graph (SQL vs Cypher parity), the live
adapters (with recorded responses, no network) and an API/TAXII smoke test on the bundled database."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import cryptoaddr, graph as kg, live, resolve, stix_layer
from app.extract import Gazetteer, extract, find_patterns
from app.models import Actor, ActorFact, ActorRecord, Base, ErLink, KgEdge, KgNode, Source, Wallet, WalletTx
from app.sources import EsploraLedger, RansomwhereExport

BUNDLED = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"


@pytest.fixture
def s():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as ses:
        yield ses


# ------------------------------------------------------------------ cryptocurrency addresses
def _bech32(hrp: str, witver: int, prog: bytes) -> str:
    """Reference Bech32 encoder (BIP-173) so the test makes its own valid address."""
    cs = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
    acc = bits = 0
    data = [witver]
    for b in prog:
        acc = (acc << 8) | b; bits += 8
        while bits >= 5:
            bits -= 5; data.append((acc >> bits) & 31)
    if bits:
        data.append((acc << (5 - bits)) & 31)
    gen = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3]

    def polymod(v):
        chk = 1
        for x in v:
            top = chk >> 25
            chk = (chk & 0x1ffffff) << 5 ^ x
            for i in range(5):
                chk ^= gen[i] if (top >> i) & 1 else 0
        return chk
    exp = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    pm = polymod(exp + data + [0] * 6) ^ 1
    return hrp + "1" + "".join(cs[d] for d in data + [(pm >> 5 * (5 - i)) & 31 for i in range(6)])


def test_bitcoin_addresses_are_checksummed():
    good = _bech32("bc", 0, hashlib.sha256(b"test wallet").digest()[:20])
    assert cryptoaddr.classify(good) == ("btc", True, None)
    assert cryptoaddr.classify(good[:-1] + ("q" if good[-1] != "q" else "p"))[1] is False      # one typo
    assert cryptoaddr.classify("1BoatSLRHtKNngkdXEeobR76b53LETtpyT") == ("btc", True, None)
    assert cryptoaddr.classify("1BoatSLRHtKNngkdXEeobR76b53LETtpyU")[1] is False
    assert cryptoaddr.classify("3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy")[2] == "BIP-13 example address"


def test_ethereum_eip55():
    assert cryptoaddr.classify("0x52908400098527886E0F7030069857D2E4169EE7")[1] is True
    assert cryptoaddr.classify("0x52908400098527886e0f7030069857d2e4169ee7")[1] is True      # all lower: no checksum
    assert cryptoaddr.classify("0x52908400098527886E0F7030069857D2E4169Ee7")[1] is False     # wrong casing
    assert cryptoaddr.keccak256(b"").hex() == "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"


# ------------------------------------------------------------------ text extraction
def test_extraction_finds_entities_and_rejects_bad_ones():
    gaz = Gazetteer({"LockBit": "actor:lockbit3", "Akira": "actor:akira", "Play": "actor:play"})
    text = ("Akira ransomware hit a firm in Germany via CVE-2024-40766 and demanded $2.5 million to "
            "1BoatSLRHtKNngkdXEeobR76b53LETtpyT; the docs example 3J98t1WpEZ73CNmQviecrnyiWrnqRhWNLy was also quoted. "
            "Kids like to play outside. C2 at hxxp://evil[.]example[.]com and 45.9.148[.]10.")
    hits = extract(text, gaz)
    kinds = {(h.kind, h.norm) for h in hits if h.valid}
    assert ("actor", "actor:akira") in kinds
    assert ("actor", "actor:play") not in kinds                     # lower-case common word is not the group
    assert any(k == "cve" and v == "CVE-2024-40766" for k, v in kinds)
    assert any(h.kind == "btc" and not h.valid for h in hits)     # the example address is found but rejected
    assert any(h.kind == "btc" and h.valid for h in hits)
    assert ("url", "http://evil.example.com") in kinds            # defanged URL is re-fanged whole
    assert any(h.kind == "money" for h in hits)
    assert any(h.kind == "country" and h.norm == "DE" for h in hits)
    pats = {h.kind for h in find_patterns(text)}
    assert {"domain", "ipv4"} <= pats


# ------------------------------------------------------------------ entity resolution
def _src(s, name):
    x = Source(name=name, kind="archive", title=name)
    s.add(x); s.flush()
    return x.id


def _rec(s, src, kind, key, name, aliases=None):
    r = ActorRecord(source_id=src, source_key=key, record_kind=kind, name=name, aliases=aliases)
    s.add(r); s.flush()
    return r


def test_resolution_merges_sources_keeps_variants_and_blocks_bad_merges(s):
    rw, tc, att, misp, mx = (_src(s, n) for n in ("ransomwatch", "threatcluster", "mitre-attack", "misp-galaxy", "ransomware-tool-matrix"))
    _rec(s, rw, "leak-site", "lockbit3", "lockbit3")
    _rec(s, tc, "leak-site", "lockbit3", "lockbit3")
    _rec(s, att, "attack-malware", "S1199", "LockBit 3.0", ["LockBit Black"])
    _rec(s, rw, "leak-site", "lockbit5", "lockbit5")
    root = _rec(s, mx, "matrix-profile", "LockBit", "LockBit")
    s.add(ActorFact(record_id=root.id, fact="tool", value="Mimikatz", category="Credential Theft"))
    # two different leak sites from the same crawler must never be merged, even if an alias links them
    _rec(s, rw, "leak-site", "quantum", "quantum")
    _rec(s, rw, "leak-site", "quantumlocker", "quantumlocker")
    _rec(s, misp, "misp-family", "Quantum", "Quantum", ["QuantumLocker"])
    s.commit()

    res = resolve.resolve_actors(s)
    resolve.save_actors(s, res)
    lb3 = {r.actor_id for r in s.scalars(select(ActorRecord).where(ActorRecord.name.in_(["lockbit3", "LockBit 3.0"])))}
    assert len(lb3) == 1                                           # three sources, one actor
    a = s.get(Actor, lb3.pop())
    assert a.name == "LockBit 3.0" and a.family == "lockbit"
    assert s.get(Actor, "actor:lockbit5").name == "LockBit 5"      # version kept separate, display name cased
    variants = {(l.a, l.b) for l in s.scalars(select(ErLink).where(ErLink.method == "name-version"))}
    assert (root.actor_id, "actor:lockbit5") in variants           # variants hang off the family-level actor
    q = {r.actor_id for r in s.scalars(select(ActorRecord).where(ActorRecord.name.in_(["quantum", "quantumlocker"])))}
    assert len(q) == 2
    assert any("two different leak sites" in r["why_blocked"] for r in res.review)
    links = list(s.scalars(select(ErLink).where(ErLink.kind == "actor")))
    assert links and all(l.method and l.confidence and l.evidence for l in links)


def test_resolution_is_deterministic(s):
    src = _src(s, "misp-galaxy")
    _rec(s, src, "misp-family", "Ragnar", "Ragnar Locker", ["RagnarLocker", "ragnarlocker", "Ragnar_Locker"])
    s.commit()
    first = resolve.resolve_actors(s).actors
    second = resolve.resolve_actors(s).actors
    assert first == second


# ------------------------------------------------------------------ STIX 2.1
def test_stix_ids_and_storage():
    w1 = stix_layer.wallet_sco("btc", "1BoatSLRHtKNngkdXEeobR76b53LETtpyT")
    w2 = stix_layer.wallet_sco("btc", "1BoatSLRHtKNngkdXEeobR76b53LETtpyT")
    assert w1["id"] == w2["id"] and w1["id"].startswith("cryptocurrency-wallet--")
    body = {"type": "intrusion-set", "spec_version": "2.1", "id": stix_layer.sid("intrusion-set", "x"), "name": "x"}
    assert stix_layer.unpack(stix_layer.pack(body)) == body
    assert stix_layer.pack(body)[:1] == b"\x01"                    # storage format byte must never change


def test_extension_schemas_match_code():
    docs = Path(__file__).resolve().parents[2] / "docs" / "stix-extensions"
    for name in ("cryptocurrency-wallet", "cryptocurrency-transaction", "cdash-properties"):
        sch = json.loads((docs / f"{name}.json").read_text())
        assert sch["title"] == name
    w = json.loads((docs / "cryptocurrency-wallet.json").read_text())
    assert set(w["required"]) <= set(stix_layer.wallet_sco("btc", "1BoatSLRHtKNngkdXEeobR76b53LETtpyT"))


# ------------------------------------------------------------------ knowledge graph: SQL and Cypher agree
def _small_graph(s):
    nodes = [("actor:a", "actor", "Alpha"), ("actor:b", "actor", "Beta"), ("victim:x", "victim", "x.com"),
             ("victim:y", "victim", "y.org"), ("cve:CVE-2024-1", "cve", "CVE-2024-1"), ("tool:mimikatz", "tool", "Mimikatz")]
    for i, k, l in nodes:
        s.add(KgNode(id=i, kind=k, label=l, props={}, stix_ids=[], sha256=i))
    edges = [("actor:a", "CLAIMED", "victim:x", "2024-01-05"), ("actor:b", "CLAIMED", "victim:x", "2024-03-01"),
             ("actor:b", "CLAIMED", "victim:y", "2023-02-01"), ("actor:a", "EXPLOITS", "cve:CVE-2024-1", None),
             ("actor:a", "USES", "tool:mimikatz", None)]
    for a, t, b, d in edges:
        s.add(KgEdge(id=f"{a}|{t}|{b}", src=a, dst=b, type=t, first_seen=d, last_seen=d, weight=1, confidence=90, sources=["t"], sha256=a + b))
    s.commit()


def test_graph_window_and_path_on_sql(s):
    _small_graph(s)
    g = kg.SqlGraph(s)
    nb = kg.neighborhood(g, "actor:b", "2024-01-01", "2024-12-31")
    ids = {n["id"] for n in nb["nodes"]}
    assert "victim:x" in ids and "victim:y" not in ids              # the 2023 claim is outside the window
    p = kg.shortest_path(g, "actor:a", "actor:b")
    assert p["found"] and [n["id"] for n in p["nodes"]] == ["actor:a", "victim:x", "actor:b"]


def test_graph_parity_with_cypher_store(s, tmp_path):
    fdb = pytest.importorskip("redislite.falkordb_client")
    _small_graph(s)
    db = fdb.FalkorDB(str(tmp_path / "kg.db"))
    gr = db.select_graph("kg")
    cg = kg.CypherGraph(lambda q, p=None: gr.query(q, p or {}).result_set)
    cg.ensure_schema("falkordb")
    cg.upsert_nodes([kg._node_dict(n) for n in s.scalars(select(KgNode))])
    cg.upsert_edges([kg._edge_dict(e) for e in s.scalars(select(KgEdge))])
    sql = kg.SqlGraph(s)
    assert sql.counts() == cg.counts()
    for node in ("actor:a", "actor:b", "victim:x"):
        a = kg.neighborhood(sql, node, "2024-01-01", "2024-12-31")
        b = kg.neighborhood(cg, node, "2024-01-01", "2024-12-31")
        assert {n["id"] for n in a["nodes"]} == {n["id"] for n in b["nodes"]}
        assert {e["id"] for e in a["edges"]} == {e["id"] for e in b["edges"]}
    # drift: delete a node in the Cypher store, reconcile notices and sync repairs it
    cg.delete_nodes(["tool:mimikatz"])
    rep = kg.reconcile(s, cg)
    assert rep["requeued_missing"] == 2                           # the node and the edge DETACH DELETE removed
    kg.sync(s, cg)
    assert sql.counts() == cg.counts()


# ------------------------------------------------------------------ live adapters (recorded responses)
def _client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_ransomwhere_and_ledger_adapters(s, monkeypatch):
    monkeypatch.setattr(live, "usd_on", lambda day, ledger=None, unix=None: 50000.0)
    good = "1BoatSLRHtKNngkdXEeobR76b53LETtpyT"
    export = {"result": [
        {"address": good, "blockchain": "bitcoin", "family": "Ryuk", "createdAt": "2021-01-02T00:00:00Z",
         "transactions": [{"hash": "aa" * 32, "time": 1609459200, "amount": 150000000}]},
        {"address": "1BoatSLRHtKNngkdXEeobR76b53LETtpyU", "blockchain": "bitcoin", "family": "Bad", "transactions": []}]}
    rw = RansomwhereExport(client=_client(lambda r: httpx.Response(200, json=export)))
    out = live.pull_ransomwhere(s, rw)
    assert out == {"wallets": 1, "transactions_added": 1, "rejected_addresses": 1}
    assert live.pull_ransomwhere(s, rw)["transactions_added"] == 0       # re-run adds nothing

    def esplora(req):
        if req.url.path.endswith("/txs"):
            return httpx.Response(200, json=[
                {"txid": "bb" * 32, "status": {"confirmed": True, "block_time": 1640995200},
                 "vin": [{"prevout": {"scriptpubkey_address": "1other"}}],
                 "vout": [{"scriptpubkey_address": good, "value": 25000000}]},
                {"txid": "cc" * 32, "status": {"confirmed": True, "block_time": 1641081600},      # wallet spending: not a payment
                 "vin": [{"prevout": {"scriptpubkey_address": good}}], "vout": [{"scriptpubkey_address": "1x", "value": 1}]}])
        return httpx.Response(404)
    led = EsploraLedger(client=_client(esplora), pause_s=0)
    res = live.refresh_ledger(s, led)
    assert res["payments_added"] == 1 and res["errors"] == 0
    tx = s.scalar(select(WalletTx).where(WalletTx.txid == "bb" * 32))
    assert tx.amount == 0.25 and tx.usd == 12500.0
    assert s.scalar(select(Wallet.family_raw).where(Wallet.address == good)) == "Ryuk"


# ------------------------------------------------------------------ API + TAXII on the bundled database
@pytest.fixture(scope="module")
def client():
    if not BUNDLED.exists():
        pytest.skip("db/cti.sqlite not built")
    import os
    os.environ["NEWS_BOOTSTRAP"] = "0"           # read-only: don't upgrade the bundled database during tests
    from fastapi.testclient import TestClient
    from app.api import app
    with TestClient(app) as c:
        yield c


def test_api_smoke(client):
    meta = client.get("/api/meta").json()
    w = {"start": "2024-01-01", "end": "2024-12-31"}
    ov = client.get("/api/overview", params=w).json()
    assert ov["claims"] > 0 and ov["start"] == "2024-01-01"
    assert client.get("/api/overview", params={"start": "2024-12-31", "end": "2024-01-01"}).status_code == 422
    top = client.get("/api/actors/top", params=w).json()
    prof = client.get(f"/api/actors/{top[0]['id']}", params=w).json()
    assert prof["claims"] == top[0]["claims"]
    nb = client.get("/api/graph/neighborhood", params={"id": top[0]["id"], **w}).json()
    assert nb["nodes"] and nb["edges"]
    tl = client.get("/api/timeline", params=w).json()
    assert set(tl["lanes"]) >= {"claims", "news", "kev"}
    assert client.get("/api/sources").status_code == 200 and client.get("/api/resolution").status_code == 200
    assert meta["first"] <= meta["last"]


def test_taxii(client):
    h = {"Accept": "application/taxii+json;version=2.1"}
    assert client.get("/taxii2/", headers=h).status_code == 200
    cols = client.get("/taxii2/cti/collections/", headers=h).json()["collections"]
    kev = next(c for c in cols if c["title"].lower().startswith("cisa"))
    page = client.get(f"/taxii2/cti/collections/{kev['id']}/objects/", params={"limit": 5}, headers=h)
    body = page.json()
    assert page.status_code == 200 and len(body["objects"]) == 5 and body["more"]
    assert all(o["spec_version"] == "2.1" for o in body["objects"])
    assert client.get("/taxii2/", headers={"Accept": "text/html"}).status_code == 406


def test_stix_sample_validates(client):
    validator = pytest.importorskip("stix2validator")
    from sqlalchemy import create_engine as ce
    eng = ce(f"sqlite:///{BUNDLED.as_posix()}")
    from app.models import StixObject
    with Session(eng) as ses:
        sample = []
        for t in ("intrusion-set", "identity", "report", "indicator", "vulnerability", "relationship", "malware",
                  "cryptocurrency-wallet", "extension-definition", "attack-pattern"):
            sample += [stix_layer.unpack(o.body) for o in ses.scalars(select(StixObject).where(StixObject.type == t).limit(15))]
    bundle = {"type": "bundle", "id": "bundle--0d4a3b6c-6d4f-4f0e-9e9b-2b1f6b8f6e10", "objects": sample}
    try:
        r = validator.validate_parsed_json(bundle, validator.ValidationOptions(version="2.1", strict=False))
    except Exception as e:                                   # schemas not installed with the wheel
        pytest.skip(f"stix2-validator not usable: {e}")
    assert r.is_valid, [str(e) for e in r.errors][:5]
