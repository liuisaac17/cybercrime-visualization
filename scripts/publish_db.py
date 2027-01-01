"""Publish db/cti.sqlite as a GitHub Release asset and point db/DATABASE.json at it.

  python scripts/publish_db.py                    pack db/cti.sqlite and write db/DATABASE.json (no upload)
  python scripts/publish_db.py --upload           ... and create the release with the GitHub CLI (`gh auth login` first)
  python scripts/publish_db.py --upload --tag db-2026-12-01

The database stays out of git (260 MB and growing; every clone would download every version of it). A clone or ZIP
of the repository carries only db/DATABASE.json: where the file is and its SHA-256. start.bat (app.dbsetup)
downloads it on first start and refuses it unless both hashes match. Commit db/DATABASE.json after uploading.

A release is public, so the snapshot in dist/ is emptied of what is yours alone (your watchlist, stored error
messages) and scanned for keys (scripts/secret_scan.py) before it is packed. Any finding stops the publish.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import secret_scan  # noqa: E402  (scripts/ is not a package)

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "db" / "cti.sqlite"
MANIFEST = ROOT / "db" / "DATABASE.json"
DIST = ROOT / "dist"
ASSET = "cti.sqlite.gz"
# Datasets that are never redistributed (backend/app/crimedata.py OPT_IN) and the table each one fills: a published
# database ships them empty. DeFiLlama's terms allow personal, non-commercial use and forbid republishing.
OPT_IN_TABLES = {"defillama-hacks": "crime_crypto_hacks"}
# Yours, not the dataset's: the watchlist says who you watch (your organisation, your suppliers), and an error
# message can quote a path on your computer or an address with a key in it.
PRIVATE_TABLES = ("watch_terms",)
PRIVATE_COLUMNS = (("pipeline_runs", "error"), ("ingest_runs", "error"), ("feed_state", "error"),
                   ("search_outbox", "last_error"), ("graph_outbox", "last_error"))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def remove_private(c: sqlite3.Connection, tables: set[str]) -> None:
    """Empty the private tables and columns of the snapshot (never of db/cti.sqlite); any of them may be absent."""
    for table in PRIVATE_TABLES:
        if table in tables:
            c.execute(f"delete from {table}")
    for table, column in PRIVATE_COLUMNS:
        if table in tables and column in {r[1] for r in c.execute(f"pragma table_info({table})")}:
            c.execute(f"update {table} set {column} = null where {column} is not null")


def check_for_secrets(pub: Path) -> None:
    """Stop here unless the snapshot could be scanned and is clean."""
    started = time.monotonic()
    try:
        keys, allow = secret_scan.own_keys(ROOT), secret_scan.load_allow(ROOT)
        result = secret_scan.scan_db(pub, ROOT, keys)
        code = secret_scan.report("snapshot scan", *result, keys, allow, started)
    except Exception as e:      # noqa: BLE001 - not scanned is not clean
        reason = e if isinstance(e, secret_scan.CannotScan) else type(e).__name__
        sys.exit(f"could not scan the snapshot ({reason}); not publishing it")
    if code:
        sys.exit("the snapshot did not pass the secret scan; not publishing it (nothing was packed or uploaded)")


def snapshot(src: Path, dest: Path) -> sqlite3.Connection:
    """A copy of the database that may leave this computer: taken with SQLite's backup API (the write-ahead log folded
    in), without the datasets whose terms forbid redistribution and without what is private (watchlist, error texts).
    Returns the open, committed connection to `dest`. Shared with scripts/build_public.py."""
    src_db = sqlite3.connect(f"{src.resolve().as_uri()}?mode=ro", uri=True)
    c = sqlite3.connect(dest)
    try:
        src_db.backup(c)
        c.execute("pragma secure_delete=on")           # deleted rows are overwritten, not only marked free
        tables = {r[0] for r in c.execute("select name from sqlite_master where type = 'table'")}
        for ds, table in OPT_IN_TABLES.items():
            if table in tables:
                n = c.execute(f"select count(*) from {table}").fetchone()[0]
                c.execute(f"delete from {table}")
                c.execute("delete from sources where name = ?", (ds,))
                print(f"left out {ds}: {n} rows (its terms forbid redistribution)")
        remove_private(c, tables)
        c.commit()
    except BaseException:
        c.close()
        raise
    finally:
        src_db.close()
    return c


def repo_slug() -> str:
    url = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"], capture_output=True, text=True,
                         check=True).stdout.strip()
    m = re.search(r"github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$", url)
    if not m:
        sys.exit(f"origin is not a GitHub repository: {url}")
    return m.group(1)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tag", default=f"db-{datetime.now(timezone.utc):%Y-%m-%d}")
    ap.add_argument("--upload", action="store_true", help="create the GitHub release with gh and upload the file")
    a = ap.parse_args()

    # A self-contained snapshot (SQLite's backup API folds the write-ahead log in) without the datasets whose terms
    # forbid redistribution, checked before shipping. db/cti.sqlite itself is left as it is.
    DIST.mkdir(exist_ok=True)
    pub = DIST / "cti.sqlite"
    pub.unlink(missing_ok=True)
    (DIST / ASSET).unlink(missing_ok=True)       # an earlier packed copy must not survive a publish that stops
    c = snapshot(DB, pub)
    try:
        c.commit()
        c.execute("vacuum")
        c.execute("pragma journal_mode=delete")
        if c.execute("pragma quick_check").fetchone()[0] != "ok":
            sys.exit("the database snapshot fails SQLite's integrity check; not publishing it")
        claims = c.execute("select count(distinct coalesce(claim_id, -id)) from victims").fetchone()[0]
        last = c.execute("select max(discovered) from victims").fetchone()[0]
    finally:
        c.close()
    check_for_secrets(pub)
    gz = DIST / ASSET
    print(f"packing {pub} ({pub.stat().st_size / 1e6:.0f} MB) ...")
    # mtime=0 and no file name in the header: the same database always packs to the same bytes (and hash)
    with open(pub, "rb") as src, open(gz, "wb") as raw, gzip.GzipFile(filename="", mode="wb", compresslevel=6,
                                                                        fileobj=raw, mtime=0) as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    slug = repo_slug()
    m = {"tag": a.tag, "url": f"https://github.com/{slug}/releases/download/{a.tag}/{ASSET}",
         "sha256": sha256(pub), "size": pub.stat().st_size, "gz_sha256": sha256(gz), "gz_size": gz.stat().st_size,
         "built": datetime.now(timezone.utc).date().isoformat(), "claims": claims, "data_to": str(last)[:10]}
    MANIFEST.write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {MANIFEST}: {m['gz_size'] / 1e6:.0f} MB packed, sha256 {m['sha256'][:16]}...")
    if not a.upload:
        print(f"not uploaded; to publish: gh release create {a.tag} {gz} --repo {slug}  (or run again with --upload)")
        return 0
    notes = (f"The dashboard's database, packed with gzip: {claims:,} leak-site claims, data to {m['data_to']}.\n\n"
             f"start.bat downloads it on first start and checks it against db/DATABASE.json.\n"
             f"SHA-256 of {ASSET}: {m['gz_sha256']}\nSHA-256 of cti.sqlite: {m['sha256']}\n")
    exists = subprocess.run(["gh", "release", "view", a.tag, "--repo", slug], capture_output=True).returncode == 0
    cmd = (["gh", "release", "upload", a.tag, str(gz), "--clobber", "--repo", slug] if exists else
           ["gh", "release", "create", a.tag, str(gz), "--repo", slug, "--title", f"Database {a.tag[3:]}", "--notes", notes])
    print("+", " ".join(cmd[:4]), "...")
    r = subprocess.run(cmd)
    if r.returncode:
        return r.returncode
    print(f"published {m['url']}\ncommit db/DATABASE.json now.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
