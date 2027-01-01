"""Layer 4 back end: read API + TAXII 2.1 + the dashboard's static files.

  http://localhost:8000/            dashboard (frontend/)
  http://localhost:8000/api/...     JSON for the dashboard (every endpoint takes ?start=YYYY-MM-DD&end=YYYY-MM-DD)
  http://localhost:8000/taxii2/     TAXII 2.1 discovery (STIX 2.1 collections)
  http://localhost:8000/docs        interactive API docs

  uvicorn app.api:app --reload
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
import threading
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path as PathParam, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, desc, func, or_, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from . import graph as kg
from . import crime_api, news_api, public, whatsnew
from .scheduler import enable_wal, sqlite_path
from .searchnorm import match_key, normalize_query, rank_claims, rank_entities
from . import queries as Q
from .config import settings
from .models import (Actor, ActorFact, ActorRecord, Base, Document, FeedState, ErLink, Extraction, Indicator, KgEdge, KgNode,
                     PipelineRun, Report, SearchOutbox, Sighting, Source, StixMember, StoryCluster, StoryMember, Victim,
                     Vulnerability, Wallet, WalletTx)
from .normalize import SECTOR_LABELS
from .params import MAX_ID, MAX_LIST, MAX_NAME, MAX_OFFSET, Day, Name
from .redact import redact, redact_obj
from .resolve import compact
from .stix_layer import COLLECTIONS, collection_uuid

# Public mode (app/public.py): refuses to start on the wrong settings, and opens the database read-only.
PUBLIC_BUILT = public.start_check(settings.database_url, settings.allowed_hosts) if settings.public else None
if settings.public:
    engine = public.read_only_engine(settings.database_url)
else:
    engine = create_engine(settings.database_url, pool_pre_ping=True,
                           connect_args={"timeout": 60} if settings.database_url.startswith("sqlite") else {})
log = logging.getLogger("api")
BOOTSTRAP = {"state": "idle", "result": None, "error": None}


def _bootstrap_news() -> None:
    """A database built before the news layer gets its tables, the wider ThreatCluster set and its story clusters on
    the first start after an upgrade (about half a minute). It runs as a separate process (`python -m app.news
    bootstrap`), not a thread: the work is CPU-bound Python, and a thread would hold the interpreter lock and stall
    the dashboard's requests for many seconds. WAL mode (set before this) keeps readers unblocked by its writes.
    Output goes to backend/news-bootstrap.log."""
    from . import news
    try:
        with Session(engine) as s:
            if not news.needs_bootstrap(s):
                BOOTSTRAP["state"] = "done"
                return
    except Exception as e:
        log.warning("could not check whether the news layer needs preparing: %s", e)
    BOOTSTRAP["state"] = "running"
    backend = Path(__file__).resolve().parents[1]
    logf = backend / "news-bootstrap.log"
    try:
        with open(logf, "w", encoding="utf-8") as out:
            p = subprocess.Popen([sys.executable, "-m", "app.news", "bootstrap"], cwd=backend, stdout=out, stderr=subprocess.STDOUT,
                                 env={**os.environ, "DATABASE_URL": settings.database_url},
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            code = p.wait()
        if code == 0:
            BOOTSTRAP["state"] = "done"
        else:
            tail = logf.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:] or ["no output"]
            # no absolute path: this text is served by /api/meta
            BOOTSTRAP.update(state="failed", error=f"exit code {code}: {redact(tail[0])[:300]} (see backend/{logf.name})")
            log.error("news bootstrap failed: %s", BOOTSTRAP["error"])
    except Exception as e:                       # never take the API down over this; /api/meta reports it
        BOOTSTRAP.update(state="failed", error=f"{e.__class__.__name__}: {redact(str(e))[:300]}")
        log.exception("news bootstrap failed")


def _bootstrap_crime() -> None:
    """A release database that predates the EPSS, CISA advisory and California tables gets them from the raw files in
    data/raw on its first start (offline, a few seconds). Separate process, like the news upgrade, so it never stalls
    requests; it runs only while a table is missing or empty, and a corrupt or absent raw file just skips its dataset."""
    from . import crimedata
    try:
        with Session(engine) as s:
            todo = crimedata.missing_datasets(s)
    except Exception as e:
        log.warning("could not check the crime datasets: %s", e)
        return
    if not todo:
        return
    log.info("loading %s from data/raw (first start after an upgrade)", ", ".join(todo))
    backend = Path(__file__).resolve().parents[1]
    try:
        r = subprocess.run([sys.executable, "-m", "app.crimedata", "bootstrap"], cwd=backend, capture_output=True, text=True, timeout=600,
                           env={**os.environ, "DATABASE_URL": settings.database_url},
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for line in (r.stdout or "").strip().splitlines():
            log.info("crime bootstrap: %s", line.strip())
        if r.returncode:
            log.warning("crime bootstrap exited %s: %s", r.returncode, (r.stderr or "").strip()[-300:])
    except Exception as e:
        log.warning("crime bootstrap failed: %s", e)


def _warm_snapshots() -> None:
    """Build the in-memory snapshots right away, so the first page a browser asks for doesn't wait for them."""
    try:
        with Session(engine) as s:
            Q.DATA.warm(s)
            news_api.NEWS.warm(s)
    except Exception as e:
        log.warning("could not pre-build the snapshots: %s", e)


@asynccontextmanager
async def lifespan(_app):
    from .dbsetup import problem
    if problem():                                # nothing below can work; every request explains why (503)
        log.error("%s", problem())
        yield
        return
    # a public copy is never written to, whatever NEWS_BOOTSTRAP says: only the snapshots are warmed
    if not settings.public and os.getenv("NEWS_BOOTSTRAP", "1") != "0":   # NEWS_BOOTSTRAP=0: never write to the database (tests, read-only copies)
        # Write-ahead logging: the dashboard keeps reading while the news upgrade below (or refresh.bat) writes.
        # Without it a long write locks readers out, and requests fail with "database is locked".
        db_path = sqlite_path(settings.database_url)
        if db_path is not None and db_path.exists():
            try:
                log.info("SQLite journal mode: %s", enable_wal(db_path))
            except Exception as e:
                log.warning("could not switch SQLite to write-ahead logging: %s", e)
        try:                                     # the news tables, so news endpoints answer (empty) from the start
            from .watchlist import WatchTerm
            Base.metadata.create_all(engine, tables=[FeedState.__table__, StoryCluster.__table__, StoryMember.__table__,
                                                     WatchTerm.__table__])
        except Exception as e:
            log.warning("could not create the news tables: %s", e)
        try:                                     # claims pointing at an actor that doesn't exist (a 404 group page)
            from .resolve import ensure_actors
            with Session(engine) as s:
                if n := ensure_actors(s):
                    log.info("created %d provisional actors for leak sites no source describes", n)
        except Exception as e:
            log.warning("could not check for claims without an actor: %s", e)
        threading.Thread(target=_bootstrap_news, name="news-bootstrap", daemon=True).start()
        threading.Thread(target=_bootstrap_crime, name="crime-bootstrap", daemon=True).start()
    threading.Thread(target=_warm_snapshots, name="warm-snapshots", daemon=True).start()
    yield


app = FastAPI(title="Cybercrime Visualization API", version="0.5.0", lifespan=lifespan,
              **({"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.public else {}))
app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)   # JSON shrinks 5-10x; cheap at this level
if settings.public:                    # each one added wraps those before it: Limits -> AnswerCache -> Work -> gzip -> routes
    app.add_middleware(public.Work, limit=public.max_active())
    app.add_middleware(public.AnswerCache, owner=app)
    app.add_middleware(public.Limits)


@app.exception_handler(DBAPIError)
async def database_unavailable(request, exc):
    """A missing or unreadable database (e.g. a Git LFS pointer instead of db/cti.sqlite) is a setup problem, not a
    crash: answer 503 with what to do, which the dashboard shows instead of "not answering"."""
    from .dbsetup import problem
    detail = problem()
    if detail is None:
        raise exc
    if settings.public:                                  # problem() names the file's path
        detail = "The database is not available."
    return JSONResponse({"detail": detail, "problem": "database"}, status_code=503)
if not settings.public:                              # the development server of a separate front end
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_methods=["GET"], allow_headers=["*"])
api = APIRouter(prefix="/api")


@app.middleware("http")
async def revalidate_static(request, call_next):
    """The dashboard's files change with every release and carry no version in their names, so tell browsers to
    revalidate them each time (ETag -> 304, cheap) instead of serving a stale index.html with new scripts."""
    response = await call_next(request)
    path = request.url.path
    if not path.startswith(("/api/", "/taxii2/")):
        response.headers.setdefault("Cache-Control", "no-cache")
    security_headers(response.headers, path)
    return response


def security_headers(headers, path: str) -> None:
    """The headers every answer carries, refusals included."""
    # Defence in depth for a page that shows text from the open web (feeds, leak-site titles): even if some text ever
    # slipped into the page as markup, the browser would refuse scripts, styles and connections from anywhere else.
    # The interactive API docs (/docs, /redoc) load Swagger/ReDoc from a CDN, so they get the other headers only.
    headers.setdefault("X-Content-Type-Options", "nosniff")
    if settings.public:                                           # served over HTTPS; browsers ignore this over HTTP
        headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    headers.setdefault("Referrer-Policy", "no-referrer")          # opening an article doesn't reveal this page
    headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
    if not path.startswith(("/docs", "/redoc", "/openapi.json")):
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


@app.middleware("http")
async def bulk_setting(request, call_next):
    """?bulk=exclude on any API call: the claim aggregates leave out claims that arrived in bulk dumps
    (queries.bulk_claims). One switch for every endpoint, read by queries.DATA.get()."""
    token = Q.EXCLUDE_BULK.set(request.query_params.get("bulk") == "exclude")
    try:
        return await call_next(request)
    finally:
        Q.EXCLUDE_BULK.reset(token)


LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]")
_HOST = re.compile(r"(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::[0-9]{1,5})?", re.I | re.ASCII)


def allowed_hosts() -> set[str]:
    """This computer's own names, plus ALLOWED_HOSTS. Ports are dropped: any port of an allowed name is fine."""
    names = set(LOCAL_HOSTS)
    for entry in settings.allowed_hosts.split(","):
        entry = entry.strip().lower()
        if entry.count(":") > 1 and not entry.startswith("["):       # a bare IPv6 address
            entry = f"[{entry}]"
        if m := _HOST.fullmatch(entry):
            names.add(m[1])
    return names


class HostCheck:
    """Answer only to the names this dashboard is known by. A hostile web site can point its own name at 127.0.0.1 (DNS
    rebinding); the browser then treats this server as part of that site, so its pages could read and change the
    watchlist. Such a request carries the site's name in Host. Starlette's TrustedHostMiddleware is not used: older
    releases split "[::1]:8000" at the first colon."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            values = [v for k, v in scope["headers"] if k == b"host"]
            m = _HOST.fullmatch(values[0].decode("latin-1")) if len(values) == 1 else None
            if not m or m[1].lower() not in allowed_hosts():
                if scope["type"] == "websocket":
                    return await send({"type": "websocket.close", "code": 1008})
                hint = "" if settings.public else (" To serve it under another name, add the name to ALLOWED_HOSTS "
                                                   "(see .env.example).")
                response = PlainTextResponse("This dashboard does not answer to that host name." + hint, status_code=400,
                                             headers={"Cache-Control": "no-store"})
                security_headers(response.headers, "/")
                return await response(scope, receive, send)
        await self.app(scope, receive, send)


app.add_middleware(HostCheck)          # added last, so it runs first: before anything else looks at the request


if settings.public:
    @app.exception_handler(Exception)
    async def internal_error(request, exc):
        """This one answers from outside every middleware, so it brings its own headers; no detail about the error."""
        response = JSONResponse({"detail": "internal error"}, status_code=500, headers={"Cache-Control": "no-store"})
        security_headers(response.headers, request.url.path)
        return response


@app.get("/favicon.ico", include_in_schema=False)
def favicon_ico():
    """Browsers ask for /favicon.ico whatever the page declares; answer with the SVG icon instead of a 404."""
    from fastapi.responses import FileResponse, Response
    icon = _frontend / "favicon.svg" if _frontend else None
    if not icon or not icon.is_file():
        return Response(status_code=204)
    return FileResponse(icon, media_type="image/svg+xml")


try:
    if settings.public:                    # the default address would find any Redis on the host; AnswerCache does this job
        raise RuntimeError
    import redis
    _redis = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.3)
    _redis.ping()
except Exception:
    _redis = None


def db():
    with Session(engine) as s:
        yield s


def dates(start: Day | None = Query(None), end: Day | None = Query(None)):
    if start and end and start > end:
        raise HTTPException(422, "start is after end")
    return start, end


def cached(s: Session, key: str, fn: Callable[[], object]):
    if _redis is None:
        return fn()
    k = f"v{Q.Data.version(s)}:{'nobulk:' if Q.EXCLUDE_BULK.get() else ''}{key}"
    hit = _redis.get(k)
    if hit:
        return json.loads(hit)
    val = fn()
    _redis.setex(k, settings.cache_ttl_s, json.dumps(val, default=str))
    return val


# ================================================================== platform
@api.get("/health")
def health(s: Session = Depends(db)):
    s.execute(text("select 1"))
    if settings.public:
        return {"ok": True, "db": s.bind.dialect.name}
    pending = s.scalar(select(func.count()).select_from(SearchOutbox).where(SearchOutbox.processed_at.is_(None)))
    return {"db": s.bind.dialect.name, "cache": _redis is not None, "graph": kg.store(s).name,
            "neo4j": redact_obj(kg.store_status()), "search_outbox_pending": pending}


def refresh_status() -> dict | None:
    """What app.scheduler last wrote (db/refresh-status.json), plus when it last touched the file. The database's
    path on this computer and the scheduler's process id stay in the file: the dashboard uses neither."""
    p = Path(settings.refresh_status_path)
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
        st["heartbeat"] = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")
        st.pop("database", None)
        st.pop("pid", None)
        return redact_obj(st)
    except (OSError, ValueError):
        return None


@api.get("/meta")
def meta(s: Session = Depends(db)):
    snap = Q.DATA.get(s)
    news_meta = news_api.meta(s)
    runs = {}
    updated = None
    for r in s.scalars(select(PipelineRun).order_by(PipelineRun.id)):
        runs[r.stage] = {"status": r.status, "finished": Q.ymd(r.finished_at), "error": redact(r.error)}
        if r.status == "ok" and r.finished_at and (updated is None or r.finished_at > updated):
            updated = r.finished_at
    out = {"first": snap.first, "last": snap.last, "leak_sources": snap.sources, "db": s.bind.dialect.name,
            "graph_backend": kg.store(s).name, "stages": runs, "today": date.today().isoformat(),
            "claims": len(snap.claims),
            # the dashboard polls these to notice new data without reloading everything
            # claims and news: either changing tells the dashboard new data arrived
            # read from the database, not the snapshots: a snapshot being rebuilt in the background still carries
            # the old version, and the notice would come a whole poll late
            "data_version": ".".join(str(x) for x in Q.Data.version(s)) + "|" + ".".join(str(x) for x in news_api.NewsData.version(s)),
            # SQLite hands back naive datetimes (stored as UTC); say so, or browsers read them as local time
            "updated_at": (updated if updated.tzinfo else updated.replace(tzinfo=timezone.utc)).isoformat(timespec="seconds") if updated else None,
            "refresh": refresh_status(),
            "health": source_health(s, snap),
            "news": {**news_meta, "bootstrap": BOOTSTRAP["state"], "bootstrap_error": redact(BOOTSTRAP["error"])}}
    if settings.public:                                  # the page still reads these keys, so they stay, empty
        out.update(public=True, built=PUBLIC_BUILT, refresh=None)
        out["stages"] = {k: {**v, "error": None} for k, v in out["stages"].items()}
        out["news"].update(bootstrap="done", bootstrap_error=None)
    return out


def source_health(s: Session, snap) -> dict:
    """What the header and the Sources page warn about: a live crawler gone quiet, news feeds that fail."""
    live = {n for (n,) in s.execute(select(Source.name).where(Source.layer == "leak-site", Source.kind == "api"))}
    failed = []
    try:
        from . import news
        failed = [{"id": f["id"], "title": f["title"], "error": redact(f["error"] or "")[:200], "last_ok": f["last_ok"]}
                  for f in news.feed_status(s) if f["enabled"] and f["status"] == "failed"]
    except Exception as e:                      # news tables missing (old database): no feed health, not an error
        log.debug("feed health: %s", e)
    today = date.today().isoformat()
    if settings.public:                                  # a published copy is as it was when built: nothing "goes quiet"
        today, failed = PUBLIC_BUILT[:10], []
    return {"crawlers": Q.crawler_health(snap, live, today), "quiet_days": Q.QUIET_DAYS, "feeds_failed": failed}


# ================================================================== overview
@api.get("/overview")
def overview(d=Depends(dates), s: Session = Depends(db)):
    return cached(s, f"ov:{d}", lambda: Q.overview(Q.DATA.get(s), *d))


@api.get("/series")
def series(d=Depends(dates), actor: str | None = Query(None, max_length=MAX_NAME), granularity: str | None = Query(None, pattern="^(day|week|month)$"),
           s: Session = Depends(db)):
    return Q.series(Q.DATA.get(s), *d, actor=actor, g=granularity)


@api.get("/actors/top")
def actors_top(d=Depends(dates), limit: int = Query(15, ge=1, le=100), s: Session = Depends(db)):
    return Q.top_actors(Q.DATA.get(s), *d, limit=limit)


@api.get("/actors/matrix")
def actors_matrix(d=Depends(dates), top: int = Query(12, ge=1, le=40), s: Session = Depends(db)):
    return Q.actor_matrix(Q.DATA.get(s), *d, top=top)


@api.get("/countries")
def countries(d=Depends(dates), actor: str | None = Query(None, max_length=MAX_NAME), s: Session = Depends(db)):
    return Q.countries(Q.DATA.get(s), *d, actor=actor)


@api.get("/sectors")
def sectors(d=Depends(dates), actor: str | None = Query(None, max_length=MAX_NAME), s: Session = Depends(db)):
    return Q.sectors(Q.DATA.get(s), *d, actor=actor)


def _multi(name: str, v: str | None, most: int = 60, long: int = 120) -> str | None:
    """A filter that takes one value or a comma-separated list: at most `most` values, each at most `long` characters."""
    if not v:
        return None
    parts = [x.strip() for x in v.split(",") if x.strip()]
    if len(parts) > most:
        raise HTTPException(422, f"{name}: at most {most} values")
    if any(len(x) > long for x in parts):
        raise HTTPException(422, f"{name}: each value is at most {long} characters")
    return ",".join(parts) or None


def claim_filters(actor: str | None = Query(None, max_length=MAX_LIST), country: str | None = Query(None, max_length=MAX_LIST),
                  sector: str | None = Query(None, max_length=MAX_LIST), seen: str | None = Query(None, max_length=MAX_LIST)) -> dict:
    return {"actor": _multi("actor", actor), "country": _multi("country", country), "sector": _multi("sector", sector),
            "seen": _multi("seen", seen)}


@api.get("/claims/facets")
def claims_facets(d=Depends(dates), f: dict = Depends(claim_filters), q: str | None = Query(None, max_length=100),
                  s: Session = Depends(db)):
    """The Claims filter popover: per facet, the values and how many claims each would leave (see queries.claims_facets)."""
    return Q.claims_facets(Q.DATA.get(s), *d, q=q, **f)


@api.get("/claims")
def claims(d=Depends(dates), f: dict = Depends(claim_filters),
           q: str | None = Query(None, max_length=100), limit: int = Query(100, ge=1, le=500),
           offset: int = Query(0, ge=0, le=MAX_OFFSET), s: Session = Depends(db)):
    res = Q.claims_list(Q.DATA.get(s), *d, q=q, limit=limit, offset=offset, **f)
    crime_api.official_for_claims(s, res["rows"])           # "possible official record" badges (crime_org_matches)
    return res


@api.get("/coverage")
def coverage(d=Depends(dates), s: Session = Depends(db)):
    return Q.coverage(Q.DATA.get(s), *d)


# ================================================================== actors
@api.get("/actors")
def actors(d=Depends(dates), q: str | None = Query(None, max_length=80), kind: str | None = Query(None, max_length=40), s: Session = Depends(db)):
    snap = Q.DATA.get(s)
    rows = Q.window(snap, *d)
    c = Counter(r[2] for r in rows)
    total = Counter(r[2] for r in snap.claims)
    first, last = {}, {}
    for r in snap.claims:
        first.setdefault(r[2], r[0]); last[r[2]] = r[0]
    deg = dict(s.execute(select(KgEdge.src, func.count()).where(KgEdge.type.in_(("USES", "EXPLOITS"))).group_by(KgEdge.src)).all())
    out = []
    for a in snap.actors.values():
        if kind and a["kind"] != kind:
            continue
        if a["kind"] == "malware":
            continue
        if q and q.lower() not in a["name"].lower() and not any(q.lower() in x.lower() for x in a["aliases"]):
            continue
        out.append({"id": a["id"], "name": a["name"], "kind": a["kind"], "family": a["family"], "claims": c.get(a["id"], 0),
                    "claims_all": total.get(a["id"], 0), "first": first.get(a["id"]), "last": last.get(a["id"]),
                    "aliases": len(a["aliases"]), "alias_text": " ".join(a["aliases"]).lower(),       # the directory's search box matches names and aliases in the browser
                    "ttps": deg.get(a["id"], 0), "review": a["review"]})
    out.sort(key=lambda x: (-x["claims"], -x["claims_all"], -x["ttps"], x["name"].lower()))
    return {"total": len(out), "rows": out}


@api.get("/actors/{actor_id:path}")
def actor_profile(actor_id: str = PathParam(..., max_length=MAX_NAME), d=Depends(dates), s: Session = Depends(db)):
    a = s.get(Actor, actor_id)
    if not a:
        raise HTTPException(404, f"no actor {actor_id}")
    snap = Q.DATA.get(s)
    start, end = d
    src_name = dict(s.execute(select(Source.id, Source.name)).all())
    src_title = dict(s.execute(select(Source.name, Source.title)).all())
    recs = list(s.scalars(select(ActorRecord).where(ActorRecord.actor_id == actor_id)))
    rec_ids = {r.id for r in recs}
    links = [l for l in s.scalars(select(ErLink).where(ErLink.kind.in_(("actor", "actor-mention", "actor-variant"))))
             if (l.a.startswith("rec:") and int(l.a[4:]) in rec_ids) or (l.b.startswith("rec:") and int(l.b[4:]) in rec_ids)
             or l.b == actor_id or l.a == actor_id]
    members = [{"source": src_name[r.source_id], "source_title": src_title.get(src_name[r.source_id]), "kind": r.record_kind,
                "name": r.name, "key": r.source_key, "aliases": r.aliases or [], "url": r.url} for r in recs]
    # facts
    # a versioned operation (LockBit 3.0) also inherits what sources record for the family as a whole (LockBit)
    root = None
    if a.family:
        root = next((x for x in s.scalars(select(Actor).where(Actor.family == a.family, Actor.id != actor_id))
                     if compact(x.name) == a.family), None)
    facts = defaultdict(list)
    owners = [actor_id] + ([root.id] if root else [])
    for f, r in s.execute(select(ActorFact, ActorRecord).join(ActorRecord).where(ActorRecord.actor_id.in_(owners))):
        inherited = r.actor_id != actor_id
        facts[f.fact].append({"value": f.value, "label": f.label, "category": f.category, "url": f.ref_url,
                              "date": f.ref_date, "inherited": inherited,
                              "source": f"{src_name[r.source_id]} ({root.name} family)" if inherited else src_name[r.source_id]})
    techniques = {}
    for t in facts["technique"]:
        techniques.setdefault(t["value"], {**t, "sources": set()})["sources"].add(t["source"])
    tools = {}
    for t in facts["tool"]:
        k = t["value"].lower()
        e = tools.setdefault(k, {"name": t["value"], "categories": set(), "sources": set(), "url": t["url"]})
        e["categories"].add(t["category"] or "")
        e["sources"].add(t["source"])
    kev = {v.cve: v for v in s.scalars(select(Vulnerability).where(Vulnerability.cve.in_([c["value"] for c in facts["cve"]])))}
    cves = {}
    scores = crime_api.epss_for(s, [c["value"] for c in facts["cve"]])        # FIRST EPSS: probability and percentile, 0..1
    for c in facts["cve"]:
        v = kev.get(c["value"])
        sc = scores.get(c["value"].upper(), {})
        cves.setdefault(c["value"], {"cve": c["value"], "product": c["label"], "vendor": c["category"], "url": c["url"],
                                     "kev_added": v.kev_added if v else None, "kev_ransomware": v.kev_ransomware if v else None,
                                     "epss": sc.get("epss"), "epss_percentile": sc.get("percentile")})
    # graph neighbourhood facts: indicators, reports, wallets, related actors
    edges = list(s.scalars(select(KgEdge).where(or_(KgEdge.src == actor_id, KgEdge.dst == actor_id))))
    nb = {e.dst if e.src == actor_id else e.src: e for e in edges}
    nodes = {n.id: n for n in s.scalars(select(KgNode).where(KgNode.id.in_(list(nb))))} if nb else {}

    def inwin(e):
        return kg._in_window(kg._edge_dict(e), start, end)
    ind = [nodes[i] for i, e in nb.items() if i in nodes and nodes[i].kind == "indicator" and inwin(e)]
    reports = sorted([{"id": i, "title": nodes[i].label, "date": nodes[i].first_seen, "url": (nodes[i].props or {}).get("url"),
                       "source": (nodes[i].props or {}).get("source"), "kind": (nodes[i].props or {}).get("report_kind")}
                      for i, e in nb.items() if i in nodes and nodes[i].kind == "report" and inwin(e)],
                     key=lambda r: r["date"] or "", reverse=True)
    wallets = [{"address": nodes[i].label, "chain": (nodes[i].props or {}).get("chain"), "payments": (nodes[i].props or {}).get("payments", 0),
                "received": (nodes[i].props or {}).get("received", 0), "received_usd": (nodes[i].props or {}).get("received_usd", 0),
                "first": nodes[i].first_seen, "last": nodes[i].last_seen}
               for i, e in nb.items() if i in nodes and nodes[i].kind == "wallet"]
    related = []
    for i, e in nb.items():
        if i in nodes and nodes[i].kind in ("actor", "group", "malware"):
            related.append({"id": i, "name": nodes[i].label, "kind": nodes[i].kind, "relation": e.type,
                            "direction": "out" if e.src == actor_id else "in", "confidence": e.confidence})
    # shared victims: other actors that claimed the same organisations
    orgs = [r[6] for r in snap.claims if r[2] == actor_id and r[6]]
    shared = Counter()
    if orgs:
        oset = set(orgs)
        for r in snap.claims:
            if r[6] in oset and r[2] != actor_id:
                shared[r[2]] += 1
    rows = [r for r in Q.window(snap, start, end) if r[2] == actor_id]
    all_rows = [r for r in snap.claims if r[2] == actor_id]
    recent = Q.claims_list(snap, start, end, actor=actor_id, limit=25)["rows"]
    crime_api.official_for_claims(s, recent)
    return {
        "id": a.id, "name": a.name, "kind": a.kind, "family": a.family, "review": a.review, "aliases": a.aliases or [],
        "family_root": {"id": root.id, "name": root.name} if root else None,
        "claims": len(rows), "claims_all": len(all_rows),
        "first": all_rows[0][0] if all_rows else None, "last": all_rows[-1][0] if all_rows else None,
        "members": members,
        "resolution": [{"a": l.a_label, "b": l.b_label, "method": l.method, "confidence": l.confidence, "evidence": l.evidence,
                        "kind": l.kind} for l in links],
        "series": Q.series(snap, start or (all_rows[0][0] if all_rows else None), end or (all_rows[-1][0] if all_rows else None),
                           actor=actor_id) if all_rows else None,
        "countries": Q.countries(snap, start, end, actor_id)["rows"][:12],
        "sectors": Q.sectors(snap, start, end, actor_id)["rows"][:12],
        "techniques": sorted([{**t, "sources": sorted(t["sources"])} for t in techniques.values()], key=lambda t: t["value"]),
        "tools": sorted([{**t, "categories": sorted(x for x in t["categories"] if x), "sources": sorted(t["sources"])}
                         for t in tools.values()], key=lambda t: t["name"].lower()),
        "cves": sorted(cves.values(), key=lambda c: c["cve"], reverse=True),
        "indicators": {"total": len(ind), "by_type": dict(Counter((n.props or {}).get("ioc_type") for n in ind)),
                       "sample": [{"type": (n.props or {}).get("ioc_type"), "value": (n.props or {}).get("value"),
                                   "context": (n.props or {}).get("context"), "first_seen": n.first_seen}
                                  for n in sorted(ind, key=lambda n: n.first_seen or "", reverse=True)[:40]]},
        "reports": reports[:60], "wallets": wallets, "related": related,
        "shared_victims": [{"id": k, "name": snap.actors.get(k, {}).get("name", k), "orgs": n} for k, n in shared.most_common(10)],
        "recent": recent,
        "crime": crime_api.actor_extras(s, actor_id, start, end),
    }


# ================================================================== timeline
NEWS_MARKS = 300            # above this many stories in the window, the news lane shows counts per period
@api.get("/timeline")
def timeline(d=Depends(dates), actor: str | None = Query(None, max_length=MAX_NAME), s: Session = Depends(db)):
    """Everything dated, on one time axis: claims (counts), news, IoC reports, KEV additions, payments."""
    snap = Q.DATA.get(s)
    start, end = d
    s0, e0 = start or snap.first, end or snap.last
    lanes = {"claims": Q.series(snap, s0, e0, actor=actor)}
    ev = defaultdict(list)
    titles = {n: t or n for n, t in s.execute(select(Source.name, Source.title)).all()}
    if actor:
        nbr = s.execute(select(KgEdge.src, KgEdge.dst, KgEdge.type).where(or_(KgEdge.src == actor, KgEdge.dst == actor))).all()
        ids = {a if a != actor else b for a, b, _ in nbr}
        cve_ids = {i[4:] for i in ids if i.startswith("cve:")}
        rep_ids = {i for i in ids if i.startswith("report:")}
        wal = {i.split(":", 2)[2] for i in ids if i.startswith("wallet:")}
    # news: one mark per story cluster (every article, post and digest about one event), straight from the story
    # tables, so stories that name no known actor still show. With an actor: the stories that name it.
    # Many stories (a year holds thousands) are summarised as stories per period, drawn like the claims lane,
    # with the most covered ones as marks and in the list: thousands of marks made the page slow and unreadable.
    news_all = news_api.timeline_lane(s, s0, e0, actor)
    news_buckets = None
    if len(news_all) > NEWS_MARKS:
        starts = [b["t"] for b in lanes["claims"]["buckets"]]
        counts = Counter()
        for e in news_all:
            i = bisect_right(starts, e["date"]) - 1
            if i >= 0:
                counts[starts[i]] += 1
        news_buckets = [{"t": t, "stories": counts.get(t, 0)} for t in starts]
        # the most covered stories OF EACH PERIOD, then the most covered overall for the places left: ranked over the
        # whole window, the ThreatCluster digests (hundreds of outlets each) pushed every recent story off the lane
        by_period: dict[int, list] = defaultdict(list)
        for e in news_all:
            by_period[bisect_right(starts, e["date"]) - 1].append(e)
        rank = lambda e: (-e["outlets"], -e["docs"], e["date"])
        quota = max(1, NEWS_MARKS // max(1, len(by_period)))
        top = [e for es in by_period.values() for e in sorted(es, key=rank)[:quota]]
        chosen = {e["id"] for e in top}
        top += [e for e in sorted(news_all, key=rank) if e["id"] not in chosen][:max(0, NEWS_MARKS - len(top))]
        ev["news"] = sorted(top[:NEWS_MARKS], key=lambda e: e["date"])
    else:
        ev["news"] = list(news_all)              # a copy: the list is cached and the loop below sorts in place
    for n in s.scalars(select(KgNode).where(KgNode.kind == "report", KgNode.first_seen >= s0, KgNode.first_seen <= e0)):
        p = n.props or {}
        if p.get("report_kind") != "ioc" or (actor and n.id not in rep_ids):
            continue
        ev["ioc_reports"].append(
            {"date": n.first_seen, "label": n.label, "id": n.id, "url": p.get("url"), "source": titles.get(p.get("source"), p.get("source"))})
    qv = select(Vulnerability).where(Vulnerability.kev_added >= s0, Vulnerability.kev_added <= e0)
    if actor:
        qv = qv.where(Vulnerability.cve.in_(cve_ids or {"-"}))
    else:
        qv = qv.where(Vulnerability.kev_ransomware == "Known")
    for v in s.scalars(qv):
        ev["kev"].append({"date": v.kev_added, "label": f"{v.cve} {v.vendor} {v.product}", "id": f"cve:{v.cve}",
                          "url": f"https://nvd.nist.gov/vuln/detail/{v.cve}", "source": "CISA KEV"})
    qt = select(WalletTx).where(WalletTx.time.is_not(None))
    if actor:
        qt = qt.where(WalletTx.address.in_(wal or {"-"}))
    for t in s.scalars(qt):
        dd = Q.ymd(t.time)
        if s0 <= dd <= e0:
            ev["payments"].append({"date": dd, "label": f"{t.amount:.4f} BTC" + (f" (${t.usd:,.0f})" if t.usd else ""),
                                   "id": f"wallet:{t.chain}:{t.address}", "amount": t.amount, "usd": t.usd, "txid": t.txid,
                                   "url": f"https://mempool.space/tx/{t.txid}" if t.chain == "btc" else None, "source": "Bitcoin ledger"})
    # official records: SEC 8-K Item 1.05 filings and the largest HHS breaches (crime statistics)
    ev["official"] = crime_api.official_lane(s, s0, e0, actor)
    for k in ev:
        ev[k].sort(key=lambda x: x["date"])
    lanes.update({k: ev.get(k, []) for k in ("news", "ioc_reports", "kev", "payments", "official")})   # always every lane
    return {"start": s0, "end": e0, "actor": actor, "lanes": lanes,
            "news_total": len(news_all), "news_buckets": news_buckets, "news_marks": NEWS_MARKS,
            "events": [e for e in Q.EVENTS if s0 <= e["date"] <= e0 and (not actor or e["actor"] == actor)]}


# ================================================================== graph
@api.get("/graph/neighborhood")
def graph_neighborhood(id: str = Query(..., max_length=240), d=Depends(dates),
                       expand: list[Name] = Query(default=[], max_length=200),
                       caps: str = Query("", max_length=200, pattern=r"^([a-z]+:\d{1,3})?(,[a-z]+:\d{1,3})*$"),
                       s: Session = Depends(db)):
    """caps=victim:300 shows more of one kind (the UI's "+N more" nodes)."""
    gs = kg.store(s)
    if not gs.nodes([id]):
        raise HTTPException(404, f"no node {id}")
    cap = {k: min(int(v), 300) for k, v in (x.split(":") for x in caps.split(",") if x)}
    return kg.neighborhood(gs, id, *d, caps=cap, expand=expand[:20])


@api.get("/graph/path")
def graph_path(a: str = Query(..., max_length=240), b: str = Query(..., max_length=240), d=Depends(dates),
               max_hops: int = Query(5, ge=1, le=6), s: Session = Depends(db)):
    return kg.shortest_path(kg.store(s), a, b, max_hops=max_hops, start=d[0], end=d[1])


@api.get("/graph/search")
def graph_search(q: str = Query(..., min_length=2, max_length=100), kinds: list[Name] = Query(default=[], max_length=40),
                 limit: int = Query(20, ge=1, le=50), s: Session = Depends(db)):
    return kg.store(s).search(q, kinds or None, limit)


@api.get("/graph/stats")
def graph_stats(s: Session = Depends(db)):
    gs = kg.store(s)
    neo4j = redact_obj(kg.store_status())
    if settings.public:
        neo4j = {"configured": False, "connected": False, "error": None}
    return {"backend": gs.name, "neo4j": neo4j, **gs.counts()}


# ================================================================== sources, pipeline, resolution
@api.get("/sources")
def sources(s: Session = Depends(db)):
    coll_counts = dict(s.execute(select(StixMember.collection, func.count()).group_by(StixMember.collection)).all())
    out = []
    counts = {
        "posts": dict(s.execute(select(Source.name, func.count()).join(Sighting, Sighting.source_id == Source.id)
                                .group_by(Source.name)).all()),
        "documents": dict(s.execute(select(Source.name, func.count()).join(Document, Document.source_id == Source.id).group_by(Source.name)).all()),
        "reports": dict(s.execute(select(Source.name, func.count()).join(Report, Report.source_id == Source.id).group_by(Source.name)).all()),
        "indicators": dict(s.execute(select(Source.name, func.count()).join(Report, Report.source_id == Source.id)
                                     .join(Indicator, Indicator.report_id == Report.id).group_by(Source.name)).all()),
        "actor_records": dict(s.execute(select(Source.name, func.count()).join(ActorRecord, ActorRecord.source_id == Source.id).group_by(Source.name)).all()),
        "wallets": dict(s.execute(select(Source.name, func.count()).join(Wallet, Wallet.source_id == Source.id).group_by(Source.name)).all()),
        "payments": dict(s.execute(select(Source.name, func.count()).join(WalletTx, WalletTx.source_id == Source.id).group_by(Source.name)).all()),
    }
    coll_of = {"ransomwatch": ["leak-ransomwatch"], "threatcluster": ["leak-threatcluster"], "ransomlook": ["leak-ransomlook"],
               "ransomwarelive": ["leak-ransomwarelive"],
               "threatcluster-incidents": ["incidents-threatcluster"], "talos-iocs": ["iocs-talos"], "unit42-iocs": ["iocs-unit42"],
               "eset-iocs": ["iocs-eset"], "mitre-attack": ["attack-enterprise"], "misp-galaxy": ["misp-ransomware"],
               "ransomware-tool-matrix": ["tool-matrix"], "ransomware-vuln-matrix": ["vuln-matrix"], "cisa-kev": ["cisa-kev"],
               "ransomwhere": ["wallets"], "ransomlook-crypto": ["wallets"], "ledger-btc": ["wallets"],
               "web-news": ["web-text"], "web-research": ["web-text"], "web-social": ["web-text"], "web-linkedin": ["web-text"]}
    raw = Path(__file__).resolve().parents[2] / "data" / "raw"
    crime_rows = crime_api.source_counts(s)          # the statistics layer: rows per dataset
    for src in s.scalars(select(Source).order_by(Source.layer, Source.name)):
        recs = {k: v[src.name] for k, v in counts.items() if src.name in v}
        if src.name in crime_rows:
            unit, n = crime_rows[src.name]
            recs[unit] = n
        if src.name == "cisa-kev":
            recs["vulnerabilities"] = s.scalar(select(func.count()).select_from(Vulnerability))
        meta = None
        for ds in (src.name, {"ransomwatch": "ransomwatch", "threatcluster": "threatcluster-victims"}.get(src.name)):
            if ds and (raw / ds / "SOURCE.json").exists():
                meta = json.loads((raw / ds / "SOURCE.json").read_text(encoding="utf-8"))
                break
        out.append({"name": src.name, "title": src.title, "layer": src.layer, "license": src.license, "homepage": src.base_url,
                    "kind": src.kind, "records": recs, "retrieved": (meta or {}).get("retrieved_at"),
                    "files": [{"path": f.get("path"), "upstream": f.get("upstream_url"), "sha256": f.get("sha256"), "filter": f.get("filter"),
                               "stored": f.get("stored", True)} for f in (meta or {}).get("files", [])][:30],
                    "publisher": (meta or {}).get("publisher"), "what_it_is": (meta or {}).get("what_it_is"),
                    "caveats": (meta or {}).get("caveats") or [],
                    "collections": [{"name": c, "id": collection_uuid(c), "objects": coll_counts.get(c, 0)}
                                    for c in coll_of.get(src.name, [])]})
    derived = [{"name": c, "id": collection_uuid(c), "objects": coll_counts.get(c, 0), "description": COLLECTIONS[c]}
               for c in ("reference", "resolved", "derived")]
    return {"sources": out, "derived_collections": derived}


@api.get("/pipeline")
def pipeline(s: Session = Depends(db)):
    last = {}
    for r in s.scalars(select(PipelineRun).order_by(PipelineRun.id)):
        last[r.stage] = {"stage": r.stage, "status": r.status, "started": str(r.started_at)[:19], "finished": str(r.finished_at)[:19]
                         if r.finished_at else None, "stats": redact_obj(r.stats), "error": redact(r.error)}
        if settings.public:
            last[r.stage].update(stats=public.without_errors(last[r.stage]["stats"]), error=None)
    return list(last.values())


@api.get("/resolution")
def resolution(kind: str | None = Query(None, pattern="^(actor|actor-mention|actor-variant|claim|org|wallet|indicator)$"),
               method: str | None = Query(None, max_length=60), max_confidence: int = Query(100, ge=0, le=100),
               q: str | None = Query(None, max_length=80), limit: int = Query(100, ge=1, le=500),
               offset: int = Query(0, ge=0, le=MAX_OFFSET), s: Session = Depends(db)):
    qq = select(ErLink).where(ErLink.confidence <= max_confidence)
    if kind:
        qq = qq.where(ErLink.kind == kind)
    if method:
        qq = qq.where(ErLink.method == method)
    if q:
        like = f"%{q.lower()}%"
        qq = qq.where(or_(func.lower(ErLink.a_label).like(like), func.lower(ErLink.b_label).like(like)))
    total = s.scalar(select(func.count()).select_from(qq.subquery()))
    rows = s.scalars(qq.order_by(ErLink.confidence, ErLink.id).offset(offset).limit(limit))
    summary = [{"kind": k, "method": m, "links": n, "min_conf": lo, "max_conf": hi} for k, m, n, lo, hi in s.execute(
        select(ErLink.kind, ErLink.method, func.count(), func.min(ErLink.confidence), func.max(ErLink.confidence))
        .group_by(ErLink.kind, ErLink.method).order_by(ErLink.kind, func.count().desc()))]
    review = s.scalar(select(PipelineRun.stats).where(PipelineRun.stage == "resolve-actors", PipelineRun.status == "ok")
                      .order_by(PipelineRun.id.desc()).limit(1)) or {}
    return {"total": total, "summary": summary,
            "rows": [{"kind": l.kind, "a": l.a_label, "b": l.b_label, "method": l.method, "confidence": l.confidence,
                      "evidence": l.evidence} for l in rows],
            "blocked": review.get("review", []), "unresolved_names": review.get("unresolved", []),
            "flagged_actors": [{"id": a.id, "name": a.name, "review": a.review} for a in s.scalars(select(Actor).where(Actor.review.is_not(None)))]}


@api.get("/quality")
def quality(s: Session = Depends(db)):
    def last(stage):
        return s.scalar(select(PipelineRun.stats).where(PipelineRun.stage == stage, PipelineRun.status == "ok")
                        .order_by(PipelineRun.id.desc()).limit(1)) or {}
    load = last("load")
    snap = Q.DATA.get(s)
    return {"extraction": last("extract"), "victims": last("resolve-victims"), "actors": {k: v for k, v in last("resolve-actors").items()
                                                                                       if k not in ("review", "unresolved")},
            "stix": {k: v for k, v in last("stix").items()}, "graph": last("graph"),
            "wallets_rejected": list({(w["address"], w.get("family")): w
                                      for w in (load.get("misp-galaxy") or {}).get("wallets_rejected", [])}.values()),
            "coverage": Q.coverage(snap, None, None)}


@api.get("/documents/by-ref")
def document_by_ref(ref: str = Query(..., max_length=240), s: Session = Depends(db)):
    """A report's text with what the extractor found, by graph id (news:<cluster> or report:<stix id>)."""
    if ref.startswith("news:"):
        d = s.scalar(select(Document).where(Document.kind == "incident-report", Document.source_key == ref[5:]))
    elif ref.startswith("web:"):
        d = s.scalar(select(Document).where(Document.kind.in_(news_api.TEXT_KINDS), Document.source_key == ref[4:]))
    elif ref.startswith("report:"):
        r = s.scalar(select(Report).where(Report.stix_id == ref[7:]))
        d = s.get(Document, r.document_id) if r and r.document_id else None
    else:
        d = None
    if not d:
        raise HTTPException(404, "no document for that reference")
    return document(d.id, s)


@api.get("/documents/{doc_id}")
def document(doc_id: int = PathParam(..., ge=0, le=MAX_ID), s: Session = Depends(db)):
    d = s.get(Document, doc_id)
    if not d:
        raise HTTPException(404)
    ex = [{"kind": e.kind, "value": e.value, "norm": e.norm, "start": e.start, "end": e.end, "valid": e.valid, "note": e.note}
          for e in s.scalars(select(Extraction).where(Extraction.document_id == doc_id).order_by(Extraction.start))]
    m = d.meta or {}
    return {"id": d.id, "title": d.title, "text": (d.title or "") + "\n" + (d.body or ""), "published": d.published, "url": d.url,
            "kind": d.kind, "extractions": ex, "source_tags": m.get("entities"), "outlet": m.get("outlet"),
            "author": m.get("author"), "categories": m.get("categories"), "date_estimated": m.get("date_estimated")}


@api.get("/documents")
def documents(d=Depends(dates), actor: str | None = Query(None, max_length=MAX_NAME), min_kinds: int = Query(0, ge=0, le=6),
              limit: int = Query(30, ge=1, le=200), s: Session = Depends(db)):
    """Newest first. min_kinds: only documents where the extractor found at least that many kinds of entity."""
    qq = select(Document).order_by(desc(Document.published), Document.id)
    if min_kinds:
        rich = select(Extraction.document_id).where(Extraction.valid.is_(True)).group_by(Extraction.document_id) \
            .having(func.count(func.distinct(Extraction.kind)) >= min_kinds)
        qq = qq.where(Document.id.in_(rich))
    if d[0]:
        qq = qq.where(Document.published >= d[0])
    if d[1]:
        qq = qq.where(Document.published <= d[1])
    if actor:
        qq = qq.where(Document.id.in_(select(Extraction.document_id).where(Extraction.kind == "actor", Extraction.norm == actor)))
    return [{"id": x.id, "title": x.title, "published": x.published, "kind": x.kind, "url": x.url} for x in s.scalars(qq.limit(limit))]


# ================================================================== search
@api.get("/normalize")
def normalize(q: str = Query("", max_length=200), kind: str | None = Query(None, pattern="^(name|domain|keyword)$")):
    """The query as the search reads it (re-fanged, CVE ids in canonical form, ...). With `kind` it is the watchlist term as
    it would be stored (a domain loses its scheme and www.): the watchlist form uses it to tell, as you type, whether a
    term is already on the list."""
    from . import watchlist
    n = watchlist.normalize(q, kind) if kind else normalize_query(q)
    return {"q": q, "normalized": n, "changed": n != q.strip()}


_SMALL_OUT = ("victim", "wallet", "report")        # kinds with thousands of nodes: found by a query, not read whole
_CLAIM_KEYS: dict = {}                              # id(snapshot) -> (snapshot, [(date, title key, org key, claim row)])


def _claim_keys(snap):
    """Every claim's victim name and organisation id in match_key form, built once per snapshot (kept for the last two)."""
    hit = _CLAIM_KEYS.get(id(snap))
    if hit and hit[0] is snap:
        return hit[1]
    rows = [(r[0], match_key(r[5]), match_key((r[6] or "").removeprefix("org:")), r) for r in snap.claims]
    if len(_CLAIM_KEYS) >= 2:
        _CLAIM_KEYS.pop(next(iter(_CLAIM_KEYS)))
    _CLAIM_KEYS[id(snap)] = (snap, rows)
    return rows


def _search_entities(s: Session, qk: str) -> list[dict]:
    """Graph nodes for the search box, best first (searchnorm.rank_entities): the small kinds (actors, groups, malware, tools,
    CVEs, techniques, ...) are read whole so an alias or "lockbit3" for "LockBit 3.0" is found; victims, wallets and news
    posts are found with a query on the label with spaces, dots, hyphens and underscores removed."""
    nodes = [kg._node_dict(n) for n in s.scalars(select(KgNode).where(KgNode.kind.not_in(_SMALL_OUT)))]
    key = func.lower(KgNode.label)
    for ch in (" ", ".", "-", "_"):
        key = func.replace(key, ch, "")
    big = select(KgNode).where(KgNode.kind.in_(_SMALL_OUT), key.contains(qk, autoescape=True)).order_by(KgNode.id).limit(600)
    nodes += [kg._node_dict(n) for n in s.scalars(big)]
    return rank_entities(qk, nodes, 30)


@api.get("/search")
def search(q: str = Query(..., min_length=2, max_length=100), s: Session = Depends(db)):
    """Postel's law: the query is read liberally (searchnorm.normalize_query). `normalized` is present only when the
    search used something other than what was typed, so the page can say "Searching for ...".
    Names are compared with spaces, dots, hyphens and underscores removed (match_key). Order: exact name or alias of an
    actor, CVE, wallet ... first, then names that start with the query, then the rest (`entities`, each with `match`);
    `claims` are the leak-site listings whose victim name matches (exact, then prefix, then contains; newest first);
    `stories` are news."""
    raw, q = q, normalize_query(q) or q.strip()
    qk = match_key(q)
    snap = Q.DATA.get(s)
    hits = rank_claims(qk, _claim_keys(snap)) if qk else []
    out = {"entities": _search_entities(s, qk) if qk else [], "stories": news_api.search(s, q),
           "claims": [{"date": r[0], "victim": r[5], "actor": r[2], "actor_name": snap.actors.get(r[2], {}).get("name", r[2]),
                       "country": r[3], "sector": r[4], "sources": Q.srcs(snap, r[7])} for r in hits[:100]],
           "claims_total": len(hits)}
    if q != raw.strip():
        out["normalized"] = q
    return out


app.include_router(api)
app.include_router(news_api.make_router(db, cached, public=settings.public))
app.include_router(crime_api.make_router(db, cached))
from . import insights_api  # noqa: E402
app.include_router(insights_api.make_router(db, cached))
app.include_router(whatsnew.make_router(db))
from . import watchlist  # noqa: E402
if not settings.public:                  # one person's list, and the only thing on this server that writes
    app.include_router(watchlist.make_router(db))

from .taxii import router as taxii_router  # noqa: E402

app.include_router(taxii_router)

_ext_dir = Path(__file__).resolve().parents[2] / "docs" / "stix-extensions"
if _ext_dir.is_dir():                     # JSON Schemas for this platform's STIX extension-definitions
    app.mount("/stix-extensions", StaticFiles(directory=_ext_dir), name="stix-extensions")

# Serve the dashboard last so /api, /taxii2 and /docs win.
_frontend = next((p for p in [Path(settings.frontend_dir) if settings.frontend_dir else None,
                              Path(__file__).resolve().parents[2] / "frontend",
                              Path(__file__).resolve().parents[1] / "frontend"] if p and p.is_dir()), None)
if _frontend and settings.public:
    _index, _index_etag = public.marked_index(_frontend)

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
    def public_index(request: Request):
        headers = {"ETag": _index_etag, "Cache-Control": "no-cache"}
        if _index_etag in request.headers.get("if-none-match", ""):
            return Response(status_code=304, headers=headers)
        return Response(_index, media_type="text/html; charset=utf-8", headers=headers)

if _frontend:
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="dashboard")
