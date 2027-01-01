"""Keeps the database fresh while the dashboard is running (no need to close it).

  python -m app.scheduler                              # posts every 10 min, news every 30 min, full refresh every 24 h
  python -m app.scheduler --news-every 15m             # cybercrime news, blogs, social and LinkedIn posts more often
  python -m app.scheduler --posts-every 2m --full-every 6h
  python -m app.scheduler --posts-every 30s            # as often as you like (RansomLook asks for ~1 request/min)
  python -m app.scheduler --full-every 0               # posts only, never the full rebuild
  python -m app.scheduler --once posts                 # one incremental pull, then exit (for cron / Task Scheduler)
  python -m app.scheduler --once news                  # one pass over the news feeds, then exit
  python -m app.scheduler --once full --no-opendata    # one full refresh without stopping the dashboard
  Options meant for the full refresh are passed on: --no-opendata, --skip ledger-btc, --skip threatfox ...

Three tiers, because a full rebuild takes minutes and new posts and articles arrive all day:

  posts   Incremental. Pulls leak-site posts newer than the newest stored one from RansomLook (and from
          Ransomware.live when RANSOMWARELIVE_API_KEY is set) straight into the live database. Append-only and
          cheap (one or two HTTP requests), so it can run every minute. Each new post is given its actor from the
          last resolution (or a provisional actor for a group never seen before) and shows up on the next page
          load as its own claim. The next full refresh merges it across crawlers, extracts entities from it,
          packs it as STIX and links it into the graph.

  news    Incremental. Reads every feed in data/news_feeds.json (news outlets, research blogs, advisories, Mastodon
          and Reddit, LinkedIn articles found by search-engine RSS) with conditional GETs, keeps the items about
          cybercrime, extracts entities from them and regroups all text into story clusters (news.py, stories.py).
          Append-only for documents; the story tables are replaced in one transaction.

  full    The whole update pipeline: `python -m app.pipeline update` (datasets from GitHub, wallets, the Bitcoin
          ledger, ThreatFox, then extraction, resolution, STIX 2.1 and the knowledge graph). It rewrites whole
          tables, so on SQLite it runs on a COPY of the database and the copy is swapped in with SQLite's
          online-backup API (one write transaction) when it succeeds. The dashboard never reads a half-built
          database, and a failed run changes nothing. On PostgreSQL it runs in place, one transaction per stage.

The live SQLite file is switched to write-ahead logging (WAL) so readers are never blocked by these writes.
Status goes to db/refresh-status.json; /api/meta serves it and the dashboard header shows it.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import signal
import sqlite3
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from . import live, news, pipeline
from .config import settings
from .models import Actor, ActorRecord, Base, Group, PipelineRun, Victim
from .redact import redact

log = logging.getLogger("scheduler")
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
POST_SOURCES = (("ransomlook", live.pull_ransomlook_posts), ("ransomwarelive", live.pull_ransomwarelive_posts))


# ------------------------------------------------------------------ helpers
def parse_every(text: str) -> int:
    """'90s', '2m', '6h', '1d' or a plain number of seconds -> seconds. '0' or 'off' -> 0 (disabled)."""
    t = str(text).strip().lower()
    if t in ("0", "off", "never", "none"):
        return 0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([smhd]?)", t)
    if not m:
        raise argparse.ArgumentTypeError(f"not an interval: {text!r} (use e.g. 30s, 5m, 6h, 1d, or 0)")
    return int(float(m.group(1)) * UNITS[m.group(2) or "s"])


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def pid_alive(pid: int | None) -> bool:
    """Whether a process with this id is running. Never signals it (on Windows os.kill(pid, 0) would terminate it)."""
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, int(pid))          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
        finally:
            k32.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def other_scheduler(status_path: Path, database: str) -> int | None:
    """The pid of another scheduler already refreshing this database (read from its status file), or None. Two at
    once would pull the same posts twice and race each other's full refresh, so the second one doesn't start."""
    try:
        d = json.loads(Path(status_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pid = d.get("pid")
    if d.get("running") and pid != os.getpid() and d.get("database") == database and pid_alive(pid):
        return pid
    return None


def sqlite_path(url: str) -> Path | None:
    u = make_url(url)
    if u.get_backend_name() != "sqlite" or not u.database or u.database == ":memory:":
        return None
    return Path(u.database)


def enable_wal(db: Path) -> str:
    """Readers keep reading while we write. Persistent: set once, stays in the file."""
    c = sqlite3.connect(db, timeout=60)
    try:
        return c.execute("pragma journal_mode=WAL").fetchone()[0]
    finally:
        c.close()


def copy_sqlite(src: Path, dst: Path, retries: int = 5) -> None:
    """One consistent copy of src into dst with the online-backup API (readers of either file keep working).
    Connections are closed explicitly: sqlite3's context manager only ends the transaction, and Windows will not
    delete a file that still has an open handle."""
    for attempt in range(retries):
        a = b = None
        try:
            a, b = sqlite3.connect(src, timeout=120), sqlite3.connect(dst, timeout=120)
            a.backup(b)
            return
        except sqlite3.OperationalError as e:        # "database is locked": someone is writing; wait and retry
            if attempt == retries - 1:
                raise
            log.warning("copy %s -> %s: %s (retry %d)", src.name, dst.name, e, attempt + 1)
            time.sleep(2 * (attempt + 1))
        finally:
            for c in (a, b):
                if c is not None:
                    c.close()


def remove_sqlite(p: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            Path(str(p) + suffix).unlink()
        except FileNotFoundError:
            pass


class Status:
    """db/refresh-status.json: what the scheduler is doing, for /api/meta and the dashboard header."""

    def __init__(self, path: Path):
        self.path = path
        self.data = {"pid": os.getpid(), "started": now_iso(), "posts": {}, "news": {}, "full": {}, "updated_at": None}

    def write(self) -> None:
        self.data["written"] = now_iso()
        tmp = self.path.with_suffix(".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self.data, indent=1, default=str), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as e:
            log.warning("could not write %s: %s", self.path, e)


# ------------------------------------------------------------------ the posts tier (incremental)
QUIET_DAYS = 2


def quiet_crawlers(s: Session, now: datetime | None = None) -> dict[str, str | None]:
    """Live leak-site crawlers whose newest stored post is more than QUIET_DAYS old: {name: newest date or None}.
    Groups post every day, so a crawler that brings nothing for days has broken or been blocked."""
    from sqlalchemy import func
    from .models import Sighting, Source
    now = now or datetime.now(timezone.utc)
    out = {}
    for name, newest in s.execute(select(Source.name, func.max(Victim.discovered))
                                  .join(Sighting, Sighting.source_id == Source.id, isouter=True)
                                  .join(Victim, Victim.id == Sighting.victim_id, isouter=True)
                                  .where(Source.layer == "leak-site", Source.kind == "api").group_by(Source.name)):
        n = newest if newest is None or newest.tzinfo else newest.replace(tzinfo=timezone.utc)
        if n is None or (now - n).days > QUIET_DAYS:
            out[name] = n.date().isoformat() if n else None
    return out


def assign_new_victims(s: Session) -> dict:
    """Posts that came in since the last resolution have no actor yet. Give them the actor the last resolution
    assigned to their leak site (or a provisional actor for a site never seen before), so they show up in every
    chart right away. claim_id stays empty: the dashboard counts such a row as its own claim until the next full
    refresh merges it across crawlers."""
    actor_of_slug = {r.source_key: r.actor_id for r in s.scalars(
        select(ActorRecord).where(ActorRecord.record_kind == "leak-site", ActorRecord.actor_id.is_not(None)))}
    known = set(s.scalars(select(Actor.id)))
    assigned = provisional = 0
    rows = s.execute(select(Victim, Group.slug).join(Group, Group.id == Victim.group_id).where(Victim.actor_id.is_(None))).all()
    for v, slug in rows:
        aid = actor_of_slug.get(slug) or f"actor:{slug}"
        if aid not in known:
            s.add(Actor(id=aid, name=slug, kind="ransomware", aliases=[slug], family=None,
                        review="new leak site seen by the live refresh; resolved properly at the next full refresh"))
            known.add(aid)
            provisional += 1
        v.actor_id = aid
        assigned += 1
    s.commit()
    return {"assigned": assigned, "provisional_actors": provisional}


def pull_posts(s: Session, skip: set[str] = frozenset()) -> dict:
    out, inserted = {}, 0
    for name, fn in POST_SOURCES:
        if name in skip:
            continue
        try:
            out[name] = fn(s)
            inserted += int(out[name].get("inserted") or 0)
        except Exception as e:                   # one unreachable crawler must not stop the other
            s.rollback()
            out[name] = {"failed": f"{e.__class__.__name__}: {redact(str(e))[:200]}"}
            log.warning("%s: %s", name, e)
    out["victims"] = assign_new_victims(s)
    out["inserted"] = inserted
    if inserted:
        # A pipeline_runs row bumps the data version the API caches on, and shows on the Sources page.
        s.add(PipelineRun(stage="posts-live", status="ok", finished_at=datetime.now(timezone.utc),
                          stats={"inserted": inserted, **{k: v for k, v in out.items() if isinstance(v, dict)}}))
        s.commit()
    return out


# ------------------------------------------------------------------ the full tier (copy, rebuild, swap)
def full_refresh(live_url: str, opendata: bool, skip: set[str], status: Status | None = None) -> dict:
    db = sqlite_path(live_url)
    if db is None:                                # PostgreSQL etc.: in place, one transaction per stage
        engine = create_engine(live_url)
        with Session(engine) as s:
            out = pipeline.update(s, opendata=opendata, skip=skip)
        engine.dispose()
        return out
    work = db.with_name(db.stem + ".building.sqlite")
    remove_sqlite(work)
    log.info("full refresh: copying %s to %s", db.name, work.name)
    copy_sqlite(db, work)
    engine = create_engine(f"sqlite:///{work.as_posix()}")
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as s:
            out = pipeline.update(s, opendata=opendata, skip=skip)
            # posts that arrived while we were building are re-pulled by the next posts tick (resume_date overlaps)
        engine.dispose()
        log.info("full refresh: swapping the rebuilt database in")
        if status:
            status.data["full"]["phase"] = "swapping"; status.write()
        copy_sqlite(work, db)
    finally:
        engine.dispose()
        remove_sqlite(work)
    return out


# ------------------------------------------------------------------ main loop
def run(args) -> int:
    live_url = settings.database_url
    db = sqlite_path(live_url)
    if db is not None:
        from .dbsetup import problem
        if problem(db):
            log.error("%s", problem(db).replace("Run start.bat (or start.sh) again", "Run start.bat (or start.sh) first"))
            return 2
        log.info("journal mode: %s", enable_wal(db))
    database = str(db) if db else make_url(live_url).render_as_string(hide_password=True)
    if not args.once and (other := other_scheduler(Path(args.status), database)):
        log.info("another refresh (process %s) is already keeping this database up to date; not starting a second one", other)
        return 0
    status = Status(Path(args.status))
    status.data.update({"database": database,
                        "posts": {"every_s": args.posts_every, "sources": [n for n, _ in POST_SOURCES if n not in args.skip]},
                        "news": {"every_s": args.news_every},
                        "full": {"every_s": args.full_every, "opendata": not args.no_opendata, "skip": sorted(args.skip)}})
    engine = create_engine(live_url, connect_args={"timeout": 60} if db else {})

    def tick_posts() -> None:
        status.data["posts"].update({"phase": "running", "started": now_iso()}); status.write()
        t = time.time()
        try:
            with Session(engine) as s:
                out = pull_posts(s, args.skip)
            status.data["posts"].update({"phase": "idle", "status": "ok", "last": now_iso(), "seconds": round(time.time() - t, 1),
                                         "result": out, "inserted_total": status.data["posts"].get("inserted_total", 0) + out["inserted"],
                                         "error": None})
            if out["inserted"]:
                status.data["updated_at"] = now_iso()
            with Session(engine) as s:
                quiet = quiet_crawlers(s)
            status.data["posts"]["quiet"] = quiet
            for name, newest in quiet.items():
                log.warning("%s has brought nothing new since %s: the crawler may be down or blocking us", name, newest or "ever")
            log.info("posts: %s new (%s)", out["inserted"], ", ".join(f"{k}={v.get('inserted', v.get('failed', v.get('skipped', '')))}"
                                                                       for k, v in out.items() if isinstance(v, dict) and k != "victims"))
        except Exception as e:
            status.data["posts"].update({"phase": "idle", "status": "failed", "last": now_iso(), "error": f"{e.__class__.__name__}: {redact(str(e))[:300]}"})
            log.error("posts tier failed: %s", e)
            log.debug(traceback.format_exc())

    def tick_news() -> None:
        status.data["news"].update({"phase": "running", "started": now_iso()}); status.write()
        t = time.time()
        try:
            with Session(engine) as s:
                out = news.run_live(s, enrich=not args.no_enrich)
            brief = {k: v for k, v in out.items() if k != "per_feed"}
            failed = {k: redact((v.get("errors") or [""])[0])[:160] for k, v in out["per_feed"].items() if v["status"] == "failed"}
            status.data["news"].update({"phase": "idle", "status": "ok", "last": now_iso(), "seconds": round(time.time() - t, 1),
                                        "result": brief, "failed_feeds": failed, "error": None,
                                        "inserted_total": status.data["news"].get("inserted_total", 0) + out["inserted"]})
            if out["inserted"]:
                status.data["updated_at"] = now_iso()
            log.info("news: %s new from %s feeds (%s failed)", out["inserted"], out["feeds"], out["feeds_failed"])
        except Exception as e:
            status.data["news"].update({"phase": "idle", "status": "failed", "last": now_iso(), "error": f"{e.__class__.__name__}: {redact(str(e))[:300]}"})
            log.error("news tier failed: %s", e)
            log.debug(traceback.format_exc())

    def tick_full() -> None:
        status.data["full"].update({"phase": "running", "started": now_iso()}); status.write()
        t = time.time()
        try:
            out = full_refresh(live_url, not args.no_opendata, args.skip, status)
            brief = {k: (v if not isinstance(v, dict) else {kk: vv for kk, vv in v.items() if not isinstance(vv, (dict, list))})
                     for k, v in out.items()}
            status.data["full"].update({"phase": "idle", "status": "ok", "last": now_iso(), "seconds": round(time.time() - t, 1),
                                        "result": brief, "error": None})
            status.data["updated_at"] = now_iso()
            log.info("full refresh ok in %.0fs", time.time() - t)
        except Exception as e:
            status.data["full"].update({"phase": "idle", "status": "failed", "last": now_iso(), "seconds": round(time.time() - t, 1),
                                        "error": f"{e.__class__.__name__}: {redact(str(e))[:300]}"})
            log.error("full refresh failed (the live database is unchanged): %s", e)
            log.debug(traceback.format_exc())

    if args.once:
        {"posts": tick_posts, "news": tick_news, "full": tick_full}[args.once]()
        status.data["running"] = False; status.write()
        tier = status.data[args.once]
        return 0 if tier.get("status") == "ok" else 1

    stop = {"now": False}

    def on_signal(signum, frame):
        log.info("stopping after the current step")
        stop["now"] = True
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, on_signal)

    status.data["running"] = True
    next_posts = time.time() if args.posts_every else None
    next_news = time.time() + 5 if args.news_every else None
    # the first full refresh waits one interval (the bundled database is complete; posts come first)
    next_full = time.time() + args.full_every if args.full_every else None
    if args.full_first and next_full is not None:
        next_full = time.time()
    log.info("live refresh: posts every %s, news every %s, full refresh every %s. Ctrl+C stops.",
             f"{args.posts_every}s" if args.posts_every else "never", f"{args.news_every}s" if args.news_every else "never",
             f"{args.full_every}s" if args.full_every else "never")
    while not stop["now"]:
        if args.exit_with_pid and not pid_alive(args.exit_with_pid):
            log.info("the dashboard (process %s) has stopped; stopping the refresh too", args.exit_with_pid)
            break
        now = time.time()
        if next_full is not None and now >= next_full:
            tick_full()
            next_full = time.time() + args.full_every
            next_posts = time.time() if args.posts_every else None        # pick up posts that arrived meanwhile
            continue
        if next_posts is not None and now >= next_posts:
            tick_posts()
            next_posts = time.time() + args.posts_every
            continue
        if next_news is not None and now >= next_news:
            tick_news()
            next_news = time.time() + args.news_every
            continue
        status.data["posts"]["next"] = datetime.fromtimestamp(next_posts, tz=timezone.utc).isoformat(timespec="seconds") if next_posts else None
        status.data["full"]["next"] = datetime.fromtimestamp(next_full, tz=timezone.utc).isoformat(timespec="seconds") if next_full else None
        status.data["news"]["next"] = datetime.fromtimestamp(next_news, tz=timezone.utc).isoformat(timespec="seconds") if next_news else None
        status.write()                                                     # heartbeat: the dashboard knows we're alive
        pending_t = [x for x in (next_posts, next_news, next_full) if x is not None]
        wake = min(pending_t) if pending_t else now + 60
        time.sleep(max(0.5, min(60, wake - time.time())))
    status.data["running"] = False; status.write()
    engine.dispose()
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Keep the dashboard's database updating in the background.")
    ap.add_argument("--posts-every", type=parse_every, default="10m", help="pull new leak-site posts this often (30s, 5m, 1h; 0 = never). Default 10m")
    ap.add_argument("--full-every", type=parse_every, default="24h", help="run the whole update pipeline this often (6h, 1d; 0 = never). Default 24h")
    ap.add_argument("--news-every", type=parse_every, default="30m", help="read the news, blog, social and LinkedIn feeds this often (15m, 1h; 0 = never). Default 30m")
    ap.add_argument("--no-enrich", action="store_true", help="news tier: don't read article pages, only the feeds")
    ap.add_argument("--full-first", action="store_true", help="run the full refresh immediately instead of after one interval")
    ap.add_argument("--once", choices=["posts", "news", "full"], help="run one tier once and exit (for cron / Task Scheduler)")
    ap.add_argument("--no-opendata", action="store_true", help="full refresh: don't re-download the GitHub datasets")
    ap.add_argument("--skip", action="append", default=[], help="skip a live step (ransomlook, ransomwarelive, ransomwhere, ransomlook-crypto, threatfox, ledger-btc, news, crimedata)")
    ap.add_argument("--status", default=settings.refresh_status_path, help="status file read by /api/meta")
    ap.add_argument("--log", help="also append log lines to this file")
    ap.add_argument("--exit-with-pid", type=int, default=0,
                    help="stop when this process ends (start.bat passes its own, so closing the dashboard stops the refresh)")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    args.skip = set(args.skip)
    handlers = [logging.StreamHandler(sys.stdout)]
    if args.log:
        handlers.append(logging.FileHandler(args.log, encoding="utf-8"))
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(name)-10s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S", handlers=handlers)
    for noisy in ("httpx", "httpcore", "neo4j", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if args.posts_every and args.posts_every < 30:
        log.warning("--posts-every below 30s hammers the crawlers' APIs (RansomLook asks for about one request a minute)")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
