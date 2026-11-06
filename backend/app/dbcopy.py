"""Copy every table between two databases with ids preserved, verifying row counts.

Used two ways:
  * Docker: the api container calls `python -m app.dbcopy ensure` on start. If PostgreSQL is empty it
    is filled from the bundled db/cti.sqlite, so Postgres and the laptop build hold the same data.
  * Laptop export: `python -m app.dbcopy copy --source postgresql+psycopg://... --target sqlite:///../db/cti.sqlite`

  python -m app.dbcopy ensure  [--from sqlite:///path]   # fill DATABASE_URL if it has no data
  python -m app.dbcopy copy --source URL --target URL    # replace target with a copy of source
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from sqlalchemy import create_engine, func, select, text

from .config import settings
from .models import Base, Victim

BUNDLED = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"


def _fit(table, row: dict, log) -> dict:
    """SQLite ignores VARCHAR lengths; PostgreSQL enforces them. Truncate (and say so) rather than fail."""
    for col in table.columns:
        n = getattr(col.type, "length", None)
        v = row.get(col.name)
        if n and isinstance(v, str) and len(v) > n:
            log(f"  {table.name}.{col.name}: value of {len(v)} chars truncated to {n}")
            row[col.name] = v[:n]
    return row


def copy(src_url: str, dst_url: str, batch: int = 5000, log=print) -> dict[str, int]:
    if dst_url.startswith("sqlite:///"):
        p = Path(dst_url[len("sqlite:///"):])
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            p.unlink()
    src, dst = create_engine(src_url), create_engine(dst_url)
    Base.metadata.drop_all(dst)
    Base.metadata.create_all(dst)
    pg = dst.dialect.name == "postgresql"
    counts: dict[str, int] = {}
    t0 = time.time()
    with src.connect() as r, dst.begin() as w:
        if pg:
            w.execute(text("SET TIME ZONE 'UTC'"))         # SQLite stores naive UTC timestamps
        for table in Base.metadata.sorted_tables:          # parents before children
            pk = list(table.primary_key.columns)
            n, last = 0, None
            while True:                                     # keyset pagination: fast on big tables
                q = select(table).order_by(*pk).limit(batch)
                if last is not None:
                    q = q.where(pk[0] > last) if len(pk) == 1 else q.offset(n)
                rows = r.execute(q).mappings().all()
                if not rows:
                    break
                w.execute(table.insert(), [_fit(table, dict(x), log) for x in rows])
                n += len(rows)
                last = rows[-1][pk[0].name]
            counts[table.name] = n
            if n:
                log(f"  {table.name}: {n:,}")
        for table in Base.metadata.sorted_tables:          # verify
            a = r.scalar(select(func.count()).select_from(table))
            b = w.scalar(select(func.count()).select_from(table))
            if a != b:
                raise RuntimeError(f"{table.name}: source={a} target={b}")
        if pg:                                              # ids were copied, so move sequences past them
            for table in Base.metadata.sorted_tables:
                for col in table.primary_key.columns:
                    if col.autoincrement is True or (col.autoincrement == "auto" and col.type.python_type is int
                                                     and len(table.primary_key.columns) == 1):
                        seq = w.scalar(text("SELECT pg_get_serial_sequence(:t, :c)"), {"t": table.name, "c": col.name})
                        if seq:
                            w.execute(text(f"SELECT setval('{seq}', COALESCE((SELECT MAX({col.name}) FROM {table.name}), 0) + 1, false)"))
    if dst.dialect.name == "sqlite":
        with dst.connect() as c:
            c.exec_driver_sql("VACUUM")
    log(f"copied {sum(counts.values()):,} rows in {time.time() - t0:.0f}s")
    return counts


def ensure(dst_url: str = settings.database_url, src_url: str | None = None, log=print) -> bool:
    """Fill dst from the bundled SQLite build if it has no victims yet. Returns True if it copied."""
    dst = create_engine(dst_url)
    Base.metadata.create_all(dst)
    with dst.connect() as c:
        if c.scalar(select(func.count()).select_from(Victim)):
            log("database already has data; nothing to copy")
            return False
    src_url = src_url or f"sqlite:///{BUNDLED.as_posix()}"
    log(f"empty database: copying from {src_url}")
    copy(src_url, dst_url, log=log)
    return True


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("ensure")
    e.add_argument("--from", dest="src", default=None)
    c = sub.add_parser("copy")
    c.add_argument("--source", required=True)
    c.add_argument("--target", required=True)
    a = ap.parse_args()
    if a.cmd == "ensure":
        ensure(src_url=a.src)
    else:
        copy(a.source, a.target)
