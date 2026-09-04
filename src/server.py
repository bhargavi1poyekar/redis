"""
Redis‑compatible in‑memory server – core networking layer.
"""
import asyncio
import logging
from .storage import Storage
from .commands import CommandHandler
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
            aof=None
        ):

        self.host = host
        self.port = port
        self.protocol = RESPProtocol()

        # State to be added later:
        self.storage = Storage()
        self.aof = aof
        self.command_handler = CommandHandler(self.storage, self.aof)
        self._server: Optional[asyncio.Server] = None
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

    def close(self) -> None:
        """Stop accepting new connections (graceful shutdown)."""
        if self.aof:
            asyncio.create_task(self.aof.stop())  
        if self._cleanup_task:
            self._cleanup_task.cancel()
        if self._server:
            self._server.close()

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter
    ) -> None:
        """
        Handle a single client connection.
        Reads commands, processes them, and sends responses.
        """
        client_addr = writer.get_extra_info('peername')
        logger.info(f"Client connected: {client_addr}")

        try:
            while True:
                # 1. Parse the next command (blocks until full command received)
                try:
                    command_parts = await self.protocol.read_request(reader)
                except EOFError:
                    # Client closed the connection gracefully
                    logger.info(f"Client {client_addr} disconnected (EOF)")
                    break
                except ValueError as e:
                    # Malformed RESP – send an error and keep the connection open
                    logger.warning(f"Malformed request from {client_addr}: {e}")
                    error_response = self.protocol.encode_response(
                        ValueError(f"Protocol error: {e}")
                    )
                    writer.write(error_response)
                    await writer.drain()
                    continue

                # Log the command (truncated for safety)
                cmd_str = b' '.join(
                    part if isinstance(part, bytes) else str(part).encode()
                    for part in command_parts
                )[:200]
                logger.debug(f"Command from {client_addr}: {cmd_str}")

                # 2. Process the command.
                try:
                    if self.aof:
                        await self.aof.log_command(command_parts)
                    response_data = await self.command_handler.execute(command_parts)
                except ValueError as e:
                    # Command error (unknown command, invalid arguments, etc.)
                    logger.warning(f"Command error from {client_addr}: {e}")
                    response_data = e  # Will be encoded as a RESP error
                except TypeError as e:
                    # Wrong type operation (e.g., LPUSH on a string)
                    logger.warning(f"Type error from {client_addr}: {e}")
                    # Redis returns a WRONGTYPE error
                    response_data = ValueError(f"WRONGTYPE {str(e)}")
                except Exception as e:
                    # Unexpected error
                    logger.exception(f"Unexpected error in client {client_addr}: {e}")
                    response_data = RuntimeError("Internal server error")

                # 3. Encode and send the response
                response_bytes = self.protocol.encode_response(response_data)
                writer.write(response_bytes)
                await writer.drain()

        except ConnectionResetError:
            logger.info(f"Client {client_addr} reset connection")
        except asyncio.CancelledError:
            # Server is shutting down
            logger.info(f"Client {client_addr} handler cancelled")
            raise
        except Exception as e:
            # Unexpected error – log it and send an internal error
            logger.exception(f"Unexpected error in client {client_addr}: {e}")
            try:
                error_resp = self.protocol.encode_response(
                    RuntimeError("Internal server error")
                )
                writer.write(error_resp)
                await writer.drain()
            except Exception:
                pass
        finally:
            writer.close()
            await writer.wait_closed()
            logger.info(f"Client {client_addr} connection closed")