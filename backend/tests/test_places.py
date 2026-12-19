"""Hospital locator tests. A fake HTTP session replaces OpenStreetMap: no network, nothing leaves the machine."""
import pytest
import requests

from backend.app.places import (Geocoder, GeocodeError, HospitalLocator, OverpassClient, OverpassError, asks_for_ambulance,
                              facility_kind, haversine_km, valid_coords)
from backend.app.places.facility import dedupe, maps_search_url, parse_element, rank
from backend.app.places.geo import blur, bearing_deg, compass
from backend.app.places.locator import build_query

ORIGIN = (12.9716, 77.5946)          # a public landmark in Bengaluru, not anybody's real position

ELEMENTS = [
    {"type": "node", "id": 1, "lat": 12.9720, "lon": 77.5950,
     "tags": {"amenity": "hospital", "name": "City General Hospital", "emergency": "yes", "phone": "+91 80 1234 5678",
              "opening_hours": "24/7", "addr:street": "MG Road", "addr:city": "Bengaluru", "addr:postcode": "560001"}},
    {"type": "way", "id": 2, "center": {"lat": 12.9722, "lon": 77.5951},          # the same hospital mapped a second time
     "tags": {"amenity": "hospital", "name": "City General Hospital", "website": "https://example.org"}},
    {"type": "way", "id": 3, "center": {"lat": 12.9740, "lon": 77.5960}, "tags": {"amenity": "hospital", "name": "Sunrise Eye Hospital"}},
    {"type": "node", "id": 4, "lat": 12.9750, "lon": 77.5990, "tags": {"amenity": "hospital", "name": "Metro Hospital", "emergency": "no"}},
    {"type": "node", "id": 5, "lat": 12.9730, "lon": 77.5960, "tags": {"amenity": "hospital"}},   # no name: useless, skipped
    {"type": "relation", "id": 6, "center": {"lat": 12.9900, "lon": 77.6100},
     "tags": {"healthcare": "hospital", "name": "Far Medical College Hospital", "emergency": "yes"}},
    {"type": "node", "id": 7, "tags": {"amenity": "hospital", "name": "No Position Hospital"}},    # no position: skipped
    {"type": "node", "id": 8, "lat": 12.9760, "lon": 77.5970, "tags": {"amenity": "hospital", "name": "Plain Nursing Home"}},
]


# ------------------------------------------------------------------ fakes
class FakeResp:
    def __init__(self, status=200, payload=None):
        self.status_code, self._payload = status, payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """Records every request; `script` is a list of responses or exceptions used in order (the last one repeats)."""
    def __init__(self, script):
        self.script, self.calls = list(script), []

    def _next(self):
        item = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(item, Exception):
            raise item
        return item

    def post(self, url, data=None, headers=None, timeout=None, json=None):
        self.calls.append({"method": "POST", "url": url, "data": data, "json": json, "headers": headers, "timeout": timeout})
        return self._next()

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"method": "GET", "url": url, "params": params, "headers": headers, "timeout": timeout})
        return self._next()


class FakeOverpass:
    def __init__(self, by_radius=None, error=None):
        self.by_radius, self.error, self.queries = by_radius or {}, error, []

    def run(self, query, budget_s=25.0):
        self.queries.append(query)
        if self.error:
            raise OverpassError(self.error)
        radius = int(query.split("around:")[1].split(",")[0])
        return self.by_radius.get(radius, ELEMENTS)


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def ok(elements):
    return FakeResp(200, {"elements": elements})


# ------------------------------------------------------------------ geometry
def test_haversine_bearing_and_compass():
    assert haversine_km(28.6139, 77.2090, 19.0760, 72.8777) == pytest.approx(1148, abs=10)    # Delhi to Mumbai
    assert haversine_km(*ORIGIN, *ORIGIN) == 0
    assert compass(bearing_deg(0.0, 0.0, 1.0, 0.0)) == "N" and compass(bearing_deg(0.0, 0.0, 0.0, 1.0)) == "E"
    assert compass(bearing_deg(10, 10, 9, 9)) == "SW" and compass(359) == "N" and compass(44) == "NE"


def test_coordinate_validation_and_blur():
    assert valid_coords(12.97, 77.59) and valid_coords("12.97", "77.59")
    assert not valid_coords(0, 0)                      # what failed location lookups usually return
    assert not any(valid_coords(*p) for p in [(91, 0), (0, 181), (None, 5), ("x", "y"), (float("nan"), 1), (float("inf"), 1)])
    assert blur(12.97164) == 12.972 and blur(77.59461) == 77.595


# ------------------------------------------------------------------ kinds
@pytest.mark.parametrize("text,kind", [
    ("nearest hospital", "hospital"), ("where is the ER", "hospital"), ("find a pharmacy near me", "pharmacy"),
    ("medical store nearby", "pharmacy"), ("I need a dentist", "dentist"), ("closest blood bank", "blood_bank"),
    ("diagnostic centre near me", "laboratory"), ("cardiologist nearby", "clinic"), ("a clinic please", "clinic"),
    ("need an ambulance", "hospital"), ("somewhere to go", "hospital")])
def test_facility_kind(text, kind):
    assert facility_kind(text) == kind


def test_ambulance_detection():
    assert asks_for_ambulance("I need an ambulance near me") and not asks_for_ambulance("nearest hospital")


# ------------------------------------------------------------------ parsing, de-duplication, ranking
def test_parse_element_reads_tags_and_computes_distance():
    f = parse_element(ELEMENTS[0], "hospital", ORIGIN)
    assert f.name == "City General Hospital" and f.address == "MG Road, Bengaluru, 560001"
    assert f.phone == "+91 80 1234 5678" and f.call_url == "tel:+918012345678"
    assert f.is_24_7 and f.emergency_dept is True and f.osm_url == "https://www.openstreetmap.org/node/1"
    assert 0.05 < f.distance_km < 0.1 and f.direction in {"NE", "E", "N"}
    assert f.directions_url == "https://www.google.com/maps/dir/?api=1&destination=12.972000,77.595000"


def test_parse_element_uses_way_centre_and_skips_unusable_records():
    assert parse_element(ELEMENTS[2], "hospital", ORIGIN).name == "Sunrise Eye Hospital"          # position from 'center'
    assert parse_element(ELEMENTS[4], "hospital", ORIGIN) is None                                  # unnamed
    assert parse_element(ELEMENTS[6], "hospital", ORIGIN) is None                                  # no position
    english = {"type": "node", "id": 9, "lat": 12.97, "lon": 77.59, "tags": {"name": "अस्पताल", "name:en": "Town Hospital"}}
    assert parse_element(english, "hospital", ORIGIN).name == "Town Hospital"
    assert parse_element(ELEMENTS[3], "hospital", ORIGIN).emergency_dept is False and parse_element(ELEMENTS[7], "hospital", ORIGIN).emergency_dept is None
    assert parse_element(ELEMENTS[7], "hospital", ORIGIN).call_url == ""


def test_the_same_hospital_mapped_twice_becomes_one_richer_record():
    parsed = [parse_element(e, "hospital", ORIGIN) for e in ELEMENTS[:2]]
    one = dedupe(parsed)
    assert len(one) == 1 and one[0].phone == "+91 80 1234 5678" and one[0].website == "https://example.org"
    assert one[0].emergency_dept is True and one[0].is_24_7


def test_ranking_by_distance_and_for_emergencies():
    facilities = dedupe([f for f in (parse_element(e, "hospital", ORIGIN) for e in ELEMENTS) if f])
    plain = [f.name for f in rank([*facilities], emergency=False)]
    assert plain[0] == "City General Hospital" and plain[-1] == "Far Medical College Hospital"
    urgent = [f.name for f in rank([*facilities], emergency=True)]
    assert urgent[0] == "City General Hospital"
    assert urgent.index("Far Medical College Hospital") < urgent.index("Metro Hospital")    # 'emergency=no' goes last
    assert urgent.index("Plain Nursing Home") < urgent.index("Sunrise Eye Hospital")        # an eye hospital cannot treat a heart attack


def test_an_emergency_department_outranks_a_slightly_nearer_plain_hospital_but_not_a_far_one():
    node = lambda i, lat, lon, **tags: parse_element({"type": "node", "id": i, "lat": lat, "lon": lon, "tags": tags}, "hospital", ORIGIN)
    near_plain = node(1, 12.9720, 77.5950, name="Near Plain Hospital")                       # 0.06 km away
    mid_er = node(2, 12.9816, 77.5996, name="Mid ER Hospital", emergency="yes")              # about 1.2 km away, has an emergency department
    far_er = node(3, 13.1000, 77.7500, name="Far ER Hospital", emergency="yes")              # about 22 km away
    assert near_plain.distance_km < 0.1 and 1.0 < mid_er.distance_km < 1.5 and far_er.distance_km > 20
    # the emergency department is worth about 2 km: it beats a plain hospital that is 1.2 km nearer...
    assert [f.name for f in rank([near_plain, mid_er, far_er], emergency=True)] == ["Mid ER Hospital", "Near Plain Hospital", "Far ER Hospital"]
    # ...but never a hospital that is 20 km nearer, and without an emergency the order is plain distance
    assert [f.name for f in rank([near_plain, mid_er, far_er], emergency=False)] == ["Near Plain Hospital", "Mid ER Hospital", "Far ER Hospital"]


def test_maps_search_links():
    assert maps_search_url("hospitals") == "https://www.google.com/maps/search/hospitals%20near%20me"
    assert maps_search_url("hospitals", 12.97164, 77.59461) == "https://www.google.com/maps/search/hospitals/@12.972,77.595,14z"


# ------------------------------------------------------------------ the locator
def test_query_contains_only_the_blurred_position():
    q = build_query("hospital", blur(12.97164), blur(77.59461), 3000)
    assert "12.972,77.595" in q and "12.9716" not in q and "77.5946" not in q
    assert 'nwr["amenity"="hospital"]' in q and 'nwr["healthcare"="hospital"]' in q and "out center tags" in q


def test_nearby_returns_ranked_deduplicated_facilities():
    fake = FakeOverpass()
    r = HospitalLocator(overpass=fake, geocoder=Geocoder(session=FakeSession([ok([])]))).nearby(*ORIGIN, limit=3)
    assert r.ok and r.kind == "hospital" and r.radius_m == 3000 and not r.cached and r.error == ""
    names = [f.name for f in r.facilities]
    assert names[0] == "City General Hospital" and len(names) == 3 and len(set(names)) == 3
    assert "Overpass" in r.source or "OpenStreetMap" in r.source
    assert r.fallback["maps_search"] == "https://www.google.com/maps/search/hospitals/@12.972,77.595,14z"
    assert len(fake.queries) == 1 and "12.9716" not in fake.queries[0]


def test_the_search_widens_only_while_there_are_too_few_results():
    sparse = [ELEMENTS[0]]
    fake = FakeOverpass(by_radius={3000: sparse, 8000: sparse, 20000: ELEMENTS})
    r = HospitalLocator(overpass=fake).nearby(*ORIGIN, limit=5)
    radii = [int(q.split("around:")[1].split(",")[0]) for q in fake.queries]
    assert radii == [3000, 8000, 20000] and r.radius_m == 20000 and len(r.facilities) == 5
    fake2 = FakeOverpass()                                                    # plenty of results at the first radius
    HospitalLocator(overpass=fake2).nearby(*ORIGIN)
    assert len(fake2.queries) == 1


def test_results_are_cached_in_memory_by_blurred_position_only():
    fake, clock = FakeOverpass(), Clock()
    loc = HospitalLocator(overpass=fake, cache_ttl_s=900, clock=clock)
    first = loc.nearby(12.9716, 77.5946)
    second = loc.nearby(12.9718, 77.5948)                                      # a few metres away: same blurred key
    assert len(fake.queries) == 1 and second.cached and not first.cached
    assert second.facilities[0].distance_km != first.facilities[0].distance_km       # distances still use the exact position
    assert loc._cache and all(k[2] == round(k[2], 3) and k[3] == round(k[3], 3) for k in loc._cache)   # key = (provider, kind, lat, lon, radius)
    clock.t = 901
    assert not loc.nearby(12.9716, 77.5946).cached and len(fake.queries) == 2         # expired
    loc.nearby(28.6139, 77.2090)
    assert len(fake.queries) == 3


def test_cache_is_bounded():
    loc = HospitalLocator(overpass=FakeOverpass(), cache_size=2)
    for lat in (12.0, 13.0, 14.0):
        loc.nearby(lat, 77.0)
    assert len(loc._cache) == 2


def test_failure_never_raises_and_still_gives_a_usable_link():
    r = HospitalLocator(overpass=FakeOverpass(error="overpass-api.de: ReadTimeout")).nearby(*ORIGIN, kind="pharmacy")
    assert not r.ok and r.facilities == [] and "ReadTimeout" in r.error
    assert r.fallback["maps_search"].startswith("https://www.google.com/maps/search/pharmacies")


def test_invalid_coordinates_make_no_request():
    fake = FakeOverpass()
    for bad in [(0, 0), (None, None), (200, 10), ("a", "b")]:
        r = HospitalLocator(overpass=fake).nearby(*bad)
        assert not r.ok and r.error == "invalid coordinates" and r.fallback["maps_search"].endswith("hospitals%20near%20me")
    assert fake.queries == []


def test_a_result_with_a_late_failure_keeps_what_was_found():
    class Flaky(FakeOverpass):
        def run(self, query, budget_s=25.0):
            self.queries.append(query)
            if len(self.queries) > 1:
                raise OverpassError("busy")
            return [ELEMENTS[0]]
    r = HospitalLocator(overpass=Flaky()).nearby(*ORIGIN, limit=5)
    assert r.ok and len(r.facilities) == 1 and r.error == "busy"


def test_the_time_budget_is_respected():
    fake = FakeOverpass()
    r = HospitalLocator(overpass=fake).nearby(*ORIGIN, budget_s=1.0)
    assert not r.ok and "time budget" in r.error and fake.queries == []


def test_unknown_kind_falls_back_to_hospital():
    fake = FakeOverpass()
    assert HospitalLocator(overpass=fake).nearby(*ORIGIN, kind="spaceship").kind == "hospital"


@pytest.mark.parametrize("kind,needle", [("pharmacy", '"amenity"="pharmacy"'), ("dentist", '"amenity"="dentist"'),
                                         ("clinic", '"amenity"="doctors"'), ("blood_bank", '"healthcare"="blood_donation"')])
def test_each_kind_asks_openstreetmap_for_the_right_tags(kind, needle):
    fake = FakeOverpass()
    HospitalLocator(overpass=fake).nearby(*ORIGIN, kind=kind)
    assert needle in fake.queries[0]


# ------------------------------------------------------------------ Overpass client
def client(script, **kw):
    s = FakeSession(script)
    return OverpassClient(endpoints=["https://a.example/api", "https://b.example/api", "https://c.example/api"], session=s, **kw), s


def test_overpass_sends_only_the_query_and_a_generic_client_name():
    c, s = client([ok([{"id": 1}])])
    assert c.run("QUERY") == [{"id": 1}]
    call = s.calls[0]
    assert call["data"] == {"data": "QUERY"} and call["headers"] == {"User-Agent": "healthcare-assistant-student-project/1.0"}
    assert "@" not in call["headers"]["User-Agent"]


def test_overpass_fails_over_between_mirrors_and_remembers_the_good_one():
    c, s = client([requests.exceptions.ReadTimeout(), FakeResp(429), ok([{"id": 7}])])
    assert c.run("Q") == [{"id": 7}] and [x["url"] for x in s.calls] == ["https://a.example/api", "https://b.example/api", "https://c.example/api"]
    s.script, s.calls = [ok([{"id": 8}])], []
    c.run("Q")
    assert s.calls[0]["url"] == "https://c.example/api"                         # starts with the mirror that worked


def test_overpass_treats_a_busy_server_and_garbage_as_failures():
    busy = FakeResp(200, {"elements": [], "remark": "runtime error: Query timed out in \"query\" at line 3"})
    c, _ = client([busy, FakeResp(200, None), ok([{"id": 1}])])
    assert c.run("Q") == [{"id": 1}]
    c2, _ = client([ok([])])
    assert c2.run("Q") == []                                                      # an honest empty answer is a valid answer


def test_overpass_gives_up_with_a_readable_error():
    c, _ = client([requests.exceptions.ConnectionError(), FakeResp(504), requests.exceptions.ReadTimeout()])
    with pytest.raises(OverpassError) as e:
        c.run("Q")
    assert "a.example: ConnectionError" in str(e.value) and "b.example: HTTP 504" in str(e.value)


def test_overpass_stops_when_the_time_budget_is_gone():
    clock = Clock()

    class Slow(FakeSession):
        def post(self, *a, **k):
            clock.t += 20
            return super().post(*a, **k)

    s = Slow([requests.exceptions.ReadTimeout()])
    c = OverpassClient(endpoints=["https://a.example", "https://b.example", "https://c.example"], session=s, clock=clock)
    with pytest.raises(OverpassError) as e:
        c.run("Q", budget_s=25)
    assert len(s.calls) == 2 and "time budget" in str(e.value)                    # third mirror never tried


# ------------------------------------------------------------------ geocoder
NOMINATIM = [{"lat": "12.9352", "lon": "77.6245", "display_name": "Koramangala, Bengaluru, Karnataka, India"}]


def geocoder(script, **kw):
    s = FakeSession(script)
    return Geocoder(session=s, min_interval_s=0, **kw), s


def test_geocode_place_name_pin_and_region_bias():
    g, s = geocoder([FakeResp(200, NOMINATIM)])
    p = g.search("Koramangala, Bengaluru", region="in")
    assert (p.lat, p.lon) == (12.9352, 77.6245) and "Koramangala" in p.name
    assert s.calls[0]["params"]["countrycodes"] == "in" and s.calls[0]["headers"]["User-Agent"].startswith("healthcare-assistant")
    g.search("560034")
    assert s.calls[-1]["params"]["q"] == "560034, India" and s.calls[-1]["params"]["countrycodes"] == "in"
    g.search("Leeds", region="ANY")
    assert "countrycodes" not in s.calls[-1]["params"]


def test_geocode_is_cached_and_rate_limited():
    slept, clock = [], Clock()
    s = FakeSession([FakeResp(200, NOMINATIM)])
    g = Geocoder(session=s, min_interval_s=1.1, clock=clock, sleep=lambda x: slept.append(x))
    g.search("Koramangala")
    g.search("koramangala")                      # same place: served from the cache, no request
    assert len(s.calls) == 1
    g.search("Indiranagar")
    assert len(s.calls) == 2 and slept and slept[-1] == pytest.approx(1.1)


def test_geocode_not_found_and_failures():
    g, _ = geocoder([FakeResp(200, [])])
    assert g.search("zzzzqqq") is None and g.search("") is None
    for script in ([requests.exceptions.ConnectionError()], [FakeResp(503)], [FakeResp(200, None)]):
        with pytest.raises(GeocodeError):
            geocoder(script)[0].search("somewhere")
    assert geocoder([FakeResp(200, [{"lat": "0", "lon": "0"}])])[0].search("null island") is None


def test_near_place_resolves_the_name_then_searches():
    g, s = geocoder([FakeResp(200, NOMINATIM)])
    fake = FakeOverpass()
    r = HospitalLocator(overpass=fake, geocoder=g).near_place("Koramangala", region="IN")
    assert r.ok and r.center["name"].startswith("Koramangala") and r.center["lat"] == 12.9352
    assert "12.935,77.625" in fake.queries[0] or "12.935,77.624" in fake.queries[0]


def test_near_place_failures_still_give_a_link():
    nf, _ = geocoder([FakeResp(200, [])])
    r = HospitalLocator(overpass=FakeOverpass(), geocoder=nf).near_place("zzzz")
    assert not r.ok and "could not find" in r.error and r.fallback["maps_search"].endswith("hospitals%20near%20me")
    down, _ = geocoder([requests.exceptions.ConnectionError()])
    r = HospitalLocator(overpass=FakeOverpass(), geocoder=down).near_place("Mysore")
    assert not r.ok and "place lookup failed" in r.error


# ------------------------------------------------------------------ Google Places (New) provider
# Shaped like the response documented for POST https://places.googleapis.com/v1/places:searchNearby (fictional places).
DAYS24 = [f"{d}: Open 24 hours" for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")]
GOOGLE_RESPONSE = {"places": [
    {"id": "g1", "displayName": {"text": "Lakeside Multispeciality Hospital", "languageCode": "en"},
     "formattedAddress": "12 Lake Road, Bengaluru, Karnataka 560001, India", "location": {"latitude": 12.9730, "longitude": 77.5960},
     "googleMapsUri": "https://maps.google.com/?cid=111", "businessStatus": "OPERATIONAL", "primaryType": "hospital",
     "types": ["hospital", "health", "point_of_interest", "establishment"],
     "nationalPhoneNumber": "080 1234 5678", "internationalPhoneNumber": "+91 80 1234 5678", "websiteUri": "https://lakeside.example",
     "regularOpeningHours": {"openNow": True, "weekdayDescriptions": DAYS24}, "currentOpeningHours": {"openNow": True},
     "rating": 4.3, "userRatingCount": 1520},
    {"id": "g2", "displayName": {"text": "Riverside Emergency and Trauma Centre", "languageCode": "en"},
     "formattedAddress": "4 River Street, Bengaluru", "location": {"latitude": 12.9800, "longitude": 77.6000}, "businessStatus": "OPERATIONAL",
     "regularOpeningHours": {"weekdayDescriptions": ["Monday: 9:00 AM - 5:00 PM"] * 7}, "currentOpeningHours": {"openNow": False}},
    {"id": "g3", "displayName": {"text": "Old Clinic (closed for good)"}, "location": {"latitude": 12.9720, "longitude": 77.5950},
     "businessStatus": "CLOSED_PERMANENTLY"},
    {"id": "g4", "displayName": {"text": "Place without a position"}},
    {"id": "g5", "location": {"latitude": 12.97, "longitude": 77.59}},                                  # no name
    {"id": "g6", "displayName": {"text": "Greenfield Eye Hospital"}, "location": {"latitude": 12.9740, "longitude": 77.5955}},
]}
KEY = "AIzaSyFAKE-KEY-FOR-TESTS-1234567890"


def google(script, **kw):
    s = FakeSession(script)
    from backend.app.places import GooglePlacesProvider
    return GooglePlacesProvider(KEY, session=s, **kw), s


def test_google_request_follows_the_documented_shape():
    p, s = google([FakeResp(200, GOOGLE_RESPONSE)])
    assert len(p.fetch("hospital", 12.972, 77.595, 8000, 10)) == 6
    call = s.calls[0]
    assert call["url"] == "https://places.googleapis.com/v1/places:searchNearby" and call["method"] == "POST"
    assert call["headers"]["X-Goog-Api-Key"] == KEY and call["headers"]["Content-Type"] == "application/json"
    mask = call["headers"]["X-Goog-FieldMask"]
    assert "places.displayName" in mask and "places.location" in mask and "places.nationalPhoneNumber" in mask and " " not in mask
    assert call["json"] == {"includedTypes": ["hospital"], "maxResultCount": 20, "rankPreference": "DISTANCE", "languageCode": "en",
                            "locationRestriction": {"circle": {"center": {"latitude": 12.972, "longitude": 77.595}, "radius": 8000.0}}}
    assert KEY not in call["url"] and call["data"] is None                       # the key travels only in a header


def test_google_contact_fields_can_be_left_out_to_use_the_cheaper_tier():
    p, s = google([FakeResp(200, GOOGLE_RESPONSE)], include_contact=False)
    p.fetch("hospital", 12.972, 77.595, 8000, 10)
    mask = s.calls[0]["headers"]["X-Goog-FieldMask"]
    assert "places.displayName" in mask and "PhoneNumber" not in mask and "regularOpeningHours" not in mask


@pytest.mark.parametrize("kind,types", [("pharmacy", ["pharmacy", "drugstore"]), ("clinic", ["doctor"]), ("dentist", ["dentist"]),
                                        ("laboratory", ["medical_lab"])])
def test_google_place_types_per_kind(kind, types):
    p, s = google([FakeResp(200, {"places": []})])
    p.fetch(kind, 12.972, 77.595, 3000, 10)
    assert s.calls[0]["json"]["includedTypes"] == types


def test_google_has_no_blood_bank_type_so_it_does_not_claim_to_support_it():
    p, _ = google([FakeResp(200, {})])
    assert not p.supports("blood_bank") and p.supports("hospital") and p.radii("hospital") == (8000, 50000)


def test_parse_google_places():
    from backend.app.places.facility import parse_place
    places = [parse_place(x, "hospital", ORIGIN) for x in GOOGLE_RESPONSE["places"]]
    assert [f.name if f else None for f in places] == ["Lakeside Multispeciality Hospital", "Riverside Emergency and Trauma Centre",
                                                       None, None, None, "Greenfield Eye Hospital"]    # closed / no position / no name: skipped
    a, b, _, _, _, c = places
    assert a.address.startswith("12 Lake Road") and a.phone == "080 1234 5678" and a.call_url == "tel:+918012345678"
    assert a.is_24_7 and a.opening_hours == "24/7" and a.open_now is True and a.rating == 4.3 and a.rating_count == 1520
    assert a.maps_url == "https://maps.google.com/?cid=111" and a.website == "https://lakeside.example" and a.emergency_dept is None
    assert not b.is_24_7 and b.open_now is False and b.emergency_dept is True and b.opening_hours.startswith("Monday: 9:00 AM")
    assert b.phone == "" and b.call_url == "" and b.rating is None
    d = a.to_dict()
    assert d["open_now"] is True and d["rating"] == 4.3 and d["maps_url"] == "https://maps.google.com/?cid=111"


def test_google_failures_are_explained_without_leaking_the_key():
    leaky = {"error": {"code": 400, "message": f"API key not valid: {KEY}. Please pass a valid API key.", "status": "INVALID_ARGUMENT"}}
    cases = [(FakeResp(400, leaky), "rejected the API key"), (FakeResp(403, {"error": {"status": "PERMISSION_DENIED", "message": "Places API (New) has not been used"}}), "not enabled"),
             (FakeResp(429, {"error": {"status": "RESOURCE_EXHAUSTED"}}), "quota"), (FakeResp(503), "temporarily unavailable"),
             (FakeResp(418, {"error": {"message": "teapot"}}), "teapot"), (FakeResp(200, None), "unreadable")]
    for resp, needle in cases:
        p, _ = google([resp])
        with pytest.raises(ProviderError) as e:
            p.fetch("hospital", 12.972, 77.595, 8000, 10)
        assert needle in str(e.value) and KEY not in str(e.value), (resp.status_code, str(e.value))
    for exc in (requests.exceptions.ConnectionError(f"failed for key {KEY}"), requests.exceptions.ReadTimeout()):
        p, _ = google([exc])
        with pytest.raises(ProviderError) as e:
            p.fetch("hospital", 12.972, 77.595, 8000, 10)
        assert str(e.value) in {"Google Places: ConnectionError", "Google Places: ReadTimeout"}


def test_the_api_key_never_shows_up_in_repr_or_in_the_locator_result():
    from backend.app.places import GooglePlacesProvider
    p, _ = google([FakeResp(200, GOOGLE_RESPONSE)])
    assert KEY not in repr(p) and KEY not in str(p) and "***" in repr(p)
    r = HospitalLocator(providers=[p]).nearby(*ORIGIN)
    assert KEY not in repr(r) and KEY not in str(r.to_dict())
    with pytest.raises(ValueError):
        GooglePlacesProvider("   ")


class FakeProvider:
    """Stands in for a provider so the locator's fallback and time-budget rules can be tested exactly."""
    def __init__(self, name, records=None, error=None, ttl=None, kinds=None):
        self.name, self.source, self.cache_ttl_s = name, f"{name} data", ttl
        self.records, self.error, self.kinds, self.calls = records if records is not None else ELEMENTS, error, kinds, []

    def supports(self, kind):
        return self.kinds is None or kind in self.kinds

    def radii(self, kind):
        return (3000,)

    def fetch(self, kind, lat, lon, radius_m, budget_s):
        self.calls.append({"kind": kind, "lat": lat, "lon": lon, "radius": radius_m, "budget": budget_s})
        if self.error:
            raise ProviderError(self.error)
        return self.records

    def parse(self, raw, kind, origin):
        return parse_element(raw, kind, origin)


from backend.app.places import ProviderError  # noqa: E402


def test_the_map_api_answers_first_and_is_not_cached():
    gp, s = google([FakeResp(200, GOOGLE_RESPONSE)])
    osm = FakeProvider("osm")
    loc = HospitalLocator(providers=[gp, osm])
    r = loc.nearby(*ORIGIN, limit=3)
    assert r.ok and r.provider == "google" and r.source == "Google Maps" and osm.calls == [] and r.notes == []
    assert r.facilities[0].name == "Lakeside Multispeciality Hospital" and all(f.provider == "google" for f in r.facilities)
    loc.nearby(*ORIGIN, limit=3)
    assert len(s.calls) == 2 and not loc._cache                                     # Google's terms: nothing kept


def test_when_the_map_api_fails_openstreetmap_takes_over():
    gp, _ = google([FakeResp(403, {"error": {"status": "PERMISSION_DENIED"}})])
    r = HospitalLocator(providers=[gp, FakeProvider("osm")]).nearby(*ORIGIN)
    assert r.ok and r.provider == "osm" and r.source == "osm data"
    assert len(r.notes) == 1 and r.notes[0].startswith("google: Google Places rejected the API key")
    assert r.facilities[0].provider == "osm"


def test_an_empty_answer_from_the_first_provider_also_falls_through():
    r = HospitalLocator(providers=[FakeProvider("google", records=[]), FakeProvider("osm")]).nearby(*ORIGIN)
    assert r.provider == "osm" and r.notes == ["google: no results"]
    none = HospitalLocator(providers=[FakeProvider("google", records=[]), FakeProvider("osm", records=[])]).nearby(*ORIGIN)
    assert none.ok and none.facilities == [] and none.provider == "osm"                # reached the services: simply nothing nearby


def test_when_every_provider_fails_the_error_says_why_and_a_link_remains():
    r = HospitalLocator(providers=[FakeProvider("google", error="quota exceeded"), FakeProvider("osm", error="502")]).nearby(*ORIGIN)
    assert not r.ok and r.error == "google: quota exceeded; osm: 502" and r.fallback["maps_search"].startswith("https://www.google.com/maps/search/hospitals")


def test_a_provider_that_does_not_support_the_kind_is_skipped():
    google_like, osm = FakeProvider("google", kinds={"hospital"}), FakeProvider("osm")
    r = HospitalLocator(providers=[google_like, osm]).nearby(*ORIGIN, kind="blood_bank")
    assert google_like.calls == [] and len(osm.calls) == 1 and r.provider == "osm"


def test_the_first_provider_cannot_use_up_the_whole_time_budget():
    first, second = FakeProvider("google", records=[]), FakeProvider("osm")
    HospitalLocator(providers=[first, second]).nearby(*ORIGIN, budget_s=20)
    assert first.calls[0]["budget"] == pytest.approx(12.0) and second.calls[0]["budget"] == pytest.approx(20.0, abs=0.5)
    only = FakeProvider("osm")
    HospitalLocator(providers=[only]).nearby(*ORIGIN, budget_s=20)
    assert only.calls[0]["budget"] == pytest.approx(20.0, abs=0.5)                      # the last provider may use everything left


def test_only_blurred_coordinates_reach_any_provider():
    p = FakeProvider("osm")
    HospitalLocator(providers=[p]).nearby(12.971634, 77.594612)
    assert (p.calls[0]["lat"], p.calls[0]["lon"]) == (12.972, 77.595)


def test_the_provider_chain_survives_the_old_constructor_style():
    loc = HospitalLocator(overpass=FakeOverpass())
    assert len(loc.providers) == 1 and loc.providers[0].name == "osm" and loc.nearby(*ORIGIN).ok


# ------------------------------------------------------------------ Nominatim point-of-interest provider (keyless backup)
DELHI = (28.5684, 77.2108)              # a public landmark in Delhi
# Shaped like real Nominatim "jsonv2" records with extratags and addressdetails (the Safdarjung one is trimmed from a live answer).
NOMINATIM_POI = [
    {"place_id": 1, "osm_type": "way", "osm_id": 454523330, "lat": "28.5673381", "lon": "77.2049728", "category": "amenity", "type": "hospital",
     "name": "Safdarjung Hospital", "address": {"road": "Aurobindo Marg", "suburb": "Kidwai Nagar", "city": "New Delhi", "postcode": "110029", "country": "India"},
     "extratags": {"phone": "+91 011 2616 5060", "website": "https://vmmc-sjh.mohfw.gov.in", "operator": "Government of India", "opening_hours": "24/7"}},
    {"osm_type": "node", "osm_id": 2, "lat": "28.5700", "lon": "77.2100", "category": "highway", "type": "bus_stop", "name": "Hospital", "extratags": {}},
    {"osm_type": "node", "osm_id": 3, "lat": "28.5690", "lon": "77.2110", "category": "amenity", "type": "hospital", "name": "AIIMS Emergency",
     "extratags": {"emergency": "yes"}},
    {"osm_type": "node", "osm_id": 4, "lat": "28.5600", "lon": "77.2000", "category": "amenity", "type": "clinic", "name": "Corner Clinic", "extratags": {}},
    {"osm_type": "node", "osm_id": 5, "category": "amenity", "type": "hospital", "name": "Record Without Coordinates"},
]


def nominatim(script, **kw):
    from backend.app.places import NominatimProvider
    s = FakeSession(script)
    return NominatimProvider(session=s, limiter=RateLimiterNoWait(), **kw), s


class RateLimiterNoWait:
    def __init__(self):
        self.calls = 0

    def wait(self):
        self.calls += 1


def test_nominatim_request_asks_for_a_bounded_box_around_the_blurred_position():
    import math
    p, s = nominatim([FakeResp(200, NOMINATIM_POI)])
    assert len(p.fetch("hospital", 28.568, 77.211, 3000, 10)) == 5
    call = s.calls[0]
    assert call["method"] == "GET" and call["url"] == "https://nominatim.openstreetmap.org/search"
    prm = call["params"]
    assert prm["q"] == "hospital" and prm["bounded"] == 1 and prm["format"] == "jsonv2" and prm["extratags"] == 1 and prm["limit"] == 40
    dlat, dlon = 3000 / 111320, 3000 / (111320 * math.cos(math.radians(28.568)))
    assert prm["viewbox"] == f"{77.211 - dlon:.4f},{28.568 + dlat:.4f},{77.211 + dlon:.4f},{28.568 - dlat:.4f}"   # west,north,east,south
    assert call["headers"] == {"User-Agent": "healthcare-assistant-student-project/1.0"} and p.limiter.calls == 1


def test_nominatim_records_are_filtered_and_parsed():
    p, _ = nominatim([FakeResp(200, NOMINATIM_POI)])
    parsed = [p.parse(r, "hospital", DELHI) for r in NOMINATIM_POI]
    assert [f.name if f else None for f in parsed] == ["Safdarjung Hospital", None, "AIIMS Emergency", None, None]   # bus stop, clinic, no position
    sj, _, er, _, _ = parsed
    assert sj.address == "Aurobindo Marg, Kidwai Nagar, New Delhi, 110029" and sj.phone == "+91 011 2616 5060" and sj.is_24_7
    assert sj.operator == "Government of India" and sj.website.startswith("https://vmmc") and sj.osm_url == "https://www.openstreetmap.org/way/454523330"
    assert er.emergency_dept is True and er.distance_km < sj.distance_km
    assert p.parse(NOMINATIM_POI[3], "clinic", DELHI).name == "Corner Clinic"                                         # right type for the other kind


def test_nominatim_failures_become_readable_provider_errors():
    for script, needle in (([FakeResp(429)], "HTTP 429"), ([requests.exceptions.ReadTimeout()], "ReadTimeout"), ([FakeResp(200, None)], "unreadable")):
        p, _ = nominatim(script)
        with pytest.raises(ProviderError) as e:
            p.fetch("hospital", 28.568, 77.211, 3000, 10)
        assert needle in str(e.value)
    p, _ = nominatim([FakeResp(200, {"not": "a list"})])
    assert p.fetch("hospital", 28.568, 77.211, 3000, 10) == []


def test_nominatim_supports_only_the_kinds_it_can_search_for():
    p, _ = nominatim([FakeResp(200, [])])
    assert [p.supports(k) for k in ("hospital", "clinic", "pharmacy", "dentist", "laboratory", "blood_bank")] == [True, True, True, True, False, False]


def test_the_place_lookup_and_the_poi_search_share_one_rate_limit():
    """Nominatim allows one request per second in total: a place lookup followed by a facility search must wait."""
    from backend.app.places import NominatimProvider, RateLimiter
    slept, clock = [], Clock()
    shared = RateLimiter(1.1, clock=clock, sleep=lambda x: slept.append(round(x, 2)))
    enough = [NOMINATIM_POI[0], NOMINATIM_POI[2], {"osm_type": "node", "osm_id": 9, "lat": "28.5650", "lon": "77.2150", "category": "amenity",
                                                    "type": "hospital", "name": "Third Hospital", "extratags": {}}]
    g = Geocoder(session=FakeSession([FakeResp(200, NOMINATIM)]), limiter=shared)
    p = NominatimProvider(session=FakeSession([FakeResp(200, enough)]), limiter=shared)
    loc = HospitalLocator(providers=[p], geocoder=g)
    r = loc.near_place("Koramangala", region="IN")
    assert slept == [1.1]                                                         # place lookup, then ONE facility search that had to wait
    assert r.ok and len(r.facilities) == 3 and r.provider == "nominatim"


def test_the_keyless_search_widens_when_it_finds_fewer_than_three_and_every_request_waits_its_turn():
    from backend.app.places import NominatimProvider, RateLimiter
    slept, clock = [], Clock()
    shared = RateLimiter(1.1, clock=clock, sleep=lambda x: slept.append(round(x, 2)))
    s = FakeSession([FakeResp(200, NOMINATIM_POI)])                               # only two usable hospitals: not enough
    provider = NominatimProvider(session=s, limiter=shared)
    radii = provider.radii("hospital")
    assert radii[0] == 1000 and radii == tuple(sorted(radii))                     # starts small (the 40-result cap), then widens
    r = HospitalLocator(providers=[provider]).nearby(*DELHI)
    assert len(s.calls) == len(radii) and r.radius_m == radii[-1] and len(r.facilities) == 2
    assert slept == [1.1] * (len(radii) - 1)                                      # the first needed no wait, every later one did


def test_the_full_chain_google_then_nominatim_then_overpass():
    from backend.app.places import GooglePlacesProvider
    down_google = GooglePlacesProvider(KEY, session=FakeSession([FakeResp(503)]))
    chain = [down_google, FakeProvider("nominatim", error="HTTP 429"), FakeProvider("osm")]
    r = HospitalLocator(providers=chain).nearby(*ORIGIN)
    assert r.ok and r.provider == "osm" and len(r.notes) == 2
    assert r.notes[0].startswith("google: Google Places is temporarily unavailable") and r.notes[1] == "nominatim: HTTP 429"
    r2 = HospitalLocator(providers=[down_google, FakeProvider("nominatim"), FakeProvider("osm")]).nearby(*ORIGIN)
    assert r2.provider == "nominatim" and len(r2.notes) == 1


def test_result_is_json_serialisable():
    import json
    r = HospitalLocator(overpass=FakeOverpass()).nearby(*ORIGIN)
    d = json.loads(json.dumps(r.to_dict()))
    assert d["facilities"][0]["name"] == "City General Hospital" and d["facilities"][0]["directions_url"].startswith("https://")


# ------------------------------------------------------------------ links from data sources reach the page: only http(s) may pass
@pytest.mark.parametrize("raw, expected", [
    ("https://example.org", "https://example.org"), ("HTTP://Example.org/a?b=1", "HTTP://Example.org/a?b=1"),
    ("www.hospital.org", "https://www.hospital.org"), ("hospital.org/contact", "https://hospital.org/contact"),
    ("javascript:alert(1)", ""), ("JaVaScRiPt:alert(1)", ""), ("data:text/html,<script>1</script>", ""), ("vbscript:x", ""),
    ("file:///c:/windows/win.ini", ""), ("ftp://files.example.org", ""), ("//evil.example", ""), ("https:///nohost", ""),
    ("https:nohost", ""), ("not a url", ""), ("http://a b.example", ""), ("", ""), (None, ""), ("https://" + "a" * 400 + ".org", "")])
def test_web_url_lets_only_http_links_through(raw, expected):
    from backend.app.places.facility import web_url
    assert web_url(raw) == expected


def test_a_hostile_website_tag_never_reaches_the_facility_record():
    el = {"type": "node", "id": 9, "lat": 12.9720, "lon": 77.5950,
          "tags": {"amenity": "hospital", "name": "Trap Hospital", "website": "javascript:alert(document.cookie)"}}
    f = parse_element(el, "hospital", ORIGIN)
    assert f.name == "Trap Hospital" and f.website == "" and f.to_dict()["website"] == ""
    el["tags"]["website"] = "www.trap.example"
    assert parse_element(el, "hospital", ORIGIN).website == "https://www.trap.example"


def test_a_hostile_google_link_is_dropped_too():
    from backend.app.places.facility import parse_place
    p = {"displayName": {"text": "Lakeside Hospital"}, "location": {"latitude": 12.97, "longitude": 77.59},
         "websiteUri": "javascript:1", "googleMapsUri": "data:text/html,x"}
    f = parse_place(p, "hospital", ORIGIN)
    assert f.name == "Lakeside Hospital" and f.website == "" and f.maps_url == ""
