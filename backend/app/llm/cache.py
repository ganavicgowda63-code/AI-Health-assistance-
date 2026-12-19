"""A short in-memory cache for paid answers: an identical request within ten minutes is not paid for twice. Nothing is written to disk."""
from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from copy import deepcopy

CACHE_SIZE, CACHE_TTL_S = 100, 600.0


class AnswerCache:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._items: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def key(request) -> str:
        return hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode("utf-8")).hexdigest()

    def get(self, key: str | None):
        if key is None:
            return None
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            at, value = item
            if self._clock() - at > CACHE_TTL_S:
                del self._items[key]
                return None
        out = deepcopy(value)
        out.cached = True
        return out

    def put(self, key: str | None, value) -> None:
        if key is None:
            return
        with self._lock:
            self._items[key] = (self._clock(), deepcopy(value))
            while len(self._items) > CACHE_SIZE:
                self._items.popitem(last=False)
