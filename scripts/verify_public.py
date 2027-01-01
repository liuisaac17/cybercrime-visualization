"""Is this public database the one the owner signed? Exit 0 only if so. Standard library and ssh-keygen only.

  python scripts/verify_public.py DIR --allowed-signers FILE [--min-built 2027-01-01]

DIR holds cti-public.sqlite, MANIFEST.json and MANIFEST.json.sig (scripts/build_public.py --sign). The allowed-signers
file lists the owner's PUBLIC key; keep your own copy of it, not one that came with the files being checked.
--min-built refuses a manifest older than that date, so that nobody can put back an old signed copy.
Run again after every upload, and before the server starts (backend/Dockerfile.public does).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

NAME, MANIFEST, NAMESPACE = "cti-public.sqlite", "MANIFEST.json", "cybercrime-dashboard"


class Refused(Exception):
    pass


def _ssh_keygen(args: list[str], data: bytes = b"") -> str:
    try:
        p = subprocess.run(["ssh-keygen", "-Y", *args], input=data, capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        raise Refused("ssh-keygen could not be run, so the signature cannot be checked")
    if p.returncode:
        raise Refused("the signature does not match: not signed by an allowed key, or the manifest was changed")
    return p.stdout.decode("utf-8", "replace")


def _when(text: str) -> datetime:
    d = datetime.fromisoformat(text)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _signed_manifest(folder: Path, signers: Path) -> dict:
    """The manifest's content, only if its signature is good. The bytes checked are the bytes read."""
    manifest, sig = folder / MANIFEST, folder / (MANIFEST + ".sig")
    for f in (manifest, sig, signers, folder / NAME):
        if not f.is_file():
            raise Refused(f"{f.name} is missing" + (" (an unsigned build)" if f == sig else ""))
    data = manifest.read_bytes()
    principals = _ssh_keygen(["find-principals", "-f", str(signers), "-s", str(sig)]).split()
    if not principals:
        raise Refused("the signing key is not in the allowed-signers file")
    _ssh_keygen(["verify", "-f", str(signers), "-I", principals[0], "-n", NAMESPACE, "-s", str(sig)], data)
    return json.loads(data)


def verify(folder: Path, signers: Path, min_built: str | None = None) -> dict:
    m = _signed_manifest(folder, signers)
    if m.get("name") != NAME:
        raise Refused("the manifest names another file")
    if min_built and _when(m["built"]) < _when(min_built):
        raise Refused(f"this build ({m['built']}) is older than {min_built}")
    db = folder / NAME
    if db.stat().st_size != m["size"]:
        raise Refused("the database has another size than the signed one")
    h = hashlib.sha256()
    with open(db, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != m["sha256"]:
        raise Refused("the database is not the signed one (SHA-256 differs)")
    return m


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder", type=Path, metavar="DIR")
    ap.add_argument("--allowed-signers", required=True, type=Path)
    ap.add_argument("--min-built", metavar="DATE")
    a = ap.parse_args(argv)
    try:
        m = verify(a.folder, a.allowed_signers, a.min_built or None)
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1
    except Exception as e:                  # noqa: BLE001 - anything unexpected is not "verified"
        print(f"REFUSED: could not check ({type(e).__name__})", file=sys.stderr)
        return 1
    print(f"ok: signed, built {m['built']}, {m['claims']:,} claims, sha256 {m['sha256'][:16]}...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
