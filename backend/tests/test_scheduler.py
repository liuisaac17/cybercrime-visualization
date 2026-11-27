"""The live refresh (app.scheduler) and the Ransomware.live adapter, without network or the bundled database."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import scheduler
from app.ingest import ingest
from app.live import pull_ransomwarelive_posts
from app.models import Actor, ActorRecord, Base, Group, PipelineRun, Source, Victim
from app.sources import RansomwareLiveAPI


def test_parse_every():
    assert scheduler.parse_every("30s") == 30
    assert scheduler.parse_every("5m") == 300
    assert scheduler.parse_every("6h") == 6 * 3600
    assert scheduler.parse_every("1d") == 86400
    assert scheduler.parse_every("90") == 90
    assert scheduler.parse_every("0") == 0 and scheduler.parse_every("off") == 0
    with pytest.raises(Exception):
        scheduler.parse_every("soon")


# ------------------------------------------------------------------ Ransomware.live adapter
VICTIMS = [
    {"victim": "Acme Hospital", "group": "qilin", "discovered": "2026-09-01 08:00:00", "attackdate": "2026-08-30",
     "country": "us", "activity": "Healthcare", "website": "acme-hospital.org", "permalink": "https://www.ransomware.live/id/abc"},
    {"victim": "Acme Hospital", "group": "Qilin", "discovered": "2026-09-01 09:00:00", "country": "US"},   # same post again
    {"victim": "", "group": "play", "discovered": "2026-09-02 08:00:00"},                                   # no name
    {"victim": "Old Corp", "group": "play", "discovered": "2026-01-02 08:00:00"},                           # before `since`
]


def _client(calls: list[str]) -> httpx.Client:
    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(str(req.url.path) + ("?" + str(req.url.query, "ascii") if req.url.query else ""))
        assert req.headers["X-API-KEY"] == "k"
        return httpx.Response(200, json=VICTIMS)
    return httpx.Client(base_url="https://api-pro.test", transport=httpx.MockTransport(handler))


def test_ransomwarelive_maps_to_post_shape_and_dedups():
    calls: list[str] = []
    posts = list(RansomwareLiveAPI("k", since=date(2026, 8, 29), until=date(2026, 9, 3), client=_client(calls)).fetch_posts())
    assert calls == ["/victims/recent"]                        # a short window only needs the recent listing
    assert [p["post_title"] for p in posts] == ["Acme Hospital"]
    p = posts[0]
    assert (p["group_name"], p["country"], p["sector"], p["published"]) == ("qilin", "US", "Healthcare", "2026-08-30")
    assert p["website"] == "acme-hospital.org" and p["link"].startswith("https://www.ransomware.live/")


def test_ransomwarelive_walks_months_when_resuming_far_back():
    calls: list[str] = []
    list(RansomwareLiveAPI("k", since=date(2026, 7, 20), until=date(2026, 9, 3), client=_client(calls)).fetch_posts())
    assert calls == ["/victims/?year=2026&month=07", "/victims/?year=2026&month=08", "/victims/?year=2026&month=09", "/victims/recent"]


@pytest.fixture
def s():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    with Session(e) as session:
        yield session


def test_pull_ransomwarelive_is_skipped_without_key(s, monkeypatch):
    monkeypatch.delenv("RANSOMWARELIVE_API_KEY", raising=False)
    monkeypatch.setattr("app.live.settings", type("S", (), {"ransomwarelive_api_key": None})())
    assert "skipped" in pull_ransomwarelive_posts(s)


def test_pull_ransomwarelive_ingests(s):
    out = pull_ransomwarelive_posts(s, adapter=RansomwareLiveAPI("k", since=date(2026, 8, 29), until=date(2026, 9, 3), client=_client([])))
    assert out["status"] == "ok" and out["inserted"] == 1
    v = s.scalar(select(Victim))
    assert v.country == "US" and v.sector == "healthcare"
    assert s.scalar(select(Source).where(Source.name == "ransomwarelive")).layer == "leak-site"


# ------------------------------------------------------------------ posts tier: new rows get an actor at once
def test_assign_new_victims_uses_last_resolution_or_provisional_actor(s):
    src = Source(name="ransomlook", kind="api"); s.add(src); s.flush()
    s.add(Actor(id="actor:qilin", name="Qilin", kind="ransomware", aliases=["qilin", "agenda"]))
    s.add(ActorRecord(source_id=src.id, source_key="agenda", record_kind="leak-site", name="agenda", actor_id="actor:qilin"))
    g1 = Group(slug="agenda", display_name="agenda"); g2 = Group(slug="brandnew", display_name="brandnew")
    s.add_all([g1, g2]); s.flush()
    now = datetime.now(timezone.utc)
    s.add_all([Victim(fingerprint="a", group_id=g1.id, title="A", norm_title="a", title_kind="org", discovered=now),
               Victim(fingerprint="b", group_id=g2.id, title="B", norm_title="b", title_kind="org", discovered=now),
               Victim(fingerprint="c", group_id=g1.id, title="C", norm_title="c", title_kind="org", discovered=now, actor_id="actor:other")])
    s.commit()
    out = scheduler.assign_new_victims(s)
    assert out == {"assigned": 2, "provisional_actors": 1}
    by = {v.fingerprint: v.actor_id for v in s.scalars(select(Victim))}
    assert by == {"a": "actor:qilin", "b": "actor:brandnew", "c": "actor:other"}      # c was already resolved: untouched
    prov = s.get(Actor, "actor:brandnew")
    assert prov.kind == "ransomware" and "live refresh" in prov.review


def test_pull_posts_records_a_run_only_when_something_arrived(s, monkeypatch):
    monkeypatch.setattr(scheduler, "POST_SOURCES", (("one", lambda s: {"inserted": 0}),))
    assert scheduler.pull_posts(s)["inserted"] == 0
    assert s.scalar(select(PipelineRun)) is None
    monkeypatch.setattr(scheduler, "POST_SOURCES", (("one", lambda s: {"inserted": 3}), ("two", lambda s: (_ for _ in ()).throw(RuntimeError("down")))))
    out = scheduler.pull_posts(s)
    assert out["inserted"] == 3 and out["two"]["failed"].startswith("RuntimeError")
    run = s.scalar(select(PipelineRun))
    assert run.stage == "posts-live" and run.status == "ok" and run.stats["inserted"] == 3


# ------------------------------------------------------------------ full tier: copy, rebuild, swap while a reader is open
def test_full_refresh_swaps_the_rebuilt_copy_in_atomically(tmp_path, monkeypatch):
    db = tmp_path / "cti.sqlite"
    c = sqlite3.connect(db); c.execute("create table t (n int)"); c.execute("insert into t values (1)"); c.commit(); c.close()
    scheduler.enable_wal(db)
    reader = sqlite3.connect(db)                       # the dashboard, holding a connection the whole time
    assert reader.execute("select sum(n) from t").fetchone()[0] == 1

    def fake_update(s, opendata, skip):
        s.execute(__import__("sqlalchemy").text("insert into t values (41)")); s.commit()
        return {"load": {"ok": True}}
    monkeypatch.setattr(scheduler.pipeline, "update", fake_update)
    out = scheduler.full_refresh(f"sqlite:///{db.as_posix()}", opendata=False, skip=set())
    assert out == {"load": {"ok": True}}
    assert reader.execute("select sum(n) from t").fetchone()[0] == 42           # same connection sees the new build
    assert not (tmp_path / "cti.building.sqlite").exists()                       # work copy cleaned up
    reader.close()


def test_full_refresh_failure_leaves_live_untouched(tmp_path, monkeypatch):
    db = tmp_path / "cti.sqlite"
    c = sqlite3.connect(db); c.execute("create table t (n int)"); c.execute("insert into t values (1)"); c.commit(); c.close()

    def broken(s, opendata, skip):
        s.execute(__import__("sqlalchemy").text("insert into t values (99)")); s.commit()
        raise RuntimeError("internet down")
    monkeypatch.setattr(scheduler.pipeline, "update", broken)
    with pytest.raises(RuntimeError):
        scheduler.full_refresh(f"sqlite:///{db.as_posix()}", opendata=False, skip=set())
    c = sqlite3.connect(db)
    assert c.execute("select sum(n) from t").fetchone()[0] == 1
    c.close()
    assert not (tmp_path / "cti.building.sqlite").exists()


def test_pid_alive_never_signals():
    import os
    import subprocess
    import sys
    assert scheduler.pid_alive(os.getpid())
    assert not scheduler.pid_alive(0) and not scheduler.pid_alive(None)
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not scheduler.pid_alive(p.pid)


def test_a_second_scheduler_on_the_same_database_does_not_start(tmp_path):
    import os
    import subprocess
    import sys
    status = tmp_path / "refresh-status.json"
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        status.write_text(json.dumps({"pid": other.pid, "running": True, "database": "D:/x/cti.sqlite"}))
        assert scheduler.other_scheduler(status, "D:/x/cti.sqlite") == other.pid
        assert scheduler.other_scheduler(status, "D:/y/cti.sqlite") is None          # another database
        status.write_text(json.dumps({"pid": other.pid, "running": False, "database": "D:/x/cti.sqlite"}))
        assert scheduler.other_scheduler(status, "D:/x/cti.sqlite") is None          # it said it stopped
        status.write_text(json.dumps({"pid": os.getpid(), "running": True, "database": "D:/x/cti.sqlite"}))
        assert scheduler.other_scheduler(status, "D:/x/cti.sqlite") is None          # that's us
    finally:
        other.kill()
        other.wait()
    status.write_text(json.dumps({"pid": other.pid, "running": True, "database": "D:/x/cti.sqlite"}))
    assert scheduler.other_scheduler(status, "D:/x/cti.sqlite") is None              # crashed without saying so
    assert scheduler.other_scheduler(tmp_path / "missing.json", "D:/x/cti.sqlite") is None


def test_status_file_is_written_atomically(tmp_path):
    st = scheduler.Status(tmp_path / "x" / "refresh-status.json")
    st.data["posts"]["status"] = "ok"
    st.write()
    d = json.loads((tmp_path / "x" / "refresh-status.json").read_text())
    assert d["posts"]["status"] == "ok" and "written" in d and not (tmp_path / "x" / "refresh-status.tmp").exists()


def test_quiet_live_crawlers_are_reported(s):
    from datetime import timedelta
    from app.models import Sighting
    now = datetime(2026, 11, 27, tzinfo=timezone.utc)
    live = Source(name="ransomlook", kind="api", layer="leak-site")
    arch = Source(name="ransomwatch", kind="archive", layer="leak-site")
    s.add_all([live, arch])
    g = Group(slug="akira", display_name="Akira")
    s.add(g); s.flush()
    v = Victim(fingerprint="f1", group_id=g.id, title="Acme", norm_title="acme", title_kind="org", discovered=now - timedelta(days=5))
    s.add(v); s.flush()
    s.add(Sighting(victim_id=v.id, source_id=live.id, raw_sha256="r1", first_seen_run=1))
    s.commit()
    assert scheduler.quiet_crawlers(s, now) == {"ransomlook": (now - timedelta(days=5)).date().isoformat()}   # archives never
    v2 = Victim(fingerprint="f2", group_id=g.id, title="Beta", norm_title="beta", title_kind="org", discovered=now - timedelta(hours=6))
    s.add(v2); s.flush()
    s.add(Sighting(victim_id=v2.id, source_id=live.id, raw_sha256="r2", first_seen_run=1)); s.commit()
    assert scheduler.quiet_crawlers(s, now) == {}


def test_crawler_health_says_which_crawlers_are_live_and_quiet():
    from app import queries as Q
    posts = [("2026-11-01", "ransomlook"), ("2026-11-20", "ransomlook"), ("2025-01-01", "ransomwatch")]
    snap = Q.Snapshot(version=(1,), sources=["ransomwatch", "ransomlook"], posts=sorted(posts), runs=Q.crawler_runs(sorted(posts)))
    h = {c["crawler"]: c for c in Q.crawler_health(snap, {"ransomlook"}, "2026-11-27")}
    assert h["ransomlook"]["status"] == "quiet" and h["ransomlook"]["days_silent"] == 7
    assert h["ransomwatch"]["status"] == "archive"
    assert Q.crawler_health(snap, {"ransomlook"}, "2026-11-21")[1]["status"] == "ok"
