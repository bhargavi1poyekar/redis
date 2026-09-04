from .string_commands import StringCommands
from .list_commands import ListCommands
from .set_commands import SetCommands


class CommandHandler:
    def __init__(self, storage, aof=None):
        self.storage = storage
        self.aof = aof
        self.string = StringCommands(storage, aof)
        self.list = ListCommands(storage)
        self.set = SetCommands(storage)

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
        }

    async def execute(self, command_parts: list[bytes], skip_aof: bool = False):
        if not command_parts:
            raise ValueError("Empty command")
        cmd = command_parts[0].upper()
        handler = self._commands.get(cmd)
        if handler is None:
            raise ValueError(f"Unknown command: {cmd.decode()}")
        return await handler(*command_parts[1:])