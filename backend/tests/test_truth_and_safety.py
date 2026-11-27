"""Links that tell the truth, feeds that can't inject code, and a watchlist other web pages can't change."""
from __future__ import annotations

import shutil
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import linkcheck, news, watchlist

BUNDLED = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"


# ------------------------------------------------------------------ watchlist matching
def test_watchlist_matching_rules():
    name = watchlist.matcher("ace", "name")
    assert name("ace hardware") and name("the ace group, inc.") and not name("grace hospital") and not name("acer")
    dom = watchlist.matcher("example.com", "domain")
    assert dom("example.com") and dom("mail.example.com") and dom("www.example.com leaked")
    assert not dom("notexample.com") and not dom("example.com.au")
    kw = watchlist.matcher("moveit", "keyword")
    assert kw("progress moveit transfer") and kw("moveitcloud")
    assert watchlist.normalize("https://www.Example.com/login", "domain") == "example.com"
    assert watchlist.normalize("  Acme   Corp ", "name") == "Acme Corp"


@pytest.fixture
def client(tmp_path, monkeypatch):
    if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
        pytest.skip("db/cti.sqlite not available")
    db = tmp_path / "cti.sqlite"
    shutil.copy(BUNDLED, db)
    monkeypatch.setenv("NEWS_BOOTSTRAP", "0")
    from app import api
    monkeypatch.setattr(api, "engine", create_engine(f"sqlite:///{db.as_posix()}"))
    with TestClient(api.app, base_url="http://localhost:8000") as c:
        yield c


def test_watchlist_api_and_cross_site_protection(client):
    # another web page can't change the list: no JSON, or a foreign origin, is refused
    assert client.post("/api/watchlist", data={"term": "hospital"}).status_code in (415, 422)   # a form post is refused
    assert client.get("/api/watchlist").json()["terms"] == []
    r = client.post("/api/watchlist", json={"term": "hospital", "kind": "keyword"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    # the dashboard itself can
    r = client.post("/api/watchlist", json={"term": "hospital", "kind": "keyword"}, headers={"Origin": "http://localhost:8000"})
    assert r.status_code == 201
    tid = r.json()["id"]
    assert client.post("/api/watchlist", json={"term": "Hospital", "kind": "keyword"}).status_code == 409
    assert client.post("/api/watchlist", json={"term": "x", "kind": "keyword"}).status_code == 422
    lst = client.get("/api/watchlist").json()["terms"]
    assert lst[0]["term"] == "hospital" and lst[0]["claims_all"] > 0
    m = client.get("/api/watchlist/matches", params={"start": "2024-01-01", "end": "2024-12-31"}).json()["terms"][0]
    assert m["claims_total"] > 0 and all("2024-01-01" <= c["date"] <= "2024-12-31" for c in m["claims"])
    assert all("hospital" in c["victim"].lower() for c in m["claims"])
    assert client.request("DELETE", f"/api/watchlist/{tid}", headers={"Origin": "https://evil.example", "Content-Type": "application/json"}).status_code == 403
    assert client.request("DELETE", f"/api/watchlist/{tid}", headers={"Content-Type": "application/json"}).status_code == 204
    assert client.get("/api/watchlist").json()["terms"] == []


def test_security_headers(client):
    h = client.get("/").headers
    assert "script-src 'self'" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"]
    assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer" and h["x-frame-options"] == "DENY"
    assert "content-security-policy" not in client.get("/docs").headers     # Swagger UI loads from a CDN


# ------------------------------------------------------------------ feeds can't inject links that run code
def test_feed_links_must_be_web_links():
    rss = b"""<rss version="2.0"><channel><title>t</title>
      <item><title>Ransomware hits A</title><link>javascript:alert(document.domain)</link></item>
      <item><title>Ransomware hits B</title><link>data:text/html,&lt;script&gt;alert(1)&lt;/script&gt;</link></item>
      <item><title>Ransomware hits C</title><link>https://news.example.com/c</link></item></channel></rss>"""
    assert [i.link for i in news.parse_feed(rss)] == ["https://news.example.com/c"]


# ------------------------------------------------------------------ the link checker's verdicts
def test_linkcheck_verdicts():
    pages = {
        "https://a.example/ok": (200, "<title>Akira ransomware hits Kjell</title><h1>Akira ransomware hits Kjell</h1>"),
        "https://a.example/gone": (404, "nope"),
        "https://a.example/soft": (200, "<title>Page Not Found | Example</title><h1>Oops</h1>"),
        "https://a.example/blocked": (403, "forbidden"),
        "https://a.example/challenge": (200, "<title>Just a moment...</title>"),
        "https://a.example/spa": (200, "<title>ThreatCluster</title><div id=root></div>"),
        "https://a.example/broken": (502, "bad gateway"),
    }

    def handler(req):
        code, body = pages[str(req.url)]
        return httpx.Response(code, text=body, headers={"content-type": "text/html"})
    c = httpx.Client(transport=httpx.MockTransport(handler))
    v = lambda u, expect=None: linkcheck.check_one(c, u, expect)["verdict"]
    assert v("https://a.example/ok", "Akira ransomware hits Kjell") == "ok"
    assert v("https://a.example/gone") == "not-found"
    assert v("https://a.example/soft") == "not-found"
    assert v("https://a.example/blocked") == "blocked"
    assert v("https://a.example/challenge") == "blocked"
    assert v("https://a.example/spa", "Trezor Data Breach Exposes 67,000 Customer Records") == "needs-browser"
    assert v("https://a.example/broken") == "error"


def test_threatcluster_links_use_the_datasets_own_address(tmp_path):
    """The old /threats/<id> links were invented; the dataset gives /cluster/<id> for every story."""
    from app.models import Base, Document, Source
    eng = create_engine(f"sqlite:///{(tmp_path / 'x.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        src = Source(name="threatcluster-incidents", kind="archive", layer="text")
        s.add(src); s.flush()
        s.add(Document(source_id=src.id, source_key="d2a3588b", kind="incident-report", title="Trezor",
                       url="https://threatcluster.io/threats/d2a3588b", published="2026-09-04"))
        s.commit()
        assert news.fix_threatcluster_links(s) == 1
        assert s.scalar(select(Document.url)) == "https://threatcluster.io/cluster/d2a3588b"
        assert news.fix_threatcluster_links(s) == 0


def test_every_claimed_actor_exists(tmp_path):
    """A leak site no source describes got the id actor:<slug> but no actor row: it showed as 'actor:n0n' in the most
    active groups and its page answered 404. ensure_actors gives it a provisional actor named after the site."""
    from datetime import datetime, timezone
    from app.models import Actor, Base, Group, Victim
    from app.resolve import ensure_actors
    eng = create_engine(f"sqlite:///{(tmp_path / 'x.sqlite').as_posix()}")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        g = Group(slug="n0n", display_name="n0n")
        s.add_all([g, Actor(id="actor:qilin", name="Qilin", kind="ransomware", aliases=["qilin"])])
        s.flush()
        now = datetime(2026, 11, 1, tzinfo=timezone.utc)
        s.add_all([Victim(fingerprint=f"f{i}", group_id=g.id, title="Acme", norm_title="acme", title_kind="org",
                          discovered=now, actor_id=aid) for i, aid in enumerate(["actor:n0n", "actor:n0n", "actor:qilin"])])
        s.commit()
        assert ensure_actors(s) == 1
        assert s.get(Actor, "actor:n0n").name == "n0n" and s.get(Actor, "actor:qilin").name == "Qilin"
        assert ensure_actors(s) == 0


def test_watchlist_table_creation_survives_concurrent_first_requests(tmp_path):
    """The page asks for the list and the matches at the same time; on a database without the table yet, both used
    to try to create it and one failed ("table watch_terms already exists")."""
    import threading
    eng = create_engine(f"sqlite:///{(tmp_path / 'w.sqlite').as_posix()}", connect_args={"timeout": 30})
    errors = []

    def go():
        try:
            with Session(eng) as s:
                watchlist.ensure_table(s)
        except Exception as e:
            errors.append(e)
    ts = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors
