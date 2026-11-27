"""Make sure db/cti.sqlite is a real database before the dashboard starts; build one if it isn't.

  python -m app.dbsetup            check, and build the database from data/raw/ if needed (start.bat runs this)
  python -m app.dbsetup --check    only say what state the file is in (exit code 1 if it is not usable)

Why this exists: the bundled database is stored with Git LFS. A plain `git clone` without Git LFS installed, and
GitHub's "Download ZIP" (unless the repository's "Include Git LFS objects in archives" setting is on), give a
134-byte text pointer named cti.sqlite instead of the 140 MB file. SQLite then fails every query with "file is not
a database". Every dataset the database is built from is in data/raw/, so instead of failing we build it: a few
minutes, once. The only difference from the bundled file is the leak-site posts pulled live from RansomLook, which
refresh.bat fetches again.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from pathlib import Path

from sqlalchemy.engine import make_url

from .config import settings

LFS_HEADER = b"version https://git-lfs.github.com/spec/v1"
SQLITE_HEADER = b"SQLite format 3\x00"

HOW_TO_GET_THE_BUNDLED_FILE = (
    "To use the bundled database instead of building one: clone the repository with Git LFS installed "
    "(git lfs install, then git clone ..., or git lfs pull in an existing clone), or ask the repository owner to turn "
    "on Settings > General > Archives > \"Include Git LFS objects in archives\" so Download ZIP contains it.")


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
    return what + " Run start.bat (or start.sh) again: it builds the database from the bundled datasets in a few minutes."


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
    print("Building the database from the datasets in data/raw/ instead. This happens once and takes a few")
    print("minutes (about 1.5 minutes on a fast machine). Please keep this window open.")
    print(HOW_TO_GET_THE_BUNDLED_FILE)
    print("=" * 78 + "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    t = time.time()
    try:
        build(path)
    except Exception as e:
        print(f"\nBuilding the database failed: {e.__class__.__name__}: {e}")
        print("The dashboard can't start without it. The lines above say which stage failed.")
        return 1
    print(f"\nDatabase built in {time.time() - t:.0f} s: {path}. Starting the dashboard.\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check db/cti.sqlite and build it from data/raw/ if it isn't usable.")
    ap.add_argument("--check", action="store_true", help="only check; exit 1 if the database can't be used")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    os.environ.setdefault("NEWS_BOOTSTRAP", "0")
    return ensure(allow_build=not a.check)


if __name__ == "__main__":
    sys.exit(main())
