"""
Set operations for Storage.
"""
from .data_store import DataStore, type_name


class SetStore:
    def __init__(self, data_store: DataStore, eviction_policy=None):
        self._data = data_store
        self._eviction_policy = eviction_policy

    def _ensure_set(self, key: bytes) -> set:
        entry = self._data.get_entry(key)
        if entry is None:
            new_set = set()
            self._data.set_entry(key, new_set, None)
            if self._eviction_policy:
                self._eviction_policy.add_set_memory(key, new_set)
            return new_set
        if self._data._is_expired(entry):
            self._data.delete_entry(key)
            if self._eviction_policy:
                self._eviction_policy.remove_lru(key)
            new_set = set()
            self._data.set_entry(key, new_set, None)
            if self._eviction_policy:
                self._eviction_policy.add_set_memory(key, new_set)
            return new_set
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a set")
        if self._eviction_policy:
            self._eviction_policy.update_lru(key)
        return value

    def sadd(self, key: bytes, *members: bytes) -> int:
        s = self._ensure_set(key)
        added = 0
        added_size = 0
        for m in members:
            if m not in s:
                s.add(m)
                added += 1
                if self._eviction_policy:
                    added_size += self._eviction_policy.item_size(m)
        expiry = self._data.get_expiry(key)
        self._data.set_entry(key, s, expiry)
        if self._eviction_policy:
            self._eviction_policy.adjust(key, added_size)
        return added

    def srem(self, key: bytes, *members: bytes) -> int:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return 0
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a set")
        removed = 0
        removed_size = 0
        for m in members:
            if m in value:
                value.remove(m)
                removed += 1
                if self._eviction_policy:
                    removed_size += self._eviction_policy.item_size(m)
        if not value:
            self._data.delete_entry(key)
            if self._eviction_policy:
                self._eviction_policy.remove_lru(key)
        else:
            self._data.set_entry(key, value, expiry)
            if self._eviction_policy:
                self._eviction_policy.adjust(key, -removed_size)
        return removed

    def smembers(self, key: bytes) -> set:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return set()
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a set")
        if self._eviction_policy:
            self._eviction_policy.update_lru(key)
        return value

    def sismember(self, key: bytes, member: bytes) -> bool:
        entry = self._data.get_entry(key)
        if entry is None or self._data._is_expired(entry):
            return False
        value, expiry = entry
        if not isinstance(value, set):
            raise TypeError(f"Key '{key.decode()}' holds a {type_name(value)}, not a set")
        if self._eviction_policy:
            self._eviction_policy.update_lru(key)
        return member in value