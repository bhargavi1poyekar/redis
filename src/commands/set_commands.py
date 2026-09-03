class SetCommands:
    def __init__(self, storage):
        self.storage = storage

    async def do_sadd(self, key: bytes, *members: bytes) -> int:
        return self.storage.sadd(key, *members)

    async def do_srem(self, key: bytes, *members: bytes) -> int:
        return self.storage.srem(key, *members)

    async def do_smembers(self, key: bytes) -> list:
        return list(self.storage.smembers(key))

    async def do_sismember(self, key: bytes, member: bytes) -> int:
        return 1 if self.storage.sismember(key, member) else 0