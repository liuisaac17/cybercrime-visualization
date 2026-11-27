"""Layer 3 for text: group documents about the same event into stories ("threat clusters").

Inputs are every text document: ThreatCluster incident clusters (already one story each, deduplicated across
outlets by ThreatCluster), news articles, research blog posts, social posts and LinkedIn articles from the web
feeds (news.py). A story is what a reader means by "that breach" or "that arrest": the Trezor breach reported by
nine outlets, a Mastodon thread and a vendor write-up is one story with eleven documents.

The method is deterministic and explainable, no model involved:

  1. Each document becomes a set of title words (stop words and generic security words removed, plurals folded),
     plus its strong entities: actors and CVEs the extractor found.
  2. Words are weighted by rarity (IDF over all documents), so "trezor" or "67,000" count for much more than
     "ransomware" or "attack".
  3. Documents are taken in date order. Each is compared with the stories active in the previous WINDOW_DAYS days
     that share a word or an entity with it. Against each of the story's recent members:
       similarity = (weighted Jaccard + weighted overlap) / 2 of the title words, + CVE_BONUS for a shared CVE,
     where overlap divides the shared weight by the smaller title's weight (headlines of one event share its key
     words but word the rest differently). A pair only counts when it shares an ANCHOR: a rare word that is not an
     actor's name or a generic crime word ("trezor", "67,000", "kjell"), or a CVE. So "LockBit hits Ohio hospital"
     and "LockBit hits German hospital" stay two stories. Above THRESHOLD the document joins the best story;
     otherwise it starts a new one.
  4. Two ThreatCluster digests never join each other (ThreatCluster has already decided they are different).

Every story records how it was formed (each member's similarity when it joined), its outlets, source types,
categories (taxonomy.py), actors, CVEs and countries, and a coverage score used to rank stories:

  score = 10 log2(1 + min(outlets, OUTLET_CAP)) + 4 log2(1 + documents) + 3 (source types - 1) + 2 max(category weight)
          + ThreatCluster threat_score / 10
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .models import Actor, Document, Extraction, StoryCluster, StoryMember  # noqa: F401  (re-exported for callers)
from .taxonomy import WEIGHT

TEXT_KINDS = ("incident-report", "news-article", "blog-post", "social-post", "linkedin-post")
# document kind -> source type shown in the dashboard; order = which member's title leads a story
SOURCE_TYPE = {"incident-report": "digest", "news-article": "news", "blog-post": "research",
               "linkedin-post": "linkedin", "social-post": "social"}
TYPE_ORDER = ["digest", "news", "research", "linkedin", "social"]
WINDOW_DAYS = 4
THRESHOLD = 0.36          # tuned on 579 real articles (Nov 2026): 0.33 starts merging different stories
CVE_BONUS = 0.3
# outlets counted in the score: a ThreatCluster digest lists every outlet it grouped (up to 1,400), against a few dozen
# for a story from our own feeds, so uncapped the digests from before Sep 2026 outranked every story since
OUTLET_CAP = 50
# Organisation anchor: the same named organisation in two headlines within ENTITY_DAYS ("FIFA confirms cyberattack..."
# and "FIFA says hackers accessed...") is one event even when the rest of the wording differs. Only names rarer than
# ENTITY_DF of all documents count (Microsoft or Google are in too many headlines to tie two together), never an
# actor's name, and the two must share a crime category.
ENTITY_DF = 0.01
ENTITY_DAYS = 3
ENTITY_BONUS = 0.25
ACTOR_BONUS = 0.05
ANCHOR_DF = 0.004          # an anchor word appears in at most this share of documents (and never more than ...)
ANCHOR_DF_MIN = 6          # ... though always allowed up to this many, so small corpora still cluster
# words too general to tie two headlines to one event, however rare they are in a given corpus
GENERIC = set("""
ransomware ransom malware phishing scam scams fraud breach leak leaks leaked stolen theft attack hackers gang gangs
extortion infostealer stealer botnet trojan backdoor spyware ddos crypto cryptocurrency bitcoin police arrest arrested
charged sentenced indicted takedown seized hospital school university bank government city county council retailer
healthcare customer customers patient patients employee employees record records account accounts email emails
password passwords credential credentials network networks system systems server servers service services website
lawsuit lawsuits class-action settlement attorney attorneys investigate investigates investigating investigation
investigations claim claims alleged allegedly confirm confirms confirmed report reports reported intelligence weekly
roundup round-up recap digest week weeks month months quarter today yesterday tonight
january february march april may june july august september october november december
jan feb mar apr jun jul aug sep sept oct nov dec monday tuesday wednesday thursday friday saturday sunday
face facing probe reveal disclose notify admit warns slam hits after amid over latest update updates
""".split())

STOP = set("""
a about above after again against all also am an and any are as at be been before being below between both but by can
could did do does doing down during each few for from further had has have having he her here hers how i if in into is
it its itself just me more most my new no nor not now of off on once only or other our out over own same she should so
some such than that the their them then there these they this those through to too under until up very was we were what
when where which while who whom why will with would you your amid via after says said say report reports reported
week weeks today latest update updates news how why what new over under against more least first last year years
security cyber cybersecurity attack attacks attacked hackers hacker hack hacked threat threats data breach breaches
target targets targeted targeting warns warn warning alert alerts linked link links group groups campaign campaigns
claims claim claimed hit hits incident incidents firm firms company companies users user customers using use used
million billion major global critical exposes exposed experts researchers research analysis 2024 2025 2026 2027
""".split())


def outlet_key(name: str) -> str:
    """'BleepingComputer', 'Bleepingcomputer', 'bleepingcomputer.com' and 'www.bleepingcomputer.com' are one outlet."""
    k = (name or "").strip().lower()
    k = re.sub(r"^https?://", "", k).split("/")[0]
    k = re.sub(r"^www\.", "", k)
    k = re.sub(r"\.(com|net|org|io|news|media|co|info|eu|gov|co\.uk|com\.au|co\.in|in|de|fr|it|es|nl|ca|uk|au)$", "", k)
    return re.sub(r"[^a-z0-9]+", "", k)


def title_tokens(title: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9][a-z0-9.,'’-]*[a-z0-9]|[a-z0-9]", (title or "").lower()):
        w = w.replace("’", "'").split("'")[0].strip(".,-")
        if len(w) < 3 and not w.isdigit():
            continue
        if w.replace(",", "").replace(".", "").isdigit() and len(w) < 3:
            continue
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 4 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
            w = w[:-1]
        if w in STOP:
            continue
        out.add(w)
    return out


# places and nationalities are names but not organisations: "Japan" or "Iranian" in two headlines doesn't make them
# one event ("Tower Records ... Japan retailer" and "McDonald's Japan data breach" are two)
def _place_words() -> set[str]:
    import json as _json
    from pathlib import Path as _Path
    out = set("""american british chinese russian iranian korean japanese indian german french israeli ukrainian european
              australian canadian brazilian italian spanish dutch swiss turkish mexican saudi emirati polish swedish
              norwegian danish finnish belgian austrian irish scottish welsh english african asian latin western eastern
              northern southern middle north south east west new united states kingdom republic""".split())
    try:
        for c in _json.loads((_Path(__file__).parent / "data" / "countries.json").read_text(encoding="utf-8")):
            for n in [c.get("name") or ""] + list(c.get("alt") or []):
                out |= title_tokens(n)
    except (OSError, ValueError):
        pass
    return out


PLACE_WORDS = _place_words()
# names of platforms and techniques: they say where or how an attack happened, not whom it is about ("GitHub" in a
# 1Password breach and in a malware campaign; "RCE" in three different exploits), so they never tie stories together
NOT_SUBJECTS = set("""rce lpe xss csrf sqli sql ssrf ddos apt rat c2 cve api vpn mfa 2fa otp sms ai ai-assisted ai-powered
    ai-driven ai-generated genai llm third-party zero-day 0-day it ot iot ics scada saas paas iaas pii phi hipaa gdpr
    github gitlab gmail google microsoft windows linux macos android ios apple whatsapp telegram discord slack teams
    outlook office chrome firefox edge npm pypi docker kubernetes aws azure gcp cloudflare facebook meta instagram
    linkedin youtube tiktok openai chatgpt claude gemini copilot bitcoin btc ethereum eth usdt crypto web3 nft dark web
    fbi cisa doj ncsc europol interpol""".split())


def name_tokens(title: str) -> set[str]:
    """Title tokens written as proper names: all capitals (FIFA), capitalised after the first word (Binance), or with
    an inner capital (1Password, ShipMonk). Headline case (Every Word Capitalised) makes this loose, so it is only
    used together with the rarity limit and the date and category checks in cluster()."""
    out = set()
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9.&'’-]*", title or "")
    headline_case = sum(1 for w in words if w[:1].isupper()) > 0.6 * max(1, len(words))
    for i, w in enumerate(words):
        named = (len(w) >= 3 and w.isupper()) or any(c.isupper() for c in w[1:]) or                 (i > 0 and w[:1].isupper() and not headline_case)
        if named:
            out |= title_tokens(w)
    return out - PLACE_WORDS - NOT_SUBJECTS


@dataclass
class _Doc:
    id: int
    kind: str
    date: str
    title: str
    body: str
    key: str
    meta: dict
    toks: set
    actors: Counter
    cves: set
    countries: Counter
    outlet: str = ""         # outlet_key of a web document's outlet ("" for digests)
    ents: set = field(default_factory=set)      # title tokens written as names (FIFA, Binance, 1Password)


@dataclass
class _Story:
    founder: _Doc
    members: list = field(default_factory=list)       # (doc, similarity)
    last: str = ""
    has_digest: bool = False


def _wjaccard(a: set, b: set, idf: dict) -> float:
    if not a or not b:
        return 0.0
    inter = sum(idf.get(w, 1.0) for w in a & b)
    if not inter:
        return 0.0
    return inter / sum(idf.get(w, 1.0) for w in a | b)


def _similar(a: set, b: set, idf: dict, anchors: set) -> float:
    """Title similarity of two documents, 0 unless they share an anchor word."""
    shared = a & b
    if not shared or not (shared & anchors):
        return 0.0
    inter = sum(idf.get(w, 1.0) for w in shared)
    wa, wb = sum(idf.get(w, 1.0) for w in a), sum(idf.get(w, 1.0) for w in b)
    return 0.5 * inter / (wa + wb - inter) + 0.5 * inter / min(wa, wb)


def load_docs(s: Session) -> list[_Doc]:
    ents: dict[int, tuple[Counter, set, Counter]] = defaultdict(lambda: (Counter(), set(), Counter()))
    for doc_id, kind, norm in s.execute(select(Extraction.document_id, Extraction.kind, Extraction.norm)
                                        .where(Extraction.valid.is_(True), Extraction.kind.in_(("actor", "cve", "country")))):
        a, c, k = ents[doc_id]
        if kind == "actor":
            a[norm] += 1
        elif kind == "cve":
            c.add(norm)
        else:
            k[norm] += 1
    docs = []
    for d in s.scalars(select(Document).where(Document.kind.in_(TEXT_KINDS), Document.published.is_not(None))):
        a, c, k = ents.get(d.id, (Counter(), set(), Counter()))
        docs.append(_Doc(d.id, d.kind, d.published, d.title or "", d.body or "", f"{d.source_id}:{d.source_key}", d.meta or {},
                         title_tokens(d.title), a, c, k,
                         outlet_key((d.meta or {}).get("outlet") or "") if d.kind != "incident-report" else "",
                         name_tokens(d.title)))
    # date order; on the same day digests first (they seed stories), then by id for determinism
    docs.sort(key=lambda d: (d.date, TYPE_ORDER.index(SOURCE_TYPE[d.kind]), d.id))
    return docs


def cluster(docs: list[_Doc], actor_words: set[str] = frozenset()) -> list[_Story]:
    n = len(docs) or 1
    df = Counter(w for d in docs for w in d.toks)
    idf = {w: math.log((n + 1) / (c + 1)) + 1 for w, c in df.items()}
    limit = max(ANCHOR_DF_MIN, n * ANCHOR_DF)
    anchors = {w for w, c in df.items() if c <= limit and w not in GENERIC and w not in actor_words and not w.isdigit()}
    common = {w for w, c in df.items() if c > max(50, n * 0.02)}         # too common to find candidates with
    names = {w for w, c in df.items() if c <= max(ANCHOR_DF_MIN, n * ENTITY_DF) and w not in GENERIC
             and w not in actor_words and not w.isdigit()}

    def pair(d: _Doc, m: _Doc) -> float:
        sim = _similar(d.toks, m.toks, idf, anchors)
        shared = d.ents & m.ents & names
        if shared and abs((date.fromisoformat(d.date) - date.fromisoformat(m.date)).days) <= ENTITY_DAYS                 and set(d.meta.get("categories") or ()) & set(m.meta.get("categories") or ()):
            # the same rare organisation, the same crime, within days: one event, whatever the rest of the wording
            sim = max(_similar(d.toks, m.toks, idf, anchors | shared) + ENTITY_BONUS, THRESHOLD)
        return sim
    stories: list[_Story] = []
    by_word: dict[str, list[int]] = defaultdict(list)
    by_cve: dict[str, list[int]] = defaultdict(list)
    for d in docs:
        floor = (date.fromisoformat(d.date) - timedelta(days=WINDOW_DAYS)).isoformat()
        cand = set()
        for w in d.toks - common:
            cand.update(by_word.get(w, ()))
        for c in d.cves:
            cand.update(by_cve.get(c, ()))
        best, best_sim = None, 0.0
        is_digest = d.kind == "incident-report"
        for i in cand:
            st = stories[i]
            if st.last < floor or (is_digest and st.has_digest):
                continue
            # one outlet doesn't corroborate itself: its own headline template ("X Data Breach? Attorneys
            # Investigate...") would otherwise chain unrelated stories together
            others = [m for m, _ in st.members[-12:] if not (d.outlet and m.outlet == d.outlet)]
            if not others:
                continue
            sim = max(pair(d, m) for m in others)
            mcves = set().union(*(m.cves for m, _ in st.members[-12:]))
            if d.cves & mcves:
                sim = max(sim, _wjaccard(d.toks, st.members[0][0].toks, idf)) + CVE_BONUS
            if not sim:
                continue
            if d.actors and set(d.actors) & set().union(*(set(m.actors) for m, _ in st.members[-12:])):
                sim += ACTOR_BONUS
            if sim > best_sim or (sim == best_sim and best is not None and i < best):
                best, best_sim = i, sim
        if best is not None and best_sim >= THRESHOLD:
            st = stories[best]
            st.members.append((d, round(min(best_sim, 1.0), 3)))
            st.last = max(st.last, d.date)
            st.has_digest |= is_digest
            idx = best
        else:
            st = _Story(founder=d, members=[(d, 1.0)], last=d.date, has_digest=is_digest)
            stories.append(st)
            idx = len(stories) - 1
        for w in d.toks - common:
            if not by_word[w] or by_word[w][-1] != idx:
                by_word[w].append(idx)
        for c in d.cves:
            if not by_cve[c] or by_cve[c][-1] != idx:
                by_cve[c].append(idx)
    return stories


def summarize(st: _Story) -> dict:
    docs = [m for m, _ in st.members]
    lead = min(docs, key=lambda d: (TYPE_ORDER.index(SOURCE_TYPE[d.kind]), d.date, d.id))
    kinds = Counter(SOURCE_TYPE[d.kind] for d in docs)
    outlets, okeys = [], set()
    for d in docs:
        for o in ([d.meta.get("outlet")] if d.kind != "incident-report" else []) + list(d.meta.get("outlets") or []):
            k = outlet_key(o)
            if k and k not in okeys:
                okeys.add(k)
                outlets.append(o)
    cats = Counter()
    prim = Counter()
    for d in docs:
        for i, c in enumerate(d.meta.get("categories") or []):
            cats[c] += 1
            if i == 0:
                prim[c] += 1
    crime_prim = [c for c, _ in prim.most_common() if c not in ("exploitation", "state-linked")]
    actors = Counter()
    cves = Counter()
    countries = Counter()
    for d in docs:
        actors.update(sorted(set(d.actors)))       # sorted: equal counts keep the same order on every run
        cves.update(sorted(d.cves))                 # (a set's order changes with Python's hash seed)
        countries.update(sorted(set(d.countries)))
    threat = max((d.meta.get("threat_score") or 0) for d in docs)
    score = (10 * math.log2(1 + min(len(outlets), OUTLET_CAP)) + 4 * math.log2(1 + len(docs)) + 3 * (len(kinds) - 1)
             + 2 * max((WEIGHT.get(c, 1) for c in cats), default=0) + threat / 10)
    sid = "story:" + hashlib.sha1(f"{st.founder.kind}|{st.founder.key}".encode()).hexdigest()[:12]
    summary = lead.body if lead.kind == "incident-report" else (lead.body or "")[:700]
    return {"id": sid, "title": lead.title[:500], "summary": summary or None, "first_seen": min(d.date for d in docs),
            "last_seen": max([d.date for d in docs] + [d.meta.get("last_reported") or d.date for d in docs if d.kind == "incident-report"]),
            "docs": len(docs), "outlets": len(outlets), "score": round(score, 2), "lead_doc_id": lead.id,
            "primary": (crime_prim or [c for c, _ in prim.most_common()] or [None])[0],
            "kinds": dict(kinds), "categories": [c for c, _ in cats.most_common()], "actors": [a for a, _ in actors.most_common(12)],
            "cves": [c for c, _ in cves.most_common(12)], "countries": [c for c, _ in countries.most_common(12)],
            "outlet_names": outlets[:300]}


def rebuild(s: Session) -> dict:
    """Recompute every story from the stored documents and replace the two story tables in one transaction."""
    docs = load_docs(s)
    actor_words = set()
    for name, aliases in s.execute(select(Actor.name, Actor.aliases)):
        for n in [name] + list(aliases or []):
            actor_words |= title_tokens(n)
    stories = cluster(docs, actor_words)
    rows, members = [], []
    seen = set()
    for st in stories:
        r = summarize(st)
        while r["id"] in seen:                       # astronomically unlikely, but ids are a primary key
            r["id"] = r["id"][:-1] + "x"
        seen.add(r["id"])
        rows.append(r)
        members += [{"document_id": d.id, "story_id": r["id"], "similarity": sim} for d, sim in st.members]
    s.execute(delete(StoryMember))
    s.execute(delete(StoryCluster))
    s.bulk_insert_mappings(StoryCluster, rows)
    s.bulk_insert_mappings(StoryMember, members)
    s.commit()
    multi = [r for r in rows if r["docs"] > 1]
    return {"documents": len(docs), "stories": len(rows), "multi_document_stories": len(multi),
            "largest": max((r["docs"] for r in rows), default=0),
            "by_type": dict(Counter(SOURCE_TYPE[d.kind] for d in docs))}
