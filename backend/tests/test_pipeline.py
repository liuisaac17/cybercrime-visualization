"""End-to-end: ingest -> outbox -> index sync -> reconciliation detects & repairs drift.
Runs against SQLite in memory so it needs no services: `pytest -q`."""
from datetime import date

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.ingest import ingest
from app.models import Base, SearchOutbox, Sighting, Victim
from app.normalize import Rejected, normalize_post, normalize_title
from app.search_sync import InMemoryIndex, reconcile, sync_outbox
from app.sources import SourceInfo

POSTS = [
    {"post_title": "Acme Corp", "group_name": "LockBit3", "discovered": "2024-02-01 10:00:00.000000"},
    {"post_title": "ACME corp.", "group_name": "lockbit3", "discovered": "2024-02-01 18:00:00"},   # same victim, same day
    {"post_title": "acme.com", "group_name": "play", "discovered": "2024-02-02 09:00:00"},
    {"post_title": "10.1.2.3", "group_name": "play", "discovered": "2024-03-05 09:00:00"},
    {"post_title": "", "group_name": "play", "discovered": "2024-03-05 09:00:00"},               # rejected
    {"post_title": "Future Inc", "group_name": "play", "discovered": "2099-01-01 00:00:00"},     # rejected
]


class Fake:
    def __init__(self, name, posts):
        self.info = SourceInfo(name, "archive", None, None); self.posts = posts
    def fetch_posts(self): yield from self.posts
    def fetch_groups(self): yield {"name": "play", "captcha": True}


@pytest.fixture
def s():
    e = create_engine("sqlite://"); Base.metadata.create_all(e)
    with Session(e) as session:
        yield session


def test_normalize():
    assert normalize_title("https://www.Acme.com/") == ("acme.com", "domain")
    assert normalize_title("10.1.2.3:443") == ("10.1.2.3", "ip")
    assert normalize_title("Acme Corp.")[0] == "acme"
    with pytest.raises(Rejected):
        normalize_post({"post_title": "x", "group_name": "g", "discovered": "not a date"})


def test_ingest_dedup_and_cross_source(s):
    r1 = ingest(s, Fake("a", POSTS))
    assert (r1.status, r1.fetched, r1.inserted, r1.duplicates, r1.rejected) == ("ok", 6, 3, 1, 2)
    r2 = ingest(s, Fake("b", POSTS[:2]))           # a second source re-reports the same victim
    assert (r2.inserted, r2.duplicates) == (0, 2)
    assert s.scalar(select(func.count()).select_from(Victim)) == 3
    assert s.scalar(select(func.count()).select_from(Sighting)) == 4   # 3 from a + 1 victim confirmed by b


def test_sync_and_reconcile_repairs_drift(s):
    ingest(s, Fake("a", POSTS))
    idx = InMemoryIndex()
    assert sync_outbox(s, idx) == 3 and len(idx.docs) == 3
    assert reconcile(s, idx, date(2024, 1, 1))["days_mismatched"] == 0
    lost = next(iter(idx.docs)); idx.docs.pop(lost)                       # index loses a doc
    idx.docs[999] = {"id": 999, "discovered": "2024-02-02T00:00:00+00:00"} # and gains an orphan
    rep = reconcile(s, idx, date(2024, 1, 1))
    assert rep["requeued_missing"] == 1 and rep["deleted_orphans"] == 1
    sync_outbox(s, idx)
    assert reconcile(s, idx, date(2024, 1, 1))["days_mismatched"] == 0
    assert s.scalar(select(func.count()).select_from(SearchOutbox).where(SearchOutbox.processed_at.is_(None))) == 0


def test_ransomlook_adapter_with_mocked_api(s):
    """Response shapes copied from RansomLook's API (website/web/api/genericapi.py)."""
    import httpx
    from app.sources import RansomLookAPI
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path.startswith("/api/posts/period/"):
            start = req.url.path.split("/")[4]
            if start == "2025-06-01":
                return httpx.Response(200, json=[
                    {"post_title": "Example Hospital", "discovered": "2025-06-03 11:00:00.123456", "description": "",
                     "website": "example-hospital.org", "link": "", "screen": "aGk=", "source": "aGk=", "group_name": "qilin"},
                    {"post_title": "example.com", "discovered": "2025-06-20 08:00:00", "group_name": "akira"}])
            return httpx.Response(200, json=[])
        if req.url.path == "/api/groups":
            return httpx.Response(200, json=["qilin"])
        return httpx.Response(404)

    client = httpx.Client(base_url="https://www.ransomlook.io", transport=httpx.MockTransport(handler))
    run = ingest(s, RansomLookAPI(since=date(2025, 6, 1), until=date(2025, 7, 15), client=client))
    assert (run.status, run.fetched, run.inserted) == ("ok", 2, 2)
    assert "/api/posts/period/2025-06-01/2025-07-01" in calls and "/api/posts/period/2025-07-02/2025-07-15" in calls
    v = s.scalar(select(Victim).where(Victim.website == "example-hospital.org"))
    assert v.title_kind == "org"
    assert not any(c.startswith("/api/group/") for c in calls)   # heavy per-group endpoint never called
    raw = s.scalar(select(func.count()).select_from(SearchOutbox))
    assert raw == 2


def test_status_tags_and_resume_date(s):
    from app.ingest import resume_date
    assert normalize_title("[DISCLOSED]Acme Corp") == normalize_title("Acme Corp")
    assert normalize_title("(UPDATE) acme.com") == ("acme.com", "domain")
    ingest(s, Fake("ransomwatch", POSTS))
    # RansomLook has never run: start on the archive's last day (no multi-day cross-source overlap)
    assert resume_date(s, "ransomlook") == date(2024, 3, 5)


def test_second_source_updates_existing_group_on_sqlite(tmp_path):
    """Regression: SQLite returns naive datetimes for stored groups; a new aware timestamp must still compare."""
    e = create_engine(f"sqlite:///{tmp_path / 'x.sqlite'}"); Base.metadata.create_all(e)
    with Session(e) as s1:
        ingest(s1, Fake("a", POSTS))
    with Session(e) as s2:   # fresh session -> group rows are re-read from SQLite (naive datetimes)
        r = ingest(s2, Fake("b", [{"post_title": "Newco", "group_name": "play", "discovered": "2024-06-01 00:00:00"}]))
        assert (r.status, r.inserted) == ("ok", 1)
