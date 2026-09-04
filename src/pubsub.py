"""
Pub/Sub implementation for MyRedis.
"""
import asyncio
import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


class Subscriber:
    def __init__(self, writer: asyncio.StreamWriter):
        self.writer = writer
        self.queue: asyncio.Queue[bytes] = asyncio.Queue()
        self.active = True
        self.id = id(self)

    async def enqueue_message(self, data: bytes) -> None:
        if not self.active:
            return
        await self.queue.put(data)

    def mark_inactive(self) -> None:
        self.active = False

    async def shutdown(self) -> None:
        """Send a sentinel to unblock the subscriber loop."""
        await self.queue.put(None)   # None = sentinel
        self.active = False


class PubSub:
    def __init__(self):
        self._subscribers: Dict[str, List[Subscriber]] = {}
        self._lock = asyncio.Lock()

    async def subscribe(self, writer: asyncio.StreamWriter, channels: List[str]) -> tuple:
        from .protocol import RESPProtocol
        protocol = RESPProtocol()

        subscriber = Subscriber(writer)
        
        async with self._lock:
            for channel in channels:
                if channel not in self._subscribers:
                    self._subscribers[channel] = []
                self._subscribers[channel].append(subscriber)
                print(f"[SUBSCRIBE] channel={channel!r}")
                print(f"[SUBSCRIBE] total subscribers={len(self._subscribers[channel])}")
                logger.info(f"Client subscribed to '{channel}'")

        # Build confirmation responses using **bytes** (bulk strings)
        responses = []
        for channel in channels:
            count = len(self._subscribers.get(channel, []))
            # All elements must be bytes to be encoded as bulk strings
            responses.append(protocol.encode_response([
                b"subscribe",
                channel.encode('utf-8'),
                count
            ]))

        return subscriber, responses

    async def unsubscribe(self, writer: asyncio.StreamWriter, channels: Optional[List[str]] = None) -> List[str]:
        unsubscribed = []
        async with self._lock:
            if not channels:
                channels_to_remove = []
                for channel, subs in self._subscribers.items():
                    if any(s.writer == writer for s in subs):
                        channels_to_remove.append(channel)
                if not channels_to_remove:
                    return []
                channels = channels_to_remove

            for channel in channels:
                if channel in self._subscribers:
                    original_len = len(self._subscribers[channel])
                    self._subscribers[channel] = [
                        s for s in self._subscribers[channel]
                        if s.writer != writer
                    ]
                    if len(self._subscribers[channel]) < original_len:
                        unsubscribed.append(channel)
                        logger.info(f"Client unsubscribed from '{channel}'")
                    if not self._subscribers[channel]:
                        del self._subscribers[channel]
        return unsubscribed

    async def publish(self, channel: str, message: bytes) -> int:
        from .protocol import RESPProtocol
        protocol = RESPProtocol()

        encoded_message = protocol.encode_response([
            b"message",
            channel.encode("utf-8"),
            message,
        ])

        async with self._lock:
            subscribers = self._subscribers.get(channel, [])

            print(f"[PUBLISH] channel={channel!r}")
            print(f"[PUBLISH] message={message!r}")
            print(f"[PUBLISH] subscribers={len(subscribers)}")

            for sub in subscribers:
                print(
                    f"[PUBLISH] subscriber id={sub.id}, "
                    f"active={sub.active}, "
                    f"queue_size={sub.queue.qsize()}"
                )

                await sub.enqueue_message(encoded_message)

                print(
                    f"[PUBLISH] after enqueue "
                    f"queue_size={sub.queue.qsize()}"
                )

            return len(subscribers)

    def get_subscriber_count(self, channel: str) -> int:
        return len(self._subscribers.get(channel, []))