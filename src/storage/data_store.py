"""
Low-level data store with expiration logic.
"""
import math
import time
from typing import Dict, Any, Optional, Tuple, List


def type_name(value: Any) -> str:
    """The user-facing name of a stored value's type, for WRONGTYPE errors."""
    if isinstance(value, bytes):
        return "string"
    if isinstance(value, set):
        return "set"
    return "list"


class DataStore:
    """
    Raw key-value storage with TTL support.
    Stores: bytes -> (value, expiry_timestamp)
    """
    def __init__(self):
        self._data: Dict[bytes, Tuple[Any, Optional[float]]] = {}
        # Called with the key whenever a key is deleted here (set by Storage,
        # so the eviction policy's memory count and LRU order stay correct).
        self.on_delete = None

    def _deleted(self, key: bytes) -> None:
        if self.on_delete is not None:
            self.on_delete(key)

    def _is_expired(self, entry: Tuple[Any, Optional[float]]) -> bool:
        if entry is None:
            return True
        _, expiry = entry
        if expiry is None:
            return False
        return time.time() > expiry

    def get_entry(self, key: bytes) -> Optional[Tuple[Any, Optional[float]]]:
        """Get the raw entry for a key."""
        return self._data.get(key)

    def set_entry(self, key: bytes, value: Any, expiry: Optional[float] = None) -> None:
        """Set the raw entry for a key."""
        self._data[key] = (value, expiry)

    def delete_entry(self, key: bytes) -> bool:
        """Delete a key; returns True if it existed."""
        if key in self._data:
            del self._data[key]
            self._deleted(key)
            return True
        return False

    def get_expiry(self, key: bytes) -> Optional[float]:
        """Return expiry timestamp for a key, or None."""
        entry = self._data.get(key)
        if entry is None:
            return None
        _, expiry = entry
        return expiry

    def set_expiry(self, key: bytes, expiry: float) -> bool:
        """Set expiry on a key; returns False if key doesn't exist."""
        entry = self._data.get(key)
        if entry is None:
            return False
        if self._is_expired(entry):
            # Expired but not cleaned up yet: it no longer exists.
            del self._data[key]
            self._deleted(key)
            return False
        value, _ = entry
        self._data[key] = (value, expiry)
        return True

    def get_ttl(self, key: bytes) -> int:
        """Return TTL in seconds: -1 (no expiry), -2 (missing/expired)."""
        entry = self._data.get(key)
        if entry is None:
            return -2
        _, expiry = entry
        if expiry is None:
            return -1
        remaining = expiry - time.time()
        if remaining <= 0:
            del self._data[key]
            self._deleted(key)
            return -2
        # Round up, so a key set with EX 10 reports 10, not 9.
        return math.ceil(remaining)

    def get_expired_keys(self) -> List[bytes]:
        """Return list of keys that have expired."""
        expired = []
        now = time.time()
        for key, (_, expiry) in self._data.items():
            if expiry is not None and now > expiry:
                expired.append(key)
        return expired

    def delete_expired_keys(self) -> int:
        """Delete all expired keys and return count."""
        expired = self.get_expired_keys()
        for key in expired:
            del self._data[key]
            self._deleted(key)
        return len(expired)

    def get_all_entries(self) -> Dict[bytes, Tuple[Any, Optional[float]]]:
        """Return a copy of all stored data (key -> (value, expiry))."""
        return self._data.copy()