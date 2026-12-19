# Phase 11 test report

Run on 2026-11-20. **Backend: 1,786 passed, 0 failed, 0 skipped** (`.venv/Scripts/python.exe -m pytest`, 4 min 2 s). **Frontend: 267 passed, 0 failed** (`cd frontend && npm test`, vitest). Phase 11 added 42 backend tests (`backend/tests/test_emergency_support.py`; the project had 1,744) and 15 frontend tests (`frontend/test/emergencySupport.test.js`; the page had 252). No older test was edited.

**What passing means.** Every hospital, availability record and ambulance provider in these tests is **fictional** and lives in a temporary database; the real databases and the real emergency contact file are never written (a test checks the contact file's bytes are unchanged). Contact-file tests write a **new** temporary file for each case, because the Phase 3 loader caches by path and file time (the cause of the flaky Phase 3 test noted in the Phase 8 report; it passed in this run). The tests show that the module reads the Phase 3 verified contacts without changing them, answers emergencies from local data before anything optional, never claims an ambulance was or can be dispatched, booked or tracked, never invents a provider, number or availability, labels hospital emergency information as unverified, and stays apart from the emergency engine. They do **not** show that any listed number or hospital will work for a person in an emergency.

## 1. Results by suite

| Suite | Tests |
|---|---|
| **Phase 11 backend: `test_emergency_support.py`** | **42** |
| **Phase 11 frontend: `emergencySupport.test.js`** | **15** |
| Phase 10: `test_hospital_recommendation.py` | 79 |
| Phase 9: `test_availability.py` | 82 |
| Phase 8: `test_hospital_search.py` | 107 |
| Phase 3 emergency engine: `test_emergency_detector.py` | 213 |
| Phase 4 ML, Phase 5 NLP, Phase 6 RAG, Phase 7 orchestrator | 85 + 167 + 142 + 71 |
| Existing chat API, assistant, locator, frontend-contract and all other earlier suites | 798 |
| **Backend total** | **1,786** |
| **Frontend total** (10 existing files + the new one) | **267** |

## 2. The required cases

| Required case | How it is tested |
|---|---|
| Emergency contact retrieval | the real file: 112 and 108 with their official sources (organisation, title, https link), `scope` national / state_dependent, `tel:` links, verification status and date, caveats, "may not work in every location", "no call is placed until you press call yourself"; the file's bytes are unchanged; numbers come from the file only (a file with only 999 shows only 999 and never 112 or 108) |
| Missing emergency contact information | a missing file, an empty list and a broken JSON file all give no number, `has_verified_contact: false`, the fallback sentence and a warning; the instructions then start "Call your local emergency number now." with no digits; an emergency is still answered (HTTP 200) with that block |
| Unverified emergency contacts | six ways to be unverified (status, `display: false`, no sources, an http source, a non-numeric number, an unknown status) are counted with a warning and **never shown**; a file with only unverified contacts shows none |
| Ambulance integration unavailable | `ambulance_dispatch_available`, `booking_supported`, `tracking_supported` are false, `live_integrations` is `[]`, the message is exactly "Live ambulance dispatch is not connected."; investigated sources are all `implemented: false` except the manual import; the status stays true when the directory file is unreadable |
| Empty ambulance provider directory | no provider returned, a message, no file created by reading; a missing file behaves the same |
| Unknown ambulance availability | a verified listing older than 24 h gives availability `unknown` (with the old status only as `last_known_status`); a verified "available" is shown only within 24 h; `unavailable` never appears where nothing says so; nothing is inferred from a hospital |
| Expired provider information | a listing verified 400 days ago, and every listing after its `valid_until`, is withheld and counted as expired, never shown |
| Nearby hospital search | the answer begins `success`, `priority`, `emergency_contacts`, `instructions`, then `hospitals` ordered by straight-line distance only; name, distance, direction, address, recorded phone, directions link, source, verification status; not-confirmed list; notes say call first and that the nearest is not necessarily the safest; a PIN-code search is marked approximate |
| Invalid coordinates, invalid PIN code | 12 bad requests (out of range, text, missing, `0, 0`, short or zero-leading or unknown PIN, both ways at once, bad radius and limit) give 422 with a specific code **and the contacts and instructions**; free text such as a symptom is refused |
| Missing hospital phone number | `phone` and `call_url` are null; no number is made up |
| Missing hospital coordinates | a hospital with no position exists in the directory but is never returned |
| Hospital with unknown emergency status | "Emergency service: not recorded (unknown)."; a source "yes" is labelled unverified and "not a confirmation"; a source "no" is labelled unverified; a verified Phase 9 emergency-department snapshot is shown as such and `accepting_emergency_patients_confirmed` is false for every hospital |
| Database unavailable | a missing hospital database gives 503 `hospital_data_unavailable` with the contacts and instructions and no path or "sqlite"; a corrupt availability database only adds a note and the list still comes; a corrupt ambulance directory gives 503 for the providers (with contacts) while the status endpoint still answers; a search that raises an unexpected error gives 503 without the exception text |
| Emergency response priority | four emergency messages are answered with the instructions and contacts while **every database query, hospital lookup and the search function are made to fail**; the contacts come before the optional blocks; no word about appointments or booking; rate limits never refuse an emergency, and even a refusal carries the numbers |
| Emergency detection failure | with the engine broken: 503, `status: emergency_check_unavailable`, `risk_level: unchecked`, "NOT checked", the contacts, `emergency_detected: false`, no safety claim, no exception text |
| No fake dispatch confirmation | every endpoint's output (contacts, status, ambulance status, providers, assistance for three messages, nearby) is scanned: no "dispatched / on its way / will arrive / booking confirmed / your ambulance / ETA" wording, none of the keys `eta`, `vehicle`, `driver`, `tracking_id`, `booking_id`, `dispatch_id`, `live_location`; every dispatch, booking and tracking flag found anywhere is false |
| No fake ambulance tracking | there is no route containing book, dispatch, track, call or send; `/api/ambulance/book` and `/dispatch` do not exist; the status and provider routes accept only GET |
| Frontend handling of missing fields | vitest: a null phone, a missing phone key, a missing direction, no `call_url`, null coordinates and a too-short `tel:` value render without "null", "undefined" or "NaN", with no Call button and a Directions link; no map is offered when no place has coordinates and it is when some do |

Verified as the task asked: emergency guidance is returned immediately (above); the hospital search never delays it (the assistance route works while the search raises, and the nearby route builds the contacts before touching a hospital); ambulance dispatch is never falsely confirmed; no fictional provider is returned (the real directory has 0 rows, `LIVE_INTEGRATIONS` is empty and a test checks any row that might exist later is verified and not a placeholder); unknown stays unknown; the Phase 3 to 10 suites pass unchanged.

Also tested: the provider importer (placeholder names, bad phone numbers, unregistered or missing source, zone-less or future times, bad status, unknown field, non-https URL; all-or-nothing import and dry run; the command line); the database refusing a verified provider without provenance; the position, PIN code and message are not in the response or the log; no hardcoded key and no hardcoded three-digit number in the new code; the new package and its routes import nothing from the NLP, ML, RAG, assistant or services packages, and none of the other packages (emergency, assistant, hospitals, availability, recommendation ...) imports it; the page's wording ("cannot call, send or track an ambulance") is tied to `/api/ambulance/status` by a test that fails if dispatch ever becomes available without the wording being reviewed.

## 3. Live check (real databases, server on a spare port)

All endpoints answered as designed: `contacts` (verified, two numbers), `assistance` for an emergency message (emergency, the contacts block before the optional blocks) and for "hello" (`no_warning_phrase_found`, never "safe"), `nearby-hospitals` by coordinates (797 in the radius, 3 shown) and by PIN code, an invalid latitude (422 with the contacts), the ambulance status (dispatch false, integrations empty), the empty provider list, the assistance status. The earlier phases still answered 200: the Phase 3 detect route, Phase 8 nearby, Phase 9 availability, Phase 10 recommend, and the assistant's emergency reply. The server log held none of the coordinates, the PIN code or the message.

## 4. Final checks

- Ambulance directory: 0 rows; availability database: 0 rows. No provider, ambulance number or availability record was inserted anywhere.
- The Phase 3 package and its routes were **not modified** (last modified 2026-11-19); the contact file's bytes are unchanged.
- Frontend files changed: `js/components/emergency.js` (the ambulance note), `js/components/facilityList.js` (null phone, map only with coordinates), `js/components/nearbyMap.js` (skip places without coordinates), and the new test; nothing else.

## 5. Defects and mistakes found while testing

1. In the first version of the tests I used safety-claim and dispatch-claim patterns that also matched the **denials** the answers contain ("NOT proof that no emergency exists", "cannot call, send or track an ambulance"); the patterns were tightened to claims only, and the answers were not changed.
2. A test that made every database query fail also hit the ambulance-status endpoint, which by design reads the (optional) ambulance directory; the test now checks only the endpoints that must not need a database.
3. No product defect was found in the emergency path.

## 6. Not tested

- That any number connects, or that the emergency services respond, in real life.
- Real devices: what a `tel:` link does on a given phone or desktop.
- The browser end-to-end (Playwright) smoke tests, which need a browser and were not run.
- Any live ambulance integration (none exists), load behaviour, and regions other than India (the Phase 3 file configures India only).
