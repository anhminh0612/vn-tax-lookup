"""In-memory TTL Cache implementation for Tax Lookup."""
import time
import threading
from typing import Any, Optional, Dict, Tuple


class MemoryCache:
    """Thread-safe In-Memory Cache with TTL expiration."""

    def __init__(self):
        self._store: Dict[str, Tuple[Any, float]] = {}
        self._lock = threading.Lock()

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
        with self._lock:
            expiry = time.time() + ttl
            self._store[key] = (value, expiry)

    def delete(self, key: str) -> None:
        """Delete key from cache."""
        with self._lock:
            self._store.pop(key, None)

    def clear(self) -> None:
        """Clear all entries."""
        with self._lock:
            self._store.clear()
