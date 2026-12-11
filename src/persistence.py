"""
Append-Only File (AOF) persistence for MyRedis.
Writes all write commands to a log file for crash recovery.
"""

import time
import asyncio
import logging
import os
from collections import deque
from typing import List, Optional, Set

from .protocol import RESPProtocol

logger = logging.getLogger(__name__)

WRITE_COMMANDS: Set[bytes] = {
    b"SET", b"DEL", b"INCR", b"DECR", b"MSET",
    b"LPUSH", b"RPUSH", b"LPOP", b"RPOP",
    b"SADD", b"SREM", b"EXPIRE", b"PEXPIREAT",
}

# Commands that can set an expiry. After logging one, we also log the key's
# absolute expiry time, so a restart doesn't restart the countdown.
EXPIRY_COMMANDS: Set[bytes] = {b"SET", b"EXPIRE"}

class AOFLogger:
    """
    Asynchronous AOF logger with background writing.

    Commands are queued and written to file by a dedicated task.
    On startup, replay() reads the file and executes all commands.
    """
    def __init__(
        self, 
        filepath: str = "aof.log", 
        enabled: bool = True, 
        fsync: bool = False,
        auto_rewrite_min_size: int = 10 * 1024 * 1024,   
        auto_rewrite_percentage: int = 100,  
    ):
        self.filepath = filepath
        self.enabled = enabled
        self.fsync = fsync
        self.protocol = RESPProtocol()
        self._write_queue = asyncio.Queue()
        self._writer_task: Optional[asyncio.Task] = None

        # Auto-rewrite configuration
        self.auto_rewrite_min_size = auto_rewrite_min_size
        self.auto_rewrite_percentage = auto_rewrite_percentage
        # Initialize last rewrite size as the current file size.
        self._last_rewrite_size = self._get_file_size()

    async def start(self):
        """Start the background writer task."""
        if self.enabled:
            self._writer_task = asyncio.create_task(self._writer_loop())
            logger.info(f"AOF logger started (file: {self.filepath}, fsync: {self.fsync})")

    async def flush(self) -> None:
        """Wait for all queued writes to be written to disk."""
        if not self.enabled or self._write_queue.empty():
            return
        # Wait for the queue to be empty
        await self._write_queue.join()

    async def stop(self):
        """Stop the background writer task."""
        if self._writer_task:
            self._writer_task.cancel()
            try:
                await self._writer_task
            except asyncio.CancelledError:
                pass
            logger.info("AOF logger stopped")

    async def log_command(self, command_parts: List[bytes], storage=None) -> None:
        """
        Log a write command to the AOF asynchronously.

        If storage is given and the command set an expiry, also log
        PEXPIREAT with the absolute time in milliseconds.
        """
        if not self.enabled:
            return
        # Encode command to RESP (same as client would send)
        if not command_parts:
            return
        cmd = command_parts[0].upper()
        if cmd not in WRITE_COMMANDS:
            return
        encoded = self.protocol.encode_command(command_parts)
        await self._write_queue.put(encoded)

        if storage is not None and cmd in EXPIRY_COMMANDS and len(command_parts) > 1:
            key = command_parts[1]
            expiry = storage.get_expiry(key)
            if expiry is not None:
                at_ms = str(int(expiry * 1000)).encode()
                await self._write_queue.put(
                    self.protocol.encode_command([b"PEXPIREAT", key, at_ms])
                )

    async def _writer_loop(self) -> None:
        """Background writer: drain queue and write to file."""
        if not self.enabled:
            return
        # Open file in binary append mode, create if not exists
        with open(self.filepath, "ab") as f:
            while True:
                try:
                    data = await self._write_queue.get()
                except asyncio.CancelledError:
                    # Drain remaining queue items before exit
                    while not self._write_queue.empty():
                        try:
                            data = self._write_queue.get_nowait()
                            f.write(data)
                            f.flush()
                            if self.fsync:
                                os.fsync(f.fileno())
                        except Exception as e:
                            logger.error(f"AOF flush error: {e}")
                        finally:
                            self._write_queue.task_done()
                    break

                # Process the item; ensure task_done() always called
                try:
                    f.write(data)
                    f.flush()   # hand Python's buffer to the OS first...
                    if self.fsync:
                        os.fsync(f.fileno())   # ...so fsync covers this write
                except Exception as e:
                    logger.error(f"AOF write error: {e}")
                finally:
                    self._write_queue.task_done()

    async def replay(self, command_handler) -> int:
        """Replay the AOF into memory, with eviction off: the file already
        records every eviction as a DEL, so replay mustn't evict on its own."""
        storage = getattr(command_handler, "storage", None)
        policy = getattr(storage, "eviction_policy", None)
        if policy is None:
            return await self._replay(command_handler)
        saved, policy.max_memory = policy.max_memory, 0
        try:
            return await self._replay(command_handler)
        finally:
            policy.max_memory = saved

    async def _replay(self, command_handler) -> int:
        if not self.enabled:
            return 0
        try:
            with open(self.filepath, "rb") as f:
                data = f.read()
                if not data:
                    return 0
                reader = asyncio.StreamReader()
                reader.feed_data(data)
                reader.feed_eof()
                count = 0
                skipped = 0
                while True:
                    try:
                        cmd = await self.protocol.read_request(reader)
                    except EOFError:
                        break
                    except ValueError as e:
                        # The file itself is damaged: we can't find the next
                        # command, so stop (same reason as in Part 2).
                        logger.error(f"AOF file is corrupt, stopping replay: {e}")
                        break
                    try:
                        await command_handler.execute(cmd, skip_aof=True)
                        count += 1
                    except Exception as e:
                        # The reader is already past this command, so we can
                        # safely skip it and carry on with the next one.
                        skipped += 1
                        logger.error(f"Error replaying command: {e} (skipped)")
                logger.info(f"AOF replay: {count} commands restored, {skipped} skipped")
                return count
        except FileNotFoundError:
            logger.info("No AOF file found; starting fresh")
            return 0
        except Exception as e:
            logger.error(f"Failed to replay AOF: {e}")
            return 0
        
    def _get_file_size(self) -> int:
            """Return the current size of the AOF file in bytes."""
            try:
                return os.path.getsize(self.filepath)
            except OSError:
                return 0
    
    def _should_auto_rewrite(self) -> bool:
        """
        Check if the AOF file has grown enough to trigger an automatic rewrite.

        Conditions (matching Redis behavior):
        1. Current file size >= auto_rewrite_min_size
        2. Current file size > last_rewrite_size * (1 + auto_rewrite_percentage / 100)
        """
        current_size = self._get_file_size()

        # Condition 1: Minimum size threshold
        min_condition = current_size >= self.auto_rewrite_min_size

        # Condition 2: Growth percentage threshold
        # If we haven't rewritten yet, last_rewrite_size is the initial file size.
        growth_condition = current_size > self._last_rewrite_size * (1 + self.auto_rewrite_percentage / 100.0)

        return min_condition and growth_condition
    
    async def rewrite(self, storage) -> int:
        """
        Rewrite the AOF file by dumping the current in‑memory dataset.
        This compacts the log to the minimum set of commands needed to restore state.
        Returns the number of commands written to the new AOF.
        """
        if not self.enabled:
            return 0

        logger.info("Starting AOF rewrite...")

        # 1. Flush any pending writes and stop the writer
        await self.flush()
        await self.stop()

        # 2. Get a snapshot of all data
        all_data = storage.get_all_entries()
        now = time.time()
        temp_path = self.filepath + ".tmp"

        # 3. Generate the commands to reconstruct the dataset
        commands_to_write = []

        for key, (value, expiry) in all_data.items():
            # An expired key may still be in memory until something reads it
            # or the cleanup loop runs. Don't save it: it would come back
            # with no expiry at all.
            if expiry is not None and expiry <= now:
                continue
            # Determine type and generate appropriate command
            if isinstance(value, bytes):
                # String
                commands_to_write.append([b"SET", key, value])
            elif isinstance(value, (list, deque)):
                # List: use RPUSH to reconstruct in order
                # But we need to push them in the correct order.
                # If we RPUSH each element, we get the exact list.
                if value:
                    commands_to_write.append([b"RPUSH", key] + list(value))
            elif isinstance(value, set):
                # Set: use SADD
                if value:
                    commands_to_write.append([b"SADD", key] + list(value))
            else:
                logger.warning(f"Skipping unsupported data type for key {key}: {type(value)}")
                continue

            # 4. Add the absolute expiry time if the key has one
            if expiry is not None:
                at_ms = str(int(expiry * 1000)).encode()
                commands_to_write.append([b"PEXPIREAT", key, at_ms])

        # 5. Write all commands to the temporary file in RESP format
        count = 0
        try:
            with open(temp_path, "wb") as f:
                for cmd_parts in commands_to_write:
                    encoded = self.protocol.encode_command(cmd_parts)
                    f.write(encoded)
                    count += 1

            # 6. Atomically replace the old file with the new one
            import os
            os.replace(temp_path, self.filepath)
            self._last_rewrite_size = self._get_file_size()
            logger.info(f"AOF rewrite complete: {count} commands written to {self.filepath}")

        except Exception as e:
            logger.error(f"AOF rewrite failed: {e}")
            # Restart the writer even on failure
            await self.start()
            return 0

        # 7. Restart the writer
        await self.start()
        return count

    