"""
Command routing and execution for Redis‑compatible server.
"""
import logging
import time
from typing import List, Any

from .storage import Storage

logger = logging.getLogger(__name__)


class CommandHandler:
    """
    Routes parsed commands to handler methods.
    Uses a registry (dict) for extensibility.
    """
    def __init__(self, storage: Storage):
        self.storage = storage
        # Registry: command name (bytes) -> handler method
        self._commands = {
            b"SET": self.do_set,
            b"GET": self.do_get,
            b"DEL": self.do_del,
            b"EXISTS": self.do_exists,
            b"INCR": self.do_incr,
            b"DECR": self.do_decr,
            b"MSET": self.do_mset,
            b"MGET": self.do_mget,
            b"PING": self.do_ping,
            b"EXPIRE": self.do_expire,   
            b"TTL": self.do_ttl, 
        }

    async def execute(self, command_parts: List[bytes]) -> Any:
        """
        Execute a parsed command.

        Args:
            command_parts: List of bytes, e.g. [b'SET', b'key', b'value']

        Returns:
            A value that can be encoded by RESPProtocol.encode_response().

        Raises:
            ValueError: If command is unknown or arguments are invalid.
        """
        if not command_parts:
            raise ValueError("Empty command")

        cmd = command_parts[0]
        if isinstance(cmd, str):
            cmd = cmd.upper().encode()
        else:
            cmd = cmd.upper()

        handler = self._commands.get(cmd)
        if handler is None:
            raise ValueError(f"Unknown command: {cmd.decode()}")

        # Call the handler with the rest of the arguments
        return await handler(*command_parts[1:])

    # -----------------
    # Handlers
    # -----------------

    async def do_set(self, *args: bytes) -> str:
        """SET key value"""
        if len(args) < 2:
            raise ValueError("SET requires at least 2 arguments: key value")
        key = args[0]
        value = args[1]
        expiry = None
        if len(args) >= 3:
            # Check if EX is present
            if args[2].upper() == b"EX":
                if len(args) != 4:
                    raise ValueError("SET with EX requires exactly 4 arguments")
                try:
                    secs = int(args[3])
                except ValueError:
                    raise ValueError("Invalid seconds value for EX")
                if secs < 0:
                    raise ValueError("Seconds must be positive")
                expiry = time.time() + secs
            else:
                # If third arg is not EX, treat as error? Redis supports options like NX, XX, etc.
                # We'll keep it simple: if extra args exist, raise error.
                raise ValueError("Unsupported option. Only EX is supported.")
        self.storage.set(key, value, expiry)
        return "OK"

    async def do_get(self, key: bytes):
        """GET key -> returns value or None"""
        return self.storage.get(key)

    async def do_del(self, *keys: bytes) -> int:
        """DEL key1 key2 ... -> number of keys deleted"""
        deleted = 0
        for key in keys:
            if self.storage.delete(key):
                deleted += 1
        return deleted

    async def do_exists(self, *keys: bytes) -> int:
        """EXISTS key1 key2 ... -> number of keys that exist"""
        count = 0
        for key in keys:
            if self.storage.exists(key):
                count += 1
        return count

    async def do_incr(self, key: bytes) -> int:
        """INCR key -> increment and return new value"""
        return self.storage.incr(key, 1)

    async def do_decr(self, key: bytes) -> int:
        """DECR key -> decrement and return new value"""
        return self.storage.incr(key, -1)

    async def do_mset(self, *args: bytes) -> str:
        """MSET key value [key value ...]"""
        if len(args) % 2 != 0:
            raise ValueError("MSET requires an even number of arguments")
        mapping = {}
        for i in range(0, len(args), 2):
            mapping[args[i]] = args[i+1]
        self.storage.mset(mapping)
        return "OK"

    async def do_mget(self, *keys: bytes) -> List:
        """MGET key1 key2 ... -> list of values (None for missing)"""
        return self.storage.mget(list(keys))

    async def do_ping(self) -> str:
        """PING -> returns PONG"""
        return "PONG"

    async def do_expire(self, key: bytes, seconds: bytes) -> int:
        """
        EXPIRE key seconds -> 1 if expired set, 0 if key doesn't exist.
        """
        try:
            secs = int(seconds)
        except ValueError:
            raise ValueError("Invalid seconds value")
        if secs < 0:
            raise ValueError("Seconds must be a positive integer")
        success = self.storage.expire(key, secs)
        return 1 if success else 0

    async def do_ttl(self, key: bytes) -> int:
        """
        TTL key -> remaining seconds, -1 if no expiry, -2 if key missing/expired.
        """
        return self.storage.get_ttl(key)