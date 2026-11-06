"""Source adapters. Each yields raw dicts in the source's own shape; normalize.py
maps them onto the canonical model. Adding a source = adding one class here."""
from __future__ import annotations

import json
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
                 client: httpx.Client | None = None):
        self.since, self.until, self.window = since, until or date.today(), window_days
        self.client = client or httpx.Client(base_url=self.info.base_url, timeout=60,
                                             headers={"User-Agent": "cti-dashboard-research/0.1"})

    def fetch_posts(self) -> Iterator[dict]:
        start = self.since
        while start <= self.until:
            end = min(start + timedelta(days=self.window - 1), self.until)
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
        yield from json.loads(self.posts_path.read_text())

    def fetch_groups(self) -> Iterator[dict]:
        if self.groups_path:
            yield from json.loads(self.groups_path.read_text())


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
