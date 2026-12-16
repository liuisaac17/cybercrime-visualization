"""v21 search: names compared with spaces, dots, hyphens and underscores removed; exact names and aliases first, then prefix
matches; victim names typed in full find their claims (searchnorm.match_key / rank_entities / rank_claims, and /api/search)."""
from __future__ import annotations

from pathlib import Path

import pytest

from app.searchnorm import match_key, match_tier, rank_claims, rank_entities, EXACT, ALIAS, PREFIX, ALIAS_PREFIX, CONTAINS

BUNDLED = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"


@pytest.mark.parametrize("a, b", [("lockbit30", "LockBit 3.0"), ("lock bit", "LockBit"), ("LOCK-BIT_3.0", "lockbit 3.0"),
                                  ("Wolters  Kluwer", "wolters kluwer"), ("Wolters\u00a0Kluwer", "Wolters Kluwer"),
                                  ("CVE-2024-3400", "cve 2024 3400"), ("a.b.c", "abc")])
def test_match_key_ignores_spacing_and_punctuation(a, b):
    assert match_key(a) == match_key(b)


def test_match_key_keeps_letters_and_digits():
    assert match_key("LockBit 3.0") == "lockbit30"
    assert match_key("AT&T (USA)") == "at&t(usa)"          # only space, dot, hyphen and underscore are dropped
    assert match_key("") == "" and match_key(None) == ""


def test_match_tiers():
    k = match_key
    assert match_tier(k("lockbit"), "LockBit") == EXACT
    assert match_tier(k("agenda"), "Qilin", ["Agenda", "Qilin RaaS"]) == ALIAS
    assert match_tier(k("lockbit3"), "LockBit 3.0") == PREFIX
    assert match_tier(k("qilin r"), "Qilin", ["Qilin RaaS"]) == ALIAS_PREFIX
    assert match_tier(k("bit"), "LockBit") == CONTAINS
    assert match_tier(k("zzz"), "LockBit") is None
    assert match_tier("", "LockBit") is None


def _n(kind, label, aliases=None, id_=None):
    return {"id": id_ or f"{kind}:{label}", "kind": kind, "label": label, "props": {"aliases": aliases} if aliases else {}}


def test_exact_before_prefix_before_contains_and_news_posts_last():
    nodes = [_n("report", "Qilin ransomware targets a hospital"), _n("victim", "Feel Four (QILIN Attack)"),
             _n("actor", "qilinsecurotrop"), _n("actor", "Qilin", ["Agenda"]), _n("malware", "Qilin Locker")]
    out = rank_entities(match_key("qilin"), nodes)
    labels = [n["label"] for n in out]
    assert labels[0] == "Qilin" and out[0]["match"] == "exact"
    assert labels.index("qilinsecurotrop") < labels.index("Feel Four (QILIN Attack)")      # prefix before contains
    assert [n["match"] for n in out if n["label"] == "Qilin Locker"] == ["prefix"]
    assert out[-1]["kind"] == "victim" or out[-1]["kind"] == "report"


def test_an_alias_is_an_exact_match_and_beats_a_name_that_merely_contains_it():
    nodes = [_n("victim", "Executive Agenda"), _n("actor", "Qilin", ["Agenda", "Qilin RaaS"])]
    out = rank_entities(match_key("agenda"), nodes)
    assert out[0]["label"] == "Qilin" and out[0]["match"] == "exact"


def test_lockbit3_finds_lockbit_30():
    out = rank_entities(match_key("lockbit3"), [_n("actor", "LockBit 3.0"), _n("actor", "LockBit"), _n("actor", "Conti")])
    assert [n["label"] for n in out] == ["LockBit 3.0"]


def test_actor_ranks_before_cve_and_wallet_when_equally_exact():
    out = rank_entities("x", [_n("wallet", "x"), _n("cve", "x"), _n("actor", "x")])
    assert [n["kind"] for n in out] == ["actor", "cve", "wallet"]


def test_claims_exact_then_prefix_then_contains_newest_first():
    rows = [("2026-01-01", match_key("Acme Holdings"), "acmeholdings", "prefix-old"),
            ("2026-03-01", match_key("Acme Holdings"), "acmeholdings", "prefix-new"),
            ("2026-02-01", match_key("Big Acme"), "bigacme", "contains"),
            ("2025-01-01", match_key("ACME"), "acme", "exact"),
            ("2026-02-02", match_key("Other"), "other", "no")]
    assert rank_claims(match_key("acme"), rows) == ["exact", "prefix-new", "prefix-old", "contains"]


def test_claims_match_the_organisation_id_when_the_title_is_a_domain_or_differs():
    rows = [("2026-01-01", match_key("wolterskluwer.com"), "wolterskluwer", "x")]
    assert rank_claims(match_key("Wolters Kluwer"), rows) == ["x"]


# ---------------------------------------------------------------- /api/search on the bundled database
@pytest.fixture(scope="module")
def client():
    if not BUNDLED.exists() or BUNDLED.stat().st_size < 10_000:
        pytest.skip("db/cti.sqlite not available")
    from fastapi.testclient import TestClient
    from app import api
    return TestClient(api.app)


def _get(client, q):
    r = client.get("/api/search", params={"q": q})
    assert r.status_code == 200, r.text
    return r.json()


def test_search_exact_actor_first(client):
    out = _get(client, "qilin")["entities"]
    assert out[0]["label"] == "Qilin" and out[0]["match"] == "exact"
    assert all(e["kind"] not in ("victim", "report") for e in out[:2])


def test_search_lockbit3_and_spaced_lock_bit(client):
    assert _get(client, "lockbit3")["entities"][0]["label"] == "LockBit 3.0"
    first = _get(client, "lock bit")["entities"][0]
    assert first["label"] == "LockBit" and first["match"] == "exact"


def test_search_alias_finds_its_actor(client):
    assert _get(client, "agenda")["entities"][0]["label"] == "Qilin"


def test_search_cve_in_any_form(client):
    e = _get(client, "cve 2024 3400")["entities"]
    assert e and e[0]["label"] == "CVE-2024-3400"


def test_search_victim_typed_in_full_returns_its_claims(client):
    d = _get(client, "Wolters Kluwer")
    assert d["claims_total"] >= 1 and any(c["victim"] == "Wolters Kluwer" for c in d["claims"])
    # the same victim without the space, and with the spacing the leak site used (a double space)
    assert _get(client, "wolterskluwer")["claims_total"] >= 1
    d2 = _get(client, "Allanasons Ltd")
    assert any("Allanasons" in c["victim"] for c in d2["claims"])


def test_search_claims_newest_first_within_a_band(client):
    d = _get(client, "qilin")
    bands = []
    for c in d["claims"]:
        k = match_key(c["victim"])
        bands.append(0 if k == "qilin" else 1 if k.startswith("qilin") else 2)
    assert bands == sorted(bands)


def test_search_still_reports_what_it_searched_for(client):
    assert _get(client, "cve 2024 3400")["normalized"] == "CVE-2024-3400"
    assert "normalized" not in _get(client, "lockbit")


def test_search_with_only_punctuation_is_empty_not_an_error(client):
    d = _get(client, "..")
    assert d["entities"] == [] and d["claims"] == []
