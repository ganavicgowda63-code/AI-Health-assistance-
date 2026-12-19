"""A tiny shared rate limiter. Nominatim's usage policy allows at most one request per second in total, so the place-name
lookup and the nearby-facility search must wait on the same limiter, not on one each."""
from __future__ import annotations

import threading
import time


class RateLimiter:
    def __init__(self, min_interval_s: float = 1.1, clock=time.monotonic, sleep=time.sleep):
        self.min_interval_s, self._clock, self._sleep = min_interval_s, clock, sleep
        self._last = -1e9
        self._lock = threading.Lock()

    def wait(self) -> None:
        """Block until a request may be sent, then record that one is being sent."""
        with self._lock:
            pause = self.min_interval_s - (self._clock() - self._last)
            if pause > 0:
                self._sleep(pause)
            self._last = self._clock()


SHARED = RateLimiter()          # used by everything that talks to nominatim.openstreetmap.org
