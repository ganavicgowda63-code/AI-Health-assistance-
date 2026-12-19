# Phase 8: Hospital discovery and location services

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

Educational prototype. It lists hospitals that are NEAR a position, from an unverified dataset. It does not know whether a hospital is open, can treat a particular emergency, has beds or doctors, or will accept a patient, and it does not call anyone or dispatch an ambulance. API details: [phase8_api_documentation.md](phase8_api_documentation.md). The data, with every count: [phase8_hospital_data_report.md](phase8_hospital_data_report.md).

## 1. What was inspected first

| Item | Finding |
|---|---|
| Cleaned hospital data | `data/processed/hospitals/hospitals_clean.csv` (and `.jsonl`): 63,763 records from OpenStreetMap (54,526) and two Kaggle lists (9,237); Phase 2 validation: 63,550 have valid coordinates inside India; every record `unverified`. The CSV has the same 39 columns on every row (the JSONL omits keys that are empty), so the CSV is the loading source |
| Phase 2 hospital report | `docs/data/preprocessing_report.md` section 4, `docs/data/phase2_final_validation.md` sections 6, 7, 10: duplicates are flagged, never merged; no value, id or phone number was invented |
| Existing database | SQLite only (the account store). No MongoDB, no server database |
| Existing hospital code | `hospital_locator/` and `POST /api/hospitals/nearby`: a **live** lookup through Google Places / OpenStreetMap that the web page uses (`{"location": {"lat","lon"}}` or `{"place": "..."}`), unrelated to the cleaned dataset. Its haversine helper is reused here |
| Frontend expectations | `frontend/js/components/facilityList.js` reads `name`, `distance_km`, `direction`, `address`, `phone`, `call_url`, `directions_url`, `emergency_department` ... from the live locator's `facilities`. Phase 8's response is a different, documented shape; the page is not changed |
| Phase 7 | the assistant's emergency reply carries `next_step: {"type": "hospital_search", "endpoint": "/api/hospitals/nearby", "separate_component": true}`: a pointer to this component, nothing more |

**One URL, two request shapes.** The task names `POST /api/hospitals/nearby` with latitude and longitude, but that URL already serves the page. To keep the page working with no change, the URL is registered once (in `hospital_routes.py`) and accepts both bodies: `location` / `place` goes to the existing function unchanged (the only edit in `routes.py` is that its decorator was removed so the URL is not registered twice), `latitude` / `longitude` / `pincode` goes to the Phase 8 service. Both refuse unknown fields, so they cannot be confused. The existing API, locator and frontend tests pass unchanged.

## 2. Hospital data and database

**Source:** the Phase 2 file, read-only. **Store:** SQLite file `data/db/hospitals.sqlite` (37.5 MB, git-ignored), a separate file from the accounts database, built by `python -m backend.app.hospitals.build_hospital_db` in a few seconds and replaced atomically. MongoDB was not introduced: it would add a server to run and secure for 64 thousand read-only rows, and SQLite's built-in R-tree answers "what is near here" in tens of milliseconds (reasons in the data report, section 6).

Tables: `hospitals` (one row per record, UNIQUE `hospital_id`), `hospital_rtree` (R-tree on latitude/longitude, only for records with a valid position), `meta` (schema version, build time, record counts, the source file's SHA-256 so a rebuild shows whether the source changed).

| Column group | Fields (as stored) |
|---|---|
| Identity | `hospital_id` (the source's own identifier: `osm-node-...`, `osm-way-...`, `kgl-geo-000150`), `name` |
| Type | `hospital_type` (Government, Private, Other, **Unknown**), `hospital_type_basis`, `facility_class`, `facility_level` (e.g. District Hospital), `locality_type` |
| Place | `address`, `city`, `district`, `state`, `pincode`, `latitude`, `longitude`, `location_status` |
| Contact | `phone` (standardised by Phase 2 only where complete), `phones_all`, `website`, `opening_hours` |
| Capabilities (as the source states them) | `specialties` (list) and `specialties_status`, `emergency_services` |
| Provenance | `source`, `source_url`, `source_license`, `source_last_edit`, `source_check_date`, `verification_status`, `quality_flags`, `needs_manual_review`, `possible_duplicate_group`, `also_found_in` |

**Nothing is invented and unknown stays unknown.** A missing value is `NULL` (never an empty string, `false` or "none"). `emergency_services` is `unknown` when the source says nothing, `yes_per_source` or `no_per_source` when it does, plus `emergency_services_verified` (false for every record: none is verified). `hospital_type` "Unknown" is its own value. An empty specialty list has `specialties_status: "unknown"`. A record with no valid coordinates stays in the database (searchable by name, state, PIN code) but is outside the spatial index and can never get a distance. The database refuses any `emergency_services` value other than the three allowed ones.

## 3. User location handling (`location_service.py`)

The page asks the browser for permission and sends the numbers; nothing here reads a device's location. Validation: latitude and longitude must be real numbers (not text such as "12.9", not true/false, not NaN or infinity), latitude in -90..90, longitude in -180..180; `0, 0` is refused as "no location". Errors are specific codes (`invalid_latitude`, `invalid_longitude`, `invalid_coordinates`, `missing_location`) with a plain message that never repeats the value. A manual location is accepted as a 6-digit **PIN code**, resolved offline: the median position of the hospitals recorded with it (`location_approximate: true`; an unknown PIN gives `pincode_not_found`). A typed place name needs an outside geocoder and is not handled by the Phase 8 request (the existing `place` request on the same URL still is). A position outside the data's area (India) is accepted but the response says results are unlikely.

**Privacy:** the position is used for the request and dropped. It is not stored (the database is read-only and has no search or session table, tested), not logged (the log line has only counts and the radius), not echoed in the response, not put in any link (directions name only the destination), and the `Coordinates` object hides its numbers from `repr()`.

## 4. Distance (`distance_service.py`)

`calculate_distance(user_lat, user_lon, hospital_lat, hospital_lon)` is the **Haversine** (great-circle) formula on a sphere of radius 6,371.0088 km: with `a = sin²(Δφ/2) + cos φ1 · cos φ2 · sin²(Δλ/2)`, distance = `2R · asin(√a)`. It returns kilometres, raises `InvalidCoordinates` for anything that is not a usable coordinate pair, and `distance_or_none` returns `None` for a hospital without usable coordinates (so it is left out rather than given a made-up distance). Tests check published pairs (Delhi to Mumbai about 1,148 km, Bengaluru to Chennai about 290 km, London to Paris about 344 km, one degree of longitude at the equator 111 km, pole to pole 20,015 km) to within 1%, symmetry, zero for the same point, and an independent law-of-cosines implementation. **It is a straight-line distance, not a road distance**: roads, water and hills make the real route longer (often 1.3 to 2 times in a city), and travel time depends on traffic. Every response says so (`distance_type: "straight_line"` and a note), and each result has a directions link for the real route.

## 5. Nearby search (`hospital_search.py`)

`find_nearby_hospitals(latitude, longitude, radius_km=10, limit=20)`: validate; take the bounding box of the circle (widened near the poles or the antimeridian so nothing is lost); read the hospitals inside the box from the R-tree, applying any filters in SQL; compute the exact Haversine distance for each and drop those beyond the radius; sort by distance (ties by id: a stable order); collapse records the Phase 2 cleaning flagged as **possible duplicates** into the nearest one, listing the others under its `possible_duplicates` (nothing is hidden; `collapse_duplicates=false` shows all); return the nearest `limit`. `total_results` is how many matched inside the radius, `truncated` says whether more exist. Radius: greater than 0 and at most 100 km (suggested 5, 10, 25, 50). Limit: 1 to 100. An empty result is a normal answer with a hint to widen the radius (and a note when the position is outside India). Measured: 14 to 56 ms at 50 km in the busiest example areas (data report, section 5).

## 6. Filtering and sorting

Filters: `hospital_type` (Government, Private, Other, Unknown), `category` (general, specialty), `emergency_services` (unknown, yes_per_source, no_per_source; `yes` and `no` are accepted as aliases), `specialty`, `verified_only`, `state`, `district`, `city`, `pincode`, `facility_level`, and a text `q` on name and address (`%` and `_` are literal). **Filters match only what the source recorded.** A hospital whose source lists no specialties is not matched by a specialty filter, and that does not mean it lacks the specialty (the response says so); `emergency_services=unknown` finds the records whose source says nothing, separately from `no_per_source`; `verified_only=true` matches `verification_status == "verified"`, which is **zero records** in this data, and the response says why. `category=general` means the source lists "general" among its specialties and `specialty` means it lists some other one: the data has no other way to tell a general hospital from a specialist one. `city` is recorded for only 5.4% of records, so the search endpoint adds a note to try district, state or PIN code. Nearby results are sorted by distance; the search endpoint by name.

## 7. Verification status

Every record is `unverified` (the Phase 2 value, kept as is). The API shows it on every result, never sets anything to `verified`, and never converts "the source says yes" into "confirmed": the field is `yes_per_source`, `emergency_services_verified` is false, and the response notes say that no listed hospital has confirmed emergency capacity, beds, doctors or an ambulance.

## 8. Directions and contact (`navigation.py`)

`directions_url` is `https://www.google.com/maps/dir/?api=1&destination=<hospital lat>,<hospital lon>` (destination only: the maps app starts from the phone's current position, so the user's position is not in the link or in this server's logs); `map_url` (details only) is an OpenStreetMap page centred on the hospital. Both exist only for a hospital with valid coordinates. `call_url` is a `tel:` link to the first recorded phone number, and only when a phone is recorded (94% of records have none). `website` (details only) is passed through only if it is a plain http(s) address. Opening hours are the source's text with a note that they are unverified; no hospital is described as open or accepting patients.

## 9. Emergency integration (separate by design)

The hospital package imports nothing from the emergency, NLP, ML, RAG, assistant or services packages and none of them imports it (tests read the source to check). When the Phase 3 engine detects an emergency, the guidance is returned at once (Phase 7), without touching the hospital database (a test makes any access to it fail); the response only carries the `next_step` pointer, so a client may OFFER the hospital search as a separate action after showing the alert. Nothing here changes a Phase 3 decision, delays an alert, claims a hospital has confirmed capacity, or says an ambulance has been called. The first note in every response is the straight-line distance, the second is "call your local emergency number first (112 in India) and do not wait for this list".

## 10. Files

`backend/app/hospitals/` (`location_service.py`, `distance_service.py`, `hospital_search.py`, `hospital_store.py`, `navigation.py`, `build_hospital_db.py`), `backend/app/api/hospital_routes.py`, `backend/tests/test_hospital_search.py`, `scripts/reports/build_hospital_data_report.py`. Edits to existing files: `backend/app/main.py` (router), `backend/app/api/routes.py` (one decorator removed, see section 1), `.gitignore` (`data/db/`), `README.md`.

## 11. Limitations

- **Unverified data, the only source.** OpenStreetMap volunteers and survey lists, collected November 2026, India only, uneven coverage (Delhi's 5 km circle holds 66 records and Bengaluru's 266, which reflects mapping effort, not hospitals). ABDM's registry and data.gov.in were not accessible (partner access, API key); the free Overpass servers did not answer a status check. Details in the data report, section 7.
- **Mostly unknown.** 82% of hospitals have an unknown type, 94% no phone, 96.5% no specialties, 97% no emergency information; the API says "unknown", not "no".
- **Nearby is not suitable.** Nothing ranks hospitals by what they can treat, and nothing says which is open or has room.
- **Straight-line distance only**, no roads or traffic.
- **Some records are not hospitals** in the ordinary sense (health centres, clinics, mis-tagged objects); `facility_class`, `facility_level`, `quality_flags` and `needs_manual_review` are returned so a client can show or hide them.
- **Possible duplicates** are detected by Phase 2's rules only; a duplicate Phase 2 did not flag can still appear twice, and a flagged pair that are really two facilities is shown under one result (its `possible_duplicates` list names the other).
- A typed place name is not resolved by the Phase 8 request; the page's existing `place` request still uses the live locator.
- The web page does not call the Phase 8 shape yet (no frontend change was made); the existing page keeps using the live locator.
