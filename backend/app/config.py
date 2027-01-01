import os
from dataclasses import dataclass, field
from pathlib import Path

from .redact import install_log_redaction

# Portable default: the bundled SQLite copy in <repo>/db/cti.sqlite.
# Set DATABASE_URL to use PostgreSQL instead (docker-compose does this).
_DEFAULT_SQLITE = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"


def _load_dotenv() -> None:
    """KEY=VALUE lines from <repo>/.env (or backend/.env) become environment variables, unless already set: the way
    to give the dashboard a free API key (RANSOMWARELIVE_API_KEY=..., ABUSECH_AUTH_KEY=...) without touching Windows
    settings. .env is git-ignored. See .env.example."""
    import os as _os
    root = Path(__file__).resolve().parents[2]
    for f in (root / ".env", root / "backend" / ".env"):
        try:
            lines = f.read_text(encoding="utf-8-sig").splitlines()
        except OSError:
            continue
        for line in lines:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip().removeprefix("export ").strip(), v.strip().strip('"').strip("'")
            if k and v and not _os.environ.get(k):
                _os.environ[k] = v


# Read from the REAL environment, before .env: a public copy takes its settings from the host alone, so a .env that came
# along with the files (and may hold keys) is not even read. See app/public.py.
PUBLIC_MODE = (os.environ.get("PUBLIC_MODE") or "").strip().lower() in ("1", "true", "yes")
if not PUBLIC_MODE:
    _load_dotenv()
install_log_redaction()          # before anything can log a connection string or a key


def _env(name: str, default: str | None) -> str | None:
    """An unset OR empty environment variable falls back to the default."""
    return os.getenv(name) or default


def _secret(name: str, default: str | None):
    """A setting that can hold a key or password: left out of repr(Settings), which ends up in tracebacks and logs."""
    return field(default=_env(name, default), repr=False)


@dataclass(frozen=True)
class Settings:
    database_url: str = _secret("DATABASE_URL", f"sqlite:///{_DEFAULT_SQLITE.as_posix()}")
    elastic_url: str = _secret("ELASTIC_URL", "http://localhost:9200")
    elastic_index: str = _env("ELASTIC_INDEX", "victims-v1")
    redis_url: str = _secret("REDIS_URL", "redis://localhost:6379/0")
    cache_ttl_s: int = int(_env("CACHE_TTL_S", "300"))
    frontend_dir: str | None = _env("FRONTEND_DIR", None)
    neo4j_uri: str | None = _env("NEO4J_URI", None)            # e.g. bolt://localhost:7687 (docker-compose)
    neo4j_user: str = _env("NEO4J_USER", "neo4j")
    neo4j_password: str = _secret("NEO4J_PASSWORD", "cybercrime-dashboard")
    # Live refresh (app.scheduler): where the scheduler writes its status for /api/meta, and optional keys.
    refresh_status_path: str = _env("REFRESH_STATUS_PATH", str(_DEFAULT_SQLITE.parent / "refresh-status.json"))
    ransomwarelive_api_key: str | None = _secret("RANSOMWARELIVE_API_KEY", None)   # free key from https://my.ransomware.live
    # Names the server answers to besides localhost, 127.0.0.1 and [::1] (comma separated; api.HostCheck)
    allowed_hosts: str = _env("ALLOWED_HOSTS", "")
    public: bool = PUBLIC_MODE


settings = Settings()
