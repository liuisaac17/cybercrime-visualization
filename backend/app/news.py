"""Layer 1, web text: cybercrime news articles, research blogs, government advisories, social posts and LinkedIn
articles, read from the RSS/Atom feeds the sites publish (configured in data/news_feeds.json).

  python -m app.news refresh                  # every enabled feed; new items -> documents, then re-cluster stories
  python -m app.news refresh --only therecord --only talos --no-enrich
  python -m app.news feeds                    # the configured feeds and how their last fetch went
  python -m app.news check                    # fetch every feed URL now and say which work (no database needed)
  python -m app.news cluster                  # rebuild the story clusters from what is stored
  python -m app.news bootstrap                # first start: create the news tables, load ThreatCluster, cluster

How a refresh works, per feed:
  fetch    one GET per feed URL (or per query for search feeds), with If-None-Match / If-Modified-Since so an
           unchanged feed costs a 304. Responses over 4 MB are cut off; XML with entity declarations is refused.
  parse    RSS 2.0, RSS 1.0 (RDF) and Atom. HTML in descriptions is reduced to text.
  filter   taxonomy.classify() on title + summary: only items about cybercrime are kept (feeds marked
           "filter": false keep everything). Each kept item records its categories.
  dedup    by canonical URL (tracking parameters removed) and by outlet + normalized title, so the same article
           arriving from the outlet's feed and from Google News is stored once.
  enrich   for feeds marked "enrich": true, the article page is read (only where the site's robots.txt allows
           this user agent) for its meta description and opening paragraphs, so the extractor sees more than a
           one-line teaser. At most --max-enrich pages per run. LinkedIn and news.google.com pages are never fetched.
  extract  extract.py runs on the new documents (actors, CVEs, wallets, countries...).
  cluster  stories.py regroups every document into stories (see there).

Stored text is the feed's own summary and at most ~3,000 characters of the page: enough to classify, extract and
cluster, with the link back to the original for reading. Nothing behind a login is ever requested.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
from xml.parsers import expat

import httpx
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from .config import settings
from . import safefetch
from .models import Base, Document, FeedState, PipelineRun, Source, StoryCluster, StoryMember, web_url
from .redact import redact
from .taxonomy import classify

log = logging.getLogger("news")
FEEDS_FILE = Path(os.getenv("NEWS_FEEDS_FILE") or Path(__file__).parent / "data" / "news_feeds.json")
UA = "cybercrime-dashboard-news/0.5 (open-source research dashboard; reads public feeds)"
MAX_BYTES = 4_000_000
MAX_PAGE_BYTES = 1_500_000
BODY_CHARS = 3000

# feed kind -> (document kind, source name). One source per kind keeps the Sources page readable; the feed and the
# outlet of every document are in its meta.
KINDS = {
    "news": ("news-article", "web-news"),
    "research": ("blog-post", "web-research"),
    "social": ("social-post", "web-social"),
    "linkedin": ("linkedin-post", "web-linkedin"),
}
DOC_KINDS = tuple(k for k, _ in KINDS.values())
SOURCE_TITLES = {
    "web-news": ("News outlets (RSS)", "see each outlet"),
    "web-research": ("Research blogs and advisories (RSS)", "see each publisher"),
    "web-social": ("Social posts: Mastodon, Reddit (RSS)", "see each platform"),
    "web-linkedin": ("LinkedIn articles and posts (via search-engine RSS)", "see linkedin.com terms"),
}


# ------------------------------------------------------------------ configuration
@dataclass
class Feed:
    id: str
    title: str
    kind: str
    url: str
    homepage: str | None = None
    enrich: bool = False
    filter: bool = True
    enabled: bool = True
    queries: list[str] = field(default_factory=list)
    note: str | None = None

    def urls(self) -> list[tuple[str, str | None]]:
        if "{q}" in self.url:
            return [(self.url.replace("{q}", quote_plus(q) if "?" in self.url else quote_plus(q.lower())), q) for q in self.queries]
        return [(self.url, None)]


def load_feeds(path: Path = FEEDS_FILE) -> list[Feed]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for f in raw.get("feeds", []):
        if f.get("kind") not in KINDS:
            raise ValueError(f"feed {f.get('id')}: kind must be one of {', '.join(KINDS)}")
        out.append(Feed(**{k: v for k, v in f.items() if k in Feed.__dataclass_fields__}))
    ids = [f.id for f in out]
    if len(ids) != len(set(ids)):
        raise ValueError("feed ids must be unique")
    return out


# ------------------------------------------------------------------ text helpers
class _Text(HTMLParser):
    """HTML -> text, dropping scripts/styles; block elements become line breaks."""
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "tr", "blockquote", "section", "article"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg", "figure"):
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "figure") and self.skip:
            self.skip -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(s: str | None) -> str:
    if not s:
        return ""
    if "<" not in s and "&" not in s:
        return re.sub(r"\s+", " ", s).strip()
    p = _Text()
    try:
        p.feed(s)
        p.close()
        t = "".join(p.parts)
    except Exception:                       # malformed markup: fall back to stripping tags
        t = html.unescape(re.sub(r"<[^>]+>", " ", s))
    t = re.sub(r"[ \t\r\f\v]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t)
    return t.strip()


def one_line(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip()


TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_cid$|mc_eid$|ref$|ref_src$|cmpid$|ncid$|taid$|_hsenc$|_hsmi$|trk$|trackingId$|rss$|feed$)", re.I)


def canonical_url(u: str) -> str:
    """Same article, same key: lower-case host, no fragment, no tracking parameters, no trailing slash."""
    try:
        p = urlsplit(u.strip())
    except ValueError:
        return u.strip()
    q = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])
    path = p.path.rstrip("/") or "/"
    host = (p.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return urlunsplit(("https" if p.scheme in ("http", "https") else p.scheme, host, path, q, ""))


def norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def parse_date(s: str | None) -> str | None:
    """RFC 822 (RSS) or ISO 8601 (Atom) -> YYYY-MM-DD in UTC."""
    if not s:
        return None
    s = s.strip()
    d = None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
            return m.group(1) if m else None
    if d.tzinfo:
        d = d.astimezone(timezone.utc)
    return d.date().isoformat()


# ------------------------------------------------------------------ feed parsing
@dataclass
class Item:
    title: str
    link: str
    summary: str = ""
    published: str | None = None
    author: str | None = None
    outlet: str | None = None
    outlet_url: str | None = None
    tags: list[str] = field(default_factory=list)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _child(el, *names):
    for c in el:
        if _local(c.tag) in names:
            return c
    return None


def _children(el, name):
    return [c for c in el if _local(c.tag) == name]


def _text(el) -> str:
    if el is None:
        return ""
    return "".join(el.itertext()).strip()


class FeedError(Exception):
    pass


MAX_DEPTH = 200                     # nested elements; real feeds, XHTML content included, stay far below


def _inspect(data: bytes) -> None:
    """A first pass with expat, the parser underneath ElementTree, which reports what the document declares in whatever
    encoding it is written (a search through the bytes misses UTF-16). Refuses a DOCTYPE with an internal subset or any
    ENTITY declaration (XXE, billion laughs), and nesting deep enough to exhaust the stack later."""
    depth = 0

    def refuse(*_):
        raise FeedError("feed declares XML entities; refused")

    def doctype(_name, _system, _public, has_internal_subset):
        if has_internal_subset:
            refuse()

    def start(_tag, _attrs):
        nonlocal depth
        depth += 1
        if depth > MAX_DEPTH:
            raise FeedError("feed is nested too deeply; refused")

    def end(_tag):
        nonlocal depth
        depth -= 1

    parser = expat.ParserCreate()
    parser.StartDoctypeDeclHandler = doctype
    parser.EntityDeclHandler = refuse
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(data, True)


def parse_feed(data: bytes) -> list[Item]:
    """RSS 2.0, RSS 1.0/RDF or Atom bytes -> items. Refuses documents that declare entities (see _inspect)."""
    # what may come before "<": spaces, a byte order mark, and the zero bytes of UTF-16
    if data.lstrip(b"\xef\xbb\xbf\xfe\xff\x00 \t\r\n")[:1] != b"<":
        raise FeedError("not XML (did the site return a block page?)")
    try:
        _inspect(data)
        root = ET.fromstring(data)
    except (ET.ParseError, expat.ExpatError, ValueError, LookupError) as e:      # the last two: an unusable encoding
        raise FeedError(f"not well-formed XML: {e}") from None
    kind = _local(root.tag)
    if kind not in ("rss", "rdf", "feed"):            # a well-formed HTML block page is XML too, but not a feed
        raise FeedError(f"not a feed: the document is <{kind}>, not <rss>, <rdf:RDF> or Atom <feed>")
    items: list[Item] = []
    if kind == "feed":                                                   # Atom
        for e in _children(root, "entry"):
            link = ""
            for l in _children(e, "link"):
                if l.get("rel") in (None, "alternate") and l.get("href"):
                    link = l.get("href")
                    break
            content = _child(e, "summary")
            if content is None or not (content.text or len(content)):     # (an Element with no children is falsy)
                content = _child(e, "content")
            if content is None:
                raw = ""
            elif len(content):                                             # type="xhtml": markup as child elements
                raw = "".join(ET.tostring(c, encoding="unicode", method="html") for c in content)
            else:                                                          # type="html" (escaped) or "text"
                raw = content.text or ""
            author = _child(e, "author")
            items.append(Item(title=html_to_text(_text(_child(e, "title"))), link=link, summary=html_to_text(raw),
                              published=parse_date(_text(_child(e, "published")) or _text(_child(e, "updated"))),
                              author=_text(_child(author, "name")) if author is not None else None,
                              tags=[c.get("term") for c in _children(e, "category") if c.get("term")]))
    else:                                                                # RSS 2.0 / RDF
        channel = _child(root, "channel")
        entries = _children(channel, "item") if channel is not None else []
        if not entries:
            entries = _children(root, "item")                            # RSS 1.0: items are siblings of channel
        for e in entries:
            desc = _text(_child(e, "encoded")) or _text(_child(e, "description"))
            src = _child(e, "source")
            link = _text(_child(e, "link")) or (_child(e, "link").get("href") if _child(e, "link") is not None else "") or ""
            if not link:
                g = _child(e, "guid")
                if g is not None and (g.get("isPermaLink", "true") != "false") and _text(g).startswith("http"):
                    link = _text(g)
            items.append(Item(title=html_to_text(_text(_child(e, "title"))), link=link.strip(), summary=html_to_text(desc),
                              published=parse_date(_text(_child(e, "pubdate")) or _text(_child(e, "date"))),
                              author=_text(_child(e, "creator")) or _text(_child(e, "author")) or None,
                              outlet=_text(src) or None, outlet_url=web_url(src.get("url")) if src is not None else None,
                              tags=[_text(c) for c in _children(e, "category") if _text(c)]))
    # only web links: a feed could carry "javascript:" or "data:" URLs, which would run code when clicked
    return [i for i in items if web_url(i.link)]


# ------------------------------------------------------------------ per-platform clean-up
def _host(u: str) -> str:
    h = (urlsplit(u).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def tidy(item: Item, feed: Feed) -> Item | None:
    """Platform quirks: Google News appends ' - Outlet' to titles; Mastodon posts have no title; LinkedIn results
    must actually be on linkedin.com; Bing wraps links in a redirect."""
    host = _host(item.link)
    if host == "bing.com" and "/ck/a" in item.link:
        q = dict(parse_qsl(urlsplit(item.link).query))
        if q.get("u", "").startswith("a1"):
            import base64
            try:
                # the decoded target has not been checked: unless it is a web link, keep Bing's own, which is one
                if target := web_url(base64.urlsafe_b64decode(q["u"][2:] + "==").decode()):
                    item.link, host = target, _host(target)
            except ValueError:
                pass
    if feed.kind == "linkedin":
        if not host.endswith("linkedin.com"):
            return None
        item.outlet = "LinkedIn"
        # "Title | Author" (Pulse) or "Author on LinkedIn: text" (posts)
        m = re.match(r"^(.{2,60}?) on LinkedIn:\s*(.+)$", item.title)
        if m:
            item.author, item.title = m.group(1).strip(), m.group(2).strip()
        else:
            m = re.match(r"^(.+?)\s+\|\s+([^|]{2,60})$", item.title)
            if m and "linkedin" not in m.group(2).lower():
                item.title, item.author = m.group(1).strip(), m.group(2).strip()
        item.title = re.sub(r"\s*\|\s*LinkedIn\s*$", "", item.title)
    if host == "news.google.com" or feed.id.startswith("google-news"):
        if item.outlet and item.title.endswith(" - " + item.outlet):
            item.title = item.title[: -len(item.outlet) - 3].strip()
        # Google's description is the title again plus the outlet, as HTML: worth nothing once tags are gone
        if norm_title(item.summary).startswith(norm_title(item.title)[:40]) or len(item.summary) < 40:
            item.summary = ""
    if feed.kind == "social":
        text = item.summary or item.title
        if not item.title or item.title.lower() in ("", "untitled"):
            first = one_line(text)
            item.title = (first[:117] + "…") if len(first) > 120 else first
        if not item.author:
            m = re.search(r"/(@[\w.]+)", item.link)
            item.author = m.group(1) if m else None
        item.outlet = item.outlet or ("Reddit " + "/".join(urlsplit(item.link).path.split("/")[1:3]) if host == "reddit.com"
                                      else host)
    if not item.outlet:
        item.outlet = feed.title if feed.kind != "news" or "{q}" not in feed.url else host
    if not item.title:
        return None
    return item


# ------------------------------------------------------------------ HTTP
class Http:
    """One client, polite: a user agent that says what we are, at most one request per second per host,
    responses capped in size, robots.txt honoured for article pages."""

    def __init__(self, client: httpx.Client | None = None, delay: float = 1.0):
        self.client = client or safefetch.client(timeout=20, headers={"User-Agent": UA})     # feeds choose the addresses
        self.delay = delay
        self.last: dict[str, float] = {}
        self.robots: dict[str, RobotFileParser | None] = {}

    def _wait(self, url: str) -> None:
        h = _host(url)
        dt = time.time() - self.last.get(h, 0)
        if dt < self.delay:
            time.sleep(self.delay - dt)
        self.last[h] = time.time()

    def get(self, url: str, headers: dict | None = None, limit: int = MAX_BYTES) -> httpx.Response:
        self._wait(url)
        with self.client.stream("GET", url, headers=headers or {}) as r:
            r._content = safefetch.read_capped(r, limit)          # noqa: SLF001 - keep the capped body on the response
            return r

    def allowed(self, url: str) -> bool:
        p = urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.robots:
            rp = RobotFileParser()
            try:
                r = self.get(base + "/robots.txt", limit=500_000)
                if r.status_code >= 400:
                    rp = None if r.status_code in (401, 403) else RobotFileParser()   # no robots.txt = allowed
                    if rp is not None:
                        rp.parse([])
                else:
                    rp.parse(r.text.splitlines())
            except (httpx.HTTPError, httpx.InvalidURL, ValueError):
                rp = None
            self.robots[base] = rp
        rp = self.robots[base]
        return bool(rp and rp.can_fetch(UA, url))


class _Page(HTMLParser):
    """The parts of an article page worth keeping: meta description, published time, paragraphs inside <article>
    (or the whole body when there is none)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.paras: list[str] = []
        self.article_paras: list[str] = []
        self.in_article = 0
        self.in_p = False
        self.skip = 0
        self.buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or "").lower()
            if k in ("description", "og:description", "twitter:description", "article:published_time", "og:title") and a.get("content"):
                self.meta.setdefault(k, a["content"])
        elif tag in ("script", "style", "noscript", "nav", "footer", "aside", "form"):
            self.skip += 1
        elif tag == "article":
            self.in_article += 1
        elif tag == "p" and not self.skip:
            self.in_p, self.buf = True, []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "nav", "footer", "aside", "form") and self.skip:
            self.skip -= 1
        elif tag == "article" and self.in_article:
            self.in_article -= 1
        elif tag == "p" and self.in_p:
            self.in_p = False
            t = one_line("".join(self.buf))
            if len(t) >= 60:
                (self.article_paras if self.in_article else self.paras).append(t)

    def handle_data(self, data):
        if self.in_p and not self.skip:
            self.buf.append(data)


def read_page(http: Http, url: str) -> dict | None:
    """Description + opening paragraphs of an article, or None when robots.txt says no or the page fails."""
    host = _host(url)
    if host.endswith("linkedin.com") or host == "news.google.com" or not http.allowed(url):
        return None
    try:
        r = http.get(url, limit=MAX_PAGE_BYTES)
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return None
    if r.status_code != 200 or "html" not in r.headers.get("content-type", "html"):
        return None
    p = _Page()
    try:
        p.feed(r.text)
    except Exception:
        return None
    paras = p.article_paras or p.paras
    text, n = [], 0
    for t in paras:
        if n + len(t) > BODY_CHARS:
            break
        text.append(t)
        n += len(t) + 1
    return {"description": one_line(html.unescape(p.meta.get("description") or p.meta.get("og:description") or "")),
            "published": parse_date(p.meta.get("article:published_time")), "text": "\n".join(text)}


# ------------------------------------------------------------------ storing
def web_source(s: Session, name: str) -> Source:
    src = s.scalar(select(Source).where(Source.name == name))
    title, lic = SOURCE_TITLES[name]
    if not src:
        src = Source(name=name, kind="api", layer="text")
        s.add(src)
    src.title, src.layer, src.license, src.kind = title, "text", lic, "api"
    s.flush()
    return src


def doc_key(url: str) -> str:
    return hashlib.sha1(canonical_url(url).encode()).hexdigest()


def _recent_titles(s: Session, days: int = 21, today: date | None = None) -> set[str]:
    since = ((today or date.today()) - timedelta(days=days)).isoformat()
    out = set()
    for title, meta in s.execute(select(Document.title, Document.meta).where(Document.kind.in_(DOC_KINDS), Document.published >= since)):
        out.add(f"{norm_title((meta or {}).get('outlet') or '')}|{norm_title(title)}")
    return out


def refresh(s: Session, feeds: list[Feed] | None = None, only: set[str] | None = None, enrich: bool = True,
            max_enrich: int = 40, http: Http | None = None, today: date | None = None, recluster: bool = True) -> dict:
    """Pull every enabled feed once. Returns per-feed results; a failing feed never stops the others."""
    from . import extract, stories
    feeds = feeds if feeds is not None else load_feeds()
    http = http or Http()
    today = today or date.today()
    gaz = extract.Gazetteer.from_db(s)
    seen_titles = _recent_titles(s, today=today)
    per_feed, new_docs = {}, []
    enriched = 0
    for feed in feeds:
        if not feed.enabled or (only and feed.id not in only):
            continue
        doc_kind, src_name = KINDS[feed.kind]
        src = web_source(s, src_name)
        st = s.get(FeedState, feed.id) or FeedState(feed_id=feed.id, total=0)
        s.add(st)
        res = {"items": 0, "kept": 0, "inserted": 0, "errors": []}
        not_modified = 0
        urls = feed.urls()
        for url, query in urls:
            headers = {"Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.1"}
            if len(urls) == 1:                         # validators only mean something for a single fixed URL
                if st.etag:
                    headers["If-None-Match"] = st.etag
                if st.last_modified:
                    headers["If-Modified-Since"] = st.last_modified
            try:
                r = http.get(url, headers)
                if r.status_code == 304:
                    not_modified += 1
                    continue
                if r.status_code >= 400:
                    raise FeedError(f"HTTP {r.status_code}")
                items = parse_feed(r.content)
                if len(urls) == 1:
                    st.etag, st.last_modified = r.headers.get("etag"), r.headers.get("last-modified")
            except Exception as e:              # whatever one feed does, the others are still fetched
                if not isinstance(e, (httpx.HTTPError, FeedError)):
                    log.warning("%s: unexpected %s while reading the feed", feed.id, e.__class__.__name__)
                res["errors"].append(f"{redact(query or url)}: {e.__class__.__name__}: {redact(str(e))[:160]}")
                continue
            for it in items:
                it = tidy(it, feed)
                if it is None:
                    continue
                res["items"] += 1
                actors = len({h.norm for h in gaz.find(f"{it.title}\n{it.summary}")})
                cl = classify(it.title, it.summary, actors)
                if feed.filter and not cl.relevant:
                    continue
                res["kept"] += 1
                key = doc_key(it.link)
                tkey = f"{norm_title(it.outlet or '')}|{norm_title(it.title)}"
                if tkey in seen_titles or s.scalar(select(Document.id).where(Document.source_id == src.id, Document.source_key == key)):
                    continue
                seen_titles.add(tkey)
                pub, estimated = it.published, False
                if not pub or pub > today.isoformat():
                    pub, estimated = today.isoformat(), True
                d = Document(source_id=src.id, source_key=key, kind=doc_kind, title=it.title[:500],
                             body=it.summary[:BODY_CHARS] or None, published=pub, url=it.link[:2048],
                             meta={"feed": feed.id, "feed_title": feed.title, "outlet": it.outlet, "outlet_url": it.outlet_url,
                                   "author": (it.author or None) and it.author[:120], "query": query, "tags": it.tags[:12],
                                   "categories": cl.as_list(), "primary": cl.primary, "date_estimated": estimated,
                                   "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "enrich": feed.enrich})
                s.add(d)
                s.flush()
                new_docs.append(d)
                res["inserted"] += 1
        failed = len(res["errors"]) == len(urls)
        st.last_fetch = datetime.now(timezone.utc)
        st.status = "failed" if failed else ("not-modified" if not_modified == len(urls) else "ok")
        st.error = redact("; ".join(res["errors"]))[:2000] or None
        if not failed:
            st.last_ok = st.last_fetch
            st.items, st.kept, st.inserted = res["items"], res["kept"], res["inserted"]
        st.total = (st.total or 0) + res["inserted"]
        s.commit()
        per_feed[feed.id] = {**res, "status": st.status}
        log.info("%-22s %-12s %3d items, %3d about cybercrime, %3d new%s", feed.id, st.status, res["items"], res["kept"],
                 res["inserted"], f"  ({res['errors'][0][:80]})" if res["errors"] else "")
    # read article pages for the new documents that asked for it, newest first
    if enrich and max_enrich:
        for d in sorted((d for d in new_docs if (d.meta or {}).get("enrich")), key=lambda d: d.published or "", reverse=True)[:max_enrich]:
            page = read_page(http, d.url)
            if not page:
                continue
            extra = "\n".join(x for x in (page["description"], page["text"]) if x and x not in (d.body or ""))
            if extra:
                d.body = ((d.body or "") + "\n" + extra).strip()[:BODY_CHARS + 600]
            meta = dict(d.meta or {})
            meta["enriched"] = True
            if meta.get("date_estimated") and page["published"] and page["published"] <= today.isoformat():
                d.published, meta["date_estimated"] = page["published"], False
            cl = classify(d.title, d.body or "", len({h.norm for h in gaz.find(f"{d.title}\n{d.body or ''}")}))
            meta["categories"], meta["primary"] = cl.as_list(), cl.primary
            d.meta = meta
            enriched += 1
        s.commit()
    extracted = extract.run_for(s, [d.id for d in new_docs], gaz) if new_docs else 0
    out = {"feeds": len(per_feed), "feeds_failed": sum(1 for v in per_feed.values() if v["status"] == "failed"),
           "items": sum(v["items"] for v in per_feed.values()), "kept": sum(v["kept"] for v in per_feed.values()),
           "inserted": len(new_docs), "enriched": enriched, "extractions": extracted, "per_feed": per_feed}
    if recluster and (new_docs or not s.scalar(select(func.count()).select_from(StoryCluster))):
        out["stories"] = stories.rebuild(s)
    return out


def run_live(s: Session, **kw) -> dict:
    """The scheduler's news tier: refresh, re-cluster, and bump the data version when something new arrived."""
    out = refresh(s, **kw)
    if out["inserted"]:
        s.add(PipelineRun(stage="news-live", status="ok", finished_at=datetime.now(timezone.utc),
                          stats={k: v for k, v in out.items() if k != "per_feed"}))
        s.commit()
    return out


# ------------------------------------------------------------------ first start
OLD_TC_LINK = "https://threatcluster.io/threats/"      # an invented path: ThreatCluster's pages are /cluster/<id>


def fix_threatcluster_links(s: Session) -> int:
    """Databases built before 27 Nov 2026 link each ThreatCluster story to /threats/<id>, which doesn't exist. Use the
    link the dataset itself gives for each cluster (/cluster/<id>), in the documents and in the graph."""
    from . import loaders
    by_id = {}
    f = loaders.incidents_file()
    if f:
        for line in f.open(encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                by_id.setdefault(r["cluster_id"], r.get("url"))
    n = 0
    for d in s.scalars(select(Document).where(Document.kind == "incident-report", Document.url.like(OLD_TC_LINK + "%"))):
        cid = d.source_key.split("-")[0]
        d.url = by_id.get(cid) or f"https://threatcluster.io/cluster/{cid}"
        n += 1
    if n:
        from .models import KgNode
        for node in s.scalars(select(KgNode).where(KgNode.id.like("news:%"))):
            p = dict(node.props or {})
            if str(p.get("url", "")).startswith(OLD_TC_LINK):
                cid = node.id[5:].split("-")[0]
                p["url"] = by_id.get(cid) or f"https://threatcluster.io/cluster/{cid}"
                node.props = p
        s.commit()
    return n


def needs_bootstrap(s: Session) -> bool:
    """Whether bootstrap() has anything to do: no story tables yet, no stories, a newer ThreatCluster file, or story
    links in the old, wrong form."""
    from sqlalchemy import inspect
    from . import loaders
    if not inspect(s.get_bind()).has_table("story_clusters") or not s.scalar(select(func.count()).select_from(StoryCluster)):
        return True
    if s.scalar(select(Document.id).where(Document.kind == "incident-report", Document.url.like(OLD_TC_LINK + "%")).limit(1)):
        return True
    f = loaders.incidents_file()
    src = s.scalar(select(Source).where(Source.name == "threatcluster-incidents"))
    return bool(f and (src is None or src.loaded_sha256 != loaders.dataset_sha(f.parent)))


def bootstrap(s: Session) -> dict:
    """Bring a database built before the news layer up to date, without the network: create the news tables, load
    the (wider) ThreatCluster file if it changed, extract entities from those documents, and build the stories.
    The API starts it as a separate process when needs_bootstrap() says so: it is CPU-heavy for half a minute, and
    in a thread it would starve the server of the interpreter lock (requests took 14 s instead of 0.2 s)."""
    from . import extract, loaders, stories
    Base.metadata.create_all(s.get_bind(), tables=[FeedState.__table__, StoryCluster.__table__, StoryMember.__table__])
    out = {}
    f = loaders.incidents_file()
    src = s.scalar(select(Source).where(Source.name == "threatcluster-incidents"))
    if f and (src is None or src.loaded_sha256 != loaders.dataset_sha(f.parent)):
        out["incidents"] = loaders.load_incidents(s)
        ids = list(s.scalars(select(Document.id).where(Document.source_id == loaders.source(s, "threatcluster-incidents").id)))
        out["extractions"] = extract.run_for(s, ids)
        out["recluster"] = True
    fixed = fix_threatcluster_links(s)
    if fixed:
        out["threatcluster_links_fixed"] = fixed
    if out.get("recluster") or not s.scalar(select(func.count()).select_from(StoryCluster)):
        out["stories"] = stories.rebuild(s)
    if out:
        s.add(PipelineRun(stage="news-bootstrap", status="ok", finished_at=datetime.now(timezone.utc),
                          stats={k: v for k, v in out.items() if not isinstance(v, (list,))}))
        s.commit()
    return out


def _utc_iso(t: datetime | None) -> str | None:
    """Times are written in UTC, but SQLite gives them back without a zone; a browser would read them as local time
    (hours off: "last read just now" for a fetch hours ago). Say UTC explicitly."""
    if t is None:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).isoformat()


def feed_status(s: Session, feeds: list[Feed] | None = None) -> list[dict]:
    feeds = feeds if feeds is not None else load_feeds()
    state = {x.feed_id: x for x in s.scalars(select(FeedState))}
    out = []
    for f in feeds:
        st = state.get(f.id)
        out.append({"id": f.id, "title": f.title, "kind": f.kind, "url": f.url, "homepage": f.homepage, "enabled": f.enabled,
                    "queries": f.queries, "note": f.note, "enrich": f.enrich, "filter": f.filter,
                    "status": st.status if st else None, "last_fetch": _utc_iso(st.last_fetch) if st else None,
                    "last_ok": _utc_iso(st.last_ok) if st else None, "error": redact(st.error) if st else None,     # older rows may hold a key
                    "items": st.items if st else 0, "kept": st.kept if st else 0, "inserted": st.inserted if st else 0,
                    "total": st.total if st else 0})
    return out


def check(feeds: list[Feed] | None = None, http: Http | None = None, only: set[str] | None = None,
          include_disabled: bool = False) -> list[dict]:
    """Fetch every feed URL once and say whether it is a working feed, without touching the database.

    verdict: ok | empty (a valid feed with no items, or none left after tidy-up) | not-a-feed (HTML, a block page...)
             | http-error | unreachable (DNS, proxy, timeout). A redirect is followed and reported, so a feed that
             moved shows where it went (update the URL to it)."""
    feeds = feeds if feeds is not None else load_feeds()
    http = http or Http(delay=0.5)
    rows = []
    for f in feeds:
        if (only and f.id not in only) or (not f.enabled and not include_disabled):
            continue
        for url, q in f.urls():
            row = {"feed": f.id, "kind": f.kind, "query": q, "url": url, "enabled": f.enabled, "final_url": None,
                   "status": None, "items": 0, "cybercrime": 0, "newest": None, "verdict": None, "detail": None}
            try:
                r = http.get(url, {"Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, text/xml;q=0.8, */*;q=0.1"})
                row["status"] = r.status_code
                row["final_url"] = str(r.url) if str(r.url) != url else None
                if r.status_code >= 400:
                    row.update(verdict="http-error", detail=f"HTTP {r.status_code}")
                else:
                    items = [i for i in (tidy(i, f) for i in parse_feed(r.content)) if i]
                    dates = sorted(i.published for i in items if i.published)
                    row.update(items=len(items), newest=dates[-1] if dates else None,
                               cybercrime=sum(classify(i.title, i.summary).relevant for i in items),
                               verdict="ok" if items else "empty",
                               detail=None if items else "a valid feed, but nothing in it (or nothing left after filtering)")
            except FeedError as e:
                row.update(verdict="not-a-feed", detail=str(e)[:200])
            except Exception as e:              # whatever one feed does, the others are still checked
                row.update(verdict="unreachable", detail=f"{e.__class__.__name__}: {redact(str(e))[:160]}")
            rows.append(row)
    return rows


def reclassify(s: Session, rebuild_stories: bool = True) -> dict:
    """Recompute the categories of every stored text document with the current taxonomy.py, the way ingest does: news,
    blog, social and LinkedIn items count the known actors the gazetteer finds in title + body; ThreatCluster digests
    count the ransomware groups it tagged (loaders.load_incidents). Documents are never deleted; then the stories are
    rebuilt, because they carry their members' categories."""
    from . import extract, stories
    gaz = extract.Gazetteer.from_db(s)
    kinds = (*DOC_KINDS, "incident-report")
    changed = total = 0
    for d in s.scalars(select(Document).where(Document.kind.in_(kinds))).all():
        meta = dict(d.meta or {})
        if d.kind == "incident-report":
            actors = len((meta.get("entities") or {}).get("ransomware_group") or [])
        else:
            actors = len({h.norm for h in gaz.find(f"{d.title}\n{d.body or ''}")})
        cl = classify(d.title or "", d.body or "", actors)
        total += 1
        if meta.get("categories") != cl.as_list() or meta.get("primary") != cl.primary:
            meta["categories"], meta["primary"] = cl.as_list(), cl.primary
            d.meta = meta
            changed += 1
    s.commit()
    out = {"documents": total, "changed": changed}
    if rebuild_stories:
        out["stories"] = stories.rebuild(s)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cybercrime news, blogs, social and LinkedIn posts from public feeds.")
    ap.add_argument("cmd", choices=["refresh", "feeds", "check", "cluster", "bootstrap", "reclassify"])
    ap.add_argument("--all", action="store_true", help="check: also check disabled feeds")
    ap.add_argument("--json", action="store_true", help="check: print JSON instead of a table")
    ap.add_argument("--only", action="append", help="feed id (repeatable)")
    ap.add_argument("--no-enrich", action="store_true", help="don't read article pages")
    ap.add_argument("--max-enrich", type=int, default=40, help="article pages to read per run (default 40)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if a.cmd == "check":                         # network only: no database needed
        rows = check(only=set(a.only) if a.only else None, include_disabled=a.all)
        if a.json:
            print(json.dumps(rows, indent=1))
        else:
            for r in rows:
                what = f"{r['items']:3} items, {r['cybercrime']:3} about cybercrime, newest {r['newest'] or '-'}" if r["verdict"] in ("ok", "empty") else (r["detail"] or "")
                print(f"{r['verdict'].upper():12} {r['feed']:22} {(r['query'] or '')[:28]:28} {what}"
                      + (f"\n{'':12} redirected to {r['final_url']}" if r["final_url"] else ""))
            bad = [r for r in rows if r["verdict"] != "ok"]
            print(f"\n{len(rows) - len(bad)} of {len(rows)} feed URLs work." + (" Fix or disable the others in " + str(FEEDS_FILE) if bad else ""))
        return 0 if all(r["verdict"] == "ok" for r in rows) else 1
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        if a.cmd == "refresh":
            out = run_live(s, only=set(a.only) if a.only else None, enrich=not a.no_enrich, max_enrich=a.max_enrich)
            print(json.dumps({k: v for k, v in out.items() if k != "per_feed"}, indent=1, default=str))
            return 0 if out["feeds"] and out["feeds_failed"] < out["feeds"] else 1
        if a.cmd == "feeds":
            for f in feed_status(s):
                print(f"{f['id']:24} {f['kind']:9} {str(f['status'] or 'never'):13} {f['total']:6} docs  {(f['error'] or '')[:70]}")
        elif a.cmd == "cluster":
            from . import stories
            print(json.dumps(stories.rebuild(s), indent=1))
        elif a.cmd == "reclassify":
            print(json.dumps(reclassify(s), indent=1))
        elif a.cmd == "bootstrap":
            print(json.dumps(bootstrap(s), indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
