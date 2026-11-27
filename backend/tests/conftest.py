"""Shared test settings."""
import os

# Tests write to a database and read it back at once, often several databases in one process: rebuild the in-memory
# snapshots synchronously instead of serving the previous one while a background rebuild runs (app/snapcache.py).
os.environ.setdefault("SNAPSHOT_SYNC", "1")
