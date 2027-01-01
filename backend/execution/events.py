"""In-process event stream with a short replay buffer for reconnecting clients."""

from __future__ import annotations

import queue
import threading
from collections import deque
from typing import Any


class EventBus:
    def __init__(self, replay: int = 1000):
        self._lock = threading.Lock()
        self._seq = 0
        self._recent: deque[dict] = deque(maxlen=replay)
        self._subscribers: set[queue.Queue] = set()

    def publish(self, type_: str, **data: Any) -> None:
        with self._lock:
            self._seq += 1
            event = {"id": self._seq, "type": type_, **data}
            self._recent.append(event)
            for q in list(self._subscribers):
                try:
                    q.put_nowait(event)
                except queue.Full:  # a stalled client reconnects and replays
                    self._subscribers.discard(q)
                    while not q.empty():
                        q.get_nowait()
                    q.put_nowait(None)

    def subscribe(self, after: int | None = None) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=5000)
        with self._lock:
            if after is not None:
                for e in self._recent:
                    if e["id"] > after:
                        q.put_nowait(e)
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            self._subscribers.discard(q)

    def close(self) -> None:
        with self._lock:
            for q in self._subscribers:
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass
            self._subscribers.clear()
