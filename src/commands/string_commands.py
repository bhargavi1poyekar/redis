import time
from typing import List


class StringCommands:
    def __init__(self, storage):
        self.storage = storage

    async def do_set(self, *args: bytes) -> str:
        if len(args) < 2:
            raise ValueError("SET requires at least 2 arguments")
        key, value = args[0], args[1]
        expiry = None
        if len(args) >= 3:
            if args[2].upper() == b"EX":
                if len(args) != 4:
                    raise ValueError("SET with EX requires 4 arguments")
                try:
                    secs = int(args[3])
                except ValueError:
                    raise ValueError("Invalid seconds value")
                if secs < 0:
                    raise ValueError("Seconds must be positive")
                expiry = time.time() + secs
            else:
                raise ValueError("Unsupported option. Only EX is supported.")
        self.storage.set(key, value, expiry)
        return "OK"

    async def do_get(self, key: bytes):
        return self.storage.get(key)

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

    async def do_ttl(self, key: bytes) -> int:
        return self.storage.get_ttl(key)