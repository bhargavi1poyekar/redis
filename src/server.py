import asyncio


HOST = "127.0.0.1"
PORT = 6380

# async => This function is a coroutine and can pause while waiting for asynchronous operations.
# await => I need this result before I can continue, but while I'm waiting, let the event loop work on other tasks.

async def handle_client(reader, writer):
    # Function called whenever a client connects

    address = writer.get_extra_info("peername")

    print("Client connected")

    data = await reader.read(1024)
    # Read up to 1024 bytes from the client.
    # RESP is byte oriented protocol

    # print("Received:", data)
    # print("Decoded:", data.decode())

    print(f"Received from {address}: {data.decode()}")

    await asyncio.sleep(3)

    writer.write(b"Hello from MyRedis!\r\n") # send bytes back to client

    await writer.drain() 
    # makes sure the data gets pushed through the connection appropriately.

    print(f"Response sent to {address}")
    writer.close()
    await writer.wait_closed()
    print(f"Connection closed: {address}")


async def main():
    server = await asyncio.start_server(
        handle_client,
        HOST,
        PORT,
    )

    print(f"MyRedis listening on {HOST}:{PORT}")

    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
    # asyncio lets the program switch between clients while one client is waiting.