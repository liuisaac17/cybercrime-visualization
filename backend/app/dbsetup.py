"""Make sure db/cti.sqlite is a real database before the dashboard starts; fetch or build one if it isn't.

  python -m app.dbsetup            check; if there is no usable database, download the published one (db/DATABASE.json
                                   says where, with its SHA-256), else build one from data/raw/ (start.bat runs this)
  python -m app.dbsetup --check    only say what state the file is in (exit code 1 if it is not usable)
  python -m app.dbsetup --update   replace the database with the newest published one (what your own refresh added
                                   since is pulled again by the next refresh; the old file is kept as cti.sqlite.old)

Why this exists: the database (about 260 MB) is published as a GitHub Release asset rather than kept in git, so a
clone or a ZIP of the repository has no db/cti.sqlite (older clones have a Git LFS pointer instead). The download is
checked against the SHA-256 in db/DATABASE.json before it replaces anything. Without network, every dataset the
database is built from is in data/raw/, so it is built instead: a few minutes, once. A built database lacks the
leak-site posts pulled live from RansomLook (and its history), which the refresh fetches again.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

from sqlalchemy.engine import make_url

from .config import settings

LFS_HEADER = b"version https://git-lfs.github.com/spec/v1"
SQLITE_HEADER = b"SQLite format 3\x00"

MANIFEST = Path(__file__).resolve().parents[2] / "db" / "DATABASE.json"
HOW_TO_GET_THE_BUNDLED_FILE = (
    "To use the published database instead of building one, connect to the internet and run start.bat again (it "
    "downloads the file named in db/DATABASE.json and checks its SHA-256), or download it from the repository's "
    "Releases page, unpack it (gzip) and save it as db/cti.sqlite.")


def manifest() -> dict | None:
    try:
        m = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return m if m.get("url") and m.get("sha256") and m.get("gz_sha256") else None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def github_token() -> str | None:
    """A GitHub token for a private repository's release: GH_TOKEN / GITHUB_TOKEN (CI sets one), else the GitHub
    CLI's own sign-in (`gh auth token`) when it is installed and signed in. Never written anywhere."""
    for k in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(k):
            return os.environ[k]
    if shutil.which("gh"):
        import subprocess
        try:
            r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=20)
            if r.returncode == 0 and r.stdout.strip():
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def _asset_api_url(client, m: dict, token: str) -> str | None:
    """The API address of the release asset: what works for a private repository, where the plain download link
    answers 404 to anyone not signed in."""
    import re
    g = re.match(r"https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/([^/?#]+)$", m["url"])
    if not g:
        return None
    slug, tag, name = g.groups()
    r = client.get(f"https://api.github.com/repos/{slug}/releases/tags/{tag}",
                   headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    if r.status_code != 200:
        return None
    return next((a["url"] for a in r.json().get("assets", []) if a.get("name") == name), None)


def download(path: Path, m: dict, client=None, quiet: bool = False) -> None:
    """Fetch the published database (gzip), check both SHA-256s, unpack next to `path` and swap it in. Anything that
    doesn't match raises and leaves `path` as it was."""
    import httpx
    gz = path.with_name(path.name + ".download.gz")
    work = path.with_name(path.stem + ".download.sqlite")
    for f in (gz, work):
        f.unlink(missing_ok=True)
    own = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(60, read=120), follow_redirects=True,
                                    headers={"User-Agent": "cybercrime-dashboard-dbsetup"})
    try:
        url, headers = m["url"], {}
        probe = client.head(url)
        if probe.status_code == 404:                  # a private repository: ask the API, with a token
            token = github_token()
            api = _asset_api_url(client, m, token) if token else None
            if not api:
                raise PermissionError("the published database is not public and no GitHub sign-in was found "
                                      "(set GH_TOKEN, or run `gh auth login`)")
            url, headers = api, {"Authorization": f"Bearer {token}", "Accept": "application/octet-stream"}
        h = hashlib.sha256()
        with client.stream("GET", url, headers=headers) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or m.get("gz_size") or 0)
            done, shown = 0, -1
            with open(gz, "wb") as out:
                for chunk in r.iter_bytes(1 << 20):
                    out.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    pct = int(100 * done / total) if total else -1
                    if not quiet and pct // 10 != shown // 10:
                        shown = pct
                        print(f"  downloaded {done / 1e6:.0f} MB" + (f" of {total / 1e6:.0f} MB" if total else ""), flush=True)
        if h.hexdigest() != m["gz_sha256"]:
            raise ValueError("the download does not match the SHA-256 in db/DATABASE.json; not using it")
        with gzip.open(gz, "rb") as src, open(work, "wb") as dst:
            shutil.copyfileobj(src, dst, 1 << 20)
        if sha256_file(work) != m["sha256"]:
            raise ValueError("the unpacked database does not match the SHA-256 in db/DATABASE.json; not using it")
        if state(work) != "ok":
            raise ValueError("the downloaded file is not a usable database")
        if path.exists() and state(path) == "lfs-pointer":
            os.replace(path, path.with_name(path.name + ".lfs-pointer"))
        for suffix in ("-wal", "-shm", "-journal"):   # stale companions of the old file would corrupt the new one
            Path(str(path) + suffix).unlink(missing_ok=True)
        os.replace(work, path)
    finally:
        if own:
            client.close()
        for f in (gz, work):
            f.unlink(missing_ok=True)


def sqlite_file(url: str | None = None) -> Path | None:
    u = make_url(url or settings.database_url)
    if u.get_backend_name() != "sqlite" or not u.database or u.database == ":memory:":
        return None
    return Path(u.database)


def has_data(path: Path) -> bool:
    """A real database has leak-site claims. A file SQLite created by itself (the server opened a path where no
    database was, e.g. after the pointer was deleted) has the schema at most, and the dashboard would show nothing."""
    import sqlite3
    try:
        c = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=30)
    except sqlite3.Error:
        return False
    try:
        return bool(c.execute("select 1 from victims limit 1").fetchone())
    except sqlite3.Error:                              # no victims table: an empty or unrelated database
        return False
    finally:
        c.close()


def state(path: Path) -> str:
    """ok | missing | lfs-pointer | empty | no-data | not-sqlite"""
    if not path.exists():
        return "missing"
    size = path.stat().st_size
    if size == 0:
        return "empty"
    with open(path, "rb") as f:
        head = f.read(64)
    if head.startswith(SQLITE_HEADER):
        return "ok" if has_data(path) else "no-data"
    if head.startswith(LFS_HEADER) or (size < 1024 and b"git-lfs" in head):
        return "lfs-pointer"
    return "not-sqlite"


def problem(path: Path | None = None) -> str | None:
    """A sentence for people when the database can't be used, else None."""
    path = path or sqlite_file()
    if path is None:
        return None
    st = state(path)
    if st == "ok":
        return None
    what = {
        "missing": f"The database file {path} does not exist.",
        "empty": f"The database file {path} is empty.",
        "lfs-pointer": (f"{path} is a 134-byte Git LFS pointer, not the database: the repository was downloaded as a ZIP "
                        "or cloned without Git LFS, so the real file was never fetched."),
        "not-sqlite": f"{path} is not an SQLite database (it may be damaged or half-copied).",
        "no-data": (f"{path} is an SQLite file with no data in it (the server created it empty because no database "
                    "was there, e.g. after the Git LFS pointer was deleted)."),
    }[st]
    return what + " Run start.bat (or start.sh) again: it downloads the published database, or builds one from the bundled datasets in a few minutes."


def build(path: Path) -> None:
    """Build a fresh database at `path` from data/raw/, without the network. Written next to it and swapped in only
    when every stage succeeded, so a failed build leaves nothing half-made behind."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from . import pipeline
    from .models import Base
    work = path.with_name(path.stem + ".building.sqlite")
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(work) + suffix).unlink(missing_ok=True)
    engine = create_engine(f"sqlite:///{work.as_posix()}")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as s:
            pipeline.build(s)
    finally:
        engine.dispose()
    if state(path) == "lfs-pointer":                   # keep the pointer, so a later `git lfs pull` still works
        os.replace(path, path.with_name(path.name + ".lfs-pointer"))
    for suffix in ("-wal", "-shm", "-journal"):       # stale companions of the old file would corrupt the new one
        Path(str(path) + suffix).unlink(missing_ok=True)
    os.replace(work, path)


def ensure(path: Path | None = None, allow_build: bool = True) -> int:
    path = path or sqlite_file()
    if path is None:                                   # PostgreSQL etc.: nothing to check here
        return 0
    st = state(path)
    if st == "ok":
        return 0
    print("\n" + "=" * 78)
    print(problem(path).split(" Run start.bat")[0])
    if not allow_build:
        print(HOW_TO_GET_THE_BUNDLED_FILE)
        print("=" * 78 + "\n")
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    m = manifest()
    if m:
        print(f"Downloading the published database ({m.get('gz_size', 0) / 1e6:.0f} MB, built {m.get('built', '?')}) from")
        print(f"  {m['url']}")
        print("=" * 78 + "\n")
        t = time.time()
        try:
            download(path, m)
            print(f"\nDatabase downloaded and checked in {time.time() - t:.0f} s: {path}. Starting the dashboard.\n")
            return 0
        except Exception as e:
            print(f"\nThe download did not work ({e.__class__.__name__}: {str(e)[:200]}).")
    print("Building the database from the datasets in data/raw/ instead. This happens once and takes a few")
    print("minutes (about 1.5 minutes on a fast machine). Please keep this window open.")
    print(HOW_TO_GET_THE_BUNDLED_FILE)
    print("=" * 78 + "\n")
    t = time.time()
    try:
        build(path)
    except Exception as e:
        print(f"\nBuilding the database failed: {e.__class__.__name__}: {e}")
        print("The dashboard can't start without it. The lines above say which stage failed.")
        return 1
    print(f"\nDatabase built in {time.time() - t:.0f} s: {path}. Starting the dashboard.\n")
    return 0


def update(path: Path | None = None) -> int:
    """Replace the database with the newest published one, keeping the old file as cti.sqlite.old."""
    path = path or sqlite_file()
    m = manifest()
    if path is None or not m:
        print("Nothing to update: no SQLite database in use, or no db/DATABASE.json.")
        return 1
    if path.exists() and state(path) == "ok" and sha256_file(path) == m["sha256"]:
        print(f"{path} is already the published database ({m.get('built', '?')}).")
        return 0
    if path.exists() and state(path) == "ok":
        shutil.copy2(path, path.with_name(path.name + ".old"))
    print(f"Downloading the published database ({m.get('gz_size', 0) / 1e6:.0f} MB, built {m.get('built', '?')}). Stop the dashboard first.")
    try:
        download(path, m)
    except Exception as e:
        print(f"The download did not work ({e.__class__.__name__}: {str(e)[:200]}); the database is unchanged.")
        return 1
    print(f"Done: {path}. The previous file is {path.name}.old.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check db/cti.sqlite; download the published one, or build it from data/raw/, if it isn't usable.")
    ap.add_argument("--check", action="store_true", help="only check; exit 1 if the database can't be used")
    ap.add_argument("--update", action="store_true", help="replace the database with the newest published one")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    os.environ.setdefault("NEWS_BOOTSTRAP", "0")
    if a.update:
        return update()
    return ensure(allow_build=not a.check)


if __name__ == "__main__":
    sys.exit(main())
