"""In-process fan-out of "the queue changed" signals to connected WebSocket clients.

Messages carry no patient data: clients simply re-fetch the queue through the
authenticated, audited REST endpoint. A single API process is enough for Phase 1;
Phase 4 moves this to Redis pub/sub so several API replicas can share it.
"""

import asyncio
import contextlib
import logging
from datetime import date

logger = logging.getLogger(__name__)


class QueueNotifier:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[str]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def subscribe(self) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str]) -> None:
        self._subscribers.discard(queue)

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def _deliver(self, message: str) -> None:
        for queue in list(self._subscribers):
            with contextlib.suppress(asyncio.QueueFull):  # a stalled client misses one refresh, nothing more
                queue.put_nowait(message)

    def publish(self, day: date) -> None:
        """Thread-safe: called from synchronous route handlers after their transaction commits."""
        if self._loop is None or self._loop.is_closed():
            return
        self._loop.call_soon_threadsafe(self._deliver, f'{{"type":"queue.changed","date":"{day.isoformat()}"}}')


queue_notifier = QueueNotifier()
