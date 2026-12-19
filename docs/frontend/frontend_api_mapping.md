# Frontend to API mapping

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

Every call the web site makes goes through one file, `frontend/js/api.js`. No page, component or state module contains an `/api/` address (a test checks this), and every address in that file is checked against the routes FastAPI really registers (`backend/tests/test_frontend_integration.py`). The server's address comes from `<meta name="api-base" content="">` in `frontend/index.html`: empty means the same address as the page (the API server serves the site); set it to another origin if the site is ever served separately, and add that origin to the server's `CORS_ORIGINS`.

## 1. Calls

| `api.` function | Method and path | Used by | Phase |
|---|---|---|---|
| `assistant` | `POST /api/assistant/message` | chat (`state/assistant.js`) | 7 |
| `emergencyContacts` | `GET /api/emergency/contacts` | Emergency page | 11 |
| `emergencyAssistanceStatus` | `GET /api/emergency/assistance-status` | not shown on a page (available to callers) | 11 |
| `emergencyAssistance` | `POST /api/emergency/assistance` | chat (after the server flags an emergency), Emergency page "Describe what is happening" | 3, 11 |
| `emergencyNearbyHospitals` | `POST /api/emergency/nearby-hospitals` | Emergency page | 11 |
| `ambulanceStatus` | `GET /api/ambulance/status` | Ambulance page, Emergency page | 11 |
| `hospitalsNearby` | `POST /api/hospitals/nearby` (Phase 8 body: `latitude`, `longitude` or `pincode`) | Hospitals page | 8 |
| `hospitalsSearch` | `GET /api/hospitals/search?q=&city=&limit=` | hospital picker (Doctors, Appointments) | 8 |
| `hospital` | `GET /api/hospitals/{id}` | Hospital details page | 8 |
| `hospitalsRecommend` | `POST /api/hospitals/recommend` | Recommendations page | 10 |
| `hospitalAvailability` | `GET /api/hospitals/{id}/availability` | Hospital details page | 9 |
| `hospitalDoctors` | `GET /api/hospitals/{id}/doctors?specialty=` | Doctors page, Hospital details page | 9 |
| `hospitalAppointments` | `GET /api/hospitals/{id}/appointments?date=` | Appointments page, Hospital details page | 9 |
| `doctorAvailability` | `GET /api/doctors/{id}/availability` | "Check this doctor's availability" | 9 |
| `nearby` | `POST /api/hospitals/nearby` (first-build body: `location` or `place`) | the "other places" panel on the Hospitals page (pharmacies, clinics, dentists, labs, blood banks: live map lookup) | first build |
| `health` | `GET /api/health` | status banner | 10 |
| `me`, `login`, `register`, `logout` | `/api/auth/me`, `login`, `register`, `logout` | optional e-mail and password accounts | first build |

Registered but no longer called by the site (their backend stays): `GET /api/ambulance/providers`, `GET /api/availability/status`.

Not called by the site: `POST /api/emergency/detect`, `GET /api/emergency/rules`, `POST /api/nlp/process`, `POST /api/rag/ask` (the assistant uses their packages directly on the server, so the site gets the same behaviour through `/api/assistant/message`), `POST /api/chat` and `POST /api/emergency/check` (the first-build chat, still served and tested, no longer used by the page; see `frontend_backend_integration.md`).

## 2. Rules every call follows

- A position, a PIN code and a message only travel in a **POST body**, never in an address. Only ids and filters (hospital id, specialty, date, name, city) go in the path or query. Ids are escaped with `encodeURIComponent`.
- Requests are sent with no cookies except the account calls, with `cache: no-store` and `referrerPolicy: no-referrer`.
- Each call has its own deadline: 130 s for the assistant (the local model), 6 to 40 s for the rest. A cancelled call and a timed-out call are different errors.

## 3. Reading a response

| Server answer | What the page does |
|---|---|
| 200, JSON | draws it; a 200 that is not JSON is treated as a server problem |
| 400 / 422 | `ApiError` kind `invalid` with the server's `error.message` and `error.code` (these messages are written to be shown: specific, no echo of the input, no paths) |
| 404 | kind `not_found`, e.g. an unknown hospital id: "No hospital with this id." |
| 413 | kind `too_large` |
| 429 | kind `rate_limited` with `Retry-After`; the page says how long to wait. An emergency message is never refused by the server, and the chat error still shows the emergency numbers |
| 500 / 502 / 503 | kind `server`; the page says the information could not be loaded and never shows exception text. A 503 from the Phase 8 to 11 routes carries a ready-made message (with the emergency number where it matters) which the page shows |
| **503 from `/api/assistant/message` with `status: emergency_check_unavailable`** | **not an error**: the body is the assistant's own reply. The page shows "Your message could not be checked for emergency signs", "This is not an all-clear" and the numbers |
| network failure | kind `network`: "Can't reach the server", with the emergency number |

The server uses one error shape for every error: `{"success": false, "error": {"code", "message"}}` (framework-level errors gained `success: false` in this change; the Phase 8 to 11 services already used it). The page reads only `error.message` and `error.code`.

## 4. Request bodies the pages send

| Page | Body |
|---|---|
| chat | `{ "message": "...", "session_id": "..." }` (`session_id` only after the first reply; no region) |
| Emergency, "Describe what is happening" | `{ "message": "..." }` |
| Emergency, nearest hospitals | `{ "latitude" \| "pincode", "radius_km", "limit": 5 }` |
| Hospitals | `{ "latitude", "longitude" \| "pincode", "radius_km", "limit", "hospital_type"?, "specialty"?, "emergency_services"? }` |
| Recommendations | `{ "latitude", "longitude" \| "pincode", "radius_km", "limit", "sort", "only_matching", "require_verified_information", "hospital_type"?, "specialty"?, "service"? }` |

`?` marks a field sent only when the person set it. Radius choices are 5, 10, 25, 50 and 100 km (the server accepts above 0 and up to 100).

## 5. Response fields the pages rely on

Pinned by `test_the_recorded_answer_the_site_tests_use_still_has_the_servers_shape`, which compares each recorded fixture (`frontend/test/fixtures/api_*.json`, produced by `scripts/tools/capture_integration_fixtures.py`) with the live answer. The main ones:

- **assistant**: `status`, `intent`, `response`, `emergency_detected`, `risk_level`, `requires_clarification`, `clarification_question`, `answered`, `sources[]` (`n`, `title`, `organization`, `url`, `publication_date`, `last_updated`, `collected_date`, `currency_note`, `license`, `cited_text`), `warnings[]`, `understood`, `ml_classification` (`status`, `category`, `reason`, `experimental`), `emergency_check.emergency_contacts[]`, `safety_notice`, `disclaimer`, `degraded`, `next_step`, `components`, `session_id`, `elapsed_ms`.
- **contacts**: `contacts[]` (`number`, `label`, `short_label`, `scope`, `tel_url`, `verified_on`, `official_sources[]`, `caveat`), `last_checked`, `notes`, `numbers_work_everywhere`.
- **hospital**: `hospital_id`, `name`, `hospital_type`, `address`, `city`, `district`, `state`, `pincode`, `phone`, `call_url`, `specialties`, `emergency_services`, `verification_status`, `source`, `source_url`, `latitude`, `longitude`, `directions_url`, `distance_km`, `possible_duplicates`.
- **recommendation**: the hospital fields plus `rank`, `type_match`, `specialty_match`, `service_match`, `availability`, `emergency_services` (object), `information_completeness`, `ranking_reasons[]`, `limitations[]`, and at the top `ranking_method`, `criteria`, `message`, `insufficient_information`.
- **availability**: `availability.status`, `services[]`, `doctors[]` (`name`, `specialty`, `qualification`, `freshness`, `confirmed`, `last_verified_at`, `source`), `appointments[]` (`appointment_date`, `booking_status`, `available_slots`, `confirmed`), `withheld`, `message`, `notes`.
