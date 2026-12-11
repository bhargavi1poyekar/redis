"""
Tests for Redis set commands (SADD, SREM, SMEMBERS, SISMEMBER).
"""
import pytest
from src.storage import Storage


class TestSetStorage:
    def test_sadd_smembers(self):
        s = Storage()
        assert s.sadd(b"set", b"a", b"b", b"c") == 3
        assert s.smembers(b"set") == {b"a", b"b", b"c"}
        assert s.sadd(b"set", b"a", b"d") == 1  # only 'd' is new
        assert s.smembers(b"set") == {b"a", b"b", b"c", b"d"}

    def test_srem(self):
        s = Storage()
        s.sadd(b"set", b"a", b"b", b"c")
        assert s.srem(b"set", b"a", b"d") == 1  # only 'a' removed
        assert s.smembers(b"set") == {b"b", b"c"}
        assert s.srem(b"set", b"b", b"c") == 2
        assert s.smembers(b"set") == set()

    def test_sismember(self):
        s = Storage()
        s.sadd(b"set", b"a", b"b")
        assert s.sismember(b"set", b"a") is True
        assert s.sismember(b"set", b"c") is False

    def test_wrong_type_for_set(self):
        s = Storage()
        s.set(b"key", b"value")
        with pytest.raises(TypeError, match="not a set"):
            s.sadd(b"key", b"x")


@pytest.mark.asyncio
class TestSetCommands:
    async def test_sadd_smembers(self, command_handler):
        assert await command_handler.execute([b"SADD", b"set", b"a", b"b", b"c"]) == 3
        members = await command_handler.execute([b"SMEMBERS", b"set"])
        assert set(members) == {b"a", b"b", b"c"}

    async def test_srem(self, command_handler):
        await command_handler.execute([b"SADD", b"set", b"a", b"b", b"c"])
        assert await command_handler.execute([b"SREM", b"set", b"a", b"d"]) == 1
        members = await command_handler.execute([b"SMEMBERS", b"set"])
        assert set(members) == {b"b", b"c"}

    async def test_sismember(self, command_handler):
        await command_handler.execute([b"SADD", b"set", b"a", b"b"])
        assert await command_handler.execute([b"SISMEMBER", b"set", b"a"]) == 1
        assert await command_handler.execute([b"SISMEMBER", b"set", b"c"]) == 0

    async def test_wrong_type_error(self, command_handler):
        await command_handler.execute([b"SET", b"key", b"value"])
        with pytest.raises(TypeError):
            await command_handler.execute([b"SADD", b"key", b"x"])

class TestSetEdgeCases:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("cmd", [b"SADD", b"SREM"])
    async def test_without_members_is_an_error(self, command_handler, cmd):
        with pytest.raises(ValueError, match="wrong number of arguments"):
            await command_handler.execute([cmd, b"empty"])
        assert await command_handler.execute([b"EXISTS", b"empty"]) == 0

    def test_wrongtype_message_uses_plain_names(self):
        s = Storage()
        s.set(b"k", b"v")
        with pytest.raises(TypeError, match="holds a string, not a set"):
            s.sadd(b"k", b"m")
