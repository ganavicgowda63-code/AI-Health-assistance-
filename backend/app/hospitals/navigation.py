"""Links for one hospital (Phase 8): directions, a map page, a phone link and a website.

Everything is built from the hospital's own recorded coordinates, phone and website. Nothing is invented: a hospital without a usable coordinate pair gets no directions link, one without a recorded
phone number gets no call link. The user's own position is NEVER put into a link: the directions link names only the destination, so the maps app starts from wherever the phone is (and the
position is not sent to this server's logs or to a third party by this code).
"""
from __future__ import annotations

import re

from ..places.facility import web_url
from ..places.geo import valid_coords

from .location_service import _is_number


def _ok(lat, lon) -> bool:
    return _is_number(lat) and _is_number(lon) and valid_coords(lat, lon)


def directions_url(latitude, longitude) -> str | None:
    """Google Maps directions to the hospital (destination only). Opens the route planner in the Google Maps app or website."""
    if not _ok(latitude, longitude):
        return None
    return f"https://www.google.com/maps/dir/?api=1&destination={float(latitude):.6f},{float(longitude):.6f}"


def map_url(latitude, longitude) -> str | None:
    """OpenStreetMap page centred on the hospital (an alternative that needs no Google account)."""
    if not _ok(latitude, longitude):
        return None
    lat, lon = float(latitude), float(longitude)
    return f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=17/{lat:.6f}/{lon:.6f}"


def call_url(phone) -> str | None:
    """A tel: link for the FIRST number in the recorded phone text, or None. A value with fewer than 5 digits is not a usable number."""
    if not isinstance(phone, str) or not phone.strip():
        return None
    digits = re.sub(r"[^\d+]", "", phone.split(";")[0].split(",")[0])
    return f"tel:{digits}" if len(re.sub(r"\D", "", digits)) >= 5 else None


def website_url(website) -> str | None:
    """The recorded website if it is a plain http(s) address (OpenStreetMap values are user-edited: javascript: and similar are dropped)."""
    return web_url(website) or None if isinstance(website, str) else None
