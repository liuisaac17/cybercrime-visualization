"""Make the database a public, read-only copy of the dashboard runs on (PUBLIC_MODE=1, docs/public-hosting.md).

  python scripts/build_public.py --out DIR                  write DIR/cti-public.sqlite and DIR/MANIFEST.json
  python scripts/build_public.py --out DIR --sign KEYFILE   ... and sign the manifest (ssh-keygen asks the passphrase)
  python scripts/build_public.py --out DIR --db FILE        from another database than db/cti.sqlite

The source database is only read. Starting from the same snapshot publish_db.py makes (no watchlist, no error texts, no
data whose terms forbid republishing), the public copy also loses:
  - the raw records and working tables (ingest runs, outboxes),
  - the descriptions the gangs wrote about their victims,
  - web articles and posts beyond their first 600 characters,
  - every dark-web (.onion) address and Telegram link: a public page must not point anyone to a leak site or a gang,
  - the names in e-mail addresses that gangs put in their posts' titles ("j.smith@acme.com.ost" is one person's mailbox).
The build stops, and leaves no database behind, if an address or a secret is still found afterwards.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "backend"))
import publish_db  # noqa: E402
from app.public import BUILD_FORMAT  # noqa: E402
from app.stix_layer import _content_hash, pack, unpack  # noqa: E402

NAME, MANIFEST, NAMESPACE = "cti-public.sqlite", "MANIFEST.json", "cybercrime-dashboard"
EMPTIED = ("raw_records", "ingest_runs", "graph_outbox", "search_outbox")
WEB_SOURCES = ("web-news", "web-research", "web-social", "web-linkedin")
WEB_LIMIT = 600                                     # what the STIX layer already keeps of a web article
REMOVED = "[address removed]"

# The part before the "@" of an address in the title of a leak-site post
MAIL = re.compile(r"([\w.+-]+)(@[a-z0-9-]+(?:\.[a-z0-9-]+)+)", re.I)

# A Telegram link, or a .onion address with whatever leads to it and follows it: scheme, subdomains, port, path. Written plainly or
# "defanged" (hxxp, [.]onion). 16 or 56 base32 characters are real addresses; anything longer than 16 is taken too.
_DOT = r"(?:\.|\[\.\]|\(\.\)|\{\.\}|\[dot\])"
ONION = re.compile(
    r"(?:(?:h(?:tt|xx)ps?|ftp|tcp)(?:://|\[://\]|\[:\]//))?(?:[^\s/\"'<>\\@]{1,100}@)?"
    rf"(?:[a-z0-9_-]{{1,63}}{_DOT})*[a-z2-7]{{16,}}{_DOT}onion"
    r"(?::\d{1,5})?(?:[/?#](?:[^\s\"'<>\\]*[^\s\"'<>\\.,;:!?)\]])?)?"
    rf"|(?<![\w.@-])(?:h(?:tt|xx)ps?(?:://|\[://\]|\[:\]//))?(?:www\.)?t(?:elegram)?{_DOT}(?:me|dog)/[\w+/@-]+", re.I)


def has_onion(text: str) -> bool:
    low = text.lower()
    return ("onion" in low or "me/" in low or "dog/" in low) and bool(ONION.search(text))


def _walk(value):
    """ONION removed from every string (and dictionary key) of a JSON value."""
    if isinstance(value, str):
        return ONION.sub(REMOVED, value) if has_onion(value) else value
    if isinstance(value, list):
        return [_walk(v) for v in value]
    if isinstance(value, dict):
        return {_walk(k): _walk(v) for k, v in value.items()}
    return value


def clean_text(text: str) -> str:
    """A stored text column without addresses. JSON is taken apart first: in its encoded form a "\\n" before an address
    would be read as part of it and the JSON broken."""
    if text[:1] in "[{":
        try:
            return json.dumps(_walk(json.loads(text)))
        except ValueError:
            pass
    return _walk(text)


def tables(c: sqlite3.Connection) -> list[str]:
    return [r[0] for r in c.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite_%'")]


def columns(c: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in c.execute(f'pragma table_info("{table}")')]


def key_columns(c: sqlite3.Connection, table: str) -> set[str]:
    """Columns that identify a row or point at another: rows holding an address there are deleted, not rewritten."""
    keys = {r[1] for r in c.execute(f'pragma table_info("{table}")') if r[5]}
    for index in c.execute(f'pragma index_list("{table}")').fetchall():
        if index[2]:                                                    # unique
            keys |= {r[2] for r in c.execute(f'pragma index_info("{index[1]}")')}
    return keys | {"kg_edges": {"src", "dst"}}.get(table, set())


def onion_rows(c: sqlite3.Connection, table: str, column: str) -> list[tuple[int, str]]:
    rows = c.execute(f'select rowid, "{column}" from "{table}" where typeof("{column}") = \'text\' '
                     f'and ("{column}" like \'%onion%\' or "{column}" like \'%me/%\' or "{column}" like \'%dog/%\')').fetchall()
    return [(i, v) for i, v in rows if has_onion(v)]


# ------------------------------------------------------------------ documents: offsets move with the text
def _cut(text: str, limit: int = WEB_LIMIT) -> str:
    """The first `limit` characters, ending at a word end."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    if not text[limit].isspace() and len(head.split()) > 1:
        head = head.rsplit(None, 1)[0]
    return head.rstrip()


def _move_extractions(c, doc_id: int, spans: list[tuple[int, int]], end_of_text: int) -> int:
    """Extraction offsets count from the start of "title\\nbody". Shift them past the addresses that were replaced;
    drop those that overlapped one, hold one, or now point beyond the text."""
    gone = 0
    for eid, value, norm, start, end in c.execute(
            'select id, value, norm, start, "end" from extractions where document_id = ?', (doc_id,)).fetchall():
        shift = sum(len(REMOVED) - (b - a) for a, b in spans if b <= start)
        if has_onion(value) or has_onion(norm) or any(a < end and start < b for a, b in spans) or end + shift > end_of_text:
            c.execute("delete from extractions where id = ?", (eid,))
            gone += 1
        elif shift:
            c.execute('update extractions set start = ?, "end" = ? where id = ?', (start + shift, end + shift, eid))
    return gone


def clean_documents(c: sqlite3.Connection, count: dict) -> None:
    web = {r[0] for r in c.execute(f"select id from sources where name in ({','.join('?' * len(WEB_SOURCES))})", WEB_SOURCES)}
    for doc_id, source, title, body in c.execute("select id, source_id, title, body from documents").fetchall():
        title, body = title or "", body or ""
        spans = [m.span() for m in ONION.finditer(f"{title}\n{body}")] if has_onion(f"{title}\n{body}") else []
        new_title, new_body = ONION.sub(REMOVED, title), ONION.sub(REMOVED, body)
        if source in web and len(new_body) > WEB_LIMIT:
            new_body = _cut(new_body)
            count["web texts cut to 600 characters"] += 1
        if (new_title, new_body) == (title, body):
            continue
        c.execute("update documents set title = ?, body = ? where id = ?", (new_title, new_body or None, doc_id))
        count["extractions dropped"] += _move_extractions(c, doc_id, spans, len(new_title) + 1 + len(new_body))
    for story, summary in c.execute("select s.id, s.summary from story_clusters s join documents d on d.id = s.lead_doc_id "
                                    f"where d.source_id in ({','.join('?' * len(web)) or 'null'}) and length(s.summary) > ?",
                                    (*web, WEB_LIMIT)).fetchall():
        c.execute("update story_clusters set summary = ? where id = ?", (_cut(summary), story))


# ------------------------------------------------------------------ rows whose keys hold an address
def delete_keyed(c: sqlite3.Connection, count: dict) -> set[str]:
    """Delete graph nodes (with their edges), indicators and any other row that is identified by an address. Returns the
    STIX ids of the indicators that went."""
    stix = set()
    nodes = {v for _, v in onion_rows(c, "kg_nodes", "id")}
    for i in range(0, len(nodes), 500):
        chunk = list(nodes)[i:i + 500]
        marks = ",".join("?" * len(chunk))
        count["graph edges removed"] += c.execute(f"delete from kg_edges where src in ({marks}) or dst in ({marks})",
                                                  chunk * 2).rowcount
        count["graph nodes removed"] += c.execute(f"delete from kg_nodes where id in ({marks})", chunk).rowcount
    for rowid, _ in onion_rows(c, "indicators", "value"):
        stix.add(c.execute("select stix_id from indicators where rowid = ?", (rowid,)).fetchone()[0])
        count["indicators removed"] += c.execute("delete from indicators where rowid = ?", (rowid,)).rowcount
    stix = {s for s in stix if not c.execute("select 1 from indicators where stix_id = ?", (s,)).fetchone()}
    dependants = {"actor_records": [("actor_facts", "record_id")], "reports": [("indicators", "report_id")],
                  "documents": [("extractions", "document_id"), ("story_members", "document_id")],
                  "victims": [("sightings", "victim_id"), ("crime_org_matches", "victim_id")]}
    for table in tables(c):
        if table == "stix_objects":
            continue
        for column in sorted(key_columns(c, table) & set(columns(c, table))):
            for rowid, _ in onion_rows(c, table, column):
                for child, ref in dependants.get(table, []):
                    c.execute(f"delete from {child} where {ref} = (select id from {table} where rowid = ?)", (rowid,))
                count["other rows removed (address in a key)"] += c.execute(f'delete from "{table}" where rowid = ?',
                                                                           (rowid,)).rowcount
    return stix


# ------------------------------------------------------------------ STIX
def _refs(obj: dict) -> set[str]:
    out = set()
    for k, v in obj.items():
        if k.endswith("_ref") and isinstance(v, str):
            out.add(v)
        elif k.endswith("_refs") and isinstance(v, list):
            out.update(x for x in v if isinstance(x, str))
    return out


def _is_address_object(obj: dict) -> bool:
    """An indicator or observable that IS an address: nothing is left of it once the address is gone."""
    return obj.get("type") in ("indicator", "url", "domain-name") and has_onion(f"{obj.get('pattern', '')} {obj.get('value', '')}")


def clean_stix(c: sqlite3.Connection, removed: set[str], count: dict) -> None:
    dirty, refs = {}, {}                          # id -> object that holds an address; id -> what it points at
    for oid, body in c.execute("select id, body from stix_objects"):
        obj = unpack(body)
        if has_onion(json.dumps(obj)):
            dirty[oid] = obj
            if _is_address_object(obj):
                removed.add(oid)
        if found := _refs(obj):
            refs[oid] = found
    # what points at a removed object goes too; a list of references only loses the entry, unless none is left
    changed, todo = {}, set(removed)
    while todo:
        hit = [oid for oid, found in refs.items() if oid not in removed and found & todo]
        todo = set()
        for oid in hit:
            obj = changed.get(oid) or dirty.get(oid) \
                or unpack(c.execute("select body from stix_objects where id = ?", (oid,)).fetchone()[0])
            lost = False
            for k, v in list(obj.items()):
                if k.endswith("_ref") and v in removed:
                    lost = True
                elif k.endswith("_refs") and isinstance(v, list) and removed.intersection(v):
                    obj[k] = [x for x in v if x not in removed]
                    lost = lost or not obj[k]
            changed[oid] = obj
            if lost:
                removed.add(oid)
                todo.add(oid)
    for oid, obj in {**dirty, **changed}.items():
        if oid in removed:
            continue
        obj = _walk(obj)
        c.execute("update stix_objects set body = ?, sha256 = ? where id = ?", (pack(obj), _content_hash(obj), oid))
        count["STIX objects rewritten"] += 1
    for oid in removed:
        count["STIX objects removed"] += c.execute("delete from stix_objects where id = ?", (oid,)).rowcount
        c.execute("delete from stix_members where object_id = ?", (oid,))
        for node, ids in c.execute("select id, stix_ids from kg_nodes where stix_ids like ?", (f"%{oid}%",)).fetchall():
            c.execute("update kg_nodes set stix_ids = ? where id = ?",
                      (json.dumps([x for x in json.loads(ids) if x != oid]), node))


# ------------------------------------------------------------------ the whole cleaning
def rewrite_texts(c: sqlite3.Connection, count: dict) -> None:
    for table in tables(c):
        for column in columns(c, table):
            for rowid, value in onion_rows(c, table, column):
                c.execute(f'update "{table}" set "{column}" = ? where rowid = ?', (clean_text(value), rowid))
                count["texts with an address rewritten"] += 1


def named_mailboxes(c: sqlite3.Connection) -> set[str]:
    """E-mail addresses in the titles of leak-site posts, lower case. The titles name files ("j.smith@acme.com.ost"), so
    the address without the file's extension counts too."""
    found = {"".join(m).lower() for (t,) in c.execute("select title from victims where title like '%@%'")
             for m in MAIL.findall(t or "")}
    return found | {re.sub(r"\.(?:ost|pst|eml|msg|mbox|zip|rar|7z|txt)$", "", a) for a in found}


def hide_mailboxes(c: sqlite3.Connection, count: dict) -> None:
    """The name before the "@" becomes asterisks wherever such an address is stored. The organisation stays, and so does
    the length of the text: extraction offsets stay right."""
    found = named_mailboxes(c)
    if not found:
        return
    rx = re.compile("|".join(re.escape(a) for a in sorted(found, key=len, reverse=True)), re.I)

    def hide(text: str) -> str:
        return rx.sub(lambda m: "*" * m[0].index("@") + m[0][m[0].index("@"):], text)
    for table in tables(c):
        for column in columns(c, table):
            for rowid, value in c.execute(f'select rowid, "{column}" from "{table}" where typeof("{column}") = \'text\' '
                                          f'and "{column}" like \'%@%\'').fetchall():
                if (new := hide(value)) != value:
                    c.execute(f'update "{table}" set "{column}" = ? where rowid = ?', (new, rowid))
                    count["texts with a person's mailbox hidden"] += 1
    for oid, body in c.execute("select id, body from stix_objects").fetchall():
        text = json.dumps(unpack(body))
        if "@" in text and (new := hide(text)) != text:
            obj = json.loads(new)
            c.execute("update stix_objects set body = ?, sha256 = ? where id = ?", (pack(obj), _content_hash(obj), oid))
            count["STIX objects rewritten"] += 1


def strip_run_errors(c: sqlite3.Connection) -> None:
    from app.public import without_errors
    for rowid, stats in c.execute("select rowid, stats from pipeline_runs where stats is not null").fetchall():
        c.execute("update pipeline_runs set stats = ? where rowid = ?", (json.dumps(without_errors(json.loads(stats))), rowid))


def leftovers(c: sqlite3.Connection) -> list[str]:
    """Every text column and every unpacked STIX body that still holds an address."""
    found = [f"{t}.{col}" for t in tables(c) for col in columns(c, t) if onion_rows(c, t, col)]
    if any(has_onion(json.dumps(unpack(b))) for (b,) in c.execute("select body from stix_objects")):
        found.append("stix_objects.body")
    if named_mailboxes(c):
        found.append("victims.title (a person's mailbox)")
    return found


def clean(c: sqlite3.Connection) -> dict:
    count = dict.fromkeys(
        [f"{t} rows removed" for t in EMPTIED] +
        ["victim descriptions removed", "web texts cut to 600 characters", "extractions dropped", "graph nodes removed",
         "graph edges removed", "indicators removed", "other rows removed (address in a key)", "STIX objects removed",
         "STIX objects rewritten", "texts with an address rewritten", "texts with a person's mailbox hidden"], 0)
    for table in EMPTIED:
        if table in tables(c):
            count[f"{table} rows removed"] = c.execute(f"delete from {table}").rowcount
    count["victim descriptions removed"] = c.execute("update victims set description = null "
                                                     "where description is not null").rowcount
    strip_run_errors(c)
    clean_documents(c, count)
    clean_stix(c, delete_keyed(c, count), count)
    rewrite_texts(c, count)
    hide_mailboxes(c, count)
    return count


def build(source: Path, out: Path) -> dict:
    if not source.is_file():
        sys.exit(f"no database at {source}")
    out.mkdir(parents=True, exist_ok=True)
    final, work = out / NAME, out / ("building-" + NAME)
    # nothing of an earlier build survives a build that stops: an old signature must not sit beside new files
    for f in (final, work, out / MANIFEST, out / (MANIFEST + ".sig")):
        if f.resolve() == source.resolve():
            sys.exit("--out would overwrite the source database")
        f.unlink(missing_ok=True)
    try:
        c = publish_db.snapshot(source, work)
        try:
            count = clean(c)
            claims = c.execute("select count(distinct coalesce(claim_id, -id)) from victims").fetchone()[0]
            built = datetime.now(timezone.utc).isoformat(timespec="seconds")
            c.execute("drop table if exists public_build")
            c.execute("create table public_build(format integer not null, built text not null, source_claims integer)")
            c.execute("insert into public_build values (?, ?, ?)", (BUILD_FORMAT, built, claims))
            c.commit()
            c.execute("pragma journal_mode=delete")
            c.execute("vacuum")
            if c.execute("pragma quick_check").fetchone()[0] != "ok":
                sys.exit("the database fails SQLite's integrity check; nothing was built")
            if found := leftovers(c):
                sys.exit(f"addresses are still there ({', '.join(found)}); nothing was built")
        finally:
            c.close()
        publish_db.check_for_secrets(work)
        work.replace(final)
    finally:
        work.unlink(missing_ok=True)
    manifest = {"name": NAME, "size": final.stat().st_size, "sha256": publish_db.sha256(final), "built": built,
                "claims": claims}
    (out / MANIFEST).write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    for what, n in count.items():
        print(f"  {what}: {n:,}")
    return manifest


def sign(manifest: Path, key: Path) -> None:
    """ssh-keygen writes MANIFEST.json.sig and asks for the key's passphrase itself; this script never sees it."""
    try:
        code = subprocess.run(["ssh-keygen", "-Y", "sign", "-f", str(key), "-n", NAMESPACE, str(manifest)]).returncode
    except OSError:
        code = 1
    if code:
        Path(str(manifest) + ".sig").unlink(missing_ok=True)
        sys.exit("could not sign the manifest (is ssh-keygen installed, and the key file right?); the build is UNSIGNED")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, type=Path, help="folder for the database and its manifest")
    ap.add_argument("--sign", type=Path, metavar="KEYFILE", help="your private signing key (docs/public-hosting.md)")
    ap.add_argument("--db", type=Path, default=publish_db.DB, help="source database (default: db/cti.sqlite)")
    a = ap.parse_args(argv)
    if a.out.resolve() == (ROOT / "db").resolve():
        sys.exit("--out must not be the db folder")
    if a.sign and not a.sign.is_file():
        sys.exit(f"no key file at {a.sign}")
    started = time.monotonic()
    m = build(a.db, a.out)
    if a.sign:
        sign(a.out / MANIFEST, a.sign)
    print(f"built {a.out / NAME}: {m['size'] / 1e6:.0f} MB, {m['claims']:,} claims, {time.monotonic() - started:.0f} s, "
          + ("signed" if a.sign else "NOT SIGNED (a server that verifies will refuse it)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
