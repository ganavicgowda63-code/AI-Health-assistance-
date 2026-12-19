"""Phase 11 endpoints: emergency assistance and ambulance information. INFORMATION ONLY.

    GET  /api/emergency/contacts              the verified emergency numbers from the Phase 3 configuration, with sources, caveats and tap-to-call links
    GET  /api/emergency/assistance-status     what this module can and cannot do (nothing optional is queried)
    POST /api/emergency/assistance            {"message": "..."}  the Phase 3 engine examines the ORIGINAL message first; the answer is instructions + contacts + options, instantly
    POST /api/emergency/nearby-hospitals      {"latitude", "longitude" | "pincode", "radius_km", "limit"}  nearest hospitals by straight line, contacts and instructions FIRST
    GET  /api/ambulance/status                the ambulance integration status (dispatch, booking and tracking are NOT connected) and the directory counts
    GET  /api/ambulance/providers             verified, current provider listings (the directory is empty)

THERE IS NO AMBULANCE DISPATCH, BOOKING OR TRACKING and nothing here pretends otherwise. No endpoint places a call, sends a request or confirms anything on a person's behalf.

PRIORITY. The contacts, status and ambulance endpoints use only local configuration: no database, search, model or network call, and they are never rate-limited. `/emergency/assistance` runs `detect_emergency`
first and answers from it alone: no hospital search, no ambulance directory, no NLP, no RAG, no LLM, no appointment. `/emergency/nearby-hospitals` builds the contacts and instructions before it touches the
hospital database, and EVERY answer it gives, errors and rate limits included, carries the contacts block, so a failed search never leaves a person without the numbers. If the emergency engine itself fails,
the answer is the Phase 3 fail-safe text with a 503 and the contacts, never an all-clear. This module does not modify the Phase 3 engine or its decisions.

PRIVACY. A position or PIN code is used for the request only: not stored, not logged, not echoed. The log line has counts and the radius. The message of `/emergency/assistance` is never logged. Errors never repeat
the values sent and never include a path.
"""
from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..emergency.emergency_detector import detect_emergency
from ..emergency_support.ambulance_service import get_ambulance_status, list_ambulance_providers
from ..emergency_support.ambulance_store import AmbulanceDataUnavailable
from ..emergency_support.assistance_service import (DEFAULT_RADIUS_KM, DEFAULT_RESULTS, assistance_status, build_assistance, contacts_first, nearby_emergency_hospitals)
from ..emergency_support.emergency_contacts_service import get_emergency_contacts
from ..hospitals.hospital_store import HospitalDataUnavailable
from ..hospitals.location_service import HospitalRequestError
from .emergency_routes import UNAVAILABLE_TEXT
from .typed_location import PlaceSearchUnavailable, resolve_typed_location

log = logging.getLogger("healthcare.api")
router = APIRouter(prefix="/api")


class AssistanceRequest(BaseModel):
    """`message` may be empty: the answer says so (422) and still carries the numbers. The size limit only protects the server."""
    model_config = ConfigDict(extra="forbid")
    message: str = Field(max_length=20_000)


class NearbyEmergencyRequest(BaseModel):
    """Values are checked by the hospital services so that every problem gets a specific code. No free text, symptom or patient information is accepted."""
    model_config = ConfigDict(extra="forbid")
    latitude: Any = Field(default=None, description="Degrees, -90 to 90, sent after the user allows location access.", examples=[12.9716])
    longitude: Any = Field(default=None, description="Degrees, -180 to 180.", examples=[77.5946])
    pincode: Any = Field(default=None, description="A 6-digit PIN code instead of a position (approximate).")
    location_text: Any = Field(default=None, description="A location typed by a person: an area, a city or a PIN code. Instead of a position or pincode.")
    radius_km: Any = Field(default=DEFAULT_RADIUS_KM, description="Above 0 and at most 100.")
    limit: Any = Field(default=DEFAULT_RESULTS, description="1 to 20.")


def _error(request: Request, status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    """Every error carries the contacts and instructions, so a person is never left without the numbers."""
    request.state.log_extra = f"error={code}"
    return JSONResponse(status_code=status, headers=headers, content={"success": False, "error": {"code": code, "message": message}, **contacts_first()})


@router.get("/emergency/contacts", summary="Verified emergency numbers (Phase 3 configuration), with sources and caveats")
def emergency_contacts(request: Request):
    contacts = get_emergency_contacts()                                  # a local file: never rate-limited, never waits for anything
    request.state.log_extra = f"contacts={len(contacts['contacts'])}"
    return {"success": True, **contacts}


@router.get("/emergency/assistance-status", summary="What the emergency assistance module can and cannot do")
def emergency_assistance_status(request: Request):
    request.state.log_extra = "kind=assistance_status"
    return assistance_status()


@router.post("/emergency/assistance", summary="Structured emergency assistance for a message (the Phase 3 engine examines it first)")
def emergency_assistance(body: AssistanceRequest, request: Request):
    emergency = detect_emergency(body.message)                          # FIRST, on the exact original text; nothing optional exists before this
    if emergency.get("engine_error"):
        request.state.log_extra = f"emergency_engine_error={emergency['engine_error']}"
        out = build_assistance(emergency)
        out.update(message=emergency.get("message") or UNAVAILABLE_TEXT, error={"code": "emergency_engine_unavailable", "message": UNAVAILABLE_TEXT})
        return JSONResponse(status_code=503, content=out)
    if emergency.get("action") == "no_message_to_check":
        return _error(request, 422, "empty_message", "Please describe what is happening. If this is an emergency, call now.")
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"emergency-assistance:{ip}", 1)
    detected = bool(emergency.get("emergency_detected")) or emergency.get("risk_level") == "emergency"
    if not ok and not detected:                                         # an emergency is never refused (shared addresses: someone else's flood must not block an alert)
        return _error(request, 429, "rate_limited", "Too many requests. Please wait a moment and try again. If this is an emergency, call now.", {"Retry-After": str(wait)})
    out = build_assistance(emergency)
    request.state.log_extra = f"status={out['status']}" + (" rate_limit_bypassed=emergency" if not ok else "")
    return out


@router.post("/emergency/nearby-hospitals", summary="Nearest hospitals by straight-line distance, after the emergency contacts")
def emergency_nearby_hospitals(body: NearbyEmergencyRequest, request: Request):
    ip = request.client.host if request.client else "unknown"
    ok, wait = request.app.state.limiter.check(f"emergency-nearby:{ip}", 1)
    if not ok:
        return _error(request, 429, "rate_limited", "Too many requests. Please wait a moment and try again. Call the emergency number now if you need help.", {"Retry-After": str(wait)})
    try:
        latitude, longitude, pincode, place_name = body.latitude, body.longitude, body.pincode, None
        if body.location_text is not None:
            if any(v is not None for v in (latitude, longitude, pincode)):
                raise HospitalRequestError("send_one_location", "Send one location: typed text, a position or a PIN code.")
            point, place_name = resolve_typed_location(request, body.location_text)
            latitude, longitude, pincode = point.get("latitude"), point.get("longitude"), point.get("pincode")
        result = nearby_emergency_hospitals(latitude, longitude, pincode=pincode, radius_km=body.radius_km, limit=body.limit)
        if place_name:
            result["location_name"] = place_name
    except HospitalRequestError as exc:
        return _error(request, 422, exc.code, exc.message)
    except PlaceSearchUnavailable:
        return _error(request, 503, "place_search_unavailable", "The place search could not be reached. Call the emergency number, then try again or type a 6-digit PIN code, which works without it.")
    except HospitalDataUnavailable as exc:
        log.error("hospital data unavailable: %s", exc)
        return _error(request, 503, "hospital_data_unavailable", "The hospital list is not available right now. Call the emergency number; you can also use a maps search for hospitals near you.")
    except Exception as exc:                                              # noqa: BLE001  never an internal error to a person who may be in danger
        log.error("emergency nearby failed type=%s", type(exc).__name__)
        return _error(request, 503, "hospital_data_unavailable", "The hospital list is not available right now. Call the emergency number; you can also use a maps search for hospitals near you.")
    request.state.log_extra = f"results={result['returned']} radius={result['search_radius_km']} source={result['location_source']}"
    return result


@router.get("/ambulance/status", summary="Ambulance integration status: dispatch, booking and tracking are NOT connected")
def ambulance_status(request: Request):
    contacts = get_emergency_contacts()
    request.state.log_extra = "kind=ambulance_status"
    return get_ambulance_status(contacts=contacts)


@router.get("/ambulance/providers", summary="Verified, current ambulance provider listings (the directory is empty)")
def ambulance_providers(request: Request, service_area: Annotated[str | None, Query(max_length=100)] = None, limit: Annotated[int, Query(ge=1, le=50)] = 20):
    try:
        out = list_ambulance_providers(service_area, limit)
    except AmbulanceDataUnavailable:
        return _error(request, 503, "ambulance_directory_unavailable", "The ambulance provider directory is not available right now. Call the emergency number.")
    request.state.log_extra = f"providers={out['total_results']}"
    return out
