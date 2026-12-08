"""
RESP (REdis Serialization Protocol) encoder and decoder.

This module provides a class that can read complete RESP commands from
an asyncio.StreamReader and encode Python values back into RESP bytes.
"""
import asyncio
import logging
from typing import Any, List, Union, Optional

logger = logging.getLogger(__name__)


class RESPProtocol:
    """
    Handles RESP encoding and decoding for the Redis server.

    The parser is streaming-safe: it uses asyncio's readline() and
    readexactly() which automatically suspend the coroutine until the
    required bytes are available, allowing other clients to proceed.
    """

    # ------------------------------------------------------------------
    #  Parser (incoming)
    # ------------------------------------------------------------------

    async def read_request(self, reader: asyncio.StreamReader) -> List[bytes]:
        """
        Read and parse one complete RESP array (a client command).

        Returns:
            A list of bytes, e.g. [b'SET', b'key', b'value'].

        Raises:
            EOFError: If the client closed the connection prematurely.
            ValueError: If the RESP data is malformed.
        """
        # The root of a Redis command is always an Array.
        # But we call _parse_value which handles any type,
        # and then we assert it's a list.
        value = await self.parse_value(reader)
        if not isinstance(value, list):
            raise ValueError(f"Expected array, got {type(value).__name__}")
        # Commands are arrays of bulk strings, so every part must be bytes.
        # A simple string here would reach the command layer as str.
        for part in value:
            if not isinstance(part, bytes):
                raise ValueError(
                    f"Expected bulk string in command, got {type(part).__name__}"
                )
        return value

    # Make parse_value public (rename)
    async def parse_value(self, reader: asyncio.StreamReader) -> Any:
        """Parse any RESP value (for responses or nested arrays)."""
        return await self._parse_value(reader)

    async def _parse_value(self, reader: asyncio.StreamReader) -> Any:
        """
        Parse a single RESP value from the stream.
        The type is determined by the first byte.
        """
        # Read the first byte that tells us the type
        first_byte = await reader.readexactly(1)
        if not first_byte:
            raise EOFError("Connection closed while reading RESP type")

        if first_byte == b'+':
            # Simple String
            line = await reader.readline()
            return line.rstrip(b'\r\n').decode('utf-8')

        elif first_byte == b'-':
            # Error
            line = await reader.readline()
            error_msg = line.rstrip(b'\r\n').decode('utf-8')
            # We raise an exception but keep it as a Python exception.
            # The caller can choose to return it as a RESP error.
            raise ValueError(f"Redis error from client: {error_msg}")

        elif first_byte == b':':
            # Integer
            line = await reader.readline()
            return int(line.rstrip(b'\r\n'))

        elif first_byte == b'$':
            # Bulk String
            return await self._parse_bulk_string(reader)

        elif first_byte == b'*':
            # Array
            return await self._parse_array(reader)

        else:
            raise ValueError(f"Unknown RESP type byte: {first_byte!r}")

    async def _parse_bulk_string(self, reader: asyncio.StreamReader) -> Optional[bytes]:
        """
        Parse a bulk string. The leading '$' has already been consumed.
        Reads the length, then the data, then the trailing CRLF.
        Returns None for null bulk string (-1).
        """
        line = await reader.readline()
        if not line:
            raise EOFError("Connection closed while reading bulk string length")
        line = line.rstrip(b'\r\n')
        if not line.isdigit() and not (line.startswith(b'-') and line[1:].isdigit()):
            raise ValueError(f"Invalid bulk string length: {line!r}")
        length = int(line)
        if length == -1:
            return None
        try:
            data = await reader.readexactly(length)
            await reader.readexactly(2)  # trailing CRLF
        except asyncio.IncompleteReadError as e:
            # Client disconnected mid-data -> treat as EOF
            raise EOFError("Connection closed while reading bulk string data") from e
        return data

    async def _parse_array(self, reader: asyncio.StreamReader) -> Optional[List[Any]]:
        """
        Parse an array. The leading '*' has already been consumed.
        Recursively parses each element.
        Returns None for null array (-1).
        """
        line = await reader.readline()
        if not line:
            raise EOFError("Connection closed while reading array length")

        line = line.rstrip(b'\r\n')
        if not line.isdigit() and not (line.startswith(b'-') and line[1:].isdigit()):
            raise ValueError(f"Invalid array length: {line!r}")

        count = int(line)
        if count == -1:
            return None  # null array

        elements = []
        for _ in range(count):
            elem = await self._parse_value(reader)
            elements.append(elem)
        return elements

    # ------------------------------------------------------------------
    #  Encoder (outgoing)
    # ------------------------------------------------------------------

    def encode_response(self, data: Any) -> bytes:
        """
        Encode a Python value into RESP bytes for sending to the client.

        Supported types:
        - str          -> Simple String (+)
        - int          -> Integer (:)
        - bytes        -> Bulk String ($)
        - None         -> Null Bulk String ($-1\r\n)
        - list         -> Array (*)
        - Exception    -> Error (-)

        Raises:
            ValueError: If the type is not supported.
        """
        if isinstance(data, str):
            # Simple string (must not contain CRLF)
            if '\r' in data or '\n' in data:
                # For safety, convert to bulk string if it contains CRLF
                return self._encode_bulk_string(data.encode('utf-8'))
            return f"+{data}\r\n".encode('utf-8')

        elif isinstance(data, int):
            return f":{data}\r\n".encode('utf-8')

        elif isinstance(data, bytes):
            return self._encode_bulk_string(data)

        elif data is None:
            # Null bulk string
            return b"$-1\r\n"

        elif isinstance(data, list):
            return self._encode_array(data)

        elif isinstance(data, Exception):
            return f"-ERR {str(data)}\r\n".encode('utf-8')

        else:
            raise ValueError(f"Unsupported response type: {type(data).__name__}")

    def _encode_bulk_string(self, value: bytes) -> bytes:
        """Encode bytes as a RESP bulk string."""
        return f"${len(value)}\r\n".encode('utf-8') + value + b"\r\n"

    def _encode_array(self, items: List[Any]) -> bytes:
        """Encode a list as a RESP array."""
        parts = [f"*{len(items)}\r\n".encode('utf-8')]
        for item in items:
            # Debug: print type and value
            print(f"[DEBUG] Encoding item: {item} (type: {type(item).__name__})")
            parts.append(self.encode_response(item))
        return b"".join(parts)

    def encode_command(self, command_parts: List[Union[str, bytes]]) -> bytes:
        """
        Encode a Redis command (list of arguments) into RESP array of bulk strings.
        This is used by clients to send commands to the server.
        """
        return self.encode_array_as_bulk(command_parts)

    def encode_array_as_bulk(self, items: List[Union[str, bytes]]) -> bytes:
        """Encode a list as an array of bulk strings."""
        parts = [f"*{len(items)}\r\n".encode()]
        for item in items:
            if isinstance(item, str):
                item = item.encode('utf-8')
            parts.append(self._encode_bulk_string(item))
        return b"".join(parts)