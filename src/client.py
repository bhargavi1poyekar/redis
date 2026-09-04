#!/usr/bin/env python3
"""
A Redis client for manual testing of the custom Redis server.
Supports command-line arguments and interactive mode.

Usage:
    python -m src.client SET foo bar
    python -m src.client GET foo
    python -m src.client INCR counter
    python -m src.client
        (then type commands interactively)
"""
import asyncio
import sys
from .protocol import RESPProtocol

HOST = "127.0.0.1"
PORT = 6380


async def send_command(host: str, port: int, command: list):
    """Send a Redis command and print the response."""
    protocol = RESPProtocol()

    reader, writer = await asyncio.open_connection(host, port)

    encoded = protocol.encode_command(command)
    writer.write(encoded)
    await writer.drain()

    # SUBSCRIBE must keep the connection alive
    if command[0].upper() == b"SUBSCRIBE":
        # Read subscription confirmation
        response = await protocol.parse_value(reader)
        print(f"Response: {response}")

        print("Subscribed. Waiting for messages...")

        try:
            while True:
                response = await protocol.parse_value(reader)
                print(f"Message: {response}")
        except (EOFError, asyncio.CancelledError):
            print("Subscriber connection closed")
        finally:
            writer.close()
            await writer.wait_closed()

        return

    # Normal request/response commands
    response = await protocol.parse_value(reader)
    print(f"Response: {response}")

    writer.close()
    await writer.wait_closed()


async def interactive(host: str, port: int):
    """Interactive mode: read commands from stdin."""
    print(f"Connected to {host}:{port}")
    print("Type Redis commands (e.g., SET foo bar, GET foo, INCR counter)")
    print("Type 'quit' or 'exit' to quit.")
    print()
    loop = asyncio.get_event_loop()
    while True:
        # Read line asynchronously to not block event loop
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        if line.lower() in ("quit", "exit", "q"):
            break
        # Split into command parts
        parts = line.split()
        if not parts:
            continue
        # Convert all args to bytes
        command = [p.encode('utf-8') for p in parts]
        try:
            await send_command(host, port, command)
        except Exception as e:
            print(f"Error: {e}")


async def main():
    # Parse arguments
    if len(sys.argv) > 1:
        # Command-line mode: all arguments form the command
        command_parts = [arg.encode('utf-8') for arg in sys.argv[1:]]
        await send_command(HOST, PORT, command_parts)
    else:
        # Interactive mode
        await interactive(HOST, PORT)


if __name__ == "__main__":
    asyncio.run(main())