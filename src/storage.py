"""
In‑memory key‑value storage for Redis‑compatible server.
"""
import time
from typing import Optional, Dict, Any, Tuple, List, Union


class Storage:
    """
    Simple in‑memory store with optional TTL (to be added later).
    Keys and values are stored as bytes.
    """
    def __init__(self):
        # Main data store: key (bytes) -> value (bytes)
        self._data: Dict[bytes, bytes] = {}

    def set(self, key: bytes, value: bytes) -> None:
        """Store a key‑value pair."""
        self._data[key] = value

    def get(self, key: bytes) -> Optional[bytes]:
        """Retrieve a value; return None if key does not exist."""
        return self._data.get(key)

    def delete(self, key: bytes) -> bool:
        """Delete a key; return True if it existed."""
        if key in self._data:
            del self._data[key]
            return True
        return False

    def exists(self, key: bytes) -> bool:
        """Check if a key exists."""
        return key in self._data

    # For INCR/DECR we'll need to handle integers
    def incr(self, key: bytes, amount: int = 1) -> int:
        """
        Increment the integer value stored at key by amount.
        If key does not exist, treat it as 0 before incrementing.
        Returns the new value.
        Raises ValueError if the existing value is not a valid integer.
        """
        current = self._data.get(key)
        if current is None:
            new_value = amount
        else:
            try:
                int_val = int(current.decode())
            except (ValueError, UnicodeDecodeError):
                raise ValueError("Value is not an integer")
            new_value = int_val + amount
        # Store back as bytes
        self._data[key] = str(new_value).encode()
        return new_value

    def mset(self, mapping: Dict[bytes, bytes]) -> None:
        """Set multiple keys at once."""
        self._data.update(mapping)

    def mget(self, keys: List[bytes]) -> List[Optional[bytes]]:
        """Get multiple keys; return a list of values (or None for missing)."""
        return [self._data.get(key) for key in keys]