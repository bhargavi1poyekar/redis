"""
Tests for Redis list commands (LPUSH, RPUSH, LPOP, RPOP, LRANGE).
"""
import pytest

from src.storage import Storage
from src.commands import CommandHandler


class TestListStorage:
    def test_lpush_rpush(self):
        s = Storage()
        assert s.lpush(b"list", b"a", b"b") == 2
        assert s.lrange(b"list", 0, -1) == [b"b", b"a"]  # LPUSH prepends in reverse order
        assert s.rpush(b"list", b"c", b"d") == 4
        assert s.lrange(b"list", 0, -1) == [b"b", b"a", b"c", b"d"]

    def test_lpop(self):
        s = Storage()
        s.rpush(b"list", b"a", b"b", b"c")
        assert s.lpop(b"list") == b"a"
        assert s.lpop(b"list", 2) == [b"b", b"c"]
        assert s.lpop(b"list") is None

    def test_rpop(self):
        s = Storage()
        s.rpush(b"list", b"a", b"b", b"c")
        assert s.rpop(b"list") == b"c"
        assert s.rpop(b"list", 2) == [b"b", b"a"]
        assert s.rpop(b"list") is None

    def test_lrange(self):
        s = Storage()
        s.rpush(b"list", b"a", b"b", b"c", b"d", b"e")
        assert s.lrange(b"list", 0, 2) == [b"a", b"b", b"c"]
        assert s.lrange(b"list", 1, 3) == [b"b", b"c", b"d"]
        assert s.lrange(b"list", -2, -1) == [b"d", b"e"]
        assert s.lrange(b"list", 0, -1) == [b"a", b"b", b"c", b"d", b"e"]
        assert s.lrange(b"list", 10, 20) == []

    def test_lrange_negative_indices(self):
        s = Storage()
        s.rpush(b"list", b"a", b"b", b"c")
        assert s.lrange(b"list", -2, -1) == [b"b", b"c"]
        assert s.lrange(b"list", -1, -2) == []  # start > stop

    def test_wrong_type_for_list(self):
        s = Storage()
        s.set(b"key", b"value")
        with pytest.raises(TypeError, match="not a list"):
            s.lpush(b"key", b"x")


@pytest.mark.asyncio
class TestListCommands:
    async def test_lpush_rpush(self, command_handler):
        await command_handler.execute([b"LPUSH", b"list", b"a", b"b"])
        await command_handler.execute([b"RPUSH", b"list", b"c"])
        res = await command_handler.execute([b"LRANGE", b"list", b"0", b"-1"])
        assert res == [b"b", b"a", b"c"]

    async def test_lpop(self, command_handler):
        await command_handler.execute([b"LPUSH", b"list", b"a", b"b", b"c"])
        res = await command_handler.execute([b"LPOP", b"list"])
        assert res == b"c"
        res = await command_handler.execute([b"LPOP", b"list", b"2"])
        assert res == [b"b", b"a"]

    async def test_rpop(self, command_handler):
        await command_handler.execute([b"LPUSH", b"list", b"a", b"b", b"c"])
        res = await command_handler.execute([b"RPOP", b"list"])
        assert res == b"a"
        res = await command_handler.execute([b"RPOP", b"list", b"2"])
        assert res == [b"b", b"c"]

    async def test_lrange(self, command_handler):
        await command_handler.execute([b"LPUSH", b"list", b"a", b"b", b"c", b"d", b"e"])
        res = await command_handler.execute([b"LRANGE", b"list", b"0", b"2"])
        assert res == [b"e", b"d", b"c"]

    async def test_wrong_type_error(self, command_handler):
        await command_handler.execute([b"SET", b"key", b"value"])
        with pytest.raises(TypeError):
            await command_handler.execute([b"LPUSH", b"key", b"x"])

class TestListEdgeCases:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("cmd", [b"LPUSH", b"RPUSH"])
    async def test_push_without_values_is_an_error(self, command_handler, cmd):
        with pytest.raises(ValueError, match="wrong number of arguments"):
            await command_handler.execute([cmd, b"empty"])
        assert await command_handler.execute([b"EXISTS", b"empty"]) == 0

    def test_queue_operations_do_not_slow_down_with_size(self):
        """LPUSH/LPOP must not shift every element (they did with a Python list)."""
        import time
        def cost(n):
            s = Storage()
            s.rpush(b"q", *[b"x"] * n)
            t = time.perf_counter()
            for _ in range(2000):
                s.lpush(b"q", b"y")
                s.lpop(b"q")
            return time.perf_counter() - t
        small, big = cost(1_000), cost(200_000)
        assert big < small * 5, (small, big)

    def test_lrange_and_wrongtype_message(self):
        s = Storage()
        s.rpush(b"l", b"a", b"b", b"c")
        assert s.lrange(b"l", 1, -1) == [b"b", b"c"]
        with pytest.raises(TypeError, match="holds a list, not a string"):
            s.get(b"l")
