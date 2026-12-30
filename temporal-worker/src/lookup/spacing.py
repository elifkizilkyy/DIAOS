"""Keeping one source's requests apart within a worker process (arXiv: 3 s, DBLP: 1 s)."""

from __future__ import annotations

import asyncio
import threading
import time


class Spacing:
    """Keeps requests at least `interval` seconds apart within this process, across event loops."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._next_free = 0.0

    async def wait(self, interval: float) -> None:
        if interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_free)
            self._next_free = start + interval
        if start > now:
            await asyncio.sleep(start - now)
