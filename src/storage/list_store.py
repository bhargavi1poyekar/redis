"""
List operations for Storage.
"""
from collections import deque
from itertools import islice
from typing import List, Optional
from .data_store import DataStore, type_name


class ListStore:
    def __init__(self, data_store: DataStore, eviction_policy=None):
        self._data = data_store
        self._eviction_policy = eviction_policy

    def _ensure_list(self, key: bytes) -> deque:
        entry = self._data.get_entry(key)
        if entry is None:
            new_list = deque()
            self._data.set_entry(key, new_list, None)
            if self._eviction_policy:
                self._eviction_policy.add_list_memory(key, new_list)
            return new_list
        if self._data._is_expired(entry):
            self._data.delete_entry(key)
            if self._eviction_policy:
                self._eviction_policy.remove_lru(key)
            new_list = deque()
            self._data.set_entry(key, new_list, None)
            if self._eviction_policy:
                self._eviction_policy.add_list_memory(key, new_list)
            return new_list
        value, expiry = entry
        if not isinstance(value, deque):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a list")
        if self._eviction_policy:
            self._eviction_policy.update_lru(key)
        return value

    def lpush(self, key: bytes, *values: bytes) -> int:
        lst = self._ensure_list(key)
        for v in values:
            lst.appendleft(v)
        expiry = self._data.get_expiry(key)
        self._data.set_entry(key, lst, expiry)
        if self._eviction_policy:
            # Subtract old memory, add new
            self._eviction_policy.subtract_memory(key, lst)
            self._eviction_policy.add_list_memory(key, lst)
        return len(lst)

    def rpush(self, key: bytes, *values: bytes) -> int:
        lst = self._ensure_list(key)
        lst.extend(values)
        expiry = self._data.get_expiry(key)
        self._data.set_entry(key, lst, expiry)
        if self._eviction_policy:
            self._eviction_policy.subtract_memory(key, lst)
            self._eviction_policy.add_list_memory(key, lst)
        return len(lst)

    def lpop(self, key: bytes, count: int = 1):
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return None
        value, expiry = entry
        if not isinstance(value, deque):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a list")
        if not value:
            return None
        popped = []
        for _ in range(min(count, len(value))):
            popped.append(value.popleft())
        if not value:
            self._data.delete_entry(key)
            if self._eviction_policy:
                self._eviction_policy.remove_lru(key)
        else:
            self._data.set_entry(key, value, expiry)
            if self._eviction_policy:
                self._eviction_policy.subtract_memory(key, value)
                self._eviction_policy.add_list_memory(key, value)
        if count == 1:
            return popped[0] if popped else None
        return popped

    def rpop(self, key: bytes, count: int = 1):
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return None
        value, expiry = entry
        if not isinstance(value, deque):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a list")
        if not value:
            return None
        popped = []
        for _ in range(min(count, len(value))):
            popped.append(value.pop())
        if not value:
            self._data.delete_entry(key)
            if self._eviction_policy:
                self._eviction_policy.remove_lru(key)
        else:
            self._data.set_entry(key, value, expiry)
            if self._eviction_policy:
                self._eviction_policy.subtract_memory(key, value)
                self._eviction_policy.add_list_memory(key, value)
        if count == 1:
            return popped[0] if popped else None
        return popped

    def lrange(self, key: bytes, start: int, stop: int) -> List[bytes]:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return []
        value, expiry = entry
        if not isinstance(value, deque):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a list")
        if self._eviction_policy:
            self._eviction_policy.update_lru(key)
        length = len(value)
        if start < 0:
            start = length + start
        if stop < 0:
            stop = length + stop
        start = max(0, start)
        stop = min(length - 1, stop)
        if start > stop:
            return []
        return list(islice(value, start, stop + 1))