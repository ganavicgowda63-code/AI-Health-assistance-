"""Overpass API client: asks OpenStreetMap which facilities are near a point (Phase 9).

Public Overpass servers are free but sometimes slow or busy, so the client tries several mirrors and never spends more than
the time budget it is given (in an emergency every second counts). The request carries only a blurred coordinate and a
generic client name: no user id, no email, no message text.
"""
from __future__ import annotations

import time
from urllib.parse import urlparse

import requests

ENDPOINTS = ("https://overpass-api.de/api/interpreter",
             "https://overpass.kumi.systems/api/interpreter",
             "https://overpass.private.coffee/api/interpreter")
USER_AGENT = "healthcare-assistant-student-project/1.0"      # generic on purpose


class OverpassError(Exception):
    """No mirror could answer within the time budget."""


class OverpassClient:
    def __init__(self, endpoints=ENDPOINTS, session=None, connect_timeout: float = 5.0, read_timeout: float = 18.0,
                 clock=time.monotonic):
        self.endpoints = list(endpoints)
        self.http = session or requests
        self.connect_timeout, self.read_timeout = connect_timeout, read_timeout
        self._clock = clock
        self._preferred = 0                                   # the mirror that answered last time goes first next time

    def run(self, query: str, budget_s: float = 25.0) -> list[dict]:
        """Return the 'elements' of the answer. Raises OverpassError if every mirror fails or the budget runs out."""
        start, errors = self._clock(), []
        order = self.endpoints[self._preferred:] + self.endpoints[:self._preferred]
        for endpoint in order:
            host = urlparse(endpoint).netloc
            left = budget_s - (self._clock() - start)
            if left < 2.0:
                errors.append("time budget used up")
                break
            try:
                r = self.http.post(endpoint, data={"data": query}, headers={"User-Agent": USER_AGENT},
                                   timeout=(self.connect_timeout, min(self.read_timeout, left)))
            except requests.exceptions.RequestException as e:
                errors.append(f"{host}: {type(e).__name__}")
                continue
            if r.status_code != 200:                           # 429 = too many requests, 504 = server overloaded
                errors.append(f"{host}: HTTP {r.status_code}")
                continue
            try:
                data = r.json()
            except ValueError:
                errors.append(f"{host}: unreadable response")
                continue
            remark = str(data.get("remark", "")).lower()
            if remark and ("timed out" in remark or "out of memory" in remark) and not data.get("elements"):
                errors.append(f"{host}: server busy")
                continue
            self._preferred = self.endpoints.index(endpoint)
            return list(data.get("elements", []))
        raise OverpassError("; ".join(errors) or "no Overpass endpoint configured")
