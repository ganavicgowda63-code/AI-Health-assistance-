"""Builds the hospital locator from the settings: a map API first, OpenStreetMap as the backup (Phase 9)."""
from __future__ import annotations

from ..core.config import Settings, get_settings
from .locator import HospitalLocator
from .providers import GooglePlacesProvider, NominatimProvider, OverpassProvider
from .ratelimit import SHARED


def get_locator(settings: Settings | None = None) -> HospitalLocator:
    """Order of providers: Google Places (if GOOGLE_MAPS_API_KEY is set and MAPS_PROVIDER is auto/google), then the two keyless
    OpenStreetMap routes: Nominatim (usually about a second) and Overpass (complete, but its public servers are often busy).
    MAPS_OSM_FALLBACK=0 removes the OpenStreetMap routes when Google is in use; MAPS_PROVIDER=osm never uses Google."""
    cfg = settings or get_settings()
    providers = []
    use_google = cfg.maps_provider in ("auto", "google") and cfg.has_maps_key
    if use_google:
        providers.append(GooglePlacesProvider(cfg.google_maps_api_key, include_contact=cfg.maps_include_contact))
    if not use_google or cfg.maps_osm_fallback:
        providers += [NominatimProvider(limiter=SHARED), OverpassProvider()]
    return HospitalLocator(providers=providers)
