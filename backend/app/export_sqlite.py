"""Copy the database (e.g. PostgreSQL after `python -m app.pipeline update`) into a portable SQLite file.

  python -m app.export_sqlite --out ../db/cti.sqlite

Kept for compatibility; app.dbcopy does the work.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from .config import settings
from .dbcopy import BUNDLED, copy

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=BUNDLED)
    ap.add_argument("--source", default=settings.database_url)
    a = ap.parse_args()
    copy(a.source, f"sqlite:///{a.out.resolve().as_posix()}")
