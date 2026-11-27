"""db/cti.sqlite is stored with Git LFS: a ZIP download or a clone without Git LFS gets a 134-byte pointer. The
dashboard must recognise that, say so clearly, and build a database instead of failing on every query."""
import sqlite3

from fastapi.testclient import TestClient

from app import dbsetup

POINTER = (b"version https://git-lfs.github.com/spec/v1\n"
           b"oid sha256:1347a9ceb148b2f343629661f981c7201a30374933c7cac7fa170c8320b8b7cc\nsize 143196160\n")


def test_states(tmp_path):
    p = tmp_path / "cti.sqlite"
    assert dbsetup.state(p) == "missing"
    p.write_bytes(b"")
    assert dbsetup.state(p) == "empty"
    p.write_bytes(POINTER)
    assert dbsetup.state(p) == "lfs-pointer" and "Git LFS pointer" in dbsetup.problem(p)
    p.write_bytes(b"garbage" * 100)
    assert dbsetup.state(p) == "not-sqlite"
    p.unlink()
    c = sqlite3.connect(p)
    c.execute("create table victims(id integer)")          # what the server leaves when it starts without a database
    c.commit(); c.close()
    assert dbsetup.state(p) == "no-data" and "no data" in dbsetup.problem(p)
    c = sqlite3.connect(p)
    c.execute("insert into victims values (1)")
    c.commit(); c.close()
    assert dbsetup.state(p) == "ok" and dbsetup.problem(p) is None


def test_build_replaces_a_pointer_and_keeps_it(tmp_path, monkeypatch):
    p = tmp_path / "cti.sqlite"
    p.write_bytes(POINTER)

    def fake_build(s):                       # the real build takes minutes; the swap logic is what's tested here
        sa = __import__("sqlalchemy")
        s.execute(sa.text("create table if not exists victims(id integer)"))
        s.execute(sa.text("insert into victims(fingerprint, group_id, title, norm_title, title_kind, discovered) "
                          "values ('f', 1, 't', 't', 'org', '2026-01-01')"))
        s.commit()
    monkeypatch.setattr("app.pipeline.build", fake_build)
    assert dbsetup.ensure(p) == 0
    assert dbsetup.state(p) == "ok" and (tmp_path / "cti.sqlite.lfs-pointer").read_bytes() == POINTER
    assert not (tmp_path / "cti.building.sqlite").exists()
    assert dbsetup.ensure(p) == 0            # nothing to do the second time


def test_check_only_does_not_build(tmp_path):
    p = tmp_path / "cti.sqlite"
    p.write_bytes(POINTER)
    assert dbsetup.ensure(p, allow_build=False) == 1 and dbsetup.state(p) == "lfs-pointer"


def test_api_answers_503_with_the_reason(tmp_path, monkeypatch):
    p = tmp_path / "cti.sqlite"
    p.write_bytes(POINTER)
    from app import api
    monkeypatch.setattr(dbsetup, "sqlite_file", lambda url=None: p)
    from sqlalchemy import create_engine
    monkeypatch.setattr(api, "engine", create_engine(f"sqlite:///{p.as_posix()}"))
    with TestClient(api.app, raise_server_exceptions=False) as c:
        r = c.get("/api/meta")
    assert r.status_code == 503 and r.json()["problem"] == "database" and "Git LFS pointer" in r.json()["detail"]


def test_an_empty_database_the_server_created_is_rebuilt(tmp_path, monkeypatch):
    """The reported failure: db/cti.sqlite missing, the server started anyway and SQLite created an empty file;
    the dashboard then showed nothing. start.bat must notice and build."""
    p = tmp_path / "cti.sqlite"
    c = sqlite3.connect(p)
    c.execute("create table story_clusters(id text)")
    c.commit(); c.close()
    assert dbsetup.state(p) == "no-data"

    def fake_build(s):
        sa = __import__("sqlalchemy")
        s.execute(sa.text("create table if not exists victims(id integer)"))
        s.execute(sa.text("insert into victims(fingerprint, group_id, title, norm_title, title_kind, discovered) "
                          "values ('f', 1, 't', 't', 'org', '2026-01-01')"))
        s.commit()
    monkeypatch.setattr("app.pipeline.build", fake_build)
    assert dbsetup.ensure(p) == 0 and dbsetup.state(p) == "ok"


def _db_bytes(tmp_path):
    p = tmp_path / "src.sqlite"
    c = sqlite3.connect(p)
    c.execute("create table victims (id integer primary key)")
    c.execute("insert into victims values (1)")
    c.commit()
    c.close()
    return p.read_bytes()


def test_download_checks_both_hashes_before_replacing(tmp_path):
    import gzip
    import hashlib
    import httpx
    raw = _db_bytes(tmp_path)
    packed = gzip.compress(raw)
    m = {"url": "https://example.test/cti.sqlite.gz", "sha256": hashlib.sha256(raw).hexdigest(),
         "gz_sha256": hashlib.sha256(packed).hexdigest(), "gz_size": len(packed)}
    client = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(200, content=packed)))
    target = tmp_path / "cti.sqlite"
    target.write_text("version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 1\n")      # an old LFS pointer
    dbsetup.download(target, m, client=client, quiet=True)
    assert dbsetup.state(target) == "ok" and target.read_bytes() == raw
    assert (tmp_path / "cti.sqlite.lfs-pointer").exists()                                      # kept for git lfs pull
    assert not list(tmp_path.glob("*.download*"))                                               # nothing left over
    # a tampered or truncated download never replaces the file
    before = target.read_bytes()
    bad = dict(m, gz_sha256="0" * 64)
    import pytest
    with pytest.raises(ValueError, match="SHA-256"):
        dbsetup.download(target, bad, client=client, quiet=True)
    assert target.read_bytes() == before and not list(tmp_path.glob("*.download*"))


def test_ensure_downloads_before_building(tmp_path, monkeypatch):
    target = tmp_path / "cti.sqlite"
    calls = []
    monkeypatch.setattr(dbsetup, "manifest", lambda: {"url": "u", "sha256": "s", "gz_sha256": "g", "gz_size": 1})
    monkeypatch.setattr(dbsetup, "download", lambda path, m: (calls.append("download"), path.write_bytes(_db_bytes(tmp_path))))
    monkeypatch.setattr(dbsetup, "build", lambda path: calls.append("build"))
    assert dbsetup.ensure(target) == 0 and calls == ["download"]
    target.unlink()
    def fail(path, m):
        calls.append("download")
        raise OSError("offline")
    monkeypatch.setattr(dbsetup, "download", fail)
    assert dbsetup.ensure(target) == 0 and calls[-2:] == ["download", "build"]               # offline: build instead


def test_private_release_is_fetched_through_the_api_with_a_token(tmp_path, monkeypatch):
    import gzip
    import hashlib
    import httpx
    import pytest
    raw = _db_bytes(tmp_path)
    packed = gzip.compress(raw)
    m = {"url": "https://github.com/me/repo/releases/download/db-1/cti.sqlite.gz", "sha256": hashlib.sha256(raw).hexdigest(),
         "gz_sha256": hashlib.sha256(packed).hexdigest(), "gz_size": len(packed)}
    seen = []

    def handler(req):
        seen.append((req.method, str(req.url), req.headers.get("authorization")))
        if req.url.host == "github.com":
            return httpx.Response(404)
        if req.url.path == "/repos/me/repo/releases/tags/db-1":
            return httpx.Response(200, json={"assets": [{"name": "cti.sqlite.gz", "url": "https://api.github.com/assets/9"}]})
        if req.url.path == "/assets/9" and req.headers.get("accept") == "application/octet-stream":
            return httpx.Response(200, content=packed)
        return httpx.Response(404)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    target = tmp_path / "cti.sqlite"
    monkeypatch.setattr(dbsetup, "github_token", lambda: None)
    with pytest.raises(PermissionError, match="not public"):
        dbsetup.download(target, m, client=client, quiet=True)
    assert not target.exists()
    monkeypatch.setattr(dbsetup, "github_token", lambda: "t0ken")
    dbsetup.download(target, m, client=client, quiet=True)
    assert dbsetup.state(target) == "ok"
    assert ("GET", "https://api.github.com/assets/9", "Bearer t0ken") in seen
