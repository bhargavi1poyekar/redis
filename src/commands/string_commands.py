import time
from typing import List


class StringCommands:
    def __init__(self, storage, aof=None, metrics=None):
        self.storage = storage
        self.aof = aof
        self.metrics = metrics

    async def do_set(self, *args: bytes) -> str:
        """
        SET key value [EX seconds]
        
        Supports:
        - SET key value
        - SET key value EX seconds
        - SET key value with spaces (multiple arguments are joined)
        """
        if len(args) < 2:
            raise ValueError("SET requires at least 2 arguments: key and value")
        
        key = args[0]
        # Value is everything from args[1] onwards, EX is special
        # But we need to detect if the last two arguments are "EX" + seconds
        # or if there are extra arguments that are part of the value.
        
        # Check for EX option
        expiry = None
        if len(args) >= 3 and args[-2].upper() == b"EX":
            # EX is present: args = [key, ...value parts..., EX, seconds]
            try:
                secs = int(args[-1])
            except ValueError:
                raise ValueError("Invalid seconds value for EX")
            if secs < 0:
                raise ValueError("Seconds must be positive")
            expiry = time.time() + secs
            # Value is everything between key and EX
            value_parts = args[1:-2]
        else:
            # No EX: value is all remaining arguments
            value_parts = args[1:]
        
        if not value_parts:
            raise ValueError("SET requires a non-empty value")
        
        # Join all value parts with spaces (to handle values with spaces)
        value = b" ".join(value_parts)
        self.storage.set(key, value, expiry)
        return "OK"

    async def do_get(self, key: bytes):
        result = self.storage.get(key)
        if self.metrics:
            if result is not None:
                self.metrics.record_hit()
            else:
                self.metrics.record_miss()
        return result

    async def do_del(self, *keys: bytes) -> int:
        deleted = 0
        for key in keys:
            if self.storage.delete(key):
                deleted += 1
        return deleted

    async def do_exists(self, *keys: bytes) -> int:
        return sum(1 for key in keys if self.storage.exists(key))

    async def do_incr(self, key: bytes) -> int:
        return self.storage.incr(key, 1)

    async def do_decr(self, key: bytes) -> int:
        return self.storage.incr(key, -1)

    async def do_mset(self, *args: bytes) -> str:
        if len(args) % 2 != 0:
            raise ValueError("MSET requires even number of arguments")
        mapping = {args[i]: args[i+1] for i in range(0, len(args), 2)}
        self.storage.mset(mapping)
        return "OK"

    async def do_mget(self, *keys: bytes) -> List:
        return self.storage.mget(list(keys))

    async def do_ping(self) -> str:
        return "PONG"

    async def do_expire(self, key: bytes, seconds: bytes) -> int:
        try:
            secs = int(seconds)
        except ValueError:
            raise ValueError("Invalid seconds")
        if secs < 0:
            raise ValueError("Seconds must be positive")
        return 1 if self.storage.expire(key, secs) else 0

    async def do_pexpireat(self, key: bytes, at_ms: bytes) -> int:
        """PEXPIREAT key ms: expire at an absolute time in ms since the epoch."""
        try:
            ms = int(at_ms)
        except ValueError:
            raise ValueError("Invalid timestamp")
        return 1 if self.storage.expire_at(key, ms / 1000) else 0

    async def do_ttl(self, key: bytes) -> int:
        return self.storage.get_ttl(key)

    async def do_rewriteaof(self) -> str:
        """Rewrite the AOF file (compact the log)."""
        # We need a reference to the AOF logger.
        # The easiest way is to pass it during initialization.
        # We'll modify CommandHandler to accept an AOF logger.
        if self.aof is None:
            raise ValueError("AOF is not enabled")
        count = await self.aof.rewrite(self.storage)
        return f"OK (rewrote {count} commands)"