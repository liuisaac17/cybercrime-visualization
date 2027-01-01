"""No key reaches a log, a stored error or an API answer; no private file is served; nothing listens beyond this PC.

Every key here is made up and put together at run time, so this file holds no string a secret scanner would flag.
"""
from __future__ import annotations

import io
import json
import logging
import re
import shutil
from dataclasses import replace
from pathlib import Path
from urllib.parse import unquote

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app import config, pipeline, redact as R, scheduler
from app.models import Base, FeedState, IngestRun, PipelineRun, Source

ROOT = Path(__file__).resolve().parents[2]
BUNDLED = ROOT / "db" / "cti.sqlite"


def _made_up(tag: str) -> str:
    """A value with no recognisable shape: only the exact-value rule can catch it."""
    return "zq" + tag + "7" * 6 + "wv"


KEYS = {name: _made_up(name.replace("_", "").lower()) for name in
        ("RANSOMWARELIVE_API_KEY", "ABUSECH_AUTH_KEY", "GH_TOKEN", "GITHUB_TOKEN", "NEO4J_PASSWORD")}
URL_PASSWORDS = {name: _made_up(name.replace("_", "").lower()) for name in ("DATABASE_URL", "REDIS_URL", "ELASTIC_URL")}
URL_PASSWORDS["DATABASE_URL"] += "@end"                     # written %40 in the URL, quoted decoded by a driver
URLS = {"DATABASE_URL": f"postgresql://cti:{URL_PASSWORDS['DATABASE_URL'].replace('@', '%40')}@db:5432/cti",
        "REDIS_URL": f"redis://:{URL_PASSWORDS['REDIS_URL']}@cache:6379/0",
        "ELASTIC_URL": f"http://elastic:{URL_PASSWORDS['ELASTIC_URL']}@search:9200"}
SHAPED = "gh" + "p_" + "a1" * 18
CANARIES = [*KEYS.values(), *URL_PASSWORDS.values(), SHAPED]
# what a driver or HTTP client might quote: the values bare, in a URL, and one that only its shape gives away
LEAKY = f"refused: {' '.join(CANARIES)} at {' '.join(URLS.values())}"


def _set_secrets(mp: pytest.MonkeyPatch) -> None:
    for name, value in {**KEYS, **URLS}.items():
        mp.setenv(name, value)


@pytest.fixture
def secrets(monkeypatch):
    _set_secrets(monkeypatch)


def _clean(text: str) -> None:
    found = [c for c in CANARIES if c in text]
    assert not found, f"{len(found)} made-up key(s) not hidden in: {text[:400]}"


# ------------------------------------------------------------------ redact()
def test_exact_values_of_the_users_settings(secrets):
    for value in (*KEYS.values(), *URL_PASSWORDS.values()):
        assert R.redact(f"x {value} y") == "x [hidden] y"
    encoded = URL_PASSWORDS["DATABASE_URL"].replace("@", "%40")       # the form written in the URL, too
    assert R.redact(f"got {encoded}.") == "got [hidden]."


def test_longer_value_first_and_short_values_ignored(monkeypatch):
    short, long = _made_up("aa"), _made_up("aa") + "tail"
    monkeypatch.setenv("GH_TOKEN", short)
    monkeypatch.setenv("GITHUB_TOKEN", long)
    assert R.redact(f"<{long}>") == "<[hidden]>"
    monkeypatch.setenv("GH_TOKEN", "abc1234")                # 7 characters
    assert R.redact("abc1234") == "abc1234"


def test_the_documented_default_is_not_a_secret(monkeypatch):
    default = "cybercrime-dashboard"
    monkeypatch.setenv("NEO4J_PASSWORD", default)
    monkeypatch.setenv("DATABASE_URL", f"postgresql://cti:{default}@db/cti")
    path = f"D:/work/{default}/db/cti.sqlite"
    assert R.redact(path) == path


@pytest.mark.parametrize("token", [
    "gh" + "p_" + "a" * 36, "gh" + "o_" + "B1" * 20, "github_" + "pat_" + "a1_" * 12, "AK" + "IA" + "Q" * 16,
    "AI" + "za" + "b" * 35, "xo" + "xb-" + "1234567890-abcdef", "sk_" + "live_" + "c" * 24, "sk-" + "ant-" + "d" * 40,
    "sk-" + "proj-" + "e" * 40, "np" + "m_" + "f" * 36, "py" + "pi-AgE" + "g" * 40,
    "ey" + "J" + "h" * 20 + "." + "i" * 20 + "." + "j" * 20,
])
def test_token_formats(token):
    assert R.redact(f"sent {token}, got 401") == "sent [hidden], got 401"


def test_url_passwords_bearer_and_parameters():
    pw = "s3cret" + "Value9"
    cases = {
        f"postgresql+psycopg://cti:{pw}@localhost:5432/cti": "postgresql+psycopg://cti:[hidden]@localhost:5432/cti",
        f"redis://:{pw}@localhost:6379/0": "redis://:[hidden]@localhost:6379/0",
        f"https://u:{pw}@{pw}@h.example/a": "https://u:[hidden]@h.example/a",
        f"Authorization: Bearer {pw}": "Authorization: Bearer [hidden]",
        f"GET /v1?api_key={pw}&page=2": "GET /v1?api_key=[hidden]&page=2",
        f"?apikey={pw}": "?apikey=[hidden]",
        f"?token={pw}#top": "?token=[hidden]#top",
        f"?access_token={pw}": "?access_token=[hidden]",
        f"host=db password={pw} port=1": "host=db password=[hidden] port=1",
        f"Auth-Key: {pw}": "Auth-Key: [hidden]",
        f"x-api-key: {pw}; accept: json": "x-api-key: [hidden]; accept: json",
        f"{{'X-API-KEY': '{pw}'}}": "{'X-API-KEY': '[hidden]'}",
    }
    for text, expected in cases.items():
        assert R.redact(text) == expected
        assert R.redact(expected) == expected                # redacting twice changes nothing


@pytest.mark.parametrize("text", [
    "", "a plain sentence about a password manager and a token ring", "http://localhost:8000/api/meta",
    "https://medium.com/@someone/post", "https://www.example.com:443/a?b=c@d", "git@github.com:owner/repo.git",
    "https://www.example.com/news/south-koreas-sk-telecom-begin-sim-card-replacement", "bearer instruments were seized",
    "HTTP 503: Service Unavailable", r"C:\work\cybercrime-dashboard\db\cti.sqlite",
])
def test_ordinary_text_is_unchanged(text):
    assert R.redact(text) == text


# ------------------------------------------------------------------ logging
def _logged(emit, name: str = "test.redaction") -> str:
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    log = logging.getLogger(name)
    before = log.level
    log.addHandler(handler)
    log.setLevel(logging.DEBUG)
    try:
        emit(log)
    finally:
        log.removeHandler(handler)
        log.setLevel(before)
    return buf.getvalue()


@pytest.mark.parametrize("emit", [
    pytest.param(lambda log: log.error("failed " + LEAKY), id="in msg"),
    pytest.param(lambda log: log.error("failed: %s (%d) %r", LEAKY, 3, [LEAKY]), id="in args"),
    pytest.param(lambda log: log.error("%(why)s", {"why": LEAKY}), id="in dict args"),
    pytest.param(lambda log: log.error("failed: %s", RuntimeError(LEAKY)), id="an exception as argument"),
    pytest.param(lambda log: log.error(RuntimeError(LEAKY)), id="an exception as message"),
    pytest.param(lambda log: log.error("Auth-Key: %s", SHAPED[4:]), id="split over msg and args"),
    pytest.param(lambda log: log.error("token=%s for %s", SHAPED, "feed"), id="a placeholder after token="),
])
def test_log_lines_are_redacted(secrets, emit):
    out = _logged(emit)
    _clean(out)
    assert SHAPED[4:] not in out and "[hidden]" in out


def test_tracebacks_are_redacted(secrets):
    def emit(log):
        try:
            raise RuntimeError(LEAKY)
        except RuntimeError:
            log.exception("it broke")
            log.debug("traceback", exc_info=True)

    out = _logged(emit)
    _clean(out)
    assert out.count("Traceback") == 2 and "[hidden]" in out


def test_clean_records_are_left_alone():
    error = ValueError("plain")
    seen = []

    def emit(log):
        handler = logging.Handler()
        handler.emit = seen.append
        log.addHandler(handler)
        log.info("%s %d %s", "a", 5, error)
        log.removeHandler(handler)

    assert "a 5 plain" in _logged(emit)
    assert seen[0].msg == "%s %d %s" and seen[0].args == ("a", 5, error) and seen[0].args[2] is error


def test_uvicorn_access_record_still_formats(secrets):
    from uvicorn.logging import AccessFormatter

    path = f"/api/search?q=x&token={KEYS['GH_TOKEN']}&next={SHAPED}"
    args = ("127.0.0.1:5000", "GET", path, "1.1", 200)
    record = logging.getLogger("uvicorn.access").makeRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d', args, None)
    assert len(record.args) == 5 and record.args[4] == 200
    line = AccessFormatter(fmt='%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False).format(record)
    _clean(line)
    assert "token=[hidden]" in line and "200" in line


def test_installing_twice_wraps_once():
    R.install_log_redaction()
    make = logging.getLogRecordFactory()
    R.install_log_redaction()
    assert logging.getLogRecordFactory() is make


# ------------------------------------------------------------------ settings and recorded errors
def test_settings_repr_shows_no_key():
    s = config.Settings(database_url=URLS["DATABASE_URL"], redis_url=URLS["REDIS_URL"], elastic_url=URLS["ELASTIC_URL"],
                        neo4j_password=KEYS["NEO4J_PASSWORD"], ransomwarelive_api_key=KEYS["RANSOMWARELIVE_API_KEY"])
    _clean(repr(s))
    assert "cache_ttl_s" in repr(s)


def test_recorded_errors_are_redacted_before_they_are_cut(secrets, monkeypatch):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    key = KEYS["RANSOMWARELIVE_API_KEY"]

    def straddling(s):                                       # the 2000-character cut falls inside the key
        raise RuntimeError("x" * (2000 - len("RuntimeError: ") - 5) + key)

    def down(s):
        raise RuntimeError(LEAKY)

    with Session(engine) as s:
        with pytest.raises(RuntimeError):
            pipeline._stage(s, "canary", straddling, s)
        error = s.scalar(select(PipelineRun.error))
        assert key[:5] not in error and len(error) == 2000
        pipeline._stage(s, "opendata", lambda: {"ofac": f"failed: {LEAKY}"})
        _clean(json.dumps(s.scalars(select(PipelineRun.stats).where(PipelineRun.stage == "opendata")).one()))
        monkeypatch.setattr(scheduler, "POST_SOURCES", (("ransomlook", down),))
        out = scheduler.pull_posts(s)
    _clean(json.dumps(out))
    assert "[hidden]" in out["ransomlook"]["failed"]


# ------------------------------------------------------------------ the server
@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """The bundled database copied once, with a made-up key in every place an error or a status can come from."""
    if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
        pytest.skip("db/cti.sqlite not available")
    tmp = tmp_path_factory.mktemp("security")
    db = tmp / "cti.sqlite"
    shutil.copy(BUNDLED, db)
    status = tmp / "refresh-status.json"
    status.write_text(json.dumps({
        "pid": 4242, "database": str(db), "running": True, "posts": {"status": "failed", "error": LEAKY},
        "news": {"failed_feeds": {"a-feed": LEAKY}}, "full": {"result": {"crimedata": {"failed": LEAKY}}}}), encoding="utf-8")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("NEWS_BOOTSTRAP", "0")
        from app import api, graph, news
        engine = create_engine(f"sqlite:///{db.as_posix()}")
        mp.setattr(api, "engine", engine)
        mp.setattr(api, "settings", replace(api.settings, refresh_status_path=str(status)))
        mp.setitem(api.BOOTSTRAP, "state", "failed")
        mp.setitem(api.BOOTSTRAP, "error", LEAKY)
        mp.setitem(graph._neo, "error", LEAKY)
        Base.metadata.create_all(engine)
        feed = next(f for f in news.load_feeds() if f.enabled)
        with Session(engine) as s:
            s.add(PipelineRun(stage="zz-canary", status="failed", error=LEAKY, stats={"ofac": f"failed: {LEAKY}"}))
            s.add(IngestRun(source_id=s.scalar(select(Source.id)), status="failed", error=LEAKY))
            state = s.get(FeedState, feed.id) or FeedState(feed_id=feed.id, total=0)
            state.status, state.error = "failed", LEAKY
            s.add(state)
            s.commit()
        _set_secrets(mp)
        with TestClient(api.app, base_url="http://localhost:8000", raise_server_exceptions=False) as c:
            yield c
        engine.dispose()


def _get_routes(client) -> dict[str, list[dict]]:
    """Every GET route under /api and /taxii2 with no path parameter: {path: its query parameters}."""
    paths = client.app.openapi()["paths"]
    return {p: ops["get"].get("parameters", []) for p, ops in paths.items()
            if "get" in ops and "{" not in p and p.startswith(("/api", "/taxii2"))}


def _required(params: list[dict]) -> dict:
    return {p["name"]: "lockbit" for p in params if p["in"] == "query" and p.get("required")}


def test_no_route_gives_away_a_key(client):
    routes = _get_routes(client)
    answered, hidden_in = 0, set()
    for path in [*routes, "/", "/docs"]:
        r = client.get(path, params=_required(routes.get(path, [])))
        _clean(r.text)
        _clean("\n".join(f"{k}: {v}" for k, v in r.headers.items()))
        if r.status_code == 200 and path in routes:
            answered += 1
        if "[hidden]" in r.text:
            hidden_in.add(path)
    assert answered >= 20, f"only {answered} of {len(routes)} routes answered"
    # and the planted errors did reach the answers, or the check above proved nothing
    assert {"/api/meta", "/api/health", "/api/pipeline", "/api/graph/stats"} <= hidden_in, hidden_in


def test_meta_keeps_this_computers_paths_to_itself(client):
    refresh = client.get("/api/meta").json()["refresh"]
    assert refresh["running"] is True and "database" not in refresh and "pid" not in refresh


def _raw_get(app, raw_path: str) -> tuple[int, bytes]:
    """GET with the path exactly as written: a test client would tidy "/../" away before the server saw it."""
    sent: list[dict] = []
    incoming = [{"type": "http.request", "body": b"", "more_body": False}]
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": unquote(raw_path), "raw_path": raw_path.encode(), "query_string": b"", "root_path": "",
             "headers": [(b"host", b"localhost:8000")], "client": ("127.0.0.1", 50000), "server": ("localhost", 8000)}

    async def call():
        done = anyio.Event()

        async def receive():
            if incoming:
                return incoming.pop()
            await done.wait()                                # a disconnect any earlier would abort the response
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                done.set()

        await app(scope, receive, send)

    anyio.run(call)
    return sent[0]["status"], b"".join(m.get("body", b"") for m in sent[1:])


PRIVATE = ["/.env", "/.env.example", "/.git/config", "/../.env", "/../.env.example", "/%2e%2e/.env",
           "/%2e%2e/.env.example", "/..%5c.env", "/..%5c.env.example", "/db/cti.sqlite", "/../db/cti.sqlite",
           "/%2e%2e/db/cti.sqlite", "/backend/app/config.py", "/../backend/app/config.py",
           "/stix-extensions/../../.env", "/stix-extensions/../../.env.example",
           "/stix-extensions/%2e%2e/%2e%2e/.env.example", "/stix-extensions/..%5c..%5c.env.example"]


def test_private_files_are_not_served(client):
    status, body = _raw_get(client.app, "/favicon.svg")      # the helper does reach the static files
    assert status == 200 and b"<svg" in body
    for path in PRIVATE:
        status, body = _raw_get(client.app, path)
        assert status in (400, 403, 404), f"{path} answered {status}: {body[:60]!r}"


def test_other_web_pages_cannot_read_the_api(client):
    foreign = {"Origin": "https://evil.example"}
    assert "access-control-allow-origin" not in client.get("/api/meta", headers=foreign).headers
    preflight = client.options("/api/watchlist", headers={**foreign, "Access-Control-Request-Method": "DELETE"})
    assert "access-control-allow-origin" not in preflight.headers
    own = client.get("/api/health", headers={"Origin": "http://localhost:5173"}).headers     # the check can see it
    assert own["access-control-allow-origin"] == "http://localhost:5173"


HOSTILE = ["' OR 1=1 --", '"><script>alert(1)</script>', "a" * 10_000, "lock\x00bit", "%'; drop table victims; --"]


def test_hostile_queries_are_harmless(client):
    routes = {p: q for p, q in _get_routes(client).items() if re.search(r"search|series", p)}
    assert {"/api/search", "/api/series", "/api/graph/search"} <= set(routes)
    tried = 0
    for path, params in routes.items():
        for name in (p["name"] for p in params if p["in"] == "query"):
            for value in HOSTILE:
                r = client.get(path, params={**_required(params), name: value})
                tried += 1
                assert r.status_code < 500, f"{path} {name}={value[:40]!r} -> {r.status_code}"
                assert r.headers["content-type"].startswith("application/json"), (path, name, r.headers["content-type"])
    assert tried >= 25


# ------------------------------------------------------------------ nothing listens beyond this computer
def test_start_scripts_and_compose_ports_bind_to_this_computer_only():
    commands = 0
    for f in [*ROOT.glob("*.bat"), *ROOT.glob("*.sh"), *ROOT.glob("*.ps1"), *ROOT.glob("scripts/*.ps1")]:
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            assert "0.0.0.0" not in line, f"{f.name}: {line.strip()}"
            if re.search(r"-m uvicorn|^\s*(exec )?uvicorn ", line) and not line.lstrip().startswith("#"):
                commands += 1
                assert "--host 127.0.0.1" in line, f"{f.name}: {line.strip()}"
    assert commands >= 2, "found no start command to check"
    ports = 0
    for f in ROOT.glob("docker-compose*.yml"):
        for block in re.findall(r"^\s*ports:[ \t]*(\[.*?\]|(?:\n[ \t]*-[^\n]*)+)", f.read_text(encoding="utf-8"), re.M):
            entries = re.findall(r"[\d.]*:?\d+:\d+", block)
            assert entries, f"{f.name}: unreadable ports {block!r}"
            for entry in entries:
                ports += 1
                assert entry.startswith("127.0.0.1:"), f"{f.name}: {entry}"
    assert ports >= 6, "found no published ports to check"


def test_no_error_text_is_cut_before_it_is_redacted():
    """Half a key is still a leak, and a cut one no longer matches its exact value. So in the code that stores or serves
    errors, str(e)[:200] must be redact(str(e))[:200]. Command-line output only (print) is not covered here."""
    import re
    app_dir = Path(__file__).resolve().parents[1] / "app"
    raw = re.compile(r"(?<!redact\()(?:str|repr)\(e\)\)?\[:|\{e\}\"\[:")
    cli_only = {"dbsetup.py", "opendata.py", "linkcheck.py"}
    bad = [f"{f.name}:{n}" for f in sorted(app_dir.glob("*.py")) if f.name not in cli_only
           for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
           if raw.search(line) and "row.update(verdict=" not in line]        # news.py's feed checker prints a table
    assert not bad, f"redact before cutting: {bad}"
