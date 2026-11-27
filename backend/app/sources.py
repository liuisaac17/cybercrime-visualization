"""Source adapters. Each yields raw dicts in the source's own shape; normalize.py
maps them onto the canonical model. Adding a source = adding one class here."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Iterator, Protocol

import httpx


@dataclass(frozen=True)
class SourceInfo:
    name: str
    kind: str
    base_url: str | None
    license: str | None


class SourceAdapter(Protocol):
    info: SourceInfo
    def fetch_posts(self) -> Iterator[dict]: ...
    def fetch_groups(self) -> Iterator[dict]: ...


class RansomLookAPI:
    """Live source. API docs: https://www.ransomlook.io/doc/  (CC-BY 4.0 data).
    Endpoints used (from RansomLook/website/web/api/genericapi.py):
      GET /api/posts/period/<YYYY-MM-DD>/<YYYY-MM-DD>  -> [{post_title, discovered, description, website, link, group_name, ...}]
      GET /api/groups                                   -> [group names]
    Pulls in windows so a single request never returns the whole history.
    Attribution required (CC BY 4.0): credit ransomlook.io wherever data is shown."""
    info = SourceInfo("ransomlook", "api", "https://www.ransomlook.io", "CC-BY-4.0")

    def __init__(self, since: date, until: date | None = None, window_days: int = 31,
                 client: httpx.Client | None = None, delay: float = 1.0):
        self.since, self.until, self.window, self.delay = since, until or date.today(), window_days, delay
        self.client = client or httpx.Client(base_url=self.info.base_url, timeout=60,
                                             headers={"User-Agent": "cti-dashboard-research/0.1"})

    def fetch_posts(self) -> Iterator[dict]:
        start = self.since
        first = True
        while start <= self.until:
            end = min(start + timedelta(days=self.window - 1), self.until)
            if not first and self.delay:
                time.sleep(self.delay)         # a backfill walks years of windows: one request at a time, spaced
            first = False
            r = self.client.get(f"/api/posts/period/{start:%Y-%m-%d}/{end:%Y-%m-%d}")
            r.raise_for_status()
            for post in r.json():
                post.pop("screen", None)   # base64 screenshots: keep out of the DB
                post.pop("source", None)   # base64 HTML: keep out of the DB
                yield post
            start = end + timedelta(days=1)

    def fetch_groups(self) -> Iterator[dict]:
        # Names only. /api/group/<name> embeds base64 screenshots and page HTML for every
        # leak-site mirror, which is far too heavy to call for ~200 groups on every update.
        r = self.client.get("/api/groups"); r.raise_for_status()
        for name in r.json():
            if isinstance(name, str) and name.strip():
                yield {"name": name}


class RansomWatchArchive:
    """Historical source: github.com/joshhighet/ransomwatch posts.json / groups.json.
    Repo stopped updating June 2025 — treat as a frozen archive (2020-01 .. 2025-06)."""
    info = SourceInfo("ransomwatch", "archive", "https://github.com/joshhighet/ransomwatch", "Unlicense")

    def __init__(self, posts_path: Path, groups_path: Path | None = None):
        self.posts_path, self.groups_path = Path(posts_path), groups_path and Path(groups_path)

    def fetch_posts(self) -> Iterator[dict]:
        yield from json.loads(self.posts_path.read_text(encoding="utf-8"))

    def fetch_groups(self) -> Iterator[dict]:
        if self.groups_path:
            yield from json.loads(self.groups_path.read_text(encoding="utf-8"))


class ThreatClusterVictims:
    """ThreatCluster's open snapshot of leak-site victims (CC BY 4.0), Jan 2024 onward, with
    country and sector. github.com/Jam0k/Threat-Intelligence-Datasets (refreshed by app.opendata)."""
    info = SourceInfo("threatcluster", "archive", "https://threatcluster.io/datasets", "CC-BY-4.0")

    def __init__(self, path: Path):
        self.path = Path(path)

    def fetch_posts(self) -> Iterator[dict]:
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                r = json.loads(line)
                yield {"post_title": r.get("victim_name") or "", "group_name": r.get("group_name") or "",
                       "discovered": r.get("discovered") or "", "published": r.get("published"),
                       "country": (r.get("country") or "").upper() or None, "sector": r.get("sector"),
                       "delisted": bool(r.get("delisted")), "is_headline_style": bool(r.get("is_headline_style"))}

    def fetch_groups(self) -> Iterator[dict]:
        return iter(())


# ------------------------------------------------------------------ live sources (need internet)
# These run on your own computer from update.bat; this repository's tests exercise them against
# recorded response shapes, not the live services.

class RansomwhereExport:
    """Ransomwhere (ransomwhe.re): crowd-sourced ransomware payment addresses with their on-chain
    transactions. GET https://api.ransomwhe.re/export -> {"result": [{address, blockchain, family,
    createdAt, transactions: [{hash, time (unix s), amount (satoshis)}]}]}  (format as consumed by
    RansomLook's bin/cryptocur.py). Data is crowd-sourced: addresses are validated before use."""
    info = SourceInfo("ransomwhere", "api", "https://api.ransomwhe.re", "see ransomwhe.re")

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=120, headers={"User-Agent": "cti-dashboard-research/0.3"})

    def fetch(self) -> Iterator[dict]:
        r = self.client.get("https://api.ransomwhe.re/export"); r.raise_for_status()
        for row in (r.json() or {}).get("result") or []:
            yield row


class RansomLookCrypto:
    """RansomLook's wallet list: GET /api/crypto/chain/bitcoin -> [{address, blockchain, group, family,
    source, tx_count, last_tx_time}] (transactions are fetched from the ledger, not from here)."""
    info = SourceInfo("ransomlook-crypto", "api", "https://www.ransomlook.io", "CC-BY-4.0")

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(base_url="https://www.ransomlook.io", timeout=120,
                                             headers={"User-Agent": "cti-dashboard-research/0.3"})

    def fetch(self, chain: str = "bitcoin") -> Iterator[dict]:
        r = self.client.get(f"/api/crypto/chain/{chain}")
        if r.status_code == 404:
            return
        r.raise_for_status()
        yield from r.json()


class EsploraLedger:
    """Public Bitcoin ledger via the Esplora API (mempool.space; blockstream.info is compatible).
    GET /api/address/<a>/txs          -> newest transactions (mempool + up to 25 confirmed)
    GET /api/address/<a>/txs/chain/<last_txid> -> next 25 confirmed
    A transaction counts as a payment INTO the wallet when an output pays the address and no input
    spends from it (otherwise it is the wallet moving its own money / change)."""
    info = SourceInfo("ledger-btc", "api", "https://mempool.space", "public blockchain data")

    def __init__(self, base_url: str = "https://mempool.space", client: httpx.Client | None = None,
                 max_pages: int = 8, pause_s: float = 0.4):
        import time as _t
        self._sleep = _t.sleep
        self.base, self.max_pages, self.pause = base_url.rstrip("/"), max_pages, pause_s
        self.client = client or httpx.Client(timeout=60, headers={"User-Agent": "cti-dashboard-research/0.3"})

    def payments(self, address: str) -> Iterator[dict]:
        url = f"{self.base}/api/address/{address}/txs"
        last = None
        for _ in range(self.max_pages):
            r = self.client.get(url if last is None else f"{self.base}/api/address/{address}/txs/chain/{last}")
            if r.status_code in (400, 404):
                return
            r.raise_for_status()
            txs = r.json()
            if not txs:
                return
            for tx in txs:
                ins = [(v.get("prevout") or {}).get("scriptpubkey_address") for v in tx.get("vin", [])]
                if address in ins:
                    continue
                sats = sum(o.get("value", 0) for o in tx.get("vout", []) if o.get("scriptpubkey_address") == address)
                st = tx.get("status") or {}
                if sats > 0 and st.get("confirmed"):
                    yield {"txid": tx["txid"], "time": st.get("block_time"), "amount": sats / 1e8}
            confirmed = [t for t in txs if (t.get("status") or {}).get("confirmed")]
            if len(confirmed) < 25:
                return
            last = confirmed[-1]["txid"]
            self._sleep(self.pause)

    def usd_price(self, unix_time: int) -> float | None:
        """Historical BTC/USD from mempool.space (used for dates after the bundled price file ends)."""
        try:
            r = self.client.get(f"{self.base}/api/v1/historical-price", params={"currency": "USD", "timestamp": unix_time})
            r.raise_for_status()
            prices = r.json().get("prices") or []
            return float(prices[0]["USD"]) if prices and prices[0].get("USD") else None
        except Exception:
            return None


class ThreatFoxIOCs:
    """abuse.ch ThreatFox: IoCs from malware analysis, tagged by family. Needs a free Auth-Key
    (https://auth.abuse.ch) in the ABUSECH_AUTH_KEY environment variable.
    POST https://threatfox-api.abuse.ch/api/v1/ {"query": "taginfo", "tag": <name>, "limit": 1000}
    -> {"query_status": "ok", "data": [{ioc, ioc_type, threat_type, malware_printable, first_seen,
    confidence_level, reference, tags}]}"""
    info = SourceInfo("threatfox", "api", "https://threatfox.abuse.ch", "CC0 (abuse.ch terms)")

    def __init__(self, auth_key: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=120, headers={"Auth-Key": auth_key,
                                                                   "User-Agent": "cti-dashboard-research/0.3"})

    def by_tag(self, tag: str, limit: int = 1000) -> list[dict]:
        r = self.client.post("https://threatfox-api.abuse.ch/api/v1/", json={"query": "taginfo", "tag": tag, "limit": limit})
        r.raise_for_status()
        body = r.json()
        return body.get("data") or [] if body.get("query_status") == "ok" else []


class RansomwareLiveAPI:
    """Ransomware.live (API PRO, https://api-pro.ransomware.live; free personal key from https://my.ransomware.live,
    sent as the X-API-KEY header). The old keyless host api.ransomware.live/v2 was retired, so this adapter is
    only used when RANSOMWARELIVE_API_KEY is set.
      GET /victims/recent                 -> the 100 most recent victims
      GET /victims/?year=YYYY&month=MM    -> every victim discovered in that month
    Victim objects: victim (organisation), group, discovered, attackdate, country (ISO-2), activity (sector),
    website, description, id, permalink. They are mapped onto the RansomLook post shape that normalize.py reads
    (post_title, group_name, discovered, published, country, sector, website, description), so the rest of the
    pipeline treats both crawlers the same way. Attribution required: credit ransomware.live where data is shown."""
    info = SourceInfo("ransomwarelive", "api", "https://www.ransomware.live", "CC-BY-4.0")
    BASE = "https://api-pro.ransomware.live"

    def __init__(self, api_key: str, since: date | None = None, until: date | None = None,
                 client: httpx.Client | None = None, base_url: str | None = None):
        self.since, self.until = since, until or date.today()
        self.client = client or httpx.Client(base_url=base_url or self.BASE, timeout=60,
                                             headers={"User-Agent": "cti-dashboard-research/0.4"})
        self.client.headers["X-API-KEY"] = api_key

    @staticmethod
    def as_post(v: dict) -> dict:
        """Ransomware.live victim -> RansomLook-shaped post (what normalize_post expects)."""
        return {"post_title": (v.get("victim") or v.get("post_title") or "").strip(),
                "group_name": (v.get("group") or v.get("group_name") or "").strip(),
                "discovered": v.get("discovered") or v.get("attackdate") or "",
                "published": (v.get("attackdate") or v.get("published") or None),
                "country": ((v.get("country") or "").strip().upper() or None),
                "sector": (v.get("activity") or v.get("sector") or None),
                "website": v.get("website") or None, "description": v.get("description") or None,
                "link": v.get("permalink") or v.get("post_url") or None}

    def _get(self, path: str, **params) -> list[dict]:
        r = self.client.get(path, params=params or None)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        body = r.json()
        return body if isinstance(body, list) else (body.get("victims") or body.get("data") or [])

    def fetch_posts(self) -> Iterator[dict]:
        # The recent listing is enough for frequent polling; when resuming from further back, walk the months.
        seen: set[tuple[str, str, str]] = set()
        months: list[tuple[int, int]] = []
        if self.since and (self.until - self.since).days > 7:
            y, m = self.since.year, self.since.month
            while (y, m) <= (self.until.year, self.until.month):
                months.append((y, m))
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        rows = [v for y, m in months for v in self._get("/victims/", year=y, month=f"{m:02d}")] + self._get("/victims/recent")
        for v in rows:
            p = self.as_post(v)
            key = (p["group_name"].lower(), p["post_title"].lower(), str(p["discovered"])[:10])
            if not p["post_title"] or not p["group_name"] or key in seen:
                continue
            if self.since and str(p["discovered"])[:10] < self.since.isoformat():
                continue
            seen.add(key)
            yield p

    def fetch_groups(self) -> Iterator[dict]:
        return iter(())
