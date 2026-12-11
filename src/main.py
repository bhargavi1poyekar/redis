"""
Entry point for the Redis‑compatible server.
"""
import asyncio
import logging
import os
import sys

from .persistence import AOFLogger
from .server import RedisServer
from .pubsub import PubSub
from .storage import Storage
from .eviction import EvictionPolicy
from .metrics import MetricsCollector

# Configure logging for production‑style output
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

async def auto_rewrite_monitor(aof: AOFLogger, storage: Storage, interval: int = 30):
    """
    Background task: check AOF file size and trigger rewrite if needed.
    """
    logger.info(f"Auto-rewrite monitor started (interval={interval}s)")
    while True:
        try:
            await asyncio.sleep(interval)
            if aof._should_auto_rewrite():
                logger.info("Auto-rewrite triggered by size/growth condition")
                await aof.rewrite(storage)
        except asyncio.CancelledError:
            logger.info("Auto-rewrite monitor cancelled")
            break
        except Exception as e:
            logger.error(f"Error in auto-rewrite monitor: {e}")

async def main():
    """Set up and run the server."""
    max_memory = 100 * 1024 * 1024  # 100 MB
    eviction_policy = EvictionPolicy(max_memory=max_memory)
    metrics = MetricsCollector()

    aof = AOFLogger(
        "aof.log", 
        enabled=True, 
        fsync=False,
        auto_rewrite_min_size=10 * 1024 * 1024,   # 10 MB
        auto_rewrite_percentage=100,
    )

    await aof.start()
    pubsub = PubSub()

    # 127.0.0.1 by default. In Docker, set MYREDIS_HOST=0.0.0.0 (the
    # Dockerfile does), or the published port can't reach the server.
    server = RedisServer(
        host=os.environ.get("MYREDIS_HOST") or "127.0.0.1",
        port=6380, 
        aof=aof, 
        pubsub=pubsub, 
        eviction_policy=eviction_policy,
        metrics=metrics
    )

    monitor_task = None
    try:
        await aof.replay(server.command_handler)
        monitor_task = asyncio.create_task(auto_rewrite_monitor(aof, server.storage, interval=30))
        await server.start()
        logger.info("Server started. Press Ctrl+C to stop.")
        await server.serve_forever()
    except asyncio.CancelledError:
        logger.info("Shutdown signal received.")
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received.")
    finally:
        # Cancel the monitor first
        if monitor_task is not None:
            monitor_task.cancel()
            try:
                await monitor_task
            except asyncio.CancelledError:
                pass

        await server.close()
        await aof.stop()
        # Give pending tasks a moment to clean up
        await asyncio.sleep(0.1)
        logger.info("Server shutdown complete.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)