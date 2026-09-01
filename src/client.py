"""
A minimal test client that sends commands and prints responses.
Useful for manual testing without installing redis-cli.
"""
import asyncio
from .protocol import RESPProtocol


async def send_command(host: str, port: int, command: list):
    """Send a Redis command and print the response."""
    protocol = RESPProtocol()
    encoded = protocol.encode_response(command)  # commands are arrays

    reader, writer = await asyncio.open_connection(host, port)

    writer.write(encoded)
    await writer.drain()

    # Read the response
    response = await protocol.read_request(reader)
    print(f"Response: {response}")

    writer.close()
    await writer.wait_closed()


async def main():
    await send_command("127.0.0.1", 6380, ["SET", "name", "Alice"])


if __name__ == "__main__":
    asyncio.run(main())