"""Facility records parsed from OpenStreetMap elements, and how they are ranked (Phase 9)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import quote, urlsplit

from .geo import bearing_deg, compass, haversine_km

_BARE_HOST = re.compile(r"^(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:[/?#]\S*)?$", re.I)


def web_url(value: str) -> str:
    """A link from a data source, or "" unless it is a plain http(s) URL.

    OpenStreetMap tags can be edited by anyone and the page shows them as links, so schemes such as javascript: or data:
    must never get through. A bare "www.hospital.org" (common in OSM) becomes https://www.hospital.org."""
    v = (value or "").strip()
    if not v or len(v) > 300 or re.search(r"\s", v):
        return ""
    parts = urlsplit(v)
    if parts.scheme in ("http", "https"):
        return v if parts.netloc else ""
    if re.match(r"^[a-z][a-z0-9+.-]*:", v, re.I):          # any other scheme: javascript:, data:, file:, ...
        return ""
    return "https://" + v if _BARE_HOST.match(v) else ""

# a specialised hospital cannot treat a heart attack: in an emergency such names are pushed down the list
_SPECIALIST = re.compile(r"\b(?:eye|dental|dentist|ent|skin|ayurved\w*|homeo\w*|unani|veterinary|animal|physio\w*|rehab\w*|"
                         r"fertility|ivf|cosmetic|hair|de-?addiction|psychiatr\w*|maternity|cancer|chemist)\b", re.I)
EMERGENCY_BONUS_KM = 2.0      # OSM says the hospital has an emergency department
OPEN_24_7_BONUS_KM = 0.7
SPECIALIST_PENALTY_KM = 3.0
NO_ER_PENALTY_KM = 50.0       # OSM says "emergency=no": only if nothing else is near


@dataclass
class Facility:
    name: str
    kind: str
    lat: float
    lon: float
    distance_km: float
    direction: str
    address: str = ""
    phone: str = ""
    website: str = ""
    opening_hours: str = ""
    is_24_7: bool = False
    emergency_dept: bool | None = None     # None = the data source does not say
    operator: str = ""
    osm_url: str = ""
    open_now: bool | None = None
    rating: float | None = None
    rating_count: int | None = None
    maps_url: str = ""                     # the provider's own page for the place (Google Maps / OpenStreetMap)
    call_number: str = ""                  # phone in international format when known: what the tel: link dials
    provider: str = ""                     # which data source produced this record: "google" or "osm"
    score: float = field(default=0.0, repr=False)

    @property
    def directions_url(self) -> str:
        """Opens the maps app with turn-by-turn directions; it starts from wherever the phone currently is."""
        return f"https://www.google.com/maps/dir/?api=1&destination={self.lat:.6f},{self.lon:.6f}"

    @property
    def call_url(self) -> str:
        raw = self.call_number or self.phone
        digits = re.sub(r"[^\d+]", "", raw.split(";")[0]) if raw else ""
        return f"tel:{digits}" if len(digits) >= 5 else ""

    def to_dict(self) -> dict:
        return {"name": self.name, "kind": self.kind, "distance_km": round(self.distance_km, 2), "direction": self.direction,
                "address": self.address, "phone": self.phone, "call_url": self.call_url, "website": self.website,
                "opening_hours": self.opening_hours, "open_24_7": self.is_24_7, "open_now": self.open_now,
                "emergency_department": self.emergency_dept, "rating": self.rating, "rating_count": self.rating_count,
                "lat": self.lat, "lon": self.lon, "directions_url": self.directions_url, "maps_url": self.maps_url or self.osm_url,
                "osm_url": self.osm_url, "operator": self.operator, "provider": self.provider}


def _address(tags: dict) -> str:
    street = " ".join(x for x in (tags.get("addr:housenumber"), tags.get("addr:street")) if x)
    parts = [tags.get("addr:housename"), street, tags.get("addr:suburb") or tags.get("addr:neighbourhood"),
             tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:district"), tags.get("addr:postcode")]
    return ", ".join(p for p in parts if p)


def _is_24_7(opening_hours: str) -> bool:
    h = opening_hours.replace(" ", "").lower()
    return h.startswith("24/7") or "mo-su00:00-24:00" in h


def _emergency_dept(tags: dict) -> bool | None:
    flag = (tags.get("emergency") or "").lower()
    if flag == "yes" or "emergency" in (tags.get("healthcare:speciality") or "").lower():
        return True
    if flag == "no":
        return False
    return None


def parse_element(el: dict, kind: str, origin: tuple[float, float]) -> Facility | None:
    """One Overpass element -> Facility, or None if it has no name or no position (nobody can navigate to 'hospital')."""
    tags = el.get("tags") or {}
    name = (tags.get("name:en") or tags.get("name") or tags.get("operator") or tags.get("brand") or "").strip()
    pos = el if "lat" in el else (el.get("center") or {})
    if not name or "lat" not in pos or "lon" not in pos:
        return None
    lat, lon = float(pos["lat"]), float(pos["lon"])
    hours = (tags.get("opening_hours") or "").strip()
    typ, oid = el.get("type", "node"), el.get("id", "")
    return Facility(
        name=name, kind=kind, lat=lat, lon=lon,
        distance_km=haversine_km(origin[0], origin[1], lat, lon),
        direction=compass(bearing_deg(origin[0], origin[1], lat, lon)),
        address=_address(tags), phone=(tags.get("phone") or tags.get("contact:phone") or tags.get("contact:mobile") or "").strip(),
        website=web_url(tags.get("website") or tags.get("contact:website") or ""), opening_hours=hours,
        is_24_7=_is_24_7(hours), emergency_dept=_emergency_dept(tags), operator=(tags.get("operator") or "").strip(),
        osm_url=f"https://www.openstreetmap.org/{typ}/{oid}" if oid != "" else "")


_ER_NAME = re.compile(r"\b(?:emergency|casualty|trauma)\b", re.I)


def parse_place(p: dict, kind: str, origin: tuple[float, float]) -> Facility | None:
    """One Google Places API (New) place -> Facility, or None if it is unusable or closed for good.
    Google does not say whether a hospital has an emergency department, so that flag is only set from the name."""
    name = ((p.get("displayName") or {}).get("text") or "").strip()
    loc = p.get("location") or {}
    if not name or "latitude" not in loc or "longitude" not in loc:
        return None
    if p.get("businessStatus") in ("CLOSED_PERMANENTLY", "CLOSED_TEMPORARILY"):
        return None
    lat, lon = float(loc["latitude"]), float(loc["longitude"])
    days = [str(d) for d in ((p.get("regularOpeningHours") or {}).get("weekdayDescriptions") or [])]
    is_24_7 = len(days) >= 7 and all("open 24 hours" in d.lower() for d in days)
    open_now = (p.get("currentOpeningHours") or {}).get("openNow")
    if open_now is None:
        open_now = (p.get("regularOpeningHours") or {}).get("openNow")
    count = p.get("userRatingCount")
    return Facility(
        name=name, kind=kind, lat=lat, lon=lon,
        distance_km=haversine_km(origin[0], origin[1], lat, lon),
        direction=compass(bearing_deg(origin[0], origin[1], lat, lon)),
        address=(p.get("formattedAddress") or "").strip(),
        phone=(p.get("nationalPhoneNumber") or p.get("internationalPhoneNumber") or "").strip(),
        call_number=(p.get("internationalPhoneNumber") or "").strip(),
        website=web_url(p.get("websiteUri") or ""), opening_hours="24/7" if is_24_7 else "; ".join(days)[:300],
        is_24_7=is_24_7, open_now=open_now if isinstance(open_now, bool) else None,
        emergency_dept=True if (kind == "hospital" and _ER_NAME.search(name)) else None,
        rating=float(p["rating"]) if isinstance(p.get("rating"), (int, float)) else None,
        rating_count=int(count) if isinstance(count, (int, float)) else None,
        maps_url=web_url(p.get("googleMapsUri") or ""))


def _norm_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def dedupe(facilities: list[Facility]) -> list[Facility]:
    """OpenStreetMap often maps one hospital twice (a point and a building outline). Keep the richer record."""
    kept: list[Facility] = []
    for f in sorted(facilities, key=lambda x: x.distance_km):
        twin = next((k for k in kept if _norm_name(k.name) == _norm_name(f.name)
                     and haversine_km(k.lat, k.lon, f.lat, f.lon) < 0.3), None)
        if twin is None:
            kept.append(f)
            continue
        for attr in ("address", "phone", "website", "opening_hours", "operator"):
            if not getattr(twin, attr) and getattr(f, attr):
                setattr(twin, attr, getattr(f, attr))
        twin.is_24_7 = twin.is_24_7 or f.is_24_7
        if twin.emergency_dept is None:
            twin.emergency_dept = f.emergency_dept
    return kept


def rank(facilities: list[Facility], emergency: bool) -> list[Facility]:
    """Nearest first. In an emergency, hospitals known to have an emergency department (or open 24/7) get a head start, and
    specialist or 'no emergency' hospitals are pushed down, but a very near plain hospital still beats a far one."""
    for f in facilities:
        s = f.distance_km
        if emergency:
            if f.emergency_dept is True:
                s -= EMERGENCY_BONUS_KM
            if f.is_24_7:
                s -= OPEN_24_7_BONUS_KM
            if f.emergency_dept is False:
                s += NO_ER_PENALTY_KM
            if _SPECIALIST.search(f.name) and f.emergency_dept is not True:
                s += SPECIALIST_PENALTY_KM
        f.score = s
    return sorted(facilities, key=lambda f: (f.score, f.distance_km))


def maps_search_url(kind_label: str, lat: float | None = None, lon: float | None = None) -> str:
    """A link that works even when our own lookup fails; with coordinates it centres the map on the (blurred) position."""
    q = quote(f"{kind_label} near me" if lat is None else kind_label)
    if lat is None or lon is None:
        return f"https://www.google.com/maps/search/{q}"
    return f"https://www.google.com/maps/search/{q}/@{lat:.3f},{lon:.3f},14z"
