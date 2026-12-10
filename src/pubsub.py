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

    async def subscribe(self, writer: asyncio.StreamWriter, channels: List[str],
                        subscriber: Optional[Subscriber] = None) -> tuple:
        """Subscribe a connection to channels. Pass the connection's existing
        Subscriber to add more channels to it, so it keeps one queue."""
        from .protocol import RESPProtocol
        protocol = RESPProtocol()

        if subscriber is None:
            subscriber = Subscriber(writer)

        async with self._lock:
            for channel in channels:
                subs = self._subscribers.setdefault(channel, [])
                if subscriber not in subs:
                    subs.append(subscriber)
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
            for sub in subscribers:
                await sub.enqueue_message(encoded_message)
            return len(subscribers)

    def has_subscriber(self, subscriber: Subscriber) -> bool:
        """True if this subscriber is still on at least one channel."""
        return any(subscriber in subs for subs in self._subscribers.values())

    def get_subscriber_count(self, channel: str) -> int:
        return len(self._subscribers.get(channel, []))