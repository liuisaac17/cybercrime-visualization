"""Publish db/cti.sqlite as a GitHub Release asset and point db/DATABASE.json at it.

  python scripts/publish_db.py                    pack db/cti.sqlite and write db/DATABASE.json (no upload)
  python scripts/publish_db.py --upload           ... and create the release with the GitHub CLI (`gh auth login` first)
  python scripts/publish_db.py --upload --tag db-2026-12-01

The database stays out of git (260 MB and growing; every clone would download every version of it). A clone or ZIP
of the repository carries only db/DATABASE.json: where the file is and its SHA-256. start.bat (app.dbsetup)
downloads it on first start and refuses it unless both hashes match. Commit db/DATABASE.json after uploading.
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
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "db" / "cti.sqlite"
MANIFEST = ROOT / "db" / "DATABASE.json"
DIST = ROOT / "dist"
ASSET = "cti.sqlite.gz"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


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

    # one self-contained file: fold the write-ahead log in, and check it before shipping it
    c = sqlite3.connect(DB)
    try:
        c.execute("pragma wal_checkpoint(TRUNCATE)")
        if c.execute("pragma quick_check").fetchone()[0] != "ok":
            sys.exit("db/cti.sqlite fails SQLite's integrity check; not publishing it")
        claims = c.execute("select count(distinct coalesce(claim_id, -id)) from victims").fetchone()[0]
        last = c.execute("select max(discovered) from victims").fetchone()[0]
    finally:
        c.close()
    DIST.mkdir(exist_ok=True)
    gz = DIST / ASSET
    print(f"packing {DB} ({DB.stat().st_size / 1e6:.0f} MB) ...")
    # mtime=0 and no file name in the header: the same database always packs to the same bytes (and hash)
    with open(DB, "rb") as src, open(gz, "wb") as raw, gzip.GzipFile(filename="", mode="wb", compresslevel=6,
                                                                       fileobj=raw, mtime=0) as dst:
        shutil.copyfileobj(src, dst, 1 << 20)
    slug = repo_slug()
    m = {"tag": a.tag, "url": f"https://github.com/{slug}/releases/download/{a.tag}/{ASSET}",
         "sha256": sha256(DB), "size": DB.stat().st_size, "gz_sha256": sha256(gz), "gz_size": gz.stat().st_size,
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
