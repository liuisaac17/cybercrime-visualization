"""The crime statistics API: official and community datasets beyond leak-site claims (crimedata.py).

  GET /api/crime/summary     one card per dataset (publisher, licence, caveats, rows, dates), the coverage matrix
                             (crime family x source) and the headline numbers
  GET /api/crime/complaints  FBI IC3 complaints and losses per crime type and family; Canadian Anti-Fraud Centre reports
  GET /api/crime/breaches    HHS OCR health breaches, Washington AG notices, Have I Been Pwned, SEC 8-K Item 1.05
  GET /api/crime/bubbles     the biggest breaches per year (source=hhs|wa|hibp), for the bubble chart on the Breaches tab
  GET /api/crime/phishing    JPCERT/CC phishing volume and brands, CAFC phishing reports, IC3 phishing/identity/harassment
  GET /api/crime/attacks     EuRepoC political incidents, VCDB coded incidents, IC3 denial-of-service rows
  GET /api/crime/crypto      DeFiLlama hacks, Ransomwhere payments, OFAC-listed crypto addresses
  GET /api/crime/sanctions   OFAC cyber designations
  GET /api/crime/matches     official breach records that possibly match a leak-site claim
  GET /api/crime/exploited   CISA KEV additions, each with its FIRST EPSS score and percentile when loaded
  GET /api/crime/advisories  CISA #StopRansomware advisories (code, title, release date, STIX link, linked actors)

Every endpoint takes start/end (YYYY-MM-DD), the dashboard's time window. Each one returns BOTH full-history series
(named `by_year`, `monthly`, ... : context charts) and `window` figures (facts and tables for the window), plus
`sources`: the dataset ids to cite, and `loaded`: whether each table has rows (an empty table is not an error: the
pages say "Not loaded yet" and link to Sources & pipeline (the command stays in fetch_hint, for maintainers)). Shapes (all keys always present, lists may be empty):

  summary    {sources, cards: [{id, table, title, publisher, homepage, license, license_url, noncommercial, what_it_is,
              caveats, rows, first, last, retrieved_at, families, tab, loaded, layer}],
              coverage: {families: [{id, label}], sources: [{id, title, tab, unit}], cells: {family: {source: n}}},
              headline: {ic3, hhs, hibp, sec, wa, cafc, crypto, political, sanctions, matches, kev}}
  complaints {sources, loaded, ic3: {years, method, families: [{id, label, series: [{year, complaints, losses_usd,
              types}], breaks: [{year, added, removed}]}], types: [{year, crime_type, family, complaints, losses_usd}]},
              cafc: {first, last, monthly: [{t, by_type: {family: reports}}], window: {reports, victims, loss_cad,
              by_family, by_category, by_region, by_method}}, caveats}
  breaches   {sources, loaded, hhs: {by_year_type, individuals_by_year, mentions_by_year, window: {breaches,
              individuals, by_state, by_location, by_entity_type, by_status}, largest},
              ca: {total, by_year: [{year, notices}], window: {notices, matched_to_leak_site}, rows: [{id, organization,
              submitted, breach_dates, started, ended, leak_site_match}]} (California AG notices: no attack type, no residents),
              wa: {by_year_attack, residents_by_year, window: {notices, residents, median_days_identify,
              median_days_notify, by_attack}, largest},
              hibp: {by_year, window: {breaches, accounts, excluded}, data_classes, largest},
              sec: {window: {filings}, rows}, caveats}
  phishing   {sources, loaded, jpcert: {monthly: [{month, urls, hosts}], window: {urls, hosts, months},
              top_brands, top_brands_all}, cafc: {monthly, window}, ic3: {families}}
  attacks    {sources, loaded, eurepoc: {by_year_type, types, by_country_all, window: {incidents, attributed, by_country,
              initiator_categories, receiver_categories}, ddos}, vcdb: {by_year_family, window, dos, sub_source},
              ic3_dos}
  crypto     {sources, loaded, opt_in: {id: how to load it, only for opt-in sources that are empty}, defillama: {by_year, window, by_classification, by_technique, largest},
              ransomwhere: {by_year, window, by_family, by_actor}, ofac: {crypto_addresses, designations}}
  sanctions  {sources, loaded, total, by_program, rows}
  matches    {sources, loaded, total, by_dataset, rows}
  exploited  {sources, loaded, epss: {model_version, score_date, attribution, url} | null, by_year, by_month, window, top_vendors,
              recent: [{cve, ..., epss, epss_percentile}]}
  advisories {sources, loaded, total, window: {advisories, linked_to_actor}, by_year, rows: [{code, title, released, updated, url,
              stix_url, actor_ids, actors: [{id, name}], in_window}]}

Results are memoised per data version (the leak-site snapshot version plus every crime source's loaded_sha256 and row
counts), so a window change back and forth costs nothing. Never returned: phishing URLs (JPCERT rows are counts, no URL
column exists), and external links other than http(s).
"""
from __future__ import annotations

import json
import re
import statistics
import threading
from collections import Counter, OrderedDict, defaultdict
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from . import crimedata
from . import news_api
from . import queries as Q
from .models import (Actor, Advisory, CaBreach, CodedIncident, ComplaintStat, CredentialBreach, CryptoHack, Epss, FraudReportStat,
                     HealthBreach, OrgMatch, PhishingMonthly, PoliticalIncident, Sanction, SecDisclosure, Source, StateBreach,
                     Vulnerability, Wallet, WalletTx)

DATE = r"^\d{4}-\d{2}-\d{2}$"
RAW = Path(__file__).resolve().parents[2] / "data" / "raw"
FETCH_HINT = "not loaded yet: run python -m app.crimedata fetch"      # for maintainers; the pages say NOT_LOADED / NOT_INCLUDED and link to Sources & pipeline
NOT_LOADED = "Not loaded yet"
NOT_INCLUDED = "Not included in this build"
# Opt-in sources are not in the published database (their terms forbid republishing): each user fetches them.
OPT_IN = set(getattr(crimedata, "OPT_IN", {"defillama-hacks"}))
OPT_IN_HINT = {"defillama-hacks": ("DeFiLlama's terms allow personal, non-commercial use and forbid republishing, so it isn't included. "
                                    "To see it on your own computer run: python -m app.crimedata fetch --only defillama-hacks, "
                                    "then python -m app.crimedata load --only defillama-hacks")}


def opt_in_hint(ds_id: str) -> str:
    return OPT_IN_HINT.get(ds_id) or (f"{ds_id} is opt-in and isn't included. To see it on your own computer run: python -m app.crimedata fetch --only {ds_id}, "
                                      f"then python -m app.crimedata load --only {ds_id}")


EXTRA_FAMILIES = {"state-activity": "State-linked & political operations", "crypto-theft": "Crypto hacks & theft"}
# News categories (taxonomy.py ids) that are a crime family under another id
NEWS_TO_FAMILY = {"ddos": "dos", "state-linked": "state-activity", "crypto": "crypto-theft"}
# JPCERT's brand rows include the spoofed organisation's name: only names, never URLs, are stored or returned
HHS_TYPES = ["Hacking/IT Incident", "Unauthorized Access/Disclosure", "Theft", "Loss", "Improper Disposal", "Other"]

# dataset id -> (model, date column or None, families it can speak to, tab that shows it, unit of a row, noncommercial)
REGISTRY: dict[str, dict] = {
    "hhs-ocr-breaches": dict(model=HealthBreach, date="submitted", tab="breaches", unit="breaches"),
    "hibp-breaches": dict(model=CredentialBreach, date="breach_date", tab="breaches", unit="breaches"),
    "wa-ag-breaches": dict(model=StateBreach, date="submitted", tab="breaches", unit="notices"),
    "sec-8k-105": dict(model=SecDisclosure, date="filed", tab="breaches", unit="filings"),
    "ca-ag-breaches": dict(model=CaBreach, date="submitted", tab="breaches", unit="notices"),
    "first-epss": dict(model=Epss, date="score_date", tab="exploited", unit="scores"),
    "cisa-stopransomware": dict(model=Advisory, date="released", tab="exploited", unit="advisories"),
    "fbi-ic3": dict(model=ComplaintStat, date="year", tab="complaints", unit="yearly figures"),
    "cafc-fraud": dict(model=FraudReportStat, date="month", tab="complaints", unit="monthly figures"),
    "jpcert-phishurl": dict(model=PhishingMonthly, date="month", tab="phishing", unit="brand-months"),
    "vcdb": dict(model=CodedIncident, date="year", tab="attacks", unit="incidents"),
    "eurepoc": dict(model=PoliticalIncident, date="start_date", tab="attacks", unit="incidents", noncommercial=True),
    "ofac-sdn-cyber": dict(model=Sanction, date=None, tab="sanctions", unit="designations"),
    "defillama-hacks": dict(model=CryptoHack, date="date", tab="crypto", unit="hacks"),
}
# the other sources the dashboard already had, cited the same way
EXISTING = {
    "leak-sites": dict(title="Ransomware leak-site claims", tab=None, unit="claims", homepage=None,
                       publisher="Leak-site crawlers (RansomLook, ThreatCluster, RansomWatch)", layer="leak-site"),
    "news": dict(title="News stories (clusters)", tab=None, unit="stories", homepage=None,
                 publisher="News outlets, research blogs, social posts", layer="text"),
    "cisa-kev": dict(title="CISA Known Exploited Vulnerabilities", tab="exploited", unit="vulnerabilities", layer="knowledge"),
    "ransomwhere": dict(title="Ransomwhere payments", tab="crypto", unit="payments", layer="ledger"),
}
EXPECTED_ORDER = ["fbi-ic3", "cafc-fraud", "hhs-ocr-breaches", "wa-ag-breaches", "ca-ag-breaches", "sec-8k-105", "hibp-breaches",
                  "jpcert-phishurl", "vcdb", "eurepoc", "defillama-hacks", "ofac-sdn-cyber", "first-epss", "cisa-stopransomware"]
EPSS_ATTRIBUTION = "EPSS by FIRST, https://www.first.org/epss"


# ------------------------------------------------------------------ small helpers
def _http(u: str | None) -> str | None:
    """Only http(s) links leave this module."""
    return u if u and re.match(r"^https?://", u.strip(), re.I) else None


def _trim(t: str | None, n: int) -> str | None:
    if not t:
        return None
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[: n - 1].rsplit(" ", 1)[0] + "…"


def _tables(s: Session) -> set[str]:
    t = s.info.get("crime_tables")                 # one PRAGMA per request, not one per question
    if t is None:
        t = s.info["crime_tables"] = set(inspect(s.get_bind()).get_table_names())
    return t


def _has(s: Session, model) -> bool:
    return model.__tablename__ in _tables(s)


def _count(s: Session, model) -> int:
    return (s.scalar(select(func.count()).select_from(model)) or 0) if _has(s, model) else 0


def _window_sql(col, start: str | None, end: str | None, kind: str = "date"):
    """SQL conditions limiting `col` to the window. kind: date (YYYY-MM-DD), month (YYYY-MM), year (int)."""
    cond = []
    if kind == "year":
        if start:
            cond.append(col >= int(start[:4]))
        if end:
            cond.append(col <= int(end[:4]))
    elif kind == "month":
        if start:
            cond.append(col >= start[:7])
        if end:
            cond.append(col <= end[:7])
    else:
        if start:
            cond.append(col >= start)
        if end:
            cond.append(col <= end)
    return cond


def _inwin(d: str | None, start: str | None, end: str | None) -> bool:
    """A date string (YYYY-MM-DD or YYYY-MM) against the window, comparing as many characters as it has."""
    if not d:
        return False
    return (not start or d >= start[: len(d)]) and (not end or d <= end[: len(d)])


def _year(d: str | None) -> int | None:
    return int(d[:4]) if d and d[:4].isdigit() else None


def _raw_meta(ds_id: str) -> dict:
    try:
        return json.loads((RAW / ds_id / "SOURCE.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _bucket(counter: Counter, top: int) -> dict:
    """The `top` biggest keys, the rest as 'Other'."""
    keep = [k for k, _ in counter.most_common(top)]
    out: dict = {k: counter[k] for k in keep}
    rest = sum(v for k, v in counter.items() if k not in keep)
    if rest:
        out["Other"] = out.get("Other", 0) + rest
    return out


def _by_year(rows, key=lambda r: r[0], series=lambda r: r[1], top: int = 8):
    """[(year, key)] -> ([{year, by_type}], [type names]); types beyond `top` become 'Other'."""
    total = Counter()
    per = defaultdict(Counter)
    for r in rows:
        y, k = key(r), series(r)
        if y is None or k is None:
            continue
        per[y][k] += 1
        total[k] += 1
    keep = [k for k, _ in total.most_common(top)]
    out = []
    for y in sorted(per):
        c = Counter()
        for k, v in per[y].items():
            c[k if k in keep else "Other"] += v
        out.append({"year": y, "by_type": dict(c)})
    types = keep + (["Other"] if any(k not in keep for k in total) else [])
    return out, types


def _actor_names(s: Session) -> dict[str, str]:
    return dict(s.execute(select(Actor.id, Actor.name)).all())


# ------------------------------------------------------------------ IC3 families without double counting
def _fallback_family_series(rows) -> dict:
    """IC3 prints crime types that overlap: 2021 has Phishing, Spoofing and their union Phishing/Spoofing. Summing a
    family's types would count a victim twice. Where one type's name is made of other types' names ("A/B" with an
    "A" and a "B" in the same year) it is the union, so only the union is kept for that year.
    Returns the shape of crimedata.complaint_family_series: {"years", "families": {family: {year: {...}}}}."""
    by_year: dict[int, list] = defaultdict(list)
    for y, t, fam, c, loss in rows:
        by_year[y].append((t, fam, c, loss))
    fams: dict[str, dict] = defaultdict(dict)
    for y, items in by_year.items():
        names = {t.lower(): t for t, *_ in items}
        drop = set()
        for t, *_ in items:
            parts = [p.strip().lower() for p in t.split("/")]
            if len(parts) > 1 and all(p in names for p in parts):
                drop.update(parts)
        for t, fam, c, loss in items:
            if not fam or t.lower() in drop:
                continue
            e = fams[fam].setdefault(y, {"complaints": None, "losses_usd": None, "types": []})
            if c is not None:
                e["complaints"] = (e["complaints"] or 0) + c
            if loss is not None:
                e["losses_usd"] = (e["losses_usd"] or 0) + loss
            e["types"].append(t)
    return {"years": sorted(by_year), "families": {f: dict(v) for f, v in fams.items()}}


def _family_series(s: Session) -> tuple[dict, str]:
    rows = s.execute(select(ComplaintStat.year, ComplaintStat.crime_type, ComplaintStat.family, ComplaintStat.complaints,
                            ComplaintStat.losses_usd)).all() if _has(s, ComplaintStat) else []
    fn = getattr(crimedata, "complaint_family_series", None)
    if fn and rows:
        try:
            res = fn(s)
            if isinstance(res, dict) and "families" in res:
                return res, "complaint_family_series"
        except Exception:                              # fall back rather than fail the page
            pass
    return _fallback_family_series(rows), "overlap-free fallback"


def _ic3_block(s: Session) -> dict:
    if not _has(s, ComplaintStat) or not _count(s, ComplaintStat):
        return {"years": [], "method": None, "families": [], "types": []}
    fs, method = _family_series(s)
    fams = []
    for fid, label in crimedata.FAMILIES.items():
        per = fs["families"].get(fid)
        if not per:
            continue
        years = sorted(int(y) for y in per)
        series = [{"year": y, "complaints": (per.get(y) or per.get(str(y)))["complaints"],
                   "losses_usd": (per.get(y) or per.get(str(y)))["losses_usd"],
                   "types": list((per.get(y) or per.get(str(y)))["types"])} for y in years]
        breaks = []
        for a, b in zip(series, series[1:]):
            added, removed = sorted(set(b["types"]) - set(a["types"])), sorted(set(a["types"]) - set(b["types"]))
            if added or removed:
                breaks.append({"year": b["year"], "added": added, "removed": removed})
        fams.append({"id": fid, "label": label, "series": series, "breaks": breaks})
    types = [{"year": y, "crime_type": t, "family": f, "complaints": c, "losses_usd": loss}
             for y, t, f, c, loss in s.execute(select(ComplaintStat.year, ComplaintStat.crime_type, ComplaintStat.family,
                                                      ComplaintStat.complaints, ComplaintStat.losses_usd)
                                               .order_by(ComplaintStat.year, ComplaintStat.crime_type))]
    return {"years": sorted({t["year"] for t in types}), "method": method, "families": fams, "types": types}


# ------------------------------------------------------------------ data version and memo
_MEMO: "OrderedDict[tuple, object]" = OrderedDict()
_LOCK = threading.Lock()
MODELS = [m["model"] for m in REGISTRY.values()] + [OrgMatch]


def version(s: Session) -> tuple:
    tabs = _tables(s)
    parts = [str(s.get_bind().url), Q.Data.version(s)]
    if "sources" in tabs:
        parts.append(tuple(s.execute(select(Source.name, Source.loaded_sha256).where(Source.layer == "statistics")
                                     .order_by(Source.name)).all()))
    parts.append(tuple(_count(s, m) for m in MODELS))
    parts.append(tuple(_count(s, m) for m in (Vulnerability, Wallet, WalletTx)))
    return tuple(parts)


def memo(s: Session, key: tuple, fn):
    k = (version(s), key)
    with _LOCK:
        if k in _MEMO:
            _MEMO.move_to_end(k)
            return _MEMO[k]
    val = fn()
    with _LOCK:
        _MEMO[k] = val
        while len(_MEMO) > 200:
            _MEMO.popitem(last=False)
    return val


# ================================================================== summary
def _table_stats(s: Session, ds: dict) -> tuple[int, str | None, str | None]:
    model, col = ds["model"], ds["date"]
    if not _has(s, model):
        return 0, None, None
    n = _count(s, model)
    if not n or not col:
        return n, None, None
    lo, hi = s.execute(select(func.min(getattr(model, col)), func.max(getattr(model, col)))).one()
    return n, (str(lo) if lo is not None else None), (str(hi) if hi is not None else None)


def _registry(s: Session) -> dict[str, dict]:
    """REGISTRY with the dataset ids and models crimedata.DATASETS knows now (ids may differ from the guesses above)."""
    reg = {k: dict(v) for k, v in REGISTRY.items()}
    by_table = {v["model"].__tablename__: k for k, v in reg.items()}
    for ds_id, tup in getattr(crimedata, "DATASETS", {}).items():
        model = tup[2]
        old = by_table.get(model.__tablename__)
        if old and old != ds_id:
            reg[ds_id] = reg.pop(old)
        elif not old:
            reg[ds_id] = dict(model=model, date=None, tab="sources", unit="rows")
    return reg


def _family_counts(s: Session, ds_id: str, ds: dict) -> dict[str, int]:
    """Rows per crime family for one dataset (for the coverage matrix)."""
    model = ds["model"]
    if not _has(s, model) or not _count(s, model):
        return {}
    out: Counter = Counter()
    if ds_id == "fbi-ic3":
        for fam, n in s.execute(select(ComplaintStat.family, func.count()).group_by(ComplaintStat.family)):
            if fam:
                out[fam] += n
    elif ds_id == "cafc-fraud":
        for fam, n in s.execute(select(FraudReportStat.family, func.count()).group_by(FraudReportStat.family)):
            if fam:
                out[fam] += n
    elif ds_id == "hhs-ocr-breaches":
        out["data-breach"] = _count(s, HealthBreach)
        for (m,) in s.execute(select(HealthBreach.mentions).where(HealthBreach.mentions.is_not(None))):
            for f in set(m or []):
                if f != "data-breach":
                    out[f] += 1
    elif ds_id == "hibp-breaches":
        out["data-breach"] = _count(s, CredentialBreach)
    elif ds_id == "jpcert-phishurl":
        out["phishing"] = _count(s, PhishingMonthly)
    elif ds_id == "vcdb":
        for (fams,) in s.execute(select(CodedIncident.families)):
            for f in set(fams or []):
                out[f] += 1
    elif ds_id == "wa-ag-breaches":
        out["data-breach"] = _count(s, StateBreach)
        for (a,) in s.execute(select(StateBreach.attack_type)):
            f = {"Ransomware": "ransomware", "Malware": "malware", "Phishing": "phishing"}.get(a)
            if f:
                out[f] += 1
    elif ds_id == "ca-ag-breaches":
        out["data-breach"] = _count(s, CaBreach)
    elif ds_id == "first-epss":
        out["exploitation"] = _count(s, Epss)
    elif ds_id == "cisa-stopransomware":
        out["ransomware"] = _count(s, Advisory)
    elif ds_id == "sec-8k-105":
        out["data-breach"] = _count(s, SecDisclosure)     # a leak-site match is a lead, not proof of ransomware: not counted
    elif ds_id == "ofac-sdn-cyber":
        out["state-activity"] = _count(s, Sanction)
    elif ds_id == "eurepoc":
        out["state-activity"] = _count(s, PoliticalIncident)
        for (fams,) in s.execute(select(PoliticalIncident.families)):  # set by crimedata (incident types + MITRE impact)
            for f in set(fams or []):
                out[f] += 1
    elif ds_id == "defillama-hacks":
        out["crypto-theft"] = _count(s, CryptoHack)
    return {k: v for k, v in out.items() if v}


def _existing_counts(s: Session) -> dict[str, dict[str, int]]:
    snap = Q.DATA.get(s)
    out: dict[str, dict] = {"leak-sites": {"ransomware": len(snap.claims)}}
    news = Counter()
    n_stories = 0
    try:
        ns = news_api.NEWS.get(s)
        n_stories = len(ns.stories)
        for st in ns.stories:
            # news categories (taxonomy.py) that name the same kind of crime as a family under another id
            fams = {NEWS_TO_FAMILY.get(c, c) for c in st["categories"]}
            for c in fams:
                if c in crimedata.FAMILIES or c in EXTRA_FAMILIES:
                    news[c] += 1
    except Exception:
        pass
    out["news"] = dict(news)
    kev = {}
    if _has(s, Vulnerability):
        kev["exploitation"] = _count(s, Vulnerability)
        kr = s.scalar(select(func.count()).select_from(Vulnerability).where(Vulnerability.kev_ransomware == "Known")) or 0
        if kr:
            kev["ransomware"] = kr
    out["cisa-kev"] = kev
    out["ransomwhere"] = {"ransomware": _count(s, WalletTx)} if _count(s, WalletTx) else {}
    out["_stories"] = {"n": n_stories}
    return out


def _maintainer_commands(cards: list[dict]) -> list[dict]:
    """The command lines a maintainer needs to load what is missing (shown only inside the Sources page's \"For maintainers\" box)."""
    out = [{"what": "Fetch and load the crime datasets that are not loaded", "command": "python -m app.crimedata fetch, then python -m app.crimedata load"}]
    for c in cards:
        if c.get("opt_in") and not c.get("loaded"):
            out.append({"what": f"{c['title']} (opt-in)", "command": f"python -m app.crimedata fetch --only {c['id']}, then python -m app.crimedata load --only {c['id']}"})
    return out


def _summary(s: Session, start: str | None, end: str | None) -> dict:
    reg = _registry(s)
    src_rows = {x.name: x for x in s.scalars(select(Source))} if "sources" in _tables(s) else {}
    ids = [i for i in EXPECTED_ORDER if i in reg] + [i for i in reg if i not in EXPECTED_ORDER]
    cards, cells = [], defaultdict(dict)
    for ds_id in ids:
        ds = reg[ds_id]
        meta = _raw_meta(ds_id)
        n, lo, hi = _table_stats(s, ds)
        fam = _family_counts(s, ds_id, ds)
        src = src_rows.get(ds_id)
        for f, c in fam.items():
            cells[f][ds_id] = c
        if ds_id == "fbi-ic3" and lo:
            lo, hi = f"{lo}-01-01", f"{hi}-12-31"
        cards.append({
            "id": ds_id, "table": ds["model"].__tablename__, "layer": "statistics",
            "title": meta.get("title") or (src.title if src else None) or ds_id,
            "publisher": meta.get("publisher"), "homepage": _http(meta.get("homepage") or (src.base_url if src else None)),
            "license": meta.get("license") or (src.license if src else None), "license_url": _http(meta.get("license_url")),
            "noncommercial": bool(ds.get("noncommercial")) or "NC" in str(meta.get("license") or ""),
            "what_it_is": meta.get("what_it_is"), "caveats": list(meta.get("caveats") or []),
            "rows": n, "first": lo, "last": hi, "retrieved_at": meta.get("retrieved_at"),
            "families": sorted(fam), "tab": ds["tab"], "unit": ds["unit"], "loaded": n > 0,
            "opt_in": ds_id in OPT_IN, "opt_in_hint": opt_in_hint(ds_id) if ds_id in OPT_IN and n == 0 else None,
            "status_text": None if n > 0 else NOT_INCLUDED if ds_id in OPT_IN else NOT_LOADED})
    ex = _existing_counts(s)
    snap = Q.DATA.get(s)
    ex_rows = {"leak-sites": (len(snap.claims), snap.first, snap.last), "news": (ex["_stories"]["n"], None, None)}
    ex_rows["cisa-kev"] = (_count(s, Vulnerability), None, None)
    ex_rows["ransomwhere"] = (_count(s, WalletTx), None, None)
    for ds_id, e in EXISTING.items():
        meta = _raw_meta(ds_id)
        n, lo, hi = ex_rows[ds_id]
        if ds_id == "cisa-kev" and n:
            lo, hi = s.execute(select(func.min(Vulnerability.kev_added), func.max(Vulnerability.kev_added))).one()
        for f, c in ex.get(ds_id, {}).items():
            cells[f][ds_id] = c
        src = src_rows.get(ds_id)
        cards.append({"id": ds_id, "table": None, "layer": e["layer"], "title": meta.get("title") or e["title"],
                      "publisher": meta.get("publisher") or e.get("publisher"),
                      "homepage": _http(meta.get("homepage") or (src.base_url if src else None)),
                      "license": meta.get("license") or (src.license if src else None), "license_url": _http(meta.get("license_url")),
                      "noncommercial": False, "what_it_is": meta.get("what_it_is"), "caveats": list(meta.get("caveats") or []),
                      "rows": n, "first": lo, "last": hi, "retrieved_at": meta.get("retrieved_at"),
                      "families": sorted(ex.get(ds_id, {})), "tab": e["tab"], "unit": e["unit"], "loaded": n > 0,
                      "opt_in": False, "opt_in_hint": None, "status_text": None if n > 0 else NOT_LOADED})
    fams = [{"id": k, "label": v} for k, v in crimedata.FAMILIES.items()] + [{"id": k, "label": v} for k, v in EXTRA_FAMILIES.items()]
    cov_sources = [{"id": c["id"], "title": c["title"], "tab": c["tab"], "unit": c["unit"], "loaded": c["loaded"]} for c in cards]
    return {"sources": [c["id"] for c in cards if c["loaded"]], "cards": cards,
            "coverage": {"families": fams, "sources": cov_sources, "cells": {f: dict(v) for f, v in cells.items()}},
            "headline": _headline(s, start, end), "fetch_hint": FETCH_HINT,
            "not_loaded": NOT_LOADED, "not_included": NOT_INCLUDED, "maintainer_commands": _maintainer_commands(cards)}


def _ic3_pick(ic3: dict, names: list[str]) -> dict | None:
    """Series of the first crime type in `names` that exists: {crime_type, series: [{year, complaints, losses_usd}]}."""
    for name in names:
        rows = [t for t in ic3["types"] if t["crime_type"] == name]
        if rows:
            return {"crime_type": name, "series": [{"year": t["year"], "complaints": t["complaints"], "losses_usd": t["losses_usd"]}
                                                  for t in sorted(rows, key=lambda t: t["year"])]}
    return None


def _headline(s: Session, start: str | None, end: str | None) -> dict:
    h: dict = {}
    ic3 = _ic3_block(s)
    if ic3["types"]:
        h["ic3"] = {"latest_year": max(ic3["years"]),
                    "identity_theft": _ic3_pick(ic3, ["Identity Theft"]),
                    "harassment": _ic3_pick(ic3, ["Harassment/Stalking"]),
                    "phishing": _ic3_pick(ic3, ["Phishing/Spoofing", "Phishing"])}
    else:
        h["ic3"] = None
    if _count(s, HealthBreach):
        q = select(func.count(), func.coalesce(func.sum(HealthBreach.individuals), 0)).where(*_window_sql(HealthBreach.submitted, start, end))
        n, people = s.execute(q).one()
        h["hhs"] = {"breaches": n, "individuals": int(people)}
    else:
        h["hhs"] = None
    if _count(s, CredentialBreach):
        q = select(func.count(), func.coalesce(func.sum(CredentialBreach.pwn_count), 0)).where(
            CredentialBreach.is_fabricated.is_(False), CredentialBreach.is_spam_list.is_(False),
            *_window_sql(CredentialBreach.breach_date, start, end))
        n, acc = s.execute(q).one()
        h["hibp"] = {"breaches": n, "accounts": int(acc)}
    else:
        h["hibp"] = None
    h["sec"] = ({"filings": s.scalar(select(func.count()).select_from(SecDisclosure).where(*_window_sql(SecDisclosure.filed, start, end)))}
                if _count(s, SecDisclosure) else None)
    if _count(s, StateBreach):
        n, res = s.execute(select(func.count(), func.coalesce(func.sum(StateBreach.residents), 0))
                           .where(*_window_sql(StateBreach.submitted, start, end))).one()
        h["wa"] = {"notices": n, "residents": int(res)}
    else:
        h["wa"] = None
    h["ca"] = ({"notices": s.scalar(select(func.count()).select_from(CaBreach).where(*_window_sql(CaBreach.submitted, start, end)))}
               if _count(s, CaBreach) else None)
    h["advisories"] = ({"advisories": s.scalar(select(func.count()).select_from(Advisory).where(*_window_sql(Advisory.released, start, end))),
                        "total": _count(s, Advisory)} if _count(s, Advisory) else None)
    if _count(s, FraudReportStat):
        n, v, loss = s.execute(select(func.coalesce(func.sum(FraudReportStat.reports), 0), func.coalesce(func.sum(FraudReportStat.victims), 0),
                                      func.coalesce(func.sum(FraudReportStat.loss_cad), 0))
                               .where(*_window_sql(FraudReportStat.month, start, end, "month"))).one()
        h["cafc"] = {"reports": int(n), "victims": int(v), "loss_cad": float(loss)}
    else:
        h["cafc"] = None
    if _count(s, CryptoHack):
        n, usd = s.execute(select(func.count(), func.coalesce(func.sum(CryptoHack.amount_usd), 0)).where(*_window_sql(CryptoHack.date, start, end))).one()
        h["crypto"] = {"hacks": n, "usd": float(usd)}
    else:
        h["crypto"] = None
    h["political"] = ({"incidents": s.scalar(select(func.count()).select_from(PoliticalIncident).where(*_window_sql(PoliticalIncident.start_date, start, end)))}
                      if _count(s, PoliticalIncident) else None)
    h["sanctions"] = {"designations": _count(s, Sanction)} if _count(s, Sanction) else None
    h["matches"] = ({"matches": s.scalar(select(func.count()).select_from(OrgMatch).where(*_window_sql(OrgMatch.claim_date, start, end)))}
                    if _count(s, OrgMatch) else None)
    if _count(s, Vulnerability):
        h["kev"] = {"added": s.scalar(select(func.count()).select_from(Vulnerability).where(*_window_sql(Vulnerability.kev_added, start, end))),
                    "ransomware_known": s.scalar(select(func.count()).select_from(Vulnerability).where(
                        Vulnerability.kev_ransomware == "Known", *_window_sql(Vulnerability.kev_added, start, end)))}
    else:
        h["kev"] = None
    return h


# ================================================================== complaints
CAFC_NOTE = ("CAFC counts are reports (victims and attempts), not crimes; the Canadian Anti-Fraud Centre estimates most "
             "frauds go unreported. Amounts are in Canadian dollars.")


def _cafc_groups(s: Session, col, start, end, limit=None):
    q = (select(col, func.sum(FraudReportStat.reports), func.sum(FraudReportStat.victims), func.sum(FraudReportStat.loss_cad))
         .where(*_window_sql(FraudReportStat.month, start, end, "month")).group_by(col))
    rows = [{"name": k, "reports": int(r or 0), "victims": int(v or 0), "loss_cad": float(loss or 0)} for k, r, v, loss in s.execute(q)]
    rows.sort(key=lambda r: -r["reports"])
    return rows[:limit] if limit else rows


def _cafc(s: Session, start, end) -> dict:
    if not _count(s, FraudReportStat):
        return {"first": None, "last": None, "monthly": [], "window": None}
    first, last = s.execute(select(func.min(FraudReportStat.month), func.max(FraudReportStat.month))).one()
    monthly = defaultdict(dict)
    for m, fam, r in s.execute(select(FraudReportStat.month, FraudReportStat.family, func.sum(FraudReportStat.reports))
                               .group_by(FraudReportStat.month, FraudReportStat.family)):
        monthly[m][fam or "other"] = int(r or 0)
    fam_rows = _cafc_groups(s, FraudReportStat.family, start, end)
    for r in fam_rows:
        r["family"] = r["name"] or "other"
        r["label"] = crimedata.FAMILIES.get(r["name"], "Other / unclassified")
    totals = s.execute(select(func.coalesce(func.sum(FraudReportStat.reports), 0), func.coalesce(func.sum(FraudReportStat.victims), 0),
                              func.coalesce(func.sum(FraudReportStat.loss_cad), 0))
                       .where(*_window_sql(FraudReportStat.month, start, end, "month"))).one()
    return {"first": first, "last": last, "monthly": [{"t": m, "by_type": v} for m, v in sorted(monthly.items())],
            "window": {"reports": int(totals[0]), "victims": int(totals[1]), "loss_cad": float(totals[2]), "by_family": fam_rows,
                       "by_category": _cafc_groups(s, FraudReportStat.category, start, end, 20),
                       "by_region": _cafc_groups(s, FraudReportStat.region, start, end),
                       "by_method": _cafc_groups(s, FraudReportStat.method, start, end, 15)}}


def _complaints(s: Session, start, end) -> dict:
    ic3 = _ic3_block(s)
    cafc = _cafc(s, start, end)
    return {"sources": ["fbi-ic3", "cafc-fraud"], "loaded": {"fbi-ic3": bool(ic3["types"]), "cafc-fraud": bool(cafc["monthly"])},
            "ic3": ic3, "cafc": cafc, "fetch_hint": FETCH_HINT,
            "caveats": ["IC3 figures are complaints victims chose to file, not crimes: under-reporting is large.",
                        "Annual figures cannot be cut to your window: the family charts always show whole years.",
                        "Crime-type names and definitions changed between report years; a mark on a chart shows each change.",
                        CAFC_NOTE]}


# ================================================================== breaches
def _hhs_type(t: str | None) -> str:
    if not t:
        return "Unknown"
    return t if t in HHS_TYPES else "Multiple types"


def _hhs(s: Session, start, end) -> dict:
    if not _count(s, HealthBreach):
        return {"by_year_type": [], "individuals_by_year": [], "mentions_by_year": [], "window": None, "largest": []}
    allr = s.execute(select(HealthBreach.submitted, HealthBreach.breach_type, HealthBreach.individuals, HealthBreach.mentions,
                            HealthBreach.state, HealthBreach.location, HealthBreach.entity_type, HealthBreach.status)).all()
    by_year_type, types = _by_year([(_year(r[0]), _hhs_type(r[1])) for r in allr], top=8)
    ind = defaultdict(lambda: [0, 0])
    ments = defaultdict(Counter)
    with_desc = Counter()
    for sub, bt, n, m, st, loc, et, status in allr:
        y = _year(sub)
        if y is None:
            continue
        ind[y][0] += 1
        ind[y][1] += n or 0
        if status == "archive":
            with_desc[y] += 1
            for f in set(m or []):
                ments[y][f] += 1
    inwin = [r for r in allr if _inwin(r[0], start, end)]
    state, loc, ent, stat = Counter(), Counter(), Counter(), Counter()
    state_people = Counter()
    for sub, bt, n, m, st, lo, et, status in inwin:
        state[st or "?"] += 1
        state_people[st or "?"] += n or 0
        for part in [p.strip() for p in (lo or "").split(",") if p.strip()] or ["Unknown"]:
            loc[part] += 1
        ent[et or "Unknown"] += 1
        stat[status] += 1
    big = s.execute(select(HealthBreach).where(*_window_sql(HealthBreach.submitted, start, end), HealthBreach.individuals.is_not(None))
                    .order_by(HealthBreach.individuals.desc(), HealthBreach.id).limit(25)).scalars().all()
    return {"types": types, "by_year_type": by_year_type,
            "individuals_by_year": [{"year": y, "breaches": v[0], "individuals": v[1]} for y, v in sorted(ind.items())],
            "mentions_by_year": [{"year": y, "archived": with_desc[y], "by_type": dict(ments[y])} for y in sorted(with_desc)],
            "window": {"breaches": len(inwin), "individuals": int(sum(r[2] or 0 for r in inwin)),
                       "by_state": [{"state": k, "breaches": v, "individuals": int(state_people[k])} for k, v in state.most_common(60)],
                       "by_location": [{"location": k, "breaches": v} for k, v in loc.most_common(12)],
                       "by_entity_type": [{"entity_type": k, "breaches": v} for k, v in ent.most_common()],
                       "by_status": dict(stat)},
            "largest": [{"id": b.id, "entity": b.entity, "state": b.state, "entity_type": b.entity_type, "individuals": b.individuals,
                         "submitted": b.submitted, "breach_type": b.breach_type, "location": b.location, "status": b.status,
                         "mentions": b.mentions or [], "description": _trim(b.description, 600)} for b in big]}


def _wa(s: Session, start, end) -> dict:
    if not _count(s, StateBreach):
        return {"by_year_attack": [], "residents_by_year": [], "window": None, "largest": []}
    allr = s.execute(select(StateBreach.submitted, StateBreach.attack_type, StateBreach.residents, StateBreach.days_to_identify,
                            StateBreach.days_to_notify)).all()
    by_year_attack, types = _by_year([(_year(r[0]), r[1] or "Unclear/unknown") for r in allr], top=8)
    res = defaultdict(lambda: [0, 0])
    for sub, _a, n, *_ in allr:
        y = _year(sub)
        if y:
            res[y][0] += 1
            res[y][1] += n or 0
    inwin = [r for r in allr if _inwin(r[0], start, end)]
    med = lambda vals: (statistics.median(vals) if vals else None)
    attack = Counter(r[1] or "Unclear/unknown" for r in inwin)
    big = s.execute(select(StateBreach).where(*_window_sql(StateBreach.submitted, start, end), StateBreach.residents.is_not(None))
                    .order_by(StateBreach.residents.desc(), StateBreach.id).limit(20)).scalars().all()
    return {"types": types, "by_year_attack": by_year_attack,
            "residents_by_year": [{"year": y, "notices": v[0], "residents": v[1]} for y, v in sorted(res.items())],
            "window": {"notices": len(inwin), "residents": int(sum(r[2] or 0 for r in inwin)),
                       "median_days_identify": med([r[3] for r in inwin if r[3] is not None]),
                       "median_days_notify": med([r[4] for r in inwin if r[4] is not None]),
                       "by_attack": [{"attack_type": k, "notices": v} for k, v in attack.most_common()]},
            "largest": [{"id": b.id, "organization": b.organization, "submitted": b.submitted, "attack_type": b.attack_type,
                         "cause": b.cause, "residents": b.residents, "industry": b.industry,
                         "days_to_identify": b.days_to_identify, "days_to_notify": b.days_to_notify} for b in big]}


def _hibp(s: Session, start, end, include_flagged: bool) -> dict:
    if not _count(s, CredentialBreach):
        return {"by_year": [], "window": None, "data_classes": [], "largest": []}
    rows = s.scalars(select(CredentialBreach)).all()
    flagged = lambda b: b.is_fabricated or b.is_spam_list
    counted = [b for b in rows if include_flagged or not flagged(b)]
    by_y = defaultdict(lambda: [0, 0])
    for b in counted:
        y = _year(b.breach_date)
        if y:
            by_y[y][0] += 1
            by_y[y][1] += b.pwn_count or 0
    win = [b for b in counted if _inwin(b.breach_date, start, end)]
    dc = Counter(c for b in win for c in (b.data_classes or []))
    excluded = [b for b in rows if flagged(b) and _inwin(b.breach_date, start, end)] if not include_flagged else []
    big = sorted(win, key=lambda b: -(b.pwn_count or 0))[:20]

    def flags(b):
        return [n for n, v in (("fabricated", b.is_fabricated), ("spam list", b.is_spam_list), ("malware", b.is_malware),
                               ("stealer log", b.is_stealer_log), ("sensitive", b.is_sensitive), ("retired", b.is_retired),
                               ("unverified", not b.is_verified)) if v]
    return {"by_year": [{"year": y, "breaches": v[0], "accounts": v[1]} for y, v in sorted(by_y.items())],
            "window": {"breaches": len(win), "accounts": int(sum(b.pwn_count or 0 for b in win)),
                       "excluded": {"breaches": len(excluded), "accounts": int(sum(b.pwn_count or 0 for b in excluded)),
                                    "why": "marked fabricated or a spam list by Have I Been Pwned"}, "include_flagged": include_flagged},
            "data_classes": [{"name": k, "breaches": v} for k, v in dc.most_common(15)],
            "largest": [{"name": b.name, "title": b.title, "domain": b.domain, "breach_date": b.breach_date, "added_date": b.added_date,
                         "accounts": b.pwn_count, "data_classes": (b.data_classes or [])[:8], "flags": flags(b),
                         "description": _trim(b.description, 400)} for b in big]}


def _sec(s: Session, start, end) -> dict:
    if not _count(s, SecDisclosure):
        return {"window": None, "rows": [], "total": 0}
    names = _actor_names(s)
    q = select(SecDisclosure).where(*_window_sql(SecDisclosure.filed, start, end)).order_by(SecDisclosure.filed.desc(), SecDisclosure.accession)
    rows = s.scalars(q).all()
    return {"total": _count(s, SecDisclosure), "window": {"filings": len(rows), "matched_to_leak_site": sum(1 for r in rows if r.actor_id)},
            "rows": [{"accession": r.accession, "company": r.company, "ticker": r.ticker, "form": r.form, "filed": r.filed,
                      "items": r.items or [], "url": _http(r.url), "actor_id": r.actor_id,
                      "actor_name": names.get(r.actor_id) if r.actor_id else None} for r in rows[:300]]}


def _ca(s: Session, start, end) -> dict:
    """California AG notices: how many were filed per year and in the window, and the newest notices. The list carries
    no attack type and no count of residents, so nothing else is claimed."""
    if not _count(s, CaBreach):
        return {"total": 0, "by_year": [], "window": None, "rows": []}
    subs = [r[0] for r in s.execute(select(CaBreach.submitted)) if r[0]]
    by_year = Counter(_year(d) for d in subs)
    q = (select(CaBreach).where(*_window_sql(CaBreach.submitted, start, end))
         .order_by(CaBreach.submitted.desc(), CaBreach.id))
    rows = s.scalars(q).all()
    matched = {m.record_ref for m in s.scalars(select(OrgMatch).where(OrgMatch.dataset == "ca-ag-breaches"))} if _count(s, OrgMatch) else set()
    return {"total": len(subs), "by_year": [{"year": y, "notices": n} for y, n in sorted(by_year.items()) if y],
            "window": {"notices": len(rows), "matched_to_leak_site": sum(1 for r in rows if r.id in matched)},
            "rows": [{"id": r.id, "organization": r.organization, "submitted": r.submitted, "breach_dates": r.breach_dates,
                      "started": r.started, "ended": r.ended, "leak_site_match": r.id in matched} for r in rows[:300]]}


def _breaches(s: Session, start, end, include_flagged: bool) -> dict:
    hhs, wa, hibp, sec, ca = (_hhs(s, start, end), _wa(s, start, end), _hibp(s, start, end, include_flagged), _sec(s, start, end),
                              _ca(s, start, end))
    loaded = {"hhs-ocr-breaches": hhs["window"] is not None, "wa-ag-breaches": wa["window"] is not None,
              "ca-ag-breaches": ca["window"] is not None, "hibp-breaches": hibp["window"] is not None, "sec-8k-105": sec["window"] is not None}
    return {"sources": [k for k, v in loaded.items() if v] or list(loaded), "loaded": loaded, "hhs": hhs, "wa": wa, "ca": ca, "hibp": hibp,
            "sec": sec, "fetch_hint": FETCH_HINT,
            "caveats": ["HHS lists breaches of health information affecting 500 or more people; descriptions exist for archived cases only.",
                        "Washington notices cover breaches affecting 500 or more Washington residents; the figures are residents, not all victims.",
                        "California notices are filed when more than 500 California residents are affected; the list gives only the organisation and the dates, "
                        "so California counts notices, not people.",
                        "Have I Been Pwned counts accounts, which overlap between breaches: the same person appears in many. "
                        "Breaches marked fabricated or spam lists are left out unless include_flagged is set.",
                        "An SEC 8-K Item 1.05 filing is a company's own materiality statement; companies that judge an incident immaterial file nothing."]}


# ================================================================== phishing
def _jpcert(s: Session, start, end) -> dict:
    if not _count(s, PhishingMonthly):
        return {"monthly": [], "window": None, "top_brands": [], "top_brands_all": []}
    rows = s.execute(select(PhishingMonthly.month, PhishingMonthly.brand, PhishingMonthly.urls, PhishingMonthly.hosts)).all()
    monthly = defaultdict(lambda: [0, 0])
    for m, _b, u, hh in rows:
        monthly[m][0] += u or 0
        monthly[m][1] += hh or 0
    win = [r for r in rows if _inwin(r[0], start, end)]

    def top(sel):
        c = Counter()
        for _m, b, u, _h in sel:
            c[b] += u or 0
        return [{"brand": k, "urls": v} for k, v in c.most_common(15)]
    return {"first": min(monthly), "last": max(monthly),
            "monthly": [{"month": m, "urls": v[0], "hosts": v[1]} for m, v in sorted(monthly.items())],
            "window": {"urls": sum(r[2] or 0 for r in win), "hosts": sum(r[3] or 0 for r in win), "months": len({r[0] for r in win}),
                       "brands": len({r[1] for r in win})},
            "top_brands": top(win), "top_brands_all": top(rows)}


def _phishing(s: Session, start, end) -> dict:
    jp = _jpcert(s, start, end)
    cafc_monthly, cafc_window = [], None
    if _count(s, FraudReportStat):
        by_m = defaultdict(lambda: [0, 0, 0.0])
        for m, rep, vic, loss in s.execute(select(FraudReportStat.month, func.sum(FraudReportStat.reports), func.sum(FraudReportStat.victims),
                                                  func.sum(FraudReportStat.loss_cad)).where(FraudReportStat.family == "phishing")
                                           .group_by(FraudReportStat.month)):
            by_m[m] = [int(rep or 0), int(vic or 0), float(loss or 0)]
        cafc_monthly = [{"month": m, "reports": v[0], "victims": v[1], "loss_cad": v[2]} for m, v in sorted(by_m.items())]
        w = [v for m, v in by_m.items() if _inwin(m, start, end)]
        cafc_window = {"reports": sum(v[0] for v in w), "victims": sum(v[1] for v in w), "loss_cad": sum(v[2] for v in w)}
        idf = defaultdict(lambda: [0, 0, 0.0])
        for m, rep, vic, loss in s.execute(select(FraudReportStat.month, func.sum(FraudReportStat.reports), func.sum(FraudReportStat.victims),
                                                  func.sum(FraudReportStat.loss_cad)).where(FraudReportStat.family == "identity-theft")
                                           .group_by(FraudReportStat.month)):
            idf[m] = [int(rep or 0), int(vic or 0), float(loss or 0)]
        iw = [v for m, v in idf.items() if _inwin(m, start, end)]
        identity = {"monthly": [{"month": m, "reports": v[0], "victims": v[1], "loss_cad": v[2]} for m, v in sorted(idf.items())],
                    "window": {"reports": sum(v[0] for v in iw), "victims": sum(v[1] for v in iw), "loss_cad": sum(v[2] for v in iw)}}
    else:
        identity = {"monthly": [], "window": None}
    ic3 = _ic3_block(s)
    wanted = {"phishing", "identity-theft", "harassment"}
    fams = [f for f in ic3["families"] if f["id"] in wanted]
    loaded = {"jpcert-phishurl": bool(jp["monthly"]), "cafc-fraud": bool(cafc_monthly), "fbi-ic3": bool(fams)}
    return {"sources": [k for k, v in loaded.items() if v] or list(loaded), "loaded": loaded, "jpcert": jp,
            "cafc": {"phishing": {"monthly": cafc_monthly, "window": cafc_window}, "identity": identity},
            "ic3": {"method": ic3["method"], "families": fams}, "fetch_hint": FETCH_HINT,
            "news_categories": ["identity-theft", "harassment", "phishing"],
            "caveats": ["JPCERT/CC lists phishing URLs it confirmed, mostly aimed at Japan: it shows which brands are spoofed there, "
                        "not worldwide volume. Only counts are kept; no URL is stored or shown.",
                        "The host count adds each brand's distinct hosts per month, so a host spoofing two brands counts twice.",
                        CAFC_NOTE]}


# ================================================================== attacks
def _is_dos(types) -> bool:
    return any(re.search(r"\bd?dos\b|denial", t, re.I) for t in (types or []))


def _eurepoc(s: Session, start, end) -> dict:
    if not _count(s, PoliticalIncident):
        return {"types": [], "by_year_type": [], "by_country_all": [], "window": None, "ddos": []}
    rows = s.scalars(select(PoliticalIncident)).all()
    by_year_type, types = _by_year([(_year(r.start_date), t) for r in rows for t in (r.incident_types or ["Unspecified"])], top=7)
    win = [r for r in rows if _inwin(r.start_date, start, end)]
    cn = Counter(c for r in win for c in set(r.receiver_countries or []) if isinstance(c, str) and len(c) == 2)
    def cty(counter):
        return [{"a2": k, "num": Q.COUNTRIES.get(k, {}).get("num"), "name": Q.country_name(k), "incidents": v} for k, v in counter.most_common()]
    country_rows = cty(cn)
    all_cn = Counter(c for r in rows for c in set(r.receiver_countries or []) if isinstance(c, str) and len(c) == 2)
    ddos = sorted((r for r in win if _is_dos(r.incident_types) or _is_dos([r.name or "", r.description or ""])), key=lambda r: r.start_date or "", reverse=True)
    names = _actor_names(s)
    return {"types": types, "by_year_type": by_year_type, "by_country_all": cty(all_cn),
            "window": {"incidents": len(win), "attributed": sum(1 for r in win if r.attributed),
                       "by_country": country_rows,
                       "initiator_categories": [{"category": k, "incidents": v} for k, v in
                                                Counter(c for r in win for c in set(r.initiator_categories or [])).most_common()],
                       "receiver_categories": [{"category": k, "incidents": v} for k, v in
                                               Counter(c for r in win for c in set(r.receiver_categories or [])).most_common(12)],
                       "ddos_total": len(ddos)},
            "ddos": [{"id": r.id, "name": r.name, "start_date": r.start_date, "incident_types": r.incident_types or [],
                      "receiver_countries": r.receiver_countries or [], "initiator_categories": r.initiator_categories or [],
                      "attributed": bool(r.attributed), "description": _trim(r.description, 300),
                      "actor_id": r.actor_id, "actor_name": names.get(r.actor_id) if r.actor_id else None} for r in ddos[:40]]}


def _vcdb(s: Session, start, end) -> dict:
    if not _count(s, CodedIncident):
        return {"types": [], "by_year_family": [], "window": None, "dos": [], "sub_source": []}
    rows = s.execute(select(CodedIncident.id, CodedIncident.year, CodedIncident.month, CodedIncident.families, CodedIncident.varieties,
                            CodedIncident.sub_source, CodedIncident.country, CodedIncident.industry, CodedIncident.summary,
                            CodedIncident.reference)).all()

    def in_window(r) -> bool:
        if r.year is None:
            return False
        if r.month:
            return _inwin(f"{r.year:04d}-{r.month:02d}", start, end)
        return (not start or r.year >= int(start[:4])) and (not end or r.year <= int(end[:4]))
    by_year_family, types = _by_year([(r.year, f) for r in rows for f in set(r.families or [])], top=8)
    win = [r for r in rows if in_window(r)]
    dos = sorted((r for r in win if "dos" in (r.families or []) or _is_dos(r.varieties)), key=lambda r: (r.year, r.month or 0), reverse=True)
    sub_all = Counter(r.sub_source or "general" for r in rows)
    sub_win = Counter(r.sub_source or "general" for r in win)
    return {"types": types, "by_year_family": by_year_family,
            "window": {"incidents": len(win), "dos_total": len(dos),
                       "by_family": [{"family": k, "label": crimedata.FAMILIES.get(k, k), "incidents": v}
                                     for k, v in Counter(f for r in win for f in set(r.families or [])).most_common()]},
            "dos": [{"id": r.id, "year": r.year, "month": r.month, "country": r.country, "industry": r.industry,
                     "summary": _trim(r.summary, 400), "reference": _http(r.reference), "sub_source": r.sub_source} for r in dos[:40]],
            "sub_source": [{"sub_source": k, "incidents": v, "in_window": sub_win.get(k, 0)} for k, v in sub_all.most_common()]}


def _attacks(s: Session, start, end) -> dict:
    eu, vc = _eurepoc(s, start, end), _vcdb(s, start, end)
    dos = []
    if _count(s, ComplaintStat):
        dos = [{"year": y, "crime_type": t, "complaints": c, "losses_usd": loss} for y, t, c, loss in s.execute(
            select(ComplaintStat.year, ComplaintStat.crime_type, ComplaintStat.complaints, ComplaintStat.losses_usd)
            .where(ComplaintStat.family == "dos").order_by(ComplaintStat.year))]
    loaded = {"eurepoc": eu["window"] is not None, "vcdb": vc["window"] is not None, "fbi-ic3": bool(dos)}
    return {"sources": [k for k, v in loaded.items() if v] or list(loaded), "loaded": loaded, "eurepoc": eu, "vcdb": vc, "ic3_dos": dos,
            "fetch_hint": FETCH_HINT,
            "caveats": ["VCDB is not a random sample: healthcare (phidbr) and 'priority' incidents were selected on purpose, "
                        "and it holds only publicly reported incidents, so yearly counts show what was coded, not what happened.",
                        "EuRepoC covers politically relevant incidents only, and attribution is as coded by the repository; "
                        "its data are licensed CC BY-NC 4.0 (non-commercial use).",
                        "IC3 listed denial of service as a crime type only until 2021."]}


# ================================================================== crypto and sanctions
def _defillama(s: Session, start, end) -> dict:
    if not _count(s, CryptoHack):
        return {"by_year": [], "window": None, "by_classification": [], "by_technique": [], "largest": []}
    rows = s.scalars(select(CryptoHack)).all()
    yr = defaultdict(lambda: [0, 0.0, 0.0])
    for r in rows:
        y = _year(r.date)
        if y:
            yr[y][0] += 1
            yr[y][1] += r.amount_usd or 0
            yr[y][2] += r.returned_usd or 0
    win = [r for r in rows if _inwin(r.date, start, end)]

    def grp(attr):
        agg = defaultdict(lambda: [0, 0.0])
        for r in win:
            k = getattr(r, attr) or "Unknown"
            agg[k][0] += 1
            agg[k][1] += r.amount_usd or 0
        return [{"name": k, "hacks": v[0], "usd": v[1]} for k, v in sorted(agg.items(), key=lambda kv: -kv[1][1])[:12]]
    names = _actor_names(s)
    big = sorted(win, key=lambda r: -(r.amount_usd or 0))[:20]
    return {"by_year": [{"year": y, "hacks": v[0], "usd": v[1], "returned_usd": v[2]} for y, v in sorted(yr.items())],
            "window": {"hacks": len(win), "usd": sum(r.amount_usd or 0 for r in win), "returned_usd": sum(r.returned_usd or 0 for r in win),
                       "bridge_hacks": sum(1 for r in win if r.bridge), "attributed_to_actor": sum(1 for r in win if r.actor_id)},
            "by_classification": grp("classification"), "by_technique": grp("technique"),
            "largest": [{"id": r.id, "date": r.date, "name": r.name, "amount_usd": r.amount_usd, "returned_usd": r.returned_usd,
                         "classification": r.classification, "technique": r.technique, "chains": (r.chains or [])[:3], "bridge": bool(r.bridge),
                         "reference": _http(r.reference), "actor_id": r.actor_id,
                         "actor_name": names.get(r.actor_id) if r.actor_id else None} for r in big]}


def _payments(s: Session, start, end, actor_id: str | None = None) -> dict:
    """Ransom payments into known wallets (Ransomwhere): by year, and (overall) by family and actor."""
    if not _count(s, WalletTx):
        return {"by_year": [], "window": None, "by_family": [], "by_actor": []}
    wallets = {}
    wq = select(Wallet.address, Wallet.family_raw, Wallet.actor_id)
    if actor_id:
        wq = wq.where(Wallet.actor_id == actor_id)
    for addr, fam, act in s.execute(wq):
        if addr not in wallets or (act and not wallets[addr][1]):
            wallets[addr] = (fam, act)
    names = _actor_names(s)
    yr = defaultdict(lambda: [0, 0.0])
    fam = defaultdict(lambda: [0, 0.0])
    act = defaultdict(lambda: [0, 0.0])
    wn, wusd = 0, 0.0
    for addr, t, usd in s.execute(select(WalletTx.address, WalletTx.time, WalletTx.usd).where(WalletTx.time.is_not(None))):
        if actor_id and addr not in wallets:
            continue
        d = t.date().isoformat() if hasattr(t, "date") else str(t)[:10]
        y = int(d[:4])
        yr[y][0] += 1
        yr[y][1] += usd or 0
        if _inwin(d, start, end):
            wn += 1
            wusd += usd or 0
            f, a = wallets.get(addr, (None, None))
            fam[f or "Unlabelled"][0] += 1
            fam[f or "Unlabelled"][1] += usd or 0
            act[a or "-"][0] += 1
            act[a or "-"][1] += usd or 0
    top = lambda m, n: sorted(m.items(), key=lambda kv: -kv[1][1])[:n]
    return {"by_year": [{"year": y, "payments": v[0], "usd": v[1]} for y, v in sorted(yr.items())],
            "window": {"payments": wn, "usd": wusd},
            "by_family": [{"family": k, "payments": v[0], "usd": v[1]} for k, v in top(fam, 12)],
            "by_actor": [{"actor_id": k, "name": names.get(k, k), "payments": v[0], "usd": v[1]} for k, v in top({k: v for k, v in act.items() if k != "-"}, 12)]}


def _is_unlabeled(fam: str | None) -> bool:
    return not fam or not fam.strip() or fam.strip().lower() == "unlabeled"


TOP_FAMILIES = 8


def _payment_flows(s: Session) -> dict:
    """Ransom payments by family and year, whole history (Ransomwhere). Same wallet de-duplication as _payments: one
    family/actor per address, an actor-linked label wins; each wallet_txs row is counted once."""
    caveats = ["Ransomwhere lists only payments into wallets that victims or researchers reported, so every figure is a floor.",
               "Dollar values use each day's closing price."]
    empty = {"loaded": False, "first": None, "last": None, "total_usd": 0.0, "total_payments": 0, "families": [], "years": [],
             "links": [], "unlabeled_share": None, "recent": None, "caveats": caveats}
    if not _count(s, WalletTx):
        return empty
    wallets: dict = {}
    for addr, fam, act in s.execute(select(Wallet.address, Wallet.family_raw, Wallet.actor_id)):
        if addr not in wallets or (act and not wallets[addr][1]):
            wallets[addr] = (fam, act)
    names = _actor_names(s)
    meta: dict[str, tuple] = {}                           # key -> (label, actor_id)
    fam_tot: dict[str, list] = defaultdict(lambda: [0, 0.0])
    link: dict[tuple, list] = defaultdict(lambda: [0, 0.0])
    yr: dict[int, list] = defaultdict(lambda: [0, 0.0])
    first = last = None
    for addr, t, usd in s.execute(select(WalletTx.address, WalletTx.time, WalletTx.usd).where(WalletTx.time.is_not(None))):
        d = t.date().isoformat() if hasattr(t, "date") else str(t)[:10]
        y = _year(d)
        if y is None:
            continue
        usd = usd or 0.0
        fam, act = wallets.get(addr, (None, None))
        if act:
            key = act
            meta.setdefault(key, (names.get(act, act), act))
        elif not _is_unlabeled(fam):
            key = "family:" + fam.strip()
            meta.setdefault(key, (fam.strip(), None))
        else:
            key = "unlabeled"
        first = d if first is None or d < first else first
        last = d if last is None or d > last else last
        for m in (fam_tot[key], link[(key, y)], yr[y]):
            m[0] += 1
            m[1] += usd
    if not yr:
        return empty
    total_usd = sum(v[1] for v in yr.values())
    total_n = sum(v[0] for v in yr.values())
    labelled = sorted(((k, v) for k, v in fam_tot.items() if k != "unlabeled" and v[1] > 0),
                      key=lambda kv: (-kv[1][1], meta[kv[0]][0]))
    families = [{"key": k, "label": meta[k][0], "actor_id": meta[k][1], "usd": v[1], "payments": v[0]}
                for k, v in labelled[:TOP_FAMILIES]]
    shown = {f["key"] for f in families}
    rest = labelled[TOP_FAMILIES:]
    other_keys = {k for k, _ in rest}
    if rest:
        families.append({"key": "other", "label": "Other labelled families", "actor_id": None,
                         "usd": sum(v[1] for _, v in rest), "payments": sum(v[0] for _, v in rest), "count": len(rest)})
    un = fam_tot.get("unlabeled")
    if un and un[1] > 0:
        families.append({"key": "unlabeled", "label": "Unlabelled", "actor_id": None, "usd": un[1], "payments": un[0]})
        shown.add("unlabeled")
    links = {}
    for (k, y), v in link.items():
        if v[1] <= 0:
            continue
        fk = k if k in shown else "other" if k in other_keys else None
        if fk is None:
            continue
        cell = links.setdefault((fk, y), [0, 0.0])
        cell[0] += v[0]
        cell[1] += v[1]
    since = max(yr) - 1
    rec = [v for y, v in yr.items() if y >= since]
    return {"loaded": True, "first": first, "last": last, "total_usd": total_usd, "total_payments": total_n,
            "families": families,
            "years": [{"year": y, "usd": v[1], "payments": v[0]} for y, v in sorted(yr.items())],
            "links": [{"family": k, "year": y, "usd": v[1], "payments": v[0]} for (k, y), v in sorted(links.items(), key=lambda kv: (kv[0][1], kv[0][0]))],
            "unlabeled_share": (un[1] / total_usd) if un and total_usd > 0 else (0.0 if total_usd > 0 else None),
            "recent": {"since": since, "payments": sum(v[0] for v in rec), "usd": sum(v[1] for v in rec)},
            "caveats": caveats + [f"The data ends {last}: Ransomwhere has received few new reports since 2022, so recent years look smaller than they were."]}


def _ofac(s: Session) -> dict:
    if not _count(s, Sanction):
        return {"crypto_addresses": 0, "designations": 0}
    rows = s.execute(select(Sanction.crypto_addresses)).all()
    return {"designations": len(rows), "crypto_addresses": sum(len(r[0] or []) for r in rows)}


def _crypto(s: Session, start, end) -> dict:
    dl, rw, of = _defillama(s, start, end), _payments(s, start, end), _ofac(s)
    loaded = {"defillama-hacks": dl["window"] is not None, "ransomwhere": rw["window"] is not None, "ofac-sdn-cyber": of["designations"] > 0}
    return {"sources": [k for k, v in loaded.items() if v] or list(loaded), "loaded": loaded, "defillama": dl, "ransomwhere": rw, "ofac": of,
            "fetch_hint": FETCH_HINT,
            "opt_in": {k: opt_in_hint(k) for k in OPT_IN if k in loaded and not loaded[k]},
            "caveats": ["DeFiLlama's amounts are what it recorded at the time of each hack, in US dollars; recovered funds are listed separately.",
                        "Ransomwhere lists payments to wallets that victims or researchers reported: it is a floor on ransom payments, "
                        "and the dollar value is at the day's close price."]}


def _sanctions(s: Session) -> dict:
    if not _count(s, Sanction):
        return {"sources": ["ofac-sdn-cyber"], "loaded": {"ofac-sdn-cyber": False}, "total": 0, "by_program": [], "rows": [],
                "fetch_hint": FETCH_HINT, "caveats": []}
    names = _actor_names(s)
    rows = s.scalars(select(Sanction).order_by(Sanction.name)).all()
    prog = Counter(p for r in rows for p in (r.programs or []))
    return {"sources": ["ofac-sdn-cyber"], "loaded": {"ofac-sdn-cyber": True}, "total": len(rows),
            "by_program": [{"program": k, "designations": v} for k, v in prog.most_common()],
            "rows": [{"uid": r.uid, "name": r.name, "kind": r.kind, "programs": r.programs or [], "aliases": (r.aliases or [])[:5],
                      "linked_to": (r.linked_to or [])[:6], "countries": r.countries or [], "crypto_addresses": len(r.crypto_addresses or []),
                      "remarks": _trim(r.remarks, 300), "actor_id": r.actor_id, "actor_name": names.get(r.actor_id) if r.actor_id else None}
                     for r in rows],
            "fetch_hint": FETCH_HINT,
            "caveats": ["OFAC does not publish designation dates in this extract: the list is always the current list, not your window.",
                        "A listing is a US Treasury sanctions decision, not a conviction. Only designations under cyber-related programmes are loaded."]}


# ================================================================== bubbles (the biggest breaches, year by year)
BUBBLE_SOURCES = {
    "hhs": dict(ds="hhs-ocr-breaches", model=HealthBreach, unit="people affected", unit_short="people",
                facets=[("sector", "organisation"), ("method", "method")],
                caveat="HHS lists breaches of health information affecting 500 or more people, as reported by the organisation."),
    "wa": dict(ds="wa-ag-breaches", model=StateBreach, unit="Washington residents", unit_short="residents",
               facets=[("sector", "industry"), ("method", "method")],
               caveat="Washington notices count only Washington residents, not everyone affected; only breaches affecting 500 or more residents are filed."),
    "hibp": dict(ds="hibp-breaches", model=CredentialBreach, unit="accounts", unit_short="accounts",
                 facets=[("sector", "kind"), ("method", "passwords")],
                 caveat="Accounts overlap between breaches: the same person appears in many."),
}


def _card_title(ds_id: str, s: Session) -> str:
    meta = _raw_meta(ds_id)
    src = s.scalar(select(Source.title).where(Source.name == ds_id)) if "sources" in _tables(s) else None
    return meta.get("title") or src or ds_id


def _bubble_records(s: Session, source: str, start, end, include_flagged: bool) -> list[dict]:
    """Every record of the source dated in the window, as {id, name, date, size, sector, method, detail}."""
    out: list[dict] = []
    if source == "hhs":
        q = select(HealthBreach).where(*_window_sql(HealthBreach.submitted, start, end), HealthBreach.submitted.is_not(None))
        for b in s.scalars(q):
            out.append({"id": str(b.id), "name": b.entity, "date": b.submitted, "size": b.individuals,
                        "sector": b.entity_type or "Unknown", "method": _hhs_type(b.breach_type), "detail": _trim(b.location, 160)})
    elif source == "wa":
        q = select(StateBreach).where(*_window_sql(StateBreach.submitted, start, end), StateBreach.submitted.is_not(None))
        for b in s.scalars(q):
            out.append({"id": str(b.id), "name": b.organization, "date": b.submitted, "size": b.residents,
                        "sector": b.industry or "Unknown", "method": b.attack_type or b.cause or "Unclear/unknown",
                        "detail": _trim(b.cause, 160)})
    else:
        q = select(CredentialBreach).where(*_window_sql(CredentialBreach.breach_date, start, end), CredentialBreach.breach_date.is_not(None))
        for b in s.scalars(q):
            if not include_flagged and (b.is_fabricated or b.is_spam_list):
                continue
            kind = ("Stealer log" if b.is_stealer_log else "Malware" if b.is_malware else "Sensitive" if b.is_sensitive
                    else "Verified breach" if b.is_verified else "Unverified")
            out.append({"id": b.name, "name": b.title, "date": b.breach_date, "size": b.pwn_count, "sector": kind,
                        "method": "Passwords exposed" if "Passwords" in (b.data_classes or []) else "No passwords",
                        "detail": _trim(b.domain, 160)})
    return out


def _bubbles(s: Session, source: str, start, end, include_flagged: bool, per_year: int) -> dict:
    spec = BUBBLE_SOURCES[source]
    base = {"source": source, "unit": spec["unit"], "unit_short": spec["unit_short"], "title": _card_title(spec["ds"], s),
            "updated": None, "facets": [], "years": [], "caveat": spec["caveat"], "loaded": False}
    if not _count(s, spec["model"]):
        return base
    base["loaded"] = True
    model = spec["model"]
    datecol = {"hhs": HealthBreach.submitted, "wa": StateBreach.submitted, "hibp": CredentialBreach.breach_date}[source]
    mx = s.scalar(select(func.max(datecol)))
    base["updated"] = str(mx) if mx else None
    recs = _bubble_records(s, source, start, end, include_flagged)
    by_year: dict[int, list[dict]] = defaultdict(list)
    for r in recs:
        y = _year(r["date"])
        if y is not None:
            by_year[y].append(r)
    keep: dict[int, list[dict]] = {}
    for y, rows in by_year.items():
        sized = [r for r in rows if r["size"] and r["size"] > 0]
        sized.sort(key=lambda r: (-r["size"], r["date"], r["id"]))
        keep[y] = sized[:per_year]
    # leak-site matches, only for the records that made the cut
    match: dict[str, dict] = {}
    if source in ("hhs", "wa") and _count(s, OrgMatch):
        ids = {r["id"] for rows in keep.values() for r in rows}
        names = _actor_names(s)
        q = select(OrgMatch).where(OrgMatch.dataset == spec["ds"]).order_by(OrgMatch.id)
        for m in s.scalars(q):
            if m.record_ref in ids and m.record_ref not in match:
                match[m.record_ref] = {"actor_id": m.actor_id, "actor_name": names.get(m.actor_id) if m.actor_id else None,
                                       "claim_date": m.claim_date}
    years = []
    facet_count = {"sector": Counter(), "method": Counter()}
    for y in sorted(by_year, reverse=True):
        items = []
        for r in keep[y]:
            for k in facet_count:
                facet_count[k][r[k]] += 1
            items.append({**r, "leak_site": match.get(r["id"])})
        years.append({"year": y, "records": int(sum((r["size"] or 0) for r in by_year[y])), "count": len(by_year[y]), "items": items})
    base["years"] = years
    base["facets"] = [{"key": k, "label": label, "values": [v for v, _ in facet_count[k].most_common()]} for k, label in spec["facets"]]
    return base


# ================================================================== matches
MATCH_NOTE = ("A possible match: the same organisation name and dates within a year. Check before relying on it: names collide, "
              "and a leak-site claim is a criminal group's statement, not a confirmed breach.")


def _matches(s: Session, start, end) -> dict:
    if not _count(s, OrgMatch):
        return {"sources": [], "loaded": {"crime_org_matches": False}, "total": 0, "by_dataset": [], "rows": [], "note": MATCH_NOTE,
                "fetch_hint": FETCH_HINT}
    names = _actor_names(s)
    rows = s.scalars(select(OrgMatch).where(*_window_sql(OrgMatch.claim_date, start, end))
                     .order_by(OrgMatch.claim_date.desc(), OrgMatch.id)).all()
    by = Counter(r.dataset for r in rows)
    return {"sources": sorted(by) or ["hhs-ocr-breaches", "wa-ag-breaches", "ca-ag-breaches", "sec-8k-105"], "loaded": {"crime_org_matches": True},
            "total": len(rows), "by_dataset": [{"dataset": k, "matches": v} for k, v in by.most_common()], "note": MATCH_NOTE,
            "rows": [{"dataset": r.dataset, "record_ref": r.record_ref, "record_name": r.record_name, "record_date": r.record_date,
                      "victim_id": r.victim_id, "victim_title": r.victim_title, "claim_date": r.claim_date, "actor_id": r.actor_id,
                      "actor_name": names.get(r.actor_id) if r.actor_id else None, "days_apart": r.days_apart} for r in rows[:500]],
            "fetch_hint": FETCH_HINT}


# ================================================================== exploited
def epss_for(s: Session, cves) -> dict[str, dict]:
    """{CVE id: {epss, percentile}} for the CVEs that have a FIRST EPSS score (probability and percentile, both 0..1)."""
    ids = {c.upper() for c in cves if c}
    if not ids or not _has(s, Epss):
        return {}
    return {e.cve: {"epss": e.epss, "percentile": e.percentile}
            for e in s.scalars(select(Epss).where(Epss.cve.in_(ids)))}


def epss_meta(s: Session) -> dict | None:
    """Which model and day the loaded EPSS scores are from, with the attribution FIRST asks for; None when not loaded."""
    if not _count(s, Epss):
        return None
    mv, day = s.execute(select(Epss.model_version, Epss.score_date).limit(1)).one()
    return {"model_version": mv, "score_date": day, "attribution": EPSS_ATTRIBUTION, "url": "https://www.first.org/epss"}


def _exploited(s: Session, start, end) -> dict:
    if not _count(s, Vulnerability):
        return {"sources": ["cisa-kev"], "loaded": {"cisa-kev": False, "first-epss": False}, "epss": None, "by_year": [], "by_month": [], "window": None, "top_vendors": [],
                "recent": [], "fetch_hint": FETCH_HINT}
    rows = s.execute(select(Vulnerability.cve, Vulnerability.vendor, Vulnerability.product, Vulnerability.name, Vulnerability.kev_added,
                            Vulnerability.kev_ransomware).where(Vulnerability.kev_added.is_not(None))).all()
    yr, mo = defaultdict(lambda: [0, 0]), defaultdict(int)
    for r in rows:
        y = _year(r.kev_added)
        yr[y][0] += 1
        yr[y][1] += r.kev_ransomware == "Known"
        mo[r.kev_added[:7]] += 1
    win = [r for r in rows if _inwin(r.kev_added, start, end)]
    vend = Counter(r.vendor for r in win if r.vendor)
    vend_all = Counter(r.vendor for r in rows if r.vendor)
    recent = sorted(win, key=lambda r: r.kev_added, reverse=True)[:15]
    scores = epss_for(s, [r.cve for r in recent])
    meta = epss_meta(s)
    return {"sources": ["cisa-kev"] + (["first-epss"] if meta else []), "loaded": {"cisa-kev": True, "first-epss": bool(meta)}, "epss": meta,
            "by_year": [{"year": y, "added": v[0], "ransomware_known": v[1]} for y, v in sorted(yr.items())],
            "by_month": [{"month": m, "added": n} for m, n in sorted(mo.items())],
            "window": {"added": len(win), "ransomware_known": sum(1 for r in win if r.kev_ransomware == "Known")},
            "top_vendors": [{"vendor": k, "added": v} for k, v in vend.most_common(12)],
            "top_vendors_all": [{"vendor": k, "added": v} for k, v in vend_all.most_common(12)],
            "recent": [{"cve": r.cve, "vendor": r.vendor, "product": r.product, "name": r.name, "kev_added": r.kev_added,
                        "ransomware": r.kev_ransomware, "url": f"https://nvd.nist.gov/vuln/detail/{r.cve}",
                        "epss": scores.get(r.cve, {}).get("epss"), "epss_percentile": scores.get(r.cve, {}).get("percentile")} for r in recent],
            "fetch_hint": FETCH_HINT,
            "caveats": ["KEV lists vulnerabilities CISA has evidence of being exploited; 'known ransomware use' is CISA's own flag and is updated later, "
                        "so recent additions are under-flagged.",
                        "EPSS is FIRST's modelled probability of exploitation in the next 30 days, re-scored daily: a prediction, not evidence. "
                        "EPSS by FIRST, https://www.first.org/epss"]}


# ================================================================== advisories
def _advisory_row(a, names: dict[str, str]) -> dict:
    ids = list(a.actor_ids or [])
    return {"code": a.code, "title": a.title, "released": a.released, "updated": a.updated, "url": _http(a.url),
            "stix_url": _http(a.stix_url), "actor_ids": ids, "actors": [{"id": i, "name": names.get(i, i)} for i in ids]}


def _advisories(s: Session, start, end) -> dict:
    if not _count(s, Advisory):
        return {"sources": ["cisa-stopransomware"], "loaded": {"cisa-stopransomware": False}, "total": 0, "window": None, "by_year": [],
                "rows": [], "fetch_hint": FETCH_HINT}
    names = _actor_names(s)
    rows = s.scalars(select(Advisory).order_by(Advisory.released.desc(), Advisory.code)).all()
    win = [r for r in rows if _inwin(r.released, start, end)]
    by_year = Counter(_year(r.released) for r in rows)
    return {"sources": ["cisa-stopransomware"], "loaded": {"cisa-stopransomware": True}, "total": len(rows),
            "window": {"advisories": len(win), "linked_to_actor": sum(1 for r in win if r.actor_ids)},
            "by_year": [{"year": y, "advisories": n} for y, n in sorted(by_year.items()) if y],
            "rows": [{**_advisory_row(r, names), "in_window": _inwin(r.released, start, end)} for r in rows],
            "fetch_hint": FETCH_HINT,
            "caveats": ["CISA's #StopRansomware page also lists advisories that are not about ransomware. An advisory is linked to an actor only "
                        "when the title names the actor exactly (name or alias); most advisories name no single group and stay unlinked."]}


# ================================================================== for api.py: claims, actor profile, timeline
def official_for_claims(s: Session, rows: list[dict]) -> None:
    """Add `official` to each claim row: official breach records that possibly match it (crime_org_matches)."""
    if not rows or not _has(s, OrgMatch) or not _count(s, OrgMatch):
        for r in rows:
            r["official"] = []
        return
    titles = {r["victim"] for r in rows if r.get("victim")}
    actors = {r["actor"] for r in rows}
    found = defaultdict(list)
    q = select(OrgMatch).where(OrgMatch.victim_title.in_(titles), OrgMatch.actor_id.in_(actors))
    for m in s.scalars(q):
        found[(m.actor_id, m.victim_title)].append({"dataset": m.dataset, "record_name": m.record_name, "record_date": m.record_date})
    for r in rows:
        r["official"] = found.get((r["actor"], r.get("victim")), [])


def official_lane(s: Session, start: str, end: str, actor: str | None = None) -> list[dict]:
    """Timeline events: SEC 8-K Item 1.05 filings and the largest HHS breaches in the window."""
    ev = []
    if _count(s, SecDisclosure):
        q = select(SecDisclosure).where(SecDisclosure.filed >= start, SecDisclosure.filed <= end)
        if actor:
            q = q.where(SecDisclosure.actor_id == actor)
        for r in s.scalars(q):
            ev.append({"date": r.filed, "label": f"{r.company}: {r.form} Item 1.05", "id": f"sec:{r.accession}", "url": _http(r.url),
                       "source": "SEC EDGAR"})
    if not actor and _count(s, HealthBreach):
        q = (select(HealthBreach).where(HealthBreach.submitted >= start, HealthBreach.submitted <= end, HealthBreach.individuals.is_not(None))
             .order_by(HealthBreach.individuals.desc()).limit(20))
        for b in s.scalars(q):
            ev.append({"date": b.submitted, "label": f"{b.entity}: {b.individuals:,} people ({b.breach_type or 'breach'})", "id": f"hhs:{b.id}",
                       "url": None, "source": "HHS OCR"})
    ev.sort(key=lambda e: e["date"])
    return ev


def actor_extras(s: Session, actor_id: str, start: str | None, end: str | None) -> dict:
    """Crime-statistics facts about one actor, for its profile."""
    out: dict = {"sanctions": [], "political_incidents": None, "crypto_hacks": None, "sec_filings": [], "official_matches": [],
                 "payments_by_year": [], "advisories": []}
    if _count(s, Advisory):
        names = _actor_names(s)
        out["advisories"] = [_advisory_row(a, names) for a in s.scalars(select(Advisory).order_by(Advisory.released.desc()))
                             if actor_id in (a.actor_ids or [])]
    if _count(s, Sanction):
        out["sanctions"] = [{"uid": r.uid, "name": r.name, "kind": r.kind, "programs": r.programs or [], "linked_to": (r.linked_to or [])[:6],
                             "countries": r.countries or [], "crypto_addresses": len(r.crypto_addresses or []), "remarks": _trim(r.remarks, 300)}
                            for r in s.scalars(select(Sanction).where(Sanction.actor_id == actor_id))]
    if _count(s, PoliticalIncident):
        rs = s.scalars(select(PoliticalIncident).where(PoliticalIncident.actor_id == actor_id)
                       .order_by(PoliticalIncident.start_date.desc())).all()
        if rs:
            out["political_incidents"] = {"total": len(rs), "in_window": sum(1 for r in rs if _inwin(r.start_date, start, end)),
                                          "rows": [{"id": r.id, "name": r.name, "start_date": r.start_date, "incident_types": r.incident_types or [],
                                                    "receiver_countries": r.receiver_countries or []} for r in rs[:25]]}
    if _count(s, CryptoHack):
        rs = s.scalars(select(CryptoHack).where(CryptoHack.actor_id == actor_id).order_by(CryptoHack.date.desc())).all()
        if rs:
            out["crypto_hacks"] = {"total": len(rs), "usd": sum(r.amount_usd or 0 for r in rs),
                                   "in_window": sum(1 for r in rs if _inwin(r.date, start, end)),
                                   "rows": [{"id": r.id, "date": r.date, "name": r.name, "amount_usd": r.amount_usd, "technique": r.technique,
                                             "reference": _http(r.reference)} for r in rs[:25]]}
    if _count(s, SecDisclosure):
        out["sec_filings"] = [{"accession": r.accession, "company": r.company, "ticker": r.ticker, "form": r.form, "filed": r.filed,
                               "url": _http(r.url)} for r in s.scalars(select(SecDisclosure).where(SecDisclosure.actor_id == actor_id)
                                                                      .order_by(SecDisclosure.filed.desc()).limit(50))]
    if _count(s, OrgMatch):
        out["official_matches"] = [{"dataset": m.dataset, "record_name": m.record_name, "record_date": m.record_date, "victim_title": m.victim_title,
                                    "claim_date": m.claim_date, "days_apart": m.days_apart}
                                   for m in s.scalars(select(OrgMatch).where(OrgMatch.actor_id == actor_id)
                                                      .order_by(OrgMatch.claim_date.desc()).limit(100))]
    out["payments_by_year"] = _payments(s, None, None, actor_id)["by_year"]
    return out


def source_counts(s: Session) -> dict[str, tuple[str, int]]:
    """Source name -> (what a row is, rows), for the Sources page."""
    return {ds_id: (ds["unit"], _count(s, ds["model"])) for ds_id, ds in _registry(s).items()}


# ================================================================== router
def make_router(db, cached=None) -> APIRouter:
    r = APIRouter(prefix="/api/crime", tags=["crime"])

    def window(start: str | None = Query(None, pattern=DATE), end: str | None = Query(None, pattern=DATE)):
        if start and end and start > end:
            raise HTTPException(422, "start is after end")
        return start, end

    @r.get("/summary")
    def summary(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("summary", *w), lambda: _summary(s, *w))

    @r.get("/complaints")
    def complaints(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("complaints", *w), lambda: _complaints(s, *w))

    @r.get("/breaches")
    def breaches(w=Depends(window), include_flagged: bool = False, s: Session = Depends(db)):
        return memo(s, ("breaches", *w, include_flagged), lambda: _breaches(s, *w, include_flagged))

    @r.get("/bubbles")
    def bubbles(w=Depends(window), source: str = Query("hhs", pattern="^(hhs|wa|hibp)$"), include_flagged: bool = False,
                per_year: int = Query(15, ge=1, le=40), s: Session = Depends(db)):
        return memo(s, ("bubbles", *w, source, include_flagged, per_year), lambda: _bubbles(s, source, *w, include_flagged, per_year))

    @r.get("/phishing")
    def phishing(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("phishing", *w), lambda: _phishing(s, *w))

    @r.get("/attacks")
    def attacks(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("attacks", *w), lambda: _attacks(s, *w))

    @r.get("/crypto")
    def crypto(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("crypto", *w), lambda: _crypto(s, *w))

    @r.get("/payment-flows")
    def payment_flows(s: Session = Depends(db)):
        return memo(s, ("payment-flows",), lambda: _payment_flows(s))

    @r.get("/sanctions")
    def sanctions(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("sanctions", *w), lambda: _sanctions(s))

    @r.get("/matches")
    def matches(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("matches", *w), lambda: _matches(s, *w))

    @r.get("/advisories")
    def advisories(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("advisories", *w), lambda: _advisories(s, *w))

    @r.get("/exploited")
    def exploited(w=Depends(window), s: Session = Depends(db)):
        return memo(s, ("exploited", *w), lambda: _exploited(s, *w))

    return r
