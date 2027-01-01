"""Public mode (PUBLIC_MODE=1): a read-only copy of the dashboard that anyone online may open.

The copy is meant to be worthless to break into: it holds no keys, no watchlist and no raw records (scripts/build_public.py
makes its database), it cannot write, and it can be thrown away and redeployed. This module holds what the API does
differently in that mode; without PUBLIC_MODE nothing here is used. See docs/public-hosting.md.

  start_check()   refuse to start with settings or a database a public server must not have
  read_only_engine()   the database opened read-only and immutable, and query_only on top
  Limits          GET and HEAD only, short addresses, Cache-Control for the CDN
  Work            a cap on answers being computed, so that a flood cannot stall the pages
  AnswerCache     no unknown query parameters; identical questions are computed once and remembered

Per-visitor rate limits are NOT here: behind a proxy or a CDN this process does not know the visitor's address, so that
limit belongs to the proxy (deploy/nginx.public.conf). What is here protects the process itself, whoever is asking.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import parse_qsl

from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url

# A public server has no business holding any of these: they would be lost with it.
FORBIDDEN_SETTINGS = ("RANSOMWARELIVE_API_KEY", "ABUSECH_AUTH_KEY", "GITHUB_TOKEN", "GH_TOKEN", "NEO4J_URI",
                      "NEO4J_PASSWORD", "ELASTIC_URL", "REDIS_URL")
EMPTY_TABLES = ("watch_terms", "raw_records", "crime_crypto_hacks")   # must hold nothing in a public database
BUILD_FORMAT = 1
MAX_QUERY_BYTES = 4096
MAX_PATH_BYTES = 1024
GUARDED = ("/api", "/taxii2")
AT_ONCE = 3                                 # answers computed at the same moment (class Work)


# ------------------------------------------------------------------ start-up
def refuse(why: str) -> None:
    """One line, no traceback, and never a value: a path or a key must not end up in a host's logs."""
    sys.exit(f"public mode: not starting: {why}")


def max_active() -> int:
    raw = os.environ.get("PUBLIC_MAX_ACTIVE") or "24"
    if not raw.isdigit() or int(raw) < 1:
        refuse("PUBLIC_MAX_ACTIVE must be a whole number, 1 or more")
    return int(raw)


def database_file(url: str) -> Path | None:
    try:
        u = make_url(url)
    except Exception:                                   # noqa: BLE001 - an unreadable URL is not a SQLite file
        return None
    if u.get_backend_name() != "sqlite" or not u.database or u.database == ":memory:" or u.query:
        return None
    return Path(u.database) if Path(u.database).is_file() else None


def read_only_uri(db: Path) -> str:
    """immutable=1: SQLite takes no locks and writes no -wal/-shm files, so the file can sit on a read-only disk.
    as_uri() percent-encodes spaces, "#", "?" and "%" in the path."""
    return db.resolve().as_uri() + "?mode=ro&immutable=1"


def build_date(db: Path) -> str:
    """The `built` stamp of a database made by scripts/build_public.py; refuses anything else, such as db/cti.sqlite."""
    try:
        c = sqlite3.connect(read_only_uri(db), uri=True)
        try:
            tables = {r[0] for r in c.execute("select name from sqlite_master where type = 'table'")}
            if "public_build" not in tables:
                refuse("the database is not a public build (make one with scripts/build_public.py)")
            rows = c.execute("select format, built from public_build").fetchall()
            if len(rows) != 1 or rows[0][0] != BUILD_FORMAT or not rows[0][1]:
                refuse("the database's public_build record is missing or of another format")
            for table in EMPTY_TABLES:
                if table in tables and c.execute(f"select 1 from {table} limit 1").fetchone():
                    refuse(f"the database is not a public build: table {table} is not empty")
        finally:
            c.close()
    except sqlite3.Error:
        refuse("the database cannot be read")
    return str(rows[0][1])


def start_check(database_url: str, allowed_hosts: str) -> str:
    """The build date of the database, or exit. Only names of settings are ever printed."""
    db = database_file(database_url)
    if db is None:
        refuse("DATABASE_URL is not a SQLite file that exists")
    if not any(h.strip() for h in allowed_hosts.split(",")):
        refuse("ALLOWED_HOSTS is empty: set it to the public host name")
    held = [name for name in FORBIDDEN_SETTINGS if os.environ.get(name)]
    if held:
        refuse("unset " + ", ".join(held) + ": a public server must not hold them")
    max_active()
    return build_date(db)


def read_only_engine(database_url: str):
    uri = read_only_uri(database_file(database_url))
    engine = create_engine(database_url, pool_size=8, max_overflow=max_active() + 4,
                           creator=lambda: sqlite3.connect(uri, uri=True, check_same_thread=False))

    @event.listens_for(engine, "connect")
    def query_only(conn, _record):                      # a second lock on the same door, and for any ATTACHed file
        conn.execute("pragma query_only=1")
    return engine


# ------------------------------------------------------------------ the page
def marked_index(frontend: Path) -> tuple[bytes, str]:
    """index.html with data-public="1" on <html> (core.js reads it), and its ETag. Made once: the copy never changes."""
    page = (frontend / "index.html").read_text(encoding="utf-8")
    page, n = re.subn(r"<html\b", '<html data-public="1"', page, count=1)
    if not n:
        refuse("frontend/index.html has no <html> tag to mark")
    body = page.encode("utf-8")
    return body, '"' + hashlib.sha256(body).hexdigest()[:32] + '"'


def without_errors(value):
    """A stored stats object without its error texts and set-up hints (they can quote paths, hosts or key names)."""
    if isinstance(value, dict):
        return {k: without_errors(v) for k, v in value.items() if not re.search(r"error|skipped|detail", k, re.I)}
    if isinstance(value, list):
        return [without_errors(v) for v in value]
    return value


# ------------------------------------------------------------------ ASGI
def guarded(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in GUARDED)


async def reply(send, status: int, detail: str, extra: list | None = None) -> None:
    body = json.dumps({"detail": detail}).encode()
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
               (b"cache-control", b"no-store"), *(extra or [])]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


def cache_control(path: str, method: str, status: int) -> str | None:
    """What a browser or a CDN may keep. None leaves the static files' own "no-cache" + ETag alone."""
    if status >= 400:
        return "no-store"
    if not guarded(path):
        return None
    if method != "GET" or status != 200 or not path.startswith("/api/"):
        return "no-store"                               # /taxii2 varies by Accept; redirects are not worth keeping
    return f"public, max-age=60, s-maxage={60 if path == '/api/meta' else 600}"    # meta holds today's date


class Limits:
    """The outer door. Refuses before routing and before reading any body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        method, path = scope["method"], scope["path"]
        if method not in ("GET", "HEAD"):
            return await reply(send, 405, "this copy is read-only", [(b"allow", b"GET, HEAD")])
        if len(scope.get("query_string", b"")) > MAX_QUERY_BYTES or len(scope.get("raw_path") or path.encode()) > MAX_PATH_BYTES:
            return await reply(send, 414, "the address is too long")
        await self.app(scope, receive, self._headers(send, path, method))

    def _headers(self, send, path: str, method: str):
        async def wrapped(message):
            if message["type"] == "http.response.start":
                value = cache_control(path, method, message["status"])
                if value:
                    headers = [(k, v) for k, v in message["headers"] if k.lower() != b"cache-control"]
                    message = {**message, "headers": [*headers, (b"cache-control", value.encode())]}
            await send(message)
        return wrapped


class Work:
    """Answers that have to be computed: `at_once` at a time, the rest wait in a queue, and beyond `limit` (running and
    waiting together) a request is refused at once. Python computes one thing at a time, so 24 searches side by side
    finish no sooner than in turn, and meanwhile even a plain page waits seconds. Inside AnswerCache: a remembered answer
    costs nothing and is given however busy the server is."""

    def __init__(self, app, limit: int = 24, at_once: int = AT_ONCE):
        self.app, self.limit, self.active, self.turn = app, limit, 0, asyncio.Semaphore(at_once)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not guarded(scope["path"]):
            return await self.app(scope, receive, send)
        if self.active >= self.limit:
            return await reply(send, 503, "the server is busy; try again", [(b"retry-after", b"2")])
        self.active += 1
        try:
            async with self.turn:
                await self.app(scope, receive, send)
        finally:
            self.active -= 1


def query_names(openapi: dict) -> list[tuple[re.Pattern, dict[str, bool]]]:
    """For each /api route: a pattern for its path and {query parameter name: may it repeat}. Read from the routes'
    own schema, so a new parameter needs no list here. Paths without {..} come first, as they do in routing."""
    out = []
    for path, operations in sorted(openapi["paths"].items(), key=lambda p: "{" in p[0]):
        if not path.startswith("/api/") or "get" not in operations:
            continue
        names = {p["name"]: '"array"' in json.dumps(p.get("schema", {}))
                 for p in operations["get"].get("parameters", []) if p["in"] == "query"}
        rx = "".join(".+" if part.startswith("{") else re.escape(part) for part in re.split(r"(\{[^}]*\})", path))
        out.append((re.compile(rx), names))
    return out


class AnswerCache:
    """Inside Limits and the security headers, outside gzip (so what is remembered is what goes on the wire).

    1. A query parameter the route does not declare is refused: "?x=1", "?x=2" ... must not each reach the database.
    2. Successful answers are remembered (64 MB in all, 4 MB each, at most 10 minutes: some depend on today's date;
       /api/meta one minute). The database is immutable, so nothing else can make them stale.
    3. Identical requests in flight wait for the first one."""

    def __init__(self, app, owner=None, max_bytes: int = 64 << 20, max_entry: int = 4 << 20, ttl: float = 600.0):
        self.app, self.owner, self.max_bytes, self.max_entry, self.ttl = app, owner, max_bytes, max_entry, ttl
        self.entries: OrderedDict = OrderedDict()       # key -> (expires, size, status, headers, body)
        self.size = 0
        self.waiting: dict = {}
        self._names = None

    def declared(self, path: str) -> dict[str, bool] | None:
        if self._names is None:
            self._names = query_names(self.owner.openapi())
        return next((names for rx, names in self._names if rx.fullmatch(path)), None)

    def objection(self, path: str, pairs: list[tuple[str, str]]) -> str | None:
        names = self.declared(path)
        if names is None:                               # no such route: let the router answer 404
            return None
        seen = set()
        for k, v in pairs:
            if k == "bulk" and v != "exclude":
                return "bulk can only be 'exclude'"
            if k != "bulk" and k not in names:
                return "unknown query parameter"
            if k in seen and not names.get(k):
                return "a query parameter is given more than once"
            seen.add(k)
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        path = scope["path"]
        pairs = parse_qsl(scope.get("query_string", b"").decode("latin-1"), keep_blank_values=True)
        why = self.objection(path, pairs)
        if why:
            return await reply(send, 422, why)
        if scope["method"] != "GET":
            return await self.app(scope, receive, send)
        accept = b",".join(v for k, v in scope["headers"] if k == b"accept-encoding")
        # sorted by name only: the order of repeated values can matter
        key = (path, tuple(sorted(pairs, key=lambda p: p[0])), b"gzip" in accept)
        answer = await self.answer(key, scope, receive)
        _, _, status, headers, body = answer
        await send({"type": "http.response.start", "status": status, "headers": list(headers)})
        await send({"type": "http.response.body", "body": body})

    async def answer(self, key, scope, receive) -> tuple:
        while True:
            hit = self.entries.get(key)
            if hit and hit[0] > time.monotonic():
                self.entries.move_to_end(key)
                return hit
            if key not in self.waiting:
                break
            done = await asyncio.shield(self.waiting[key])
            if done:
                return done
        future = self.waiting[key] = asyncio.get_running_loop().create_future()
        result = None
        try:
            result = await self.compute(scope, receive)
            self.remember(key, result)
            return result
        finally:                                        # on an error the waiters get None and one of them tries again
            del self.waiting[key]
            future.set_result(result)

    async def compute(self, scope, receive) -> tuple:
        status, headers, chunks = 500, [], []

        async def collect(message):
            nonlocal status, headers
            if message["type"] == "http.response.start":
                status, headers = message["status"], list(message["headers"])
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))
        await self.app(scope, receive, collect)
        body = b"".join(chunks)
        if not any(k.lower() == b"vary" for k, _ in headers):
            headers.append((b"vary", b"Accept-Encoding"))
        ttl = min(self.ttl, 60.0) if scope["path"] == "/api/meta" else self.ttl
        size = len(body) + len(scope.get("query_string", b"")) + 1024     # the key counts too: queries can be long
        return (time.monotonic() + ttl, size, status, headers, body)

    def remember(self, key, result: tuple) -> None:
        _, size, status, _, body = result
        if status != 200 or len(body) > self.max_entry:
            return
        if key in self.entries:
            self.size -= self.entries.pop(key)[1]
        self.entries[key] = result
        self.size += size
        while self.size > self.max_bytes and self.entries:
            self.size -= self.entries.popitem(last=False)[1][1]
