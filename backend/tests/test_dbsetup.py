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
    sqlite3.connect(p).execute("create table t(x)").connection.close()
    assert dbsetup.state(p) == "ok" and dbsetup.problem(p) is None


def test_build_replaces_a_pointer_and_keeps_it(tmp_path, monkeypatch):
    p = tmp_path / "cti.sqlite"
    p.write_bytes(POINTER)

    def fake_build(s):                       # the real build takes minutes; the swap logic is what's tested here
        s.execute(__import__("sqlalchemy").text("create table built(x)"))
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
