"""Find nearby hospitals, clinics and pharmacies (Phase 9).

    locator = HospitalLocator(providers=[GooglePlacesProvider(key), OverpassProvider()])   # a map API first, OpenStreetMap as backup
    result = locator.nearby(12.9716, 77.5946, kind="hospital", emergency=True)
    for f in result.facilities:  print(f.name, f.distance_km, f.direction, f.phone, f.directions_url)

Privacy: the position is blurred to about 100 m before it is sent to any map service; OpenStreetMap results are cached only in
memory for a few minutes (keyed by the blurred position), Google results are not cached at all, and nothing is written to disk
or logged. Distances are straight-line, computed on this machine from the exact position.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field

from .facility import Facility, dedupe, maps_search_url, rank
from .geo import blur, valid_coords
from .geocode import Geocoder, GeocodeError
from .kinds import LABELS, OSM_FILTERS
from .overpass import OverpassClient
from .providers import OverpassProvider, ProviderError, build_query  # noqa: F401  (build_query is re-exported)
from .ratelimit import SHARED as SHARED_LIMITER

PRIMARY_SHARE = 0.6        # a provider that has a fallback behind it may use at most this share of the remaining time


@dataclass
class LocatorResult:
    ok: bool                                   # False = the lookup failed (see error); the fallback links still work
    facilities: list[Facility] = field(default_factory=list)
    kind: str = "hospital"
    radius_m: int = 0
    error: str = ""
    cached: bool = False
    center: dict | None = None                 # for place searches: where the place name was resolved to
    fallback: dict = field(default_factory=dict)   # links that work without us: {"maps_search": url}
    source: str = ""                           # attribution text of the provider that answered ("Google Maps", "OpenStreetMap ...")
    provider: str = ""
    notes: list[str] = field(default_factory=list)   # for developers: why an earlier provider was skipped

    def to_dict(self) -> dict:
        return {"ok": self.ok, "kind": self.kind, "radius_m": self.radius_m, "error": self.error, "cached": self.cached,
                "center": self.center, "fallback": self.fallback, "source": self.source, "provider": self.provider,
                "notes": self.notes, "facilities": [f.to_dict() for f in self.facilities]}


class HospitalLocator:
    def __init__(self, overpass: OverpassClient | None = None, geocoder: Geocoder | None = None, providers=None,
                 cache_ttl_s: float = 900.0, cache_size: int = 64, clock=time.monotonic):
        self.providers = list(providers) if providers else [OverpassProvider(overpass)]
        self.geocoder = geocoder or Geocoder(limiter=SHARED_LIMITER)
        self.cache_ttl_s, self.cache_size, self._clock = cache_ttl_s, cache_size, clock
        self._cache: OrderedDict[tuple, tuple[float, list[dict]]] = OrderedDict()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ main entry points
    def nearby(self, lat, lon, kind: str = "hospital", limit: int = 5, emergency: bool = False,
               budget_s: float = 20.0) -> LocatorResult:
        """The `limit` nearest facilities of this kind. Never raises: on failure `ok` is False and `fallback` has a maps link."""
        kind = kind if kind in OSM_FILTERS else "hospital"
        label = LABELS[kind]
        if not valid_coords(lat, lon):
            return LocatorResult(False, kind=kind, error="invalid coordinates", fallback={"maps_search": maps_search_url(label)})
        lat, lon = float(lat), float(lon)
        blat, blon = blur(lat), blur(lon)
        fallback = {"maps_search": maps_search_url(label, blat, blon)}
        usable = [p for p in self.providers if p.supports(kind)]
        start, notes, empty_ok = self._clock(), [], None
        for i, provider in enumerate(usable):
            left = budget_s - (self._clock() - start)
            if left < 2.0:
                notes.append("time budget used up")
                break
            share = left if i == len(usable) - 1 else left * PRIMARY_SHARE
            result = self._search(provider, kind, lat, lon, blat, blon, limit, emergency, share)
            result.fallback = fallback
            if result.ok and result.facilities:
                result.notes = notes
                return result
            notes.append(f"{provider.name}: {result.error or 'no results'}")
            if result.ok:
                empty_ok = result                       # reached the service, it simply knows of nothing nearby
        if empty_ok is not None:
            empty_ok.notes = notes
            return empty_ok
        return LocatorResult(False, kind=kind, error="; ".join(notes) or "no provider supports this kind of place",
                             fallback=fallback, notes=notes)

    def near_place(self, place: str, kind: str = "hospital", region: str = "ANY", limit: int = 5,
                   emergency: bool = False, budget_s: float = 25.0) -> LocatorResult:
        """Same as nearby(), starting from a place name or PIN code typed by the user."""
        kind = kind if kind in OSM_FILTERS else "hospital"
        generic = {"maps_search": maps_search_url(LABELS[kind])}
        start = self._clock()
        try:
            spot = self.geocoder.search(place, region)
        except GeocodeError as e:
            return LocatorResult(False, kind=kind, error=f"place lookup failed ({e})", fallback=generic)
        if spot is None:
            return LocatorResult(False, kind=kind, error=f"could not find the place '{place}'", fallback=generic)
        result = self.nearby(spot.lat, spot.lon, kind, limit, emergency, max(budget_s - (self._clock() - start), 3.0))
        result.center = {"name": spot.name, "lat": round(spot.lat, 4), "lon": round(spot.lon, 4)}
        return result

    # ------------------------------------------------------------------ one provider
    def _search(self, provider, kind, lat, lon, blat, blon, limit, emergency, budget_s: float) -> LocatorResult:
        need, start = min(limit, 3), self._clock()
        found: list[Facility] = []
        radius_used, error, all_cached = 0, "", True
        for radius in provider.radii(kind):
            elements, cached, err = self._records(provider, kind, blat, blon, radius, budget_s - (self._clock() - start))
            if err:
                error = err
                break
            all_cached &= cached
            radius_used = radius
            parsed = [provider.parse(e, kind, (lat, lon)) for e in elements]
            found = dedupe([f for f in parsed if f])
            if len(found) >= need:
                break
        for f in found:
            f.provider = provider.name
        facilities = rank(found, emergency)[:limit]
        base = dict(kind=kind, radius_m=radius_used, source=provider.source, provider=provider.name)
        if error and not facilities:
            return LocatorResult(False, error=error, **base)
        return LocatorResult(True, facilities, error=error, cached=all_cached and radius_used > 0, **base)

    # ------------------------------------------------------------------ cache + network
    def _records(self, provider, kind: str, blat: float, blon: float, radius: int, left_s: float):
        """(records, from_cache, error). The cache key is the blurred position: no exact location is ever stored."""
        ttl = self.cache_ttl_s if provider.cache_ttl_s is None else provider.cache_ttl_s
        key = (provider.name, kind, blat, blon, radius)
        if ttl > 0:
            with self._lock:
                hit = self._cache.get(key)
                if hit and self._clock() - hit[0] < ttl:
                    self._cache.move_to_end(key)
                    return hit[1], True, ""
        if left_s < 3.0:
            return [], False, "time budget used up"
        try:
            records = provider.fetch(kind, blat, blon, radius, left_s)
        except ProviderError as e:
            return [], False, str(e)
        if ttl > 0:
            with self._lock:
                self._cache[key] = (self._clock(), records)
                while len(self._cache) > self.cache_size:
                    self._cache.popitem(last=False)
        return records, False, ""
