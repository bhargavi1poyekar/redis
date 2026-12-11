"""
Tests for monitoring and metrics.
"""
import time
import pytest

from src.metrics import MetricsCollector


def test_metrics_basic():
    m = MetricsCollector()

    m.record_command(b"SET")
    m.record_command(b"GET")
    m.record_command(b"GET")

    m.record_hit()
    m.record_hit()
    m.record_miss()

    m.client_connected()
    m.client_connected()
    m.client_disconnected()

    info = m.get_info()
    assert info["total_commands_processed"] == 3
    assert info["cache_hits"] == 2
    assert info["cache_misses"] == 1
    assert info["connected_clients"] == 1
    assert info["cache_hit_ratio"] == 66.67


@pytest.mark.asyncio
async def test_info_command():
    from src.storage import Storage
    from src.commands import CommandHandler
    from src.metrics import MetricsCollector
    from src.eviction import EvictionPolicy

    storage = Storage(eviction_policy=EvictionPolicy(max_memory=0))
    metrics = MetricsCollector()
    handler = CommandHandler(storage, metrics=metrics)

    # Add some data
    storage.set(b"key1", b"value1")
    storage.set(b"key2", b"value2")
    storage.get(b"key1")  # hit
    storage.get(b"missing")  # miss

    # Record commands
    metrics.record_command(b"GET")
    metrics.record_command(b"SET")

    # Update keyspace info
    keyspace = storage.get_keyspace_info()
    metrics.keys = keyspace["keys"]
    metrics.expires = keyspace["expires"]

    info_str = metrics.get_info_string()
    assert "used_memory" in info_str
    assert "total_commands_processed" in info_str
    assert "cache_hits" in info_str
    assert "db0:keys=" in info_str

@pytest.mark.asyncio
async def test_info_reports_used_memory():
    from src.storage import Storage
    from src.eviction import EvictionPolicy
    from src.metrics import MetricsCollector
    from src.commands import CommandHandler
    policy = EvictionPolicy(max_memory=100 * 1024 * 1024)
    handler = CommandHandler(Storage(eviction_policy=policy), metrics=MetricsCollector())
    await handler.execute([b"SET", b"user:1", b"Bhargavi"])
    info = await handler.execute([b"INFO"])
    assert f"used_memory:{policy.get_current_memory()}" in info
    assert policy.get_current_memory() > 0
