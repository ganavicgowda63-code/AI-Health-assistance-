"""A small in-memory sliding-window rate limiter (Phase 10). Per client address, per route. Not shared between processes."""
from __future__ import annotations

import threading
import time
from collections import deque

MAX_KEYS = 5000            # bound on remembered clients: stale ones are dropped first


class RateLimiter:
    def __init__(self, limit_per_window: int, window_s: float = 60.0, clock=time.monotonic):
        self.limit, self.window_s, self._clock = limit_per_window, window_s, clock
        self._hits: dict[str, deque] = {}
        self._lock = threading.Lock()

    def check(self, key: str, weight: int = 1) -> tuple[bool, int]:
        """(allowed, seconds to wait). `weight` > 1 makes a route cost more. A limit of 0 turns the limiter off."""
        if self.limit <= 0:
            return True, 0
        now = self._clock()
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and now - q[0] >= self.window_s:
                q.popleft()
            if len(q) + weight > self.limit:
                return False, max(1, int(self.window_s - (now - q[0])) + 1) if q else 1
            q.extend([now] * weight)
            if len(self._hits) > MAX_KEYS:
                for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window_s][:MAX_KEYS // 2]:
                    del self._hits[k]
            return True, 0
