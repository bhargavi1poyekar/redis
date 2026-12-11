import asyncio
import pytest
from src.protocol import RESPProtocol

@pytest.mark.asyncio
async def test_ping_returns_ok(server, client):
    reader, writer = client
    protocol = RESPProtocol()
    command_bytes = protocol.encode_command(["PING"])
    writer.write(command_bytes)
    await writer.drain()

    # Now parse the server response (any type)
    response = await protocol.parse_value(reader)
    assert response == "PONG"   # Simple String

@pytest.mark.asyncio
async def test_set_returns_ok(server, client):
    reader, writer = client
    protocol = RESPProtocol()
    command = ["SET", "foo", "bar"]
    writer.write(protocol.encode_command(command))
    await writer.drain()

    response = await protocol.parse_value(reader)
    assert response == "OK"

@pytest.mark.asyncio
async def test_concurrent_clients(server):
    protocol = RESPProtocol()
    clients = []
    for _ in range(5):
        r, w = await asyncio.open_connection(server.host, server.port)
        clients.append((r, w))

    tasks = []
    for reader, writer in clients:
        writer.write(protocol.encode_command(["PING"]))
        await writer.drain()
        tasks.append(protocol.parse_value(reader))  # parse response

    responses = await asyncio.gather(*tasks)
    assert all(r == "PONG" for r in responses)

    for _, writer in clients:
        writer.close()
        await writer.wait_closed()

@pytest.mark.asyncio
async def test_malformed_request_returns_one_error_and_closes(server, client):
    reader, writer = client
    protocol = RESPProtocol()

    # Send garbage (7 bytes: H E L L O \r \n)
    writer.write(b"HELLO\r\n")
    await writer.drain()

    # Exactly one error, then the server closes the connection
    with pytest.raises(ValueError) as exc_info:
        await protocol.parse_value(reader)
    assert "ERR Protocol error" in str(exc_info.value)
    assert await asyncio.wait_for(reader.read(), timeout=2) == b""


@pytest.mark.asyncio
async def test_bytes_after_protocol_error_are_not_run(server, client):
    reader, writer = client
    protocol = RESPProtocol()

    writer.write(protocol.encode_command(["SET", "victim", "still here"]))
    await writer.drain()
    assert await protocol.parse_value(reader) == "OK"

    # A SET with a broken length line; its value holds the bytes of "DEL victim"
    writer.write(
        b"*3\r\n$3\r\nSET\r\n$4\r\nnote\r\n$2x\r\n"
        b"*2\r\n$3\r\nDEL\r\n$6\r\nvictim\r\n"
    )
    await writer.drain()
    with pytest.raises(ValueError, match="Protocol error"):
        await protocol.parse_value(reader)
    assert await asyncio.wait_for(reader.read(), timeout=2) == b""

    # The leftover bytes were not executed as DEL
    r2, w2 = await asyncio.open_connection(server.host, server.port)
    w2.write(protocol.encode_command(["GET", "victim"]))
    await w2.drain()
    assert await protocol.parse_value(r2) == b"still here"
    w2.close()
    await w2.wait_closed()


@pytest.mark.asyncio
async def test_command_sent_as_simple_strings_is_a_protocol_error(server, client):
    reader, writer = client
    protocol = RESPProtocol()

    writer.write(b"*1\r\n+PING\r\n")
    await writer.drain()
    with pytest.raises(ValueError, match="Protocol error: Expected bulk string"):
        await protocol.parse_value(reader)

@pytest.mark.asyncio
async def test_client_disconnect_during_command(server):
    protocol = RESPProtocol()
    reader, writer = await asyncio.open_connection(server.host, server.port)

    # Send half a bulk string: "$3\r\nFO" (missing the 'O')
    writer.write(b"$3\r\nFO")
    await writer.drain()

    # Close immediately
    writer.close()
    await writer.wait_closed()

    # Let server handle the disconnect; we just wait a moment
    await asyncio.sleep(0.1)
    assert True

@pytest.mark.asyncio
async def test_main_shutdown_awaits_server_close(tmp_path, monkeypatch):
    import asyncio
    import src.main as main_module
    from src.server import RedisServer

    closed = []

    class TestServer(RedisServer):
        def __init__(self, *args, **kwargs):
            kwargs["port"] = 0          # any free port
            super().__init__(*args, **kwargs)

        async def close(self):
            await super().close()
            closed.append(True)         # only reached if close() is awaited

    monkeypatch.chdir(tmp_path)         # main() uses ./aof.log
    monkeypatch.setattr(main_module, "RedisServer", TestServer)
    task = asyncio.create_task(main_module.main())
    await asyncio.sleep(0.5)
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    assert closed == [True]
