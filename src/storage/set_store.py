"""
Set operations for Storage.
"""
from .data_store import DataStore


class SetStore:
    def __init__(self, data_store: DataStore):
        self._data = data_store

    def _ensure_set(self, key: bytes) -> set:
        entry = self._data.get_entry(key)
        if entry is None:
            new_set = set()
            self._data.set_entry(key, new_set, None)
            return new_set
        if self._data._is_expired(entry):
            self._data.delete_entry(key)
            new_set = set()
            self._data.set_entry(key, new_set, None)
            return new_set
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a set")
        return value

    def sadd(self, key: bytes, *members: bytes) -> int:
        s = self._ensure_set(key)
        added = 0
        for m in members:
            if m not in s:
                s.add(m)
                added += 1
        expiry = self._data.get_expiry(key)
        self._data.set_entry(key, s, expiry)
        return added

    def srem(self, key: bytes, *members: bytes) -> int:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return 0
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a set")
        removed = 0
        for m in members:
            if m in value:
                value.remove(m)
                removed += 1
        if not value:
            self._data.delete_entry(key)
        else:
            self._data.set_entry(key, value, expiry)
        return removed

    def smembers(self, key: bytes) -> set:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return set()
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a set")
        return value

    def sismember(self, key: bytes, member: bytes) -> bool:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return False
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a set")
        return member in value