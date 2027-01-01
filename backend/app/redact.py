"""Keeps keys and passwords out of logs, stored errors and API answers.

Errors are the leak: an HTTP client quotes the URL it failed on, a database driver quotes its connection string, and
that text then lands in a log file, in ingest_runs.error and on /api/meta. So everything that records or serves an
error passes it through redact(), and install_log_redaction() does the same for every log line.

Standard library only, and it imports nothing from the app: config.py imports it first thing.
"""
from __future__ import annotations

import logging
import os
import re
import traceback
from urllib.parse import unquote, urlsplit

HIDDEN = "[hidden]"
_KEY_VARS = ("RANSOMWARELIVE_API_KEY", "ABUSECH_AUTH_KEY", "GH_TOKEN", "GITHUB_TOKEN", "NEO4J_PASSWORD")
_URL_VARS = ("DATABASE_URL", "REDIS_URL", "ELASTIC_URL")
_MIN_LEN = 8
_NOT_SECRET = {"cybercrime-dashboard"}       # the documented local default, and the folder name: in every path

# scheme://user:PASS@host and redis://:PASS@host. PASS may itself hold "@": it runs to the last "@" before the path.
_URL_PASSWORD = re.compile(r"""(://[^\s/?#:@'"<>]*:)[^\s/?#'"<>]+@""")
_TOKEN = re.compile(r"""(?<![A-Za-z0-9])(?:
      gh[pousr]_[A-Za-z0-9]{36,}                                     # GitHub
    | github_pat_[A-Za-z0-9_]{22,}
    | (?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Z])                          # AWS access key id
    | AIza[0-9A-Za-z_-]{35}                                          # Google
    | xox[abeoprs]-[A-Za-z0-9-]{10,}                                 # Slack
    | (?:sk|rk)_live_[A-Za-z0-9]{16,}                                # Stripe, live keys only
    | sk-(?:ant|proj)-[A-Za-z0-9_-]{20,}                             # Anthropic, OpenAI
    | npm_[A-Za-z0-9]{36}
    | pypi-AgE[A-Za-z0-9_-]{16,}
    | eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}     # JWT
)""", re.VERBOSE)
# "Bearer xxx": the value needs a digit or real length, so that "bearer instruments" stays readable.
_BEARER = re.compile(r"(?i)\b(bearer[ \t]+)(?=[A-Za-z._~+/=-]*[0-9]|[A-Za-z0-9._~+/=-]{20})[A-Za-z0-9._~+/=-]{8,}")
# ?api_key=xxx, token=xxx, "Auth-Key: xxx", {'X-API-KEY': 'xxx'}. Only the value is masked, up to the delimiter.
_PARAM = re.compile(r"""(?i)(
      (?:api_?key|x-api-key|auth-key|access_token|token|password)=["']?
    | (?:x-api-key|auth-key)["']?[ \t]*:[ \t]*["']?
)[^\s&"',;<>()\[\]{}#]+""", re.VERBOSE)


def _known_values() -> list[str]:
    """The values of the user's own secret settings, longest first. Read on every call: cheap, and always current."""
    found = {os.environ.get(name) or "" for name in _KEY_VARS}
    for name in _URL_VARS:
        url = os.environ.get(name)
        if not url:
            continue
        try:
            password = urlsplit(url).password
        except ValueError:
            continue
        if password:
            found.update((password, unquote(password)))
    return sorted((v for v in found if len(v) >= _MIN_LEN and v not in _NOT_SECRET), key=len, reverse=True)


def redact(text: str) -> str:
    """text with every key and password it can recognise replaced by [hidden]. Empty and None come back unchanged."""
    if not text:
        return text
    for value in _known_values():
        text = text.replace(value, HIDDEN)
    text = _URL_PASSWORD.sub(rf"\g<1>{HIDDEN}@", text)
    text = _TOKEN.sub(HIDDEN, text)
    text = _BEARER.sub(rf"\g<1>{HIDDEN}", text)
    return _PARAM.sub(rf"\g<1>{HIDDEN}", text)


def redact_obj(value):
    """redact() applied to every string inside a JSON-like value (dicts and lists), for stored stats and status files."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_obj(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact_obj(v) for v in value]
    return value


# ------------------------------------------------------------------ logging
def _clean(value):
    """value itself unless its text holds something to hide: then the redacted text. Numbers keep their type, so that
    %d still formats."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    try:
        text = str(value)
    except Exception:
        return value
    safe = redact(text)
    return safe if safe != text else value


def _scrub(record: logging.LogRecord) -> None:
    args = record.args
    if isinstance(args, tuple):
        record.args = args = tuple(_clean(a) for a in args)
    elif isinstance(args, dict):
        record.args = args = {k: _clean(v) for k, v in args.items()}
    if not args:
        record.msg = _clean(record.msg)
    else:
        if isinstance(record.msg, str):
            safe = redact(record.msg)
            if safe.count("%") == record.msg.count("%"):     # never eat a placeholder ("token=%s")
                record.msg = safe
        # a key can straddle format and argument ("Auth-Key: %s"): then the line is formatted here, once, and redacted.
        # Not for uvicorn's access log, whose formatter unpacks the five args; they are each redacted above.
        if record.name != "uvicorn.access":
            try:
                line = record.getMessage()
            except Exception:
                line = None
            if line is not None and redact(line) != line:
                record.msg, record.args = redact(line), ()
    if record.exc_info and record.exc_info[0] is not None:
        trace = "".join(traceback.format_exception(*record.exc_info))
        if redact(trace) != trace:
            record.exc_text = redact(trace).rstrip("\n")     # formatters print exc_text instead of re-formatting
    if record.stack_info:
        record.stack_info = redact(record.stack_info)


def install_log_redaction() -> None:
    """Redact every log record as it is created, so that every handler (console, file, uvicorn's) gets the clean one.
    Safe to call more than once."""
    make = logging.getLogRecordFactory()
    if getattr(make, "_redacts", False):
        return

    def factory(*args, **kwargs):
        record = make(*args, **kwargs)
        try:
            _scrub(record)
        except Exception:                      # logging must never fail because of this
            pass
        return record

    factory._redacts = True
    logging.setLogRecordFactory(factory)
