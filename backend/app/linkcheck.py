"""Check every link the dashboard shows: do the pages exist?

  python -m app.linkcheck                         every link in the database (resumes where the last run stopped)
  python -m app.linkcheck --site threatcluster.io one site
  python -m app.linkcheck --sample 20             at most 20 links per site (a quick survey)
  python -m app.linkcheck --recheck               ignore earlier results and check again

The links come from the data: ThreatCluster story pages, news and blog articles from the feeds, malware reports,
ATT&CK pages, the references in the tool and vulnerability matrices, source homepages. Each distinct URL is fetched
once (GET, redirects followed) and classified:

  ok            the page answered 2xx and does not say "not found"
  not-found     404/410, or a 200 page whose title or heading says "not found" / "page doesn't exist" (a soft 404)
  blocked       401/403/429 or a challenge page: the site refuses automated checks; a person may still open it
  error         5xx, timeout, DNS or TLS failure
  needs-browser a ThreatCluster page that answered but whose HTML doesn't contain the story's title (the page may be
                filled in by JavaScript): open it in a browser to be sure

Results go to the link_checks table (the dashboard can use them) and to a CSV report in db/. One request at a time per
site, with a pause between them, so a full run of a large site takes a while; it resumes after an interruption.
"""
from __future__ import annotations

import argparse
import csv
import html
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy import DateTime, Integer, String, Text, create_engine, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import safefetch
from .config import settings
from .models import ActorFact, ActorRecord, Base, Document, Report, Source

UA = ("Mozilla/5.0 (compatible; cybercrime-dashboard-linkcheck/1.0; checks that links shown in a local dashboard "
      "still resolve)")
NOT_FOUND = re.compile(r"\b(404|not found|page (?:does not|doesn't|could not be) (?:exist|found)|no longer available|"
                       r"page you (?:are|were) looking for)\b", re.I)
MAX_BYTES = 2_000_000            # of a page's decoded body: far more than the 400,000 characters looked at
CHALLENGE = re.compile(r"(just a moment|attention required|cf-chl|captcha|are you a robot|access denied)", re.I)


class LinkCheck(Base):
    __tablename__ = "link_checks"
    url: Mapped[str] = mapped_column(String(2048), primary_key=True)
    site: Mapped[str] = mapped_column(String(255), index=True)
    verdict: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[int | None] = mapped_column(Integer)
    final_url: Mapped[str | None] = mapped_column(String(2048))
    detail: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def collect(s: Session) -> dict[str, dict]:
    """url -> {site, used_in: Counter, expect: a title the page should show (ThreatCluster stories)}"""
    links: dict[str, dict] = {}

    def add(url, where, expect=None):
        if not url or not str(url).startswith(("http://", "https://")):
            return
        e = links.setdefault(url, {"site": (urlsplit(url).hostname or "").lower(), "used_in": Counter(), "expect": expect})
        e["used_in"][where] += 1
    for kind, url, title in s.execute(select(Document.kind, Document.url, Document.title)):
        add(url, f"document ({kind})", title if kind == "incident-report" else None)
    for (url,) in s.execute(select(Report.url)):
        add(url, "malware report")
    for (url,) in s.execute(select(ActorRecord.url)):
        add(url, "actor source record")
    for (url,) in s.execute(select(ActorFact.ref_url)):
        add(url, "actor fact reference")
    for (url,) in s.execute(select(Source.base_url)):
        add(url, "source homepage")
    from .queries import EVENTS
    for e in EVENTS:
        add(e["url"], "reference event")
    return links


def _title(text: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    return html.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""


def _headings(text: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", h)) for h in re.findall(r"<h1[^>]*>(.*?)</h1>", text, re.I | re.S))


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def check_one(client: httpx.Client, url: str, expect: str | None) -> dict:
    try:
        with client.stream("GET", url) as r:           # streamed: a compression bomb is never unpacked whole
            html_page = r.status_code < 400 and "html" in r.headers.get("content-type", "")
            body = safefetch.read_capped(r, MAX_BYTES) if html_page else b""
    except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
        return {"verdict": "error", "status": None, "final_url": None, "detail": f"{e.__class__.__name__}: {str(e)[:200]}"}
    final = str(r.url) if str(r.url) != url else None
    code = r.status_code
    if code in (404, 410):
        return {"verdict": "not-found", "status": code, "final_url": final, "detail": f"HTTP {code}"}
    if code in (401, 403, 429, 999):                    # 999: LinkedIn's answer to automated requests
        return {"verdict": "blocked", "status": code, "final_url": final, "detail": f"HTTP {code}: refuses automated checks"}
    if code >= 400:
        return {"verdict": "error", "status": code, "final_url": final, "detail": f"HTTP {code}"}
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype:
        return {"verdict": "ok", "status": code, "final_url": final, "detail": ctype.split(";")[0] or None}
    try:
        text = body.decode(r.charset_encoding or "utf-8", errors="replace")[:400_000]
    except LookupError:                                  # a charset Python doesn't know
        text = body.decode("utf-8", errors="replace")[:400_000]
    title, heads = _title(text), _headings(text)
    if CHALLENGE.search(title) or (len(text) < 20_000 and CHALLENGE.search(text[:5000])):
        return {"verdict": "blocked", "status": code, "final_url": final, "detail": f"challenge page: {title[:120]}"}
    if NOT_FOUND.search(title) or NOT_FOUND.search(heads):
        return {"verdict": "not-found", "status": code, "final_url": final, "detail": f"soft 404: {(title or heads)[:160]}"}
    if expect:                                           # a ThreatCluster story: does the page show it?
        words = [w for w in _norm(expect).split() if len(w) > 3][:6]
        page = _norm(re.sub(r"<[^>]+>", " ", text))
        if words and sum(w in page for w in words) < max(2, len(words) // 2):
            return {"verdict": "needs-browser", "status": code, "final_url": final,
                    "detail": f"answered, but the HTML doesn't contain the story's title (title: {title[:100]!r})"}
    return {"verdict": "ok", "status": code, "final_url": final, "detail": title[:160] or None}


def run(s: Session, site: str | None = None, sample: int | None = None, recheck: bool = False, delay: float = 0.5,
        workers: int = 8, report: Path | None = None, progress=print) -> dict:
    Base.metadata.create_all(s.get_bind(), tables=[LinkCheck.__table__])
    links = collect(s)
    done = {} if recheck else {c.url: c for c in s.scalars(select(LinkCheck))}
    by_site: dict[str, list[str]] = defaultdict(list)
    for url, e in sorted(links.items()):
        if (site and e["site"] != site and not e["site"].endswith("." + site)) or url in done:
            continue
        by_site[e["site"]].append(url)
    if sample:
        by_site = {k: v[:sample] for k, v in by_site.items()}
    todo = sum(len(v) for v in by_site.values())
    progress(f"{len(links)} distinct links in the data; {len(done)} already checked; checking {todo} on {len(by_site)} sites")
    results: dict[str, dict] = {}
    lock = threading.Lock()
    counter = Counter()

    def per_site(host: str, urls: list[str]):
        with safefetch.client(timeout=25, headers={"User-Agent": UA, "Accept": "text/html,*/*;q=0.8"}) as c:
            for url in urls:
                res = check_one(c, url, links[url]["expect"])
                with lock:
                    results[url] = res
                    counter[res["verdict"]] += 1
                    n = sum(counter.values())
                    if n % 100 == 0:
                        progress(f"  {n}/{todo} checked: " + ", ".join(f"{k} {v}" for k, v in counter.most_common()))
                time.sleep(delay)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for host, urls in by_site.items():
            pool.submit(per_site, host, urls)
    now = datetime.now(timezone.utc)
    for url, r in results.items():
        s.merge(LinkCheck(url=url[:2048], site=links[url]["site"], verdict=r["verdict"], status=r["status"],
                          final_url=(r["final_url"] or None) and r["final_url"][:2048], detail=r["detail"], checked_at=now))
    s.commit()
    rows = list(s.scalars(select(LinkCheck)))
    summary = defaultdict(Counter)
    for c in rows:
        if c.url in links:
            summary[c.site][c.verdict] += 1
    report = report or (Path(settings.refresh_status_path).parent / "link-report.csv")
    with open(report, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["verdict", "site", "url", "http_status", "final_url", "detail", "used_in", "checked_at"])
        for c in sorted(rows, key=lambda c: (c.verdict != "not-found", c.site, c.url)):
            if c.url in links:
                w.writerow([c.verdict, c.site, c.url, c.status, c.final_url, c.detail,
                            "; ".join(f"{k} x{v}" for k, v in links[c.url]["used_in"].items()), c.checked_at.isoformat(timespec="seconds")])
    return {"links": len(links), "checked_now": len(results), "report": str(report),
            "by_site": {k: dict(v) for k, v in sorted(summary.items(), key=lambda kv: -sum(kv[1].values()))},
            "totals": dict(sum(summary.values(), Counter()))}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check that every link the dashboard shows still opens a real page.")
    ap.add_argument("--site", help="only this site, e.g. threatcluster.io")
    ap.add_argument("--sample", type=int, help="at most this many links per site")
    ap.add_argument("--recheck", action="store_true", help="check links again even if they were checked before")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between requests to the same site (default 0.5)")
    ap.add_argument("--report", type=Path, help="CSV report path (default db/link-report.csv)")
    a = ap.parse_args(argv)
    engine = create_engine(settings.database_url)
    with Session(engine) as s:
        out = run(s, a.site, a.sample, a.recheck, a.delay, report=a.report)
    print(f"\n{out['links']} links; results by site (most links first):")
    for host, v in list(out["by_site"].items())[:40]:
        print(f"  {host:40} " + ", ".join(f"{k} {n}" for k, n in sorted(v.items())))
    print("\nTotals:", ", ".join(f"{k} {n}" for k, n in sorted(out["totals"].items())))
    print(f"Every link with its result: {out['report']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
