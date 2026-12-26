"""In-memory TTL Cache implementation for Tax Lookup."""
import time
import threading
from typing import Any, Optional, Dict, Tuple


PURGE_INTERVAL = 60  # seconds between sweeps of expired entries


class MemoryCache:
    """Thread-safe In-Memory Cache with TTL expiration."""

    def __init__(self):
        self._store: Dict[str, Tuple[Any, float]] = {}
        self._lock = threading.Lock()
        self._next_purge = 0.0

    def get(self, key: str) -> Optional[Any]:
        """Get value by key if not expired."""
        with self._lock:
            if key not in self._store:
                return None
            value, expiry = self._store[key]
            if time.time() > expiry:
                del self._store[key]
                return None
            return value

    def set(self, key: str, value: Any, ttl: int) -> None:
        """Set value with expiration TTL in seconds."""
        now = time.time()
        with self._lock:
            if now >= self._next_purge:
                # Entries nobody reads again would otherwise stay in RAM forever.
                self._store = {k: v for k, v in self._store.items() if v[1] >= now}
                self._next_purge = now + PURGE_INTERVAL
            self._store[key] = (value, now + ttl)

    def delete(self, key: str) -> None:
        """Delete key from cache."""
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        """Clear all entries."""
        with self._lock:
            self._store.clear()
