"""Emergency assistance (Phase 11): the structured response, the capability status, and the optional nearby-hospital list. Educational prototype.

PRIORITY (the point of this module). The contact numbers and instructions are read from a local file and written into the response FIRST, before anything optional exists. `build_assistance` and
`assistance_status` use no database, no search, no model and no network. `nearby_emergency_hospitals` builds the contacts and instructions before it looks at a hospital, and every error it can raise is
answered by the route WITH the contacts block, so a failed search never leaves a person without the numbers. Nothing here is called by the Phase 3 engine or by the assistant, and nothing here changes a
Phase 3 decision: the route runs `detect_emergency` on the original message first and only describes what it found.

NO FALSE COMFORT. No answer says or implies that a person is safe, that an ambulance has been or will be sent, that a hospital is accepting emergency patients, has beds or ICU capacity, or is the safest or
most suitable. The nearest hospital is only the nearest record in an unverified directory. Hospital emergency information is labelled exactly as recorded and as unverified. No appointment is offered.
"""
from __future__ import annotations

from ..hospitals.distance_service import STRAIGHT_LINE_NOTE
from ..hospitals.hospital_search import find_nearby_hospitals, validate_limit, validate_radius, MAX_LIMIT
from ..hospitals.hospital_store import HospitalStore, get_store as get_hospital_store
from ..hospitals.location_service import HospitalRequestError, resolve_location, within_dataset_coverage
from .ambulance_service import LIVE_INTEGRATIONS, NOT_CONNECTED
from .emergency_contacts_service import call_line, get_emergency_contacts

EMERGENCY_FIRST = ("In an emergency call your local emergency number first (112 in India) and do not wait for this list. "
                   "Nothing here confirms that any hospital can accept an emergency patient, and no ambulance is called or promised from here.")
MAX_EMERGENCY_RESULTS = 20
DEFAULT_RESULTS = 5
DEFAULT_RADIUS_KM = 10
DISCLAIMER = ("HealthAssist AI is an educational prototype. It is not a medical device, cannot diagnose, can miss emergencies, and cannot call, send or track an ambulance. "
              "If anyone may be in danger, call the emergency number yourself.")
NOT_CONFIRMED = ["that any hospital is accepting emergency patients", "that any hospital has available beds", "ICU capacity", "ambulance availability", "opening hours or staffing"]
HOSPITAL_LIMITS = ("Hospitals are listed by straight-line distance from an unverified directory (OpenStreetMap volunteers and survey lists, collected in November 2026). The nearest hospital is not necessarily the safest or the "
                   "most suitable one. None of the listed hospitals has confirmed to this service that it can accept an emergency patient; emergency information shown is exactly as recorded and is unverified.")


def emergency_instructions(contacts: dict) -> list[str]:
    """Short, plain, non-medical steps. No diagnosis, no medicine, no first-aid procedure: the emergency operator gives those."""
    return [
        call_line(contacts) + " Do this first. Do not wait for this page, a hospital search or a reply.",
        "Tell the operator where you are, what has happened and how many people need help.",
        "If someone is with you, ask them to help you make the call and to stay with the person.",
        "Follow the operator's instructions. This website cannot give treatment instructions, diagnose, or call, send or track an ambulance.",
        "Looking for a hospital (below) is optional and comes after you have called.",
    ]


def ambulance_summary() -> dict:
    """Static and instant: no directory lookup, so it can sit in an emergency answer. Details: GET /api/ambulance/status."""
    return {"ambulance_dispatch_available": bool(LIVE_INTEGRATIONS), "live_integrations": list(LIVE_INTEGRATIONS), "booking_supported": False, "tracking_supported": False, "message": NOT_CONNECTED, "details": "/api/ambulance/status"}


def contacts_first(contacts: dict | None = None) -> dict:
    """What every Phase 11 answer starts with, errors included."""
    contacts = contacts or get_emergency_contacts()
    return {"emergency_contacts": contacts, "instructions": emergency_instructions(contacts)}


# ------------------------------------------------------------------ the structured response to a message the emergency engine has already examined
def build_assistance(emergency: dict, contacts: dict | None = None) -> dict:
    """`emergency` is the Phase 3 engine's result for the ORIGINAL message (detect_emergency). This only DESCRIBES it: it never changes the decision, never downgrades it and never claims the person is safe."""
    first = contacts_first(contacts)
    risk = emergency.get("risk_level")
    if emergency.get("engine_error"):
        status, detected = "emergency_check_unavailable", False
    elif emergency.get("emergency_detected") or risk == "emergency":
        status, detected = "emergency", True
    elif risk == "needs_clarification":
        status, detected = "clarification_needed", False
    else:
        status, detected = "no_warning_phrase_found", False
    return {
        "success": status != "emergency_check_unavailable", "status": status, "emergency_detected": detected, "risk_level": "unchecked" if status == "emergency_check_unavailable" else risk,
        "requires_urgent_attention": bool(detected), "priority": "emergency_contacts_first", "message": emergency.get("message"), "clarification_question": emergency.get("clarification_question"),
        **first,
        "nearby_hospitals": {"optional": True, "after_calling": True, "endpoint": "/api/emergency/nearby-hospitals", "method": "POST", "needs": "your location (only with your permission) or a PIN code",
                             "note": "Not searched now: nothing here waits for it."},
        "directions": {"provided_with_each_hospital": True, "kind": "a link to your maps app (destination only; your position is not put in the link)"},
        "ambulance": ambulance_summary(), "appointment_booking_offered": False,
        "emergency_check": {"performed_by": "phase3_rule_engine", "applied_to": "original_message", "matched_rule_ids": emergency.get("matched_rule_ids", []), "verification_status": emergency.get("verification_status"),
                            "prototype_notice": emergency.get("prototype_notice")},
        "notes": ["No warning phrase found is NOT proof that no emergency exists: the emergency check looks for a small list of phrases only and can miss emergencies. If you or someone near you seems seriously unwell, call now."
                  if status == "no_warning_phrase_found" else "If this is an emergency, call now."],
        "disclaimer": DISCLAIMER,
    }


# ------------------------------------------------------------------ what this module can and cannot do
def assistance_status(hospitals: HospitalStore | None = None, contacts: dict | None = None) -> dict:
    contacts = contacts or get_emergency_contacts()
    try:
        hospital_data = (hospitals or get_hospital_store()).available()
    except Exception:                                                        # noqa: BLE001  a status question never fails
        hospital_data = False
    return {"success": True, "emergency_contacts": {"verified_and_shown": len(contacts["contacts"]), "not_displayed": contacts["not_displayed_count"], "has_verified_contact": contacts["has_verified_contact"],
                                                    "warnings": contacts["warnings"], "endpoint": "/api/emergency/contacts"},
            "emergency_detection": {"available": True, "engine": "Phase 3 rule engine (prototype; can miss emergencies)", "endpoint": "/api/emergency/detect", "assistance_endpoint": "/api/emergency/assistance"},
            "nearby_hospitals": {"available": hospital_data, "endpoint": "/api/emergency/nearby-hospitals", "source": "OpenStreetMap and Kaggle facility lists (unverified)", "ordering": "straight-line distance only",
                                 "emergency_information_verified": False, "needs_location_permission": True, "manual_location": "6-digit PIN code"},
            "directions_links": True, "ambulance": ambulance_summary(), "appointment_booking": False, "real_time_availability": False,
            "not_provided": ["ambulance dispatch", "ambulance booking", "ambulance tracking", "calling on the user's behalf", "confirmation that a hospital is accepting patients", "bed or ICU availability", "appointments"],
            "message": "Emergency numbers, an instruction list and a nearby-hospital list (optional, by distance) are provided. Ambulance dispatch is not connected.", "disclaimer": DISCLAIMER}


# ------------------------------------------------------------------ the optional nearby-hospital list
EMERGENCY_EXTRA_KM = 5.0          # a record that lists an emergency service moves up only if it is at most this much farther than the nearest hospital
EMERGENCY_FIRST_NOTE = (f"Hospitals whose record lists an emergency service are shown first when they are at most {EMERGENCY_EXTRA_KM:.0f} km farther than the nearest hospital. That information comes from "
                        "the source record and is not verified, and a hospital without it may still have an emergency department.")


def _emergency_listed_first(hospitals: list[dict]) -> tuple[list[dict], int]:
    """(the list with nearby emergency-listed records first, how many moved up). Order within each group stays nearest first."""
    if not hospitals:
        return [], 0
    reach = hospitals[0]["distance_km"] + EMERGENCY_EXTRA_KM
    first = [h for h in hospitals if h["emergency_services"] == "yes_per_source" and h["distance_km"] <= reach]
    ids = {h["hospital_id"] for h in first}
    ordered = first + [h for h in hospitals if h["hospital_id"] not in ids]
    return ordered, len(first) if ordered != hospitals else 0          # 0 when the order is the same as by distance alone


def _hospital_item(h: dict) -> dict:
    per_source = h["emergency_services"]
    label = {"unknown": "Emergency service: not recorded (unknown).", "yes_per_source": "Emergency service: the directory says one is listed (unverified; not a confirmation that it can accept a patient).",
             "no_per_source": "Emergency service: the directory says none is listed (unverified)."}[per_source]
    return {"hospital_id": h["hospital_id"], "name": h["name"], "distance_km": h["distance_km"], "distance_type": "straight_line", "direction": h["direction"], "hospital_type": h["hospital_type"],
            "address": h["address"], "city": h["city"], "district": h["district"], "state": h["state"], "pincode": h["pincode"], "phone": h["phone"], "call_url": h["call_url"], "directions_url": h["directions_url"],
            "latitude": h["latitude"], "longitude": h["longitude"],
            "emergency_services": {"per_source": per_source, "label": label, "verification_status": "unverified", "accepting_emergency_patients_confirmed": False},
            "verification_status": h["verification_status"], "source": h["source"], "source_url": h["source_url"], "quality_flags": h["quality_flags"], "possible_duplicates": h["possible_duplicates"]}


def nearby_emergency_hospitals(latitude=None, longitude=None, *, pincode=None, radius_km=DEFAULT_RADIUS_KM, limit=DEFAULT_RESULTS, hospital_store: HospitalStore | None = None,
                               contacts: dict | None = None) -> dict:
    """Nearest hospitals by straight-line distance (Phase 8), each with its recorded phone number, address, directions link and emergency information labelled as unverified. The contacts and instructions
    are built first. Raises HospitalRequestError for bad input and HospitalDataUnavailable if the hospital database cannot be read; the route answers both WITH the contacts block."""
    first = contacts_first(contacts)
    hospital_store = hospital_store or get_hospital_store()
    here = resolve_location(latitude, longitude, pincode, hospital_store)
    radius = validate_radius(radius_km)
    lim = validate_limit(limit)
    if lim > MAX_EMERGENCY_RESULTS:
        raise HospitalRequestError("invalid_limit", f"The result limit must be a whole number from 1 to {MAX_EMERGENCY_RESULTS} for emergency searches.")
    found = find_nearby_hospitals(None, None, radius, MAX_LIMIT, store=hospital_store, coordinates=here)
    ordered, listed_first = _emergency_listed_first(found["hospitals"])
    items = [_hospital_item(h) for h in ordered[:lim]]
    listed_first = min(listed_first, len(items))
    notes = [EMERGENCY_FIRST, STRAIGHT_LINE_NOTE, HOSPITAL_LIMITS]
    if listed_first:
        notes.append(EMERGENCY_FIRST_NOTE)
    if here.approximate:
        notes.append("The position was taken from the PIN code: it is the middle of the hospitals recorded with that PIN code, not your exact location.")
    if not within_dataset_coverage(here):
        notes.append("This position is outside the area the hospital data covers (India), so results are unlikely.")
    if not items:
        notes.append("No hospital in this data is within the search radius. Call the emergency number; do not rely on this list.")
    return {"success": True, "priority": "emergency_contacts_first", **first, "hospitals": items, "total_results": found["total_results"], "returned": len(items), "search_radius_km": found["search_radius_km"],
            "location_source": found["location_source"], "location_approximate": found["location_approximate"], "ordering": ("records that list an emergency service first when not much farther, then straight-line distance" if listed_first else "straight-line distance only") + "; not a ranking of medical suitability or safety",
            "emergency_listed_first": listed_first,
            "not_confirmed": NOT_CONFIRMED, "ambulance": ambulance_summary(), "appointment_booking_offered": False, "notes": notes, "disclaimer": DISCLAIMER}
