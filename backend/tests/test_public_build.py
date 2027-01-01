"""scripts/build_public.py (what a public copy holds) and scripts/verify_public.py (is it the signed one).

The signing keys here are throwaway ones made in tmp_path. The real key is the owner's (docs/public-hosting.md).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import public
from app.models import (Actor, ActorFact, ActorRecord, Base, CryptoHack, Document, Extraction, GraphOutbox, Group, IngestRun,
                        Indicator, KgEdge, KgNode, PipelineRun, RawRecord, Report, SearchOutbox, Source, StixMember,
                        StixObject, StoryCluster, Victim)
from app.stix_layer import _content_hash, pack, unpack
from app.watchlist import WatchTerm

ROOT = Path(__file__).resolve().parents[2]
V3, V2 = "abcdefgh234567" * 4, "abcdefgh23456723"             # made-up addresses: 56 and 16 characters
HOSTS = (V3 + ".onion", V2 + ".onion")
SECRET = "gh" + "p_" + "a1" * 18                              # shaped like a GitHub token, put together at run time
IND = "indicator--11111111-1111-4111-8111-111111111111"
REP = "report--22222222-2222-4222-8222-222222222222"
REL = "relationship--33333333-3333-4333-8333-333333333333"
IDN = "identity--44444444-4444-4444-8444-444444444444"


def _stix(oid: str, **props) -> StixObject:
    o = {"type": oid.split("--")[0], "spec_version": "2.1", "id": oid, "modified": "2026-01-01T00:00:00.000Z", **props}
    return StixObject(id=oid, type=o["type"], modified=o["modified"], added=o["modified"], sha256=_content_hash(o), body=pack(o))


def make_source(path: Path, website: str = "example.org") -> Path:
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    day = datetime(2026, 12, 1, tzinfo=timezone.utc)
    long_body = f"See http://{V3}.onion/x now. " + "word " * 300 + "Acme at the end"
    at = lambda text, part: (text.index(part), text.index(part) + len(part))
    full = "A title\n" + long_body
    with Session(engine) as s:
        src = Source(name="web-news", kind="api", layer="text")
        hacks = Source(name="defillama-hacks", kind="archive", layer="statistics")
        grp = Group(slug="acme", display_name="Acme", meta=json.dumps({"locations": [f"line\n{V2}.onion/index.php"]}))
        s.add_all([src, hacks, grp])
        s.flush()
        s.add(IngestRun(id=1, source_id=src.id, status="ok"))
        s.add(RawRecord(sha256="r" * 64, source_id=src.id, run_id=1, payload={"private": "raw"}))
        s.add(SearchOutbox(entity="victim", entity_id=1, op="upsert"))
        s.add(GraphOutbox(entity="node", key="x", op="upsert"))
        s.add(WatchTerm(term="our-supplier", kind="name", created_at=day))
        s.add(CryptoHack(id="h", date="2026-01-01", name="hack", bridge=False, source_id=hacks.id))
        s.add(PipelineRun(stage="load", status="failed", error="C:/Users/me/x", stats={"a": {"error": "C:/Users/me/x"}, "n": 1}))
        s.add(Actor(id="actor:acme", name="Acme", kind="ransomware", aliases=[]))
        s.add(Victim(fingerprint="f" * 64, group_id=grp.id, title=f"http://{V3}.onion/victim.com/", norm_title="victim.com",
                     title_kind="other", website=website, description="GANG-WRITTEN TEXT", discovered=day,
                     actor_id="actor:acme", claim_id=1))
        s.add(Document(id=1, source_id=src.id, source_key="d1", kind="news-article", title="A title", body=long_body,
                       published="2026-12-01"))
        for eid, part in ((1, "now"), (2, f"{V3}.onion"), (3, "Acme at the end"), (4, "word")):
            start, end = at(full, part)
            s.add(Extraction(id=eid, document_id=1, kind="domain", value=part, norm=part, start=start, end=end))
        s.add(StoryCluster(id="story:1", title="t", summary="word " * 140, lead_doc_id=1))
        s.add(Report(id=1, source_id=src.id, stix_id=REP, name="r"))
        s.add(Indicator(report_id=1, stix_id=IND, type="domain", value=f"{V3}.onion"))
        s.add(Indicator(report_id=1, stix_id="indicator--other", type="domain", value="plain.example"))
        s.add(ActorRecord(id=1, source_id=src.id, source_key=f"{V2}.onion", record_kind="leak-site", name="x"))
        s.add(ActorFact(record_id=1, fact="tool", value="y"))
        node = f"ioc:domain:{V3}.onion"
        s.add(KgNode(id=node, kind="indicator", label=f"{V3}.onion", props={"value": f"{V3}.onion"}, sha256="a"))
        s.add(KgNode(id="actor:acme", kind="actor", label="Acme", props={"site": f"http://{V2}.onion", "note": "tor/onion"},
                     stix_ids=[IND, IDN], sha256="b"))
        s.add(KgEdge(id="e1", src="actor:acme", dst=node, type="USES", sha256="c"))
        s.add(KgEdge(id="e2", src="actor:acme", dst="actor:acme", type="SAME", sha256="d"))
        s.add(_stix(IND, pattern=f"[domain-name:value = '{V3}.onion']"))
        s.add(_stix(REP, object_refs=[IND, IDN], name="report"))
        s.add(_stix(REL, source_ref=IND, target_ref=IDN, relationship_type="indicates"))
        s.add(_stix(IDN, name=f"http://{V3}.onion/victim.com/", description="the word onion, and site.onion, are fine"))
        s.add_all(StixMember(collection="reference", object_id=i) for i in (IND, REP, REL, IDN))
        s.commit()
    engine.dispose()
    c = sqlite3.connect(path)
    assert c.execute("pragma journal_mode=wal").fetchone()[0] == "wal"           # like db/cti.sqlite
    c.close()
    return path


def build(source: Path, out: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "scripts" / "build_public.py"), "--db", str(source), "--out", str(out), *extra],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=110,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8"})


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("build")
    source = make_source(tmp / "cti.sqlite")
    before = source.read_bytes()
    p = build(source, tmp / "out")
    assert p.returncode == 0, p.stdout + p.stderr
    assert source.read_bytes() == before                                          # the source is only read
    return tmp / "out", p.stdout


@pytest.fixture
def db(built):
    c = sqlite3.connect(f"{(built[0] / 'cti-public.sqlite').as_uri()}?mode=ro&immutable=1", uri=True)
    yield c
    c.close()


def test_only_the_three_outputs_of_an_unsigned_build(built):
    out, printed = built
    assert sorted(p.name for p in out.iterdir()) == ["MANIFEST.json", "cti-public.sqlite"]
    assert "NOT SIGNED" in printed and "indicators removed: 1" in printed
    m = json.loads((out / "MANIFEST.json").read_text())
    assert m["name"] == "cti-public.sqlite" and m["size"] == (out / m["name"]).stat().st_size and m["claims"] == 1


def test_private_and_working_data_are_gone(db):
    for table in ("raw_records", "ingest_runs", "graph_outbox", "search_outbox", "watch_terms", "crime_crypto_hacks"):
        assert db.execute(f"select count(*) from {table}").fetchone()[0] == 0, table
    assert db.execute("select count(*) from sources where name = 'defillama-hacks'").fetchone()[0] == 0
    assert db.execute("select description from victims").fetchall() == [(None,)]
    error, stats = db.execute("select error, stats from pipeline_runs").fetchone()
    assert error is None and json.loads(stats) == {"a": {}, "n": 1}
    assert db.execute("pragma journal_mode").fetchone()[0] == "delete" and db.execute("pragma freelist_count").fetchone()[0] == 0
    assert db.execute("select format, source_claims from public_build").fetchall() == [(1, 1)]


def test_nothing_private_is_left_in_the_bytes(built):
    raw = (built[0] / "cti-public.sqlite").read_bytes()
    for needle in (V3, V2, "GANG-WRITTEN", "our-supplier", "C:/Users/me"):
        assert needle.encode() not in raw, needle


def test_the_server_accepts_it(built):
    assert public.build_date(built[0] / "cti-public.sqlite") == json.loads((built[0] / "MANIFEST.json").read_text())["built"]


def test_no_address_in_any_column_or_stix_body(db):
    for (table,) in db.execute("select name from sqlite_master where type = 'table'").fetchall():
        for row in db.execute(f"select * from {table}"):
            for value in row:
                text = json.dumps(unpack(value)) if isinstance(value, bytes) else str(value)
                assert not any(h in text for h in HOSTS), (table, text[:200])


def test_addresses_are_replaced_and_ordinary_words_stay(db):
    assert db.execute("select title from victims").fetchone()[0] == "[address removed]"
    assert json.loads(db.execute("select meta from groups").fetchone()[0]) == {"locations": ["line\n[address removed]"]}
    assert json.loads(db.execute("select props from kg_nodes where id = 'actor:acme'").fetchone()[0]) == \
        {"site": "[address removed]", "note": "tor/onion"}
    idn = unpack(db.execute("select body from stix_objects where id = ?", (IDN,)).fetchone()[0])
    assert idn["name"] == "[address removed]" and idn["description"] == "the word onion, and site.onion, are fine"
    assert db.execute("select sha256 from stix_objects where id = ?", (IDN,)).fetchone()[0] == _content_hash(idn)


def test_telegram_links_and_named_mailboxes_go(built, tmp_path):
    src = make_source(tmp_path / "src.sqlite")
    c = sqlite3.connect(src)
    c.execute("update victims set title = 'ACME.COM FILES J.Smith@acme.com.ost see t.me/gang_news', norm_title = "
              "'acme.com files j.smith@acme.com.ost' where id = (select min(id) from victims)")
    c.execute("update documents set title = 'Mail of j.smith@acme.com, press@paper.example, https://about.me/x'")
    body = pack({"type": "identity", "id": IDN, "name": "j.smith@acme.com.ost on https://t.me/gang_news"})
    c.execute("update stix_objects set body = ? where id = ?", (body, IDN))
    c.commit()
    c.close()
    p = build(src, tmp_path / "out")
    assert p.returncode == 0, p.stderr
    c = sqlite3.connect(tmp_path / "out" / "cti-public.sqlite")
    title, norm = c.execute("select title, norm_title from victims order by id limit 1").fetchone()
    assert title == "ACME.COM FILES *******@acme.com.ost see [address removed]" and norm == "acme.com files *******@acme.com.ost"
    doc = c.execute("select title from documents limit 1").fetchone()[0]           # only the person a gang named is hidden
    assert doc == "Mail of *******@acme.com, press@paper.example, https://about.me/x"
    obj = unpack(c.execute("select body from stix_objects where id = ?", (IDN,)).fetchone()[0])
    assert obj["name"] == "*******@acme.com.ost on [address removed]"
    c.close()
    raw = (tmp_path / "out" / "cti-public.sqlite").read_bytes().lower()
    assert b"j.smith" not in raw and b"gang_news" not in raw


def test_keys_are_deleted_not_rewritten_with_what_points_at_them(db):
    assert db.execute("select id from kg_nodes").fetchall() == [("actor:acme",)]
    assert db.execute("select id from kg_edges").fetchall() == [("e2",)]
    assert db.execute("select value from indicators").fetchall() == [("plain.example",)]
    assert db.execute("select count(*) from actor_records").fetchone()[0] == 0
    assert db.execute("select count(*) from actor_facts").fetchone()[0] == 0
    assert sorted(i for (i,) in db.execute("select id from stix_objects")) == [IDN, REP]      # indicator and relation gone
    assert sorted(i for (i,) in db.execute("select object_id from stix_members")) == [IDN, REP]
    assert unpack(db.execute("select body from stix_objects where id = ?", (REP,)).fetchone()[0])["object_refs"] == [IDN]
    assert json.loads(db.execute("select stix_ids from kg_nodes").fetchone()[0]) == [IDN]


def test_web_text_is_cut_and_offsets_still_fit(db):
    title, body = db.execute("select title, body from documents").fetchone()
    assert len(body) <= 600 and body.endswith("word") and body.startswith("See [address removed] now.")
    full = f"{title}\n{body}"
    rows = db.execute('select id, value, start, "end" from extractions order by id').fetchall()
    assert [r[0] for r in rows] == [1, 4]                      # the address itself, and what is past the cut, are gone
    assert all(full[start:end] == value for _, value, start, end in rows), rows
    assert len(db.execute("select summary from story_clusters").fetchone()[0]) <= 600


def test_a_planted_secret_stops_the_build(tmp_path):
    p = build(make_source(tmp_path / "cti.sqlite", website=f"https://x.example/?t={SECRET}"), tmp_path / "out")
    assert p.returncode != 0 and "secret scan" in p.stderr
    assert SECRET not in p.stdout + p.stderr and list((tmp_path / "out").iterdir()) == []


def test_a_failed_build_removes_the_earlier_one(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for name in ("cti-public.sqlite", "MANIFEST.json", "MANIFEST.json.sig"):
        (out / name).write_text("old")
    (tmp_path / "bad.sqlite").write_bytes(b"not a database" * 100)
    assert build(tmp_path / "bad.sqlite", out).returncode != 0
    assert list(out.iterdir()) == []


def test_the_db_folder_is_refused(tmp_path):
    p = build(tmp_path / "x.sqlite", ROOT / "db")
    assert p.returncode != 0 and "db folder" in p.stderr


# ------------------------------------------------------------------ signatures
def _need_ssh_keygen():
    if not shutil.which("ssh-keygen"):
        if os.environ.get("CI") == "true":
            pytest.fail("ssh-keygen is missing on CI: the signature tests must run there")
        pytest.skip("ssh-keygen not available")


def keypair(folder: Path, name: str = "key") -> tuple[Path, Path]:
    """A throwaway key without a passphrase, and an allowed-signers file naming its public half."""
    key = folder / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(key)], check=True)
    signers = folder / (name + ".signers")
    signers.write_text(f'owner namespaces="cybercrime-dashboard" {(folder / (name + ".pub")).read_text()}', encoding="ascii")
    return key, signers


def sign(folder: Path, key: Path, namespace: str = "cybercrime-dashboard") -> None:
    (folder / "MANIFEST.json.sig").unlink(missing_ok=True)
    subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", namespace, str(folder / "MANIFEST.json")],
                   check=True, capture_output=True)


def verify(folder: Path, signers: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "verify_public.py"), str(folder),
                           "--allowed-signers", str(signers), *extra], capture_output=True, text=True, timeout=100)


def refused(p: subprocess.CompletedProcess, why: str) -> None:
    assert p.returncode == 1 and "REFUSED" in p.stderr and why in p.stderr and "ok" not in p.stdout, (p.stdout, p.stderr)


@pytest.fixture
def signed(tmp_path):
    _need_ssh_keygen()
    key, signers = keypair(tmp_path)
    source = make_source(tmp_path / "cti.sqlite")
    p = build(source, tmp_path / "out", "--sign", str(key))
    assert p.returncode == 0, p.stdout + p.stderr
    return tmp_path / "out", key, signers


def test_a_signed_build_verifies(signed):
    out, _, signers = signed
    p = verify(out, signers)
    assert p.returncode == 0 and p.stdout.startswith("ok: signed"), p.stdout + p.stderr
    assert verify(out, signers, "--min-built", "2026-01-01").returncode == 0


def test_tampering_and_the_wrong_signer_are_refused(signed, tmp_path):
    out, key, signers = signed
    good = (out / "MANIFEST.json").read_bytes()
    refused(verify(out, keypair(tmp_path, "other")[1]), "not signed by an allowed key")
    refused(verify(out, signers, "--min-built", "2099-01-01"), "older than")
    refused(verify(out, signers, "--min-built", "soon"), "could not check")
    (out / "MANIFEST.json").write_bytes(good.replace(b'"claims": 1', b'"claims": 2'))
    refused(verify(out, signers), "signature does not match")
    (out / "MANIFEST.json").write_bytes(good)
    sign(out, key, namespace="file")
    refused(verify(out, signers), "signature does not match")
    sign(out, key)
    assert verify(out, signers).returncode == 0
    database = out / "cti-public.sqlite"
    data = bytearray(database.read_bytes())
    data[-1] ^= 1
    database.write_bytes(data)
    refused(verify(out, signers), "SHA-256 differs")
    database.write_bytes(data + b"x")
    refused(verify(out, signers), "another size")
    database.unlink()
    refused(verify(out, signers), "cti-public.sqlite is missing")


@pytest.mark.parametrize("name", ["MANIFEST.json", "MANIFEST.json.sig", "cti-public.sqlite"])
def test_a_missing_file_is_refused(signed, name):
    (signed[0] / name).unlink()
    refused(verify(signed[0], signed[2]), f"{name} is missing")


def test_an_unsigned_build_is_never_ok(built, tmp_path):
    _need_ssh_keygen()
    refused(verify(built[0], keypair(tmp_path)[1]), "unsigned")


def test_without_ssh_keygen_nothing_is_ok(signed, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import verify_public

    def missing(*a, **k):
        raise FileNotFoundError("ssh-keygen")
    monkeypatch.setattr(verify_public.subprocess, "run", missing)
    assert verify_public.main([str(signed[0]), "--allowed-signers", str(signed[2])]) == 1
