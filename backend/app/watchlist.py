"""Watchlist: is an organisation, a supplier, a domain or a topic on a leak site or in the news?

  GET    /api/watchlist                       the watched terms, with how many claims and news documents match
  POST   /api/watchlist     {"term", "kind"}  watch a term (kind: name | domain | keyword)
  DELETE /api/watchlist/{id}                  stop watching it
  GET    /api/watchlist/matches?start&end     every match in the window, per term

Matching is literal and explainable: a name matches as a whole word or phrase, case-insensitive ("Ace" does not
match "Grace"); a domain matches with or without www. and as part of a longer host name ("example.com" matches
"mail.example.com"); a keyword matches anywhere. Claims are matched on the victim name as the leak site wrote it,
news on the headline and summary. A match is a lead to check, not a confirmed breach.

Changing the list needs a JSON request from the dashboard's own origin: the server runs on the user's machine, and a
web page elsewhere must not be able to add or remove terms through it (cross-site request forgery).
"""
from __future__ import annotations

import re
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Integer, String, inspect, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import news_api
from . import queries as Q
from .models import Base
from .params import MAX_ID, Day
from .searchnorm import normalize_query

KINDS = ("name", "domain", "keyword")


class WatchTerm(Base):
    __tablename__ = "watch_terms"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    term: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(12))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class NewTerm(BaseModel):
    term: str = Field(min_length=2, max_length=120)
    kind: str = Field("name", pattern="^(name|domain|keyword)$")


def normalize(term: str, kind: str) -> str:
    t = re.sub(r"\s+", " ", normalize_query(term)).strip()      # the search box's liberal reading first (searchnorm.py)
    if kind == "domain":
        t = re.sub(r"^[a-z]+://", "", t.lower()).split("/")[0]
        t = re.sub(r"^www\.", "", t)
    return t


def matcher(term: str, kind: str):
    t = term.lower()
    if kind == "keyword":
        return lambda text: t in text
    if kind == "domain":
        # subdomains count (mail.example.com); a longer host doesn't (example.com.au is another organisation)
        rx = re.compile(r"(?<![a-z0-9-])(?:[a-z0-9-]+\.)*" + re.escape(t) + r"(?![a-z0-9-]|\.[a-z0-9])")
    else:
        rx = re.compile(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])")
    return lambda text: bool(rx.search(text))


def same_origin(request: Request) -> None:
    """Refuse changes from other web pages: a JSON body (which a cross-site form can't send without a CORS preflight
    this server doesn't allow) and, when the browser says where the request came from, this server's own origin.
    The media type itself must be JSON: "text/plain;x=application/json" needs no preflight."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "send JSON")
    if request.headers.get("sec-fetch-site", "").strip().lower() == "cross-site":
        raise HTTPException(403, "changes are only accepted from the dashboard itself")
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(403, "changes are only accepted from the dashboard itself")


_TABLE_LOCK = threading.Lock()


def ensure_table(s: Session) -> None:
    """Create the table on first use. The page asks for the list and the matches at once, so two requests can get
    here together: one creates it, the other must not fail because it already exists."""
    if inspect(s.get_bind()).has_table("watch_terms"):
        return
    with _TABLE_LOCK:
        try:
            Base.metadata.create_all(s.get_bind(), tables=[WatchTerm.__table__])
        except OperationalError as e:            # created meanwhile (another process, e.g. a second server)
            if "already exists" not in str(e):
                raise


def terms(s: Session) -> list[WatchTerm]:
    ensure_table(s)
    return list(s.scalars(select(WatchTerm).order_by(WatchTerm.term)))


def find(s: Session, t: WatchTerm, start: str | None, end: str | None, limit: int = 200) -> dict:
    match = matcher(t.term, t.kind)
    snap = Q.DATA.get(s)
    claims = []
    rows = Q.window(snap, start, end) if (start or end) else snap.claims
    for r in rows:
        title = (r[5] or "").lower()
        if title and match(title):
            claims.append(r)
    claims.sort(key=lambda r: r[0], reverse=True)
    ns = news_api.NEWS.get(s)
    docs = [d for d in ns.docs if (not start or d["date"] >= start) and (not end or d["date"] <= end) and match(d["_text"])]
    docs.sort(key=lambda d: d["date"], reverse=True)
    return {
        "id": t.id, "term": t.term, "kind": t.kind,
        "claims_total": len(claims), "news_total": len(docs),
        "claims": [{"date": r[0], "victim": r[5], "actor": r[2], "actor_name": snap.actors.get(r[2], {}).get("name", r[2]),
                    "country": r[3], "sector": r[4], "sources": Q.srcs(snap, r[7])} for r in claims[:limit]],
        "news": [{"id": d["id"], "date": d["date"], "title": d["title"], "url": d["url"], "outlet": d["outlet"],
                  "type": d["type"], "story": d["story"], "link_dead": d["url"] in ns.dead_links} for d in docs[:limit]],
    }


def make_router(db) -> APIRouter:
    r = APIRouter(prefix="/api/watchlist", tags=["watchlist"])

    @r.get("")
    def list_terms(s: Session = Depends(db)):
        out = []
        for t in terms(s):
            m = find(s, t, None, None, limit=0)
            out.append({"id": t.id, "term": t.term, "kind": t.kind, "created_at": t.created_at.isoformat(timespec="seconds"),
                        "claims_all": m["claims_total"], "news_all": m["news_total"]})
        return {"terms": out}

    @r.post("", status_code=201)
    def add_term(body: NewTerm, request: Request, s: Session = Depends(db)):
        same_origin(request)
        term = normalize(body.term, body.kind)
        if len(term) < 2:
            raise HTTPException(422, "the term is too short")
        if any(t.term.lower() == term.lower() and t.kind == body.kind for t in terms(s)):
            raise HTTPException(409, f"already watching {term}")
        if len(terms(s)) >= 200:
            raise HTTPException(422, "the watchlist holds at most 200 terms")
        t = WatchTerm(term=term, kind=body.kind, created_at=datetime.now(timezone.utc))
        s.add(t)
        s.commit()
        return {"id": t.id, "term": t.term, "kind": t.kind}

    @r.delete("/{term_id}", status_code=204)
    def remove_term(request: Request, term_id: int = Path(..., ge=0, le=MAX_ID), s: Session = Depends(db)):
        same_origin(request)
        ensure_table(s)
        t = s.get(WatchTerm, term_id)
        if not t:
            raise HTTPException(404, "no such term")
        s.delete(t)
        s.commit()

    @r.get("/matches")
    def matches(start: Day | None = Query(None), end: Day | None = Query(None),
                s: Session = Depends(db)):
        if start and end and start > end:
            raise HTTPException(422, "start is after end")
        return {"start": start, "end": end, "terms": [find(s, t, start, end) for t in terms(s)]}

    return r
