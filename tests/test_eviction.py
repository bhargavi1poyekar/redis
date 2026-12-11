"""
Tests for LRU eviction.
"""
import pytest
from src.storage import Storage
from src.eviction import EvictionPolicy


def test_eviction_basic():
    policy = EvictionPolicy(max_memory=600)
    storage = Storage(eviction_policy=policy)

    # Add keys
    storage.set(b"key1", b"x" * 100)
    storage.set(b"key2", b"y" * 100)
    storage.set(b"key3", b"z" * 100)

    # Access key1 to make it most recent
    storage.get(b"key1")

    # Add a larger key to trigger eviction
    storage.set(b"key4", b"a" * 200)

    # key2 should be evicted first because it is the oldest
    assert storage.get(b"key2") is None

    # Recently accessed key1 should remain
    assert storage.get(b"key1") is not None

    # Newly added key4 should remain
    assert storage.get(b"key4") is not None


def test_no_eviction_if_no_limit():
    policy = EvictionPolicy(max_memory=0)
    storage = Storage(eviction_policy=policy)

    for i in range(100):
        storage.set(f"key{i}".encode(), b"x" * 1000)

    for i in range(100):
        assert storage.get(f"key{i}".encode()) is not None

def test_memory_count_stays_exact_without_recounting():
    import time
    policy = EvictionPolicy(max_memory=10_000_000)
    storage = Storage(eviction_policy=policy)
    storage.set(b"s", b"hello")
    storage.set(b"s", b"a longer value")        # overwrite
    storage.incr(b"n"); storage.incr(b"n")
    storage.rpush(b"q", b"a", b"b", b"c"); storage.lpush(b"q", b"z"); storage.lpop(b"q")
    storage.sadd(b"tags", b"x", b"y"); storage.srem(b"tags", b"x")
    storage.set(b"gone", b"bye"); storage.delete(b"gone")
    storage.set(b"temp", b"v", time.time() - 1)  # already expired
    storage.delete_expired_keys()               # the cleanup loop's job

    data = storage._data_store._data
    assert policy.get_current_memory() == EvictionPolicy().recalculate_memory(data)
    # No LRU entries left behind for deleted or expired keys
    assert set(policy.get_lru_order()) == set(data)


def test_evicted_keys_are_reported_for_the_aof():
    policy = EvictionPolicy(max_memory=600)
    storage = Storage(eviction_policy=policy)
    for k in (b"a", b"b", b"c"):
        storage.set(k, b"x" * 100)
    storage.get(b"a")
    storage.set(b"d", b"x" * 100)
    assert policy.take_evicted() == [b"b"]
    assert policy.take_evicted() == []
