"""The scan that stands between a key and the public repository (scripts/secret_scan.py), and what publish_db.py
removes before a database is released.

Every key here is made up and put together while the test runs, so this file holds nothing a scanner would flag.
Git hooks are only ever installed in throwaway repositories under tmp_path.
"""
from __future__ import annotations

import gzip
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import publish_db  # noqa: E402
import secret_scan  # noqa: E402

A = "a1B2c3D4e5F6g7H8i9J0"
TOKENS = {
    "github-token": "gh" + "p_" + "a1" * 18,
    "aws-key": "AK" + "IA" + "ABCD1234EFGH5678",
    "google-key": "AI" + "za" + "Sy" + "b2" * 16 + "c",
    "slack-token": "xo" + "xb-" + "1234567890-" + A,
    "slack-webhook": "https://hooks." + "slack.com/services/T" + "0" * 9 + "/B" + "1" * 9 + "/" + A + "abcd",
    "stripe-key": "sk_" + "live_" + A + "abcd",
    "anthropic-key": "sk-" + "ant-api03-" + "q7" * 30,
    "openai-key": "sk-" + "proj-" + A * 3,
    "npm-token": "np" + "m_" + "c3" * 18,
    "pypi-token": "py" + "pi-AgE" + "d4" * 40,
    "jwt": ".".join(["ey" + "J" + "a" * 20, "ey" + "J" + "b" * 20, "c" * 30]),
}
OWN = "made-up-" + "own-key-42"
SECRET = "Zx9" + "-Qw8-Er7-Ty6"


@pytest.fixture(autouse=True)
def no_real_keys(monkeypatch):
    """The developer's own keys and git settings stay out of these tests."""
    for name in secret_scan.KEY_NAMES + secret_scan.URL_NAMES:
        monkeypatch.delenv(name, raising=False)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Test")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "test@example.invalid")


def rules(text: str, path: str = "a.py", keys=(), ours: bool = True) -> list[str]:
    return [f.rule for f in secret_scan.scan_bytes(text.encode(), path, list(keys), ours=ours)]


def git(repo: Path, *args: str, ok: bool = True) -> subprocess.CompletedProcess[str]:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    assert not ok or r.returncode == 0, r.stderr
    return r


def commit(repo: Path, message: str, files: dict[str, str | bytes | None]) -> None:
    for name, content in files.items():
        f = repo / name
        if content is None:
            f.unlink()
        else:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(content.encode() if isinstance(content, str) else content)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", message)


@pytest.fixture
def repo(tmp_path):
    """A small repository (in a folder with a space in its name) that has its own copy of the scanner."""
    r = tmp_path / "work tree"
    (r / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "scripts" / "secret_scan.py", r / "scripts")
    git(r, "init", "-q", "-b", "main")
    commit(r, "start", {"readme.txt": "hello\n", ".gitignore": ".env\n__pycache__/\n"})
    return r


def scan(repo: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run([sys.executable, str(repo / "scripts" / "secret_scan.py"), *args], capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


# ------------------------------------------------------------------ rules
@pytest.mark.parametrize("rule", sorted(TOKENS))
def test_every_provider_rule_finds_and_masks(rule, capsys):
    token = TOKENS[rule]
    found = secret_scan.scan_bytes(f"see {token} here".encode(), "data/x.txt", [], ours=False)
    assert [f.rule for f in found] == [rule]
    secret_scan.report("scan", found, [], "1 file", [], [], 0.0)
    out = capsys.readouterr().out
    assert token not in out and token[4:12] not in out and f"{token[:4]}***{len(token)}" in out


def test_private_key_own_project_rules_and_masks(capsys):
    pem = "-----BEGIN " + "RSA PRIVATE KEY-----\n" + "MIIEow" * 10 + "\n"
    assert rules(pem, ours=False) == ["private-key"]
    assert rules(json.dumps({"k": pem}), ours=False) == ["private-key"]
    home = "C:\\" + "Users\\" + "alice"
    text = "\n".join([
        f'API_KEY = "{SECRET}"',
        f"NEO4J_PASSWORD={SECRET}",
        f'auth = "postgres://bob:{SECRET}@db:5432/x"',
        f"see {home}\\notes and /ho" + "me/carol/x",
        json.dumps(home),
    ])
    found = secret_scan.scan_bytes(text.encode(), "a.py", [], ours=True)
    assert sorted(f.rule for f in found) == ["assigned-secret"] * 2 + ["home-path"] * 3 + ["url-password"]
    assert rules(text, "data/a.txt", ours=False) == []       # third-party text
    secret_scan.report("scan", found, [], "1 file", [], [], 0.0)
    out = capsys.readouterr().out
    assert not any(s in out for s in (SECRET, SECRET[:4], "alice", "carol"))


def test_what_must_not_be_flagged():
    quiet = [
        "https://example.com/news/south-koreas-" + "sk-telecom-begin-replacing-sim-cards-after-breach-of-subscriber-data",
        "risk-ant-api03-" + "x" * 50,
        'API_KEY = "your_api_key_goes_here"',
        "GH_TOKEN: ${{ github.token }}",
        'token = "$GITHUB_TOKEN_FROM_ENV"',
        "PASSWORD=<your password here>",
        'const RECENT_KEY = "search-recent";  {key: "days_between"}',
        "postgres://user:password@host/db and https://{user}:{pw}@host and redis://:${REDIS_PASS}@host",
        "C:\\Users\\<name>\\x, C:\\Users\\Public\\x, /home/you/x, /Users/name/x, %TEMP%\\scratchpad, /api/users/42",
        "password=os.environ.get(NAME)",
    ]
    for text in quiet:
        assert rules(text) == [], text


def test_files_that_must_not_be_committed(repo):
    for name in (".env.local", "server.pem", "deploy/id_rsa", "credentials.json", "tls.key"):
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text("x\n")
    (repo / ".env.example").write_text("x\n")
    (repo / ".env").write_text("x\n")          # ignored by git: nobody can publish it by accident
    code, out = scan(repo)
    assert code == 1 and out.count("forbidden-file") == 5 and ".env.example" not in out


def test_own_keys_are_named_never_shown(repo):
    (repo / ".env").write_text(f"ABUSECH_AUTH_KEY={OWN}\nNEO4J_PASSWORD=cybercrime-dashboard\n"
                               f"REDIS_URL=redis://:{SECRET.replace('-', '%2D')}@localhost:6379/0\nGH_TOKEN=short\n")
    (repo / "data").mkdir()
    (repo / "data" / "feed.gz").write_bytes(gzip.compress(f"x {OWN} y".encode()))
    (repo / "data" / "bin").write_bytes(b"\0\0" + SECRET.encode())
    (repo / "notes.txt").write_text("cybercrime-dashboard short\n")
    code, out = scan(repo)
    assert code == 1 and out.count("own-key") == 2
    assert "ABUSECH_AUTH_KEY" in out and "REDIS_URL (password)" in out
    assert OWN not in out and OWN[:4] not in out and SECRET[:4] not in out
    assert "notes.txt" not in out


def test_environment_keys_count_too(repo, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", OWN)
    (repo / "a.txt").write_text(OWN)
    code, out = scan(repo)
    assert code == 1 and "GITHUB_TOKEN" in out and OWN[:4] not in out


def test_allowlist(repo):
    (repo / "compose.yml").write_text(f"NEO4J_PASSWORD: {SECRET}\n")
    assert scan(repo)[0] == 1
    digest = secret_scan.value_hash(SECRET.encode())
    allow = repo / ".secret-scan-allow"
    allow.write_text(f"assigned-secret | compose.yml | {digest} | documented local default\n")
    assert scan(repo)[0] == 0
    (repo / "other.yml").write_text(f"NEO4J_PASSWORD: {SECRET}\n")      # allowed for one file only
    assert scan(repo)[0] == 1
    for bad in (f"assigned-secret | compose.yml | {digest}\n",          # no reason
                f"assigned-secret | compose.yml | {digest} |   \n",
                f"assigned-secret | compose.yml | {SECRET} | the value instead of its hash\n",
                f"assigned-secret | data/* | {digest} | a whole directory\n"):
        allow.write_text(bad)
        code, out = scan(repo)
        assert code == 2 and "could not scan" in out and SECRET not in out


# ------------------------------------------------------------------ database and history
def make_db(path: Path, script: str) -> None:
    c = sqlite3.connect(path)
    c.executescript(script)
    c.commit()
    c.close()


def test_database_scan(repo, tmp_path):
    db = tmp_path / "my db.sqlite"
    make_db(db, f"""create table t (id integer primary key, body text, raw blob);
                    insert into t values (1, 'nothing here', null), (2, null, cast('k {TOKENS["github-token"]}' as blob));
                    insert into t values (3, 'mail bob:{SECRET}@x and /ho' || 'me/carol/ are other people''s text', null);""")
    before = db.read_bytes()
    code, out = scan(repo, "--db", str(db))
    assert code == 1 and "t.raw row 2" in out and out.count("FOUND") == 1 and TOKENS["github-token"] not in out
    assert db.read_bytes() == before
    clean = tmp_path / "clean.sqlite"
    make_db(clean, "create table t (body text); insert into t values ('nothing to see in this row')")
    assert scan(repo, "--db", str(clean))[0] == 0


def test_a_scan_that_cannot_run_is_not_clean(repo, tmp_path):
    (tmp_path / "junk.sqlite").write_bytes(b"not a database, not at all" * 100)
    for args in (("--db", str(tmp_path / "missing.sqlite")), ("--db", str(tmp_path / "junk.sqlite"))):
        assert scan(repo, *args)[0] == 2, args
    (repo / "broken.gz").write_bytes(b"\x1f\x8b" + b"\0" * 20)
    assert scan(repo)[0] == 2
    shutil.rmtree(repo / ".git", onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
    code, out = scan(repo)
    assert code == 2 and "clean" not in out.replace("never", "")


def test_history_finds_a_key_that_was_deleted(repo):
    token = TOKENS["github-token"]
    commit(repo, "oops", {"config.py": f"x = '{token}'\n", ".env.example": "A=1\n", "old/credentials.json": "A=1\n"})
    commit(repo, "remove", {"config.py": None, "old/credentials.json": None})
    assert scan(repo)[0] == 0
    code, out = scan(repo, "--history")
    assert code == 1 and "github-token" in out and "config.py" in out and token not in out
    assert "old/credentials.json" in out          # same content as .env.example, so only its name gives it away


def test_history_home_paths_only_warn(repo):
    commit(repo, "path", {"spec.md": "see C:\\" + "Users\\" + "alice\\x\n"})
    commit(repo, "gone", {"spec.md": "see %TEMP%\\x\n"})
    code, out = scan(repo, "--history")
    assert code == 0 and "warning  home-path" in out and "alice" not in out


# ------------------------------------------------------------------ git hook
def test_pre_push_hook_blocks_and_keeps_the_existing_hook(repo, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git(repo, "remote", "add", "origin", remote.as_posix())
    hook = repo / ".git" / "hooks" / "pre-push"
    hook.parent.mkdir(exist_ok=True)
    existing = b'#!/bin/sh\n# stands in for Git LFS\ncat >> "$(git rev-parse --git-dir)/seen.txt"\n'
    hook.write_bytes(existing)
    hook.chmod(0o755)
    seen = repo / ".git" / "seen.txt"

    assert scan(repo, "--install-hook")[0] == 0
    once = hook.read_bytes()
    assert scan(repo, "--install-hook")[0] == 0 and hook.read_bytes() == once          # idempotent
    assert once.startswith(b"#!/bin/sh\n# >>> secret-scan") and once.endswith(existing.partition(b"\n")[2])

    git(repo, "push", "-q", "origin", "main")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    assert seen.read_text() == f"refs/heads/main {head} refs/heads/main {'0' * 40}\n"      # the same input

    commit(repo, "oops", {"k.txt": TOKENS["github-token"] + "\n"})
    commit(repo, "remove it again", {"k.txt": None})          # still in an outgoing commit
    seen.unlink()
    r = git(repo, "push", "origin", "main", ok=False)
    assert r.returncode and "github-token" in r.stderr + r.stdout and TOKENS["github-token"] not in r.stderr + r.stdout
    assert not seen.exists() and git(remote, "rev-parse", "main").stdout.strip() == head
    r = git(repo, "push", "origin", "main:other", ok=False)                     # a new branch is checked as well
    assert r.returncode

    git(repo, "reset", "-q", "--hard", head)
    commit(repo, "fine", {"ok.txt": "fine\n"})
    git(repo, "push", "-q", "origin", "main")
    assert git(remote, "rev-parse", "main").stdout == git(repo, "rev-parse", "HEAD").stdout

    assert scan(repo, "--remove-hook")[0] == 0 and hook.read_bytes() == existing
    hook.unlink()
    assert scan(repo, "--install-hook")[0] == 0 and scan(repo, "--remove-hook")[0] == 0 and not hook.exists()


def test_what_the_remote_already_has_does_not_block(repo, tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    git(repo, "remote", "add", "origin", remote.as_posix())
    commit(repo, "published long ago", {"old.txt": TOKENS["github-token"] + "\n"})
    git(repo, "push", "-q", "origin", "main")
    assert scan(repo, "--install-hook")[0] == 0
    commit(repo, "new work", {"new.txt": "fine\n"})
    git(repo, "push", "-q", "origin", "main")
    git(repo, "push", "-q", "origin", "main:branch-two")


# ------------------------------------------------------------------ publishing the database
PUBLISH_TABLES = """
create table sources (name text);
create table victims (id integer primary key, claim_id integer, discovered text, title text);
insert into victims values (1, 1, '2026-01-02', 'Example Organisation');
create table watch_terms (term text);
insert into watch_terms values ('my own employer');
create table pipeline_runs (error text); insert into pipeline_runs values ('failed at a private place');
create table ingest_runs (error text); insert into ingest_runs values ('failed');
create table feed_state (feed_id text, error text); insert into feed_state values ('f', 'failed');
create table search_outbox (last_error text); insert into search_outbox values ('failed');
"""      # graph_outbox is left out: a table may be absent


@pytest.fixture
def publishing(tmp_path, monkeypatch):
    monkeypatch.setattr(publish_db, "ROOT", tmp_path)
    monkeypatch.setattr(publish_db, "DB", tmp_path / "cti.sqlite")
    monkeypatch.setattr(publish_db, "DIST", tmp_path / "dist")
    monkeypatch.setattr(publish_db, "MANIFEST", tmp_path / "DATABASE.json")
    monkeypatch.setattr(publish_db, "repo_slug", lambda: "owner/name")
    monkeypatch.setattr(sys, "argv", ["publish_db.py"])
    return tmp_path


def rows(db: Path, table: str) -> list[tuple]:
    c = sqlite3.connect(db)
    try:
        return c.execute(f"select * from {table}").fetchall()
    finally:
        c.close()


def test_publish_leaves_out_what_is_private(publishing):
    make_db(publish_db.DB, PUBLISH_TABLES)
    before = publish_db.DB.read_bytes()
    assert publish_db.main() == 0
    assert publish_db.DB.read_bytes() == before
    snapshot = publish_db.DIST / "cti.sqlite"
    assert rows(snapshot, "watch_terms") == []
    for table in ("pipeline_runs", "ingest_runs", "search_outbox"):
        assert rows(snapshot, table) == [(None,)]
    assert rows(snapshot, "feed_state") == [("f", None)]
    assert b"my own employer" not in gzip.decompress((publish_db.DIST / publish_db.ASSET).read_bytes())
    assert publish_db.MANIFEST.exists()


def test_publish_refuses_a_key_in_the_data(publishing, capsys):
    make_db(publish_db.DB, PUBLISH_TABLES + f"update victims set title = 'see {TOKENS['github-token']}';")
    publish_db.DIST.mkdir()
    (publish_db.DIST / publish_db.ASSET).write_bytes(b"from last time")
    with pytest.raises(SystemExit) as stop:
        publish_db.main()
    assert stop.value.code and "not publishing" in str(stop.value.code)
    assert not publish_db.MANIFEST.exists() and not (publish_db.DIST / publish_db.ASSET).exists()
    out = capsys.readouterr().out
    assert "victims.title row 1" in out and TOKENS["github-token"] not in out


def test_publish_refuses_when_it_cannot_scan(publishing, monkeypatch):
    make_db(publish_db.DB, PUBLISH_TABLES)

    def broken(*a, **k):
        raise secret_scan.CannotScan("no")
    monkeypatch.setattr(publish_db.secret_scan, "scan_db", broken)
    with pytest.raises(SystemExit) as stop:
        publish_db.main()
    assert "could not scan" in str(stop.value.code) and not publish_db.MANIFEST.exists()


# ------------------------------------------------------------------ what npm audit is told
def test_package_json_describes_the_vendored_libraries():
    """npm audit checks package.json, so it must name the versions that are really shipped."""
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    vendor = ROOT / "frontend" / "vendor"
    shipped = {}
    for name, pattern in (("d3", "d3.*.js"), ("topojson-client", "topojson-client*.js")):
        (file,) = vendor.glob(pattern)
        shipped[name] = re.search(r" v(\d+\.\d+\.\d+) ", file.read_text(encoding="utf-8")[:200]).group(1)
    assert pkg["dependencies"] == shipped
    scripts = sorted(f.name for f in vendor.glob("*.js"))
    assert len(scripts) == len(shipped), f"a vendored script is missing from package.json: {scripts}"
    for name, version in {**pkg["dependencies"], **pkg["devDependencies"]}.items():
        assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"{name} is not pinned"
        assert lock["packages"][f"node_modules/{name}"]["version"] == version


def test_a_new_kind_of_key_in_env_is_looked_for_too(tmp_path):
    value = "zq" + "Lr7" * 5
    (tmp_path / ".env").write_text(f"SOME_NEW_SERVICE_KEY={value}\nCACHE_TTL_S=300000000\n", encoding="utf-8")
    keys = secret_scan.own_keys(tmp_path)
    assert ("SOME_NEW_SERVICE_KEY", value.encode()) in keys and all(n != "CACHE_TTL_S" for n, _ in keys)
