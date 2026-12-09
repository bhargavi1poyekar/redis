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

    async def _handle_client(
    self,
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter
) -> None:
        client_addr = writer.get_extra_info('peername')
        logger.info(f"Client connected: {client_addr}")

        if self.metrics:
            self.metrics.client_connected()

        subscriber = None
        subscribed = False
        # subscriber_task = None  # Track the running subscriber task

        try:
            while True:
                # ============================================================
                #  SUBSCRIBED MODE
                # ============================================================
                if subscribed and subscriber is not None:
                    try:
                        # Store reference to the current task so we can cancel it later
                        # subscriber_task = asyncio.current_task()
                        
                        # Wait for a message from the pubsub queue (timeout to check for disconnection)
                        msg = await asyncio.wait_for(subscriber.queue.get(), timeout=0.5)
                        if msg is None:
                            logger.info("Received shutdown sentinel, exiting subscriber loop")
                            break
                        print(f"Got message: {msg}")
                        
                        try:
                            writer.write(msg)
                            await writer.drain()
                            print("Message sent successfully")
                        except Exception as e:
                            logger.error(f"Error writing message to subscriber: {e}")
                            break
                        continue
                        
                    except asyncio.TimeoutError:
                        # No message, loop continues
                        # Check if writer is still open
                        if writer.is_closing():
                            logger.info("Writer is closing, exiting subscriber loop")
                            break
                        continue
                        
                    except asyncio.CancelledError:
                        # Task was cancelled externally
                        logger.info("Subscriber task cancelled")
                        break
                        
                    except Exception as e:
                        logger.error(f"Error in subscribed loop: {e}")
                        break

                # ============================================================
                #  NORMAL MODE
                # ============================================================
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

                    # Perform subscription
                    subscriber_obj, responses = await self.pubsub.subscribe(writer, channels)
                    
                    # Send confirmation responses
                    for resp in responses:
                        writer.write(resp)
                        await writer.drain()
                    
                    # Enter subscribed mode
                    subscribed = True
                    subscriber = subscriber_obj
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
                    
                    # After unsubscribing, leave subscribed mode
                    if subscribed:
                        subscribed = False
                        subscriber = None
                    continue

                # --- Other commands (SET, GET, etc.) ---
                try:
                    response_data = await self.command_handler.execute(command_parts, writer=writer)
                    # Log to the AOF only after the command succeeded, so a
                    # failed write is never replayed.
                    if self.aof:
                        await self.aof.log_command(command_parts, storage=self.storage)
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
            # Mark subscriber as inactive
            if subscribed and subscriber is not None:
                subscriber.mark_inactive()
                try:
                    await self.pubsub.unsubscribe(writer)
                except Exception as e:
                    logger.error(f"Error unsubscribing client {client_addr}: {e}")

                try:
                    await subscriber.shutdown()
                except Exception as e:
                    logger.error(f"Error shutting down subscriber: {e}")

            if self.metrics:
                self.metrics.client_disconnected()
            writer.close()
            await writer.wait_closed()
            logger.info(f"Client {client_addr} connection closed")