from .string_commands import StringCommands
from .list_commands import ListCommands
from .set_commands import SetCommands
from ..protocol import RESPProtocol

from typing import Optional, Any
import asyncio
import inspect


class CommandHandler:
    def __init__(self, storage, aof=None, pubsub=None, metrics=None):
        self.storage = storage
        self.aof = aof
        self.pubsub = pubsub
        self.string = StringCommands(storage, aof, metrics)
        self.list = ListCommands(storage)
        self.set = SetCommands(storage)
        self._current_writer = None
        self.metrics = metrics

        self._commands = {
            # Strings
            b"SET": self.string.do_set,
            b"GET": self.string.do_get,
            b"DEL": self.string.do_del,
            b"EXISTS": self.string.do_exists,
            b"INCR": self.string.do_incr,
            b"DECR": self.string.do_decr,
            b"MSET": self.string.do_mset,
            b"MGET": self.string.do_mget,
            b"PING": self.string.do_ping,
            b"EXPIRE": self.string.do_expire,
            b"TTL": self.string.do_ttl,
            b"PEXPIREAT": self.string.do_pexpireat,
            # Lists
            b"LPUSH": self.list.do_lpush,
            b"RPUSH": self.list.do_rpush,
            b"LPOP": self.list.do_lpop,
            b"RPOP": self.list.do_rpop,
            b"LRANGE": self.list.do_lrange,
            # Sets
            b"SADD": self.set.do_sadd,
            b"SREM": self.set.do_srem,
            b"SMEMBERS": self.set.do_smembers,
            b"SISMEMBER": self.set.do_sismember,
            b"REWRITEAOF": self.string.do_rewriteaof,
            b"PUBLISH": self.do_publish,
            b"UNSUBSCRIBE": self.do_unsubscribe,
            b"INFO": self.do_info,
        }

    def _format_bytes(self, bytes_count: int) -> str:
        """Format bytes into human-readable format."""
        if bytes_count < 1024:
            return f"{bytes_count}B"
        elif bytes_count < 1024 * 1024:
            return f"{bytes_count / 1024:.2f}K"
        elif bytes_count < 1024 * 1024 * 1024:
            return f"{bytes_count / 1024 / 1024:.2f}M"
        else:
            return f"{bytes_count / 1024 / 1024 / 1024:.2f}G"

    async def execute(self, command_parts: list[bytes], writer: Optional[asyncio.StreamWriter] = None, skip_aof: bool = False) -> Any:
        if not command_parts:
            raise ValueError("Empty command")
        self._current_writer = writer
        raw_cmd = command_parts[0].upper()
        handler = self._commands.get(raw_cmd)
        if handler is None:
            self._current_writer = None
            raise ValueError(f"Unknown command: {raw_cmd.decode()}")
        # Check the argument count against the handler's signature first,
        # so a missing argument isn't reported as a Python TypeError.
        try:
            inspect.signature(handler).bind(*command_parts[1:])
        except TypeError:
            self._current_writer = None
            raise ValueError(
                f"wrong number of arguments for '{raw_cmd.decode().lower()}' command"
            )
        try:
            result = await handler(*command_parts[1:])
        finally:
            self._current_writer = None
        return result


    async def do_publish(self, channel: bytes, message: bytes) -> int:
        return await self.pubsub.publish(channel.decode(), message)

    async def do_unsubscribe(self, *channels: bytes) -> list[str]:
        """UNSUBSCRIBE [channel ...]"""
        if not channels:
            return await self.pubsub.unsubscribe(self._current_writer)
        channels_str = [c.decode() for c in channels]
        return await self.pubsub.unsubscribe(self._current_writer, channels_str)

    async def do_info(self, *args: bytes) -> str:
        """INFO [section] - returns server information."""
        if not self.metrics:
            raise ValueError("INFO command not available (metrics disabled)")
        # Update memory info from eviction policy
        if self.storage.eviction_policy:
            info = self.metrics.get_info()
            info["used_memory"] = self.storage.eviction_policy.get_current_memory()
            info["used_memory_human"] = self._format_bytes(info["used_memory"])
            # Update keyspace info
            keyspace = self.storage.get_keyspace_info()
            info["db0_keys"] = keyspace["keys"]
            info["db0_expires"] = keyspace["expires"]
            info["db0_avg_ttl"] = keyspace["avg_ttl"]
            # Update metrics with keyspace info
            self.metrics.keys = keyspace["keys"]
            self.metrics.expires = keyspace["expires"]
            self.metrics.avg_ttl = keyspace["avg_ttl"]

        return self.metrics.get_info_string()