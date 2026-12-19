"""Small geometry helpers for the hospital locator (Phase 9). No network, no state."""
from __future__ import annotations

import math

EARTH_RADIUS_KM = 6371.0088
_COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
BLUR_DECIMALS = 3          # 0.001 degree is about 110 m: enough to find the nearest hospital, too coarse to identify a house


def valid_coords(lat, lon) -> bool:
    """True for real coordinates. (0, 0) is rejected: it is what failed location lookups usually return."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return False
    return (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180
            and not (lat == 0 and lon == 0))


def blur(value: float, decimals: int = BLUR_DECIMALS) -> float:
    """Round a coordinate before it leaves this machine."""
    return round(float(value), decimals)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle (straight-line) distance in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi, dlmb = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def bearing_deg(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial compass bearing from point 1 to point 2, 0-360 degrees."""
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(y, x)) + 360) % 360


def compass(bearing: float) -> str:
    """'N', 'NE', ... for a bearing in degrees."""
    return _COMPASS[int((bearing % 360) / 45 + 0.5) % 8]
