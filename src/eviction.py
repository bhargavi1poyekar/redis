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
        self._lru.pop(key, None)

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

    def add_memory(self, key: bytes, value: bytes) -> None:
        """Add memory usage for a new key-value pair."""
        size = self._estimate_size(key, value)
        self._current_memory += size
        self.update_lru(key)

    def add_list_memory(self, key: bytes, values: list) -> None:
        """Add memory usage for a new list."""
        size = self._estimate_list_size(key, values)
        self._current_memory += size
        self.update_lru(key)

    def add_set_memory(self, key: bytes, values: set) -> None:
        """Add memory usage for a new set."""
        size = self._estimate_set_size(key, values)
        self._current_memory += size
        self.update_lru(key)

    def subtract_memory(self, key: bytes, value: Any) -> None:
        """Subtract memory usage for a deleted key."""
        if isinstance(value, bytes):
            size = self._estimate_size(key, value)
        elif isinstance(value, (list, deque)):
            size = self._estimate_list_size(key, value)
        elif isinstance(value, set):
            size = self._estimate_set_size(key, value)
        else:
            size = 0
        self._current_memory -= size
        if self._current_memory < 0:
            self._current_memory = 0
        self.remove_lru(key)

    def recalculate_memory(self, data: Dict[bytes, tuple]) -> int:
        """
        Recalculate total memory usage from the dataset.
        This is used during AOF rewrite or when we need an accurate count.
        """
        total = 0
        for key, (value, expiry) in data.items():
            if isinstance(value, bytes):
                total += self._estimate_size(key, value)
            elif isinstance(value, (list, deque)):
                total += self._estimate_list_size(key, value)
            elif isinstance(value, set):
                total += self._estimate_set_size(key, value)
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

        # Recalculate memory to ensure it's accurate
        self.recalculate_memory(data)

        if self._current_memory <= self.max_memory:
            return 0

        logger.info(f"Eviction triggered: current={self._current_memory}, max={self.max_memory}")

        evicted = 0
        # Iterate over LRU order (oldest first)
        for key in list(self._lru.keys()):
            if self._current_memory <= self.max_memory:
                break

            # Remove the key from data
            if key in data:
                value, expiry = data[key]
                self.subtract_memory(key, value)
                del data[key]
                evicted += 1
                logger.debug(f"Evicted key: {key}")

        logger.info(f"Evicted {evicted} keys, memory now: {self._current_memory}")
        return evicted

    def get_lru_order(self) -> list:
        """Return keys in LRU order (oldest first) – useful for debugging."""
        return list(self._lru.keys())