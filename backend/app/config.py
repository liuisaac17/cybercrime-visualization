import os
from dataclasses import dataclass
from pathlib import Path

# Portable default: the bundled SQLite copy in <repo>/db/cti.sqlite.
# Set DATABASE_URL to use PostgreSQL instead (docker-compose does this).
_DEFAULT_SQLITE = Path(__file__).resolve().parents[2] / "db" / "cti.sqlite"


def _env(name: str, default: str | None) -> str | None:
    """An unset OR empty environment variable falls back to the default."""
    return os.getenv(name) or default


@dataclass(frozen=True)
class Settings:
    database_url: str = _env("DATABASE_URL", f"sqlite:///{_DEFAULT_SQLITE.as_posix()}")
    elastic_url: str = _env("ELASTIC_URL", "http://localhost:9200")
    elastic_index: str = _env("ELASTIC_INDEX", "victims-v1")
    redis_url: str = _env("REDIS_URL", "redis://localhost:6379/0")
    cache_ttl_s: int = int(_env("CACHE_TTL_S", "300"))
    frontend_dir: str | None = _env("FRONTEND_DIR", None)
    neo4j_uri: str | None = _env("NEO4J_URI", None)            # e.g. bolt://localhost:7687 (docker-compose)
    neo4j_user: str = _env("NEO4J_USER", "neo4j")
    neo4j_password: str = _env("NEO4J_PASSWORD", "cybercrime-dashboard")
    # Live refresh (app.scheduler): where the scheduler writes its status for /api/meta, and optional keys.
    refresh_status_path: str = _env("REFRESH_STATUS_PATH", str(_DEFAULT_SQLITE.parent / "refresh-status.json"))
    ransomwarelive_api_key: str | None = _env("RANSOMWARELIVE_API_KEY", None)   # free key from https://my.ransomware.live


settings = Settings()
