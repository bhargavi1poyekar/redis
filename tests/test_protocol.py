"""
Unit tests for the RESPProtocol parser and encoder.
"""
import asyncio
import pytest

from src.protocol import RESPProtocol


# --------------------------------------------------------------------
# Helper to create a StreamReader from bytes without a socket
# --------------------------------------------------------------------
def make_reader(data: bytes) -> asyncio.StreamReader:
    """Create a StreamReader with pre-loaded data."""
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return reader


# --------------------------------------------------------------------
# Tests for encoding (outgoing)
# --------------------------------------------------------------------
class TestEncoding:
    def test_encode_simple_string(self):
        protocol = RESPProtocol()
        result = protocol.encode_response("OK")
        assert result == b"+OK\r\n"

    def test_encode_simple_string_with_newline(self):
        """Strings with CRLF should fall back to bulk string."""
        protocol = RESPProtocol()
        result = protocol.encode_response("Hello\r\nWorld")
        # Bulk string: $12\r\nHello\r\nWorld\r\n
        assert result == b"$12\r\nHello\r\nWorld\r\n"

    def test_encode_integer(self):
        protocol = RESPProtocol()
        result = protocol.encode_response(42)
        assert result == b":42\r\n"

    def test_encode_bulk_string_bytes(self):
        protocol = RESPProtocol()
        result = protocol.encode_response(b"hello")
        assert result == b"$5\r\nhello\r\n"

    def test_encode_null(self):
        protocol = RESPProtocol()
        result = protocol.encode_response(None)
        assert result == b"$-1\r\n"

    def test_encode_array(self):
        protocol = RESPProtocol()
        result = protocol.encode_response(["SET", b"key", 123])
        # Array length 3
        # Element 1: +SET\r\n (since str -> Simple String)
        # Element 2: $3\r\nkey\r\n (bytes -> Bulk)
        # Element 3: :123\r\n (int -> Integer)
        expected = (
            b"*3\r\n"
            b"+SET\r\n"
            b"$3\r\nkey\r\n"
            b":123\r\n"
        )
        assert result == expected

    def test_encode_error(self):
        protocol = RESPProtocol()
        error = ValueError("Something went wrong")
        result = protocol.encode_response(error)
        assert result == b"-ERR Something went wrong\r\n"


# --------------------------------------------------------------------
# Tests for parsing (incoming)
# --------------------------------------------------------------------
class TestParsing:
    @pytest.mark.asyncio
    async def test_parse_simple_string(self):
        protocol = RESPProtocol()
        reader = make_reader(b"+OK\r\n")
        result = await protocol._parse_value(reader)
        assert result == "OK"

    @pytest.mark.asyncio
    async def test_parse_integer(self):
        protocol = RESPProtocol()
        reader = make_reader(b":1000\r\n")
        result = await protocol._parse_value(reader)
        assert result == 1000

    @pytest.mark.asyncio
    async def test_parse_bulk_string(self):
        protocol = RESPProtocol()
        reader = make_reader(b"$5\r\nhello\r\n")
        result = await protocol._parse_value(reader)
        assert result == b"hello"

    @pytest.mark.asyncio
    async def test_parse_null_bulk_string(self):
        protocol = RESPProtocol()
        reader = make_reader(b"$-1\r\n")
        result = await protocol._parse_value(reader)
        assert result is None

    @pytest.mark.asyncio
    async def test_parse_array_of_bulk_strings(self):
        protocol = RESPProtocol()
        # Command: SET name Alice
        reader = make_reader(
            b"*3\r\n$3\r\nSET\r\n$4\r\nname\r\n$5\r\nAlice\r\n"
        )
        result = await protocol.read_request(reader)
        assert result == [b"SET", b"name", b"Alice"]

    @pytest.mark.asyncio
    async def test_parse_nested_array(self):
        protocol = RESPProtocol()
        # *2\r\n$4\r\nPING\r\n*1\r\n$4\r\nPONG\r\n
        reader = make_reader(
            b"*2\r\n$4\r\nPING\r\n*1\r\n$4\r\nPONG\r\n"
        )
        result = await protocol._parse_value(reader)
        assert result == [b"PING", [b"PONG"]]

    @pytest.mark.asyncio
    async def test_parse_error_raises(self):
        """Parsing an Error type raises ValueError."""
        protocol = RESPProtocol()
        reader = make_reader(b"-ERR unknown command\r\n")
        with pytest.raises(ValueError, match="ERR unknown command"):
            await protocol._parse_value(reader)

    @pytest.mark.asyncio
    async def test_read_request_enforces_array(self):
        """read_request() must return a list, not a simple string."""
        protocol = RESPProtocol()
        reader = make_reader(b"+PONG\r\n")  # Simple string, not array
        with pytest.raises(ValueError, match="Expected array"):
            await protocol.read_request(reader)

    @pytest.mark.asyncio
    async def test_read_request_rejects_non_bulk_parts(self):
        """Every part of a command must be a bulk string (bytes)."""
        protocol = RESPProtocol()
        reader = make_reader(b"*2\r\n+SET\r\n:5\r\n")
        with pytest.raises(ValueError, match="Expected bulk string"):
            await protocol.read_request(reader)


# --------------------------------------------------------------------
# CRITICAL TEST: Streaming / Incomplete packets
# --------------------------------------------------------------------
class TestStreaming:
    """
    These tests prove the parser handles partial TCP packets correctly.
    We feed data in chunks WITHOUT calling feed_eof() until the end.
    """

    @pytest.mark.asyncio
    async def test_bulk_string_arrives_in_two_packets(self):
        protocol = RESPProtocol()
        reader = asyncio.StreamReader()

        # Simulate Packet 1: half of "SET" command
        reader.feed_data(b"*3\r\n$3\r\nSE")
        # Start parsing (should suspend after reading 'SE', waiting for 'T')
        parse_task = asyncio.create_task(protocol.read_request(reader))

        # Give it a tiny moment to suspend
        await asyncio.sleep(0.01)

        # The task should NOT be done yet because it's waiting for data
        assert not parse_task.done()

        # Simulate Packet 2: the rest of the command
        reader.feed_data(b"T\r\n$4\r\nname\r\n$5\r\nAlice\r\n")
        reader.feed_eof()

        # Now the task should complete
        result = await parse_task
        assert result == [b"SET", b"name", b"Alice"]

    @pytest.mark.asyncio
    async def test_multiple_commands_in_one_packet(self):
        protocol = RESPProtocol()
        # Two PING commands concatenated
        data = b"*1\r\n$4\r\nPING\r\n*1\r\n$4\r\nPONG\r\n"
        reader = make_reader(data)

        # First parse returns first command
        result1 = await protocol.read_request(reader)
        assert result1 == [b"PING"]

        # Second parse returns the second command
        result2 = await protocol.read_request(reader)
        assert result2 == [b"PONG"]

    @pytest.mark.asyncio
    async def test_eof_during_parse_raises_eof_error(self):
        protocol = RESPProtocol()
        reader = asyncio.StreamReader()
        # Simulate a partial bulk string: length line sent, but only part of the data.
        reader.feed_data(b"$5\r\nhel")  # missing 2 bytes and final \r\n
        reader.feed_eof()
        with pytest.raises(EOFError):
            await protocol.parse_value(reader)

def test_encoding_an_array_prints_nothing(capsys):
    from src.protocol import RESPProtocol
    RESPProtocol().encode_response([b"a", b"b", 1])
    assert capsys.readouterr().out == ""
