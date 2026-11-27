"""Layer 3a: entity resolution. Decides which records from different sources are the same thing,
and records every decision (method, confidence 0-100, evidence) in er_links.

Actors   leak-site slugs + ATT&CK groups/software + MISP families + matrix profiles + names in text
         -> one canonical actor per ransomware operation. Union-find over shared names/aliases, with
         guards: two different leak sites tracked by the same source are never merged, two ATT&CK
         groups are never merged, and weak evidence (names in news tags) can join a cluster but not
         bridge two clusters.
Claims   the same victim posted by the same actor, seen by different crawlers on different days.
Orgs     the same organisation claimed by different actors.
Wallets / indicators: the same address or value reported by several sources.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .models import (Actor, ActorFact, ActorRecord, Document, ErLink, Group, Indicator, Report, Sighting, Source,
                     Victim, Wallet)

STRIP_SUFFIX = ("ransomware", "ransom", "group", "gang", "team", "leaks", "blog", "operation", "operators")
STRONG_KINDS = ("leak-site", "attack-group", "attack-malware", "misp-family", "matrix-profile")


def ascii_lower(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()


def compact(name: str) -> str:
    s = ascii_lower(name)
    s = re.sub(r"(\d)\.0\b", r"\1", s)               # "LockBit 3.0" -> "lockbit 3"
    s = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", s)       # "Cl0p" -> "clop"
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9]", "", s)


def stripped(name: str) -> str:
    s = re.sub(r"(\d)\.0\b", r"\1", ascii_lower(name))
    s = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", s)
    words = re.findall(r"[a-z0-9]+", s)
    if words and words[0] == "the":
        words = words[1:]
    while len(words) > 1 and words[-1] in STRIP_SUFFIX:
        words = words[:-1]
    return "".join(words)


def name_keys(name: str) -> set[str]:
    """Keys under which two names count as the same. Short stripped keys ('inc', 'ra') are too
    ambiguous to use, so they are dropped."""
    c, st = compact(name), stripped(name)
    keys = {c} if len(c) >= 2 else set()
    if st and st != c and len(st) >= 4:
        keys.add(st)
    return keys


def lookup_keys(name: str) -> list[str]:
    """Candidate keys for matching a free-text name against known actors, longest first:
    'INC Ransom gang' -> incransomgang, incransom, inc. Used only to ATTACH a name to an actor
    that already exists, never to merge two actors."""
    s = re.sub(r"(\d)\.0\b", r"\1", ascii_lower(name))
    s = re.sub(r"(?<=[a-z])0(?=[a-z])", "o", s)
    words = re.findall(r"[a-z0-9]+", s)
    if words and words[0] == "the" and len(words) > 1:
        words = words[1:]
    out = []
    for i in range(len(words), 0, -1):
        k = "".join(words[:i])
        if len(k) >= 3 and k not in out:
            out.append(k)
    return out


class UF:
    def __init__(self):
        self.p: dict[int, int] = {}

    def find(self, x: int) -> int:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: int, b: int) -> None:
        self.p[self.find(a)] = self.find(b)


@dataclass
class ActorResolution:
    actor_of_record: dict[int, str] = field(default_factory=dict)
    actor_of_key: dict[str, str] = field(default_factory=dict)       # name key -> actor id (gazetteer)
    actors: dict[str, dict] = field(default_factory=dict)
    links: list[dict] = field(default_factory=list)
    review: list[dict] = field(default_factory=list)
    unresolved_mentions: list[str] = field(default_factory=list)


def _actor_kind(recs: list[ActorRecord]) -> str:
    kinds = {r.record_kind for r in recs}
    if kinds & {"leak-site", "misp-family"}:
        return "ransomware"
    # ATT&CK software counts as ransomware only when its description says it IS ransomware
    # ("LockBit 3.0 is a ransomware...", "Akira ransomware is..."), not when it merely delivers it.
    is_rw = re.compile(r"\b(is|was|are)\s+(a|an)\s+(\S+\s+){0,3}?ransomware\b|^\S+(\s+\S+){0,2}\s+ransomware\b", re.I)
    if any(r.record_kind == "attack-malware" and is_rw.search(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", (r.description or ""))[:300])
           for r in recs):
        return "ransomware"
    if "matrix-profile" in kinds and "attack-group" not in kinds:
        return "ransomware"
    if "attack-group" in kinds:
        return "threat-group"
    return "malware"


def resolve_actors(s: Session, mentions: dict[str, set[str]] | None = None) -> ActorResolution:
    """mentions: surface name -> set of document keys where a source tagged/our extractor found it."""
    src_name = dict(s.execute(select(Source.id, Source.name)).all())
    recs = list(s.scalars(select(ActorRecord).where(ActorRecord.record_kind.in_(STRONG_KINDS)).order_by(ActorRecord.id)))
    by_id = {r.id: r for r in recs}
    victims_per_slug = Counter({slug: n for slug, n in s.execute(
        select(Group.slug, func.count(Victim.id)).join(Victim, Victim.group_id == Group.id).group_by(Group.slug)).all()})

    uf = UF()
    links: list[dict] = []
    res = ActorResolution()

    # constraints: a cluster may hold at most one leak site per source, and at most one ATT&CK group
    members_leak: dict[int, set] = defaultdict(set)    # root -> {(source_id, compact slug)}
    members_attack: dict[int, set] = defaultdict(set)  # root -> {attack group ids}
    for r in recs:
        root = uf.find(r.id)
        if r.record_kind == "leak-site":
            members_leak[root].add((r.source_id, compact(r.source_key)))
        if r.record_kind == "attack-group":
            members_attack[root].add(r.source_key)

    def try_union(a: int, b: int, method: str, conf: int, evidence: str) -> bool:
        ra, rb = uf.find(a), uf.find(b)
        if ra == rb:
            return True
        la, lb = members_leak[ra], members_leak[rb]
        srcs_a = {x[0] for x in la}
        clash = [x for x in lb if x[0] in srcs_a and x not in la]
        if clash or (members_attack[ra] and members_attack[rb] and members_attack[ra] != members_attack[rb]):
            res.review.append({"a": by_id[a].name, "b": by_id[b].name, "method": method,
                               "why_blocked": "would merge two different leak sites from one source" if clash
                               else "would merge two different ATT&CK groups"})
            return False
        uf.union(a, b)
        nr = uf.find(a)
        members_leak[nr] = la | lb
        members_attack[nr] = members_attack[ra] | members_attack[rb]
        links.append({"kind": "actor", "a": f"rec:{a}", "b": f"rec:{b}",
                      "a_label": f"{by_id[a].name} ({src_name[by_id[a].source_id]})",
                      "b_label": f"{by_id[b].name} ({src_name[by_id[b].source_id]})",
                      "method": method, "confidence": conf, "evidence": evidence})
        return True

    # 1) names and source-listed aliases -> keys
    key_index: dict[str, list[tuple[int, str]]] = defaultdict(list)   # key -> [(record id, how)]
    for r in recs:
        base = r.source_key if r.record_kind == "leak-site" else r.name
        for k in name_keys(base):
            key_index[k].append((r.id, "name"))
        if r.record_kind != "leak-site" and base != r.name:
            for k in name_keys(r.name):
                key_index[k].append((r.id, "name"))
        for al in r.aliases or []:
            for k in name_keys(al):
                key_index[k].append((r.id, f"alias '{al}'"))
    # deterministic order: strongest evidence first (exact names before aliases), then by key
    for k in sorted(key_index, key=lambda k: (-max(len(k), 1), k)):
        rows = key_index[k]
        uniq = {}
        for rid, how in rows:
            uniq.setdefault(rid, how)
        ids = sorted(uniq)
        if len(ids) < 2:
            continue
        anchor = ids[0]
        for other in ids[1:]:
            ha, hb = uniq[anchor], uniq[other]
            ka, kb = by_id[anchor].record_kind, by_id[other].record_kind
            if ka == kb == "leak-site":
                method, conf = "same-leak-site-name", 95
            elif ha == hb == "name":
                method, conf = "same-name", 90 if len(k) >= 4 else 80
            else:
                lister = by_id[anchor] if ha != "name" else by_id[other]
                method, conf = f"alias:{src_name[lister.source_id]}", 85
            if len(k) < 4 and not (ka == kb == "leak-site"):
                continue                                   # too short to trust across source types
            try_union(anchor, other, method, conf,
                      f"both resolve to name key '{k}' ({by_id[anchor].name}: {ha}; {by_id[other].name}: {hb})")

    # 2) ATT&CK: a group that uses software sharing its name is that software's operator
    for f in s.scalars(select(ActorFact).where(ActorFact.fact == "malware")):
        g = by_id.get(f.record_id)
        m = next((r for r in recs if r.record_kind == "attack-malware" and r.source_key == f.value), None)
        if g and m and stripped(g.name) and stripped(g.name) == stripped(m.name):
            try_union(g.id, m.id, "attack-namesake", 85,
                      f"ATT&CK: {g.name} ({g.source_key}) uses {m.name} ({m.source_key}); same name")

    # clusters -> actors
    clusters: dict[int, list[ActorRecord]] = defaultdict(list)
    for r in recs:
        clusters[uf.find(r.id)].append(r)

    def pick_id(members: list[ActorRecord]) -> str:
        leaks = sorted({r.source_key for r in members if r.record_kind == "leak-site"},
                       key=lambda sl: (-victims_per_slug.get(sl, 0), sl))
        if leaks:
            return f"actor:{leaks[0]}"
        for kind in ("attack-malware", "attack-group", "matrix-profile", "misp-family"):
            xs = sorted([r for r in members if r.record_kind == kind], key=lambda r: r.source_key)
            if xs:
                key = xs[0].source_key if kind.startswith("attack") else compact(xs[0].name)
                return f"actor:{kind.split('-')[0]}-{key.lower()}"
        return f"actor:rec-{members[0].id}"

    def pick_name(members: list[ActorRecord]) -> str:
        for kind in ("attack-group", "attack-malware", "matrix-profile"):
            xs = [r for r in members if r.record_kind == kind]
            if xs:
                return sorted(xs, key=lambda r: (len(r.name), r.name))[0].name
        mi = [r for r in members if r.record_kind == "misp-family" and r.name != r.name.lower()]
        if mi:
            return sorted(mi, key=lambda r: (len(r.name), r.name))[0].name
        first = min(members, key=lambda r: r.id)
        return first.source_key if first.record_kind == "leak-site" else first.name

    keep_misp_only = set()
    misp_wallet_names = {w.family_raw for w in s.scalars(select(Wallet).where(Wallet.family_raw.is_not(None)))}
    for root, members in clusters.items():
        kinds = {r.record_kind for r in members}
        if kinds == {"misp-family"} and not ({r.name for r in members} & misp_wallet_names):
            continue                           # legacy family with nothing else attached: not an actor node
        aid = pick_id(members)
        if aid in res.actors:                  # extremely unlikely id clash: disambiguate
            aid = f"{aid}-{root}"
        names = sorted({r.name for r in members} | {a for r in members for a in (r.aliases or [])}
                       | {r.source_key for r in members if r.record_kind == "leak-site"}, key=lambda x: (x.lower(), x))
        review = None
        leak_keys = {compact(r.source_key) for r in members if r.record_kind == "leak-site"}
        if len(leak_keys) > 1:
            review = f"one actor, {len(leak_keys)} leak-site names: {', '.join(sorted(leak_keys))}"
        res.actors[aid] = {"id": aid, "name": pick_name(members), "kind": _actor_kind(members), "aliases": names,
                           "records": [r.id for r in members], "review": review}
        for r in members:
            res.actor_of_record[r.id] = aid
            for k in name_keys(r.source_key if r.record_kind == "leak-site" else r.name):
                res.actor_of_key.setdefault(k, aid)
            for al in r.aliases or []:
                for k in name_keys(al):
                    res.actor_of_key.setdefault(k, aid)

    # 3) weak evidence: names other sources use in text. Join one actor; never bridge two.
    for name, docs in sorted((mentions or {}).items()):
        parts = [p.strip() for p in re.split(r"[/(),]| aka | a\.k\.a\. ", name) if p.strip()]
        hits = set()
        for p in parts:
            k = next((k for k in lookup_keys(p) if k in res.actor_of_key), None)
            if k:
                hits.add(res.actor_of_key[k])
        if len(hits) == 1:
            aid = hits.pop()
            for k in name_keys(name):
                res.actor_of_key.setdefault(k, aid)
            if name not in res.actors[aid]["aliases"]:
                res.actors[aid]["aliases"].append(name)
            links.append({"kind": "actor-mention", "a": f"mention:{name}", "b": aid, "a_label": name,
                          "b_label": res.actors[aid]["name"], "method": "mention-name", "confidence": 70,
                          "evidence": f"name used in {len(docs)} incident report(s); matches {res.actors[aid]['name']}"})
        elif len(hits) > 1:
            res.review.append({"a": name, "b": ", ".join(sorted(res.actors[h]["name"] for h in hits)),
                               "method": "mention-name", "why_blocked": "a name in reports points at two different actors"})
        else:
            res.unresolved_mentions.append(name)

    # 4) variants: lockbit2 / lockbit3 / lockbit5 share a family name but are separate leak sites
    fam = defaultdict(list)
    for aid, a in res.actors.items():          # by name, not id: ATT&CK ids (attack-s0606) end in digits too
        name = compact(a["name"])          # lockbit30, lockbit5, lockbit3fs, babuk2 -> lockbit / babuk
        m = re.match(r"([a-z]{4,}?)(?:v|version)?\d", name)
        if a["kind"] == "ransomware" and m:
            fam[m.group(1)].append(aid)
    for base, ids in fam.items():
        # the family-level actor: id or display name is the bare family name (e.g. "LockBit" from the matrices)
        roots = sorted(x for x, a in res.actors.items() if x not in ids and a["kind"] in ("ransomware", "malware")
                       and (x.split(":", 1)[1] == base or compact(a["name"]) == base))
        group = ids + roots
        if len(group) < 2:
            continue
        for aid in group:
            res.actors[aid]["family"] = base
        if roots:                              # lockbit5 -> "LockBit 5", babuk2 -> "Babuk 2" (display only)
            for x in ids:
                m = re.fullmatch(re.escape(base) + r"(\d+)", res.actors[x]["name"])
                if m:
                    res.actors[x]["name"] = f"{res.actors[roots[0]]['name']} {m.group(1)}"
        anchor = roots[0] if roots else sorted(group)[0]      # variants hang off the family-level actor when there is one
        for x in sorted(g for g in group if g != anchor):
            links.append({"kind": "actor-variant", "a": anchor, "b": x, "a_label": res.actors[anchor]["name"],
                          "b_label": res.actors[x]["name"], "method": "name-version", "confidence": 50,
                          "evidence": f"same name with a version number ('{base}'); kept as separate actors"})
    for a in res.actors.values():
        if a["name"] == a["name"].lower():
            cased = [x for x in a["aliases"] if x != x.lower() and compact(x) in (compact(a["name"]),)]
            longer = [x for x in a["aliases"] if x != x.lower() and stripped(x) == stripped(a["name"]) and " " in x]
            pick = sorted(cased, key=lambda x: (len(x), x)) or sorted(longer, key=lambda x: (len(x), x))
            if pick:
                a["name"] = pick[0]
    res.links = links
    return res


def save_actors(s: Session, res: ActorResolution) -> None:
    s.execute(delete(Actor))
    s.execute(delete(ErLink).where(ErLink.kind.in_(("actor", "actor-mention", "actor-variant"))))
    for a in res.actors.values():
        s.add(Actor(id=a["id"], name=a["name"], kind=a["kind"], aliases=a["aliases"][:60], family=a.get("family"),
                    review=a.get("review")))
    s.execute(update(ActorRecord).values(actor_id=None))
    for rid, aid in res.actor_of_record.items():
        s.execute(update(ActorRecord).where(ActorRecord.id == rid).values(actor_id=aid))
    for l in res.links:
        s.add(ErLink(**l))
    s.commit()


# ------------------------------------------------------------------ victims: claims and organisations
GENERIC_ORG = {"unknown", "company", "test", "group", "hospital", "school", "university", "municipality", "city",
               "bank", "government", "ministry", "clinic", "lawfirm", "data", "leak", "private", "confidential",
               "update", "new", "anonymous", "hidden", "redacted", "victim", "client", "customer"}
SECOND_LEVEL = {"co", "com", "net", "org", "gov", "edu", "ac", "or", "ne", "go", "gob", "nic"}


def domain_label(domain: str) -> str:
    parts = domain.lower().split(".")
    if len(parts) >= 3 and parts[-2] in SECOND_LEVEL:
        return parts[-3]
    return parts[-2] if len(parts) >= 2 else parts[0]


def org_compact(norm_title: str, kind: str) -> str | None:
    if kind == "domain":
        return compact(domain_label(norm_title))
    if kind in ("headline", "ip", "other"):
        return None
    c = compact(norm_title)
    if len(c) < 5 or c in GENERIC_ORG or re.fullmatch(r"company\d*", c):
        return None
    return c


def resolve_victims(s: Session, window_days: int = 14) -> dict:
    """Assigns victims.actor_id, claim_id (same claim across crawlers) and org_key (same organisation)."""
    actor_of_slug = {r.source_key: r.actor_id for r in s.scalars(select(ActorRecord).where(ActorRecord.record_kind == "leak-site"))}
    src_of_victim: dict[int, set[int]] = defaultdict(set)
    for vid, sid in s.execute(select(Sighting.victim_id, Sighting.source_id)):
        src_of_victim[vid].add(sid)
    src_name = dict(s.execute(select(Source.id, Source.name)).all())
    rows = s.execute(select(Victim.id, Group.slug, Victim.norm_title, Victim.title_kind, Victim.discovered, Victim.title)
                     .join(Group, Group.id == Victim.group_id)).all()
    s.execute(delete(ErLink).where(ErLink.kind.in_(("claim", "org"))))

    by_key: dict[tuple[str, str], list] = defaultdict(list)
    for vid, slug, norm, kind, disc, title in rows:
        aid = actor_of_slug.get(slug) or f"actor:{slug}"
        oc = org_compact(norm, kind)
        by_key[(aid, oc or f"#{vid}")].append((disc, vid, kind, title, norm))
    claim_of: dict[int, int] = {}
    actor_of: dict[int, str] = {}
    org_of: dict[int, str | None] = {}
    links = []
    n_cross = n_dom = 0
    for (aid, oc), items in by_key.items():
        items.sort(key=lambda x: (x[0].replace(tzinfo=None), x[1]))
        start = None
        cid = None
        for disc, vid, kind, title, norm in items:
            d = disc.replace(tzinfo=None)
            if start is None or d - start > timedelta(days=window_days):
                start, cid, first = d, vid, (vid, kind, title, d)
            else:
                fv, fk, ft, fd = first
                cross = src_of_victim[vid] != src_of_victim[fv]
                method = "domain-label" if (kind == "domain") != (fk == "domain") else "same-name-window"
                dd = abs((d - fd).days)
                conf = (75 if method == "domain-label" else (95 if dd <= 3 else 85))
                links.append({"kind": "claim", "a": f"victim:{fv}", "b": f"victim:{vid}", "a_label": ft, "b_label": title,
                              "method": method + ("-cross-source" if cross else ""), "confidence": conf,
                              "evidence": f"same actor, {'domain label matches name' if method == 'domain-label' else 'same normalized name'}"
                              f", {dd} day(s) apart; seen by {', '.join(sorted(src_name[x] for x in src_of_victim[fv]))} / "
                              f"{', '.join(sorted(src_name[x] for x in src_of_victim[vid]))}"})
                n_cross += cross
                n_dom += method == "domain-label"
            claim_of[vid] = cid
            actor_of[vid] = aid
            org_of[vid] = None if oc.startswith("#") else oc
    # organisations claimed by more than one actor
    actors_of_org: dict[str, set[str]] = defaultdict(set)
    first_claim: dict[tuple[str, str], tuple[int, str]] = {}
    for (aid, oc), items in by_key.items():
        if oc.startswith("#"):
            continue
        actors_of_org[oc].add(aid)
        first_claim.setdefault((oc, aid), (items[0][1], items[0][3]))
    multi = 0
    for oc, aids in actors_of_org.items():
        if len(aids) < 2:
            continue
        multi += 1
        ordered = sorted(aids)
        a0 = first_claim[(oc, ordered[0])]
        for other in ordered[1:]:
            b0 = first_claim[(oc, other)]
            links.append({"kind": "org", "a": f"victim:{a0[0]}", "b": f"victim:{b0[0]}", "a_label": a0[1], "b_label": b0[1],
                          "method": "same-org-name", "confidence": 70,
                          "evidence": f"organisation name '{oc}' claimed by {len(aids)} actors"})
    s.bulk_update_mappings(Victim, [{"id": vid, "claim_id": claim_of[vid], "actor_id": actor_of[vid],
                                     "org_key": (f"org:{org_of[vid]}" if org_of[vid] else None)} for vid in claim_of])
    s.bulk_insert_mappings(ErLink, links)
    s.commit()
    provisional = ensure_actors(s)
    claims = len(set(claim_of.values()))
    return {"victim_rows": len(claim_of), "claims": claims, "merged_rows": len(claim_of) - claims,
            "cross_source_merges": n_cross, "domain_label_merges": n_dom, "orgs_claimed_by_2plus_actors": multi,
            "provisional_actors": provisional}


def ensure_actors(s: Session) -> int:
    """Every actor a claim points at must exist. A leak site with no actor record gets the fallback id actor:<slug> in
    resolve_victims, and save_actors deletes the provisional actor the live refresh made for it, so its claims would
    point at nothing: the group shows as 'actor:<slug>' and its page answers 404. Give each such id a provisional actor
    named after the leak site, as the live refresh does. Returns how many were created."""
    known = set(s.scalars(select(Actor.id)))
    missing: dict[str, str] = {}
    for aid, name in s.execute(select(Victim.actor_id, Group.display_name).join(Group, Group.id == Victim.group_id)
                               .where(Victim.actor_id.is_not(None)).distinct()):
        if aid not in known:
            missing.setdefault(aid, name or aid.removeprefix("actor:"))
    for aid, name in missing.items():
        slug = aid.removeprefix("actor:")
        s.add(Actor(id=aid, name=name, kind="ransomware", aliases=sorted({slug, name}), family=None,
                    review="leak site with no actor record from any source; named after the site until a source describes it"))
    if missing:
        s.commit()
    return len(missing)


def resolve_wallets_indicators(s: Session, actor_of_key: dict[str, str]) -> dict:
    s.execute(delete(ErLink).where(ErLink.kind.in_(("wallet", "indicator"))))
    n_w = 0
    for w in s.scalars(select(Wallet)):
        aid = None
        if w.family_raw:
            for k in name_keys(w.family_raw):
                if k in actor_of_key:
                    aid = actor_of_key[k]
                    break
        w.actor_id = aid
        n_w += aid is not None
    # same address reported by several sources
    by_addr = defaultdict(list)
    for w in s.scalars(select(Wallet)):
        by_addr[(w.chain, w.address)].append(w)
    links = []
    for (chain, addr), ws in by_addr.items():
        for w in ws[1:]:
            links.append({"kind": "wallet", "a": f"wallet:{ws[0].id}", "b": f"wallet:{w.id}", "a_label": addr, "b_label": addr,
                          "method": "same-address", "confidence": 100, "evidence": f"{chain} address listed by two sources"})
    by_val = defaultdict(set)
    for t, v, rid in s.execute(select(Indicator.type, Indicator.value, Report.stix_id).join(Report, Report.id == Indicator.report_id)):
        by_val[(t, v)].add(rid)
    for (t, v), rids in by_val.items():
        if len(rids) > 1:
            r = sorted(rids)
            links.append({"kind": "indicator", "a": f"report:{r[0]}", "b": f"report:{r[1]}", "a_label": v[:120], "b_label": v[:120],
                          "method": "same-value", "confidence": 100, "evidence": f"{t} appears in {len(rids)} reports"})
    s.bulk_insert_mappings(ErLink, links)
    s.commit()
    return {"wallets_attributed": n_w, "shared_indicators": sum(1 for r in by_val.values() if len(r) > 1)}
