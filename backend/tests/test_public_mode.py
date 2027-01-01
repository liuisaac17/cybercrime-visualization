"""Public mode (PUBLIC_MODE=1, app/public.py): a read-only copy that anyone may open.

Each test talks to a real server (a subprocess on 127.0.0.1) over a small made-up database, because the mode is decided
when the app is imported. A second, private server on the same data shows that nothing changes without PUBLIC_MODE.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import public
from app.models import Actor, Base, Document, FeedState, Group, PipelineRun, Source, Victim
from app.watchlist import WatchTerm  # noqa: F401  (its table belongs to Base.metadata)

BACKEND = Path(__file__).resolve().parents[1]
SECRETISH = ("RANSOMWARELIVE_API_KEY", "ABUSECH_AUTH_KEY", "GITHUB_TOKEN", "GH_TOKEN", "NEO4J_URI", "NEO4J_PASSWORD",
             "ELASTIC_URL", "REDIS_URL")
BUILT = "2026-12-30T12:00:00+00:00"
ERROR_TEXT = "could not open C:/Users/someone/feed at proxy.internal"


def make_db(path: Path, public_build: bool = True) -> Path:
    """A database with one of most things. `path` may hold spaces and "#": public mode builds a file: URI from it."""
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    day = datetime(2026, 12, 1, tzinfo=timezone.utc)
    with Session(engine) as s:
        src = Source(name="ransomlook", kind="api", layer="leak-site", title="RansomLook")
        grp = Group(slug="acme", display_name="Acme")
        s.add_all([src, grp])
        s.flush()
        s.add(Actor(id="actor:acme", name="Acme", kind="ransomware", aliases=[]))
        s.add(Victim(fingerprint="f" * 64, group_id=grp.id, title="Example Org", norm_title="example org", title_kind="org",
                     discovered=day, actor_id="actor:acme", claim_id=1, org_key="org:example"))
        s.add(Document(source_id=src.id, source_key="k1", kind="news-article", title="A story", body="text " * 900,
                       published="2026-12-01"))
        s.add(PipelineRun(stage="load", status="failed", finished_at=day, error=ERROR_TEXT,
                          stats={"ransomlook": {"status": "failed", "error": ERROR_TEXT}, "rows": 1}))
        s.add(FeedState(feed_id="bleepingcomputer", status="failed", error=ERROR_TEXT))
        s.commit()
    engine.dispose()
    if public_build:
        c = sqlite3.connect(path)
        c.execute("create table public_build(format integer, built text, source_claims integer)")
        c.execute("insert into public_build values (1, ?, 1)", (BUILT,))
        c.commit()
        c.close()
    return path


def server_env(db: Path, mode: str | None = "1", **extra) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in SECRETISH and k != "PUBLIC_MODE"}
    env.update(DATABASE_URL=f"sqlite:///{db.as_posix()}", ALLOWED_HOSTS="dash.example.org",
               REFRESH_STATUS_PATH=str(db.parent / "no-status.json"), NEWS_BOOTSTRAP="0")
    if mode is not None:
        env["PUBLIC_MODE"] = mode
    env.update(extra)
    return env


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(env: dict, log: Path | None = None):
    port = free_port()
    out = open(log, "w") if log else subprocess.DEVNULL
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", str(port)],
                            cwd=BACKEND, env=env, stdout=out, stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    for _ in range(150):
        if proc.poll() is not None:
            break
        try:
            if httpx.get(f"{url}/api/health", timeout=2).status_code == 200:
                return proc, url
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    proc.terminate()
    pytest.fail("the server did not start" + (": " + log.read_text()[-2000:] if log else ""))


def stop(proc) -> None:
    proc.terminate()
    proc.wait(timeout=20)


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    return make_db(tmp_path_factory.mktemp("pub lic #1 100%") / "cti public.sqlite")


@pytest.fixture(scope="module")
def pub(database):
    # NEWS_BOOTSTRAP=1 on purpose: public mode must ignore it
    proc, url = start_server(server_env(database, NEWS_BOOTSTRAP="1"), database.parent / "public.log")
    with httpx.Client(base_url=url, timeout=20) as c:
        yield c
    stop(proc)


@pytest.fixture(scope="module")
def private(database, tmp_path_factory):
    db = tmp_path_factory.mktemp("private") / "cti.sqlite"
    shutil.copy(database, db)
    proc, url = start_server(server_env(db, mode=None))
    with httpx.Client(base_url=url, timeout=20) as c:
        yield c
    stop(proc)


# ------------------------------------------------------------------ 1. refusing to start
def refusal(env: dict) -> str:
    p = subprocess.run([sys.executable, "-m", "uvicorn", "app.api:app", "--host", "127.0.0.1", "--port", str(free_port())],
                       cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
    text = (p.stdout + p.stderr).strip()
    assert p.returncode != 0, text
    assert "Traceback" not in text, text
    lines = [line for line in text.splitlines() if "public mode: not starting" in line]
    assert len(lines) == 1, text
    assert len(text.splitlines()) == 1, text
    return lines[0]


def test_refuses_a_missing_database(tmp_path):
    assert "DATABASE_URL" in refusal(server_env(tmp_path / "nowhere.sqlite"))


def test_refuses_another_kind_of_database(database):
    line = refusal(server_env(database, DATABASE_URL="postgresql://u:" + "hunter2" * 2 + "@db/cti"))
    assert "DATABASE_URL" in line and "hunter2" not in line


def test_refuses_empty_allowed_hosts(database):
    assert "ALLOWED_HOSTS" in refusal(server_env(database, ALLOWED_HOSTS=" , "))


@pytest.mark.parametrize("name", SECRETISH)
def test_refuses_to_hold_a_key(database, name):
    value = "zq" + "9" * 12
    line = refusal(server_env(database, **{name: value}))
    assert name in line and value not in line


def test_refuses_a_private_database(tmp_path):
    assert "not a public build" in refusal(server_env(make_db(tmp_path / "private.sqlite", public_build=False)))


@pytest.mark.parametrize("sql", [
    "insert into watch_terms(term, kind, created_at) values ('my supplier', 'name', '2026-01-01')",
    "insert into raw_records(sha256, source_id, run_id, payload) values ('a', 1, 1, '{}')",
    "insert into crime_crypto_hacks(id, date, name, bridge, source_id) values ('a', '2026-01-01', 'x', 0, 1)",
    "delete from public_build",
    "insert into public_build values (1, 'x', 1)",
    "update public_build set format = 2",
])
def test_refuses_a_database_that_was_not_cleaned(database, tmp_path, sql):
    db = tmp_path / "cti.sqlite"
    shutil.copy(database, db)
    c = sqlite3.connect(db)
    c.execute(sql)
    c.commit()
    c.close()
    assert "public" in refusal(server_env(db))


def test_env_file_is_not_read_in_public_mode():
    code = ("import os, pathlib; real = pathlib.Path.read_text; seen = []\n"
            "pathlib.Path.read_text = lambda self, *a, **k: (seen.append(self.name), real(self, *a, **k))[1]\n"
            "import app.config; print('.env' in seen, app.config.settings.public)")
    for mode, want in (("yes", "False True"), ("0", "True False")):
        env = {**os.environ, "PUBLIC_MODE": mode}
        out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=60)
        assert out.stdout.strip() == want, out.stdout + out.stderr


# ------------------------------------------------------------------ 2. and 3. read-only
def test_sql_cannot_write(database):
    engine = public.read_only_engine(f"sqlite:///{database.as_posix()}")
    with engine.connect() as c:
        for sql in ("delete from victims", "create table x(y)", "update actors set name = 'x'"):
            with pytest.raises(OperationalError, match="readonly"):
                c.exec_driver_sql(sql)
        assert c.exec_driver_sql("pragma query_only").scalar() == 1
        c.exec_driver_sql("pragma query_only=0")              # even without the pragma the file is opened read-only
        with pytest.raises(OperationalError, match="readonly"):
            c.exec_driver_sql("delete from victims")
    engine.dispose()


def test_serving_leaves_the_file_alone(pub, database):
    before = (database.stat().st_size, database.stat().st_mtime_ns, database.read_bytes())
    for path in ("/api/meta", "/api/overview", "/api/actors", "/api/news/feeds", "/taxii2/cti/collections/"):
        assert pub.get(path).status_code == 200, path
    assert (database.stat().st_size, database.stat().st_mtime_ns, database.read_bytes()) == before
    assert [p.name for p in database.parent.glob("*.sqlite*")] == [database.name]      # no -wal, -shm or journal
    log = (database.parent / "public.log").read_text()
    assert "could not" not in log and "bootstrap" not in log and "journal mode" not in log, log


# ------------------------------------------------------------------ 4. methods
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "PROPFIND"])
def test_only_get_and_head(pub, method):
    for path in ("/api/watchlist", "/api/overview", "/", "/taxii2/cti/", "/nope"):
        r = pub.request(method, path)
        assert r.status_code == 405 and r.headers["allow"] == "GET, HEAD", (path, r.status_code)
        assert r.headers["cache-control"] == "no-store" and "content-security-policy" in r.headers


def test_the_body_is_not_waited_for(pub):
    with socket.create_connection((pub.base_url.host, pub.base_url.port), timeout=10) as s:
        s.sendall(b"POST /api/watchlist HTTP/1.1\r\nHost: localhost\r\nContent-Length: 1000000000\r\n\r\n")
        assert s.recv(100).startswith(b"HTTP/1.1 405")


def test_head_works_on_the_page(pub):
    assert pub.head("/").status_code == 200
    assert pub.head("/js/core.js").status_code == 200


# ------------------------------------------------------------------ 5. what is not there
@pytest.mark.parametrize("path", ["/api/watchlist", "/api/watchlist/matches", "/docs", "/redoc", "/openapi.json"])
def test_not_mounted(pub, path):
    r = pub.get(path)
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"


def test_no_cors(pub):
    r = pub.get("/api/overview", headers={"Origin": "http://localhost:5173"})
    assert "access-control-allow-origin" not in r.headers


def test_unknown_host_is_refused_without_advice(pub):
    r = pub.get("/api/meta", headers={"Host": "evil.example"})
    assert r.status_code == 400 and "ALLOWED_HOSTS" not in r.text
    assert "strict-transport-security" in r.headers
    assert pub.get("/api/meta", headers={"Host": "dash.example.org"}).status_code == 200


# ------------------------------------------------------------------ 6. what answers leave out
def test_meta(pub):
    m = pub.get("/api/meta").json()
    assert m["public"] is True and m["built"] == BUILT and m["refresh"] is None
    assert m["stages"]["load"] == {"status": "failed", "finished": "2026-12-01", "error": None}
    assert m["news"]["bootstrap_error"] is None and m["health"]["feeds_failed"] == []


def test_health_and_graph_stats(pub):
    assert pub.get("/api/health").json() == {"ok": True, "db": "sqlite"}
    assert pub.get("/api/graph/stats").json()["neo4j"] == {"configured": False, "connected": False, "error": None}


@pytest.mark.parametrize("path", ["/api/meta", "/api/pipeline", "/api/news/feeds", "/api/quality", "/api/sources",
                                  "/api/resolution", "/api/graph/stats", "/api/health"])
def test_no_error_text_paths_or_hosts(pub, database, path):
    text = pub.get(path).text
    for needle in ("proxy.internal", "someone", str(database.parent.name), "Users/", "neo4j://"):
        assert needle not in text, needle


def test_pipeline_keeps_the_numbers(pub):
    (run,) = pub.get("/api/pipeline").json()
    assert run["error"] is None and run["stats"] == {"ransomlook": {"status": "failed"}, "rows": 1}


def test_database_problem_names_no_path():
    import inspect

    from app import api
    assert "The database is not available." in inspect.getsource(api.database_unavailable)


# ------------------------------------------------------------------ 7. limits
def test_long_addresses(pub):
    assert pub.get("/api/search?q=" + "a" * 4100).status_code == 414
    assert pub.get("/api/actors/" + "a" * 1100).status_code == 414
    r = pub.get("/" + "a" * 1100)
    assert r.status_code == 414 and r.headers["cache-control"] == "no-store"
    assert pub.get("/api/search?q=" + "a" * 100).status_code == 200


def run(coro):
    return asyncio.run(coro)


async def call(app, path, query=b"", method="GET", headers=()):
    out = {"status": None, "headers": {}, "body": b""}

    async def send(m):
        if m["type"] == "http.response.start":
            out["status"], out["headers"] = m["status"], dict(m["headers"])
        else:
            out["body"] += m.get("body", b"")

    async def receive():
        return {"type": "http.request", "body": b""}
    await app({"type": "http", "method": method, "path": path, "query_string": query, "headers": list(headers)}, receive, send)
    return out


def answering(counter: list, status: int = 200, body: bytes = b"{}", gate: asyncio.Event | None = None):
    async def app(scope, receive, send):
        counter.append(scope["path"])
        if gate:
            await gate.wait()
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json")]})
        await send({"type": "http.response.body", "body": body})
    return app


def test_too_many_requests_at_once_are_shed():
    async def go():
        gate, seen = asyncio.Event(), []
        app = public.Work(answering(seen, gate=gate), limit=2)
        busy = [asyncio.create_task(call(app, p)) for p in ("/api/a", "/taxii2/b")]
        await asyncio.sleep(0.01)
        shed = await call(app, "/api/c")
        page = asyncio.create_task(call(app, "/index.html"))          # static files are not counted
        await asyncio.sleep(0.01)
        gate.set()
        done = await asyncio.gather(*busy, page)
        after = await call(app, "/api/d")
        return shed, done, after, app.active
    shed, done, after, active = run(go())
    assert shed["status"] == 503 and shed["headers"][b"retry-after"] == b"2"
    assert shed["headers"][b"cache-control"] == b"no-store"
    assert [d["status"] for d in done] == [200, 200, 200] and after["status"] == 200 and active == 0


def test_only_a_few_answers_are_computed_at_once():
    """The others wait their turn and still get an answer; 24 side by side would stall even the plain pages."""
    async def go():
        running, most = 0, 0

        async def app(scope, receive, send):
            nonlocal running, most
            running += 1
            most = max(most, running)
            await asyncio.sleep(0.005)
            running -= 1
            await answering([])(scope, receive, send)
        work = public.Work(app, limit=24, at_once=3)
        out = await asyncio.gather(*(call(work, f"/api/{i}") for i in range(24)))
        return most, {o["status"] for o in out}, work.active
    assert run(go()) == (3, {200}, 0)


def test_known_answers_are_given_while_the_server_is_busy():
    async def go():
        gate, seen = asyncio.Event(), []
        gate.set()
        cache = public.AnswerCache(public.Work(answering(seen, gate=gate), limit=1))
        cache._names = []
        await call(cache, "/api/known")
        gate.clear()
        busy = asyncio.create_task(call(cache, "/api/slow"))
        await asyncio.sleep(0.01)
        known, new = await call(cache, "/api/known"), await call(cache, "/api/new")
        gate.set()
        await busy
        return known["status"], new["status"], (await call(cache, "/api/new"))["status"]
    assert run(go()) == (200, 503, 200)                # and the refusal is not remembered


# ------------------------------------------------------------------ 8. caching
def test_cache_headers(pub):
    assert pub.get("/api/overview").headers["cache-control"] == "public, max-age=60, s-maxage=600"
    assert pub.get("/api/meta").headers["cache-control"] == "public, max-age=60, s-maxage=60"
    for path in ("/taxii2/cti/collections/", "/api/actors/nobody", "/api/series?granularity=x", "/nope.js"):
        assert pub.get(path).headers["cache-control"] == "no-store", path
    for path in ("/", "/js/core.js"):
        r = pub.get(path)
        assert r.headers["cache-control"] == "no-cache" and r.headers["etag"]
        again = pub.get(path, headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"
    assert pub.get("/api/overview").headers["strict-transport-security"] == "max-age=31536000"


def test_both_encodings_are_remembered_apart(pub):
    plain = pub.get("/api/documents/1", headers={"Accept-Encoding": "identity"})
    packed = pub.get("/api/documents/1", headers={"Accept-Encoding": "gzip"})
    again = pub.get("/api/documents/1", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and packed.headers["content-encoding"] == "gzip"
    assert again.content == plain.content == packed.content and "content-encoding" not in again.headers
    for r in (plain, packed, again):
        assert "accept-encoding" in r.headers["vary"].lower() and "content-security-policy" in r.headers


@pytest.mark.parametrize("path", [
    "/api/overview?x=1", "/api/meta?_=123", "/api/actors/acme?cachebust=1", "/api/overview?bulk=1",
    "/api/overview?start=2026-01-01&start=2026-01-02", "/api/overview?bulk=exclude&bulk=exclude", "/api/health?a",
])
def test_unknown_parameters_are_refused(pub, path):
    r = pub.get(path)
    assert r.status_code == 422 and r.headers["cache-control"] == "no-store", path
    assert pub.head(path).status_code == 422


@pytest.mark.parametrize("path", [
    "/api/overview?start=2026-01-01&end=2026-12-31&bulk=exclude", "/api/actors/actor:acme?start=2026-01-01",
    "/api/graph/search?q=ac&kinds=actor&kinds=group", "/api/news/stories?limit=5", "/api/actors/top?limit=1",
    "/api/whatsnew?since=2026-12-01T00:00:00Z", "/api/claims?q=ex&limit=10&offset=0",
])
def test_declared_parameters_pass(pub, path):
    assert pub.get(path).status_code == 200, (path, pub.get(path).text)


def test_identical_requests_are_computed_once():
    async def go():
        gate, seen = asyncio.Event(), []
        cache = public.AnswerCache(answering(seen, gate=gate))
        cache._names = []
        tasks = [asyncio.create_task(call(cache, "/api/x", b"b=2&a=1" if i % 2 else b"a=1&b=2")) for i in range(20)]
        await asyncio.sleep(0.01)
        gate.set()
        out = await asyncio.gather(*tasks)
        out.append(await call(cache, "/api/x", b"a=1&b=2"))
        return seen, out, cache
    seen, out, cache = run(go())
    assert len(seen) == 1 and {o["body"] for o in out} == {b"{}"} and not cache.waiting


def test_a_failure_is_shared_but_not_remembered():
    async def go():
        seen = []
        cache = public.AnswerCache(answering(seen, status=404))
        cache._names = []
        await call(cache, "/api/x")
        await call(cache, "/api/x")

        async def broken(scope, receive, send):
            seen.append("broken")
            await asyncio.sleep(0.01)
            raise RuntimeError("boom")
        cache.app = broken
        errors = await asyncio.gather(call(cache, "/api/y"), call(cache, "/api/y"), return_exceptions=True)
        return seen, errors, cache
    seen, errors, cache = run(go())
    assert seen == ["/api/x", "/api/x", "broken", "broken"] and all(isinstance(e, RuntimeError) for e in errors)
    assert not cache.waiting and not cache.entries


def test_the_cache_is_bounded_and_expires(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(public.time, "monotonic", lambda: now[0])

    async def go():
        seen = []
        cache = public.AnswerCache(answering(seen, body=b"x" * 3000), max_bytes=10_000, max_entry=4000)
        cache._names = []
        for p in ("/api/a", "/api/b", "/api/c", "/api/meta"):
            await call(cache, p)
        assert cache.size <= 10_000 and len(cache.entries) == 2                  # the oldest went
        await call(cache, "/api/c")
        await call(cache, "/api/meta")
        assert len(seen) == 4
        now[0] += 61                                                             # meta: one minute; the rest: ten
        await call(cache, "/api/c")
        await call(cache, "/api/meta")
        assert seen[4:] == ["/api/meta"]
        now[0] += 600
        await call(cache, "/api/c")
        assert seen[5:] == ["/api/c"]
        cache.app = answering(seen, body=b"x" * 5000)                            # too big to keep
        await call(cache, "/api/big")
        await call(cache, "/api/big")
        assert seen[6:] == ["/api/big", "/api/big"]
    run(go())


# ------------------------------------------------------------------ the page
def test_the_page_is_marked(pub):
    for path in ("/", "/index.html"):
        assert '<html data-public="1" lang="en"' in pub.get(path).text


# ------------------------------------------------------------------ a private server is as it was
def test_private_server_is_unchanged(private):
    assert private.get("/").content == (Path(__file__).resolve().parents[2] / "frontend" / "index.html").read_bytes()
    for path in ("/docs", "/openapi.json", "/api/watchlist", "/api/watchlist/matches"):
        assert private.get(path).status_code == 200, path
    m = private.get("/api/meta").json()
    assert "public" not in m and "built" not in m and m["stages"]["load"]["error"] == ERROR_TEXT
    assert set(private.get("/api/health").json()) == {"db", "cache", "graph", "neo4j", "search_outbox_pending"}
    assert private.get("/api/pipeline").json()[0]["stats"]["ransomlook"]["error"] == ERROR_TEXT
    assert any(f["error"] == ERROR_TEXT for f in private.get("/api/news/feeds").json()["feeds"])
    r = private.get("/api/overview?x=1&bulk=1", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 200 and r.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "cache-control" not in r.headers and "strict-transport-security" not in r.headers
    r = private.post("/api/watchlist", json={"term": "Example Org", "kind": "name"})
    assert r.status_code == 201
    assert private.delete(f"/api/watchlist/{r.json()['id']}", headers={"Content-Type": "application/json"}).status_code == 204
    assert "ALLOWED_HOSTS" in private.get("/", headers={"Host": "evil.example"}).text
