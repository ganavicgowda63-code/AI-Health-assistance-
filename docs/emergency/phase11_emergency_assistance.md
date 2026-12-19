# Phase 11: Ambulance assistance and emergency support

Educational prototype. This phase makes the emergency numbers, short instructions, an optional nearby-hospital list and the ambulance situation easy to reach. **It is information only. There is no ambulance dispatch, booking or tracking in this project, none is simulated, and no answer says or implies that an ambulance has been or will be sent.** API: [phase11_api_documentation.md](phase11_api_documentation.md). Ambulance sources: [phase11_ambulance_integration_report.md](phase11_ambulance_integration_report.md). Tests: [phase11_test_report.md](phase11_test_report.md).

## 1. What was inspected first

| Item | Finding |
|---|---|
| Phase 3 contacts | `backend/app/emergency/emergency_contacts.json`: India, `last_checked` 2026-11-19; **112** (national emergency number) and **108** (ambulance, state-run in many states, **not in every state**), each `verified_official_source` with official sources (PIB, Ministry of Home Affairs and of Health; the Madhya Pradesh Dial-112 portal) and a caveat. `emergency_responses.load_contacts()` already enforces: shown only if verified, https official source, `display: true`; reloads when the file changes |
| Phase 3 engine and routes | `detect_emergency` never raises (a broken engine returns a fail-safe result with `engine_error`); `POST /api/emergency/detect` answers 503 with a safe text in that case and never rate-limits an emergency |
| Phase 7 | the assistant answers an emergency first from the Phase 3 engine, with a `next_step` pointer to hospital search; it does not import hospital, availability or recommendation code |
| Phases 8, 9, 10 | the hospital directory and `find_nearby_hospitals` (Haversine, spatial index, PIN-code resolution); the Phase 9 verification rules and `present_service`; the Phase 10 emergency wording |
| Frontend | already has: the region picker, tap-to-call `tel:` buttons per number (`dialButtons`, from a copy of the numbers kept in step with the server), an emergency call-out on emergency replies, a "Find places near here" panel with loading and error states and directions links. It has no statement about ambulances |
| Not found | any ambulance dispatch, booking or tracking code, provider list or integration |

## 2. Architecture

```
Phase 3 engine (unchanged)                    emergency_contacts.json (unchanged)  <- only source of numbers
        |                                                    |
POST /api/emergency/assistance  --detect_emergency FIRST-->  emergency_support/assistance_service.build_assistance  (describes the result; no database, search, model or network)
GET  /api/emergency/contacts          ---------------------> emergency_support/emergency_contacts_service  (Phase 3 loader + the file's own sources, scope, caveat)
GET  /api/emergency/assistance-status -> what can and cannot be done
GET  /api/ambulance/status | /providers -> emergency_support/ambulance_service  (integration status; a provider directory that is EMPTY)
POST /api/emergency/nearby-hospitals  -> contacts + instructions FIRST, then Phase 8 find_nearby_hospitals (+ Phase 9 emergency-department snapshots), distance order only
                                          every error response of this route carries the contacts and instructions as well
```

Files: `backend/app/emergency_support/` (`emergency_contacts_service.py`, `assistance_service.py`, `ambulance_service.py`, `ambulance_store.py`, `ambulance_import.py`), `backend/app/api/emergency_support_routes.py`, `backend/tests/test_emergency_support.py`, `frontend/test/emergencySupport.test.js`, the four Phase 11 documents, `data/db/ambulance.sqlite` (created **empty**). The Phase 3 package and its contact file were not modified.

## 3. Emergency contacts

Numbers come **only** from the Phase 3 file, through the Phase 3 loader. This module adds, edits, replaces and writes nothing and hardcodes no number (a test fails if a quoted three-digit literal appears in the new code). Per contact it shows: the number, label, `scope`, a `tel:` link, `verification_status`, `verified_on`, the official sources (organisation, title, link) and the file's own caveat. `scope` is derived from the file's wording (a label that says "national" is national; one that speaks of a state or states is state-dependent; otherwise "unspecified"): 112 is national; 108 is state-dependent. Contacts the loader holds back (unverified, switched off, or without an https official source) are counted, **never shown**, and a warning says so. With no verified contact the answer is "Call your local emergency number now." and no number is displayed. Every contacts block says that a number may not work in every location or phone, and that a tap only opens the dialler (**no call is placed until the person presses call**). The page's own copy of the numbers (`frontend/js/data/emergencyNumbers.js`, from the first build) was not changed.

## 4. The emergency assistance response

`POST /api/emergency/assistance {"message"}` runs the Phase 3 engine on the original message **first** and answers from its result alone, immediately: the engine's own message, a short instruction list, the contacts, the optional nearby-hospital and directions pointers (not searched), the ambulance status, no appointment offer, and the disclaimer. The instructions are deliberately plain and non-medical: call first (the numbers are filled in from the configuration), say where you are, what happened and how many people need help, ask someone to help you call, follow the operator. There is no diagnosis, medicine or first-aid procedure; the operator gives those. Statuses: `emergency`, `clarification_needed` (the engine's own question), `no_warning_phrase_found` (explicitly "NOT proof that no emergency exists"), `emergency_check_unavailable` (503). If the engine fails the answer is the Phase 3 fail-safe text plus the contacts, never an all-clear. The route never calls hospital search, the ambulance directory, NLP, ML, RAG, an LLM or appointment services.

## 5. Ambulance information

`GET /api/ambulance/status` returns `ambulance_dispatch_available: false`, `live_integrations: []`, `booking_supported: false`, `tracking_supported: false`, `message: "Live ambulance dispatch is not connected."`, the ambulance number from the verified contacts (108, with its caveat that it does not run in every state), the provider-directory counts and the sources investigated. `LIVE_INTEGRATIONS` is an empty list in the code, so those flags cannot become true without a code change, and a test ties the frontend wording to it. The **provider directory** (`data/db/ambulance.sqlite`) holds provider name, contact number, service area, availability status, source, source URL, verification status, last verified time and validity, with the same rules as Phase 9: a verified record needs a registered source, a source name, a verification time and an expiry (the database refuses otherwise); a listing is **shown only if verified and current** (365 days at most, or the source's earlier expiry); unverified and expired listings are counted and never shown; `availability_status` is a fact only if verified within the last 24 hours, else `unknown` with the reason; unknown never becomes unavailable; nothing is inferred from a hospital or its emergency tag. The directory is **empty**, there is no provider in the code, the tests (they use temporary databases) or the documents, and the only write path is a validating importer for entitled sources (`python -m backend.app.emergency_support.ambulance_import`).

## 6. Nearby hospitals

`POST /api/emergency/nearby-hospitals {"latitude","longitude" | "pincode", "radius_km", "limit"}` (limit 1 to 20, default 5): contacts and instructions are built first and are the first keys of the answer; then the nearest hospitals from **Phase 8** by straight-line distance only (not a ranking of safety or suitability), each with name, distance, direction, address, recorded phone number (null if none), a `tel:` link only when a phone is recorded, directions link (destination only), source and record verification status, and the **emergency information labelled exactly as recorded and as unverified** ("not recorded (unknown)", "the directory says one is listed (unverified; not a confirmation that it can accept a patient)"). A verified Phase 9 `emergency_department` record, if one ever exists, is shown as a dated snapshot and still `accepting_emergency_patients_confirmed` is false. No hospital is said to be accepting patients, to have beds or ICU capacity, or to have an ambulance. Phase 10's ranking is not used because nothing is requested to rank on and the engine evaluates every candidate (hundreds in a city); the order here is the same as Phase 10's `sort: distance`, and Phase 10's emergency wording is reused. Bad input, a missing hospital database, a rate limit or any failure answers with the contacts and instructions in the same response; an unreadable availability database only adds a note.

## 7. Emergency priority

1. The contacts, status and ambulance endpoints use local configuration only and are never rate-limited.
2. `/emergency/assistance` runs the engine first; an emergency is never rate-limited; the answer needs no database.
3. `/emergency/nearby-hospitals` is a separate, optional call: nothing in an emergency answer waits for it (a test makes the search raise while the assistance route still answers).
4. The Phase 3 engine, its routes and the assistant do not import this package, and this package imports none of NLP, ML, RAG, assistant or the services package (tests read the source). No Phase 3 rule or decision was changed; the new module only describes the engine's result.
5. No answer suggests booking an appointment; no answer calls the nearest hospital the safest.

## 8. Privacy and security

A position or PIN code is used for the request only: not stored, not logged (the log line has the number of results, the radius and the location source), not echoed, not in any link (directions name only the destination). The assistance message is never logged. No patient information is accepted (the nearby route refuses unknown fields; the only inputs are a position or PIN code, a radius and a limit). All SQL is parameterised; no database path or internal error is returned. The ambulance and availability databases are opened read-only by the API; there is no write endpoint. Location is only ever sent by the browser after the person allows it; nothing obtains a location secretly.

## 9. Frontend (minimal changes, nothing rebuilt)

The page already provides the emergency call buttons (tap opens the dialler; nothing is called automatically), the nearby search with loading and error states and directions links. Changes made: (1) the emergency call-out now ends with a note that **the website cannot call, send or track an ambulance**, that **108 does not run in every state (call 112 if it does not connect)** where 108 is offered, and that listed hospitals have not confirmed they can accept an emergency patient; (2) the facility card tolerates a `null` phone number or missing fields; (3) a place without coordinates is skipped on the map and the map is not offered when no place has coordinates. No ambulance booking or tracking button was added. Tests: `frontend/test/emergencySupport.test.js` (15) and the existing 252 pass.

## 10. Limitations

- No ambulance dispatch, booking, tracking or availability exists; the only ambulance fact is the configured 108 number and its caveat. Providers: none.
- The numbers are verified for India as of 2026-11-19; a number may not connect where you are; the file is read at each request, so edits take effect without a restart, but the verification is a human check at a date.
- Hospital data is an unverified directory (82% of records have no recorded type; 97% no emergency information); the list is by distance only and says nothing about which hospital is right.
- The emergency engine is a prototype rule list and can miss emergencies; `/emergency/assistance` describes its result and cannot improve it.
- Region: the contacts are India's; other regions are not configured in the Phase 3 file, so outside India the answer is "call your local emergency number" or the configured India numbers with their warning.
- The page's copy of the numbers is separate from the server's contacts file (first-build design); the new `/api/emergency/contacts` is the source with sources and caveats but the page does not yet call it.

## 11. Future authorised integration requirements

See the ambulance integration report, section 4. In short: an arrangement with the state authority or ERSS operator (or each provider) that permits an automated request; credentials stored outside the code; a registered data source; a provider interface that cannot report success unless the authority confirms it; consent and privacy review for sharing a location; a clinical and legal review of the wording; end-to-end tests with the authority's sandbox; only then any user interface, and `LIVE_INTEGRATIONS` stays empty until that exists.
