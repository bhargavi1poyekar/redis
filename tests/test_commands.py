"""
Integration tests for CommandHandler (business logic layer).
"""
import pytest
from src.commands.handler import CommandHandler
from src.storage import Storage


class TestCommandHandler:
    @pytest.mark.asyncio
    async def test_set_and_get(self, command_handler):
        # SET
        result = await command_handler.execute([b"SET", b"foo", b"bar"])
        assert result == "OK"
        # GET
        result = await command_handler.execute([b"GET", b"foo"])
        assert result == b"bar"
        # GET missing
        result = await command_handler.execute([b"GET", b"missing"])
        assert result is None

    @pytest.mark.asyncio
    async def test_del(self, command_handler):
        command_handler.storage.set(b"a", b"1")
        command_handler.storage.set(b"b", b"2")
        # Delete one key
        result = await command_handler.execute([b"DEL", b"a"])
        assert result == 1
        assert command_handler.storage.get(b"a") is None
        # Delete multiple keys
        result = await command_handler.execute([b"DEL", b"b", b"c"])
        assert result == 1
        assert command_handler.storage.get(b"b") is None

    @pytest.mark.asyncio
    async def test_exists(self, command_handler):
        command_handler.storage.set(b"a", b"1")
        command_handler.storage.set(b"b", b"2")
        result = await command_handler.execute([b"EXISTS", b"a", b"b", b"c"])
        assert result == 2

    @pytest.mark.asyncio
    async def test_incr(self, command_handler):
        result = await command_handler.execute([b"INCR", b"counter"])
        assert result == 1
        result = await command_handler.execute([b"INCR", b"counter"])
        assert result == 2

    @pytest.mark.asyncio
    async def test_decr(self, command_handler):
        command_handler.storage.set(b"counter", b"10")
        result = await command_handler.execute([b"DECR", b"counter"])
        assert result == 9

    @pytest.mark.asyncio
    async def test_mset_and_mget(self, command_handler):
        # MSET
        result = await command_handler.execute([b"MSET", b"a", b"1", b"b", b"2"])
        assert result == "OK"
        # MGET
        result = await command_handler.execute([b"MGET", b"a", b"b", b"c"])
        assert result == [b"1", b"2", None]

    @pytest.mark.asyncio
    async def test_mset_invalid_args(self, command_handler):
        # Odd number of arguments should raise ValueError
        with pytest.raises(ValueError, match="even number"):
            await command_handler.execute([b"MSET", b"a", b"1", b"b"])

    @pytest.mark.asyncio
    async def test_unknown_command(self, command_handler):
        with pytest.raises(ValueError, match="Unknown command: UNKNOWN"):
            await command_handler.execute([b"UNKNOWN"])

    @pytest.mark.asyncio
    async def test_empty_command(self, command_handler):
        with pytest.raises(ValueError, match="Empty command"):
            await command_handler.execute([])

    @pytest.mark.asyncio
    @pytest.mark.parametrize("command", [
        [b"GET"], [b"GET", b"a", b"b"], [b"INCR"], [b"EXPIRE", b"a"], [b"PING", b"x"],
    ])
    async def test_wrong_number_of_arguments(self, command_handler, command):
        name = command[0].decode().lower()
        with pytest.raises(ValueError, match=f"wrong number of arguments for '{name}' command"):
            await command_handler.execute(command)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("value", [b" 10 ", b"1_000", b"+5", "٣".encode(), b"1.5", b""])
    async def test_incr_rejects_values_python_int_would_accept(self, command_handler, value):
        command_handler.storage.set(b"n", value)
        with pytest.raises(ValueError, match="not an integer"):
            await command_handler.execute([b"INCR", b"n"])

    @pytest.mark.asyncio
    async def test_incr_accepts_plain_integers(self, command_handler):
        command_handler.storage.set(b"n", b"-7")
        assert await command_handler.execute([b"INCR", b"n"]) == -6
        assert await command_handler.execute([b"DECR", b"fresh"]) == -1
