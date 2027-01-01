"""Runs the layers in order and records each stage in pipeline_runs.

  python -m app.pipeline build            # load data/raw -> extract -> STIX -> resolve -> graph
  python -m app.pipeline update           # + refresh open datasets from GitHub and pull live sources
  python -m app.pipeline update --no-opendata --skip ledger-btc
  python -m app.pipeline graph-sync       # push queued graph changes to Neo4j (NEO4J_URI) and reconcile

Layer 1  sources       loaders.py (archives on GitHub), live.py (APIs), news.py (news/blog/social/LinkedIn feeds)
Layer 2  standardize   extract.py (text -> entities), taxonomy.py (cybercrime categories), stix_layer.py (STIX 2.1)
Layer 3  resolve+graph resolve.py (entity resolution), stories.py (story clusters), graph.py (knowledge graph)
Layer 4  serve         api.py + taxii.py -> frontend/
"""
from __future__ import annotations

import argparse
import logging
import os
import time
import traceback
from collections import defaultdict
from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from . import crimedata, extract, graph, live, loaders, news, resolve, stix_layer, stories
from .config import settings
from .models import Base, Document, PipelineRun
from .redact import redact, redact_obj

log = logging.getLogger("pipeline")


def _stage(s: Session, name: str, fn, *a, **k):
    run = PipelineRun(stage=name)
    s.add(run); s.commit()
    t = time.time()
    try:
        out = fn(*a, **k)
        # stats can carry a failed dataset's error text ({"ofac": "failed: ..."}), so they are redacted like run.error
        run.status, run.stats = "ok", redact_obj({"seconds": round(time.time() - t, 1), **(out if isinstance(out, dict) else {"result": out})})
        log.info("%-14s ok  %5.1fs  %s", name, time.time() - t, _brief(out))
        return out
    except Exception as e:
        s.rollback()
        run = s.merge(run)
        run.status, run.error = "failed", redact("".join(traceback.format_exception_only(type(e), e)))[:2000]
        log.error("%-14s FAILED: %s", name, e)
        raise
    finally:
        run.finished_at = datetime.now(timezone.utc)
        s.commit()


def _brief(out) -> str:
    if not isinstance(out, dict):
        return str(out)
    keep = {k: v for k, v in out.items() if not isinstance(v, (dict, list))}
    return ", ".join(f"{k}={v}" for k, v in list(keep.items())[:6])


def mentions_from_tags(s: Session) -> dict[str, set[str]]:
    m = defaultdict(set)
    for d in s.scalars(select(Document).where(Document.kind == "incident-report")):
        for n in ((d.meta or {}).get("entities") or {}).get("ransomware_group") or []:
            m[n].add(d.source_key)
    return m


def derive(s: Session) -> dict:
    """Layers 2-3 from whatever layer 1 holds. Deterministic: same inputs -> same outputs."""
    out = {}

    def actors():
        res = resolve.resolve_actors(s, mentions_from_tags(s))
        resolve.save_actors(s, res)
        actors.res = res
        return {"actors": len(res.actors), "links": len(res.links), "review_items": len(res.review),
                "unresolved_mentions": len(res.unresolved_mentions), "review": res.review[:50],
                "unresolved": res.unresolved_mentions[:200]}
    out["resolve-actors"] = _stage(s, "resolve-actors", actors)
    out["resolve-victims"] = _stage(s, "resolve-victims", resolve.resolve_victims, s)
    out["resolve-wallets"] = _stage(s, "resolve-wallets", resolve.resolve_wallets_indicators, s, actors.res.actor_of_key)
    out["extract"] = _stage(s, "extract", extract.run, s)
    out["stories"] = _stage(s, "stories", stories.rebuild, s)
    out["stix"] = _stage(s, "stix", lambda: stix_layer.save(s, stix_layer.build(s)))
    out["graph"] = _stage(s, "graph", lambda: graph.save(s, graph.build(s)))
    return out


def build(s: Session) -> dict:
    out = {"load": _stage(s, "load", loaders.load_all, s)}
    out.update(derive(s))
    return out


def update(s: Session, opendata: bool = True, skip: set[str] = frozenset()) -> dict:
    out = {}
    if opendata and "opendata" not in skip:
        from . import opendata as od
        f = od.Fetcher()
        res = {}
        for d in od.DATASETS:
            try:
                res[d.id] = len(od.refresh(d, f)["files"])
            except Exception as e:
                res[d.id] = f"failed: {e.__class__.__name__}: {redact(str(e))[:120]}"
        out["opendata"] = _stage(s, "opendata", lambda: res)
    # crime statistics: each dataset is fetched and loaded on its own, so one failing source stops nothing
    if "crimedata" not in skip:
        try:
            out["crimedata"] = _stage(s, "crimedata", crimedata.update, s)
        except Exception as e:
            out["crimedata"] = {"failed": redact(str(e))[:200]}
    out["load"] = _stage(s, "load", loaders.load_all, s)
    for name, fn in (("ransomlook", live.pull_ransomlook_posts), ("ransomwarelive", live.pull_ransomwarelive_posts),
                     ("ransomwhere", live.pull_ransomwhere), ("ransomlook-crypto", live.pull_ransomlook_crypto),
                     ("threatfox", live.pull_threatfox)):
        if name in skip:
            continue
        try:
            out[name] = _stage(s, name, fn, s)
        except Exception as e:
            out[name] = {"failed": redact(str(e))[:200]}
    # web news, blogs, social and LinkedIn posts (news.py); extraction and clustering happen in derive below
    if "news" not in skip:
        try:
            out["news"] = _stage(s, "news", lambda: {k: v for k, v in news.refresh(s, recluster=False).items() if k != "per_feed"})
        except Exception as e:
            out["news"] = {"failed": redact(str(e))[:200]}
    # resolve once so new wallets get actors, then read the ledger for them, then derive everything
    if "ledger-btc" not in skip:
        try:
            out["ledger-btc"] = _stage(s, "ledger-btc", live.refresh_ledger, s)
        except Exception as e:
            out["ledger-btc"] = {"failed": redact(str(e))[:200]}
    out.update(derive(s))
    return out


def graph_sync(s: Session) -> dict:
    if not settings.neo4j_uri:
        return {"skipped": "NEO4J_URI is not set"}
    cg = graph.CypherGraph.neo4j(settings.neo4j_uri, settings.neo4j_user, settings.neo4j_password)
    cg.ensure_schema("neo4j")
    out = {"synced": _stage(s, "graph-sync", graph.sync, s, cg)}
    out["reconcile"] = _stage(s, "graph-reconcile", graph.reconcile, s, cg)
    if out["reconcile"]["requeued_missing"] or out["reconcile"]["queued_orphan_deletes"]:
        out["repair"] = _stage(s, "graph-sync", graph.sync, s, cg)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "derive", "update", "graph-sync"])
    ap.add_argument("--no-opendata", action="store_true", help="don't re-download the GitHub datasets")
    ap.add_argument("--skip", action="append", default=[], help="skip a live step (ransomlook, ransomwhere, news, crimedata, ...)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    for noisy in ("httpx", "neo4j"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    from . import dbsetup
    db = dbsetup.sqlite_file()
    if db is not None and dbsetup.state(db) in ("lfs-pointer", "empty", "not-sqlite"):
        # a Git LFS pointer or a damaged file: set it aside and build/update a fresh database in its place
        log.warning("%s", dbsetup.problem(db).split(" Run start.bat")[0] + " Building a fresh database.")
        os.replace(db, db.with_name(db.name + (".lfs-pointer" if dbsetup.state(db) == "lfs-pointer" else ".broken")))
    engine = create_engine(settings.database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        if a.cmd == "build":
            build(s)
        elif a.cmd == "derive":
            derive(s)
        elif a.cmd == "update":
            update(s, opendata=not a.no_opendata, skip=set(a.skip))
        if a.cmd in ("build", "derive", "update", "graph-sync") and settings.neo4j_uri:
            graph_sync(s)


if __name__ == "__main__":
    main()
