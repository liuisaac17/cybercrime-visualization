"""TAXII 2.1 (read-only) over the STIX layer, so other CTI tools (OpenCTI, MISP, taxii2-client...)
can pull this platform's data.

  GET /taxii2/                                     discovery
  GET /taxii2/cti/                                 API root
  GET /taxii2/cti/collections/                     collections (one per source + reference/resolved/derived)
  GET /taxii2/cti/collections/{id}/                one collection
  GET /taxii2/cti/collections/{id}/objects/        envelope; ?added_after= &limit= &next= &match[type]= &match[id]=
  GET /taxii2/cti/collections/{id}/objects/{oid}/  one object
  GET /taxii2/cti/collections/{id}/objects/{oid}/versions/
  GET /taxii2/cti/collections/{id}/manifest/
"""
from __future__ import annotations

import base64
import json

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from fastapi.responses import Response
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from .models import StixMember, StixObject
from .params import MAX_NAME
from .stix_layer import COLLECTIONS, collection_uuid, unpack

TAXII = "application/taxii+json;version=2.1"
STIX = "application/stix+json;version=2.1"
router = APIRouter(prefix="/taxii2")
BY_UUID = {collection_uuid(c): c for c in COLLECTIONS}
MAX_LIMIT = 5000
MAX_MATCH = 500                       # values in one match[id] or match[type]
CID, OID = Path(..., max_length=80), Path(..., max_length=MAX_NAME)


def _db():
    from .api import engine
    with Session(engine) as s:
        yield s


def _accept(request: Request) -> None:
    acc = request.headers.get("accept", "*/*").lower()
    if not any(x in acc for x in ("application/taxii+json", "application/json", "*/*")):
        raise HTTPException(406, "Accept application/taxii+json;version=2.1")


def taxii(body: dict, status: int = 200, headers: dict | None = None) -> Response:
    return Response(json.dumps(body, separators=(",", ":")), status_code=status, media_type=TAXII, headers=headers or {})


def _collection(cid: str) -> str:
    name = BY_UUID.get(cid) or (cid if cid in COLLECTIONS else None)
    if not name:
        raise HTTPException(404, "collection not found")
    return name


def _coll_doc(name: str) -> dict:
    return {"id": collection_uuid(name), "title": name, "description": COLLECTIONS[name], "can_read": True,
            "can_write": False, "media_types": [STIX]}


@router.get("/")
def discovery(request: Request):
    _accept(request)
    base = str(request.base_url).rstrip("/")
    return taxii({"title": "Cybercrime Visualization Platform", "description": "Open ransomware and cybercrime data as STIX 2.1",
                  "default": f"{base}/taxii2/cti/", "api_roots": [f"{base}/taxii2/cti/"]})


@router.get("/cti/")
def api_root(request: Request):
    _accept(request)
    return taxii({"title": "cti", "description": "Read-only collections", "versions": [TAXII],
                  "max_content_length": 104857600})


@router.get("/cti/collections/")
def collections(request: Request, s: Session = Depends(_db)):
    _accept(request)
    have = {c for (c,) in s.execute(select(StixMember.collection).distinct())}
    return taxii({"collections": [_coll_doc(c) for c in COLLECTIONS if c in have]})


@router.get("/cti/collections/{cid}/")
def collection(request: Request, cid: str = CID):
    _accept(request)
    return taxii(_coll_doc(_collection(cid)))


def _match(qp, key: str) -> list[str]:
    values = [t.strip() for t in qp.get(key, "").split(",") if t.strip()]
    if len(values) > MAX_MATCH:
        raise HTTPException(400, f"{key}: at most {MAX_MATCH} values")
    return values


def _query(s: Session, name: str, request: Request):
    qp = request.query_params
    q = select(StixObject.id, StixObject.added, StixObject.modified, StixObject.type, StixObject.body) \
        .join(StixMember, StixMember.object_id == StixObject.id).where(StixMember.collection == name)
    if qp.get("added_after"):
        q = q.where(StixObject.added > qp["added_after"])
    if qp.get("match[type]"):
        q = q.where(StixObject.type.in_(_match(qp, "match[type]")))
    if qp.get("match[id]"):
        q = q.where(StixObject.id.in_(_match(qp, "match[id]")))
    try:
        limit = min(int(qp.get("limit", 1000)), MAX_LIMIT)
    except ValueError:
        raise HTTPException(400, "limit must be an integer")
    if limit < 1:                     # SQLite reads a negative LIMIT as no limit at all
        raise HTTPException(400, "limit must be 1 or more")
    if qp.get("next"):
        try:
            a, i = base64.urlsafe_b64decode(qp["next"].encode()).decode().split("|", 1)
        except Exception:
            raise HTTPException(400, "invalid next")
        q = q.where(or_(StixObject.added > a, and_(StixObject.added == a, StixObject.id > i)))
    rows = s.execute(q.order_by(StixObject.added, StixObject.id).limit(limit + 1)).all()
    more = len(rows) > limit
    rows = rows[:limit]
    nxt = base64.urlsafe_b64encode(f"{rows[-1][1]}|{rows[-1][0]}".encode()).decode() if more and rows else None
    hdr = {"X-TAXII-Date-Added-First": rows[0][1], "X-TAXII-Date-Added-Last": rows[-1][1]} if rows else {}
    return rows, more, nxt, hdr


@router.get("/cti/collections/{cid}/objects/")
def objects(request: Request, cid: str = CID, s: Session = Depends(_db)):
    _accept(request)
    rows, more, nxt, hdr = _query(s, _collection(cid), request)
    body = {"more": more, "objects": [unpack(r[4]) for r in rows]}
    if nxt:
        body["next"] = nxt
    return taxii(body, headers=hdr)


@router.get("/cti/collections/{cid}/manifest/")
def manifest(request: Request, cid: str = CID, s: Session = Depends(_db)):
    _accept(request)
    rows, more, nxt, hdr = _query(s, _collection(cid), request)
    body = {"more": more, "objects": [{"id": r[0], "date_added": r[1], "version": r[2], "media_type": STIX} for r in rows]}
    if nxt:
        body["next"] = nxt
    return taxii(body, headers=hdr)


def _one(s: Session, name: str, oid: str):
    r = s.execute(select(StixObject).join(StixMember, StixMember.object_id == StixObject.id)
                  .where(StixMember.collection == name, StixObject.id == oid)).scalar_one_or_none()
    if not r:
        raise HTTPException(404, "object not found")
    return r


@router.get("/cti/collections/{cid}/objects/{oid}/")
def get_object(request: Request, cid: str = CID, oid: str = OID, s: Session = Depends(_db)):
    _accept(request)
    r = _one(s, _collection(cid), oid)
    return taxii({"more": False, "objects": [unpack(r.body)]}, headers={"X-TAXII-Date-Added-First": r.added,
                                                                        "X-TAXII-Date-Added-Last": r.added})


@router.get("/cti/collections/{cid}/objects/{oid}/versions/")
def versions(request: Request, cid: str = CID, oid: str = OID, s: Session = Depends(_db)):
    _accept(request)
    r = _one(s, _collection(cid), oid)
    return taxii({"more": False, "versions": [r.modified]})
