"""Postel's law for the search box: app/searchnorm.normalize_query, and /api/search + /api/normalize using it."""
from __future__ import annotations

import pytest

from app.searchnorm import normalize_query as n


@pytest.mark.parametrize("raw, want", [
    ("hxxp://example[.]com", "http://example.com"),
    ("hxxps://evil[.]example[.]com/a", "https://evil.example.com/a"),
    ("HXXPS://Evil(.)Example{.}com", "https://Evil.Example.com"),
    ("example[.]com[:]8080", "example.com:8080"),
    ("hxxp[:]//a[.]b", "http://a.b"),
    ("abuse[@]example[.]com", "abuse@example.com"),
    ("user[at]acme[.]com", "user@acme.com"),
    ("acme[dot]com", "acme.com"),
    ("user (at) acme (dot) com", "user@acme.com"),
    ("user {AT} acme{dot}com", "user@acme.com"),
])
def test_defanged_indicators_are_refanged(raw, want):
    assert n(raw) == want


@pytest.mark.parametrize("raw", ["cve 2024 3400", "CVE_2024_3400", "cve20243400", "Cve-2024-3400", "CVE 2024-3400",
                                 "cve–2024–3400", "  cve   2024   3400 ", "ｃｖｅ-2024-3400"])
def test_cve_ids_in_any_form(raw):
    assert n(raw) == "CVE-2024-3400"


def test_cve_with_a_longer_serial_and_inside_text():
    assert n("cve_2021_44228") == "CVE-2021-44228"
    assert n("exploit for cve 2023 0669 now") == "exploit for CVE-2023-0669 now"


def test_nfkc_whitespace_and_smart_quotes():
    assert n("  two   spaces\t here ") == "two spaces here"
    assert n("“LockBit” it’s") == '"LockBit" it\'s'
    assert n("ＬｏｃｋＢｉｔ") == "LockBit"      # full-width letters


@pytest.mark.parametrize("raw", [
    "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa",                       # bitcoin, legacy
    "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq",               # bitcoin, bech32
    "0x" + "ab12" * 10,                                         # ethereum
    "d41d8cd98f00b204e9800998ecf8427e",                         # md5
    "da39a3ee5e6b4b0d3255bfef95601890afd80709",                 # sha-1
    "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",   # sha-256
])
def test_addresses_and_hashes_are_untouched(raw):
    assert n(raw) == raw
    assert n(f"  {raw}  ") == raw                                 # only trimmed


@pytest.mark.parametrize("raw", ["LockBit", "Black Basta", "Black dot Basta", "look at example.com", "acme dot com", "user at acme.com", "ransomware at scale",
                                 "http://example.com", "CVE-2024-3400"])
def test_plain_queries_do_not_change(raw):
    assert n(raw) == raw


@pytest.mark.parametrize("raw", ["hxxp://example[.]com", "cve 2024 3400", "user (at) acme (dot) com", "  x  y ", "‘a’"])
def test_idempotent(raw):
    assert n(n(raw)) == n(raw)


def test_endpoints_use_it(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app import api
    c = TestClient(api.app)
    r = c.get("/api/normalize", params={"q": "cve 2024 3400"})
    assert r.status_code == 200 and r.json() == {"q": "cve 2024 3400", "normalized": "CVE-2024-3400", "changed": True}
    r = c.get("/api/normalize", params={"q": "LockBit"})
    assert r.json()["changed"] is False and r.json()["normalized"] == "LockBit"
    assert c.get("/api/normalize", params={"q": "look at example.com"}).json()["changed"] is False
