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


# ------------------------------------------------------------------ honest trends: crawler hand-overs, gaps, bulk dumps
def _snap(posts_by_day, extra_claims=()):
    """A claims snapshot from {date: [crawler, ...]} (one claim per post) plus extra (date, actor) claims."""
    from app import queries as Q
    posts = sorted((d, n) for d, ns in posts_by_day.items() for n in ns)
    claims, cid = [], 0
    for d, n in posts:
        cid += 1
        claims.append((d, cid, "actor:a", None, None, f"v{cid}", None, 1, 1))
    for d, aid in extra_claims:
        cid += 1
        claims.append((d, cid, aid, None, None, f"v{cid}", None, 1, 1))
    claims.sort(key=lambda r: (r[0], r[1]))
    return Q.Snapshot(version=(1,), dates=[c[0] for c in claims], claims=claims, sources=["old", "new"], posts=posts,
                      actors={"actor:a": {"name": "A", "kind": "ransomware"}}, first=claims[0][0], last=claims[-1][0],
                      days=sorted({d for d, _ in posts}), runs=Q.crawler_runs(posts), bulk=Q.bulk_claims(claims))


def _days(a, b):
    from datetime import date, timedelta
    d0, d1 = date.fromisoformat(a), date.fromisoformat(b)
    return [(d0 + timedelta(days=i)).isoformat() for i in range((d1 - d0).days + 1)]


def test_a_change_of_crawler_is_not_a_trend():
    from app import queries as Q
    # "old" crawls Jan-Feb, "new" takes over in March and posts twice as much
    posts = {d: ["old"] for d in _days("2026-01-01", "2026-02-28")}
    posts.update({d: ["new", "new"] for d in _days("2026-03-01", "2026-04-30")})
    s = _snap(posts)
    assert Q.comparable(s, ("2026-02-01", "2026-02-28"), ("2026-01-04", "2026-01-31"))[0]          # same crawler
    ok, why = Q.comparable(s, ("2026-03-01", "2026-04-30"), ("2025-12-31", "2026-02-28"))
    assert not ok and "different crawlers" in why
    ov = Q.overview(s, "2026-03-15", "2026-04-30")           # the 47 days before reach back into "old" only data
    assert ov["prior"]["comparable"] is False and ov["prior"]["why_not"]
    runs = {r["crawler"]: r for r in Q.series(s, "2026-01-01", "2026-04-30")["runs"]}
    assert runs["new"]["starts"] and not runs["new"]["stops"] and runs["old"]["stops"] and not runs["old"]["starts"]


def test_a_week_with_no_posts_is_missing_data_not_zero():
    from app import queries as Q
    posts = {d: ["old"] for d in _days("2026-01-01", "2026-03-31") if not ("2026-02-09" <= d <= "2026-02-15")}
    s = _snap(posts)
    ser = Q.series(s, "2026-01-05", "2026-03-29", g="week")
    gaps = [b["t"] for b in ser["buckets"] if b["no_data"]]
    assert gaps == ["2026-02-09"]
    ok, why = Q.comparable(s, ("2026-02-01", "2026-02-28"), ("2026-01-04", "2026-01-31"))
    assert not ok and "recorded nothing on 7" in why                                      # 7 of 28 days missing


def test_bulk_dumps_are_flagged_and_can_be_left_out():
    from app import queries as Q
    posts = {d: ["old"] for d in _days("2026-01-01", "2026-01-31")}
    s = _snap(posts, extra_claims=[("2026-01-15", "actor:dump")] * Q.BULK_MIN)
    assert len(s.bulk) == Q.BULK_MIN                                                       # only the dump day
    assert Q.overview(s, "2026-01-01", "2026-01-31")["bulk"]["claims"] == Q.BULK_MIN
    token = Q.EXCLUDE_BULK.set(True)
    try:
        v = Q.without_bulk(s)
        ov = Q.overview(v, "2026-01-01", "2026-01-31")
        assert ov["claims"] == 31 and ov["bulk"] == {"claims": Q.BULK_MIN, "excluded": True, "min_per_day": Q.BULK_MIN}
        assert Q.without_bulk(s) is v                                                      # built once
    finally:
        Q.EXCLUDE_BULK.reset(token)


def test_bulk_switch_reaches_every_endpoint(client):
    w = {"start": "2025-11-28", "end": "2026-11-27"}
    a = client.get("/api/overview", params=w).json()
    b = client.get("/api/overview", params={**w, "bulk": "exclude"}).json()
    assert b["bulk"]["excluded"] and not a["bulk"]["excluded"]
    assert b["claims"] == a["claims"] - a["bulk"]["claims"]
    top_a = sum(r["claims"] for r in client.get("/api/actors/top", params={**w, "limit": 100}).json())
    top_b = sum(r["claims"] for r in client.get("/api/actors/top", params={**w, "limit": 100, "bulk": "exclude"}).json())
    assert top_b < top_a
    assert client.get("/favicon.ico").status_code == 200


def test_news_changes_across_a_source_boundary_are_not_trends():
    from app.news_api import NewsSnap, comparable
    docs = [{"type": "digest", "date": d} for d in _days("2026-01-01", "2026-06-30")] + \
           [{"type": "news", "date": d} for d in _days("2026-05-01", "2026-08-31")]
    docs.sort(key=lambda d: d["date"])
    snap = NewsSnap(version=(1,), docs=docs, doc_dates=[d["date"] for d in docs], first="2026-01-01", last="2026-08-31",
                    first_by_type={"digest": "2026-01-01", "news": "2026-05-01"},
                    last_by_type={"digest": "2026-06-30", "news": "2026-08-31"})
    assert comparable(snap, ("2026-03-01", "2026-03-31"), ("2026-01-29", "2026-02-28"))[0]        # digests only
    ok, why = comparable(snap, ("2026-07-01", "2026-08-31"), ("2026-05-01", "2026-06-30"))
    assert not ok and "end on 2026-06-30" in why                                           # digests stop
    ok, why = comparable(snap, ("2026-05-01", "2026-05-31"), ("2026-03-31", "2026-04-30"))
    assert not ok and "start on 2026-05-01" in why                                         # news starts
