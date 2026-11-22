"""In-memory snapshots that never make a request wait for a rebuild.

The API answers from snapshots of the database held in memory (claims in queries.py, news in news_api.py). Building
one takes a fraction of a second to a second, more on a slow disk or a big database. A snapshot is rebuilt when its
version (a few cheap COUNT/MAX queries) says the data changed, e.g. after a refresh.bat tick.

  first use        built synchronously (nothing to serve yet); the API warms both at start-up so no page waits
  data changed     rebuilt in a background thread; requests keep getting the previous snapshot meanwhile
                   (stale-while-revalidate), and the next request after the rebuild gets the new one

SNAPSHOT_SYNC=1 rebuilds synchronously instead (scripts that write and then read in the same process).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable, Generic, TypeVar

from sqlalchemy.orm import Session

log = logging.getLogger("snapshots")
T = TypeVar("T")


class Snapshots(Generic[T]):
    def __init__(self, name: str, version: Callable[[Session], tuple], load: Callable[[Session, tuple], T]):
        self.name = name
        self.version = version
        self._load = load
        self._snap: T | None = None
        self._lock = threading.Lock()
        self._loading: tuple | None = None

    def _build(self, s: Session, v: tuple) -> T:
        t = time.time()
        snap = self._load(s, v)
        log.info("%s snapshot built in %.2fs", self.name, time.time() - t)
        return snap

    def get(self, s: Session) -> T:
        v = self.version(s)
        snap = self._snap
        if snap is not None and snap.version == v:
            return snap
        if snap is None or os.getenv("SNAPSHOT_SYNC") == "1":
            with self._lock:                                   # one build at a time; others wait for it
                if self._snap is None or self._snap.version != v:
                    self._snap = self._build(s, v)
                return self._snap
        self._refresh_in_background(s.get_bind(), v)
        return snap

    def _refresh_in_background(self, bind, v: tuple) -> None:
        with self._lock:
            if self._loading is not None:                      # already rebuilding; it re-reads the version
                return
            self._loading = v

        def run():
            try:
                with Session(bind) as s2:
                    v2 = self.version(s2)
                    new = self._build(s2, v2)
                with self._lock:
                    self._snap = new
            except Exception:                                   # keep serving the old snapshot; retry next request
                log.exception("%s snapshot rebuild failed", self.name)
            finally:
                with self._lock:
                    self._loading = None
        threading.Thread(target=run, name=f"{self.name}-snapshot", daemon=True).start()

    def warm(self, s: Session) -> None:
        """Build now if there is nothing yet (used at start-up)."""
        if self._snap is None:
            self.get(s)
