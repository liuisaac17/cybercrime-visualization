"""What a hostile web page, request or feed must not be able to do: reach the server under another name (DNS
rebinding), crash it with impossible values, have it store script links, expand XML entities, fetch this computer's
own network, or unpack a compression bomb. Each has its ordinary use checked beside it. No network."""
from __future__ import annotations

import base64
import gzip
import shutil
import socket
import zlib
from dataclasses import replace
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import api, linkcheck, news, safefetch, watchlist, whatsnew
from app.models import Base, Document, FeedState, web_url

BUNDLED = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"


# ------------------------------------------------------------------ the API, on one copy of the database
@pytest.fixture(scope="module")
def client(tmp_path_factory):
    if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
        pytest.skip("db/cti.sqlite not available")
    db = tmp_path_factory.mktemp("hardening") / "cti.sqlite"
    shutil.copy(BUNDLED, db)
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("NEWS_BOOTSTRAP", "0")
        mp.setattr(api, "engine", engine)
        with TestClient(api.app, base_url="http://localhost:8000", raise_server_exceptions=False) as c:
            yield c
    engine.dispose()


# ------------------------------------------------------------------ 1. host names and cross-site requests
@pytest.mark.parametrize("host", ["localhost", "localhost:8000", "LocalHost:9999", "127.0.0.1:8000", "127.0.0.1", "[::1]", "[::1]:8000"])
def test_this_computers_names_are_answered(client, host):
    assert client.get("/api/health", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "localhost.evil.example", "127.0.0.1.evil.example", "::1",
                                  "[::2]", "localhost:abc", "localhost:8000:1", "localhost/", "a@localhost", "localhost,evil.example",
                                  "", "[::1", "localhost:\u0668\u0660".encode()])
def test_other_and_malformed_hosts_are_refused_with_the_security_headers(client, host):
    for path in ("/api/watchlist", "/taxii2/", "/", "/favicon.svg", "/docs", "/openapi.json", "/nothing"):
        r = client.get(path, headers={"Host": host})
        assert r.status_code == 400 and "ALLOWED_HOSTS" in r.text, (path, host, r.status_code)
        assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_a_rebound_page_cannot_change_the_watchlist(client):
    before = client.get("/api/watchlist").json()
    r = client.post("/api/watchlist", json={"term": "rebound", "kind": "name"},
                    headers={"Host": "evil.example", "Origin": "http://evil.example"})
    assert r.status_code == 400
    assert client.get("/api/watchlist").json() == before


def test_a_missing_or_doubled_host_is_refused():
    import asyncio

    async def status(headers):
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.0", "method": "GET", "scheme": "http",
                 "path": "/api/health", "raw_path": b"/api/health", "query_string": b"", "root_path": "", "headers": headers,
                 "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8000)}
        await api.app(scope, receive, send)
        return sent[0]["status"]
    assert asyncio.run(status([])) == 400
    assert asyncio.run(status([(b"host", b"localhost"), (b"host", b"evil.example")])) == 400


def test_allowed_hosts_setting_adds_names(monkeypatch):
    monkeypatch.setattr(api, "settings", replace(api.settings, allowed_hosts=" Dash.lan , other:8000, fe80::1"))
    assert api.allowed_hosts() == {"localhost", "127.0.0.1", "[::1]", "dash.lan", "other", "[fe80::1]"}
    monkeypatch.setattr(api, "settings", replace(api.settings, allowed_hosts=""))
    assert api.allowed_hosts() == {"localhost", "127.0.0.1", "[::1]"}          # "testserver" is not built in


@pytest.mark.parametrize("headers,code", [
    ({"Content-Type": "application/json"}, None),
    ({"Content-Type": "Application/JSON; charset=utf-8"}, None),
    ({"Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}, None),
    ({"Content-Type": "text/plain;x=application/json"}, 415),
    ({"Content-Type": "text/plain, application/json"}, 415),
    ({"Content-Type": "application/jsonx"}, 415),
    ({}, 415),
    ({"Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"}, 403)])
def test_changes_need_a_json_media_type_from_the_same_site(headers, code):
    from fastapi import HTTPException, Request
    raw = [(k.lower().encode(), v.encode()) for k, v in {"Host": "localhost:8000", **headers}.items()]
    request = Request({"type": "http", "method": "POST", "scheme": "http", "path": "/api/watchlist", "query_string": b"", "headers": raw})
    if code is None:
        watchlist.same_origin(request)
        return
    with pytest.raises(HTTPException) as e:
        watchlist.same_origin(request)
    assert e.value.status_code == code


# ------------------------------------------------------------------ 2. dates
BAD_DATES = ["0000-00-00", "9999-99-99", "2024-02-30", "9999-12-31", "0001-01-01", "1969-12-31", "2101-01-01",
             "\u0662024-01-01", "2024-1-1", "20240101", "2024-01-01\n", "x"]


def _date_parameters():
    """Every query parameter of every endpoint that names a day, found in the API's own description, so a new endpoint
    is covered too. `since` is apart: it is documented to ignore what it can't use."""
    for path, ops in api.app.openapi()["paths"].items():
        for method, op in ops.items():
            params = op.get("parameters", [])
            for p in params:
                options = p["schema"].get("anyOf", [p["schema"]])
                named = p["name"] in ("start", "end") or p["name"].endswith(("_start", "_end", "_date", "_after", "_before"))
                if p["in"] == "query" and (named or any(o.get("format") == "date" for o in options)):
                    yield method, path, p["name"], params


def test_every_date_parameter_refuses_impossible_dates(client):
    found = list(_date_parameters())
    assert len(found) >= 40
    for method, path, name, params in found:
        url = path.replace("{actor_id}", "actor:none")
        required = {p["name"]: "2024-01-01" if "start" in p["name"] or "end" in p["name"] else "xx" for p in params
                    if p.get("required") and p["in"] == "query"}
        for bad in BAD_DATES:
            r = client.request(method, url, params={**required, name: bad})
            assert r.status_code == 422, (path, name, bad, r.status_code)


def test_ordinary_and_boundary_dates_still_work(client):
    for params in ({"start": "2025-01-01", "end": "2025-12-31"}, {"start": "2024-02-29"}, {"end": "2024-12-31"},
                   {"start": "1970-01-01", "end": "2100-12-31"}, {}):
        for path in ("/api/overview", "/api/series", "/api/actors/top", "/api/timeline", "/api/news/summary",
                     "/api/insights/calendar", "/api/insights/surge", "/api/crime/summary", "/api/watchlist/matches"):
            r = client.get(path, params=params)
            assert r.status_code == 200, (path, params, r.status_code, r.text[:200])


def test_since_outside_the_date_range_is_ignored_not_a_crash(client):
    for bad in ("0001-01-01T00:00:00+23:00", "9999-12-31T23:59:59-23:00", "\u0662026-01-01", "1969-01-01"):
        assert whatsnew.parse_since(bad) is None, bad
        assert client.get("/api/whatsnew", params={"since": bad}).status_code == 200
    assert whatsnew.parse_since("2026-01-01T00:00:00Z") is not None


# ------------------------------------------------------------------ 3. large numbers, long strings, TAXII
HUGE = str(2**70)


@pytest.mark.parametrize("path", ["/api/resolution", "/api/claims", "/api/news/stories", "/api/news/articles"])
def test_huge_offsets_are_refused(client, path):
    assert client.get(path, params={"offset": HUGE}).status_code == 422
    assert client.get(path, params={"offset": 5}).status_code == 200


def test_huge_ids_are_refused(client):
    for n in (HUGE, "-" + HUGE):
        assert client.get(f"/api/documents/{n}").status_code == 422
        assert client.delete(f"/api/watchlist/{n}", headers={"Content-Type": "application/json"}).status_code == 422
    assert client.get("/api/documents/999999999").status_code == 404


@pytest.mark.parametrize("path,name", [
    ("/api/series", "actor"), ("/api/countries", "actor"), ("/api/sectors", "actor"), ("/api/timeline", "actor"),
    ("/api/documents", "actor"), ("/api/actors", "kind"), ("/api/claims", "actor"), ("/api/claims", "country"),
    ("/api/claims", "sector"), ("/api/claims/facets", "seen")])
def test_overlong_filters_are_refused(client, path, name):
    assert client.get(path, params={name: "x" * 9000}).status_code == 422
    assert client.get(path, params={name: "x" * 30}).status_code == 200


def test_overlong_lists_and_ids_are_refused(client):
    assert client.get("/api/graph/search", params={"q": "lock", "kinds": ["actor"] * 41}).status_code == 422
    assert client.get("/api/graph/search", params={"q": "lock", "kinds": ["x" * 241]}).status_code == 422
    assert client.get("/api/graph/search", params={"q": "lock", "kinds": ["actor", "group"]}).status_code == 200
    assert client.get("/api/graph/neighborhood", params={"id": "a", "expand": ["a"] * 201}).status_code == 422
    for path in ("/api/news/stories/", "/api/actors/", "/taxii2/cti/collections/", "/taxii2/cti/collections/derived/objects/"):
        assert client.get(path + "x" * 300 + ("/" if "taxii" in path else "")).status_code == 422, path


def test_taxii_limit_and_match(client):
    base = "/taxii2/cti/collections/reference/objects/"
    for bad in ("0", "-1", "-2", "x", "9" * 5000):
        assert client.get(base, params={"limit": bad}).status_code == 400, bad[:10]
    r = client.get(base, params={"limit": 2})
    assert r.status_code == 200 and len(r.json()["objects"]) == 2
    assert client.get(base, params={"limit": HUGE, "match[type]": "identity"}).status_code == 200
    for key in ("match[id]", "match[type]"):
        assert client.get(base, params={key: ",".join(f"x{i}" for i in range(501))}).status_code == 400
        assert client.get(base, params={key: ",".join(f"x{i}" for i in range(500))}).status_code == 200


# ------------------------------------------------------------------ 4. stored links
def rss(link: str, extra: str = "", doctype: str = "") -> str:
    return (f'<?xml version="1.0"?>{doctype}<rss version="2.0"><channel><item><title>Ransomware gang hits a hospital</title>'
            f"<link>{link}</link>{extra}</item></channel></rss>")


def bing(target: str) -> str:
    return "https://www.bing.com/ck/a?u=a1" + base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")


def test_a_bing_redirect_cannot_smuggle_in_a_script_link():
    feed = news.Feed("f", "F", "news", "https://x.test/rss")
    for bad in ("javascript:alert(1)", "data:text/html,x", "http://[oops"):
        link = bing(bad)
        assert news.tidy(news.Item("t", link), feed).link == link, bad
    assert news.tidy(news.Item("t", bing("https://real.example/a")), feed).link == "https://real.example/a"


def test_only_web_links_leave_the_parser():
    item, = news.parse_feed(rss("https://a.example/1", '<source url="javascript:alert(1)">S</source>').encode())
    assert item.outlet_url is None and item.outlet == "S"
    item, = news.parse_feed(rss("https://a.example/1", '<source url="https://s.example">S</source>').encode())
    assert item.outlet_url == "https://s.example"
    assert news.parse_feed(rss("http://[oops").encode()) == []           # would raise later, stopping every feed
    assert news.parse_feed(rss("javascript:alert(1)").encode()) == []


def test_models_store_only_web_links():
    for bad in ("javascript:alert(1)", " data:text/html,x", "SHTODELATVAM.txt", "http://", None, ""):
        assert web_url(bad) is None and Document(url=bad).url is None
    assert Document(url="https://a.example/x?y=1").url == "https://a.example/x?y=1"
    assert web_url("http://abcdefgh.onion/post") == "http://abcdefgh.onion/post"


# ------------------------------------------------------------------ 5. XML
BOMB = '<!DOCTYPE rss [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;">]>'


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be"])
def test_entities_are_refused_in_any_encoding(encoding):
    doc = rss("https://a.example/1", "<description>&b;</description>", BOMB).replace('<?xml version="1.0"?>', "")
    with pytest.raises(news.FeedError, match="entities"):
        news.parse_feed(doc.encode(encoding))


@pytest.mark.parametrize("encoding", ["utf-8", "utf-16", "utf-16-le"])
def test_plain_feeds_with_a_harmless_doctype_still_parse(encoding):
    doc = rss("https://a.example/1", "<description>about ENTITY and [brackets]</description>",
              '<!DOCTYPE rss PUBLIC "-//Netscape//DTD RSS 0.91//EN" "http://x.test/rss.dtd">').replace('<?xml version="1.0"?>', "")
    item, = news.parse_feed(doc.encode(encoding))
    assert "ENTITY" in item.summary


def deep(n: int) -> bytes:
    return ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>t</title><link href="https://a.example/1"/>'
            '<content type="xhtml">' + "<div>" * n + "x" + "</div>" * n + "</content></entry></feed>").encode()


def test_deep_nesting_is_a_feed_error_and_ordinary_nesting_is_not():
    with pytest.raises(news.FeedError, match="nested"):
        news.parse_feed(deep(20_000))
    assert news.parse_feed(deep(50))[0].summary == "x"


def test_one_bad_feed_does_not_stop_the_others(tmp_path):
    def answer(request):
        name = request.url.path.strip("/")
        if name == "crash":
            raise RuntimeError("anything at all")
        body = {"deep": deep(20_000), "good": rss("https://a.example/ok").encode()}[name]
        return httpx.Response(200, content=body)
    engine = create_engine(f"sqlite:///{(tmp_path / 'n.sqlite').as_posix()}")
    Base.metadata.create_all(engine)
    feeds = [news.Feed(n, n, "news", f"https://f.test/{n}") for n in ("deep", "crash", "good")]
    with Session(engine) as s:
        out = news.refresh(s, feeds=feeds, http=news.Http(httpx.Client(transport=httpx.MockTransport(answer)), delay=0),
                           enrich=False, today=date(2026, 12, 1), recluster=False)
        assert [out["per_feed"][n]["status"] for n in ("deep", "crash", "good")] == ["failed", "failed", "ok"]
        assert out["inserted"] == 1 and s.get(FeedState, "good").status == "ok"


# ------------------------------------------------------------------ 6. this computer and its network
NAMES = {"inside.test": "192.168.1.5", "rebind.test": "127.0.0.1", "public.test": "93.184.216.34", "vpn.test": "198.18.0.7",
         "127.1": "127.0.0.1"}


@pytest.fixture
def dns(monkeypatch):
    def getaddrinfo(host, port, *a, **kw):
        if host not in NAMES:
            raise socket.gaierror("no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (NAMES[host], port))]
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.delenv("ALLOW_PRIVATE_FETCH", raising=False)


def guarded(handler):
    """The default clients' own settings and hooks, over a mock transport."""
    return safefetch.client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:7474/", "http://localhost/", "http://a.localhost./", "http://[::1]/", "http://10.1.2.3/",
    "http://172.31.0.1/", "http://192.168.0.1/", "http://169.254.169.254/", "http://0.0.0.0/", "http://100.64.0.1/",
    "http://[fc00::1]/", "http://[fe80::1]/", "http://[::ffff:127.0.0.1]/", "http://[::]/", "http://inside.test/",
    "https://rebind.test/", "http://127.1/", "ftp://public.test/x", "file:///etc/passwd"])
def test_private_addresses_are_refused(dns, url):
    reached = []
    with guarded(lambda r: reached.append(r) or httpx.Response(200)) as c:
        with pytest.raises((safefetch.Refused, httpx.UnsupportedProtocol)) as e:
            c.get(url)
    assert isinstance(e.value, httpx.HTTPError) and not reached


@pytest.mark.parametrize("url", ["http://public.test/", "https://93.184.216.34/", "http://vpn.test/", "http://198.18.0.1/",
                                 "http://[2606:4700::1111]/", "http://unresolved.test/"])
def test_public_addresses_and_unresolved_names_go_through(dns, url):
    with guarded(lambda r: httpx.Response(200)) as c:
        assert c.get(url).status_code == 200


def redirecting(request):
    if request.url.path == "/public":
        return httpx.Response(302, headers={"Location": "http://public.test/final"})
    if request.url.path == "/in":
        return httpx.Response(302, headers={"Location": "http://127.0.0.1:7474/secret"})
    return httpx.Response(200, headers={"content-type": "text/html"}, content=b"<title>Secret console</title>")


def test_redirects_are_checked_at_every_hop(dns):
    with guarded(redirecting) as c:
        assert linkcheck.check_one(c, "http://public.test/public", None)["verdict"] == "ok"
        bad = linkcheck.check_one(c, "http://public.test/in", None)
        assert bad["verdict"] == "error" and "Secret" not in str(bad)
        http = news.Http(c, delay=0)
        assert http.get("http://public.test/public").status_code == 200
        with pytest.raises(safefetch.Refused):
            http.get("http://public.test/in")


def test_the_setting_allows_private_addresses(dns, monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_FETCH", "1")
    with guarded(lambda r: httpx.Response(200)) as c:
        assert c.get("http://127.0.0.1:1200/feed").status_code == 200
        with pytest.raises(httpx.HTTPError):
            c.get("ftp://public.test/")


def test_the_default_clients_are_guarded():
    hooks = news.Http().client.event_hooks
    assert safefetch.check_request in hooks["request"] and safefetch.drop_redirect_body in hooks["response"]


# ------------------------------------------------------------------ 7. compression bombs
class Pieces(httpx.SyncByteStream):
    """A response body arriving in pieces, unread, the way it does from a socket."""

    def __init__(self, data: bytes, size: int = 4096):
        self.data, self.size, self.sent = data, size, 0

    def __iter__(self):
        for i in range(0, len(self.data), self.size):
            self.sent += self.size
            yield self.data[i:i + self.size]


def served(data: bytes, encoding: str | None = None, ctype: str = "text/html"):
    headers = {"content-type": ctype, **({"content-encoding": encoding} if encoding else {})}
    stream = Pieces(data)
    return stream, lambda r: httpx.Response(200, headers=headers, stream=stream)


def test_a_bomb_is_unpacked_only_to_the_ceiling(monkeypatch):
    bomb = gzip.compress(b"<title>Fine</title>" + b" " * 300_000_000, 9)
    sizes = []
    real = safefetch.read_capped
    monkeypatch.setattr(safefetch, "read_capped", lambda r, limit: sizes.append(len(out := real(r, limit))) or out)
    stream, handler = served(bomb, "gzip")
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        assert linkcheck.check_one(c, "http://public.test/", None)["verdict"] == "ok"
    assert sizes == [linkcheck.MAX_BYTES] and stream.sent < len(bomb) / 4


def test_stacked_encodings_are_not_unpacked():
    stream, handler = served(gzip.compress(gzip.compress(b"x" * 10_000_000)), "gzip, gzip")
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        with c.stream("GET", "http://public.test/") as r:
            assert safefetch.read_capped(r, 1000) == b""
    assert stream.sent == 0


PAGE = b"<html><head><title>Page not found</title></head><body>" + b"<p>words</p>" * 2000 + b"</body></html>"


@pytest.mark.parametrize("encoding,data", [
    (None, PAGE), ("gzip", gzip.compress(PAGE)), ("deflate", zlib.compress(PAGE)), ("deflate", zlib.compress(PAGE)[2:-4])])
def test_normal_compressed_pages_keep_their_verdict(encoding, data):
    _, handler = served(data, encoding)
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        assert linkcheck.check_one(c, "http://public.test/", None)["verdict"] == "not-found"
        with c.stream("GET", "http://public.test/") as r:
            assert safefetch.read_capped(r, 10**7) == PAGE


def test_a_broken_encoding_is_an_error_verdict():
    _, handler = served(b"not gzip at all", "gzip")
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        assert linkcheck.check_one(c, "http://public.test/", None)["verdict"] == "error"


def test_a_full_link_check_run_never_connects_to_this_computer(tmp_path, monkeypatch):
    reached = []
    monkeypatch.delenv("ALLOW_PRIVATE_FETCH", raising=False)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda self, r: reached.append(r) or httpx.Response(200))
    engine = create_engine(f"sqlite:///{(tmp_path / 'l.sqlite').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        src = news.web_source(s, "web-news")
        s.add(Document(source_id=src.id, source_key="k", kind="news-article", title="t", url="http://127.0.0.1:7474/"))
        s.commit()
        monkeypatch.setattr(linkcheck, "collect", lambda s: {"http://127.0.0.1:7474/": {"site": "127.0.0.1", "used_in": {}, "expect": None}})
        out = linkcheck.run(s, delay=0, report=tmp_path / "r.csv", progress=lambda *_: None)
    assert out["totals"] == {"error": 1} and not reached
