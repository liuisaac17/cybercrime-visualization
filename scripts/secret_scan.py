"""Find keys, passwords and personal paths before they are published. Standard library only.

  python scripts/secret_scan.py                 tracked files, and untracked files that are not ignored
  python scripts/secret_scan.py --history       every file version reachable from any ref
  python scripts/secret_scan.py --db PATH       every text and blob column of a SQLite file (opened read-only)
  python scripts/secret_scan.py --install-hook  scan outgoing commits on every `git push` (--remove-hook undoes it)
  python scripts/secret_scan.py --hash          the hash of a value (typed, not shown) for .secret-scan-allow

Exit 0: clean. 1: findings. 2: could not scan (a scan that could not run is never "clean").

A repository on GitHub is public the moment it is pushed, and deleting a key later does not take it out of history, so
the only useful time to look is before. Findings never print the secret: a provider token shows its first 4 characters
and its length, one of your own keys (.env, backend/.env, environment) shows only its variable's name, and everything
else shows its length at most. data/ and the database hold third-party text (news, breach notes, home pages of other
people), so only your own keys, private keys and provider token formats are looked for there.
"""
from __future__ import annotations

import argparse
import fnmatch
import getpass
import gzip
import hashlib
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import quote, unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ALLOW_FILE = ".secret-scan-allow"
KEY_NAMES = ("RANSOMWARELIVE_API_KEY", "ABUSECH_AUTH_KEY", "GH_TOKEN", "GITHUB_TOKEN", "NEO4J_PASSWORD")
URL_NAMES = ("DATABASE_URL", "REDIS_URL", "ELASTIC_URL")
# In .env every setting named like a secret counts, so a key added for something new is looked for without a change here.
SECRET_NAME = re.compile(r"KEY|TOKEN|SECRET|PASSW", re.I)
MIN_KEY = 8
# The documented default Neo4j password is also the folder name: as a "secret" it would match every path.
NOT_SECRET = {"cybercrime-dashboard"}


class CannotScan(Exception):
    pass


class Finding(NamedTuple):
    rule: str
    file: str
    where: str       # "line 12", or "table.column row 7"
    shown: str       # masked; never the secret
    value: bytes     # for the allowlist only; never printed
    warning: bool = False


# ------------------------------------------------------------------ rules
def _rx(pattern: str, flags: int = 0) -> re.Pattern[bytes]:
    return re.compile(pattern.encode(), flags)


_B = r"(?<![A-Za-z0-9])"      # not in the middle of a word
# (rule, literals one of which must be present, pattern). Applied everywhere.
PROVIDERS = [
    ("private-key", (b"PRIVATE KEY",),
     _rx(r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY(?: BLOCK)?-----(?:\s|\\[rn]|[A-Za-z-]+: [^\n\\]{0,80})*"
         r"[A-Za-z0-9+/=]{40,}")),
    ("github-token", (b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_", b"github_pat_"),
     _rx(_B + r"(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{60,255})")),
    ("aws-key", (b"AKIA", b"ASIA"), _rx(_B + r"(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("google-key", (b"AIza",), _rx(_B + r"AIza[0-9A-Za-z_-]{35}(?![0-9A-Za-z_-])")),
    ("slack-token", (b"xox",), _rx(_B + r"xox[abprs]-[0-9]{8,}-[0-9A-Za-z-]{10,}")),
    ("slack-webhook", (b"hooks.slack.com",),
     _rx(r"https://hooks\.slack\.com/services/T[A-Z0-9]{8,}/B[A-Z0-9]{8,}/[A-Za-z0-9]{20,}")),
    ("stripe-key", (b"k_live_",), _rx(_B + r"[sr]k_live_[0-9A-Za-z]{20,}")),
    # "sk-" alone is far too common in news addresses (".../sk-telecom-..."): the vendor's own prefix, a long body
    # and, for OpenAI, a capital somewhere in it.
    ("anthropic-key", (b"sk-ant-",), _rx(r"(?<![A-Za-z0-9-])sk-ant-[a-z]{3,8}[0-9]{2}-[A-Za-z0-9_-]{40,}")),
    ("openai-key", (b"sk-proj-", b"T3BlbkFJ"),
     _rx(r"(?<![A-Za-z0-9-])(?:sk-proj-(?=[a-z0-9_-]*[A-Z])[A-Za-z0-9_-]{40,}|sk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20})")),
    ("npm-token", (b"npm_",), _rx(_B + r"npm_[A-Za-z0-9]{36}(?![A-Za-z0-9])")),
    ("pypi-token", (b"pypi-AgE",), _rx(r"pypi-AgE[A-Za-z0-9_-]{50,}")),
    ("jwt", (b"eyJ",), _rx(r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{20,}")),
]

ASSIGNED = _rx(r"((?:api|secret|access|private|auth|client)[_-]?)?(key|token|secret|password|passwd)[\"']?\]?"
               r"[ \t]*[:=][ \t]*([\"'])([^\"'\r\n]{12,})\3", re.I)
ENV_STYLE = _rx(r"^[ \t]*(?:export[ \t]+|set[ \t]+|\$env:|-[ \t]+)?[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD)[ \t]*[=:]"
                r"[ \t]*([^\s\"'#]{12,})[ \t]*(?:#[^\n]*)?\r?$", re.M)
URL_PASSWORD = _rx(r"[a-z][a-z0-9+.-]{0,30}://[^\s/:@\"'<>\\`]{0,100}:([^\s/@\"'<>\\`?#]{1,200})@", re.I)
HOME_PATH = _rx(r"(?:(?i:\b[a-z]:(?:\\{1,4}|/)users(?:\\{1,4}|/))|(?<![A-Za-z0-9._~%-])(?:/[a-z])?/(?:Users|home)/)"
                r"([^\\/\s\"'`:;,*?<>|()\[\]{}$%#&=]{1,64})")
PLACEHOLDER_HOMES = {b"public", b"default", b"you", b"yourname", b"your-name", b"name", b"username", b"user", b"me",
                     b"runner", b"someone", b"example"}


def _placeholder(value: bytes) -> bool:
    v = value.lower()
    return (v[:1] in (b"$", b"<", b"{", b"%", b"[", b"(", b"*") or b"${" in v or b"{{" in v or b"..." in v
            or len(set(v)) == 1 or v in (b"pass", b"password", b"[hidden]")
            or any(w in v for w in (b"your_", b"your-", b"changeme", b"change-me", b"placeholder")))


def _just_a_name(m: re.Match[bytes]) -> bool:
    """`RECENT_KEY = "search-recent"`, `{key: "days_between"}`: a bare "key" names a storage slot or a column far more
    often than a credential, so it counts only when the value has both letters and digits, as generated keys do."""
    return (m.group(1) is None and m.group(2).lower() == b"key"
            and not (re.search(rb"[0-9]", m.group(4)) and re.search(rb"[A-Za-z]", m.group(4))))


def _forbidden_name(path: str) -> bool:
    n = path.rsplit("/", 1)[-1].lower()
    return (n == ".env" or (n.startswith(".env.") and n != ".env.example") or n.endswith((".pem", ".key", ".pfx"))
            or n.startswith("id_rsa") or n == "credentials.json")


def _is_ours(path: str) -> bool:
    return not path.startswith("data/")


# ------------------------------------------------------------------ your own keys
def own_keys(root: Path) -> list[tuple[str, bytes]]:
    """(variable name, value) for every secret setting in .env, backend/.env and the environment, longest first."""
    pairs: list[tuple[str, str]] = [(k, os.environ.get(k, "")) for k in KEY_NAMES + URL_NAMES]
    for f in (root / ".env", root / "backend" / ".env"):
        if not f.exists():
            continue
        try:
            lines = f.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError as e:
            raise CannotScan(f"cannot read {f.name}: {e.strerror}") from None
        for line in lines:
            k, sep, v = line.strip().partition("=")
            k = k.strip().removeprefix("export ").strip()
            if sep and (k in KEY_NAMES + URL_NAMES or SECRET_NAME.search(k)):
                v = v.strip()
                pairs.append((k, v.strip('"').strip("'")))
                pairs.append((k, v.split(" #")[0].strip().strip('"').strip("'")))
    found: dict[bytes, str] = {}
    for name, value in pairs:
        values = [value]
        if name in URL_NAMES:
            try:
                raw = urlsplit(value).password or ""
            except ValueError:
                raw = ""
            values = [raw, unquote(raw), quote(unquote(raw), safe="")]
            name = f"{name} (password)"
        for v in values:
            if len(v) >= MIN_KEY and v not in NOT_SECRET:
                found.setdefault(v.encode(), name)
    return sorted(((n, v) for v, n in found.items()), key=lambda p: -len(p[1]))


# ------------------------------------------------------------------ scanning one piece of data
def scan_bytes(data: bytes, path: str, keys, *, ours: bool, where: str | None = None) -> list[Finding]:
    """`where` replaces the line number (database cells)."""
    out: list[Finding] = []

    def add(rule: str, start: int, value: bytes, shown: str) -> None:
        for name, key in keys:          # never show any part of one of your own keys, whatever rule matched it
            if key in value or (len(value) >= MIN_KEY and value in key):
                shown = name
                break
        at = where or "line %d" % (data.count(b"\n", 0, start) + 1)
        out.append(Finding(rule, path, at, shown, value))

    for name, key in keys:
        start = data.find(key)
        while start >= 0:
            add("own-key", start, key, name)
            start = data.find(key, start + len(key))
    for rule, needles, pattern in PROVIDERS:
        for needle in needles:
            if needle in data:
                for m in pattern.finditer(data):
                    v = m.group(0)
                    add(rule, m.start(), v, "***" if rule == "private-key"
                        else f"{v[:4].decode('ascii', 'replace')}***{len(v)}")
                break
    if not ours or data.startswith(b"version https://git-lfs") or b"\0" in data[:8192]:
        return out
    lower = data.lower()
    if any(w in lower for w in (b"key", b"token", b"secret", b"passw")):
        seen = set()
        for pattern, group in ((ASSIGNED, 4), (ENV_STYLE, 1)):
            for m in pattern.finditer(data):
                v = m.group(group)
                unquoted_code = pattern is ENV_STYLE and (b"(" in v or b"[" in v)
                name_only = pattern is ASSIGNED and _just_a_name(m)
                if not (_placeholder(v) or unquoted_code or name_only) and m.start(group) not in seen:
                    seen.add(m.start(group))
                    add("assigned-secret", m.start(group), v, f"***{len(v)}")
    if b"://" in data:
        for m in URL_PASSWORD.finditer(data):
            v = m.group(1)
            if not _placeholder(v):
                add("url-password", m.start(1), v, f"***{len(v)}")
    if b"users" in lower or b"/home/" in data:
        for m in HOME_PATH.finditer(data):
            v = m.group(1).rstrip(b".")
            if v and v.lower() not in PLACEHOLDER_HOMES:
                add("home-path", m.start(), v, "***")
    return out


def _content(data: bytes, path: str) -> bytes:
    if path.lower().endswith(".gz") and data[:2] == b"\x1f\x8b":
        try:
            data = gzip.decompress(data)
        except (OSError, EOFError, ValueError) as e:
            raise CannotScan(f"{path}: cannot decompress ({type(e).__name__})") from None
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):       # UTF-16 (PowerShell's default for redirected output)
        data = data.decode("utf-16", "replace").encode()
    return data


def _scan_file_content(data: bytes, path: str, keys, *, ours: bool) -> list[Finding]:
    return scan_bytes(_content(data, path), path, keys, ours=ours)


def _name_finding(path: str) -> Finding:
    return Finding("forbidden-file", path, "file name", "must not be committed", path.encode())


# ------------------------------------------------------------------ git
def git(root: Path, *args: str, ok: tuple[int, ...] = (0,)) -> bytes:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    except OSError:
        raise CannotScan("git is not installed or not on PATH") from None
    if r.returncode not in ok:
        raise CannotScan(f"git {args[0]} failed: {r.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return r.stdout


def scan_tree(root: Path, keys) -> tuple[list[Finding], list[str], str]:
    listed = git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    findings, errors, n = [], [], 0
    for path in sorted({p.decode("utf-8", "surrogateescape") for p in listed.split(b"\0") if p}):
        f = root / path
        if f.is_symlink() or not f.exists() or f.is_dir():      # deleted but not yet committed, or a submodule
            continue
        n += 1
        if _is_ours(path) and _forbidden_name(path):
            findings.append(_name_finding(path))
        try:
            findings += _scan_file_content(f.read_bytes(), path, keys, ours=_is_ours(path))
        except OSError as e:
            errors.append(f"{path}: {e.strerror}")
        except CannotScan as e:
            errors.append(str(e))
    if not n:
        errors.append("no files to scan")
    return findings, errors, f"{n} files"


def _objects(root: Path, revs: list[str]) -> tuple[dict[str, set[str]], set[str]]:
    """({object id: paths it was stored at}, paths of forbidden files) for everything `revs` selects."""
    objects: dict[str, set[str]] = {}
    for line in git(root, "rev-list", "--objects", *revs).splitlines():
        sha, _, path = line.partition(b" ")
        objects.setdefault(sha.decode(), set()).add(path.decode("utf-8", "surrogateescape"))
    # rev-list names each object once; the log gives every (version, path), so a copy under another name is seen too
    log = git(root, "log", "--no-merges", "--root", "--raw", "--no-abbrev", "--no-renames", "-z", "--format=", *revs)
    bad = set()
    for m in re.finditer(rb":\d{6} (\d{6}) [0-9a-f]+ ([0-9a-f]+) [A-Z]\d*\0([^\0]+)\0", log):
        mode, sha, path = m.group(1), m.group(2).decode(), m.group(3).decode("utf-8", "surrogateescape")
        if mode == b"160000" or not sha.strip("0"):
            continue
        objects.setdefault(sha, set()).add(path)
        if _is_ours(path) and _forbidden_name(path):
            bad.add(path)
    return objects, bad


def scan_objects(root: Path, objects: dict[str, set[str]], keys) -> tuple[list[Finding], list[str], int]:
    findings, errors, n = [], [], 0
    with tempfile.TemporaryFile() as wanted:
        wanted.write("".join(f"{sha}\n" for sha in objects).encode())
        wanted.seek(0)
        p = subprocess.Popen(["git", "-C", str(root), "cat-file", "--batch"], stdin=wanted, stdout=subprocess.PIPE)
        with p:
            for sha, paths in objects.items():
                head = p.stdout.readline().split()
                if len(head) != 3:
                    errors.append(f"object {sha[:12]} cannot be read")
                    continue
                size = int(head[2])
                data = p.stdout.read(size + 1)[:size]
                if len(data) != size:
                    errors.append(f"object {sha[:12]} was cut short")
                if head[1] != b"blob":
                    continue
                n += 1
                named = sorted(paths - {""}) or [f"blob-{sha[:12]}"]
                ours = [x for x in named if _is_ours(x)]
                path = (ours or named)[0]
                try:
                    found = _scan_file_content(data, path, keys, ours=bool(ours))
                except CannotScan as e:
                    errors.append(f"{e} (version {sha[:12]})")
                    continue
                findings += [f._replace(where=f"{f.where} (version {sha[:12]})") for f in found]
        if p.returncode:
            errors.append("git cat-file failed")
    return findings, errors, n


def scan_history(root: Path, keys) -> tuple[list[Finding], list[str], str]:
    if git(root, "rev-parse", "--is-shallow-repository").strip() == b"true":
        raise CannotScan("this is a shallow clone: fetch the full history first (git fetch --unshallow)")
    objects, bad = _objects(root, ["--all"])
    findings, errors, n = scan_objects(root, objects, keys)
    findings += [_name_finding(p) for p in sorted(bad)]
    # History is already public and is not being rewritten: an old home-folder path is worth knowing, not failing.
    findings = [f._replace(warning=True) if f.rule == "home-path" else f for f in findings]
    if not n:
        errors.append("no history to scan")
    return findings, errors, f"{n} file versions"


def scan_pre_push(root: Path, keys, stdin: str, remote: str | None) -> tuple[list[Finding], list[str], str]:
    objects: dict[str, set[str]] = {}
    bad: set[str] = set()
    for line in stdin.splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 4:
            raise CannotScan("unexpected pre-push input")
        local, theirs = parts[1], parts[3]
        if not local.strip("0"):                            # deleting a remote branch sends nothing
            continue
        known = []
        if theirs.strip("0"):
            r = subprocess.run(["git", "-C", str(root), "cat-file", "-e", theirs], capture_output=True)
            known = [theirs] if r.returncode == 0 else []
        # what the remote already has is already public: only the rest is outgoing
        found, names = _objects(root, [local, "--not", *known, f"--remotes={remote}" if remote else "--remotes"])
        for sha, paths in found.items():
            objects.setdefault(sha, set()).update(paths)
        bad |= names
    findings, errors, n = scan_objects(root, objects, keys)
    findings += [_name_finding(p) for p in sorted(bad)]
    return findings, errors, f"{n} outgoing file versions"


# ------------------------------------------------------------------ database
def scan_db(path: Path, root: Path = ROOT, keys=None) -> tuple[list[Finding], list[str], str]:
    path = Path(path).resolve()
    if not path.is_file():
        raise CannotScan(f"no database at {path.name}")
    keys = own_keys(root) if keys is None else keys
    shown = path.relative_to(root.resolve()).as_posix() if path.is_relative_to(root.resolve()) else path.name
    findings, cells, columns = [], 0, 0
    try:
        db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
        try:
            db.text_factory = bytes
            names = db.execute("select name from sqlite_master where type = 'table'").fetchall()
            for (raw_table,) in names:
                table = raw_table.decode("utf-8", "replace")
                quoted = '"' + table.replace('"', '""') + '"'
                cur = db.execute(f"select * from {quoted}")
                cols = [f"{table}.{d[0]}" for d in cur.description]
                columns += len(cols)
                for row, values in enumerate(cur, 1):
                    for col, value in zip(cols, values):
                        if type(value) is bytes and len(value) >= MIN_KEY:
                            cells += 1
                            found = scan_bytes(value, shown, keys, ours=False, where=f"{col} row {row}")
                            if found:
                                findings += found
        finally:
            db.close()
    except sqlite3.Error as e:
        raise CannotScan(f"cannot read {path.name} as a SQLite database ({type(e).__name__}: {e})") from None
    if not columns:
        return findings, [f"{path.name} has no tables"], "0 cells"
    return findings, [], f"{cells} cells"


# ------------------------------------------------------------------ allowlist and report
def load_allow(root: Path) -> list[tuple[str, str, str]]:
    f = root / ALLOW_FILE
    if not f.exists():
        return []
    allow = []
    for n, line in enumerate(f.read_text(encoding="utf-8-sig").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|", 3)]
        if len(parts) != 4 or not all(parts) or not re.fullmatch(r"[0-9a-f]{16}", parts[2]):
            raise CannotScan(f"{ALLOW_FILE} line {n}: expected `rule | path glob | 16-hex hash | reason`")
        if parts[1] in ("*", "**") or parts[1].endswith(("/", "/*", "/**")):
            raise CannotScan(f"{ALLOW_FILE} line {n}: name files, not whole directories")
        allow.append((parts[0], parts[1], parts[2]))
    return allow


def value_hash(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()[:16]


def allowed(f: Finding, allow) -> bool:
    return any(f.rule == rule and fnmatch.fnmatchcase(f.file, glob) and value_hash(f.value) == digest
               for rule, glob, digest in allow)


def _safe_path(path: str, keys) -> str:
    """A file can be NAMED after a key: never print one through the path either."""
    data = path.encode("utf-8", "surrogateescape")
    for name, key in keys:
        data = data.replace(key, f"<{name}>".encode())
    for rule, _, pattern in PROVIDERS:
        data = pattern.sub(f"<{rule}>".encode(), data)
    return data.decode("utf-8", "replace")


def report(label: str, findings, errors, scanned: str, keys, allow, started: float) -> int:
    findings = list(dict.fromkeys(f for f in findings if not allowed(f, allow)))
    failures = [f for f in findings if not f.warning]
    warnings = [f for f in findings if f.warning]
    for group, title in ((failures, "FOUND"), (warnings, "warning")):
        for f in group[:100]:
            print(f"{title}  {f.rule:16} {_safe_path(f.file, keys)}  {f.where}  {f.shown}")
        if len(group) > 100:
            print(f"{title}  ... and {len(group) - 100} more")
    for e in errors[:50]:
        print(f"ERROR  {_safe_path(e, keys)}")
    names = len({n for n, _ in keys})
    result = f"{len(failures)} findings" if failures else "COULD NOT SCAN everything" if errors else "clean"
    print(f"{label}: {result}; {len(warnings)} warnings; {scanned}; {names} of your own keys looked for; "
          f"{time.monotonic() - started:.1f} s", flush=True)
    return 1 if failures else 2 if errors else 0


# ------------------------------------------------------------------ git hook
BEGIN, END = b"# >>> secret-scan >>>", b"# <<< secret-scan <<<"


def _hook_path(root: Path) -> Path:
    def rev(*a: str) -> Path:
        return (root / git(root, "rev-parse", *a).decode().strip()).resolve()
    hooks = rev("--git-path", "hooks")
    if not (hooks.is_relative_to(rev("--git-common-dir")) or hooks.is_relative_to(root.resolve())):
        raise CannotScan(f"core.hooksPath points outside this repository ({hooks}); not touching a shared hook")
    return hooks / "pre-push"


def _hook_block() -> bytes:
    python = shlex.quote(Path(sys.executable).as_posix())
    return f"""{BEGIN.decode()}
# added by scripts/secret_scan.py --install-hook; --remove-hook takes it out. What follows still gets the same input.
secret_scan_in=$(mktemp) || exit 1
cat > "$secret_scan_in"
secret_scan_py={python}
[ -x "$secret_scan_py" ] || secret_scan_py=$(command -v python3 || command -v python)
"$secret_scan_py" "$(git rev-parse --show-toplevel)/scripts/secret_scan.py" --pre-push "$@" < "$secret_scan_in" || {{
    rm -f "$secret_scan_in"
    echo "push stopped by scripts/secret_scan.py (see docs/security.md)" >&2
    exit 1
}}
exec < "$secret_scan_in"
rm -f "$secret_scan_in"
{END.decode()}
""".encode()


def _without_block(script: bytes) -> bytes:
    return re.sub(re.escape(BEGIN) + rb".*?" + re.escape(END) + rb"\r?\n", b"", script, flags=re.S)


def install_hook(root: Path) -> int:
    hook = _hook_path(root)
    old = _without_block(hook.read_bytes()) if hook.exists() else b""
    first, _, rest = old.partition(b"\n")
    if first.startswith(b"#!"):
        if not re.search(rb"(?:/|env )(?:ba|da)?sh\b", first):
            raise CannotScan(f"{hook} is not a shell script; add the scan to it by hand")
    elif old:
        raise CannotScan(f"{hook} has no #! line; add the scan to it by hand")
    else:
        first, rest = b"#!/bin/sh", b""
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_bytes(first + b"\n" + _hook_block() + rest)
    hook.chmod(0o755)
    print(f"installed in {hook}: every git push now scans the outgoing commits first")
    return 0


def remove_hook(root: Path) -> int:
    hook = _hook_path(root)
    if not hook.exists() or BEGIN not in hook.read_bytes():
        print("no secret-scan hook installed")
        return 0
    script = _without_block(hook.read_bytes())
    if script.strip() in (b"", b"#!/bin/sh"):
        hook.unlink()
    else:
        hook.write_bytes(script)
    print(f"removed from {hook}")
    return 0


# ------------------------------------------------------------------ command line
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--history", action="store_true", help="every file version reachable from any ref")
    mode.add_argument("--db", metavar="PATH", help="a SQLite database")
    mode.add_argument("--pre-push", action="store_true", help="used by the git hook")
    mode.add_argument("--install-hook", action="store_true")
    mode.add_argument("--remove-hook", action="store_true")
    mode.add_argument("--hash", action="store_true", help="hash a value for the allowlist")
    ap.add_argument("hook_args", nargs="*", help="what git passes to a pre-push hook: remote name and address")
    a = ap.parse_args(argv)
    if a.hook_args and not a.pre_push:
        ap.error("unexpected argument")
    started = time.monotonic()
    try:
        if a.install_hook:
            return install_hook(ROOT)
        if a.remove_hook:
            return remove_hook(ROOT)
        if a.hash:
            value = getpass.getpass("value (not shown): ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\r\n")
            print(value_hash(value.encode()))
            return 0
        keys, allow = own_keys(ROOT), load_allow(ROOT)
        if a.db:
            label, result = "database scan", scan_db(Path(a.db), ROOT, keys)
        elif a.history:
            label, result = "history scan", scan_history(ROOT, keys)
        elif a.pre_push:
            remote = a.hook_args[0] if a.hook_args else None
            label, result = "pre-push scan", scan_pre_push(ROOT, keys, sys.stdin.read(), remote)
        else:
            label, result = "file scan", scan_tree(ROOT, keys)
        return report(label, *result, keys, allow, started)
    except CannotScan as e:
        print(f"could not scan: {e}", file=sys.stderr)
    except Exception as e:      # noqa: BLE001 - whatever went wrong, the answer is "not scanned", never "clean"
        # the type only: a message can quote the data being scanned
        print(f"could not scan: {type(e).__name__}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
