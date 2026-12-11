import asyncio
import pytest
import pytest_asyncio
import socket

from src.server import RedisServer
from src.storage import Storage
from src.commands.handler import CommandHandler

@pytest_asyncio.fixture(scope="function")
async def server():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    server = RedisServer(host="127.0.0.1", port=port)
    await server.start()
    yield server
    await server.close() 
    await asyncio.sleep(0.1)

@pytest_asyncio.fixture(scope="function")
async def client(server):
    reader, writer = await asyncio.open_connection(server.host, server.port)
    yield reader, writer
    writer.close()
    await writer.wait_closed()

@pytest.fixture
def storage():
    """Return a fresh Storage instance for each test."""
    return Storage()


@pytest.fixture
def command_handler(storage):
    """Return a CommandHandler with a fresh Storage instance."""
    return CommandHandler(storage)