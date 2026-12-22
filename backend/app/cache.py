"""Small in-process TTL cache for expensive read-only queries.

The API runs as a single process (``API_WORKERS=1`` on the free Render plan), so a
process-local cache is safe and removes repeated aggregate scans when several
browsers or the dashboard poll loop ask for the same statistics.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")

_lock = threading.Lock()
_store: dict[str, tuple[float, Any]] = {}
MAX_ENTRIES = 128


def get_or_set(key: str, ttl: float, producer: Callable[[], T]) -> T:
    """Return the cached value for ``key``, or build and store it for ``ttl`` seconds."""
    now = time.monotonic()
    with _lock:
        hit = _store.get(key)
        if hit is not None and hit[0] > now:
            return hit[1]
    value = producer()
    with _lock:
        if len(_store) >= MAX_ENTRIES:
            for k, (expires, _) in list(_store.items()):
                if expires <= now:
                    _store.pop(k, None)
            if len(_store) >= MAX_ENTRIES:
                _store.clear()
        _store[key] = (time.monotonic() + ttl, value)
    return value


def invalidate(prefix: str = "") -> None:
    """Drop cached entries whose key starts with ``prefix`` (all entries if empty)."""
    with _lock:
        if not prefix:
            _store.clear()
            return
        for key in [k for k in _store if k.startswith(prefix)]:
            _store.pop(key, None)


def invalidate_dashboard() -> None:
    """Call after a write so the next dashboard/statistics load is fresh."""
    invalidate("stats")
    invalidate("analytics")
