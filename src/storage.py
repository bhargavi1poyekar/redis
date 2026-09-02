"""
In‑memory key‑value storage with optional TTL support.
"""
import time
from typing import Optional, Dict, Any, List, Tuple, Union


class Storage:
    """
    In‑memory store with expiration timestamps.

    Keys are bytes. Values are stored as bytes.
    Each key has an optional expiry timestamp (Unix time in seconds).
    Expired keys are removed lazily (on access) and via a background cleaner.
    """
    def __init__(self):
        # key -> (value, expiry_timestamp)
        # expiry_timestamp is None if never expires, else float (seconds since epoch)
        self._data: Dict[bytes, Tuple[bytes, Optional[float]]] = {}

    def _is_expired(self, entry: Tuple[bytes, Optional[float]]) -> bool:
        """Check if an entry is expired (if expiry is set and now > expiry)."""
        value, expiry = entry
        if expiry is None:
            return False
        return time.time() > expiry

    def _clean_expired(self, key: bytes) -> bool:
        """Remove key if expired; return True if key existed and was expired."""
        entry = self._data.get(key)
        if entry is None:
            return False
        if self._is_expired(entry):
            del self._data[key]
            return True
        return False

    def set(self, key: bytes, value: bytes, expiry: Optional[float] = None) -> None:
        """Store a key‑value pair with optional expiry (Unix timestamp)."""
        self._data[key] = (value, expiry)

    def get(self, key: bytes) -> Optional[bytes]:
        """Retrieve a value; return None if key does not exist or is expired."""
        entry = self._data.get(key)
        if entry is None:
            return None
        if self._is_expired(entry):
            del self._data[key]
            return None
        return entry[0]

    def delete(self, key: bytes) -> bool:
        """Delete a key; return True if it existed (even if expired)."""
        if key in self._data:
            del self._data[key]
            return True
        return False

    def exists(self, key: bytes) -> bool:
        """Check if a key exists and is not expired."""
        entry = self._data.get(key)
        if entry is None:
            return False
        if self._is_expired(entry):
            del self._data[key]
            return False
        return True

    def incr(self, key: bytes, amount: int = 1) -> int:
        """
        Increment the integer value stored at key by amount.
        If key does not exist, treat it as 0 before incrementing.
        Returns the new value.
        Raises ValueError if the existing value is not a valid integer.
        """
        # Get current value (handles expiry automatically)
        current = self.get(key)
        if current is None:
            new_value = amount
        else:
            try:
                int_val = int(current.decode())
            except (ValueError, UnicodeDecodeError):
                # Re-raise with a clear message
                raise ValueError("Value is not an integer")
            new_value = int_val + amount
        # Store back as bytes, preserving expiry (None, since we're overwriting)
        self._data[key] = (str(new_value).encode(), None)
        return new_value

    def mset(self, mapping: Dict[bytes, bytes]) -> None:
        """Set multiple keys at once (no expiry)."""
        for key, value in mapping.items():
            self._data[key] = (value, None)

    def mget(self, keys: List[bytes]) -> List[Optional[bytes]]:
        """Get multiple keys; return a list of values (or None for missing/expired)."""
        return [self.get(key) for key in keys]

    def expire(self, key: bytes, seconds: int) -> bool:
        """
        Set expiration on an existing key (in seconds from now).
        Returns True if key exists and expiration was set, False otherwise.
        """
        entry = self._data.get(key)
        if entry is None:
            return False
        # Check if key is already expired
        if self._is_expired(entry):
            del self._data[key]
            return False
        # Set expiry
        expiry_time = time.time() + seconds
        value = entry[0]
        self._data[key] = (value, expiry_time)
        return True

    def get_ttl(self, key: bytes) -> int:
        """
        Return the TTL (time to live) in seconds for a key.
        Returns -1 if key exists but has no expiration.
        Returns -2 if key does not exist or is expired.
        """
        entry = self._data.get(key)
        if entry is None:
            return -2
        value, expiry = entry
        if expiry is None:
            return -1
        remaining = expiry - time.time()
        if remaining <= 0:
            # Expired – remove it
            del self._data[key]
            return -2
        return int(remaining)

    def get_expired_keys(self) -> List[bytes]:
        """Return a list of keys that have expired (for background cleanup)."""
        expired = []
        now = time.time()
        for key, (value, expiry) in self._data.items():
            if expiry is not None and now > expiry:
                expired.append(key)
        return expired

    def delete_expired_keys(self) -> int:
        """Delete all expired keys and return the count."""
        expired = self.get_expired_keys()
        for key in expired:
            del self._data[key]
        return len(expired)