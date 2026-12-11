"""
Redis‑compatible in‑memory server – core networking layer.
"""
import asyncio
import logging
from .storage import Storage
from .commands import CommandHandler
from .pubsub import PubSub
from typing import Optional

from .protocol import RESPProtocol

logger = logging.getLogger(__name__)

CLEANUP_INTERVAL = 5

class RedisServer:
    """
    Asynchronous Redis‑compatible server.

    Manages client connections, uses the RESP protocol for parsing,
    and dispatches commands (currently just echoes +OK).
    """

    def __init__(
            self, 
            host: str = "127.0.0.1", 
            port: int = 6380, 
            aof=None,
            pubsub=None,
            eviction_policy=None,
            metrics=None,
        ):

        self.host = host
        self.port = port
        self.protocol = RESPProtocol()

        # State to be added later:
        self.storage = Storage()
        self.pubsub = pubsub or PubSub()   
        self.aof = aof
        self.storage = Storage(eviction_policy=eviction_policy)
        self.metrics = metrics
        self.command_handler = CommandHandler(self.storage, self.aof, self.pubsub, self.metrics)
        self._server: Optional[asyncio.Server] = None
        self._subscriber_atsts:set = set()
        self._cleanup_task: Optional[asyncio.Task] = None
        

    async def start(self) -> None:
        """Start the TCP server and begin accepting connections."""
        self._server = await asyncio.start_server(
            self._handle_client,
            self.host,
            self.port,
            # Optional: increase backlog for high concurrency
            backlog=128,
        )

        self._cleanup_task = asyncio.create_task(self._cleanup_loop())
        logger.info(f"MyRedis listening on {self.host}:{self.port}")

    async def _cleanup_loop(self) -> None:
        """Periodically delete expired keys."""
        while True:
            try:
                await asyncio.sleep(CLEANUP_INTERVAL)
                deleted = self.storage.delete_expired_keys()
                if deleted:
                    logger.debug(f"Cleaned up {deleted} expired keys")
            except asyncio.CancelledError:
                logger.info("Cleanup task cancelled")
                break
            except Exception as e:
                logger.error(f"Error in cleanup task: {e}")

    async def serve_forever(self) -> None:
        """Run the server until it is stopped."""
        if self._server is None:
            raise RuntimeError("Server not started. Call start() first.")
        async with self._server:
            await self._server.serve_forever()

    async def close(self):
        """Gracefully shut down the server and all background tasks."""
        # 1. Cancel cleanup task
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass

        # 2. Close the server socket (stops accepting new connections)
        if self._server:
            self._server.close()
            await self._server.wait_closed()

        # 3. Close all active client writers
        # (We don't track them, but the client handlers will be cancelled)

    async def _forward_messages(self, subscriber, writer: asyncio.StreamWriter) -> None:
        """Send each published message in the subscriber's queue to its client."""
        while True:
            msg = await subscriber.queue.get()
            if msg is None:          # sentinel from shutdown()
                return
            try:
                writer.write(msg)
                await writer.drain()
            except Exception as e:
                logger.info(f"Stopped forwarding to a subscriber: {e}")
                subscriber.mark_inactive()
                return

    async def _stop_forwarding(self, subscriber, forwarder) -> None:
        """Stop a subscriber's forwarding task and wait for it to finish."""
        try:
            await subscriber.shutdown()
            if forwarder is not None:
                await asyncio.wait_for(forwarder, timeout=1)
        except Exception as e:
            logger.error(f"Error stopping subscriber: {e}")
            if forwarder is not None:
                forwarder.cancel()

    async def _handle_client(
    self,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter
) -> None:
        client_addr = writer.get_extra_info('peername')
        logger.info(f"Client connected: {client_addr}")

        if self.metrics:
            self.metrics.client_connected()

        # Set while this connection is subscribed to at least one channel.
        # A separate task forwards its messages, so this loop can keep
        # reading commands (more SUBSCRIBEs, UNSUBSCRIBE, PING) and notice
        # when the client disconnects.
        subscriber = None
        forwarder = None

        try:
            while True:
                # Parse a command
                try:
                    command_parts = await self.protocol.read_request(reader)
                except EOFError:
                    logger.info(f"Client {client_addr} disconnected (EOF)")
                    break
                except ValueError as e:
                    # After malformed RESP we no longer know where the next
                    # command starts, so reply once and close the connection.
                    logger.warning(f"Malformed request from {client_addr}: {e}")
                    writer.write(self.protocol.encode_response(ValueError(f"Protocol error: {e}")))
                    await writer.drain()
                    break

                if not command_parts:
                    continue

                if self.metrics:
                    self.metrics.record_command(command_parts[0].upper())

                # --- SUBSCRIBE command ---
                if command_parts[0].upper() == b"SUBSCRIBE":
                    channels = [c.decode() for c in command_parts[1:]]
                    if not channels:
                        writer.write(self.protocol.encode_response(ValueError("SUBSCRIBE requires at least one channel")))
                        await writer.drain()
                        continue

                    # Perform subscription (reusing this connection's
                    # subscriber if it already has one)
                    subscriber, responses = await self.pubsub.subscribe(writer, channels, subscriber)

                    # Send confirmation responses
                    for resp in responses:
                        writer.write(resp)
                        await writer.drain()

                    if forwarder is None:
                        forwarder = asyncio.create_task(self._forward_messages(subscriber, writer))
                    continue

                # --- UNSUBSCRIBE command ---
                if command_parts[0].upper() == b"UNSUBSCRIBE":
                    try:
                        response_data = await self.command_handler.execute(command_parts, writer=writer)
                        writer.write(self.protocol.encode_response(response_data))
                        await writer.drain()
                    except Exception as e:
                        writer.write(self.protocol.encode_response(ValueError(str(e))))
                        await writer.drain()

                    # Off every channel now? Then stop forwarding.
                    if subscriber is not None and not self.pubsub.has_subscriber(subscriber):
                        await self._stop_forwarding(subscriber, forwarder)
                        subscriber, forwarder = None, None
                    continue

                # --- Other commands (SET, GET, etc.) ---
                try:
                    response_data = await self.command_handler.execute(command_parts, writer=writer)
                    # Log to the AOF only after the command succeeded, so a
                    # failed write is never replayed.
                    if self.aof:
                        await self.aof.log_command(command_parts, storage=self.storage)
                    # Keys this command pushed out of memory must be deleted
                    # on replay too, or a restart brings them back.
                    policy = self.storage.eviction_policy
                    if policy:
                        for key in policy.take_evicted():
                            if self.aof:
                                await self.aof.log_command([b"DEL", key])
                except ValueError as e:
                    logger.warning(f"Command error from {client_addr}: {e}")
                    response_data = e
                except TypeError as e:
                    logger.warning(f"Type error from {client_addr}: {e}")
                    response_data = ValueError(f"WRONGTYPE {str(e)}")
                except Exception as e:
                    logger.exception(f"Unexpected error: {e}")
                    response_data = RuntimeError("Internal server error")

                writer.write(self.protocol.encode_response(response_data))
                await writer.drain()

        except ConnectionResetError:
            logger.info(f"Client {client_addr} reset connection")
        except asyncio.CancelledError:
            logger.info(f"Client {client_addr} handler cancelled")
            raise
        finally:
            # Leave every channel and stop forwarding messages
            if subscriber is not None:
                try:
                    await self.pubsub.unsubscribe(writer)
                except Exception as e:
                    logger.error(f"Error unsubscribing client {client_addr}: {e}")
                await self._stop_forwarding(subscriber, forwarder)

            if self.metrics:
                self.metrics.client_disconnected()
            writer.close()
            await writer.wait_closed()
            logger.info(f"Client {client_addr} connection closed")