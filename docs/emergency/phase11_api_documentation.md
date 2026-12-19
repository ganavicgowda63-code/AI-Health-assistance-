# Phase 11 API: emergency assistance and ambulance information

Educational prototype. **Information only: no ambulance is dispatched, booked or tracked, no call is placed for anyone, and no answer confirms anything of the kind.** Design: [phase11_emergency_assistance.md](phase11_emergency_assistance.md). Ambulance sources and the integration requirements: [phase11_ambulance_integration_report.md](phase11_ambulance_integration_report.md). Code: `backend/app/api/emergency_support_routes.py`.

Start: `.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log`. The nearby-hospital search needs the Phase 8 hospital database (`python -m backend.app.hospitals.build_hospital_db`); everything else needs no database. The (empty) ambulance directory is created with `python -m backend.app.emergency_support.ambulance_import init`; without it the answers are the same.

## Rules that hold for every endpoint

- **Contacts first.** Every answer of the emergency endpoints, **including every error and rate limit**, carries `emergency_contacts` and `instructions`, so a failed call never leaves a person without the numbers.
- The numbers are those of the Phase 3 configuration, verified as of its `last_checked`; they are never invented or edited here. A number may not work everywhere.
- Nothing optional is waited for: the contacts, status, ambulance and assistance endpoints use local configuration only and are never rate-limited for an emergency.
- No location, PIN code or message is stored, logged or echoed. All endpoints send `Cache-Control: no-store`.
- No endpoint writes anything. `POST`, `PUT`, `PATCH`, `DELETE` on the `GET` endpoints are refused (404 or 405). There is no booking, dispatch, tracking or call endpoint.

## `GET /api/emergency/contacts`

The verified contacts with their sources.

```json
{"success": true, "region": "India", "last_checked": "2026-11-19", "has_verified_contact": true, "not_displayed_count": 0, "warnings": [], "numbers_work_everywhere": false,
 "fallback_text": "Call your local emergency number now.",
 "contacts": [
  {"number": "112", "label": "National emergency number (police, fire, health and other helplines)", "short_label": "national emergency number", "scope": "national", "tel_url": "tel:112",
   "verification_status": "verified_official_source", "verified_on": "2026-11-19",
   "official_sources": [{"organisation": "Press Information Bureau, Ministry of Home Affairs, Government of India", "title": "Pan-India Emergency Number '112' launched (19 Feb 2019)", "url": "https://www.pib.gov.in/..."}],
   "caveat": "Coverage and the exact services behind 112 differ by state ..."},
  {"number": "108", "short_label": "ambulance, where the service runs in your state", "scope": "state_dependent", "tel_url": "tel:108", "caveat": "108 is an ambulance number that exists in many states but not all ...", "...": "..."}],
 "notes": ["A number may not work in every location or from every phone ...", "Tapping a number only opens your phone's dialler. No call is placed until you press call yourself."]}
```

`scope` is derived from the file's own wording (`national`, `state_dependent` or `unspecified`). `not_displayed_count` counts configured contacts that are unverified, switched off or without an https official source: they are never shown, and `warnings` says so. With **no verified contact**: `contacts: []`, `has_verified_contact: false`, a warning "No verified emergency number is configured, so none is shown. Call your local emergency number now.", and no number anywhere (the instructions then start with `fallback_text`). `tel_url` is a link; opening it only opens the dialler.

## `GET /api/emergency/assistance-status`

What the module can and cannot do: `emergency_contacts` (`verified_and_shown`, `not_displayed`, `has_verified_contact`, `warnings`), `emergency_detection` (the Phase 3 engine, a prototype that can miss emergencies, and its endpoints), `nearby_hospitals` (`available` is whether the hospital database can be read; source and `emergency_information_verified: false`; needs location permission; PIN code accepted), `directions_links`, `ambulance` (below), `appointment_booking: false`, `real_time_availability: false`, and `not_provided`: ambulance dispatch, booking and tracking, calling on the user's behalf, confirmation that a hospital is accepting patients, bed or ICU availability, appointments.

## `POST /api/emergency/assistance`

`{"message": "I have severe chest pain"}` (up to 20,000 characters). The Phase 3 engine examines the original message first and the answer is built from its result alone: no database, search, NLP, ML, RAG or LLM, no appointment. Real output (contacts abbreviated):

```json
{"success": true, "status": "emergency", "emergency_detected": true, "risk_level": "emergency", "requires_urgent_attention": true, "priority": "emergency_contacts_first",
 "message": "This may be a medical emergency. ... Get emergency help now. Call 112 (national emergency number) or 108 (ambulance, where the service runs in your state). ...",
 "clarification_question": null,
 "emergency_contacts": {"has_verified_contact": true, "contacts": [{"number": "112", "scope": "national", "tel_url": "tel:112", "...": "..."}, {"number": "108", "...": "..."}], "...": "..."},
 "instructions": ["Call 112 (national emergency number) or 108 (ambulance, where the service runs in your state). Do this first. Do not wait for this page, a hospital search or a reply.",
                  "Tell the operator where you are, what has happened and how many people need help.", "If someone is with you, ask them to help you make the call and to stay with the person.",
                  "Follow the operator's instructions. This website cannot give treatment instructions, diagnose, or call, send or track an ambulance.", "Looking for a hospital (below) is optional and comes after you have called."],
 "nearby_hospitals": {"optional": true, "after_calling": true, "endpoint": "/api/emergency/nearby-hospitals", "method": "POST", "needs": "your location (only with your permission) or a PIN code", "note": "Not searched now: nothing here waits for it."},
 "directions": {"provided_with_each_hospital": true, "kind": "a link to your maps app (destination only; your position is not put in the link)"},
 "ambulance": {"ambulance_dispatch_available": false, "live_integrations": [], "booking_supported": false, "tracking_supported": false, "message": "Live ambulance dispatch is not connected.", "details": "/api/ambulance/status"},
 "appointment_booking_offered": false, "emergency_check": {"performed_by": "phase3_rule_engine", "applied_to": "original_message", "matched_rule_ids": ["EMG002"], "verification_status": "prototype_rule", "prototype_notice": "..."},
 "notes": ["If this is an emergency, call now."], "disclaimer": "HealthAssist AI is an educational prototype. ... cannot call, send or track an ambulance. If anyone may be in danger, call the emergency number yourself."}
```

| `status` | When |
|---|---|
| `emergency` | the engine reported an emergency (HTTP 200) |
| `clarification_needed` | the engine asks a question (for example "mild chest pain"): its question and safety line are returned |
| `no_warning_phrase_found` | nothing matched. The answer says this is **not proof that no emergency exists** and still carries the numbers; it never says the person is safe |
| `emergency_check_unavailable` | the engine itself failed: HTTP **503**, `success: false`, `risk_level: "unchecked"`, the Phase 3 fail-safe text ("your message was NOT checked ..."), the contacts. Never an all-clear |

Errors: 422 `empty_message` (with contacts), 422 for unknown fields or over-length, 429 `rate_limited` with `Retry-After` and contacts (an **emergency is never rate-limited**).

## `POST /api/emergency/nearby-hospitals`

```json
{"latitude": 12.9716, "longitude": 77.5946, "radius_km": 10, "limit": 5}
```
(example coordinates) or `{"pincode": "560001"}` instead of the position (approximate: the middle of the hospitals recorded with that PIN code). `radius_km` above 0 to 100 (default 10); `limit` 1 to 20 (default 5). Unknown fields, free text and symptoms are refused. The first keys of the answer are `success`, `priority`, `emergency_contacts`, `instructions`; the hospitals follow. Real output for `limit: 1`, trimmed:

```json
{"success": true, "priority": "emergency_contacts_first", "emergency_contacts": {"...": "as above"}, "instructions": ["..."],
 "hospitals": [{"hospital_id": "osm-way-38750705", "name": "Vydehi Superspeciality Hospital", "distance_km": 0.39, "distance_type": "straight_line", "direction": "S", "hospital_type": "Private",
   "address": "No.2 Vittal Mallya Road", "city": "Bengaluru", "district": "Bengaluru Urban", "state": "Karnataka", "pincode": "560001", "phone": "+918022277979", "call_url": "tel:+918022277979",
   "directions_url": "https://www.google.com/maps/dir/?api=1&destination=12.968155,77.595042", "latitude": 12.9681553, "longitude": 77.5950421,
   "emergency_services": {"per_source": "unknown", "label": "Emergency service: not recorded (unknown).", "verification_status": "unverified", "verified_record_status": "unknown",
                          "verified_record_last_verified_at": null, "accepting_emergency_patients_confirmed": false},
   "verification_status": "unverified", "source": "OpenStreetMap", "source_url": "https://www.openstreetmap.org/way/38750705", "quality_flags": [], "possible_duplicates": []}],
 "total_results": 797, "returned": 1, "search_radius_km": 10, "location_source": "coordinates", "location_approximate": false,
 "ordering": "straight-line distance only; not a ranking of medical suitability or safety",
 "not_confirmed": ["that any hospital is accepting emergency patients", "that any hospital has available beds", "ICU capacity", "ambulance availability", "opening hours or staffing"],
 "ambulance": {"ambulance_dispatch_available": false, "live_integrations": [], "booking_supported": false, "tracking_supported": false, "message": "Live ambulance dispatch is not connected.", "details": "/api/ambulance/status"},
 "appointment_booking_offered": false, "availability_data_readable": true, "notes": ["If this is an emergency, call your local emergency number first (112 in India) ... Do not book an appointment for an emergency.", "Distances are straight-line ...", "..."], "disclaimer": "..."}
```

- `phone` and `call_url` are `null` unless the source recorded a number; `latitude`/`longitude` are never null for a returned hospital (a hospital without a position is never listed).
- `emergency_services.per_source` is `unknown`, `yes_per_source` or `no_per_source`, always labelled **unverified**. `verified_record_status` is from a verified, current Phase 9 `emergency_department` record if one ever exists (none does) and even then `accepting_emergency_patients_confirmed` stays `false`.
- Errors, all with the contacts and instructions in the body: 422 with a code (`invalid_latitude`, `invalid_longitude`, `invalid_coordinates`, `missing_location`, `invalid_pincode`, `pincode_not_found`, `ambiguous_location`, `invalid_radius`, `invalid_limit`); 429 `rate_limited`; 503 `hospital_data_unavailable` (no path or internal detail; the message tells the person to call). If the availability database cannot be read the list still comes, with a note.

## `GET /api/ambulance/status`

Real output (trimmed): `{"success": true, "ambulance_dispatch_available": false, "live_integrations": [], "booking_supported": false, "tracking_supported": false, "message": "Live ambulance dispatch is not connected.", "limits": "...", "ambulance_numbers": [{"number": "108", "tel_url": "tel:108", "scope": "state_dependent", "caveat": "...", "official_sources": ["..."]}], "ambulance_number_note": "Taken from the verified emergency contact configuration. It is a number to call yourself, not a connected service, and it does not run in every state.", "provider_directory": {"present": true, "readable": true, "providers_total": 0, "verified_and_current": 0, "unverified": 0, "expired": 0, "message": "The provider directory is empty: no ambulance provider has been supplied by an entitled source."}, "investigated_sources": ["..."], "checked_on": "2026-11-20"}`. If the directory file cannot be read, the integration flags are unchanged and the directory part says it could not be read.

## `GET /api/ambulance/providers?service_area=&limit=20`

Verified, current provider listings: `{provider_id, provider_name, contact_number, tel_url, service_area, listing{verification_status, freshness, last_verified_at, valid_until, source, source_url, message}, availability_status, availability{confirmed, freshness, last_known_status, message}, dispatch_supported: false, booking_supported: false, tracking_supported: false}`. **Empty today**: `{"providers": [], "total_results": 0, "withheld": {...}, "message": "No verified ambulance provider information is held. Live ambulance dispatch is not connected."}`. A listing appears only if verified by a registered source and current; `availability_status` is `available`/`unavailable` only if verified within the last 24 hours, otherwise `unknown` (never turned into unavailable); unverified and expired listings are counted in `withheld` and never shown. A directory that cannot be read: 503 `ambulance_directory_unavailable` with the contacts.

## Using it from the page

The existing page already offers the dial buttons, the nearby panel (which uses `POST /api/hospitals/nearby`) and directions. These endpoints are not called by it yet; the call-out now states that the site cannot call, send or track an ambulance. To use `nearby-hospitals` the page would map each hospital as in the Phase 10 API document: `phone` must be a string (it is `null` here; the page now tolerates that), `lat`/`lon` from `latitude`/`longitude`, and `emergency_department`, `open_now` and `rating` have no counterpart and must not be invented. Do not add a booking, tracking or "send an ambulance" control.
