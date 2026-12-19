"""Distance between a user and a hospital (Phase 8): the Haversine (great-circle) formula.

    calculate_distance(12.9716, 77.5946, 13.0827, 80.2707)      # Bengaluru -> Chennai, about 290 km

The result is the length of the shortest path over the Earth's surface between two points, in kilometres, on a sphere of radius 6,371.0088 km (the mean Earth radius). It is a STRAIGHT-LINE
distance. It is NOT the distance by road: roads bend, rivers, hills and one-way streets add to it, and travel time depends on traffic. For a short urban trip the road is often 1.3 to 2 times longer
than the straight line, and across water or mountains it can be far more. Every API response says so (STRAIGHT_LINE_NOTE). The spherical model is accurate to about 0.5% against the true ellipsoid, far
less than the uncertainty in the hospital coordinates themselves (OpenStreetMap volunteers and survey lists).

The formula itself is the project's existing one (places/geo.py, tested there); this module adds the validation Phase 8 needs and the bounding box used to find candidates quickly.
"""
from __future__ import annotations

import math

from ..places.geo import EARTH_RADIUS_KM, bearing_deg, compass, haversine_km, valid_coords

from .location_service import HospitalRequestError, _is_number

STRAIGHT_LINE_NOTE = ("Distances are straight-line (as the crow flies), not distances by road. The route and travel time can be much longer and depend on roads and traffic; "
                      "use the directions link for the real route.")
KM_PER_DEGREE_LAT = math.pi * EARTH_RADIUS_KM / 180.0           # about 111.19 km


class InvalidCoordinates(HospitalRequestError):
    def __init__(self):
        super().__init__("invalid_coordinates", "Both positions need a latitude in [-90, 90] and a longitude in [-180, 180] as numbers.")


def _checked(lat, lon) -> tuple[float, float]:
    if not (_is_number(lat) and _is_number(lon)) or not valid_coords(lat, lon):
        raise InvalidCoordinates()
    return float(lat), float(lon)


def calculate_distance(user_latitude, user_longitude, hospital_latitude, hospital_longitude) -> float:
    """Straight-line distance in kilometres. Raises InvalidCoordinates when either position is not a usable coordinate pair."""
    ulat, ulon = _checked(user_latitude, user_longitude)
    hlat, hlon = _checked(hospital_latitude, hospital_longitude)
    return haversine_km(ulat, ulon, hlat, hlon)


def distance_or_none(user_latitude, user_longitude, hospital_latitude, hospital_longitude) -> float | None:
    """Same, but None for a hospital without usable coordinates: such a hospital is left out of distance-based results instead of being given a made-up distance."""
    try:
        return calculate_distance(user_latitude, user_longitude, hospital_latitude, hospital_longitude)
    except InvalidCoordinates:
        return None


def direction_from(user_latitude: float, user_longitude: float, hospital_latitude: float, hospital_longitude: float) -> str:
    """Compass direction (N, NE, ...) from the user to the hospital."""
    return compass(bearing_deg(user_latitude, user_longitude, hospital_latitude, hospital_longitude))


def bounding_box(latitude: float, longitude: float, radius_km: float) -> tuple[float, float, float, float]:
    """(min_lat, max_lat, min_lon, max_lon) of a box that contains the whole circle of `radius_km`. Used only to pick candidates; the exact circle is applied with calculate_distance.
    Near the poles or the antimeridian the longitude range widens to the whole range, so nothing is wrongly left out."""
    dlat = radius_km / KM_PER_DEGREE_LAT
    min_lat, max_lat = max(-90.0, latitude - dlat), min(90.0, latitude + dlat)
    widest = max(abs(min_lat), abs(max_lat))
    if widest >= 89.0:
        return min_lat, max_lat, -180.0, 180.0
    dlon = radius_km / (KM_PER_DEGREE_LAT * math.cos(math.radians(widest)))
    if dlon >= 180.0:
        return min_lat, max_lat, -180.0, 180.0
    min_lon, max_lon = longitude - dlon, longitude + dlon
    if min_lon < -180.0 or max_lon > 180.0:                       # crosses the antimeridian: take everything in the latitude band (the exact test removes the rest)
        return min_lat, max_lat, -180.0, 180.0
    return min_lat, max_lat, min_lon, max_lon
