"""Place name or PIN code -> coordinates, with OpenStreetMap's Nominatim service (Phase 9).

Nominatim's usage policy: at most one request per second, a real User-Agent, and cache results. Only the place text the user
typed ("Koramangala, Bengaluru", "560001") is sent, never anything else about the user.
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass

import requests

from .geo import valid_coords
from .overpass import USER_AGENT
from .ratelimit import RateLimiter

_PIN = re.compile(r"\s*(\d{6})\s*")
_COUNTRY = {"IN": "in", "US": "us", "CA": "ca", "GB": "gb", "AU": "au"}


class GeocodeError(Exception):
    """The geocoding service could not be reached."""


@dataclass
class GeoPlace:
    lat: float
    lon: float
    name: str


class Geocoder:
    URL = "https://nominatim.openstreetmap.org/search"

    def __init__(self, session=None, min_interval_s: float = 1.1, timeout=(5.0, 10.0), clock=time.monotonic,
                 sleep=time.sleep, cache_ttl_s: float = 86400.0, limiter: RateLimiter | None = None):
        self.http = session or requests
        self.timeout = timeout
        self._clock, self.cache_ttl_s = clock, cache_ttl_s
        self.limiter = limiter or RateLimiter(min_interval_s, clock, sleep)    # pass ratelimit.SHARED to share it with the POI search
        self._cache: dict[tuple, tuple[float, GeoPlace | None]] = {}
        self._lock = threading.Lock()

    def search(self, place: str, region: str = "ANY") -> GeoPlace | None:
        """The best match for the place, or None if there is none. Raises GeocodeError if the service is unreachable."""
        place = (place or "").strip()
        if not place:
            return None
        region = (region or "ANY").upper()
        key = (place.lower(), region)
        with self._lock:
            hit = self._cache.get(key)
            if hit and self._clock() - hit[0] < self.cache_ttl_s:
                return hit[1]
        self.limiter.wait()                                                 # the one-request-per-second rule
        params = {"q": place, "format": "jsonv2", "limit": 1, "accept-language": "en"}
        pin = _PIN.fullmatch(place)
        if pin:                                                             # a bare 6-digit PIN code is an Indian postal code
            params.update(q=f"{pin.group(1)}, India", countrycodes="in")
        elif region in _COUNTRY:
            params["countrycodes"] = _COUNTRY[region]
        try:
            r = self.http.get(self.URL, params=params, headers={"User-Agent": USER_AGENT}, timeout=self.timeout)
        except requests.exceptions.RequestException as e:
            raise GeocodeError(f"{type(e).__name__}") from e
        if r.status_code != 200:
            raise GeocodeError(f"HTTP {r.status_code}")
        try:
            rows = r.json()
        except ValueError as e:
            raise GeocodeError("unreadable response") from e
        found = None
        if rows and valid_coords(rows[0].get("lat"), rows[0].get("lon")):
            found = GeoPlace(float(rows[0]["lat"]), float(rows[0]["lon"]), str(rows[0].get("display_name", place)))
        with self._lock:
            self._cache[key] = (self._clock(), found)
        return found
