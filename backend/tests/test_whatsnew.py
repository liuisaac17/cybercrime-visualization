"""GET /api/whatsnew: each kind's selection rule and thresholds, `since`, stable ids, ordering, an empty database."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import news_api, whatsnew
from app import queries as Q
from app.models import (Actor, Base, Document, Group, HealthBreach, Source, StateBreach, StoryCluster, Victim)

TODAY = date(2026, 12, 4)           # inside the changelog entry's 45 days
END = "2026-11-27"                  # the newest data date in the fixture


def day(n: int, base: str = END) -> str:
    return (date.fromisoformat(base) + timedelta(days=n)).isoformat()


@pytest.fixture(autouse=True)
def fresh():
    """The snapshots and the memo are process-wide and keyed by row counts: forget them between databases."""
    Q.DATA._cache._snap = None
    news_api.NEWS._cache._snap = None
    whatsnew._MEMO.clear()
    yield
    Q.DATA._cache._snap = None
    news_api.NEWS._cache._snap = None
    whatsnew._MEMO.clear()


def make_session(tmp_path, name="w"):
    eng = create_engine(f"sqlite:///{(tmp_path / (name + '.sqlite')).as_posix()}")
    Base.metadata.create_all(eng)
    return Session(eng)


def client(s: Session) -> TestClient:
    def db():
        yield s
    app = FastAPI()
    app.include_router(whatsnew.make_router(db))
    return TestClient(app)


class Seed:
    """Rows for one test database; `commit()` when done."""

    def __init__(self, s: Session):
        self.s = s
        self.n = 0
        s.add(Source(name="fixture", kind="archive", layer="statistics"))
        s.add(Group(slug="g", display_name="G"))
        s.flush()
        self.sid = s.query(Source).one().id
        self.gid = s.query(Group).one().id

    def actor(self, slug: str, name: str | None = None):
        self.s.add(Actor(id=f"actor:{slug}", name=name or slug.title(), kind="ransomware", aliases=[]))

    def claims(self, actor: str | None, d: str, k: int = 1, time: str = "12:00:00"):
        for _ in range(k):
            self.n += 1
            self.s.add(Victim(fingerprint=f"f{self.n}", group_id=self.gid, title=f"Org {self.n}", norm_title=f"org {self.n}",
                              title_kind="org", discovered=datetime.fromisoformat(f"{d}T{time}+00:00"),
                              actor_id=f"actor:{actor}" if actor else None, claim_id=self.n))

    def story(self, sid: str, title: str, first: str, outlets: int, docs: int | None = None):
        self.s.add(StoryCluster(id=f"story:{sid}", title=title, first_seen=first, last_seen=first, docs=docs or outlets,
                                outlets=outlets, score=1.0, kinds={}, categories=[], actors=[], cves=[], countries=[], outlet_names=[]))

    def doc(self, d: str, n: int = 1):
        for _ in range(n):
            self.n += 1
            self.s.add(Document(source_id=self.sid, source_key=f"d{self.n}", kind="news-article", title=f"Doc {self.n}", published=d))

    def hhs(self, name: str, n: int | None, d: str):
        self.n += 1
        self.s.add(HealthBreach(id=self.n, entity=name, state="MN", individuals=n, submitted=d, status="archive", source_id=self.sid))

    def wa(self, name: str, n: int | None, d: str):
        self.n += 1
        self.s.add(StateBreach(id=f"WA:{self.n}", state="WA", organization=name, submitted=d, residents=n, source_id=self.sid))

    def commit(self):
        self.s.commit()


def items(s, since=None, today=TODAY):
    return {i["kind"]: i for i in whatsnew.build(s, whatsnew.parse_since(since) if since else None, today)["items"]}


# ------------------------------------------------------------------ empty database
def test_empty_database_has_no_items(tmp_path, monkeypatch):
    monkeypatch.setattr(whatsnew, "FEATURES", [])
    with make_session(tmp_path) as s:
        r = client(s).get("/api/whatsnew")
        assert r.status_code == 200
        assert r.json()["items"] == [] and r.json()["as_of"] is None
        assert client(s).get("/api/whatsnew", params={"since": "2020-01-01T00:00:00Z"}).json()["items"] == []


def test_empty_database_still_shows_the_changelog(tmp_path):
    with make_session(tmp_path) as s:
        d = whatsnew.build(s, None, TODAY)
        assert [i["id"] for i in d["items"]] == ["feature:bubbles-2026-12"]


# ------------------------------------------------------------------ claims since the last visit
def test_claims_since_visit_needs_since_and_a_claim(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("akira", "Akira")
        z.claims("akira", day(-10), 3)
        z.commit()
        assert "claims-since-visit" not in items(s)                                   # no since
        assert "claims-since-visit" not in items(s, since=f"{day(-5)}T00:00:00Z")      # nothing newer than since


def test_claims_since_visit_counts_distinct_claims_after_since_and_names_the_top_actor(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("akira", "Akira")
        z.actor("lockbit", "LockBit")
        z.claims("akira", day(-20), 5)                         # before the visit
        z.claims("akira", day(-2), 4)
        z.claims("lockbit", day(-1), 2)
        z.claims(None, day(0), 1)
        # a second sighting of claim 1 is not a second claim
        s.flush()
        first = s.query(Victim).filter(Victim.title == "Org 6").one()
        s.add(Victim(fingerprint="dup", group_id=z.gid, title="Org 6 again", norm_title="org 6", title_kind="org",
                     discovered=datetime.fromisoformat(f"{day(-2)}T13:00:00+00:00"), actor_id="actor:akira", claim_id=first.claim_id))
        z.commit()
        it = items(s, since=f"{day(-3)}T00:00:00Z")["claims-since-visit"]
        assert it["priority"] == 100 and it["lead"] == "Since your last visit:" and it["cta"] == "See them"
        assert it["text"] == "7 new leak-site claims, most from Akira (4)."
        assert it["id"] == f"claims-since-visit:{day(-3)}:7"
        assert it["route"] == {"page": "overview", "rest": "", "params": {"start": day(-3), "end": END}}


def test_claims_since_visit_many_groups_when_no_actor_reaches_30_percent(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        for a in "abcdef":
            z.actor(a)
            z.claims(a, day(-1), 1)
        z.commit()
        assert items(s, since=f"{day(-3)}T00:00:00Z")["claims-since-visit"]["text"] == "6 new leak-site claims, from 6 groups."


def test_claims_since_visit_is_exactly_after_since(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("a")
        z.claims("a", day(-1), 1, time="10:00:00")
        z.claims("a", day(-1), 2, time="11:00:01")
        z.commit()
        it = items(s, since=f"{day(-1)}T11:00:00Z")["claims-since-visit"]
        assert it["text"].startswith("2 new leak-site claims")


def test_since_is_validated():
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    assert whatsnew.parse_since("2026-11-20T00:00:00Z", now) == datetime(2026, 11, 20, tzinfo=timezone.utc)
    assert whatsnew.parse_since("2026-11-20T02:00:00+02:00", now) == datetime(2026, 11, 20, tzinfo=timezone.utc)
    assert whatsnew.parse_since("2026-11-20", now) == datetime(2026, 11, 20, tzinfo=timezone.utc)
    for bad in (None, "", "yesterday", "2026-13-40", "2027-01-01T00:00:00Z", "'; drop table victims;--"):
        assert whatsnew.parse_since(bad, now) is None, bad


def test_unparsable_or_future_since_is_ignored_by_the_endpoint(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("a")
        z.claims("a", day(-1), 3)
        z.commit()
        c = client(s)
        for bad in ("nonsense", "2999-01-01T00:00:00Z"):
            r = c.get("/api/whatsnew", params={"since": bad})
            assert r.status_code == 200
            assert "claims-since-visit" not in {i["kind"] for i in r.json()["items"]}
        ok = c.get("/api/whatsnew", params={"since": "2020-01-01T00:00:00Z"}).json()
        assert "claims-since-visit" in {i["kind"] for i in ok["items"]}


# ------------------------------------------------------------------ top story
def test_top_story_is_the_most_outlets_among_stories_first_seen_in_the_last_7_days_of_news(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.doc(END)
        z.story("old", "Huge but old", day(-7), 40)             # first seen 8 days before the newest news: out
        z.story("a", "Edge of the window", day(-6), 3)          # exactly 7 days inclusive: in
        z.story("b", "A" * 150, day(-1), 9)
        z.story("c", "Fewer outlets", day(0), 4)
        z.commit()
        it = items(s)["top-story"]
        assert it["id"] == "top-story:story:b" and it["priority"] == 80
        assert it["lead"] == "In the news:" and it["cta"] == "Read the coverage"
        assert it["text"] == "A" * 109 + "… — 9 outlets."
        assert it["route"] == {"page": "news", "rest": "story:b", "params": {}}
        assert it["date"] == day(-1)


def test_top_story_is_measured_from_the_news_not_the_clock(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.doc("2026-01-10")
        z.story("a", "Months old but newest we have", "2026-01-09", 2)
        z.commit()
        assert items(s, today=date(2026, 12, 4))["top-story"]["id"] == "top-story:story:a"


def test_top_story_absent_without_a_recent_story(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.doc(END)
        z.story("old", "Old", day(-30), 12)
        z.commit()
        assert "top-story" not in items(s)


# ------------------------------------------------------------------ surge
def test_surge_picks_the_largest_increase_that_meets_both_thresholds(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        for a in ("akira", "play", "quiet", "steady", "nine"):
            z.actor(a)
        z.claims("akira", day(-2), 12); z.claims("akira", day(-9), 3)         # 12 vs 3: +9
        z.claims("play", day(-1), 20); z.claims("play", day(-8), 11)          # 20 vs 11: under 2x
        z.claims("quiet", day(-3), 15); z.claims("quiet", day(-10), 2)        # 15 vs 2: +13, the winner
        z.claims("steady", day(0), 30); z.claims("steady", day(-7), 30)       # flat
        z.claims("nine", day(0), 9)                                           # under 10
        z.claims("akira", day(-14), 50)                                       # older than 14 days: ignored
        z.commit()
        it = items(s)["surge"]
        assert it["id"] == f"surge:actor:quiet:{END}" and it["priority"] == 70
        assert it["lead"] == "Rising:" and it["cta"] == "Open Quiet"
        assert it["text"] == "Quiet posted 15 claims in the last 7 days of data, up from 2."
        assert it["route"] == {"page": "actors", "rest": "actor:quiet", "params": {}}


def test_surge_window_edges_and_exact_thresholds(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("edge")
        z.actor("anchor"); z.claims("anchor", END, 1)          # the claims data ends today
        z.claims("edge", day(-6), 10)         # first day of the last 7 days
        z.claims("edge", day(-7), 5)          # last day of the 7 before: 10 is exactly 2x 5
        z.claims("edge", day(-13), 1)         # first day of the earlier week (6 before -> total 6, then 10 < 12)
        z.commit()
        assert "surge" not in items(s)        # 10 vs 6 is not double
    whatsnew._MEMO.clear(); Q.DATA._cache._snap = None
    with make_session(tmp_path, "w2") as s:
        z = Seed(s)
        z.actor("edge")
        z.actor("anchor"); z.claims("anchor", END, 1)
        z.claims("edge", day(-6), 10)
        z.claims("edge", day(-7), 5)
        z.claims("edge", day(-14), 9)         # outside both windows
        z.commit()
        assert items(s)["surge"]["text"] == "Edge posted 10 claims in the last 7 days of data, up from 5."


def test_surge_leaves_out_bulk_dumps(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("dump")
        z.claims("dump", day(-1), Q.BULK_MIN)         # one group, one day, at least BULK_MIN claims: a dump
        z.commit()
        assert "surge" not in items(s)


def test_surge_id_changes_with_the_data_date(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("a")
        z.claims("a", END, 10)
        z.commit()
        first = items(s)["surge"]["id"]
        z.claims("a", day(1), 1)
        z.commit()
        assert items(s)["surge"]["id"] != first


# ------------------------------------------------------------------ big breach
def test_big_breach_prefers_hhs_and_uses_the_last_30_days_of_that_dataset(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.hhs("Ancient Giant", 90_000_000, "2026-08-01")      # more than 30 days before the dataset's newest: out
        z.hhs("Edge Clinic", 3_000, "2026-09-16")             # exactly 30 days before 2026-10-16: in
        z.hhs("Change Health", 192_700_000, "2026-10-01")
        z.hhs("Newest Small", 10, "2026-10-16")
        z.hhs("Unknown Size", None, "2026-10-10")
        z.wa("Washington Org", 5_000_000, "2026-11-14")       # bigger date, other unit: never compared
        z.commit()
        it = items(s)["big-breach"]
        assert it["id"].startswith("big-breach:hhs:") and it["priority"] == 60
        assert it["text"] == "Change Health reported a breach affecting 192.7 million people on 1 Oct 2026."
        assert it["lead"] == "Breach:" and it["cta"] == "See the biggest breaches"
        assert it["route"] == {"page": "crime", "rest": "breaches", "params": {}}
        assert it["date"] == "2026-10-01"


def test_big_breach_falls_back_to_washington_residents(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.wa("Old Org", 900_000, "2026-01-01")
        z.wa("Org A", 12_300, "2026-11-01")
        z.wa("Org B", 800, "2026-11-14")
        z.commit()
        it = items(s)["big-breach"]
        assert it["id"].startswith("big-breach:wa:")
        assert it["text"] == "Org A reported a breach affecting 12,300 Washington residents on 1 Nov 2026."


def test_big_breach_absent_without_sized_records(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.hhs("No size", None, "2026-10-01")
        z.hhs("Zero", 0, "2026-10-02")
        z.commit()
        assert "big-breach" not in items(s)


def test_compact_numbers():
    assert whatsnew.compact(999, "people") == "999 people"
    assert whatsnew.compact(12_345, "people") == "12,345 people"
    assert whatsnew.compact(1_000_000, "people") == "1 million people"
    assert whatsnew.compact(1_240_000, "people") == "1.2 million people"
    assert whatsnew.compact(192_700_000, "people") == "192.7 million people"
    assert whatsnew.compact(2_000_000_000, "people") == "2 billion people"


# ------------------------------------------------------------------ changelog feature
def test_feature_shows_for_45_days_from_release_by_the_real_date(tmp_path):
    with make_session(tmp_path) as s:
        rel = date(2026, 12, 3)
        assert "feature" not in items(s, today=rel - timedelta(days=1))
        it = items(s, today=rel)["feature"]
        assert it["id"] == "feature:bubbles-2026-12" and it["priority"] == 50 and it["lead"] == "New!"
        assert it["cta"] == "Find out more" and it["date"] == "2026-12-03"
        assert it["route"] == {"page": "crime", "rest": "breaches", "params": {}}
        assert it["text"].startswith("The biggest data breaches, year by year")
        assert "feature" in items(s, today=rel + timedelta(days=45))
        assert "feature" not in items(s, today=rel + timedelta(days=46))


# ------------------------------------------------------------------ order, ids, shape
def test_order_ids_and_response_shape(tmp_path):
    with make_session(tmp_path) as s:
        z = Seed(s)
        z.actor("quiet", "Quiet")
        z.claims("quiet", day(-1), 12)
        z.doc(END)
        z.story("a", "Story A", day(-1), 5)
        z.hhs("Big", 1_000_000, "2026-10-10")
        z.commit()
        r = client(s).get("/api/whatsnew", params={"since": f"{day(-4)}T00:00:00Z"})
        d = r.json()
        assert set(d) == {"data_version", "as_of", "items"} and d["as_of"] == END and d["data_version"]
        assert [i["kind"] for i in d["items"]] == ["claims-since-visit", "top-story", "surge", "big-breach", "feature"]
        assert [i["priority"] for i in d["items"]] == sorted((i["priority"] for i in d["items"]), reverse=True)
        for i in d["items"]:
            assert set(i) == {"id", "kind", "priority", "lead", "text", "cta", "route", "date"}
            assert i["id"].startswith(i["kind"] + ":") and set(i["route"]) == {"page", "rest", "params"}
        # the same data gives the same ids; one more claim changes the fact, so its id
        again = client(s).get("/api/whatsnew", params={"since": f"{day(-4)}T00:00:00Z"}).json()
        assert [i["id"] for i in again["items"]] == [i["id"] for i in d["items"]]
        z.claims("quiet", day(0), 1)
        z.commit()
        changed = client(s).get("/api/whatsnew", params={"since": f"{day(-4)}T00:00:00Z"}).json()
        old, new = {i["kind"]: i["id"] for i in d["items"]}, {i["kind"]: i["id"] for i in changed["items"]}
        assert new["claims-since-visit"] != old["claims-since-visit"]
        assert new["feature"] == old["feature"] and new["top-story"] == old["top-story"]


def test_equal_priority_orders_by_date_newest_first():
    a = {"id": "x:a", "priority": 50, "date": "2026-11-01"}
    b = {"id": "x:b", "priority": 50, "date": "2026-12-01"}
    c = {"id": "x:c", "priority": 80, "date": "2026-01-01"}
    assert [i["id"] for i in whatsnew._order([a, b, c])] == ["x:c", "x:b", "x:a"]
