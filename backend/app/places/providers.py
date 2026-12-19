"""Where nearby facilities come from (Phase 9): a map API first, free OpenStreetMap data as the fallback.

A provider turns "kind of place + blurred position + radius" into raw records, and raw records into Facility objects:

    OverpassProvider       free, no key, data from OpenStreetMap; public servers are sometimes down or slow
    GooglePlacesProvider   Google Maps Platform, Places API (New) "Nearby Search"; needs an API key and billing

The Google provider follows Google's terms: results are not cached (the locator checks `cache_ttl_s == 0`), the key is sent
only in a header and never appears in error messages or in repr(), and its data must be shown as "Google Maps" content.
"""
from __future__ import annotations

import math

import requests

from .facility import Facility, parse_element, parse_place
from .kinds import OSM_FILTERS, RADII
from .overpass import USER_AGENT, OverpassClient, OverpassError
from .ratelimit import RateLimiter


class ProviderError(Exception):
    """The provider could not answer. The message is safe to show to developers: it never contains the API key."""


def build_query(kind: str, lat: float, lon: float, radius_m: int, limit: int = 120) -> str:
    """Overpass QL. Coordinates are written with 3 decimals, so nothing more precise than the blurred position is sent."""
    around = f"(around:{int(radius_m)},{lat:.3f},{lon:.3f})"
    body = "\n".join(f'  nwr["{k}"="{v}"]{around};' for k, v in OSM_FILTERS[kind])
    return f"[out:json][timeout:20];\n(\n{body}\n);\nout center tags {limit};"


class OverpassProvider:
    name = "osm"
    source = "OpenStreetMap contributors (via Overpass API)"
    cache_ttl_s = None                      # None: the locator's default cache time applies

    def __init__(self, client: OverpassClient | None = None):
        self.client = client or OverpassClient()

    def supports(self, kind: str) -> bool:
        return kind in OSM_FILTERS

    def radii(self, kind: str) -> tuple[int, ...]:
        return RADII[kind]

    def fetch(self, kind: str, lat: float, lon: float, radius_m: int, budget_s: float) -> list[dict]:
        try:
            return self.client.run(build_query(kind, lat, lon, radius_m), budget_s=budget_s)
        except OverpassError as e:
            raise ProviderError(str(e)) from None

    def parse(self, raw: dict, kind: str, origin: tuple[float, float]) -> Facility | None:
        return parse_element(raw, kind, origin)


class NominatimProvider:
    """Point-of-interest search in OpenStreetMap's Nominatim service: one small request, usually about a second.
    It is a keyless backup for when Overpass is down. Nominatim ranks by importance, not distance, and returns at most
    40 results, so the locator sorts by distance itself and the search area starts small. Policy: 1 request per second
    in total (shared limiter), a real User-Agent, results cached."""
    name = "nominatim"
    source = "OpenStreetMap contributors (via Nominatim)"
    cache_ttl_s = None
    URL = "https://nominatim.openstreetmap.org/search"
    QUERY = {"hospital": "hospital", "clinic": "clinic", "pharmacy": "pharmacy", "dentist": "dentist"}
    TYPES = {"hospital": {"hospital"}, "clinic": {"clinic", "doctors"}, "pharmacy": {"pharmacy"}, "dentist": {"dentist"}}
    # Nominatim returns at most 40 places, ranked by importance and not by distance. In a dense city a wide box hits that cap
    # and silently drops the nearest ones (measured: a hospital 180 m away vanished from a 3 km search but led a 1 km search),
    # so every search starts small and widens only when fewer than three facilities are found.
    _RADII = {"hospital": (1000, 3000, 8000, 20000), "pharmacy": (500, 1500, 4000, 10000), "clinic": (500, 1500, 4000, 10000),
              "dentist": (500, 1500, 4000, 10000)}

    def __init__(self, session=None, limiter: RateLimiter | None = None, timeout=(4.0, 10.0)):
        self.http = session or requests
        self.limiter = limiter or RateLimiter()
        self.timeout = timeout

    def supports(self, kind: str) -> bool:
        return kind in self.QUERY

    def radii(self, kind: str) -> tuple[int, ...]:
        return self._RADII[kind]

    def fetch(self, kind: str, lat: float, lon: float, radius_m: int, budget_s: float) -> list[dict]:
        dlat = radius_m / 111_320.0
        dlon = radius_m / (111_320.0 * max(math.cos(math.radians(lat)), 0.01))
        params = {"q": self.QUERY[kind], "format": "jsonv2", "limit": 40, "bounded": 1, "extratags": 1, "addressdetails": 1,
                  "accept-language": "en", "viewbox": f"{lon - dlon:.4f},{lat + dlat:.4f},{lon + dlon:.4f},{lat - dlat:.4f}"}
        self.limiter.wait()
        try:
            r = self.http.get(self.URL, params=params, headers={"User-Agent": USER_AGENT},
                              timeout=(self.timeout[0], max(1.0, min(self.timeout[1], budget_s))))
        except requests.exceptions.RequestException as e:
            raise ProviderError(f"nominatim.openstreetmap.org: {type(e).__name__}") from None
        if r.status_code != 200:
            raise ProviderError(f"nominatim.openstreetmap.org: HTTP {r.status_code}")
        try:
            rows = r.json()
        except ValueError:
            raise ProviderError("nominatim.openstreetmap.org: unreadable response") from None
        return list(rows) if isinstance(rows, list) else []

    def parse(self, raw: dict, kind: str, origin: tuple[float, float]) -> Facility | None:
        if raw.get("category") not in ("amenity", "healthcare") or raw.get("type") not in self.TYPES[kind]:
            return None                                               # drops noise such as a bus stop that is named "Hospital"
        tags = dict(raw.get("extratags") or {})
        tags["name"] = raw.get("name") or tags.get("name") or ""
        a = raw.get("address") or {}
        for src, dst in (("house_number", "addr:housenumber"), ("road", "addr:street"), ("suburb", "addr:suburb"),
                         ("neighbourhood", "addr:neighbourhood"), ("city", "addr:city"), ("town", "addr:town"),
                         ("village", "addr:city"), ("postcode", "addr:postcode")):
            if a.get(src) and dst not in tags:
                tags[dst] = a[src]
        try:
            element = {"type": raw.get("osm_type", "node"), "id": raw.get("osm_id", ""), "lat": float(raw["lat"]),
                       "lon": float(raw["lon"]), "tags": tags}
        except (KeyError, TypeError, ValueError):
            return None
        return parse_element(element, kind, origin)


GOOGLE_URL = "https://places.googleapis.com/v1/places:searchNearby"
# Places API (New) "Table A" types. Google has no blood-bank type, so that kind falls through to OpenStreetMap.
GOOGLE_TYPES = {"hospital": ["hospital"], "clinic": ["doctor"], "pharmacy": ["pharmacy", "drugstore"],
                "dentist": ["dentist"], "laboratory": ["medical_lab"]}
_BASIC_FIELDS = ("places.id,places.displayName,places.formattedAddress,places.location,places.googleMapsUri,"
                 "places.businessStatus,places.types,places.primaryType")
# phone, website, opening hours and rating bill at Google's higher "Enterprise" tier (1,000 free requests a month, then
# about $35 per 1,000); without them the cheaper "Pro" tier applies (5,000 free). In an emergency the phone number matters.
_CONTACT_FIELDS = ("places.nationalPhoneNumber,places.internationalPhoneNumber,places.websiteUri,places.regularOpeningHours,"
                   "places.currentOpeningHours,places.rating,places.userRatingCount")
_GOOGLE_RADII = {"hospital": (8000, 50000), "pharmacy": (3000, 15000)}


class GooglePlacesProvider:
    name = "google"
    source = "Google Maps"
    cache_ttl_s = 0.0                       # Google's terms do not allow keeping Places content: never cached

    def __init__(self, api_key: str, session=None, include_contact: bool = True, connect_timeout: float = 4.0,
                 read_timeout: float = 8.0):
        if not (api_key or "").strip():
            raise ValueError("a Google Maps API key is required")
        self._key = api_key.strip()
        self.http = session or requests
        self.include_contact = include_contact
        self.connect_timeout, self.read_timeout = connect_timeout, read_timeout

    def __repr__(self) -> str:                                  # never print the key, not even in a stack trace or log line
        return "GooglePlacesProvider(api_key=***)"

    def supports(self, kind: str) -> bool:
        return kind in GOOGLE_TYPES

    def radii(self, kind: str) -> tuple[int, ...]:
        return _GOOGLE_RADII.get(kind, (5000, 30000))

    def fetch(self, kind: str, lat: float, lon: float, radius_m: int, budget_s: float) -> list[dict]:
        body = {"includedTypes": GOOGLE_TYPES[kind], "maxResultCount": 20, "rankPreference": "DISTANCE", "languageCode": "en",
                "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lon}, "radius": float(min(radius_m, 50000))}}}
        mask = _BASIC_FIELDS + ("," + _CONTACT_FIELDS if self.include_contact else "")
        headers = {"Content-Type": "application/json", "X-Goog-Api-Key": self._key, "X-Goog-FieldMask": mask}
        try:
            r = self.http.post(GOOGLE_URL, json=body, headers=headers,
                               timeout=(self.connect_timeout, max(1.0, min(self.read_timeout, budget_s))))
        except requests.exceptions.RequestException as e:
            raise ProviderError(f"Google Places: {type(e).__name__}") from None
        if r.status_code != 200:
            raise ProviderError(self._explain(r))
        try:
            data = r.json()
        except ValueError:
            raise ProviderError("Google Places: unreadable response") from None
        return list(data.get("places", []) if isinstance(data, dict) else [])

    def parse(self, raw: dict, kind: str, origin: tuple[float, float]) -> Facility | None:
        return parse_place(raw, kind, origin)

    def _explain(self, r) -> str:
        """A readable reason for a failed call. The error body format is not guaranteed, so everything is read defensively."""
        status, message, code = r.status_code, "", ""
        try:
            err = (r.json() or {}).get("error", {})
            message, code = str(err.get("message", "")), str(err.get("status", ""))
        except (ValueError, AttributeError):
            pass
        message = message.replace(self._key, "***")[:160]
        if status in (400, 401, 403) and (code in ("PERMISSION_DENIED", "UNAUTHENTICATED") or "api key" in message.lower()):
            return ("Google Places rejected the API key or the API is not enabled for it (check the key, enable "
                    "'Places API (New)' and billing in Google Cloud)")
        if status == 429 or code == "RESOURCE_EXHAUSTED":
            return "Google Places quota exceeded"
        if status >= 500:
            return f"Google Places is temporarily unavailable (HTTP {status})"
        return f"Google Places error (HTTP {status}): {message}" if message else f"Google Places error (HTTP {status})"
