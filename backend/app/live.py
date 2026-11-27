"""Live sources (need internet; run from update.bat / `python -m app.pipeline update`).

ransomlook        new leak-site posts (resume from the newest stored post)
ransomwarelive    the same from Ransomware.live (only if RANSOMWARELIVE_API_KEY is set)
ransomwhere       crowd-sourced ransom payment addresses + their transactions
ransomlook-crypto RansomLook's wallet list
ledger-btc        payments into every known Bitcoin wallet, from the public ledger (mempool.space)
threatfox         IoCs tagged with each active actor's name (only if ABUSECH_AUTH_KEY is set)

Each step is independent: one unreachable service doesn't stop the others.
"""
from __future__ import annotations

import csv
import logging
import os
from bisect import bisect_right
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import cryptoaddr
from .ingest import ingest, resume_date
from .loaders import _clear_reports, _add_report, source
from .models import Actor, Indicator, Victim, Wallet, WalletTx
from .opendata import RAW_DIR
from .config import settings
from .sources import (EsploraLedger, RansomLookAPI, RansomLookCrypto, RansomwareLiveAPI, RansomwhereExport,
                      ThreatFoxIOCs)

log = logging.getLogger("live")
CHAIN = {"bitcoin": "btc", "btc": "btc", "ethereum": "eth", "eth": "eth", "monero": "xmr", "xmr": "xmr"}


@lru_cache(maxsize=1)
def _prices() -> tuple[list[str], list[float]]:
    f = RAW_DIR / "btc-usd" / "BTC-USD.csv"
    if not f.exists():
        return [], []
    days, close = [], []
    for row in csv.DictReader(f.open(encoding="utf-8", newline="")):
        try:
            days.append(row["Date"]); close.append(float(row["Close"]))
        except (KeyError, ValueError):
            pass
    return days, close


def usd_on(day: str, ledger: EsploraLedger | None = None, unix: int | None = None) -> float | None:
    days, close = _prices()
    if days and days[0] <= day <= days[-1]:
        return close[max(0, bisect_right(days, day) - 1)]
    if ledger and unix:
        return ledger.usd_price(unix)
    return None


def pull_ransomlook_posts(s: Session) -> dict:
    since = resume_date(s, "ransomlook")
    run = ingest(s, RansomLookAPI(since=since))
    source(s, "ransomlook", "api")
    s.commit()
    if run.status == "failed" and not run.inserted:
        raise RuntimeError(run.error or "RansomLook pull failed")
    return {"since": str(since), "status": run.status, "inserted": run.inserted, "duplicates": run.duplicates,
            **({"error": run.error} if run.error else {})}


def pull_ransomwarelive_posts(s: Session, key: str | None = None, adapter: RansomwareLiveAPI | None = None) -> dict:
    key = key or settings.ransomwarelive_api_key
    if not key and not adapter:
        return {"skipped": "set RANSOMWARELIVE_API_KEY (free key from https://my.ransomware.live) to pull Ransomware.live posts"}
    since = resume_date(s, "ransomwarelive")
    run = ingest(s, adapter or RansomwareLiveAPI(key, since=since))
    source(s, "ransomwarelive", "api")
    s.commit()
    if run.status == "failed" and not run.inserted:
        raise RuntimeError(run.error or "Ransomware.live pull failed")
    return {"since": str(since), "status": run.status, "inserted": run.inserted, "duplicates": run.duplicates,
            **({"error": run.error} if run.error else {})}


def _add_wallet(s: Session, src_id: int, chain: str, address: str, family: str | None, first_seen: str | None,
                note: str | None) -> Wallet | None:
    ch, ok, why = cryptoaddr.classify(address)
    if not ch or not ok:
        return None
    addr = cryptoaddr.normalize(ch, address)
    w = s.scalar(select(Wallet).where(Wallet.source_id == src_id, Wallet.chain == ch, Wallet.address == addr))
    if not w:
        w = Wallet(source_id=src_id, chain=ch, address=addr)
        s.add(w)
    w.family_raw, w.first_seen, w.note = family or w.family_raw, first_seen or w.first_seen, note
    return w


def _add_tx(s: Session, src_id: int, chain: str, address: str, txid: str, when: datetime | None, amount: float,
            ledger: EsploraLedger | None = None) -> bool:
    if s.scalar(select(WalletTx.id).where(WalletTx.chain == chain, WalletTx.address == address, WalletTx.txid == txid)):
        return False
    usd = None
    if when and chain == "btc":
        p = usd_on(when.strftime("%Y-%m-%d"), ledger, int(when.timestamp()))
        usd = round(amount * p, 2) if p else None
    s.add(WalletTx(chain=chain, address=address, txid=txid, time=when, amount=amount, usd=usd, source_id=src_id))
    return True


def pull_ransomwhere(s: Session, adapter: RansomwhereExport | None = None) -> dict:
    src = source(s, "ransomwhere", "api")
    n_w = n_t = rejected = 0
    for row in (adapter or RansomwhereExport()).fetch():
        chain = CHAIN.get(str(row.get("blockchain") or "").lower())
        if not chain or not row.get("address"):
            continue
        created = str(row.get("createdAt") or "")[:10] or None
        w = _add_wallet(s, src.id, chain, row["address"], row.get("family"), created, "crowd-sourced report (ransomwhe.re)")
        if not w:
            rejected += 1
            continue
        n_w += 1
        for tx in row.get("transactions") or []:
            t = tx.get("time")
            when = datetime.fromtimestamp(t, tz=timezone.utc) if isinstance(t, (int, float)) else None
            amt = float(tx.get("amount") or 0) / (1e8 if chain == "btc" else 1)
            if tx.get("hash") and amt > 0:
                n_t += _add_tx(s, src.id, chain, w.address, tx["hash"], when, amt)
    s.commit()
    return {"wallets": n_w, "transactions_added": n_t, "rejected_addresses": rejected}


def pull_ransomlook_crypto(s: Session, adapter: RansomLookCrypto | None = None) -> dict:
    src = source(s, "ransomlook-crypto", "api")
    n = rejected = 0
    for row in (adapter or RansomLookCrypto()).fetch("bitcoin"):
        w = _add_wallet(s, src.id, "btc", row.get("address", ""), row.get("group") or row.get("family"),
                        str(row.get("created_at") or "")[:10] or None, f"listed by RansomLook (source: {row.get('source')})")
        n += w is not None
        rejected += w is None
    s.commit()
    return {"wallets": n, "rejected_addresses": rejected}


def refresh_ledger(s: Session, ledger: EsploraLedger | None = None, max_wallets: int = 300) -> dict:
    """Payments into known Bitcoin wallets, straight from the public ledger."""
    ledger = ledger or EsploraLedger()
    src = source(s, "ledger-btc", "api")
    addrs = sorted({a for (a,) in s.execute(select(Wallet.address).where(Wallet.chain == "btc"))})
    fetched = {a for (a,) in s.execute(select(WalletTx.address).where(WalletTx.source_id == src.id).distinct())}
    order = [a for a in addrs if a not in fetched] + [a for a in addrs if a in fetched]
    n_tx = n_w = 0
    errors = 0
    for a in order[:max_wallets]:
        try:
            for p in ledger.payments(a):
                when = datetime.fromtimestamp(p["time"], tz=timezone.utc) if p.get("time") else None
                n_tx += _add_tx(s, src.id, "btc", a, p["txid"], when, p["amount"], ledger)
            n_w += 1
        except Exception as e:      # one bad address/timeout shouldn't stop the run
            errors += 1
            log.warning("ledger %s: %s", a, e)
        if n_w % 25 == 0:
            s.commit()
    s.commit()
    return {"wallets_checked": n_w, "payments_added": n_tx, "errors": errors}


THREATFOX_TYPES = {"ip:port": "ipv4", "domain": "domain", "url": "url", "md5_hash": "md5", "sha256_hash": "sha256",
                   "sha1_hash": "sha1"}


def pull_threatfox(s: Session, key: str | None = None, adapter: ThreatFoxIOCs | None = None, top: int = 25) -> dict:
    key = key or os.getenv("ABUSECH_AUTH_KEY")
    if not key and not adapter:
        return {"skipped": "set ABUSECH_AUTH_KEY (free key from https://auth.abuse.ch) to pull ThreatFox IoCs"}
    tf = adapter or ThreatFoxIOCs(key)
    src = source(s, "threatfox", "api")
    _clear_reports(s, src)
    since = (datetime.now(timezone.utc) - timedelta(days=365)).replace(tzinfo=None)
    tops = s.execute(select(Victim.actor_id, func.count(func.distinct(Victim.claim_id))).where(Victim.discovered >= since)
                     .group_by(Victim.actor_id).order_by(func.count(func.distinct(Victim.claim_id)).desc()).limit(top)).all()
    names = {a.id: a.name for a in s.scalars(select(Actor).where(Actor.id.in_([t[0] for t in tops])))}
    n_rep = n_ind = 0
    for aid, _ in tops:
        name = names.get(aid)
        if not name:
            continue
        rows = tf.by_tag(name)
        if not rows:
            continue
        first = min((str(r.get("first_seen") or "")[:10] for r in rows if r.get("first_seen")), default=None)
        last = max((str(r.get("first_seen") or "")[:10] for r in rows if r.get("first_seen")), default=None)
        rep = _add_report(s, src, f"report--threatfox-{aid.split(':', 1)[1]}", f"ThreatFox IoCs tagged '{name}'", last,
                          f"https://threatfox.abuse.ch/browse/tag/{name}/", None, {"labels": [name], "first": first})
        n_rep += 1
        seen = set()
        for r in rows:
            t = THREATFOX_TYPES.get(r.get("ioc_type"))
            v = str(r.get("ioc") or "")
            if not t or not v:
                continue
            if t == "ipv4":
                v = v.split(":")[0]
            v = v.lower() if t != "url" else v
            if (t, v) in seen:
                continue
            seen.add((t, v))
            s.add(Indicator(report_id=rep.id, stix_id="", type=t, value=v[:600],
                            context=f"{r.get('malware_printable') or ''} {r.get('threat_type') or ''}".strip()[:300] or None,
                            first_seen=str(r.get("first_seen") or "")[:10] or None))
            n_ind += 1
    s.commit()
    return {"reports": n_rep, "indicators": n_ind}
