"""A location typed by a person ("Koramangala, Bengaluru" or "560001") turned into what the hospital search needs.

A 6-digit PIN code is resolved offline from the hospital data, as before. Any other text is looked up with OpenStreetMap's Nominatim service (places/geocode.py), which receives only the
text the person typed. The text and the position it resolves to are never logged, stored or put in an address.
"""
from __future__ import annotations

import re

from fastapi import Request

from ..hospitals.location_service import HospitalRequestError
from ..places.geocode import Geocoder, GeocodeError
from ..places.ratelimit import SHARED

PIN = re.compile(r"^[1-9][0-9]{5}$")
MIN_CHARS, MAX_CHARS = 2, 120
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class PlaceSearchUnavailable(RuntimeError):
    """The place-name service could not be reached."""


def geocoder_of(request: Request) -> Geocoder:
    state = request.app.state
    with state.lock:
        if state.geocoder is None:
            state.geocoder = Geocoder(limiter=SHARED)
    return state.geocoder


def resolve_typed_location(request: Request, text) -> tuple[dict, str | None]:
    """({"pincode": ...} or {"latitude": ..., "longitude": ...}, a short name for the place or None). Raises HospitalRequestError for text that cannot be used or a place that does not exist,
    and PlaceSearchUnavailable when the place-name service cannot be reached."""
    if not isinstance(text, str):
        raise HospitalRequestError("invalid_location_text", "Type an area, a city or a 6-digit PIN code.")
    value = " ".join(text.split())
    compact = value.replace(" ", "")
    if PIN.match(compact):
        return {"pincode": compact}, None
    if not MIN_CHARS <= len(value) <= MAX_CHARS or CONTROL.search(value):
        raise HospitalRequestError("invalid_location_text", f"Type an area, a city or a 6-digit PIN code ({MIN_CHARS} to {MAX_CHARS} characters).")
    try:
        found = geocoder_of(request).search(value, "IN")
    except GeocodeError as exc:
        raise PlaceSearchUnavailable(type(exc).__name__) from exc
    if found is None:
        raise HospitalRequestError("place_not_found", "That place could not be found. Check the spelling, add the city, or type a 6-digit PIN code.")
    return {"latitude": found.lat, "longitude": found.lon}, ", ".join(p.strip() for p in found.name.split(",")[:3])
