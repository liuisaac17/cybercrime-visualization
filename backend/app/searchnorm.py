"""Postel's law for the search box: be liberal in what you accept.

Analysts paste what they have: a defanged URL from a report (hxxps://evil[.]example[.]com), a defanged address
(user[at]acme[.]com), a CVE id typed with spaces or underscores (cve 2024 3400), text copied from a PDF with smart quotes.
normalize_query() turns each into the plain form the data uses, so the reader does not have to re-fang or re-format first.
Nothing is guessed that could change the meaning of an ordinary query:

* only BRACKETED defang forms change: [at] (at) {at} [@] become "@", [dot] (dot) {dot} [.] become "."; a bare " at " or
  " dot " is never touched ("look at example.com" stays as typed);
* a Bitcoin or Ethereum address, or a file hash, is returned exactly as typed (only trimmed).
"""
from __future__ import annotations

import re
import unicodedata

_QUOTES = {"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
           "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"'}
_QUOTE_RE = re.compile("[" + "".join(_QUOTES) + "]")

# values that must never be touched: BTC (legacy, P2SH, bech32), ETH, and MD5 / SHA-1 / SHA-256 hashes
_VERBATIM = re.compile(r"^(?:(?:bc1|[13])[a-zA-Z0-9]{25,62}|0x[a-fA-F0-9]{40}|[a-fA-F0-9]{32}|[a-fA-F0-9]{40}|[a-fA-F0-9]{64})$")

_CVE = re.compile(r"\bcve[\s_\-‐-―]*?(\d{4})[\s_\-‐-―]*(\d{4,7})\b", re.I)


def normalize_query(q: str) -> str:
    """The query in the plain form the data uses. Idempotent: normalize_query(normalize_query(x)) == normalize_query(x)."""
    t = unicodedata.normalize("NFKC", q or "").strip()
    if _VERBATIM.match(t):
        return t
    t = _QUOTE_RE.sub(lambda m: _QUOTES[m.group(0)], t)
    t = re.sub(r"\s+", " ", t)
    # defanged indicators
    t = re.sub(r"\bhxxp(s?)\b", lambda m: "https" if m.group(1) else "http", t, flags=re.I)
    t = re.sub(r"\[\s*://\s*\]|\[\s*:\s*//\s*\]", "://", t)
    t = re.sub(r"[\[({]\s*\.\s*[\])}]", ".", t)
    t = re.sub(r"\[\s*:\s*\]", ":", t)
    t = re.sub(r"\s*[\[({]\s*(?:@|at)\s*[\])}]\s*", "@", t, flags=re.I)      # only bracketed forms: [at] (at) {at} [@]
    t = re.sub(r"\s*[\[({]\s*dot\s*[\])}]\s*", ".", t, flags=re.I)           # [dot] (dot) {dot}
    # CVE ids in any spacing, case or separator
    t = _CVE.sub(lambda m: f"CVE-{m.group(1)}-{m.group(2)}", t)
    return t.strip()


# ---------------------------------------------------------------- matching keys and ranking (v21)
_STRIP = re.compile(r"[\s.\-_\u00a0]+")


def match_key(text: str) -> str:
    """The form two names are compared in: lower case with spaces, dots, hyphens and underscores removed, so
    "lockbit3" matches "LockBit 3.0", "lock bit" matches "LockBit" and "Wolters  Kluwer" (two spaces) matches
    "wolters kluwer". Letters and digits are kept as they are."""
    return _STRIP.sub("", unicodedata.normalize("NFKC", text or "").lower())


# match tiers, best first
EXACT, ALIAS, PREFIX, ALIAS_PREFIX, CONTAINS, ALIAS_CONTAINS = range(6)


def match_tier(qk: str, label: str, aliases=()) -> int | None:
    """How well a name (and its aliases) matches the query key `qk` (match_key of the query): an exact name, an exact alias,
    a name that starts with it, an alias that starts with it, a name that contains it, an alias that contains it; None if none."""
    if not qk:
        return None
    k = match_key(label)
    if k == qk:
        return EXACT
    aks = [match_key(a) for a in aliases if isinstance(a, str)]
    if qk in aks:
        return ALIAS
    if k.startswith(qk):
        return PREFIX
    if any(a.startswith(qk) for a in aks):
        return ALIAS_PREFIX
    if qk in k:
        return CONTAINS
    if any(qk in a for a in aks):
        return ALIAS_CONTAINS
    return None


# what a result is worth when two match equally well: the things people look for first
KIND_RANK = {"actor": 0, "group": 1, "malware": 2, "cve": 3, "tool": 4, "wallet": 5, "indicator": 6, "technique": 7,
             "country": 8, "sector": 9, "victim": 10, "report": 11}


def _band(t: int) -> int:
    return 0 if t in (EXACT, ALIAS) else 1 if t in (PREFIX, ALIAS_PREFIX) else 2


BAND_NAME = ("exact", "prefix", "contains")


def rank_entities(qk: str, nodes: list[dict], limit: int = 30) -> list[dict]:
    """Order graph nodes for the header search: exact name or alias first, then prefix matches, then the rest; within a
    band actors before groups before malware ... (KIND_RANK), then the shorter name. Nodes that do not match are dropped.
    Each result gets `match`: "exact" | "prefix" | "contains"."""
    scored = []
    for n in nodes:
        al = (n.get("props") or {}).get("aliases") or []
        t = match_tier(qk, n.get("label") or "", al if isinstance(al, (list, tuple)) else [])
        if t is not None:
            scored.append((t, n))
    scored.sort(key=lambda x: (_band(x[0]), KIND_RANK.get(x[1].get("kind"), 12), x[0], len(x[1].get("label") or ""), x[1].get("id") or ""))
    return [{**n, "match": BAND_NAME[_band(t)]} for t, n in scored[:limit]]


def rank_claims(qk: str, rows: list[tuple]) -> list[tuple]:
    """rows: (date, title_key, org_key, payload). Claims whose victim name matches the query key: an exact name first,
    then names that start with it, then names that contain it; newest first within a band. Returns the payloads."""
    scored = []
    for date, tk, ok, payload in rows:
        if tk == qk or ok == qk:
            band = 0
        elif tk.startswith(qk) or ok.startswith(qk):
            band = 1
        elif qk in tk or qk in ok:
            band = 2
        else:
            continue
        scored.append((band, date or "", payload))
    scored.sort(key=lambda x: x[1], reverse=True)          # newest first ...
    scored.sort(key=lambda x: x[0])                        # ... then by band (the sort is stable)
    return [p for _, _, p in scored]
