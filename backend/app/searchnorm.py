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
