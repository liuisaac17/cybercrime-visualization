"""The news layer end to end, with recorded-style responses (no network): feed parsing (RSS, Atom, Google News,
Mastodon, Bing -> LinkedIn), the cybercrime filter, dedup, robots-aware enrichment, conditional GETs, refusal of
hostile XML, story clustering, and the news API."""
from __future__ import annotations

from datetime import date

import httpx
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import news, stories
from app.models import Actor, Base, Document, Extraction, FeedState, Source, StoryCluster, StoryMember
from app.taxonomy import classify

TODAY = date(2026, 11, 20)

RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:content="http://purl.org/rss/1.0/modules/content/">
<channel><title>Example Security News</title>
<item><title>Akira ransomware hits Nordic retailer Kjell, leaks 40GB of data</title>
  <link>https://news.example.com/akira-kjell?utm_source=rss&amp;utm_medium=feed</link>
  <pubDate>Wed, 18 Nov 2026 09:12:00 +0000</pubDate><dc:creator>Jane Writer</dc:creator>
  <description>&lt;p&gt;The &lt;b&gt;Akira ransomware&lt;/b&gt; gang listed Kjell on its leak site.&lt;/p&gt;</description></item>
<item><title>Microsoft releases new Windows 11 build with a redesigned Start menu</title>
  <link>https://news.example.com/windows-start</link><pubDate>Wed, 18 Nov 2026 10:00:00 +0000</pubDate>
  <description>Insiders get the new menu first.</description></item>
<item><title>Police arrest 12 in Spain over phishing ring that stole EUR 3 million</title>
  <link>https://news.example.com/spain-phishing-arrests</link><pubDate>Thu, 19 Nov 2026 08:00:00 GMT</pubDate>
  <description>Europol supported the operation against the phishing gang.</description></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Example Register</title>
<entry><title>Kjell confirms Akira ransomware attack, says customer data stolen</title>
  <link rel="alternate" href="https://register.example.org/2026/11/19/kjell_akira/"/>
  <published>2026-11-19T07:30:00Z</published><author><name>Reg Hack</name></author>
  <summary type="html">&lt;p&gt;Kjell said the Akira ransomware group stole customer records.&lt;/p&gt;</summary></entry>
<entry><title>Infostealer campaign abuses fake CAPTCHA pages to spread Lumma</title>
  <link href="https://register.example.org/2026/11/19/clickfix/"/>
  <updated>2026-11-19T12:00:00+01:00</updated>
  <content type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml"><p>The <em>ClickFix</em> lure drops an infostealer malware.</p></div></content></entry>
</feed>"""

GNEWS = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>"ransomware" - Google News</title>
<item><title>Akira ransomware hits Nordic retailer Kjell, leaks 40GB of data - Example Security News</title>
  <link>https://news.google.com/rss/articles/CBMiAAA?oc=5</link><pubDate>Wed, 18 Nov 2026 09:30:00 GMT</pubDate>
  <description>&lt;a href="https://news.google.com/rss/articles/CBMiAAA"&gt;Akira ransomware hits Nordic retailer Kjell, leaks 40GB of data&lt;/a&gt;&amp;nbsp;&amp;nbsp;&lt;font color="#6f6f6f"&gt;Example Security News&lt;/font&gt;</description>
  <source url="https://news.example.com">Example Security News</source></item>
<item><title>Kjell ransomware attack: Akira gang claims theft of customer data - Nordic Daily</title>
  <link>https://news.google.com/rss/articles/CBMiBBB?oc=5</link><pubDate>Thu, 19 Nov 2026 06:00:00 GMT</pubDate>
  <description>x</description><source url="https://nordicdaily.example">Nordic Daily</source></item>
</channel></rss>"""

MASTODON = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>#ransomware</title>
<item><guid isPermaLink="true">https://infosec.exchange/@analyst/1133</guid><link>https://infosec.exchange/@analyst/1133</link>
  <pubDate>Thu, 19 Nov 2026 11:00:00 +0000</pubDate>
  <description>&lt;p&gt;Akira just posted Kjell on their leak site, 40GB. Ransomware season never ends &lt;a href="#"&gt;#ransomware&lt;/a&gt;&lt;/p&gt;</description></item>
<item><guid>https://infosec.exchange/@cat/1</guid><link>https://infosec.exchange/@cat/1</link>
  <pubDate>Thu, 19 Nov 2026 11:05:00 +0000</pubDate><description>Look at my cat</description></item>
</channel></rss>"""

BING = b"""<?xml version="1.0" encoding="utf-8" ?><rss version="2.0"><channel><title>Bing: site:linkedin.com/pulse ransomware</title>
<item><title>Lessons from the Kjell ransomware attack | Pat Analyst</title><link>https://www.linkedin.com/pulse/lessons-kjell-ransomware-attack-pat-analyst</link>
  <description>Akira ransomware hit Kjell this week. Here is what retailers should take from the leak site claims.</description></item>
<item><title>Ransomware readiness guide</title><link>https://spam.example.net/guide</link><description>Ransomware guide.</description></item>
</channel></rss>"""

XXE = b"""<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]><rss><channel><item><title>&b;</title><link>https://x</link></item></channel></rss>"""

PAGE = b"""<html><head><meta name="description" content="Kjell, a Nordic electronics retailer, was hit by the Akira ransomware gang.">
<meta property="article:published_time" content="2026-11-18T09:00:00Z"></head>
<body><nav><p>Menu menu menu menu menu menu menu menu menu menu menu menu menu menu menu</p></nav>
<article><p>Kjell Group confirmed on Wednesday that attackers encrypted parts of its network and stole customer data.</p>
<p>The Akira ransomware gang added the company to its leak site and claims to hold 40GB of files.</p></article>
<script>var x = "<p>not text</p>";</script></body></html>"""


def feeds():
    return [
        news.Feed("example-news", "Example Security News", "news", "https://news.example.com/feed", enrich=True),
        news.Feed("example-register", "Example Register", "news", "https://register.example.org/headlines.atom"),
        news.Feed("gnews", "Google News search", "news", "https://news.google.com/rss/search?q={q}", queries=["ransomware"]),
        news.Feed("masto", "infosec.exchange", "social", "https://infosec.exchange/tags/{q}.rss", queries=["ransomware"]),
        news.Feed("linkedin-bing", "LinkedIn (Bing)", "linkedin", "https://www.bing.com/search?format=rss&q={q}", queries=["site:linkedin.com/pulse ransomware"]),
        news.Feed("hostile", "Hostile", "news", "https://evil.example/feed"),
        news.Feed("off", "Disabled", "news", "https://off.example/feed", enabled=False),
    ]


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        self.calls.append((u, dict(req.headers)))
        if u == "https://news.example.com/feed":
            if req.headers.get("if-none-match") == '"v1"':
                return httpx.Response(304)
            return httpx.Response(200, content=RSS, headers={"etag": '"v1"', "content-type": "application/rss+xml"})
        if u.startswith("https://register.example.org/headlines"):
            return httpx.Response(200, content=ATOM)
        if u.startswith("https://news.google.com/rss/search"):
            return httpx.Response(200, content=GNEWS)
        if u.startswith("https://infosec.exchange/tags/ransomware.rss"):
            return httpx.Response(200, content=MASTODON)
        if u.startswith("https://www.bing.com/search"):
            return httpx.Response(200, content=BING)
        if u == "https://evil.example/feed":
            return httpx.Response(200, content=XXE)
        if u == "https://news.example.com/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private/\n")
        if u.startswith("https://news.example.com/akira-kjell"):
            return httpx.Response(200, content=PAGE, headers={"content-type": "text/html; charset=utf-8"})
        if req.url.host.endswith("linkedin.com"):
            raise AssertionError("linkedin.com must never be fetched")
        return httpx.Response(404)


@pytest.fixture
def s():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    with Session(eng) as ses:
        ses.add_all([Actor(id="actor:akira", name="Akira", kind="ransomware", aliases=["Akira"]),
                     Actor(id="actor:lockbit3", name="LockBit 3.0", kind="ransomware", aliases=["LockBit", "LockBit 3.0"])])
        # a ThreatCluster digest of the same story, two days before
        src = Source(name="threatcluster-incidents", kind="archive", layer="text")
        ses.add(src)
        ses.flush()
        ses.add(Document(source_id=src.id, source_key="abc12345", kind="incident-report",
                         title="Akira Ransomware Hits Nordic Retailer Kjell", body="The Akira ransomware group claimed Kjell.",
                         published="2026-11-17", url="https://threatcluster.io/threats/abc12345",
                         meta={"outlets": ["Bleepingcomputer", "Nordic Daily"], "categories": ["ransomware"], "threat_score": 40}))
        # background: other stories, so word rarity (IDF) behaves as in a real corpus of thousands
        words = ["Hospital", "Council", "Airline", "Brewery", "Insurer", "Telecom", "Port", "Utility", "University", "Retailer"]
        places = ["Ohio", "Bavaria", "Quebec", "Osaka", "Lyon", "Perth", "Leeds", "Turin", "Gdansk", "Porto", "Austin", "Cork"]
        for i in range(120):
            ses.add(Document(source_id=src.id, source_key=f"bg{i}", kind="incident-report",
                             title=f"LockBit Ransomware Hits {places[i % 12]} {words[i % 10]} Number {i}",
                             published=f"2026-{(i % 10) + 1:02d}-{(i % 27) + 1:02d}", meta={"categories": ["ransomware"]}))
        ses.commit()
        yield ses


def run(s, rec, **kw):
    http = news.Http(client=httpx.Client(transport=httpx.MockTransport(rec), headers={"User-Agent": news.UA}), delay=0)
    return news.refresh(s, feeds=feeds(), http=http, today=TODAY, **kw)


def test_classifier_keeps_crime_and_drops_the_rest():
    assert classify("Akira ransomware hits Kjell").relevant
    assert classify("Police arrest 12 over phishing ring").primary in ("phishing", "law-enforcement")
    assert not classify("Microsoft releases new Windows 11 build").relevant
    assert not classify("Police arrest burglar in Leeds", "He stole a bicycle.").relevant      # not cybercrime
    assert not classify("Critical PostgreSQL vulnerability allows remote code execution").relevant   # context only
    assert classify("Quiet week", "", actors=1).relevant


def test_parsers_and_tidy():
    rss = news.parse_feed(RSS)
    assert len(rss) == 3 and rss[0].published == "2026-11-18" and rss[0].author == "Jane Writer"
    assert rss[0].summary == "The Akira ransomware gang listed Kjell on its leak site."
    atom = news.parse_feed(ATOM)
    assert atom[0].link.endswith("/kjell_akira/") and atom[1].published == "2026-11-19"
    assert "ClickFix lure drops an infostealer" in atom[1].summary
    g = news.tidy(news.parse_feed(GNEWS)[0], feeds()[2])
    assert g.title == "Akira ransomware hits Nordic retailer Kjell, leaks 40GB of data" and g.outlet == "Example Security News"
    m = news.tidy(news.parse_feed(MASTODON)[0], feeds()[3])
    assert m.title.startswith("Akira just posted Kjell") and m.author == "@analyst" and m.outlet == "infosec.exchange"
    li = [news.tidy(i, feeds()[4]) for i in news.parse_feed(BING)]
    assert li[1] is None                                                     # not on linkedin.com
    assert li[0].title == "Lessons from the Kjell ransomware attack" and li[0].author == "Pat Analyst" and li[0].outlet == "LinkedIn"
    with pytest.raises(news.FeedError):
        news.parse_feed(XXE)
    with pytest.raises(news.FeedError):
        news.parse_feed(b"<html><body>Access denied</body></html")
    assert news.canonical_url("http://WWW.Example.com/a/?utm_source=x&id=3#top") == "https://example.com/a?id=3"


def test_refresh_filters_dedups_enriches_and_clusters(s):
    rec = Recorder()
    out = run(s, rec)
    pf = out["per_feed"]
    assert pf["hostile"]["status"] == "failed" and "entities" in pf["hostile"]["errors"][0]
    assert "off" not in pf
    assert pf["example-news"]["items"] == 3 and pf["example-news"]["kept"] == 2          # the Windows story is dropped
    assert pf["masto"]["kept"] == 1                                                       # the cat is not cybercrime
    assert pf["gnews"]["inserted"] == 1                                                   # same outlet + title as the RSS item
    docs = {d.title: d for d in s.scalars(select(Document).where(Document.kind.in_(news.DOC_KINDS)))}
    kjell = docs["Akira ransomware hits Nordic retailer Kjell, leaks 40GB of data"]
    assert kjell.url.startswith("https://news.example.com/akira-kjell") and kjell.meta["outlet"] == "Example Security News"
    assert kjell.meta["enriched"] and "encrypted parts of its network" in kjell.body and "not text" not in kjell.body
    assert "ransomware" in kjell.meta["categories"]
    li = docs["Lessons from the Kjell ransomware attack"]
    assert li.kind == "linkedin-post" and li.meta["date_estimated"] and li.published == TODAY.isoformat()
    assert s.scalar(select(func.count()).select_from(Extraction).where(Extraction.document_id == kjell.id, Extraction.norm == "actor:akira"))
    assert not any(httpx.URL(u).host.endswith("linkedin.com") for u, _ in rec.calls)
    # the Kjell story: digest + outlet article + Register + Google News copy from another outlet + Mastodon + LinkedIn
    st = s.scalar(select(StoryCluster).join(StoryMember, StoryMember.story_id == StoryCluster.id).where(StoryMember.document_id == kjell.id))
    assert st.title == "Akira Ransomware Hits Nordic Retailer Kjell"                     # the digest leads
    assert st.docs >= 4 and set(st.kinds) >= {"digest", "news", "social"} and "actor:akira" in st.actors
    assert st.outlets >= 3                                                               # Bleepingcomputer, Nordic Daily, Example...
    # the unrelated phishing arrest stays its own story
    other = s.scalar(select(StoryMember.story_id).where(StoryMember.document_id == docs["Police arrest 12 in Spain over phishing ring that stole EUR 3 million"].id))
    assert other != st.id
    # second run: the RSS feed answers 304 to its ETag, nothing is duplicated
    n = s.scalar(select(func.count()).select_from(Document))
    rec2 = Recorder()
    out2 = run(s, rec2)
    assert out2["per_feed"]["example-news"]["status"] == "not-modified" and out2["inserted"] == 0
    assert s.scalar(select(func.count()).select_from(Document)) == n
    assert s.get(FeedState, "example-news").total == 2


def test_clustering_is_deterministic_and_respects_digests(s):
    run(s, Recorder())
    a = stories.rebuild(s)
    ids1 = sorted(s.scalars(select(StoryCluster.id)))
    b = stories.rebuild(s)
    assert a == b and ids1 == sorted(s.scalars(select(StoryCluster.id)))
    # two digests never merge, however alike
    src = s.scalar(select(Source).where(Source.name == "threatcluster-incidents"))
    s.add(Document(source_id=src.id, source_key="abc99999", kind="incident-report", title="Akira Ransomware Hits Nordic Retailer Kjell Again",
                   published="2026-11-18", meta={"categories": ["ransomware"]}))
    s.commit()
    stories.rebuild(s)
    digests = s.scalars(select(StoryMember.story_id).join(Document, Document.id == StoryMember.document_id)
                        .where(Document.kind == "incident-report")).all()
    assert len(set(digests)) == len(digests)


def test_news_api(s, monkeypatch):
    run(s, Recorder())
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import news_api

    def db():
        yield s
    app = FastAPI()
    app.include_router(news_api.make_router(db, lambda s, k, fn: fn()))
    monkeypatch.setattr(news, "load_feeds", feeds)
    c = TestClient(app)
    w = {"start": "2026-11-15", "end": "2026-11-20"}
    sm = c.get("/api/news/summary", params=w).json()
    assert sm["totals"]["stories"] >= 2 and sm["totals"]["by_type"]["news"] >= 3 and sm["totals"]["by_type"]["linkedin"] == 1
    assert sum(b["total"] for b in sm["series"]["buckets"]) == sm["totals"]["documents"]
    assert any(a["id"] == "actor:akira" for a in sm["actors"])
    top = c.get("/api/news/stories", params=w).json()
    assert top["rows"][0]["title"] == "Akira Ransomware Hits Nordic Retailer Kjell"
    one = c.get(f"/api/news/stories/{top['rows'][0]['id']}").json()
    assert {m["type"] for m in one["members"]} >= {"digest", "news", "social"}
    assert c.get("/api/news/stories", params={**w, "type": "linkedin"}).json()["total"] >= 1
    assert c.get("/api/news/stories", params={**w, "category": "phishing"}).json()["total"] >= 1
    assert c.get("/api/news/stories", params={**w, "q": "spain"}).json()["total"] == 1
    assert c.get("/api/news/stories", params={**w, "category": "nope"}).status_code == 422
    arts = c.get("/api/news/articles", params={**w, "actor": "actor:akira"}).json()
    assert arts["total"] >= 3 and arts["rows"][0]["date"] >= arts["rows"][-1]["date"]
    f = c.get("/api/news/feeds").json()
    assert {x["id"] for x in f["feeds"]} >= {"example-news", "hostile"}
    assert next(x for x in f["feeds"] if x["id"] == "hostile")["status"] == "failed"
    # fetch times say they are UTC: a browser reading them as local time showed "just now" for hours-old reads
    fetched = next(x for x in f["feeds"] if x["id"] == "example-news")["last_fetch"]
    assert fetched.endswith("+00:00")
    # weekly volume over all the news: the time bar on the News page
    v = c.get("/api/news/volume").json()
    assert v["first"] and v["last"] and v["buckets"]
    assert sum(b["documents"] for b in v["buckets"]) == len(news_api.NEWS.get(s).docs)
    assert all(date.fromisoformat(b["t"]).weekday() == 0 for b in v["buckets"])   # weeks start on Monday


def test_shipped_feed_list_is_valid():
    fs = news.load_feeds()
    assert len(fs) >= 20 and {f.kind for f in fs} == set(news.KINDS)
    for f in fs:
        for url, q in f.urls():
            assert url.startswith("https://") and "{q}" not in url


def test_check_reports_each_url():
    def handler(req):
        u = str(req.url)
        if u == "https://ok.example/feed":
            return httpx.Response(200, content=RSS)
        if u == "https://moved.example/feed":
            return httpx.Response(301, headers={"location": "https://ok.example/feed"})
        if u == "https://html.example/feed":
            return httpx.Response(200, content=b"<html><body>Please enable cookies</body></html>")
        if u == "https://empty.example/feed":
            return httpx.Response(200, content=b"<rss version='2.0'><channel><title>t</title></channel></rss>")
        if u.startswith("https://down.example"):
            raise httpx.ConnectError("no route", request=req)
        return httpx.Response(404)
    fs = [news.Feed("ok", "Ok", "news", "https://ok.example/feed"), news.Feed("moved", "Moved", "news", "https://moved.example/feed"),
          news.Feed("html", "Html", "news", "https://html.example/feed"), news.Feed("empty", "Empty", "news", "https://empty.example/feed"),
          news.Feed("gone", "Gone", "news", "https://gone.example/feed"), news.Feed("down", "Down", "social", "https://down.example/{q}.rss", queries=["a", "b"]),
          news.Feed("off", "Off", "news", "https://gone.example/off", enabled=False)]
    http = news.Http(client=httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True), delay=0)
    rows = {(r["feed"], r["query"]): r for r in news.check(fs, http)}
    assert rows[("ok", None)]["verdict"] == "ok" and rows[("ok", None)]["items"] == 3 and rows[("ok", None)]["newest"] == "2026-11-19"
    assert rows[("moved", None)]["verdict"] == "ok" and rows[("moved", None)]["final_url"] == "https://ok.example/feed"
    assert rows[("html", None)]["verdict"] == "not-a-feed"
    assert rows[("empty", None)]["verdict"] == "empty"
    assert rows[("gone", None)]["verdict"] == "http-error" and rows[("gone", None)]["status"] == 404
    assert rows[("down", "a")]["verdict"] == rows[("down", "b")]["verdict"] == "unreachable"
    assert ("off", None) not in rows and ("off", None) in {(r["feed"], r["query"]) for r in news.check(fs, http, include_disabled=True)}


def test_clustering_avoids_false_merges_seen_in_real_news():
    """Patterns from a live run (Nov 2026): one outlet's headline template, month names in round-ups, and legal
    boilerplate must not glue different stories together; a real multi-outlet story still groups."""
    def doc(i, title, outlet, day):
        return stories._Doc(i, "news-article", f"2026-11-{day:02d}", title, "", f"k{i}", {"outlet": outlet},
                            stories.title_tokens(title), stories.Counter(), set(), stories.Counter(), stories.outlet_key(outlet))
    filler = [doc(1000 + i, f"Filler headline about topic{i} and subject{i}", f"Outlet{i}", 1 + i % 20) for i in range(200)]
    docs = filler + [
        doc(1, "AARP Data Breach? Attorneys Investigate Hackers' Claims", "ClassAction.org", 18),
        doc(2, "CobbleStone Software Data Breach? Attorneys Investigate Reports", "ClassAction.org", 19),
        doc(3, "Ochsner Health Data Breach? Attorneys Investigate Hackers' Claims", "ClassAction.org", 19),
        doc(4, "Ochsner Health confirms data breach in Microsoft system", "KLFY", 20),
        doc(5, "16th November – Threat Intelligence Report", "Check Point Research", 16),
        doc(6, "A week in security (November 9 – November 15)", "Malwarebytes Labs", 16),
        doc(7, "Hackers Give NVIDIA Until November 28 As Ransomware Gang Threatens Data Leak", "HotHardware", 17),
        doc(8, "Vanderbilt University faces class-action lawsuit after BYOD ransomware attack", "Beinsure", 18),
        doc(9, "Paychex faces class-action lawsuit over alleged data breach", "NY Daily Record", 19),
        doc(10, "Visa, Mastercard and JPMorgan Customer Data Leaked by Hackers", "WSJ", 18),
        doc(11, "Hackers Leak Personal Data Of Thousands Of Visa, Mastercard, And JPMorgan Chase Customers", "Wccftech", 18),
        doc(12, "Vendor data breach exposes Chase, Visa, Mastercard customer info", "BleepingComputer", 19),
    ]
    docs.sort(key=lambda d: (d.date, d.id))
    story_of = {}
    for i, st in enumerate(stories.cluster(docs)):
        for d, _ in st.members:
            story_of[d.id] = i
    assert len({story_of[1], story_of[2], story_of[3]}) == 3          # one outlet's template is not corroboration
    assert story_of[3] == story_of[4]                                   # ... but another outlet on Ochsner is
    assert story_of[7] not in (story_of[5], story_of[6]) and story_of[5] != story_of[6]   # "November" is no anchor
    assert story_of[8] != story_of[9]                                   # "class-action lawsuit" is no anchor
    assert story_of[10] == story_of[11] == story_of[12]                 # a real multi-outlet story groups


def test_a_named_organisation_joins_differently_worded_headlines():
    """Seen in the Nov 2026 feeds: two outlets on the FIFA breach shared only the word "FIFA" and stayed two stories.
    A rare name in both headlines within three days, with a shared crime category, now joins them; a shared place
    ("Japan") or platform ("GitHub") does not."""
    def doc(i, title, outlet, day, cats=("data-breach",)):
        return stories._Doc(i, "news-article", f"2026-11-{day:02d}", title, "", f"k{i}", {"outlet": outlet, "categories": list(cats)},
                            stories.title_tokens(title), stories.Counter(), set(), stories.Counter(), stories.outlet_key(outlet),
                            stories.name_tokens(title))
    filler = [doc(1000 + i, f"Filler headline about topic{i} and subject{i}", f"Outlet{i}", 1 + i % 20) for i in range(300)]
    docs = filler + [
        doc(1, "FIFA confirms cyberattack after ransomware group HBHC threatens to leak data", "BleepingComputer", 25),
        doc(2, "FIFA says hackers accessed 'limited set of personal and business information'", "The Record", 26),
        doc(3, "FIFA World Cup ticket scams surge ahead of draw", "Scam Watch", 26, cats=("fraud",)),   # other crime
        doc(4, "Tower Records becomes latest Japan retailer hit by data breach", "The Register", 20),
        doc(5, "McDonald's Japan data breach exposes customer location information", "BleepingComputer", 21),
        doc(6, "North Korea-linked PolinRider poisons over 7,600 GitHub repositories", "The Hacker News", 22, cats=("malware",)),
        doc(7, "Cyberint reports a Windows campaign distributing RevStealer through GitHub", "Cyberint", 22, cats=("malware",)),
    ]
    docs.sort(key=lambda d: (d.date, d.id))
    story_of = {d.id: i for i, st in enumerate(stories.cluster(docs)) for d, _ in st.members}
    assert stories.name_tokens("FIFA says hackers accessed data") == {"fifa"}
    assert "japan" not in stories.name_tokens("McDonald's Japan data breach") and \
        "github" not in stories.name_tokens("RevStealer through GitHub")
    assert story_of[1] == story_of[2]                 # one organisation, one event
    assert story_of[3] != story_of[1]                 # same name, different crime
    assert story_of[4] != story_of[5]                 # a country is not an organisation
    assert story_of[6] != story_of[7]                 # a platform is not the subject


def test_snapshots_rebuild_in_background_without_blocking(tmp_path, monkeypatch):
    import threading
    import time as _t
    from types import SimpleNamespace
    from app.snapcache import Snapshots
    monkeypatch.delenv("SNAPSHOT_SYNC", raising=False)
    eng = create_engine(f"sqlite:///{tmp_path / 'x.sqlite'}")
    state = {"v": 1}
    release = threading.Event()

    def load(s, v):
        if v[0] > 1:
            release.wait(5)                 # a slow rebuild
        return SimpleNamespace(version=v, value=v[0])
    snaps = Snapshots("t", lambda s: (state["v"],), load)
    with Session(eng) as ses:
        assert snaps.get(ses).value == 1                     # first build is synchronous
        state["v"] = 2
        t0 = _t.time()
        assert snaps.get(ses).value == 1                     # data changed: the old snapshot answers at once
        assert _t.time() - t0 < 0.5
        release.set()
        for _ in range(50):
            if snaps.get(ses).value == 2:
                break
            _t.sleep(0.05)
        assert snaps.get(ses).value == 2                     # and the rebuilt one takes over


def test_story_summaries_do_not_depend_on_the_hash_seed(tmp_path):
    """Same input, same output: tied tags (two groups named equally often) must come out in the same order whatever
    PYTHONHASHSEED the process got."""
    import subprocess, sys
    code = ("from collections import Counter\nfrom app import stories\n"
            "d = stories._Doc(1,'news-article','2026-11-20','t','','k',{'outlet':'X','categories':[]},{'t'},"
            "Counter({'actor:conti':1,'actor:dragonforce':1,'actor:akira':1}),{'CVE-2025-1','CVE-2025-2','CVE-2025-3'},"
            "Counter({'US':1,'CN':1,'KH':1}))\n"
            "r = stories.summarize(stories._Story(founder=d, members=[(d, 1.0)], last=d.date))\n"
            "print(r['actors'], r['cves'], r['countries'])")
    outs = {subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True,
                           env={**__import__("os").environ, "PYTHONHASHSEED": str(seed)}).stdout for seed in (1, 2, 3, 4, 5)}
    assert len(outs) == 1, outs


def test_news_multi_value_filters_and_facets(s, monkeypatch):
    run(s, Recorder())
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import news_api

    def db():
        yield s
    app = FastAPI()
    app.include_router(news_api.make_router(db, lambda s, k, fn: fn()))
    c = TestClient(app)
    w = {"start": "2026-11-15", "end": "2026-11-20"}
    total = c.get("/api/news/stories", params=w).json()["total"]
    n_li = c.get("/api/news/stories", params={**w, "type": "linkedin"}).json()["total"]
    n_news = c.get("/api/news/stories", params={**w, "type": "news"}).json()["total"]
    both = c.get("/api/news/stories", params={**w, "type": "linkedin,news"}).json()["total"]
    assert n_li >= 1 and n_news >= 1 and max(n_li, n_news) <= both <= n_li + n_news and both <= total
    assert c.get("/api/news/stories", params={**w, "type": "linkedin,bogus"}).status_code == 422
    n_ph = c.get("/api/news/stories", params={**w, "category": "phishing"}).json()["total"]
    n_rw = c.get("/api/news/stories", params={**w, "category": "ransomware"}).json()["total"]
    both_c = c.get("/api/news/stories", params={**w, "category": "phishing,ransomware"}).json()["total"]
    assert n_ph >= 1 and max(n_ph, n_rw) <= both_c <= n_ph + n_rw
    assert c.get("/api/news/stories", params={**w, "category": "phishing,nope"}).status_code == 422
    assert c.get("/api/news/stories", params={**w, "actor": ",".join(f"actor:x{i}" for i in range(31))}).status_code == 422
    sm = c.get("/api/news/summary", params={**w, "type": "linkedin,news", "category": "phishing,ransomware"}).json()
    assert sm["totals"]["stories"] == c.get("/api/news/stories", params={**w, "type": "linkedin,news", "category": "phishing,ransomware"}).json()["total"]

    fx = c.get("/api/news/facets", params=w).json()
    assert fx["total"] == total and [f["key"] for f in fx["facets"]] == ["type", "category", "actor"]
    cnt = {f["key"]: {v["v"]: v["n"] for v in f["values"]} for f in fx["facets"]}
    assert cnt["type"]["linkedin"] == n_li and cnt["type"]["news"] == n_news and cnt["category"]["phishing"] == n_ph
    assert [f["label"] for f in fx["facets"]] == ["source", "category", "group"]
    # a facet's counts leave out its own selection and keep the others'
    sel = c.get("/api/news/facets", params={**w, "type": "linkedin", "category": "phishing"}).json()
    cs = {f["key"]: {v["v"]: v["n"] for v in f["values"]} for f in sel["facets"]}
    both_ticks = c.get("/api/news/stories", params={**w, "type": "linkedin", "category": "phishing"}).json()["total"]
    assert sel["total"] == both_ticks
    assert cs["type"]["news"] == c.get("/api/news/stories", params={**w, "type": "news", "category": "phishing"}).json()["total"]
    assert cs["category"]["ransomware"] == c.get("/api/news/stories", params={**w, "type": "linkedin", "category": "ransomware"}).json()["total"] \
        or "ransomware" not in cs["category"]
    # a ticked value with no stories stays listed so it can be unticked
    z = c.get("/api/news/facets", params={**w, "type": "linkedin", "category": "ransomware,phishing"}).json()
    assert {v["v"] for f in z["facets"] if f["key"] == "category" for v in f["values"]} >= {"ransomware", "phishing"}
    assert c.get("/api/news/facets", params={**w, "category": "nope"}).status_code == 422
