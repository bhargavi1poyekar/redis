"""
Main Storage facade that combines String, List, and Set stores.
"""
import time
from typing import Optional, List, Dict, Set, Any

from .data_store import DataStore
from .string_store import StringStore
from .list_store import ListStore
from .set_store import SetStore


class Storage:
    def __init__(self):
        self._data_store = DataStore()
        self.string = StringStore(self._data_store)
        self.list_store = ListStore(self._data_store)
        self.set_store = SetStore(self._data_store)

    # --- String methods ---
    def get(self, key: bytes) -> Optional[bytes]:
        return self.string.get(key)

    def set(self, key: bytes, value: bytes, expiry: Optional[float] = None) -> None:
        return self.string.set(key, value, expiry)

    def delete(self, key: bytes) -> bool:
        return self.string.delete(key)

    def exists(self, key: bytes) -> bool:
        return self.string.exists(key)

    def incr(self, key: bytes, amount: int = 1) -> int:
        return self.string.incr(key, amount)

    def mset(self, mapping: Dict[bytes, bytes]) -> None:
        return self.string.mset(mapping)

    def mget(self, keys: List[bytes]) -> List[Optional[bytes]]:
        return self.string.mget(keys)

    # --- TTL methods ---
    def expire(self, key: bytes, seconds: int) -> bool:
        expiry = seconds + time.time()
        return self._data_store.set_expiry(key, expiry)

    def get_ttl(self, key: bytes) -> int:
        return self._data_store.get_ttl(key)

    def delete_expired_keys(self) -> int:
        return self._data_store.delete_expired_keys()

    # --- List methods ---
    def lpush(self, key: bytes, *values: bytes) -> int:
        return self.list_store.lpush(key, *values)

    def rpush(self, key: bytes, *values: bytes) -> int:
        return self.list_store.rpush(key, *values)

    def lpop(self, key: bytes, count: int = 1):
        return self.list_store.lpop(key, count)

    def rpop(self, key: bytes, count: int = 1):
        return self.list_store.rpop(key, count)

    def lrange(self, key: bytes, start: int, stop: int) -> List[bytes]:
        return self.list_store.lrange(key, start, stop)

    # --- Set methods ---
    def sadd(self, key: bytes, *members: bytes) -> int:
        return self.set_store.sadd(key, *members)

    def srem(self, key: bytes, *members: bytes) -> int:
        return self.set_store.srem(key, *members)

    def smembers(self, key: bytes) -> Set[bytes]:
        return self.set_store.smembers(key)

    def sismember(self, key: bytes, member: bytes) -> bool:
        return self.set_store.sismember(key, member)
    
    def get_all_entries(self) -> Dict[bytes, tuple[Any, Optional[float]]]:
        """Return all stored data for AOF rewriting."""
        return self._data_store.get_all_entries()