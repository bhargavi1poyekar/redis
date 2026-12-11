import time
from typing import Optional, List, Dict, Set, Any

from .data_store import DataStore
from .string_store import StringStore
from .list_store import ListStore
from .set_store import SetStore


class Storage:
    def __init__(self, eviction_policy=None):
        self._data_store = DataStore()
        self.eviction_policy = eviction_policy
        self.string = StringStore(self._data_store, eviction_policy)
        self.list_store = ListStore(self._data_store, eviction_policy)
        self.set_store = SetStore(self._data_store, eviction_policy)
        if eviction_policy:
            # Every deletion (DEL, expiry, cleanup) updates the memory count
            eviction_policy.recalculate_memory(self._data_store._data)
            self._data_store.on_delete = eviction_policy.forget

    def _check_and_evict(self) -> None:
        """Trigger eviction if policy is set."""
        if self.eviction_policy:
            self.eviction_policy.evict(self._data_store._data)

    # --- String methods ---
    def set(self, key: bytes, value: bytes, expiry: Optional[float] = None) -> None:
        self.string.set(key, value, expiry)
        self._check_and_evict()

    def get(self, key: bytes) -> Optional[bytes]:
        return self.string.get(key)

    def delete(self, key: bytes) -> bool:
        return self.string.delete(key)

    def exists(self, key: bytes) -> bool:
        return self.string.exists(key)

    # Eviction is checked after each write, so it sees the new data, and
    # anything it evicts can be logged to the AOF after the command.
    def incr(self, key: bytes, amount: int = 1) -> int:
        result = self.string.incr(key, amount)
        self._check_and_evict()
        return result

    def mset(self, mapping: Dict[bytes, bytes]) -> None:
        self.string.mset(mapping)
        self._check_and_evict()

    def mget(self, keys: List[bytes]) -> List[Optional[bytes]]:
        return self.string.mget(keys)

    # --- TTL methods ---
    def expire(self, key: bytes, seconds: int) -> bool:
        expiry = time.time() + seconds
        return self._data_store.set_expiry(key, expiry)

    def expire_at(self, key: bytes, timestamp: float) -> bool:
        """Set an absolute expiry time (seconds since the epoch)."""
        return self._data_store.set_expiry(key, timestamp)

    def get_expiry(self, key: bytes) -> Optional[float]:
        """Absolute expiry time of a key, or None."""
        return self._data_store.get_expiry(key)

    def get_ttl(self, key: bytes) -> int:
        return self._data_store.get_ttl(key)

    def delete_expired_keys(self) -> int:
        return self._data_store.delete_expired_keys()

    def get_all_entries(self) -> Dict[bytes, tuple]:
        return self._data_store.get_all_entries()

    # --- List methods ---
    def lpush(self, key: bytes, *values: bytes) -> int:
        result = self.list_store.lpush(key, *values)
        self._check_and_evict()
        return result

    def rpush(self, key: bytes, *values: bytes) -> int:
        result = self.list_store.rpush(key, *values)
        self._check_and_evict()
        return result

    def lpop(self, key: bytes, count: int = 1):
        return self.list_store.lpop(key, count)

    def rpop(self, key: bytes, count: int = 1):
        return self.list_store.rpop(key, count)

    def lrange(self, key: bytes, start: int, stop: int) -> List[bytes]:
        return self.list_store.lrange(key, start, stop)

    # --- Set methods ---
    def sadd(self, key: bytes, *members: bytes) -> int:
        result = self.set_store.sadd(key, *members)
        self._check_and_evict()
        return result

    def srem(self, key: bytes, *members: bytes) -> int:
        return self.set_store.srem(key, *members)

    def smembers(self, key: bytes) -> Set[bytes]:
        return self.set_store.smembers(key)

    def sismember(self, key: bytes, member: bytes) -> bool:
        return self.set_store.sismember(key, member)

    def get_all_entries(self) -> Dict[bytes, tuple[Any, Optional[float]]]:
        """Return all stored data for AOF rewriting."""
        return self._data_store.get_all_entries()

    def get_keyspace_info(self) -> Dict[str, Any]:
        """Return keyspace statistics."""
        data = self._data_store._data
        total_keys = len(data)
        expired = self.delete_expired_keys()  # clean up expired first
        # Count keys with TTL
        keys_with_ttl = 0
        total_ttl = 0
        for key, (value, expiry) in data.items():
            if expiry is not None and expiry > time.time():
                keys_with_ttl += 1
                total_ttl += int(expiry - time.time())

        avg_ttl = 0
        if keys_with_ttl > 0:
            avg_ttl = total_ttl // keys_with_ttl

        return {
            "keys": total_keys,
            "expires": keys_with_ttl,
            "avg_ttl": avg_ttl,
        }