"""
String/bytes operations for Storage.
"""
import re
from typing import Optional, Dict, List
from .data_store import DataStore, type_name

_INTEGER = re.compile(rb"-?[0-9]+")


class StringStore:
    def __init__(self, data_store: DataStore, eviction_policy=None):
        self._data = data_store
        self._eviction_policy = eviction_policy

    def set(self, key: bytes, value: bytes, expiry: Optional[float] = None) -> None:
        self._data.set_entry(key, value, expiry)
        if self._eviction_policy:
            self._eviction_policy.add_memory(key, value)

    def get(self, key: bytes) -> Optional[bytes]:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            if entry is not None and self._data._is_expired(entry):
                self._data.delete_entry(key)
                if self._eviction_policy:
                    self._eviction_policy.remove_lru(key)
            return None
        value, _ = entry
        if not isinstance(value, bytes):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a string")
        if self._eviction_policy:
            self._eviction_policy.update_lru(key)
        return value

    def delete(self, key: bytes) -> bool:
        entry = self._data.get_entry(key)
        if entry is not None:
            value, _ = entry
            expired = self._data._is_expired(entry)
            self._data.delete_entry(key)
            if self._eviction_policy:
                self._eviction_policy.subtract_memory(key, value)
            # An expired key was already gone, so it doesn't count as deleted.
            return not expired
        return False

    def exists(self, key: bytes) -> bool:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            if entry is not None and self._data._is_expired(entry):
                self._data.delete_entry(key)
                if self._eviction_policy:
                    self._eviction_policy.remove_lru(key)
            return False
        return True

    def incr(self, key: bytes, amount: int = 1) -> int:
        current = self.get(key)
        if current is None:
            new_value = amount
        else:
            # Only plain ASCII digits with an optional minus sign. Python's
            # int() would also accept " 10 ", "1_000", "+5" and non-ASCII digits.
            if not _INTEGER.fullmatch(current):
                raise ValueError("Value is not an integer")
            new_value = int(current) + amount
        # Keep the key's existing expiry: changing a value doesn't reset its TTL.
        self._data.set_entry(key, str(new_value).encode(), self._data.get_expiry(key))
        if self._eviction_policy:
            self._eviction_policy.add_memory(key, str(new_value).encode())
        return new_value

    def mset(self, mapping: Dict[bytes, bytes]) -> None:
        for key, value in mapping.items():
            self._data.set_entry(key, value, None)
            if self._eviction_policy:
                self._eviction_policy.add_memory(key, value)

    def mget(self, keys: List[bytes]) -> List[Optional[bytes]]:
        result = []
        for key in keys:
            try:
                result.append(self.get(key))
            except TypeError:
                result.append(None)
        return result