"""
LRU eviction policy for MyRedis.
Uses Python dict insertion order for O(1) LRU tracking.
"""
import time
from collections import deque
import logging
from typing import Dict, Optional, Any

logger = logging.getLogger(__name__)


class EvictionPolicy:
    """
    Manages memory usage and LRU eviction.
    Uses Python dict ordering for efficient LRU tracking.
    """
    def __init__(self, max_memory: int = 0):
        """
        Args:
            max_memory: Maximum memory in bytes. 0 = no limit.
        """
        self.max_memory = max_memory
        self._current_memory = 0
        # LRU tracking: keys in order of access (oldest first, newest last)
        self._lru: Dict[bytes, None] = {}
        self._estimate_overhead = 64  # bytes overhead per key-value
        # Estimated size of each key, so usage can be kept up to date with
        # small changes instead of recounting every key on every write.
        self._sizes: Dict[bytes, int] = {}
        # Keys removed by the last evict() call, for the AOF to record.
        self._evicted: list = []

    def set_max_memory(self, max_memory: int) -> None:
        """Update the maximum memory limit."""
        self.max_memory = max_memory

    def get_current_memory(self) -> int:
        """Return the current memory usage in bytes."""
        return self._current_memory

    def update_lru(self, key: bytes) -> None:
        """
        Update LRU order for a key (on access or update).
        Moves the key to the end (most recently used).
        """
        if key in self._lru:
            del self._lru[key]
        self._lru[key] = None

    def remove_lru(self, key: bytes) -> None:
        """Remove a key from LRU tracking (on delete)."""
        self.forget(key)

    def _estimate_size(self, key: bytes, value: bytes) -> int:
        """Estimate memory size of a key-value pair in bytes."""
        return len(key) + len(value) + self._estimate_overhead

    def _estimate_list_size(self, key: bytes, values: list) -> int:
        """Estimate memory size of a list."""
        total = len(key) + self._estimate_overhead * 2
        for v in values:
            total += len(v) + self._estimate_overhead
        return total

    def _estimate_set_size(self, key: bytes, values: set) -> int:
        """Estimate memory size of a set."""
        total = len(key) + self._estimate_overhead * 2
        for v in values:
            total += len(v) + self._estimate_overhead
        return total

    def item_size(self, item: bytes) -> int:
        """Estimated size of one list item or set member."""
        return len(item) + self._estimate_overhead

    def _value_size(self, key: bytes, value: Any) -> int:
        if isinstance(value, bytes):
            return self._estimate_size(key, value)
        if isinstance(value, (list, deque)):
            return self._estimate_list_size(key, value)
        if isinstance(value, set):
            return self._estimate_set_size(key, value)
        return 0

    def track(self, key: bytes, value: Any) -> None:
        """Record a key's whole value (new key, or a value replaced)."""
        size = self._value_size(key, value)
        self._current_memory += size - self._sizes.get(key, 0)
        self._sizes[key] = size
        self.update_lru(key)

    def adjust(self, key: bytes, delta: int) -> None:
        """Record items added to (+) or removed from (-) a list or set."""
        self._current_memory += delta
        self._sizes[key] = self._sizes.get(key, 0) + delta
        self.update_lru(key)

    def forget(self, key: bytes) -> None:
        """A key was deleted, for any reason. Safe to call more than once."""
        self._current_memory -= self._sizes.pop(key, 0)
        self._lru.pop(key, None)

    # Older names, kept for the stores that use them.
    def add_memory(self, key: bytes, value: bytes) -> None:
        self.track(key, value)

    def add_list_memory(self, key: bytes, values: list) -> None:
        self.track(key, values)

    def add_set_memory(self, key: bytes, values: set) -> None:
        self.track(key, values)

    def subtract_memory(self, key: bytes, value: Any) -> None:
        self.forget(key)

    def recalculate_memory(self, data: Dict[bytes, tuple]) -> int:
        """
        Recalculate total memory usage from the dataset.
        This is used during AOF rewrite or when we need an accurate count.
        """
        self._sizes = {key: self._value_size(key, value) for key, (value, _) in data.items()}
        total = sum(self._sizes.values())
        self._current_memory = total
        return total

    def evict(self, data: Dict[bytes, tuple]) -> int:
        """
        Evict keys until memory falls below max_memory.
        Uses O(1) deletion from the front of the LRU order.
        Returns the number of keys evicted.
        """
        if self.max_memory <= 0:
            return 0

        # Usage is kept up to date by track/adjust/forget, so there's no
        # need to recount every key here (that made every write O(n)).
        if self._current_memory <= self.max_memory:
            return 0

        logger.info(f"Eviction triggered: current={self._current_memory}, max={self.max_memory}")

        evicted = 0
        self._evicted = []
        # Oldest first (the front of the dict). Stop as soon as we're back
        # under the limit, without copying the whole LRU order.
        while self._current_memory > self.max_memory and self._lru:
            key = next(iter(self._lru))
            if key in data:
                del data[key]
                self._evicted.append(key)
                evicted += 1
                logger.debug(f"Evicted key: {key}")
            self.forget(key)

        logger.info(f"Evicted {evicted} keys, memory now: {self._current_memory}")
        return evicted

    def take_evicted(self) -> list:
        """Return the keys evicted since the last call, and clear the list."""
        evicted, self._evicted = self._evicted, []
        return evicted

    def get_lru_order(self) -> list:
        """Return keys in LRU order (oldest first) – useful for debugging."""
        return list(self._lru.keys())