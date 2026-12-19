"""Phase 8 endpoints: hospital discovery from the cleaned hospital dataset.

    POST /api/hospitals/nearby     {"latitude": 12.9716, "longitude": 77.5946, "radius_km": 10, "limit": 20}   (or "pincode": "560001" instead of the position)
    GET  /api/hospitals/search     ?city=&district=&state=&hospital_type=&category=&emergency_services=&specialty=&verified_only=&pincode=&q=&limit=&offset=
    GET  /api/hospitals/{hospital_id}

ONE URL, TWO REQUEST SHAPES. `POST /api/hospitals/nearby` already existed before this phase: the web page calls it with {"location": {"lat", "lon"}} or {"place": "..."} and gets live map-service results
(OpenStreetMap / Google): when the body has `location` or `place` the request goes to `places_nearby` below. A body with `latitude`/`longitude`
(or `pincode`) is the Phase 8 request and is answered from the hospital database. The two shapes cannot overlap (both refuse unknown fields).

SEPARATE FROM EMERGENCY DETECTION. This module imports nothing from the emergency, NLP, ML, RAG or assistant packages and none of them imports it: finding hospitals can neither delay nor change an
emergency decision. A client that has just shown an emergency alert may OFFER this search as a separate action (the assistant's `next_step`); it never waits for it.

PRIVACY. The position in a request is used for that request only: it is not stored, not logged and not echoed back (only counts and the radius reach the log line). Put positions in POST bodies, never in
URLs. The database file path and error details are never returned.
"""
from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..hospitals.hospital_search import (DEFAULT_LIMIT, DEFAULT_RADIUS_KM, HOSPITAL_TYPES, SUGGESTED_RADII_KM, find_nearby_hospitals, get_hospital_details, parse_filters, search_hospitals)
from ..hospitals.hospital_store import HospitalDataUnavailable, get_store
from ..hospitals.location_service import HospitalRequestError, resolve_location
from ..places.factory import get_locator
from .typed_location import PlaceSearchUnavailable, resolve_typed_location
from .schemas import NearbyRequest

log = logging.getLogger("healthcare.api")
router = APIRouter(prefix="/api")

PLACE_SEARCH_UNAVAILABLE = "The place search could not be reached. Try again, or type a 6-digit PIN code, which works without it."
DATA_UNAVAILABLE = "The hospital data is not available right now. Please try again later, or use a maps search for hospitals near you. In an emergency call your local emergency number (112 in India)."


class HospitalNearbyRequest(BaseModel):
    """Phase 8 request. Values are checked by the hospital service (not by the schema) so that every problem gets a specific, readable error code."""
    model_config = ConfigDict(extra="forbid")
    latitude: Any = Field(default=None, description="Degrees, -90 to 90, a number. Sent by the browser after the user allows location access.", examples=[12.9716])
    longitude: Any = Field(default=None, description="Degrees, -180 to 180, a number.", examples=[77.5946])
    pincode: Any = Field(default=None, description="A 6-digit PIN code, instead of latitude and longitude (resolved offline from the hospital data; approximate).", examples=["560001"])
    location_text: Any = Field(default=None, description="A location typed by a person: an area, a city or a PIN code. Instead of latitude, longitude or pincode.", examples=["Koramangala, Bengaluru"])
    radius_km: Any = Field(default=DEFAULT_RADIUS_KM, description=f"Search radius in km, above 0 and at most 100 (suggested {list(SUGGESTED_RADII_KM)}).")
    limit: Any = Field(default=DEFAULT_LIMIT, description="Most results to return, 1 to 100.")
    hospital_type: Any = Field(default=None, description="Government | Private | Other | Unknown (only where the source states an operator)")
    category: Any = Field(default=None, description="general | specialty (from the specialty list the source gives)")
    emergency_services: Any = Field(default=None, description="unknown | yes_per_source | no_per_source (what the source says; none of it is verified)")
    specialty: Any = Field(default=None, description="A specialty exactly as the source lists it, e.g. cardiology")
    verified_only: Any = Field(default=False, description="Only records whose verification_status is 'verified' (none are, in this data)")
    state: Any = None
    district: Any = None
    collapse_duplicates: Any = Field(default=True, description="Show possible duplicates under the nearest result instead of separately")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"success": False, "error": {"code": code, "message": message}})


def _locator(request: Request):
    """The one shared map search, created on first use (tests put their own in app.state.locator)."""
    state = request.app.state
    with state.lock:
        if state.locator is None:
            state.locator = get_locator(state.settings)
    return state.locator


def places_nearby(body: NearbyRequest, request: Request) -> dict:
    """Facilities near a position or a typed place, from live map services."""
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"hospitals:{ip}", 1)
    if not ok:
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(wait)})
    locator = _locator(request)
    budget = 12.0 if body.emergency else 20.0
    if body.location is not None:
        res = locator.nearby(body.location.lat, body.location.lon, body.kind, body.limit, body.emergency, budget)
    else:
        res = locator.near_place(body.place, body.kind, body.region, body.limit, body.emergency, budget + 5)
    out = res.to_dict()
    out.pop("notes", None)                                            # which provider failed and why is for the developer, not the public
    # `error` is a code, never provider text: a successful search can still carry the note of a failed wider-radius pass
    out["error"] = "" if res.ok else ("place_not_found" if "could not find the place" in res.error else "lookup_failed")
    request.state.log_extra = f"kind={body.kind} ok={res.ok} provider={res.provider or '-'} n={len(res.facilities)}"
    return out


@router.post("/hospitals/nearby", summary="Hospitals near a position (directory request) or live map results (map request)")
def hospitals_nearby(body: HospitalNearbyRequest | NearbyRequest, request: Request):
    if isinstance(body, NearbyRequest):                                   # the page's existing request: same code, same contract
        return places_nearby(body, request)
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"hospital-db:{ip}", 1)
    if not ok:
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(wait)})
    try:
        store = get_store()
        latitude, longitude, pincode, place_name = body.latitude, body.longitude, body.pincode, None
        if body.location_text is not None:
            if any(v is not None for v in (latitude, longitude, pincode)):
                raise HospitalRequestError("send_one_location", "Send one location: typed text, a position or a PIN code.")
            point, place_name = resolve_typed_location(request, body.location_text)
            latitude, longitude, pincode = point.get("latitude"), point.get("longitude"), point.get("pincode")
        here = resolve_location(latitude, longitude, pincode, store)
        filters = parse_filters(hospital_type=body.hospital_type, category=body.category, emergency_services=body.emergency_services, specialty=body.specialty,
                                verified_only=body.verified_only, state=body.state, district=body.district)
        if not isinstance(body.collapse_duplicates, bool):
            return _error(422, "invalid_collapse_duplicates", "collapse_duplicates must be true or false.")
        result = find_nearby_hospitals(None, None, body.radius_km, body.limit, filters=filters, collapse_duplicates=body.collapse_duplicates, store=store, coordinates=here)
    except HospitalRequestError as exc:
        request.state.log_extra = f"error={exc.code}"
        return _error(422, exc.code, exc.message)
    except PlaceSearchUnavailable:
        request.state.log_extra = "error=place_search_unavailable"
        return _error(503, "place_search_unavailable", PLACE_SEARCH_UNAVAILABLE)
    except HospitalDataUnavailable as exc:
        log.error("hospital data unavailable: %s", exc)
        request.state.log_extra = "error=hospital_data_unavailable"
        return _error(503, "hospital_data_unavailable", DATA_UNAVAILABLE)
    if place_name:
        result["location_name"] = place_name
    request.state.log_extra = f"results={result['total_results']} radius={result['search_radius_km']} source={result['location_source']}"
    return result


@router.get("/hospitals/search", summary="Search hospitals by city, district, state, type and the capabilities their source records")
def hospitals_search(request: Request, city: str | None = None, district: str | None = None, state: str | None = None, hospital_type: str | None = None, category: str | None = None,
                     emergency_services: str | None = None, specialty: str | None = None, verified_only: bool = False, pincode: str | None = None, facility_level: str | None = None,
                     q: Annotated[str | None, Query(max_length=100)] = None, limit: int = DEFAULT_LIMIT, offset: int = 0):
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"hospital-db:{ip}", 1)
    if not ok:
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.", headers={"Retry-After": str(wait)})
    try:
        filters = parse_filters(hospital_type=hospital_type, category=category, emergency_services=emergency_services, specialty=specialty, verified_only=verified_only, state=state, city=city,
                                district=district, pincode=pincode, facility_level=facility_level, q=q)
        result = search_hospitals(filters, limit, offset, store=get_store())
    except HospitalRequestError as exc:
        request.state.log_extra = f"error={exc.code}"
        return _error(422, exc.code, exc.message)
    except HospitalDataUnavailable as exc:
        log.error("hospital data unavailable: %s", exc)
        request.state.log_extra = "error=hospital_data_unavailable"
        return _error(503, "hospital_data_unavailable", DATA_UNAVAILABLE)
    request.state.log_extra = f"results={result['total_results']}"
    return result


@router.get("/hospitals/nearby", include_in_schema=False)
def hospitals_nearby_needs_post():
    """Without this, 'nearby' would be read as a hospital id. A position must never travel in a URL (URLs end up in logs and browser history)."""
    raise HTTPException(405, "Use POST with a JSON body: a position is never sent in a URL.", headers={"Allow": "POST"})


@router.get("/hospitals/{hospital_id}", summary="Everything the data records about one hospital")
def hospital_detail(hospital_id: str, request: Request):
    try:
        found = get_hospital_details(hospital_id, store=get_store())
    except HospitalDataUnavailable as exc:
        log.error("hospital data unavailable: %s", exc)
        return _error(503, "hospital_data_unavailable", DATA_UNAVAILABLE)
    if found is None:
        raise HTTPException(404, "No hospital with this id.")
    return found
