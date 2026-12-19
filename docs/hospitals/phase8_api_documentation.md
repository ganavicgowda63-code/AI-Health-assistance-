# Phase 8 API: hospital discovery

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

Educational prototype. Results come from an unverified dataset (see [phase8_hospital_data_report.md](phase8_hospital_data_report.md)); distances are straight-line; a nearby hospital has not confirmed that it can treat anything. Design: [phase8_hospital_discovery.md](phase8_hospital_discovery.md). Code: `backend/app/api/hospital_routes.py`.

Build the database once, then start the backend:

```bash
python -m backend.app.hospitals.build_hospital_db
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

Interactive docs: `http://127.0.0.1:8000/docs`. Use `--no-access-log`: URLs are logged by the server's access log, and positions are only ever sent in POST bodies (the application's own log never contains a position).

## 1. `POST /api/hospitals/nearby`

```json
{"latitude": 12.9716, "longitude": 77.5946, "radius_km": 10, "limit": 20}
```
(example coordinates)

| Field | Type | Default | Rules |
|---|---|---|---|
| `latitude`, `longitude` | number | - | both required unless `pincode` is sent; real numbers (not text, not true/false, not NaN), -90..90 and -180..180; `0, 0` is refused |
| `pincode` | string | - | instead of latitude and longitude: a 6-digit Indian PIN code, resolved offline to the middle of the hospitals recorded with it (the response says it is approximate) |
| `radius_km` | number | 10 | above 0, at most 100 (suggested 5, 10, 25, 50) |
| `limit` | integer | 20 | 1 to 100 |
| `hospital_type` | string | - | Government, Private, Other, Unknown |
| `category` | string | - | `general` or `specialty` (from the specialty list the source gives) |
| `emergency_services` | string | - | `unknown`, `yes_per_source`, `no_per_source` (aliases `yes`, `no`): what the SOURCE says, never verified |
| `specialty` | string | - | a specialty exactly as the source spells it, e.g. `cardiology` |
| `verified_only` | boolean | false | only `verification_status == "verified"`: no record is, so this returns nothing |
| `state`, `district` | string | - | exact (case-insensitive) match |
| `collapse_duplicates` | boolean | true | show possible duplicates under the nearest result instead of separately |

Unknown fields are refused. **The same URL also accepts the web page's existing request** (`{"location": {"lat", "lon"}, ...}` or `{"place": "..."}`), answered by the live map locator exactly as before; see `docs/archive/first_version/hospital_locator.md`.

### Response (real output, trimmed to two results)

```json
{
 "success": true, "search_radius_km": 1, "total_results": 11, "returned": 2, "limit": 2, "truncated": true,
 "location_source": "coordinates", "location_approximate": false, "filters_applied": {}, "distance_type": "straight_line",
 "hospitals": [
  {"hospital_id": "osm-way-38750705", "name": "Vydehi Superspeciality Hospital", "distance_km": 0.39, "distance_type": "straight_line", "direction": "S",
   "hospital_type": "Private", "address": "No.2 Vittal Mallya Road", "city": "Bengaluru", "state": "Karnataka", "district": "Bengaluru Urban", "pincode": "560001",
   "phone": "+918022277979", "call_url": "tel:+918022277979", "specialties": ["multi_speciality"], "specialties_status": "listed_in_source",
   "emergency_services": "unknown", "emergency_services_verified": false, "verification_status": "unverified",
   "source": "OpenStreetMap", "source_url": "https://www.openstreetmap.org/way/38750705", "latitude": 12.9681553, "longitude": 77.5950421,
   "directions_url": "https://www.google.com/maps/dir/?api=1&destination=12.968155,77.595042", "quality_flags": [], "needs_manual_review": false, "possible_duplicates": []},
  {"hospital_id": "osm-node-6944400815", "name": "Bhavatprabhu Hospitals Pvt Limited", "distance_km": 0.69, "direction": "SW", "hospital_type": "Unknown",
   "phone": null, "call_url": null, "specialties": [], "specialties_status": "unknown", "emergency_services": "unknown", "verification_status": "unverified", "...": "..."}
 ],
 "notes": ["Distances are straight-line ...", "In an emergency call your local emergency number first (112 in India) ...", "Hospital records come from OpenStreetMap ... UNVERIFIED ...", "1 record(s) the data cleaning flagged as possible duplicates ..."]
}
```

| Field | Meaning |
|---|---|
| `total_results` | hospitals matching inside the radius (after possible duplicates are collapsed); `returned` is how many are in `hospitals` (the nearest `limit`); `truncated` says more exist |
| `distance_km` | straight-line (Haversine) distance, 2 decimals; `distance_type` is always `straight_line`; `direction` is the compass direction from the user |
| `hospital_type` | Government, Private, Other or **Unknown** (the source states no operator; not "private") |
| `phone`, `call_url` | `null` unless the source recorded a number; no number is ever made up |
| `specialties`, `specialties_status` | the specialties the source lists, or `[]` with status `unknown` (not "none") |
| `emergency_services` | `unknown`, `yes_per_source` or `no_per_source`; `emergency_services_verified` is `true` only for a verified record (none) |
| `verification_status` | `unverified` for every record |
| `source`, `source_url`, `hospital_id` | the original source and its identifier (an OpenStreetMap object or a Kaggle file row); show the licence (`source_license` in details) |
| `directions_url` | Google Maps directions to the hospital's recorded position (destination only), `null` without valid coordinates |
| `quality_flags`, `needs_manual_review`, `possible_duplicates` | data-quality information carried from Phase 2 |
| `location_approximate` | true when the position came from a PIN code |
| `notes` | what a reader must know: straight-line distance, emergency first, unverified data, filters, approximate position, empty-result hint |

The user's position is not in the response, the log, the database or any link.

## 2. `GET /api/hospitals/search`

Filter without a position: `?city=&district=&state=&hospital_type=&category=&emergency_services=&specialty=&verified_only=&pincode=&facility_level=&q=&limit=20&offset=0`. Same filter rules as above plus `q` (text in the name or address, up to 100 characters) and `offset`. Results are ordered by name and have no distance.

```json
{"success": true, "total_results": 397, "returned": 2, "limit": 2, "offset": 0, "filters_applied": {"hospital_type": "government", "state": "Karnataka"}, "hospitals": ["..."], "notes": ["Hospital records come from ..."]}
```

`city` is recorded for only 5.4% of records, so it often finds little; try `district`, `state` or `pincode` (the response notes this).

## 3. `GET /api/hospitals/{hospital_id}`

Everything the data records about one hospital: the result fields above plus `hospital_type_basis`, `facility_class`, `facility_level`, `locality_type`, `phones_all`, `website` (only if a plain http(s) address), `opening_hours` with `opening_hours_note` (unverified), `map_url` (OpenStreetMap), `source_license`, `source_last_edit`, `source_check_date`, `also_found_in`, `possible_duplicate_group` and the list `possible_duplicates` (id, name, source of the other records of the group). `404` `{"error": {"code": "not_found", ...}}` for an unknown id. Ids look like `osm-node-10001234234`, `osm-way-38750705`, `kgl-geo-000150`.

## 4. Errors

| HTTP | Body | When |
|---|---|---|
| 422 | `{"success": false, "error": {"code", "message"}}` | `missing_location`, `invalid_latitude`, `invalid_longitude`, `invalid_coordinates`, `invalid_pincode`, `pincode_not_found`, `ambiguous_location`, `invalid_radius`, `invalid_limit`, `invalid_offset`, `invalid_hospital_type`, `invalid_category`, `invalid_emergency_services`, `invalid_verified_only`, `invalid_collapse_duplicates`, `invalid_<filter>`; the message never repeats what was sent |
| 422 | `{"error": {"code": "invalid_request", "fields": [...]}}` | an unknown field or a body that is neither request shape (field names only) |
| 404 | `{"error": {"code": "not_found"}}` | unknown hospital id |
| 405 | | `GET /api/hospitals/nearby` (a position must not be in a URL) |
| 429 | `Retry-After` header | rate limit (`RATE_LIMIT_PER_MIN`, default 30 a minute per address, separate from chat) |
| 503 | `{"success": false, "error": {"code": "hospital_data_unavailable", "message": "... In an emergency call your local emergency number (112 in India)."}}` | the database file is missing or unreadable; no file path or internal detail is returned |

## 5. Using it with the assistant (emergencies)

When the assistant (`POST /api/assistant/message`) detects an emergency it replies at once with the emergency guidance and `next_step: {"type": "hospital_search", "endpoint": "/api/hospitals/nearby", "separate_component": true}`. A client may then ask the user for permission to use their location and call this endpoint as a separate action; the alert never waits for it and nothing here changes an emergency decision. The hospital search does not claim capacity, availability or an ambulance.
