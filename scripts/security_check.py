"""Every security check, on this computer, at the same time: run it before publishing anything (security-check.bat).

  python scripts/security_check.py

One line per check: PASS, FAIL or SKIPPED with the reason, then the details of what failed. SKIPPED means "not
checked" (no database, a tool not installed, no network); it is never counted as a pass. Exit 1 if anything failed.
GitHub runs the same scans and audits on every pull request and every Monday (.github/workflows/security.yml).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
SCAN = str(ROOT / "scripts" / "secret_scan.py")
TESTS = ("tests/test_security.py", "tests/test_hardening.py", "tests/test_secret_scan.py")
TIMEOUT = 900
OFFLINE = re.compile(r"ENOTFOUND|ECONNREFUSED|ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENETUNREACH|getaddrinfo|ConnectionError|"
                     r"ConnectTimeout|ReadTimeout|Max retries exceeded|Failed to (?:establish|resolve)|NameResolution")
PASS, FAIL, SKIPPED = "PASS", "FAIL", "SKIPPED"
Result = tuple[str, str, str]      # status, reason, details


def venv_python() -> Path | None:
    for p in (BACKEND / ".venv" / "Scripts" / "python.exe", BACKEND / ".venv" / "bin" / "python"):
        if p.exists():
            return p
    return None


def run(cmd: list[str], cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=TIMEOUT, env={**os.environ, "PYTHONIOENCODING": "utf-8"})


def scan(*args: str) -> Result:
    r = run([sys.executable, SCAN, *args])
    out = (r.stdout + r.stderr).strip()
    last = out.splitlines()[-1] if out else "no output"
    return (PASS if r.returncode == 0 else FAIL), last, "" if r.returncode == 0 else out


def scan_database() -> Result:
    db = ROOT / "db" / "cti.sqlite"
    if not db.exists():
        return SKIPPED, "there is no db/cti.sqlite", ""
    return scan("--db", str(db))


def tests() -> Result:
    python = str(venv_python() or sys.executable)
    if run([python, "-c", "import pytest"]).returncode:
        return SKIPPED, f'pytest is not installed: "{python}" -m pip install -r backend/requirements-dev.txt', ""
    missing = [t for t in TESTS if not (BACKEND / t).exists()]
    if missing:
        return FAIL, f"test file missing: {', '.join(missing)}", ""
    r = run([python, "-m", "pytest", "-q", "-p", "no:cacheprovider", *TESTS], cwd=BACKEND)
    out = (r.stdout + r.stderr).strip()
    last = out.splitlines()[-1].strip("= ") if out else "no output"
    return (PASS if r.returncode == 0 else FAIL), last, "" if r.returncode == 0 else out[-6000:]


def npm_audit() -> Result:
    npm = shutil.which("npm")
    if not npm:
        return SKIPPED, "npm is not installed (https://nodejs.org); GitHub still runs it every Monday", ""
    r = run([npm, "audit", "--package-lock-only", "--audit-level=moderate", "--json"])
    try:
        found = json.loads(r.stdout)["metadata"]["vulnerabilities"]
    except (ValueError, KeyError, TypeError):
        out = (r.stdout + r.stderr).strip()
        if OFFLINE.search(out):
            return SKIPPED, "could not reach the npm registry", ""
        return FAIL, "npm audit did not run", out[-3000:]
    summary = ", ".join(f"{n} {level}" for level, n in found.items() if n and level != "total") or "no known"
    if r.returncode:
        return FAIL, f"{summary} vulnerabilities", run([npm, "audit", "--package-lock-only"]).stdout[-4000:]
    return PASS, f"{summary} vulnerabilities (d3, topojson-client and the linter)", ""


def pip_audit() -> Result:
    python = venv_python()
    if not python:
        return SKIPPED, "there is no backend/.venv (run start.bat once)", ""
    if run([str(python), "-c", "import pip_audit"]).returncode:
        return SKIPPED, f'pip-audit is not installed: "{python}" -m pip install pip-audit', ""
    r = run([str(python), "-m", "pip_audit", "-f", "json", "--progress-spinner", "off"])
    try:
        packages = json.loads(r.stdout)["dependencies"]
    except (ValueError, KeyError, TypeError):
        out = (r.stdout + r.stderr).strip()
        if OFFLINE.search(out):
            return SKIPPED, "could not reach the vulnerability service", ""
        return FAIL, "pip-audit did not run", out[-3000:]
    # one line per advisory and package: the service can list the same one twice
    bad = sorted({(p["name"], v["id"]): f"{p['name']} {p['version']}: {v['id']} "
                  f"(fixed in {', '.join(v['fix_versions']) or 'none yet'})"
                  for p in packages for v in p.get("vulns", [])}.values())
    if bad:
        names = sorted({line.split()[0] for line in bad})
        return FAIL, f"{len(bad)} known vulnerabilities in {', '.join(names)}", "\n".join(bad)
    if r.returncode:
        return FAIL, "pip-audit reported an error", r.stderr[-3000:]
    return PASS, f"no known vulnerabilities in {len(packages)} installed packages", ""


CHECKS = [
    ("files", lambda: scan()),
    ("git history", lambda: scan("--history")),
    ("database", scan_database),
    ("security tests", tests),
    ("npm audit", npm_audit),
    ("pip-audit", pip_audit),
]


def guarded(check) -> tuple[Result, float]:
    started = time.monotonic()
    try:
        result = check()
    except subprocess.TimeoutExpired:
        result = FAIL, f"did not finish within {TIMEOUT} s", ""
    except Exception as e:      # noqa: BLE001 - a check that crashed did not pass
        result = FAIL, f"the check itself failed ({type(e).__name__})", ""
    return result, time.monotonic() - started


def main() -> int:
    print("Security checks (running together; the database scan and the tests take the longest) ...", flush=True)
    with ThreadPoolExecutor(len(CHECKS)) as pool:
        results = [(name, *f.result()) for name, f in [(n, pool.submit(guarded, c)) for n, c in CHECKS]]
    for name, (status, reason, _), seconds in results:
        print(f"{status:8}{name:16}{reason}  [{seconds:.0f} s]")
    for name, (status, _, details), _ in results:
        if status == FAIL and details:
            print(f"\n--- {name}\n{details}")
    failed = sum(r[1][0] == FAIL for r in results)
    skipped = sum(r[1][0] == SKIPPED for r in results)
    print(f"\n{failed} failed, {skipped} skipped (not checked), {len(results) - failed - skipped} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
