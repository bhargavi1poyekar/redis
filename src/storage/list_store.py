"""
List operations for Storage.
"""
from typing import List, Optional
from .data_store import DataStore


class ListStore:
    def __init__(self, data_store: DataStore):
        self._data = data_store

    def _ensure_list(self, key: bytes) -> list:
        entry = self._data.get_entry(key)
        if entry is None:
            new_list = []
            self._data.set_entry(key, new_list, None)
            return new_list
        if self._data._is_expired(entry):
            self._data.delete_entry(key)
            new_list = []
            self._data.set_entry(key, new_list, None)
            return new_list
        value, expiry = entry
        if not isinstance(value, list):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a list")
        return value

    def lpush(self, key: bytes, *values: bytes) -> int:
        lst = self._ensure_list(key)
        for v in values:
            lst.insert(0, v)
        # Preserve expiry
        expiry = self._data.get_expiry(key)
        self._data.set_entry(key, lst, expiry)
        return len(lst)

    def rpush(self, key: bytes, *values: bytes) -> int:
        lst = self._ensure_list(key)
        lst.extend(values)
        expiry = self._data.get_expiry(key)
        self._data.set_entry(key, lst, expiry)
        return len(lst)

    def lpop(self, key: bytes, count: int = 1):
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return None
        value, expiry = entry
        if not isinstance(value, list):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a list")
        if not value:
            return None
        popped = []
        for _ in range(min(count, len(value))):
            popped.append(value.pop(0))
        if not value:
            self._data.delete_entry(key)
        else:
            self._data.set_entry(key, value, expiry)
        if count == 1:
            return popped[0] if popped else None
        return popped

    def rpop(self, key: bytes, count: int = 1):
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return None
        value, expiry = entry
        if not isinstance(value, list):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a list")
        if not value:
            return None
        popped = []
        for _ in range(min(count, len(value))):
            popped.append(value.pop())
        if not value:
            self._data.delete_entry(key)
        else:
            self._data.set_entry(key, value, expiry)
        if count == 1:
            return popped[0] if popped else None
        return popped

    def lrange(self, key: bytes, start: int, stop: int) -> List[bytes]:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return []
        value, expiry = entry
        if not isinstance(value, list):
            raise TypeError(f"Key '{key.decode()}' holds a {type(value).__name__}, not a list")
        length = len(value)
        if start < 0:
            start = length + start
        if stop < 0:
            stop = length + stop
        start = max(0, start)
        stop = min(length - 1, stop)
        if start > stop:
            return []
        return value[start:stop+1]