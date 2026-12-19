> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 9: Hospital locator (map API + automatic location in emergencies)

Code: `hospital_locator/` (`locator.py`, `providers.py`, `facility.py`, `geocode.py`, `overpass.py`, `kinds.py`, `geo.py`, `ratelimit.py`),
wiring in `backend/app/services/assistant.py` and `backend/app/services/locator_factory.py`.
Tests: `python -m pytest hospital_locator backend` (fake HTTP sessions, no network). Live check: `python scripts/evaluate/eval_locator.py`.

```python
from backend.app.services import HealthAssistant
a = HealthAssistant()
r = a.respond("chest pain, I think it's a heart attack", region="IN", location={"lat": 12.9719, "lon": 77.5952})
r.text          # alert, first aid, then "Nearest hospitals (straight-line distance): ..." with directions links
r.facilities    # the same hospitals as data: name, distance_km, direction, address, phone, call_url, directions_url, ...
r.client_actions   # [] here; with no location: [{"type": "request_location", "reason": "emergency", ...}]
```

## "Automatic location in an emergency" - what that can and cannot mean

A website can never read a phone's or laptop's location silently: the browser always shows a one-time "Allow location?" prompt, and after the user taps
Allow (and "remember") later requests are instant. What the app can do, and what is built here:

1. The emergency alert and first-aid steps are returned **immediately and in full**, with or without a location.
2. If no location came with the message, the reply carries `client_actions: [{"type": "request_location", "reason": "emergency", "purpose":
   "nearest_hospitals", "high_accuracy": true, "timeout_ms": 8000}]`. The page (Phase 11) must act on it by itself, with no button: call
   `navigator.geolocation.getCurrentPosition(ok, fail, {enableHighAccuracy: true, timeout: 8000, maximumAge: 60000})`, then send the same message again with
   `location: {lat, lon}` (Phase 10 will accept it in the chat request) and show the hospitals that come back.
3. If the user typed a place ("chest pain, nearest hospital near koramangala") that place is used straight away; the browser is not asked.
4. If location is denied or unavailable, the reply still has the emergency number and a one-tap "hospitals near me" maps link (`fallback_links`).
5. Geolocation only works on HTTPS pages (or `localhost`): remember this for deployment (Phase 12).

Mental-health emergencies (suicidal thoughts, self-harm) deliberately do **not** trigger an automatic location request: the crisis line is what helps, and
asking for someone's location in that moment can feel invasive. The reply offers to look up the nearest emergency department if they tell us their city.
A message that mixes categories (for example an overdose with suicidal thoughts) does get the hospital search.

## Where the data comes from (a map API first, free OpenStreetMap as the backup)

| Order | Provider | Needs | Notes |
|---|---|---|---|
| 1 | **Google Places API (New)**, "Nearby Search" | `GOOGLE_MAPS_API_KEY` | Richest data for India: phone, open now, rating. Used only when a key is set |
| 2 | **OpenStreetMap via Nominatim** | nothing | About 1 s. Returns at most 40 places ranked by importance, so searches start in a small box (see below) |
| 3 | **OpenStreetMap via Overpass** | nothing | Most complete, but the free public servers are often down or overloaded |
| last | a "hospitals near me" Google Maps link | nothing | Always included, even if every lookup fails |

`MAPS_PROVIDER=auto` (default) picks the order above. A provider that fails or finds nothing hands over to the next; a provider that has a fallback behind
it may use at most 60% of the remaining time, so a slow one cannot starve the rest. An emergency lookup has a 12 s budget, then the user gets the link.

### Getting a Google key (optional, about 10 minutes, billing must be enabled)
1. Google Cloud console: create or pick a project, enable billing, and enable **Places API (New)** (the old "Places API" is a different product).
2. Create an API key and restrict it to *Places API (New)*. The key is used only on the server, never sent to the browser.
3. Put it in `.env` (never commit it, never paste it in chat): `GOOGLE_MAPS_API_KEY=your-key`. Then run `python scripts/evaluate/eval_locator.py` to test it live.
4. Cost: requests that include phone and opening hours bill at Google's "Enterprise" tier (1,000 free requests a month, then about $35 per 1,000, per Google's
   price list at the time of writing). `MAPS_INCLUDE_CONTACT=0` drops those fields and uses the cheaper "Pro" tier (5,000 free). One emergency lookup is one request.

## Privacy

- The position is **blurred to about 100 m** (3 decimals) before it is sent to any map service; distances are computed locally from the exact position.
- OpenStreetMap results are cached in memory for 15 minutes keyed by the blurred position; **Google results are not cached at all** (Google's terms do not allow it).
  Nothing is written to disk or logged, and the exact position is never echoed back in a reply.
- Requests carry only the query and a generic client name (`healthcare-assistant-student-project/1.0`), with no user id, email or message text.
- The Google key travels in a header, is hidden from `repr()` of the settings and the provider, and is stripped from error messages.
- Unusable locations (`0,0`, strings such as `"12.9,77.5"`, out-of-range numbers) are treated as "no location" and never searched.

## What was measured

**Live, against the real OpenStreetMap services** (5 famous hospitals in 5 cities, queried about 150 m away; only public landmark coordinates were sent):

| | |
|---|---|
| Overpass (3 public servers) | **0 of 5 queries answered**: HTTP 502 and timeouts on every attempt for the whole session. This is why Nominatim is in the chain |
| Nominatim POI search | **5 of 5 answered**, median **1.1 s** (max 1.2 s) |
| Expected famous hospital among the 5 nearest results | **4 of 5** (rank 1 in 3). Mumbai's KEM Hospital never appears: it is not among the 15 hospitals Nominatim returns within 1 km, so OpenStreetMap or Nominatim does not surface it |
| Data completeness of the 25 facilities returned | address 100%, phone 36%, opening hours 28%, emergency department known 24% (unknown 76%), open 24 hours 28% |
| Place name or PIN code to coordinates | 4 of 4 within 0.5 km of the right spot |

A design decision that real data forced: the first version searched a 3 km box and found the expected hospital in only **2 of 5** cities. Nominatim returns at
most 40 places ranked by importance, so in a dense city a wide box hits that cap and silently drops the nearest ones (a hospital 180 m away vanished from the
3 km search and led the 1 km search). Searches now start at 1 km (500 m for pharmacies and clinics) and widen only if fewer than three facilities are found.

**End to end, with the real assistant:** an emergency message with a shared location returned the alert, first aid and three real hospitals in 3.8 s; with no
location it returned instantly with the `request_location` action; "find a pharmacy near koramangala" (lower case) returned five real pharmacies in 2.5 s.

**Verified only against documentation, not live (no key was available):** the Google Places provider. Its request and response handling follows Google's
published Nearby Search (New) reference, with fixtures shaped like it, and the parts the documentation did not spell out (the error-body format, where
`openNow` sits) are parsed defensively. Run `python scripts/evaluate/eval_locator.py` after adding a key; expect to adjust small details. The Overpass provider's real-data
behaviour is also untested because its servers were down; its parsing is covered by fixtures.

## Ranking

Nearest first (straight-line distance). In an emergency a hospital that OpenStreetMap marks as having an emergency department gets a 2 km head start, 24-hour
hospitals 0.7 km, hospitals marked "no emergency" go last, and specialist hospitals (eye, dental, maternity, cancer, ...) are pushed down by 3 km, so an eye
hospital is not offered for a heart attack. Duplicate map entries for one hospital (a point and a building outline) are merged.

## Rules for the frontend (Phase 11)

- Show the data source next to the list (`location_source`): "Google Maps" or "OpenStreetMap contributors". Both providers require attribution.
- **Do not put Google Places results on an OpenStreetMap/Leaflet map:** Google's terms only allow its places data on a Google map. With the Google provider
  show a list with the directions links, or use the Google Maps JavaScript API for the map. With the OpenStreetMap providers a Leaflet map is fine.
- Distances are straight-line; say so (the reply text already does), and never promise opening hours: they come from volunteers or business owners.

## Limitations (state these in the report)

- The keyless backup depends on volunteer-edited data and free public servers with no guarantee of availability. Coverage varies: one of five famous hospitals was missing.
- Straight-line distance, not drive time. No traffic, no road network.
- OpenStreetMap rarely says whether a hospital has an emergency department (unknown for 76% of results), so the emergency ranking is a hint, not a guarantee.
  The assistant never claims a hospital will accept a patient.
- Only hospitals, clinics, pharmacies, dentists (and labs and blood banks through Overpass) are supported; no ambulance dispatch: for an ambulance the reply gives the national number.
- Phone numbers are shown as OpenStreetMap or Google store them and may be wrong or outdated.
- The Google provider has not been run against the live service yet.
