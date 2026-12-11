"""
Unit tests for AOF persistence.
"""
import os
import tempfile
import time
import asyncio
import pytest

from src.persistence import AOFLogger
from src.storage import Storage
from src.commands import CommandHandler
from src.protocol import RESPProtocol

@pytest.mark.asyncio
async def test_aof_replay():
    with tempfile.NamedTemporaryFile(delete=False) as tmp:
        tmp_path = tmp.name

    try:
        # 1. Create logger and log commands
        aof = AOFLogger(filepath=tmp_path, enabled=True, fsync=False)
        await aof.start()

        storage = Storage()
        handler = CommandHandler(storage)

        await aof.log_command([b"SET", b"foo", b"bar"])
        await aof.log_command([b"LPUSH", b"mylist", b"a", b"b"])
        await aof.log_command([b"SADD", b"myset", b"x", b"y"])
        await aof.log_command([b"GET", b"foo"])   # read-only, skipped
        await aof.log_command([b"PING"])          # read-only, skipped

        # Ensure all writes are flushed
        await aof.flush()
        await aof.stop()

        # 2. Replay the file
        new_storage = Storage()
        new_handler = CommandHandler(new_storage)
        new_aof = AOFLogger(filepath=tmp_path, enabled=True)
        count = await new_aof.replay(new_handler)

        assert count == 3
        assert new_storage.get(b"foo") == b"bar"
        assert new_storage.lrange(b"mylist", 0, -1) == [b"b", b"a"]
        assert new_storage.smembers(b"myset") == {b"x", b"y"}

    finally:
        os.unlink(tmp_path)

@pytest.mark.asyncio
async def test_aof_rewrite_manual():
    """
    Test that AOF rewrite correctly compacts the log.
    """
    with tempfile.NamedTemporaryFile(delete=False) as tmp:
        tmp_path = tmp.name

    try:
        # --- 1. Create logger and storage ---
        aof = AOFLogger(filepath=tmp_path, enabled=True, fsync=False)
        await aof.start()

        storage = Storage()
        handler = CommandHandler(storage, aof)

        # --- 2. Log commands with duplicates and list/set operations ---
        # Strings: duplicate SET
        await aof.log_command([b"SET", b"user:1000", b"Alice"])
        await aof.log_command([b"SET", b"user:1000", b"Bob"])  # overwrite
        await aof.log_command([b"SET", b"counter", b"0"])
        await aof.log_command([b"INCR", b"counter"])  # not logged directly, but we'll manually apply to storage
        # Lists: multiple LPUSH and LPOP
        await aof.log_command([b"LPUSH", b"tasks", b"a"])
        await aof.log_command([b"LPUSH", b"tasks", b"b"])
        await aof.log_command([b"LPOP", b"tasks"])  # should remove 'b'
        await aof.log_command([b"RPUSH", b"tasks", b"c"])
        await aof.log_command([b"LPUSH", b"tasks", b"d"])
        # Sets: duplicate SADD and SREM
        await aof.log_command([b"SADD", b"tags", b"python"])
        await aof.log_command([b"SADD", b"tags", b"redis"])
        await aof.log_command([b"SREM", b"tags", b"python"])
        await aof.log_command([b"SADD", b"tags", b"database"])
        # Expiry
        await aof.log_command([b"SET", b"session", b"active"])
        await aof.log_command([b"EXPIRE", b"session", b"10"])

        # Actually apply all commands to storage to match the log
        # (in real usage, the server would have executed them)
        # We'll manually apply the final state to match what the rewrite would see
        storage.set(b"user:1000", b"Bob")
        storage.set(b"counter", b"1")  # after INCR
        # Set session with expiry (using time.time() now)
        expiry = time.time() + 10
        storage.set(b"session", b"active", expiry)
        # List: final state should be [d, a, c]
        storage.list_store.rpush(b"tasks", b"d", b"a", b"c")  # final list
        # Set: final state should be {redis, database}
        storage.set_store.sadd(b"tags", b"redis", b"database")

        # Flush to ensure all logged commands are written
        await aof.flush()

        # --- 3. Verify the original file has all commands ---
        with open(tmp_path, "rb") as f:
            original_content = f.read()
            original_count = original_content.count(b'*')
            # Should be many (SET, LPUSH, RPUSH, etc.) - at least 10 commands
            assert original_count >= 10

        # --- 4. Perform rewrite ---
        count = await aof.rewrite(storage)
        assert count > 0
        assert count <= 6  # Should be compacted to ~6 commands

        # --- 5. Verify compacted file content ---
        with open(tmp_path, "rb") as f:
            compacted = f.read()
            compacted_count = compacted.count(b'*')
            assert compacted_count == count
            assert compacted_count < original_count  # should be smaller

            # Parse compacted file to verify commands
            reader = asyncio.StreamReader()
            reader.feed_data(compacted)
            reader.feed_eof()
            proto = RESPProtocol()
            parsed_commands = []
            while True:
                try:
                    cmd = await proto.read_request(reader)
                    parsed_commands.append(cmd)
                except EOFError:
                    break

            # Verify compacted commands:
            # Should contain SET user:1000 Bob, SET counter 1, RPUSH tasks d a c,
            # SADD tags redis database, SET session active, EXPIRE session ~10
            set_commands = [c for c in parsed_commands if c[0] == b'SET']
            assert len(set_commands) == 3  # user:1000, counter, session
            assert any(c == [b'SET', b'user:1000', b'Bob'] for c in set_commands)
            assert any(c == [b'SET', b'counter', b'1'] for c in set_commands)
            assert any(c == [b'SET', b'session', b'active'] for c in set_commands)

            rpush_commands = [c for c in parsed_commands if c[0] == b'RPUSH']
            assert len(rpush_commands) == 1
            assert rpush_commands[0] == [b'RPUSH', b'tasks', b'd', b'a', b'c']

            sadd_commands = [c for c in parsed_commands if c[0] == b'SADD']
            assert len(sadd_commands) == 1
            assert set(sadd_commands[0][1:]) == {b'tags', b'redis', b'database'}

            # Expiry is written as an absolute time (ms), not relative seconds
            expire_commands = [c for c in parsed_commands if c[0] == b'PEXPIREAT']
            assert len(expire_commands) == 1
            assert expire_commands[0][1] == b'session'
            remaining = int(expire_commands[0][2]) / 1000 - time.time()
            assert 0 < remaining <= 10  # within original TTL

        # --- 6. Stop logger (to flush and close file) ---
        await aof.stop()

        # --- 7. Test replay from compacted file ---
        new_storage = Storage()
        new_handler = CommandHandler(new_storage)
        new_aof = AOFLogger(filepath=tmp_path, enabled=True)
        replay_count = await new_aof.replay(new_handler)
        assert replay_count == count

        # Verify data matches
        assert new_storage.get(b"user:1000") == b"Bob"
        assert new_storage.get(b"counter") == b"1"
        assert new_storage.get(b"session") == b"active"
        ttl_restored = new_storage.get_ttl(b"session")
        assert 0 <= ttl_restored <= 10

        assert new_storage.lrange(b"tasks", 0, -1) == [b"d", b"a", b"c"]
        assert new_storage.smembers(b"tags") == {b"redis", b"database"}

        # --- 8. Test REWRITEAOF command ---
        test_aof = AOFLogger(filepath=tmp_path, enabled=True)
        await test_aof.start()
        test_storage = Storage()
        test_storage.set(b"newkey", b"newvalue")
        test_handler = CommandHandler(test_storage, test_aof)
        result = await test_handler.execute([b"REWRITEAOF"])
        assert result.startswith("OK")
        with open(tmp_path, "rb") as f:
            new_content = f.read()
            new_count = new_content.count(b'*')
            assert new_count >= 1

        await test_aof.stop()

    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


# --------------------------------------------------------------------
# Crash-safety: what reaches the file, and how replay handles it
# --------------------------------------------------------------------
async def _replay_into_new_storage(path):
    storage = Storage()
    count = await AOFLogger(filepath=path, enabled=True).replay(CommandHandler(storage))
    return storage, count


@pytest.mark.asyncio
async def test_failed_write_is_not_logged_and_later_writes_survive(tmp_path):
    from src.server import RedisServer
    path = str(tmp_path / "aof.log")
    aof = AOFLogger(filepath=path, enabled=True)
    await aof.start()
    server = RedisServer(host="127.0.0.1", port=0, aof=aof)
    await server.start()
    port = server._server.sockets[0].getsockname()[1]
    proto = RESPProtocol()
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    for parts in (["SET", "name", "Bhargavi"], ["INCR", "name"], ["SET", "after", "yes"]):
        writer.write(proto.encode_command(parts))
        await writer.drain()
        try:
            await proto.parse_value(reader)
        except ValueError:
            pass  # INCR name fails, as it should
    writer.close()
    await aof.flush()
    await aof.stop()
    await server.close()

    with open(path, "rb") as f:
        assert b"INCR" not in f.read()
    storage, count = await _replay_into_new_storage(path)
    assert count == 2
    assert storage.get(b"after") == b"yes"


@pytest.mark.asyncio
async def test_replay_skips_a_failing_command_and_continues(tmp_path):
    path = tmp_path / "aof.log"
    proto = RESPProtocol()
    path.write_bytes(
        proto.encode_command([b"SET", b"name", b"Bhargavi"])
        + proto.encode_command([b"INCR", b"name"])        # fails on replay
        + proto.encode_command([b"SET", b"after", b"yes"])
    )
    storage, count = await _replay_into_new_storage(str(path))
    assert count == 2
    assert storage.get(b"after") == b"yes"


@pytest.mark.asyncio
async def test_expired_key_stays_expired_after_restart(tmp_path):
    path = str(tmp_path / "aof.log")
    aof = AOFLogger(filepath=path, enabled=True)
    await aof.start()
    storage = Storage()
    handler = CommandHandler(storage)
    for parts in ([b"SET", b"otp", b"482913", b"EX", b"1"], [b"SET", b"session", b"abc"],
                  [b"EXPIRE", b"session", b"100"]):
        await handler.execute(parts)
        await aof.log_command(parts, storage=storage)
    await aof.flush()
    await aof.stop()

    await asyncio.sleep(1.2)  # otp expires while the "server" is down
    restored, _ = await _replay_into_new_storage(path)
    assert restored.get(b"otp") is None
    assert 98 <= restored.get_ttl(b"session") <= 100


@pytest.mark.asyncio
async def test_rewrite_does_not_bring_back_an_expired_key(tmp_path):
    # The key expired a second ago, but nothing has read it and the cleanup
    # loop hasn't run yet, so it is still in memory when the rewrite runs.
    path = str(tmp_path / "aof.log")
    aof = AOFLogger(filepath=path, enabled=True)
    await aof.start()
    storage = Storage()
    storage.set(b"otp", b"482913", time.time() - 1)
    storage.set(b"session", b"abc", time.time() + 100)
    storage.set(b"name", b"Bhargavi")
    await aof.rewrite(storage)
    await aof.stop()

    restored, _ = await _replay_into_new_storage(path)
    assert restored.get(b"otp") is None
    assert restored.get_ttl(b"otp") == -2
    assert restored.get(b"name") == b"Bhargavi"
    assert 98 <= restored.get_ttl(b"session") <= 100


@pytest.mark.asyncio
async def test_restart_keeps_the_keys_that_survived_eviction(tmp_path):
    from src.server import RedisServer
    from src.eviction import EvictionPolicy
    path = str(tmp_path / "aof.log")
    aof = AOFLogger(filepath=path, enabled=True)
    await aof.start()
    server = RedisServer(host="127.0.0.1", port=0, aof=aof,
                         eviction_policy=EvictionPolicy(max_memory=600))  # room for 3 keys
    await server.start()
    port = server._server.sockets[0].getsockname()[1]
    proto = RESPProtocol()
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    for parts in (["SET", "a", "x" * 100], ["SET", "b", "x" * 100], ["SET", "c", "x" * 100],
                  ["GET", "a"], ["SET", "d", "x" * 100]):        # d evicts b, not a
        writer.write(proto.encode_command(parts))
        await writer.drain()
        await proto.parse_value(reader)
    writer.close()
    await aof.flush()
    await aof.stop()
    await server.close()

    storage = Storage(eviction_policy=EvictionPolicy(max_memory=600))
    await AOFLogger(filepath=path, enabled=True).replay(CommandHandler(storage))
    alive = [k for k in (b"a", b"b", b"c", b"d") if storage.exists(k)]
    assert alive == [b"a", b"c", b"d"]


@pytest.mark.asyncio
async def test_fsync_mode_puts_each_write_on_disk(tmp_path):
    """With fsync on, a logged write must reach the file while the logger is
    still running. os.fsync only syncs what Python has already handed to the
    OS, so the writer has to flush its own buffer first."""
    path = tmp_path / "aof.log"
    aof = AOFLogger(filepath=str(path), enabled=True, fsync=True)
    await aof.start()
    try:
        await aof.log_command([b"SET", b"k", b"v"])
        await aof.flush()   # the writer has handled the command
        assert path.read_bytes() == b"*3\r\n$3\r\nSET\r\n$1\r\nk\r\n$1\r\nv\r\n"
    finally:
        await aof.stop()
