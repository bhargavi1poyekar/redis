class ListCommands:
    def __init__(self, storage):
        self.storage = storage

    # "value" is required, so LPUSH/RPUSH with no values is an arity error
    async def do_lpush(self, key: bytes, value: bytes, *values: bytes) -> int:
        return self.storage.lpush(key, value, *values)

    async def do_rpush(self, key: bytes, value: bytes, *values: bytes) -> int:
        return self.storage.rpush(key, value, *values)

    async def do_lpop(self, key: bytes, count: bytes = b"1"):
        try:
            cnt = int(count)
        except ValueError:
            raise ValueError("Invalid count")
        if cnt < 0:
            raise ValueError("Count must be positive")
        return self.storage.lpop(key, cnt)

    async def do_rpop(self, key: bytes, count: bytes = b"1"):
        try:
            cnt = int(count)
        except ValueError:
            raise ValueError("Invalid count")
        if cnt < 0:
            raise ValueError("Count must be positive")
        return self.storage.rpop(key, cnt)

    async def do_lrange(self, key: bytes, start: bytes, stop: bytes) -> list:
        try:
            s, e = int(start), int(stop)
        except ValueError:
            raise ValueError("Invalid range")
        return self.storage.lrange(key, s, e)