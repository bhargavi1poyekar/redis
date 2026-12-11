"""
Tests for Pub/Sub functionality.
"""
import asyncio
import pytest

from src.pubsub import PubSub
from src.server import RedisServer
from src.protocol import RESPProtocol


@pytest.mark.asyncio
async def test_pubsub_basic():
    pubsub = PubSub()
    server = RedisServer(host="127.0.0.1", port=6381, pubsub=pubsub)
    await server.start()
    print("Server started")

    try:
        protocol = RESPProtocol()

        # Subscriber
        reader1, writer1 = await asyncio.open_connection("127.0.0.1", 6381)
        subscribe_cmd = protocol.encode_command(["SUBSCRIBE", "news"])
        writer1.write(subscribe_cmd)
        await writer1.drain()
        print("SUBSCRIBE sent")

        # Wait for confirmation with timeout
        try:
            response = await asyncio.wait_for(protocol.parse_value(reader1), timeout=2.0)
            assert response == [b"subscribe", b"news", 1]
            print("Subscribed")
        except asyncio.TimeoutError:
            pytest.fail("Timeout waiting for SUBSCRIBE confirmation")

        # Publisher
        reader2, writer2 = await asyncio.open_connection("127.0.0.1", 6381)
        publish_cmd = protocol.encode_command(["PUBLISH", "news", "Hello"])
        writer2.write(publish_cmd)
        await writer2.drain()
        print("PUBLISH sent")

        # Read publish response (number of recipients)
        try:
            response = await asyncio.wait_for(protocol.parse_value(reader2), timeout=2.0)
            assert response == 1
            print("Published")
        except asyncio.TimeoutError:
            pytest.fail("Timeout waiting for PUBLISH response")

        # Now the subscriber should receive the message
        try:
            response = await asyncio.wait_for(protocol.parse_value(reader1), timeout=2.0)
            print(f"Received: {response}")
            assert response == [b"message", b"news", b"Hello"]
        except asyncio.TimeoutError:
            pytest.fail("Timeout waiting for message on subscriber")

        writer1.close()
        writer2.close()
        await writer1.wait_closed()
        await writer2.wait_closed()

    finally:
        await server.close()
        await asyncio.sleep(0.1)

async def _start_server():
    server = RedisServer(host="127.0.0.1", port=0)
    await server.start()
    return server, server._server.sockets[0].getsockname()[1]


async def _ask(port, *parts):
    proto = RESPProtocol()
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(proto.encode_command(list(parts)))
    await writer.drain()
    reply = await asyncio.wait_for(proto.parse_value(reader), timeout=2.0)
    writer.close()
    return reply


@pytest.mark.asyncio
async def test_subscriber_can_still_send_commands():
    server, port = await _start_server()
    proto = RESPProtocol()
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)

        async def send(*parts):
            writer.write(proto.encode_command(list(parts)))
            await writer.drain()
            return await asyncio.wait_for(proto.parse_value(reader), timeout=2.0)

        assert await send("SUBSCRIBE", "news") == [b"subscribe", b"news", 1]
        assert await send("PING") == "PONG"
        assert await send("SUBSCRIBE", "sports") == [b"subscribe", b"sports", 1]
        await send("UNSUBSCRIBE", "news")

        assert await _ask(port, "PUBLISH", "news", "missed") == 0
        assert await _ask(port, "PUBLISH", "sports", "goal") == 1
        message = await asyncio.wait_for(proto.parse_value(reader), timeout=2.0)
        assert message == [b"message", b"sports", b"goal"]
        writer.close()
    finally:
        await server.close()


@pytest.mark.asyncio
async def test_subscriber_that_disconnects_is_removed():
    server, port = await _start_server()
    proto = RESPProtocol()
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(proto.encode_command(["SUBSCRIBE", "news"]))
        await writer.drain()
        await asyncio.wait_for(proto.parse_value(reader), timeout=2.0)
        writer.close()
        await writer.wait_closed()
        await asyncio.sleep(0.2)

        # Removed without needing a PUBLISH to discover it
        assert server.pubsub.get_subscriber_count("news") == 0
        assert await _ask(port, "PUBLISH", "news", "anyone?") == 0
    finally:
        await server.close()
