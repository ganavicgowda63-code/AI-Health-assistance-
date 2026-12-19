"""User location handling for hospital discovery (Phase 8).

The browser asks the person for permission to share their location (the existing page does this; it never happens silently) and sends the numbers here. This module only VALIDATES what it is given:

  * latitude and longitude must be real numbers (not text, not true/false, not NaN or infinite), latitude in [-90, 90], longitude in [-180, 180];
  * (0, 0) is refused: it is what failed location lookups usually return, so it is "no location", not a position in the Atlantic Ocean;
  * a manually entered location is accepted as a 6-digit Indian PIN code, which is resolved OFFLINE from the hospital data itself (no outside service is called, nothing about the person leaves the
    machine). The result is the centre of the hospitals recorded with that PIN code: an approximation, and flagged as one. A free-text place name needs an outside geocoder and is not handled here
    (the older live locator behind the same URL still takes a typed place).

PRIVACY. A position is used for one request and then dropped: it is never stored, cached, written to a log, put in a URL or echoed back. `Coordinates` hides its numbers from repr(), so a stray
log line or traceback cannot print them either. Nothing here asks a device for its location.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# the area the Phase 2 hospital data covers (India), padded; a position outside it still works but is told that the data probably has nothing close
COVERAGE_LAT = (6.0, 38.0)
COVERAGE_LON = (67.0, 98.5)

_PINCODE = re.compile(r"^[1-9][0-9]{5}$")


class HospitalRequestError(ValueError):
    """A request the hospital service cannot accept: a stable `code` for programs and a plain `message` for people. Never contains the offending value."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class LocationError(HospitalRequestError):
    pass


@dataclass(frozen=True)
class Coordinates:
    latitude: float = field(repr=False)
    longitude: float = field(repr=False)
    source: str = "coordinates"          # coordinates (sent by the browser or typed) | pincode_centroid
    approximate: bool = False            # True when the position was derived (a PIN code centre), not measured


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_coordinates(latitude, longitude) -> Coordinates:
    """Return the validated position or raise LocationError. Strings are refused on purpose ("12.9,77.5" must never be read as latitude 12.9)."""
    if latitude is None or longitude is None:
        raise LocationError("missing_location", "Location is missing: send both latitude and longitude, or a 6-digit PIN code.")
    if not _is_number(latitude):
        raise LocationError("invalid_latitude", "Latitude must be a number between -90 and 90.")
    if not _is_number(longitude):
        raise LocationError("invalid_longitude", "Longitude must be a number between -180 and 180.")
    if not -90 <= latitude <= 90:
        raise LocationError("invalid_latitude", "Latitude must be between -90 and 90.")
    if not -180 <= longitude <= 180:
        raise LocationError("invalid_longitude", "Longitude must be between -180 and 180.")
    if latitude == 0 and longitude == 0:
        raise LocationError("invalid_coordinates", "The coordinates 0, 0 are not a real position (they usually mean the location lookup failed).")
    return Coordinates(float(latitude), float(longitude))


def normalize_pincode(value) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise LocationError("invalid_pincode", "A PIN code must be 6 digits.")
    pin = str(value).strip().replace(" ", "")
    if not _PINCODE.match(pin):
        raise LocationError("invalid_pincode", "A PIN code must be 6 digits and cannot start with 0.")
    return pin


def resolve_location(latitude=None, longitude=None, pincode=None, store=None) -> Coordinates:
    """Coordinates from a device/typed position, or from a PIN code (offline, from the hospital data). Exactly one way must be given."""
    has_xy = latitude is not None or longitude is not None
    if has_xy and pincode is not None:
        raise LocationError("ambiguous_location", "Send either latitude and longitude or a PIN code, not both.")
    if pincode is not None:
        pin = normalize_pincode(pincode)
        if store is None:
            from .hospital_store import get_store
            store = get_store()
        centre = store.pincode_centroid(pin)
        if centre is None:
            raise LocationError("pincode_not_found", "No hospital in the data has this PIN code, so it cannot be turned into a position. Try the coordinates, or a nearby PIN code.")
        return Coordinates(centre[0], centre[1], source="pincode_centroid", approximate=True)
    return validate_coordinates(latitude, longitude)


def within_dataset_coverage(c: Coordinates) -> bool:
    return COVERAGE_LAT[0] <= c.latitude <= COVERAGE_LAT[1] and COVERAGE_LON[0] <= c.longitude <= COVERAGE_LON[1]
