# Phase 8 test report

Run on 2026-11-20 with `.venv/Scripts/python.exe -m pytest` (Python 3.13, Windows). Results: the second of two full runs, **1,583 passed, 0 failed**; the first full run had **1 failure in an old Phase 3 test that is flaky for a reason unrelated to Phase 8** (section 4). No older test was edited. Phase 8 added 107 tests; the whole project had 1,476 before.

**What passing means.** The tests use a small database of fictional hospitals built in a temporary folder, plus a few checks against the real database. They show that the code validates positions, measures distance correctly, finds, filters and sorts as its rules say, never invents a phone number, specialty, service or distance, keeps the position out of logs, responses and storage, and keeps the finder separate from emergency detection. They do **not** show that any real hospital's record is correct (the data is unverified), that a hospital can treat anything, or that the straight-line distance matches the road.

## 1. Results by suite

| Suite | Tests |
|---|---|
| **Phase 8: `test_hospital_search.py`** | **107** |
| Phase 3 emergency engine (`test_emergency_detector.py`) | 213 |
| Phase 4 ML (`test_ml_model.py`) | 85 |
| Phase 5 NLP (`test_nlp_pipeline.py`) | 167 |
| Phase 6 RAG (`test_rag_pipeline.py`) | 142 |
| Phase 7 orchestrator (`test_assistant_orchestrator.py`) | 71 |
| Existing chat API, assistant, locator and frontend-contract suites (`test_api`, `test_assistant`, `test_assistant_locator`, `test_frontend_contract`, `hospital_locator/tests`) | 229 |
| All other earlier suites | 569 |
| **Whole project** | **1,583** |

Commands: `python -m pytest backend/tests/test_hospital_search.py`, or `python -m pytest` for everything. The browser-side tests under `frontend/test` were not run (the frontend was not changed).

## 2. The 15 required areas

| # | Area | How it is tested |
|---|---|---|
| 1 | Valid coordinates | decimals, whole numbers, the extremes; `Coordinates` hides its numbers from `repr()` and `str()` |
| 2 | Invalid latitude | out of range (90.0001, -90.5, 1000), text ("12.9", "12.9,77.5"), None, true/false, NaN, infinity, a list or dict |
| 3 | Invalid longitude | the same classes for longitude; `0, 0` is refused; the message never repeats the bad value |
| 4 | Nearby search | the documented response structure; defaults (10 km, 20); notes present; the nearest hospital is first |
| 5 | Radius filtering | 0.5, 1.5, 5, 10, 25, 50 km give exactly the expected fictional hospitals; no result is farther than the radius |
| 6 | Distance calculation | Delhi to Mumbai, Bengaluru to Chennai, London to Paris, a degree at the equator, pole to pole, all within 1%; symmetry; an independent law-of-cosines formula; same point is 0; the bounding box contains every point on the circle in 24 directions at six places including near the pole and the antimeridian |
| 7 | Distance sorting | ascending distance, stable order, `limit` keeps the nearest and `total_results` still counts all |
| 8 | Missing hospital coordinates | a record with no position is stored and findable by PIN code, but never in a distance result, and `distance_or_none` is `None`, and it has no directions link |
| 9 | Duplicate records | a possible-duplicate group shows once (nearest) with the others listed under it; `collapse_duplicates=false` shows all; ids are never repeated |
| 10 | Missing phone numbers | `phone` and `call_url` are `null`; a recorded number gives a `tel:` link |
| 11 | Unknown emergency status | `unknown` stays `unknown` (not "no"), is its own filter value, and `emergency_services_verified` is false for every record |
| 12 | Hospital detail lookup | found; unknown id and unsafe ids (path tricks, SQL text, spaces, too long) give none; duplicates listed; opening hours carry an "unverified" note |
| 13 | Empty search results | a normal `success: true` answer with a hint to widen the radius, and a note when the position is outside India |
| 14 | Invalid radius | 0, negatives, above 100, text, None, true/false, NaN, infinity, list; invalid limits likewise; the four suggested radii work |
| 15 | Directions URL | built from the hospital's coordinates only; none for missing or invalid coordinates; the user's position appears in no link or response |

Also tested: filters (type, category, emergency status, specialty, verified-only, state, city, district, PIN code, facility level, text with `%` and `_` as literal characters) and that a hospital with no listed specialty is not described as lacking it; PIN-code locations (approximate, unknown PIN, ambiguous input); the database build (records without id or name, repeated ids, atomic replacement, only the three allowed emergency values can be stored); a missing or foreign database file gives 503 with no path in the message; the endpoints (shape, every error code, unknown fields, wrong method, rate limit, paging); that the page's existing `location` / `place` request on the same URL still reaches the live locator unchanged and its old refusals still hold; that the position is not logged, echoed or written anywhere (the database has no search, session or location table); no claim of "open now", "accepting patients", beds or an ambulance in any record; no hardcoded key; and **separation**: the hospital package imports nothing from the emergency, NLP, ML, RAG, assistant or services packages and none of them imports it, and an emergency reply from the assistant does not touch the hospital database (any access would fail the test).

Real-database checks (skipped if it is not built): 63,763 records equal the Phase 2 file's rows; the file's SHA-256 equals the one recorded at build time (the Phase 2 file was not changed); 63,550 records have coordinates (the Phase 2 validation report's number); every record is `unverified`; a real search is sorted, within its radius, with unique source ids, and every distance equals a recomputed Haversine value.

## 3. Live check (real database, server on a spare port)

| Request | Result |
|---|---|
| nearby, 12.9716 / 77.5946 (central Bengaluru), 5 km | 266 hospitals, nearest 0.39 km, 91 ms on the first call |
| nearby by PIN code 411001 | 210 hospitals within 5 km of the PIN's centre, marked approximate |
| nearby, Delhi centre, 25 km, Government, `emergency_services=yes` | 2 results (a university health centre at 8.2 km and an ESI hospital at 15.0 km): the source says "yes" for them, nothing is confirmed, and a health centre is shown because its record says so |
| nearby, Leh (remote), 5 km | 3 hospitals |
| latitude 123 | 422 `invalid_latitude` |
| search `state=Kerala&hospital_type=private` | 168 records, ordered by name |
| detail for an OpenStreetMap hospital | full record with source, licence and links |
| the web page's existing request shape on the same URL | answered by the live locator (OpenStreetMap through Nominatim, 2 results) as before |
| assistant emergency message | emergency guidance at once with the `next_step` pointer; hospital database not involved |

The server's log for these calls contained no coordinates or PIN codes (only result counts, radius and status).

## 4. A flaky Phase 3 test found in the full run

In the first full run, `backend/tests/test_emergency_detector.py::test_numbers_come_from_the_contacts_file_and_only_when_verified` failed once; it passed in isolation, in a rerun of its file (213 passed) and in the second full run (1,583 passed). Cause, reproduced: the test rewrites one temporary JSON file six times in a row and reads it through `emergency_responses.load_contacts`, whose cache is keyed by file path and **modification time**. On this machine consecutive writes often get the identical timestamp (300 of 399 quick writes in a measurement), so the cache can return the previous version. Calling the test function directly 300 times failed 178 times. This was not introduced by Phase 8 (no Phase 3 or contacts code changed; the earlier Phase 6 and 7 full runs passed) and the old test and Phase 3 code were deliberately left untouched. A real consequence is small (an edit to the contacts file within the same timestamp tick would not be noticed until the next change). A fix would add the file size or a content hash to the cache key; that is a Phase 3 change and was not made here.

## 5. Defects found by this phase's own testing

- A wrong expectation in the first version of two of my tests (a fixture hospital's type; the count of records with an unknown emergency status, which in the search endpoint includes records without a position and collapsed duplicates). Fixed in the tests; no product defect.
- A test that looked for the phrase "accepting patients" failed because the notes contain it in a sentence that *denies* the claim ("whether a hospital is accepting patients are not verified"). The test now checks the hospital records for such claims, and checks that the notes say the opposite.

## 6. Not tested

- Real roads and travel time (the distance is straight-line by design).
- The correctness of any real hospital's name, position, phone number or services, and whether it is open.
- Behaviour under many simultaneous requests (the database is read-only with one connection per thread; no load test was run).
- Google Maps behaviour of the directions link in a browser or app (only the URL's form is tested).
- The web page: it still calls the live locator, so no browser-level test of the Phase 8 shape exists.
