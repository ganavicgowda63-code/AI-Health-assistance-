"""Nearby hospital search, filtering and details (Phase 8).

    from backend.app.hospitals.hospital_search import find_nearby_hospitals
    find_nearby_hospitals(12.9716, 77.5946, radius_km=10, limit=20)        # example coordinates

HOW A SEARCH WORKS
  1. The position is validated (location_service). Radius and limit are validated here.
  2. The spatial index returns every hospital with coordinates inside the bounding box of the circle (and passing the filters).
  3. The exact Haversine distance is computed (distance_service) for each; hospitals farther than the radius are dropped. Hospitals without usable coordinates are not in the index, so they can never
     appear with an invented distance.
  4. Results are sorted by distance (ties by id, so the order is stable). Records the Phase 2 cleaning flagged as POSSIBLE duplicates (same group) are collapsed to the nearest one, and the others are
     listed under `possible_duplicates` of that result, so nothing is hidden (`collapse_duplicates=False` shows them all).
  5. `total_results` is the number of matching hospitals inside the radius; `hospitals` holds the nearest `limit` of them.

WHAT THIS DOES NOT DO. It does not know which hospital can treat what, which is open, has beds, doctors or an ambulance, or accepts a patient: nearby is not suitable. The data is unverified
(OpenStreetMap volunteers and survey lists), so every response says so, and a missing value stays "unknown"/null, never "no". It does not call anyone and does not dispatch an ambulance.
"""
from __future__ import annotations

import re

from . import navigation
from .distance_service import STRAIGHT_LINE_NOTE, bounding_box, direction_from, distance_or_none
from .hospital_store import EMERGENCY_VALUES, HospitalFilters, HospitalStore, get_store
from .location_service import Coordinates, HospitalRequestError, _is_number, normalize_pincode, validate_coordinates, within_dataset_coverage

SUGGESTED_RADII_KM = (5, 10, 25, 50)
DEFAULT_RADIUS_KM = 10
MAX_RADIUS_KM = 100
DEFAULT_LIMIT = 20
MAX_LIMIT = 100
HOSPITAL_TYPES = ("government", "private", "other", "unknown")
CATEGORIES = ("general", "specialty")
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,80}$")
_EMERGENCY_ALIASES = {"yes": "yes_per_source", "no": "no_per_source"}

EMERGENCY_NOTE = ("In an emergency call your local emergency number first (112 in India) and do not wait for this list. A hospital being near you does not mean it can treat your problem or has room: "
                  "no listed hospital has confirmed to this service that it has emergency capacity, beds, doctors or an ambulance, and no ambulance is called from here.")
DATA_NOTE = ("Hospital records come from OpenStreetMap and Kaggle facility lists collected in November 2026 and are UNVERIFIED: names, locations, phone numbers and services may be wrong or out of date. "
             "Phone numbers, specialties and emergency services are shown only where the source recorded them; 'unknown' or null means not recorded, not 'no'. Opening hours and whether a hospital "
             "is accepting patients are not verified.")


class SearchError(HospitalRequestError):
    pass


# ------------------------------------------------------------------ validation
def validate_radius(radius_km=DEFAULT_RADIUS_KM) -> float:
    if not _is_number(radius_km) or radius_km <= 0 or radius_km > MAX_RADIUS_KM:
        raise SearchError("invalid_radius", f"The search radius must be a number greater than 0 and at most {MAX_RADIUS_KM} km (suggested: {', '.join(map(str, SUGGESTED_RADII_KM))}).")
    return float(radius_km)


def validate_limit(limit=DEFAULT_LIMIT) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise SearchError("invalid_limit", f"The result limit must be a whole number from 1 to {MAX_LIMIT}.")
    return limit


def validate_offset(offset=0) -> int:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0 or offset > 1_000_000:
        raise SearchError("invalid_offset", "The offset must be a whole number of 0 or more.")
    return offset


def _opt_text(name: str, value, maximum: int = 100) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value.strip()) > maximum:
        raise SearchError(f"invalid_{name}", f"The {name.replace('_', ' ')} filter must be text of at most {maximum} characters.")
    return value.strip() or None


def parse_filters(hospital_type=None, category=None, emergency_services=None, specialty=None, verified_only=False, state=None, city=None, district=None, pincode=None, facility_level=None, q=None) -> HospitalFilters:
    htype = _opt_text("hospital_type", hospital_type, 20)
    if htype is not None and htype.lower() not in HOSPITAL_TYPES:
        raise SearchError("invalid_hospital_type", f"hospital_type must be one of: {', '.join(t.capitalize() for t in HOSPITAL_TYPES)}.")
    cat = _opt_text("category", category, 20)
    if cat is not None and cat.lower() not in CATEGORIES:
        raise SearchError("invalid_category", f"category must be one of: {', '.join(CATEGORIES)}.")
    em = _opt_text("emergency_services", emergency_services, 20)
    if em is not None:
        em = _EMERGENCY_ALIASES.get(em.lower(), em.lower())
        if em not in EMERGENCY_VALUES:
            raise SearchError("invalid_emergency_services", f"emergency_services must be one of: {', '.join(EMERGENCY_VALUES)} (what the source says; none of it is verified).")
    if verified_only not in (True, False) or not isinstance(verified_only, bool):
        raise SearchError("invalid_verified_only", "verified_only must be true or false.")
    pin = None if pincode is None else normalize_pincode(pincode)
    return HospitalFilters(hospital_type=htype.lower() if htype else None, category=cat.lower() if cat else None, emergency_services=em, specialty=_opt_text("specialty", specialty, 60),
                           verified_only=verified_only, state=_opt_text("state", state), city=_opt_text("city", city), district=_opt_text("district", district), pincode=pin,
                           facility_level=_opt_text("facility_level", facility_level), q=_opt_text("q", q, 100))


# ------------------------------------------------------------------ one hospital as the API shows it
def hospital_result(rec: dict, distance_km: float | None = None, direction: str | None = None, detail: bool = False) -> dict:
    lat, lon = rec.get("latitude"), rec.get("longitude")
    verified = rec.get("verification_status") == "verified"
    out = {
        "hospital_id": rec["hospital_id"], "name": rec["name"], "hospital_type": rec["hospital_type"], "address": rec.get("address"), "city": rec.get("city"), "state": rec.get("state"),
        "district": rec.get("district"), "pincode": rec.get("pincode"), "phone": rec.get("phone"), "call_url": navigation.call_url(rec.get("phone")),
        "specialties": rec.get("specialties") or [], "specialties_status": rec.get("specialties_status"), "emergency_services": rec["emergency_services"],
        "emergency_services_verified": bool(verified and rec["emergency_services"] != "unknown"), "verification_status": rec.get("verification_status"),
        "source": rec.get("source"), "source_url": rec.get("source_url"), "latitude": lat, "longitude": lon, "directions_url": navigation.directions_url(lat, lon),
        "quality_flags": rec.get("quality_flags") or [], "needs_manual_review": bool(rec.get("needs_manual_review")),
    }
    if distance_km is not None:
        out = {"hospital_id": out.pop("hospital_id"), "name": out.pop("name"), "distance_km": round(distance_km, 2), "distance_type": "straight_line", "direction": direction, **out}
    if detail:
        out.update(hospital_type_basis=rec.get("hospital_type_basis"), facility_class=rec.get("facility_class"), facility_level=rec.get("facility_level"), locality_type=rec.get("locality_type"),
                   phones_all=rec.get("phones_all") or [], website=navigation.website_url(rec.get("website")), opening_hours=rec.get("opening_hours"), map_url=navigation.map_url(lat, lon),
                   source_license=rec.get("source_license"), source_last_edit=rec.get("source_last_edit"), source_check_date=rec.get("source_check_date"), also_found_in=rec.get("also_found_in"),
                   possible_duplicate_group=rec.get("possible_duplicate_group"), location_status=rec.get("location_status"),
                   opening_hours_note="Opening hours are copied from the source record, are not verified and may be outdated." if rec.get("opening_hours") else None)
    return out


# ------------------------------------------------------------------ nearby search
def collect_nearby_hospitals(here: Coordinates, radius_km: float, *, filters: HospitalFilters | None = None, collapse_duplicates: bool = True,
                             store: HospitalStore | None = None) -> tuple[list[tuple[float, dict, list[dict]]], int]:
    """EVERY hospital within the radius (no limit), nearest first, as (distance_km, record, collapsed possible duplicates), and how many records were collapsed. This is the one place that turns the
    spatial index and the Haversine distance into a candidate list: find_nearby_hospitals cuts it to `limit`. `here` and `radius_km`
    must already be validated."""
    store = store or get_store()
    inside = []
    for rec in store.in_box(bounding_box(here.latitude, here.longitude, radius_km), filters):
        d = distance_or_none(here.latitude, here.longitude, rec["latitude"], rec["longitude"])
        if d is not None and d <= radius_km:                   # hospitals without usable coordinates are not in the index and so are never here
            inside.append((d, rec))
    inside.sort(key=lambda pair: (pair[0], pair[1]["hospital_id"]))

    kept: list[tuple[float, dict, list[dict]]] = []
    first_of_group: dict[str, int] = {}
    collapsed = 0
    for d, rec in inside:
        group = rec.get("possible_duplicate_group")
        if collapse_duplicates and group and group in first_of_group:
            kept[first_of_group[group]][2].append({"hospital_id": rec["hospital_id"], "name": rec["name"], "distance_km": round(d, 2), "source": rec.get("source")})
            collapsed += 1
            continue
        if group:
            first_of_group[group] = len(kept)
        kept.append((d, rec, []))
    return kept, collapsed


def find_nearby_hospitals(latitude, longitude, radius_km=DEFAULT_RADIUS_KM, limit=DEFAULT_LIMIT, *, filters: HospitalFilters | None = None, collapse_duplicates: bool = True,
                          store: HospitalStore | None = None, coordinates: Coordinates | None = None) -> dict:
    """Hospitals within `radius_km` of a position, nearest first. Raises HospitalRequestError (a ValueError) for an invalid position, radius or limit, and HospitalDataUnavailable if the database is missing.
    `coordinates` lets a caller pass a position it has already resolved (for example from a PIN code)."""
    here = coordinates or validate_coordinates(latitude, longitude)
    radius = validate_radius(radius_km)
    lim = validate_limit(limit)
    store = store or get_store()
    kept, collapsed = collect_nearby_hospitals(here, radius, filters=filters, collapse_duplicates=collapse_duplicates, store=store)

    results = []
    for d, rec, dups in kept[:lim]:
        item = hospital_result(rec, d, direction_from(here.latitude, here.longitude, rec["latitude"], rec["longitude"]))
        item["possible_duplicates"] = dups
        results.append(item)

    notes = [STRAIGHT_LINE_NOTE, EMERGENCY_NOTE, DATA_NOTE]
    if filters is not None and filters.applied():
        notes.append("Filters match only what the source recorded. A hospital whose source does not list a specialty or emergency service is not matched by that filter, which does not mean it lacks it.")
        if filters.verified_only:
            notes.append("No record in this data has been verified, so verified_only returns nothing.")
    if here.approximate:
        notes.append("The position was taken from the PIN code: it is the middle of the hospitals recorded with that PIN code, not your exact location.")
    if not within_dataset_coverage(here):
        notes.append("This position is outside the area the hospital data covers (India), so results are unlikely.")
    if collapsed:
        notes.append(f"{collapsed} record(s) the data cleaning flagged as possible duplicates of a nearer result are listed under that result's possible_duplicates instead of separately.")
    if not kept:
        wider = next((r for r in SUGGESTED_RADII_KM if r > radius), None)
        notes.append("No hospital in this data is within the search radius." + (f" Try a larger radius, for example {wider} km." if wider else " The data may simply not cover this area."))
    return {"success": True, "search_radius_km": radius if radius != int(radius) else int(radius), "total_results": len(kept), "returned": len(results), "limit": lim, "truncated": len(kept) > len(results),
            "location_source": here.source, "location_approximate": here.approximate, "filters_applied": filters.applied() if filters else {}, "distance_type": "straight_line",
            "hospitals": results, "notes": notes}


# ------------------------------------------------------------------ filtered search and details
def search_hospitals(filters: HospitalFilters, limit: int = DEFAULT_LIMIT, offset: int = 0, store: HospitalStore | None = None) -> dict:
    lim, off = validate_limit(limit), validate_offset(offset)
    rows, total = (store or get_store()).search(filters, lim, off)
    notes = [DATA_NOTE]
    if filters.city:
        notes.append("The city field is recorded for only a small share of records (most have a district, state and PIN code instead): a city filter matches only records whose source recorded that exact city name. Try district, state or pincode as well.")
    if filters.specialty or filters.category or filters.emergency_services:
        notes.append("Filters match only what the source recorded. A hospital whose source does not list a specialty or emergency service is not matched, which does not mean it lacks it.")
    if filters.verified_only:
        notes.append("No record in this data has been verified, so verified_only returns nothing.")
    return {"success": True, "total_results": total, "returned": len(rows), "limit": lim, "offset": off, "filters_applied": filters.applied(), "hospitals": [hospital_result(r) for r in rows], "notes": notes}


def get_hospital_details(hospital_id, store: HospitalStore | None = None) -> dict | None:
    """Everything the data records about one hospital (including its possible duplicates), or None when there is no such id."""
    if not isinstance(hospital_id, str) or not _ID.match(hospital_id):
        return None
    store = store or get_store()
    rec = store.get(hospital_id)
    if rec is None:
        return None
    out = hospital_result(rec, detail=True)
    group = rec.get("possible_duplicate_group")
    out["possible_duplicates"] = [{"hospital_id": s["hospital_id"], "name": s["name"], "source": s["source"]} for s in store.siblings(group, hospital_id)] if group else []
    out["notes"] = [DATA_NOTE, EMERGENCY_NOTE]
    return {"success": True, "hospital": out}
