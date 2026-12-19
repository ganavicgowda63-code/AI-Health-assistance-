"""Ambulance information and integration status (Phase 11). Educational prototype.

THERE IS NO AMBULANCE DISPATCH, BOOKING OR TRACKING in this project, and none is simulated. `LIVE_INTEGRATIONS` is empty, so `ambulance_dispatch_available`, `booking_supported` and `tracking_supported` are
false, and the status says so in words. Nothing here can place a call, send a request, reserve a vehicle or show a vehicle's position.

What it CAN show is a directory of providers that an entitled source supplied (the directory is empty today). The same rules as Phase 9 decide what a record may be called (availability_verification.assess):
  * the listing (provider name, number, service area) is shown only if it is VERIFIED by a registered source with a valid, non-future verification time and is still current (365 days at most, or the source's
    own earlier expiry); an unverified or expired listing is counted and never shown, so a stale or unconfirmed number is never offered as an ambulance number;
  * `availability_status` is a fact only if the record is verified AND was verified within the last 24 hours (the 'service' ceiling); otherwise it is `unknown` and says why. Unknown is never turned into unavailable;
  * availability is never inferred from a hospital, a hospital's emergency tag, or the existence of a number.
The national ambulance number comes from the Phase 3 contact configuration (verified there with its caveat that 108 does not run in every state), not from this directory.
"""
from __future__ import annotations

import re
from datetime import datetime

from .verification import assess, provenance, shown_status, utcnow
from .ambulance_store import AmbulanceDataUnavailable, AmbulanceStore, get_store
from .emergency_contacts_service import get_emergency_contacts

LIVE_INTEGRATIONS: list[str] = []          # names of working, tested ambulance dispatch integrations. Empty: none exists. A test fails if this is changed without the UI wording being reviewed.
NOT_CONNECTED = "Live ambulance dispatch is not connected."
LIMITS = ("This service cannot call, send, book or track an ambulance, and it does not know whether any ambulance is available. Call the emergency number yourself. "
          "A hospital's emergency tag, its existence or its type says nothing about ambulance availability.")

INVESTIGATED = [
    {"name": "112 India / ERSS (Emergency Response Support System, Ministry of Home Affairs; developed by C-DAC)", "provides": "the national single emergency number and an official SOS app that sends a location with a call to 112",
     "access": "an official app for users; for other systems the MHA's ERSS 2.0 guidelines describe standard secure APIs and a push model for data exchange between systems, through the state and central authorities",
     "finding": "No public developer programme, terms or credentials for third-party ambulance dispatch were found. Access would need an arrangement with the state authority or the ERSS operator.", "implemented": False, "tested": False},
    {"name": "State ambulance services (108 / 102 operators, which differ by state)", "provides": "ambulance dispatch in the states where they run", "access": "state governments and their operators",
     "finding": "108 does not run in every state (the Phase 3 contact file records this with its official source). Integration of state ambulance centres with 112 is described as phased and uneven. No open API was found.", "implemented": False, "tested": False},
    {"name": "Private ambulance providers and booking platforms", "provides": "booking of private ambulances", "access": "a commercial agreement and credentials from each provider",
     "finding": "No agreement exists. Any such provider would be listed only after its own verified supply of its details.", "implemented": False, "tested": False},
    {"name": "Hospital ambulance services", "provides": "a hospital's own ambulance", "access": "the hospital, by agreement", "finding": "Not available. Hospital emergency or ambulance tags in the directory are unverified and are never used to infer an ambulance.", "implemented": False, "tested": False},
    {"name": "Authorised manual directory import", "provides": "a verified provider listing from an entitled source", "access": "the supplier registers as a data source and brings a curated file",
     "finding": "Built and tested with temporary fictional records; the shipped directory is empty.", "implemented": True, "tested": True},
]


def _ambulance_numbers(contacts: dict) -> list[dict]:
    """The shown contacts whose own label says ambulance (108 in the configuration): derived from the file's wording, not hardcoded."""
    return [{"number": c["number"], "tel_url": c["tel_url"], "label": c["label"], "scope": c["scope"], "caveat": c["caveat"], "verified_on": c["verified_on"], "official_sources": c["official_sources"]}
            for c in contacts["contacts"] if re.search(r"ambulance", f"{c['label']} {c['short_label']}", re.I)]


def _tel(number: str) -> str | None:
    """A tel: link for a recorded provider number (digits and a leading +), or None if it has fewer than 3 digits. It only opens the dialler."""
    cleaned = ("+" if number.strip().startswith("+") else "") + re.sub(r"\D", "", number)
    return f"tel:{cleaned}" if len(re.sub(r"\D", "", cleaned)) >= 3 else None


def _present_provider(row: dict, now: datetime) -> dict | None:
    listing = assess(row, "doctor_profile", now)
    if not listing.confirmed:
        return None
    avail = assess(row, "service", now)
    return {"provider_id": row["provider_id"], "provider_name": row["provider_name"], "contact_number": row["contact_number"], "tel_url": _tel(row["contact_number"]),
            "service_area": row["service_area"], "listing": provenance(row, listing), "availability_status": shown_status(row["availability_status"], avail),
            "availability": {"confirmed": avail.confirmed, "freshness": avail.freshness, "last_verified_at": avail.last_verified_at, "valid_until": avail.expires_at,
                             "message": avail.message if not avail.confirmed else "Verified within the last 24 hours; a snapshot, not a live feed.",
                             "last_known_status": row["availability_status"] if avail.freshness == "expired" else None},
            "dispatch_supported": False, "booking_supported": False, "tracking_supported": False}


def get_ambulance_status(store: AmbulanceStore | None = None, contacts: dict | None = None, now: datetime | None = None) -> dict:
    """The integration status plus what the directory holds. Raises AmbulanceDataUnavailable only if the directory file exists but cannot be read."""
    store = store or get_store()
    now = now or utcnow()
    contacts = contacts or get_emergency_contacts()
    readable = True
    try:
        rows = store.providers()
    except AmbulanceDataUnavailable:                                          # the integration status is still true and still shown; only the directory counts are unknown
        rows, readable = [], False
    states = [assess(r, "doctor_profile", now) for r in rows]
    return {"success": True, "ambulance_dispatch_available": bool(LIVE_INTEGRATIONS), "live_integrations": list(LIVE_INTEGRATIONS), "booking_supported": False, "tracking_supported": False,
            "message": NOT_CONNECTED, "limits": LIMITS,
            "ambulance_numbers": _ambulance_numbers(contacts),
            "ambulance_number_note": ("Taken from the verified emergency contact configuration. It is a number to call yourself, not a connected service, and it does not run in every state." if _ambulance_numbers(contacts)
                                      else "No verified ambulance number is configured. Call your local emergency number."),
            "provider_directory": {"present": store.exists(), "readable": readable, "providers_total": len(rows) if readable else None, "verified_and_current": sum(s.confirmed for s in states), "unverified": sum(s.freshness == "not_verified" for s in states),
                                   "expired": sum(s.freshness == "expired" for s in states), "message": ("The provider directory could not be read, so provider information is unknown." if not readable else
                                                   "The provider directory is empty: no ambulance provider has been supplied by an entitled source." if not rows else None)},
            "investigated_sources": INVESTIGATED, "checked_on": "2026-11-20"}


def list_ambulance_providers(service_area: str | None = None, limit: int = 20, store: AmbulanceStore | None = None, now: datetime | None = None) -> dict:
    """Providers whose listing is verified and current. Nothing else is shown (unverified and expired listings are counted). Empty today."""
    store = store or get_store()
    now = now or utcnow()
    wanted = (service_area or "").strip().lower() or None
    shown, unverified, expired = [], 0, 0
    for row in store.providers():
        item = _present_provider(row, now)
        if item is None:
            a = assess(row, "doctor_profile", now)
            unverified += a.freshness == "not_verified"
            expired += a.freshness == "expired"
        elif wanted is None or wanted in item["service_area"].lower():
            shown.append(item)
    return {"success": True, "providers": shown[:limit], "total_results": len(shown), "withheld": {"unverified_listings": unverified, "expired_listings": expired}, "ambulance_dispatch_available": bool(LIVE_INTEGRATIONS),
            "message": None if shown else "No verified ambulance provider information is held. " + NOT_CONNECTED, "limits": LIMITS}
