"""
Tests for TTL / expiration features.
"""
import asyncio
import time
import pytest

from src.storage import Storage
from src.commands.handler import CommandHandler


class TestTTLStorage:
    def test_set_with_expiry(self):
        s = Storage()
        expiry = time.time() + 10
        s.set(b"key", b"value", expiry)
        assert s.get(b"key") == b"value"

        # Simulate expiration by moving time forward (we can't easily mock time, so we'll just test logic)
        # We'll test with a separate method.

    def test_get_expired(self):
        s = Storage()
        # Set expiry in the past
        past_expiry = time.time() - 1
        s.set(b"key", b"value", past_expiry)
        # Should be None
        assert s.get(b"key") is None
        # Key should be removed
        assert s.exists(b"key") is False

    def test_expire_command(self):
        s = Storage()
        s.set(b"key", b"value")
        success = s.expire(b"key", 10)
        assert success is True
        # TTL should be around 10 seconds
        ttl = s.get_ttl(b"key")
        assert 9 <= ttl <= 11

    def test_expire_missing_key(self):
        s = Storage()
        success = s.expire(b"missing", 10)
        assert success is False

    def test_ttl_no_expiry(self):
        s = Storage()
        s.set(b"key", b"value")
        assert s.get_ttl(b"key") == -1

    def test_ttl_missing_key(self):
        s = Storage()
        assert s.get_ttl(b"missing") == -2

    def test_ttl_expired(self):
        s = Storage()
        past_expiry = time.time() - 1
        s.set(b"key", b"value", past_expiry)
        assert s.get_ttl(b"key") == -2  # removed

    def test_delete_expired_keys(self):
        s = Storage()
        s.set(b"a", b"1", time.time() + 10)  # will not expire
        s.set(b"b", b"2", time.time() - 1)   # expired
        s.set(b"c", b"3", time.time() - 2)   # expired
        count = s.delete_expired_keys()
        assert count == 2
        assert s.exists(b"a") is True
        assert s.exists(b"b") is False
        assert s.exists(b"c") is False


@pytest.mark.asyncio
class TestTTLCommands:
    async def test_expire_command(self, command_handler):
        await command_handler.execute([b"SET", b"key", b"value"])
        result = await command_handler.execute([b"EXPIRE", b"key", b"10"])
        assert result == 1
        ttl = await command_handler.execute([b"TTL", b"key"])
        assert 9 <= ttl <= 11

    async def test_expire_nonexistent(self, command_handler):
        result = await command_handler.execute([b"EXPIRE", b"missing", b"10"])
        assert result == 0

    async def test_ttl_no_expiry(self, command_handler):
        await command_handler.execute([b"SET", b"key", b"value"])
        ttl = await command_handler.execute([b"TTL", b"key"])
        assert ttl == -1

    async def test_ttl_missing(self, command_handler):
        ttl = await command_handler.execute([b"TTL", b"missing"])
        assert ttl == -2

    async def test_set_with_ex(self, command_handler):
        result = await command_handler.execute([b"SET", b"key", b"value", b"EX", b"10"])
        assert result == "OK"
        ttl = await command_handler.execute([b"TTL", b"key"])
        assert 9 <= ttl <= 11

    async def test_set_without_ex_no_expiry(self, command_handler):
        await command_handler.execute([b"SET", b"key", b"value"])
        ttl = await command_handler.execute([b"TTL", b"key"])
        assert ttl == -1

    async def test_set_invalid_ex_seconds(self, command_handler):
        with pytest.raises(ValueError, match="Invalid seconds"):
            await command_handler.execute([b"SET", b"key", b"value", b"EX", b"notanumber"])

@pytest.mark.asyncio
class TestTTLEdgeCases:
    async def test_ttl_rounds_partial_seconds_up(self, command_handler):
        # 9.5 s left must report 10, so a fresh "EX 10" doesn't show 9
        command_handler.storage.set(b"k", b"v", time.time() + 9.5)
        assert await command_handler.execute([b"TTL", b"k"]) == 10

    async def test_incr_keeps_existing_expiry(self, command_handler):
        await command_handler.execute([b"SET", b"hits", b"0", b"EX", b"10"])
        assert await command_handler.execute([b"INCR", b"hits"]) == 1
        assert await command_handler.execute([b"TTL", b"hits"]) == 10

    async def test_incr_on_expired_key_starts_fresh_without_expiry(self, command_handler):
        command_handler.storage.set(b"hits", b"41", time.time() - 1)
        assert await command_handler.execute([b"INCR", b"hits"]) == 1
        assert await command_handler.execute([b"TTL", b"hits"]) == -1

    async def test_expire_does_not_revive_expired_key(self, command_handler):
        command_handler.storage.set(b"ghost", b"boo", time.time() - 1)
        assert await command_handler.execute([b"EXPIRE", b"ghost", b"100"]) == 0
        assert await command_handler.execute([b"GET", b"ghost"]) is None

    async def test_del_does_not_count_expired_key(self, command_handler):
        command_handler.storage.set(b"old", b"v", time.time() - 1)
        command_handler.storage.set(b"live", b"v")
        assert await command_handler.execute([b"DEL", b"old", b"live"]) == 1
        assert b"old" not in command_handler.storage._data_store._data
