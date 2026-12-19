"""Phase 8 tests: hospital discovery (backend/app/hospitals) and the hospital endpoints.

WHAT PASSING MEANS. The tests use a small database of FICTIONAL hospitals built in a temporary folder (the real dataset and the real database are never modified), and show that the code validates
positions, measures distance correctly, finds, filters and sorts as its rules say, never invents a phone number, specialty, service or distance, and keeps the hospital finder separate from emergency
detection. A few tests also read the real database (skipped if it has not been built) to check that it matches the Phase 2 file. They do NOT show that any real hospital's data is correct: the source
data is unverified, and nothing here measures that.
"""
from __future__ import annotations

import ast
import json
import logging
import math
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api import hospital_routes
from backend.app.core.config import Settings
from backend.app.hospitals import hospital_store
from backend.app.hospitals.distance_service import InvalidCoordinates, bounding_box, calculate_distance, distance_or_none
from backend.app.hospitals.hospital_search import (MAX_RADIUS_KM, SearchError, find_nearby_hospitals, get_hospital_details, hospital_result, parse_filters, search_hospitals, validate_limit,
                                                   validate_radius)
from backend.app.hospitals.hospital_store import DEFAULT_DB, DEFAULT_SOURCE, HospitalDataUnavailable, HospitalStore, build_database, normalise_row, read_cleaned_hospitals, sha256_of
from backend.app.hospitals.location_service import Coordinates, HospitalRequestError, LocationError, normalize_pincode, resolve_location, validate_coordinates, within_dataset_coverage
from backend.app.hospitals.navigation import call_url, directions_url, map_url, website_url
from backend.app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
HERE = (12.9716, 77.5946)                        # example coordinates (central Bengaluru): used only as a point on the map
KM = 1 / 111.19                                  # degrees of latitude per km


def row(hid, name, dlat_km=0.0, dlon_km=0.0, **kw) -> dict:
    """A CSV-shaped row (all text) for a fictional hospital placed dlat_km north and dlon_km east of HERE."""
    lat = HERE[0] + dlat_km * KM
    lon = HERE[1] + dlon_km * KM / math.cos(math.radians(HERE[0]))
    base = {"hospital_id": hid, "hospital_name": name, "hospital_type": "Unknown", "address": "", "city": "", "state": "Karnataka", "latitude": f"{lat:.6f}", "longitude": f"{lon:.6f}", "phone": "",
            "specialties": "[]", "source": "Test source", "source_url": f"https://example.org/{hid}", "verification_status": "unverified", "source_license": "test", "district": "", "pincode": "",
            "phones_all": "[]", "hospital_type_basis": "not stated", "specialties_status": "unknown", "facility_class": "", "facility_level": "", "locality_type": "", "emergency_service_in_source": "",
            "opening_hours": "", "website": "", "source_check_date": "", "source_last_edit": "", "location_status": "valid", "quality_flags": "[]", "also_found_in": "", "possible_duplicate_group": "",
            "needs_manual_review": "False"}
    base.update(kw)
    return base


ROWS = [
    row("t-001", "Alpha Test Hospital", 1.0, 0.0, hospital_type="Government", phone="+918000000001", emergency_service_in_source="yes", specialties='["cardiology", "general"]', specialties_status="listed_in_source",
        pincode="560001", city="Bengaluru", district="Bengaluru Urban", website="www.alpha.example.org", opening_hours="Mo-Su 00:00-24:00", facility_level="District Hospital"),
    row("t-002", "Bravo Test Hospital", 0.0, 3.0, hospital_type="Private", pincode="560001", district="Bengaluru Urban"),
    row("t-003", "Charlie Test Clinic", -8.0, 0.0, hospital_type="Unknown", emergency_service_in_source="no", specialties='["dentistry"]', specialties_status="listed_in_source", pincode="560002"),
    row("t-004", "Delta Test Hospital", 0.0, -20.0, hospital_type="Government", state="Karnataka", specialties='["general"]', specialties_status="listed_in_source"),
    row("t-005", "Echo Test Hospital", 40.0, 0.0, hospital_type="Private", state="Tamil Nadu"),
    row("t-006", "Foxtrot Test Hospital (no position)", 0.0, 0.0, latitude="", longitude="", location_status="missing", state="Karnataka", pincode="560001"),
    row("t-007", "Golf Test Hospital", 2.0, 0.0, possible_duplicate_group="pd-test-1", source="Source One", quality_flags='["possible_duplicate"]', needs_manual_review="True"),
    row("t-008", "Golf Test Hospital Annex", 2.05, 0.0, possible_duplicate_group="pd-test-1", source="Source Two", quality_flags='["possible_duplicate"]', needs_manual_review="True"),
    row("t-009", "Hotel 100% Test_Hospital", 5.0, 0.0, hospital_type="Government", specialties='["multi_speciality", "neurology"]', specialties_status="listed_in_source", emergency_service_in_source="yes"),
    row("t-010", "India Test Hospital", 0.0, 49.0, hospital_type="Other", specialties='["oncology"]', specialties_status="listed_in_source"),
]


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    path = tmp_path_factory.mktemp("hospitals") / "test.sqlite"
    report = build_database((normalise_row(r) for r in ROWS), path, {"file": "fictional test rows"})
    assert report["loaded"] == 10 and report["with_coordinates"] == 9
    return HospitalStore(path)


def ids(result):
    return [h["hospital_id"] for h in result["hospitals"]]


# ============================================================================================ 1-3. coordinates
def test_valid_coordinates_are_accepted_and_their_numbers_are_hidden_from_repr():
    c = validate_coordinates(12.9716, 77.5946)
    assert (c.latitude, c.longitude, c.source, c.approximate) == (12.9716, 77.5946, "coordinates", False)
    assert validate_coordinates(28, 77).latitude == 28.0 and validate_coordinates(-90, 180).longitude == 180.0           # whole numbers and the extremes are real
    assert "12.97" not in repr(c) and "77.59" not in repr(c) and "12.97" not in str(c)                                    # a stray log line or traceback cannot print the position


@pytest.mark.parametrize("lat", [90.0001, -90.5, 1000, "12.9", "12.9,77.5", None, True, False, float("nan"), float("inf"), [12.9], {"v": 1}])
def test_an_invalid_latitude_is_rejected(lat):
    with pytest.raises(LocationError) as e:
        validate_coordinates(lat, 77.5)
    assert e.value.code in ("invalid_latitude", "missing_location") and str(lat) not in e.value.message


@pytest.mark.parametrize("lon", [180.0001, -181, 500, "77.5", None, True, float("nan"), float("-inf"), [77.5]])
def test_an_invalid_longitude_is_rejected(lon):
    with pytest.raises(LocationError) as e:
        validate_coordinates(12.9, lon)
    assert e.value.code in ("invalid_longitude", "missing_location")


def test_null_island_is_not_a_position_and_a_pin_code_can_stand_in_for_one(store):
    with pytest.raises(LocationError) as e:
        validate_coordinates(0, 0)
    assert e.value.code == "invalid_coordinates"
    c = resolve_location(pincode="560001", store=store)                                                               # two fictional hospitals with this PIN have coordinates
    assert c.source == "pincode_centroid" and c.approximate is True and 12.9 < c.latitude < 13.1
    with pytest.raises(LocationError) as e2:
        resolve_location(pincode="999999", store=store)
    assert e2.value.code == "pincode_not_found"
    for bad in ("56001", "0560001", "abcdef", 560001.5, True, None):
        if bad is None:
            continue
        with pytest.raises(LocationError):
            normalize_pincode(bad)
    with pytest.raises(LocationError) as e3:
        resolve_location(latitude=12.9, longitude=77.5, pincode="560001", store=store)
    assert e3.value.code == "ambiguous_location"
    assert within_dataset_coverage(Coordinates(12.97, 77.59)) and not within_dataset_coverage(Coordinates(51.5, -0.12))


# ============================================================================================ 4-5, 7. nearby search, radius, sorting
def test_a_nearby_search_returns_the_documented_structure(store):
    r = find_nearby_hospitals(*HERE, radius_km=10, limit=20, store=store)
    assert r["success"] is True and r["search_radius_km"] == 10 and r["total_results"] == len(r["hospitals"]) == r["returned"] and r["truncated"] is False and r["distance_type"] == "straight_line"
    h = r["hospitals"][0]
    for key in ("hospital_id", "name", "distance_km", "hospital_type", "address", "phone", "emergency_services", "verification_status", "latitude", "longitude", "directions_url", "source", "source_url",
                "specialties", "direction", "possible_duplicates", "call_url", "emergency_services_verified"):
        assert key in h
    assert h["hospital_id"] == "t-001" and h["hospital_type"] == "Government" and h["verification_status"] == "unverified" and h["source"] == "Test source"
    assert any("straight-line" in n for n in r["notes"]) and any("not mean it can treat your problem" in n for n in r["notes"]) and any("UNVERIFIED" in n for n in r["notes"])


@pytest.mark.parametrize("radius,expected", [(0.5, []), (1.5, ["t-001"]), (5, ["t-001", "t-007", "t-002"]), (10, ["t-001", "t-007", "t-002", "t-009", "t-003"]), (25, None), (50, None)])
def test_radius_filtering(store, radius, expected):
    r = find_nearby_hospitals(*HERE, radius_km=radius, limit=100, store=store)
    got = ids(r)
    if expected is not None:
        assert got == expected
    for h in r["hospitals"]:
        assert h["distance_km"] <= radius + 0.01                                                                       # rounded to 2 decimals
    assert find_nearby_hospitals(*HERE, radius_km=25, limit=100, store=store)["total_results"] >= 6
    assert "t-005" not in ids(find_nearby_hospitals(*HERE, radius_km=25, limit=100, store=store))
    assert "t-005" in ids(find_nearby_hospitals(*HERE, radius_km=50, limit=100, store=store))


def test_results_are_sorted_by_distance_and_the_limit_keeps_the_nearest(store):
    r = find_nearby_hospitals(*HERE, radius_km=50, limit=100, store=store)
    d = [h["distance_km"] for h in r["hospitals"]]
    assert d == sorted(d) and ids(r)[0] == "t-001"
    top2 = find_nearby_hospitals(*HERE, radius_km=50, limit=2, store=store)
    assert ids(top2) == ids(r)[:2] and top2["total_results"] == r["total_results"] and top2["truncated"] is True and top2["returned"] == 2
    # the order does not depend on the order the database returned the rows in: ties are broken by id
    same = find_nearby_hospitals(*HERE, radius_km=50, limit=100, store=store)
    assert ids(same) == ids(r)


def test_the_distance_in_a_result_is_the_haversine_distance_and_the_direction_is_right(store):
    r = find_nearby_hospitals(*HERE, radius_km=10, limit=100, store=store)
    by = {h["hospital_id"]: h for h in r["hospitals"]}
    assert by["t-001"]["distance_km"] == pytest.approx(1.0, abs=0.02) and by["t-001"]["direction"] == "N"
    assert by["t-002"]["distance_km"] == pytest.approx(3.0, abs=0.03) and by["t-002"]["direction"] == "E"
    assert by["t-003"]["distance_km"] == pytest.approx(8.0, abs=0.05) and by["t-003"]["direction"] == "S"
    for h in r["hospitals"]:
        assert h["distance_km"] == round(calculate_distance(*HERE, h["latitude"], h["longitude"]), 2)


# ============================================================================================ 6. distance calculation
def _law_of_cosines(lat1, lon1, lat2, lon2, radius=6371.0088):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    return radius * math.acos(min(1.0, math.sin(p1) * math.sin(p2) + math.cos(p1) * math.cos(p2) * math.cos(dl)))


@pytest.mark.parametrize("a,b,expected_km", [((28.6139, 77.2090), (19.0760, 72.8777), 1148), ((12.9716, 77.5946), (13.0827, 80.2707), 290), ((51.5074, -0.1278), (48.8566, 2.3522), 344),
                                             ((0.0, 0.0001), (0.0, 1.0001), 111.19), ((90, 10), (-90, 170), 20015)])
def test_distance_matches_known_coordinate_pairs(a, b, expected_km):
    d = calculate_distance(*a, *b)
    assert d == pytest.approx(expected_km, rel=0.01)                                                                  # published great-circle distances, within 1%
    assert d == pytest.approx(calculate_distance(*b, *a))                                                              # symmetric
    if abs(a[0]) < 89:
        assert d == pytest.approx(_law_of_cosines(*a, *b), rel=1e-6)                                                  # an independent formula agrees


def test_distance_of_a_point_to_itself_is_zero_and_invalid_input_is_refused():
    assert calculate_distance(12.9, 77.5, 12.9, 77.5) == 0.0
    for bad in ((91, 0, 1, 1), (1, 1, 1, 181), ("1", 1, 1, 1), (None, 1, 1, 1), (float("nan"), 1, 1, 1), (True, 1, 1, 1), (0, 0, 1, 1), (1, 1, 0, 0)):
        with pytest.raises(InvalidCoordinates):
            calculate_distance(*bad)
        assert distance_or_none(*bad) is None


def test_the_bounding_box_always_contains_the_search_circle():
    for lat, lon, r in [(12.97, 77.59, 10), (12.97, 77.59, 100), (35.0, 76.0, 50), (-33.9, 151.2, 25), (89.5, 10, 30), (0.5, 179.9, 40)]:
        lo_lat, hi_lat, lo_lon, hi_lon = bounding_box(lat, lon, r)
        for bearing in range(0, 360, 15):                                                                              # points exactly r km away in every direction
            br = math.radians(bearing)
            dlat = math.degrees(math.asin(math.sin(math.radians(lat)) * math.cos(r / 6371.0088) + math.cos(math.radians(lat)) * math.sin(r / 6371.0088) * math.cos(br)))
            dlon = math.degrees(math.atan2(math.sin(br) * math.sin(r / 6371.0088) * math.cos(math.radians(lat)), math.cos(r / 6371.0088) - math.sin(math.radians(lat)) * math.sin(math.radians(dlat))))
            plon = (lon + dlon + 540) % 360 - 180
            assert lo_lat - 1e-9 <= dlat <= hi_lat + 1e-9 and (lo_lon - 1e-9 <= plon <= hi_lon + 1e-9), (lat, lon, r, bearing)


# ============================================================================================ 8. missing coordinates, 9. duplicates
def test_a_hospital_without_usable_coordinates_never_appears_in_a_distance_result_but_can_still_be_found_otherwise(store):
    everywhere = find_nearby_hospitals(*HERE, radius_km=100, limit=100, store=store)
    assert "t-006" not in ids(everywhere) and everywhere["total_results"] == 8                                          # 9 with coordinates, minus the duplicate collapsed below
    rec = store.get("t-006")
    assert rec is not None and rec["latitude"] is None and rec["longitude"] is None and rec["location_status"] == "missing"
    assert distance_or_none(*HERE, rec["latitude"], rec["longitude"]) is None
    assert "t-006" in [h["hospital_id"] for h in search_hospitals(parse_filters(pincode="560001"), store=store)["hospitals"]]
    assert hospital_result(rec)["directions_url"] is None                                                               # no coordinates, no directions link
    # coordinates that are in the CSV but flagged invalid are not used either
    flagged = normalise_row(row("t-x", "Flagged", location_status="outside_india", latitude="48.0", longitude="2.0"))
    assert flagged["latitude"] is None and flagged["longitude"] is None


def test_duplicate_records_are_collapsed_to_the_nearest_and_still_listed_under_it(store):
    r = find_nearby_hospitals(*HERE, radius_km=10, limit=100, store=store)
    assert ids(r).count("t-007") == 1 and "t-008" not in ids(r) and len(set(ids(r))) == len(ids(r))
    golf = next(h for h in r["hospitals"] if h["hospital_id"] == "t-007")
    assert [d["hospital_id"] for d in golf["possible_duplicates"]] == ["t-008"] and golf["possible_duplicates"][0]["source"] == "Source Two" and golf["needs_manual_review"] is True
    assert any("possible duplicates" in n for n in r["notes"])
    raw = find_nearby_hospitals(*HERE, radius_km=10, limit=100, collapse_duplicates=False, store=store)
    assert {"t-007", "t-008"} <= set(ids(raw)) and raw["total_results"] == r["total_results"] + 1 and all(h["possible_duplicates"] == [] for h in raw["hospitals"])


# ============================================================================================ 10-11. never invent
def test_a_missing_phone_stays_missing_and_no_call_link_is_made(store):
    r = find_nearby_hospitals(*HERE, radius_km=10, limit=100, store=store)
    by = {h["hospital_id"]: h for h in r["hospitals"]}
    assert by["t-002"]["phone"] is None and by["t-002"]["call_url"] is None
    assert by["t-001"]["phone"] == "+918000000001" and by["t-001"]["call_url"] == "tel:+918000000001"
    assert "phone" not in json.dumps([h for h in r["hospitals"] if h["phone"] is None and h["call_url"]])


def test_unknown_emergency_service_stays_unknown_and_nothing_is_marked_verified(store):
    r = find_nearby_hospitals(*HERE, radius_km=50, limit=100, store=store)
    by = {h["hospital_id"]: h for h in r["hospitals"]}
    assert by["t-002"]["emergency_services"] == "unknown" and by["t-001"]["emergency_services"] == "yes_per_source" and by["t-003"]["emergency_services"] == "no_per_source"
    assert all(h["emergency_services_verified"] is False and h["verification_status"] == "unverified" for h in r["hospitals"])
    assert by["t-007"]["specialties"] == [] and by["t-007"]["specialties_status"] == "unknown" and by["t-007"]["hospital_type"] == "Unknown" and by["t-007"]["emergency_services"] == "unknown"
    assert "false" not in json.dumps({k: by["t-007"][k] for k in ("emergency_services", "specialties_status", "hospital_type")}).lower()
    with pytest.raises(sqlite_error()):
        build_database([{**normalise_row(row("bad", "Bad")), "emergency_services": "no"}], Path(store.path).with_name("bad.sqlite"))                # only the three allowed values can be stored


def sqlite_error():
    import sqlite3
    return sqlite3.IntegrityError


# ============================================================================================ filters
def test_filters_use_only_what_the_source_recorded(store):
    def run(**kw):
        return ids(find_nearby_hospitals(*HERE, radius_km=100, limit=100, filters=parse_filters(**kw), store=store))
    assert set(run(hospital_type="government")) == {"t-001", "t-004", "t-009"} and set(run(hospital_type="Private")) == {"t-002", "t-005"} and run(hospital_type="unknown")[:1] == ["t-007"]
    assert set(run(emergency_services="yes")) == {"t-001", "t-009"} == set(run(emergency_services="yes_per_source"))
    assert set(run(emergency_services="no")) == {"t-003"}
    assert set(run(emergency_services="unknown")) == {"t-002", "t-004", "t-005", "t-007", "t-010"}                      # unknown is its own value: not merged into "no"
    assert set(run(specialty="CARDIOLOGY")) == {"t-001"} and run(specialty="cardio") == []                              # exact value, case-insensitive; not a guess
    assert set(run(category="general")) == {"t-001", "t-004"} and set(run(category="specialty")) == {"t-001", "t-003", "t-009", "t-010"}
    assert run(verified_only=True) == []                                                                                # nothing in the data is verified
    assert set(run(state="tamil nadu")) == {"t-005"} and set(run(district="bengaluru urban")) == {"t-001", "t-002"} and run(city="Bengaluru") == ["t-001"]
    assert set(run(facility_level="district hospital")) == {"t-001"} and set(run(pincode="560002")) == {"t-003"}
    assert set(run(q="annex")) == {"t-008"} and set(run(q="100%")) == {"t-009"} and set(run(q="test_hos")) == {"t-009"}      # % and _ in the text are literal, not wildcards
    assert set(run(hospital_type="government", category="specialty")) == {"t-001", "t-009"}                                  # filters combine


def test_a_hospital_that_lists_no_specialty_is_not_called_lacking_it(store):
    r = find_nearby_hospitals(*HERE, radius_km=10, limit=100, filters=parse_filters(specialty="cardiology"), store=store)
    assert ids(r) == ["t-001"] and any("does not mean it lacks it" in n for n in r["notes"])
    full = find_nearby_hospitals(*HERE, radius_km=10, limit=100, store=store)
    assert {"t-002", "t-003"} <= set(ids(full)) and next(h for h in full["hospitals"] if h["hospital_id"] == "t-002")["specialties_status"] == "unknown"
    v = find_nearby_hospitals(*HERE, radius_km=10, filters=parse_filters(verified_only=True), store=store)
    assert v["total_results"] == 0 and any("No record in this data has been verified" in n for n in v["notes"])


@pytest.mark.parametrize("kw,code", [({"hospital_type": "casino"}, "invalid_hospital_type"), ({"category": "x"}, "invalid_category"), ({"emergency_services": "maybe"}, "invalid_emergency_services"),
                                     ({"verified_only": "yes"}, "invalid_verified_only"), ({"state": 5}, "invalid_state"), ({"q": "x" * 101}, "invalid_q"), ({"pincode": "12"}, "invalid_pincode")])
def test_invalid_filters_are_rejected_with_a_specific_code(kw, code):
    with pytest.raises(HospitalRequestError) as e:
        parse_filters(**kw)
    assert e.value.code == code


# ============================================================================================ 12-13. details and empty results
def test_hospital_detail_lookup(store):
    d = get_hospital_details("t-001", store=store)["hospital"]
    assert d["name"] == "Alpha Test Hospital" and d["phone"] == "+918000000001" and d["website"] == "https://www.alpha.example.org" and d["opening_hours"] == "Mo-Su 00:00-24:00"
    assert d["opening_hours_note"] and "not verified" in d["opening_hours_note"] and d["map_url"].startswith("https://www.openstreetmap.org/") and d["source_license"] == "test" and d["facility_level"] == "District Hospital"
    assert d["directions_url"] and d["possible_duplicates"] == [] and any("UNVERIFIED" in n for n in d["notes"])
    g = get_hospital_details("t-007", store=store)["hospital"]
    assert [s["hospital_id"] for s in g["possible_duplicates"]] == ["t-008"]
    assert get_hospital_details("does-not-exist", store=store) is None
    for bad in ("", "../etc/passwd", "a b", "x" * 81, None, 5, "t-001'; DROP TABLE hospitals;--"):
        assert get_hospital_details(bad, store=store) is None
    assert store.count() == 10


def test_an_empty_result_is_a_normal_answer_with_a_hint(store):
    r = find_nearby_hospitals(28.6139, 77.2090, radius_km=5, limit=10, store=store)                                      # Delhi: nothing in the fictional data
    assert r["success"] is True and r["total_results"] == 0 and r["hospitals"] == [] and r["truncated"] is False
    assert any("No hospital in this data is within the search radius" in n and "10 km" in n for n in r["notes"])
    assert find_nearby_hospitals(28.6139, 77.2090, radius_km=100, store=store)["notes"][-1].endswith("The data may simply not cover this area.")
    paris = find_nearby_hospitals(48.85, 2.35, radius_km=10, store=store)
    assert any("outside the area the hospital data covers" in n for n in paris["notes"])
    assert search_hospitals(parse_filters(state="Nowhere"), store=store)["hospitals"] == []


# ============================================================================================ 14. radius and limit
@pytest.mark.parametrize("radius", [0, -1, -0.001, MAX_RADIUS_KM + 0.1, 1000, "10", None, True, False, float("nan"), float("inf"), [10]])
def test_an_invalid_radius_is_rejected(store, radius):
    with pytest.raises(SearchError) as e:
        find_nearby_hospitals(*HERE, radius_km=radius, store=store)
    assert e.value.code == "invalid_radius"


@pytest.mark.parametrize("limit", [0, -5, 101, 2.5, "20", None, True])
def test_an_invalid_limit_is_rejected(store, limit):
    with pytest.raises(SearchError) as e:
        find_nearby_hospitals(*HERE, limit=limit, store=store)
    assert e.value.code == "invalid_limit"
    assert validate_radius(0.1) == 0.1 and validate_radius(100) == 100.0 and validate_limit(1) == 1 and validate_limit(100) == 100
    for suggested in (5, 10, 25, 50):
        assert find_nearby_hospitals(*HERE, radius_km=suggested, store=store)["search_radius_km"] == suggested


# ============================================================================================ 15. directions and links
def test_directions_url_uses_the_hospitals_coordinates_and_never_the_users():
    assert directions_url(12.968155, 77.595042) == "https://www.google.com/maps/dir/?api=1&destination=12.968155,77.595042"
    assert directions_url(None, 77.5) is None and directions_url(91, 0) is None and directions_url(0, 0) is None and directions_url("12.9", 77.5) is None and directions_url(float("nan"), 1) is None
    assert map_url(12.968155, 77.595042).startswith("https://www.openstreetmap.org/?mlat=12.968155&mlon=77.595042") and map_url(None, None) is None
    assert call_url("+918022277979") == "tel:+918022277979" and call_url("+91 80 2227 7979; +91 80 1111 2222") == "tel:+918022277979" and call_url("") is None and call_url(None) is None and call_url("12") is None
    assert website_url("www.hospital.org") == "https://www.hospital.org" and website_url("javascript:alert(1)") is None and website_url(None) is None


def test_every_result_link_points_at_the_hospital_and_the_user_position_appears_nowhere(store):
    here = (12.345678, 77.654321)
    r = find_nearby_hospitals(*here, radius_km=100, limit=100, store=store)
    assert r["hospitals"]
    for h in r["hospitals"]:
        assert h["directions_url"] == f"https://www.google.com/maps/dir/?api=1&destination={h['latitude']:.6f},{h['longitude']:.6f}"
    blob = json.dumps(r)
    assert "12.345678" not in blob and "77.654321" not in blob and "origin=" not in blob


# ============================================================================================ database, source and unavailable data
def test_a_missing_or_foreign_database_is_reported_not_guessed(tmp_path):
    missing = HospitalStore(tmp_path / "nope.sqlite")
    assert missing.available() is False
    with pytest.raises(HospitalDataUnavailable):
        find_nearby_hospitals(*HERE, store=missing)
    junk = tmp_path / "junk.sqlite"
    junk.write_bytes(b"this is not a database" * 50)
    with pytest.raises(HospitalDataUnavailable):
        find_nearby_hospitals(*HERE, store=HospitalStore(junk))


def test_the_database_keeps_the_original_source_identifiers_and_never_turns_unknown_into_false(store):
    rec = store.get("t-002")
    assert rec["hospital_id"] == "t-002" and rec["source_url"] == "https://example.org/t-002" and rec["verification_status"] == "unverified"
    assert rec["phone"] is None and rec["city"] is None and rec["address"] is None and rec["website"] is None and rec["opening_hours"] is None and rec["specialties"] == []
    assert normalise_row(row("t-q", "Q", emergency_service_in_source=""))["emergency_services"] == "unknown"
    assert normalise_row(row("t-q", "Q", emergency_service_in_source="YES"))["emergency_services"] == "yes_per_source"
    assert normalise_row(row("t-q", "Q"))["verification_status"] == "unverified" and normalise_row(row("t-q", "Q", verification_status=""))["verification_status"] == "unverified"


def test_building_skips_records_without_an_id_or_name_and_repeated_ids(tmp_path):
    recs = [normalise_row(row("a", "A")), normalise_row(row("a", "A again")), normalise_row(row("", "No id")), {**normalise_row(row("b", "B")), "name": None}]
    rep = build_database(recs, tmp_path / "x.sqlite")
    assert rep["loaded"] == 1 and rep["skipped_repeated_id"] == 1 and rep["skipped_no_id_or_name"] == 2
    assert not list(tmp_path.glob("*.building"))


@pytest.fixture(scope="module")
def real_store():
    s = HospitalStore(DEFAULT_DB)
    if not s.available() or not DEFAULT_SOURCE.is_file():
        pytest.skip("the hospital database has not been built (python -m backend.app.hospitals.build_hospital_db)")
    return s


def test_the_real_database_matches_the_phase_2_file(real_store):
    meta = real_store.meta()
    assert real_store.count() == int(meta["records"]) == sum(1 for _ in read_cleaned_hospitals())
    src = json.loads(meta["source"])
    assert src["sha256"] == sha256_of(DEFAULT_SOURCE)                                                                   # the Phase 2 file was not changed after the database was built from it
    assert real_store.facet_counts("verification_status") == {"unverified": real_store.count()}
    assert set(real_store.facet_counts("emergency_services")) <= {"unknown", "yes_per_source", "no_per_source"}
    assert int(meta["records_with_coordinates"]) == 63550                                                                # the Phase 2 validation report's count of valid coordinates


def test_a_real_search_is_sorted_within_the_radius_and_every_record_comes_from_the_file(real_store):
    r = find_nearby_hospitals(*HERE, radius_km=10, limit=50, store=real_store)
    assert r["total_results"] > 20
    d = [h["distance_km"] for h in r["hospitals"]]
    assert d == sorted(d) and d[-1] <= 10.01 and len({h["hospital_id"] for h in r["hospitals"]}) == len(d)
    for h in r["hospitals"][:20]:
        assert re.match(r"^(osm-(node|way|relation)-\d+|kgl-[a-z]+-\d+)$", h["hospital_id"]) and h["source_url"].startswith("http")
        assert h["distance_km"] == round(calculate_distance(*HERE, h["latitude"], h["longitude"]), 2)


# ============================================================================================ the API
def make_client(store, rate=0):
    app = create_app(settings=Settings(warmup=False, rate_limit_per_min=rate), probe_ollama=False)
    return TestClient(app)


@pytest.fixture()
def client(store, monkeypatch):
    monkeypatch.setattr(hospital_routes, "get_store", lambda: store)
    return make_client(store)


def test_the_nearby_endpoint_returns_the_documented_shape(client):
    r = client.post("/api/hospitals/nearby", json={"latitude": HERE[0], "longitude": HERE[1], "radius_km": 10, "limit": 20})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    b = r.json()
    assert b["success"] is True and b["search_radius_km"] == 10 and b["total_results"] == len(b["hospitals"]) == 5
    h = b["hospitals"][0]
    assert (h["hospital_id"], h["name"], h["emergency_services"], h["verification_status"]) == ("t-001", "Alpha Test Hospital", "yes_per_source", "unverified") and h["distance_km"] == pytest.approx(1.0, abs=0.02)
    defaults = client.post("/api/hospitals/nearby", json={"latitude": HERE[0], "longitude": HERE[1]}).json()
    assert defaults["search_radius_km"] == 10 and defaults["limit"] == 20


def test_the_endpoint_accepts_a_pin_code_and_filters(client):
    b = client.post("/api/hospitals/nearby", json={"pincode": "560001", "radius_km": 5, "hospital_type": "Government"}).json()
    assert b["success"] is True and b["location_source"] == "pincode_centroid" and b["location_approximate"] is True and all(h["hospital_type"] == "Government" for h in b["hospitals"])
    assert b["filters_applied"] == {"hospital_type": "government"}


class FakeGeocoder:
    """Stands in for the place-name service: no network. `answers` maps the typed text to a GeoPlace, None (not found) or an exception."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def search(self, place, region="ANY"):
        self.calls.append((place, region))
        answer = self.answers.get(place)
        if isinstance(answer, Exception):
            raise answer
        return answer


def with_geocoder(client, answers):
    client.app.state.geocoder = FakeGeocoder(answers)
    return client.app.state.geocoder


def test_a_typed_place_is_looked_up_and_then_searched_like_a_position(client):
    from backend.app.places.geocode import GeoPlace
    geo = with_geocoder(client, {"Koramangala, Bengaluru": GeoPlace(HERE[0], HERE[1], "Koramangala, Bengaluru, Bangalore Urban, Karnataka, 560034, India")})
    b = client.post("/api/hospitals/nearby", json={"location_text": "  Koramangala,   Bengaluru ", "radius_km": 10}).json()
    assert geo.calls == [("Koramangala, Bengaluru", "IN")]                           # extra spaces are tidied; the search is limited to India
    assert b["success"] is True and b["total_results"] == len(b["hospitals"]) == 5 and b["hospitals"][0]["hospital_id"] == "t-001"
    assert b["location_name"] == "Koramangala, Bengaluru, Bangalore Urban" and b["location_approximate"] is False


@pytest.mark.parametrize("typed", ["560001", " 560 001 "])
def test_a_typed_pin_code_needs_no_outside_service(client, typed):
    geo = with_geocoder(client, {})
    b = client.post("/api/hospitals/nearby", json={"location_text": typed, "radius_km": 5}).json()
    assert geo.calls == [] and b["success"] is True and b["location_source"] == "pincode_centroid" and "location_name" not in b


def test_a_place_that_does_not_exist_is_a_clear_422(client):
    with_geocoder(client, {"Nowhereville": None})
    r = client.post("/api/hospitals/nearby", json={"location_text": "Nowhereville"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "place_not_found" and "PIN code" in r.json()["error"]["message"]


def test_when_the_place_service_is_down_the_answer_says_so_and_offers_the_pin_code(client):
    import requests

    from backend.app.places.geocode import GeocodeError
    with_geocoder(client, {"Pune": GeocodeError("ConnectionError")})
    r = client.post("/api/hospitals/nearby", json={"location_text": "Pune"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "place_search_unavailable" and "PIN code" in r.json()["error"]["message"]
    assert "ConnectionError" not in r.text and requests.__name__ not in r.text


@pytest.mark.parametrize("body,code", [({"location_text": "Pune", "latitude": 12.9, "longitude": 77.5}, "send_one_location"), ({"location_text": "Pune", "pincode": "560001"}, "send_one_location"),
                                       ({"location_text": 12345}, "invalid_location_text"), ({"location_text": "x"}, "invalid_location_text"), ({"location_text": "a" * 121}, "invalid_location_text"),
                                       ({"location_text": "bad\x00text"}, "invalid_location_text")])
def test_a_typed_location_must_be_text_and_the_only_location_sent(client, body, code):
    geo = with_geocoder(client, {})
    r = client.post("/api/hospitals/nearby", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == code and geo.calls == []


def test_the_typed_text_is_never_logged(client, caplog):
    from backend.app.places.geocode import GeoPlace
    with_geocoder(client, {"my secret street 77": GeoPlace(HERE[0], HERE[1], "A Road, B Town, C State")})
    with caplog.at_level("DEBUG"):
        client.post("/api/hospitals/nearby", json={"location_text": "my secret street 77"})
    assert "secret street" not in caplog.text and "A Road" not in caplog.text


@pytest.mark.parametrize("body,code", [({"latitude": 95, "longitude": 77}, "invalid_latitude"), ({"latitude": 12, "longitude": 190}, "invalid_longitude"), ({"latitude": "12.9", "longitude": 77.5}, "invalid_latitude"),
                                       ({"latitude": 0, "longitude": 0}, "invalid_coordinates"), ({"latitude": 12.9}, "missing_location"), ({}, "missing_location"),
                                       ({"latitude": 12.9, "longitude": 77.5, "radius_km": 0}, "invalid_radius"), ({"latitude": 12.9, "longitude": 77.5, "radius_km": 500}, "invalid_radius"),
                                       ({"latitude": 12.9, "longitude": 77.5, "limit": 0}, "invalid_limit"), ({"pincode": "12"}, "invalid_pincode"), ({"pincode": "999999"}, "pincode_not_found"),
                                       ({"latitude": 12.9, "longitude": 77.5, "pincode": "560001"}, "ambiguous_location"), ({"latitude": 12.9, "longitude": 77.5, "hospital_type": "casino"}, "invalid_hospital_type"),
                                       ({"latitude": 12.9, "longitude": 77.5, "collapse_duplicates": "yes"}, "invalid_collapse_duplicates")])
def test_the_nearby_endpoint_rejects_bad_requests_with_a_clear_code(client, body, code):
    r = client.post("/api/hospitals/nearby", json=body)
    assert r.status_code == 422 and r.json()["success"] is False and r.json()["error"]["code"] == code and r.json()["error"]["message"]


def test_unknown_fields_and_the_wrong_method_are_refused(client):
    assert client.post("/api/hospitals/nearby", json={"latitude": 12.9, "longitude": 77.5, "bogus": 1}).status_code == 422
    assert client.get("/api/hospitals/nearby", params={"latitude": 12.9, "longitude": 77.5}).status_code == 405


def test_the_existing_request_shape_on_the_same_url_still_reaches_the_live_locator(client, monkeypatch):
    seen = []
    monkeypatch.setattr(hospital_routes, "places_nearby", lambda body, request: (seen.append(body.model_dump()), {"facilities": [], "ok": True})[1])
    here = {"lat": 12.9719, "lon": 77.5952}
    assert client.post("/api/hospitals/nearby", json={"location": here, "kind": "pharmacy", "limit": 2}).json() == {"facilities": [], "ok": True}
    assert client.post("/api/hospitals/nearby", json={"place": "Koramangala"}).status_code == 200
    assert [s["place"] for s in seen] == [None, "Koramangala"] and seen[0]["kind"] == "pharmacy" and seen[0]["location"]["lat"] == 12.9719
    assert client.post("/api/hospitals/nearby", json={"place": "Pune", "location": here}).status_code == 422                 # still refused, exactly as before


def test_the_search_endpoint_filters_and_pages(client):
    b = client.get("/api/hospitals/search", params={"state": "Karnataka", "hospital_type": "government"}).json()
    assert b["success"] is True and {h["hospital_id"] for h in b["hospitals"]} == {"t-001", "t-004", "t-009"} and b["total_results"] == 3 and all("distance_km" not in h for h in b["hospitals"])
    page = client.get("/api/hospitals/search", params={"state": "Karnataka", "limit": 2, "offset": 2}).json()
    assert page["returned"] == 2 and page["total_results"] == 9 and page["offset"] == 2
    assert client.get("/api/hospitals/search", params={"city": "Bengaluru"}).json()["notes"][-1].startswith("The city field is recorded for only a small share")
    assert client.get("/api/hospitals/search", params={"verified_only": "true"}).json()["total_results"] == 0
    assert client.get("/api/hospitals/search", params={"emergency_services": "unknown"}).json()["total_results"] == 7
    for params, code in (({"hospital_type": "casino"}, "invalid_hospital_type"), ({"limit": 0}, "invalid_limit"), ({"limit": 101}, "invalid_limit"), ({"offset": -1}, "invalid_offset"), ({"pincode": "1"}, "invalid_pincode")):
        r = client.get("/api/hospitals/search", params=params)
        assert r.status_code == 422 and r.json()["error"]["code"] == code
    assert client.get("/api/hospitals/search", params={"q": "x" * 101}).status_code == 422


def test_the_detail_endpoint(client):
    r = client.get("/api/hospitals/t-001")
    assert r.status_code == 200 and r.json()["hospital"]["name"] == "Alpha Test Hospital" and r.json()["hospital"]["source_license"] == "test"
    assert client.get("/api/hospitals/missing-id").status_code == 404 and client.get("/api/hospitals/bad id with spaces").status_code == 404
    assert client.get("/api/hospitals/search").status_code == 200                                                         # "search" is a route, not a hospital id


def test_the_endpoints_answer_503_with_a_safe_message_when_the_database_is_missing(tmp_path, monkeypatch):
    gone = HospitalStore(tmp_path / "nope.sqlite")
    monkeypatch.setattr(hospital_routes, "get_store", lambda: gone)
    c = make_client(gone)
    for r in (c.post("/api/hospitals/nearby", json={"latitude": 12.9, "longitude": 77.5}), c.get("/api/hospitals/search"), c.get("/api/hospitals/anything")):
        assert r.status_code == 503 and r.json()["error"]["code"] == "hospital_data_unavailable" and "112" in r.json()["error"]["message"]
        assert str(tmp_path) not in r.text and "sqlite" not in r.text.lower()


def test_the_rate_limit_applies_to_the_hospital_database_endpoints(client, store, monkeypatch):
    c = make_client(store, rate=2)
    for _ in range(2):
        assert c.post("/api/hospitals/nearby", json={"latitude": 12.9, "longitude": 77.5}).status_code == 200
    r = c.post("/api/hospitals/nearby", json={"latitude": 12.9, "longitude": 77.5})
    assert r.status_code == 429 and "Retry-After" in r.headers


def test_the_position_is_neither_logged_nor_echoed_nor_stored(client, store, caplog):
    secret = {"latitude": 12.987654, "longitude": 77.123456}
    with caplog.at_level(logging.DEBUG):
        r = client.post("/api/hospitals/nearby", json={**secret, "radius_km": 10})
        bad = client.post("/api/hospitals/nearby", json={"latitude": 12.987654, "longitude": "77.123456"})
        client.post("/api/hospitals/nearby", json={"pincode": "560001"})
    for blob in (r.text, bad.text, caplog.text):
        assert "12.987654" not in blob and "77.123456" not in blob
    assert "560001" not in caplog.text
    import sqlite3
    con = sqlite3.connect(store.path)
    tables = {t[0] for t in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not any("session" in t or "search" in t or "history" in t or "location" in t for t in tables)               # nothing about searches is ever written
    con.close()


# ============================================================================================ separation from the emergency engine
def _imports(path: Path) -> set[str]:
    out = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom):
            out.add(("." * n.level) + (n.module or ""))
        elif isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
    return out


def test_the_hospital_finder_is_independent_of_the_emergency_nlp_ml_rag_and_assistant_packages_and_they_of_it():
    for p in (ROOT / "backend" / "app" / "hospitals").glob("*.py"):
        for imp in _imports(p):
            assert not any(part in imp.split(".") for part in ("emergency", "nlp", "ml", "rag", "assistant", "llm")), f"{p.name} imports {imp}"
    for pkg in ("emergency", "ml", "nlp", "rag", "assistant", "llm"):
        for p in (ROOT / "backend" / "app" / pkg).rglob("*.py"):
            assert not any("hospitals" in i.split(".") or i.endswith("hospital_routes") for i in _imports(p)), p


def test_an_emergency_reply_does_not_wait_for_or_depend_on_the_hospital_database(monkeypatch):
    from backend.app.assistant import AssistantOrchestrator
    from backend.app.emergency.emergency_detector import detect_emergency
    monkeypatch.setattr(hospital_store, "get_store", lambda *a, **k: (_ for _ in ()).throw(AssertionError("the hospital database was touched by an emergency reply")))
    o = AssistantOrchestrator(emergency=detect_emergency)
    r = o.process_message("I have severe chest pain", "s")
    assert r["status"] == "emergency" and r["emergency_detected"] is True and "112" in r["response"]
    assert r["next_step"]["endpoint"] == "/api/hospitals/nearby" and r["next_step"]["separate_component"] is True
    assert "ambulance has been" not in r["response"].lower() and "dispatched" not in r["response"].lower()


def test_hospital_results_never_claim_capacity_availability_or_an_ambulance(store):
    r = find_nearby_hospitals(*HERE, radius_km=50, limit=100, store=store)
    blob = json.dumps(r["hospitals"]).lower()                                                                            # the records; the notes DENY these claims in words, which is the point
    for claim in ("open now", "accepting patients", "beds available", "ambulance dispatched", "ambulance has been", "confirmed emergency", "is open", "available now"):
        assert claim not in blob
    assert any("no ambulance is called from here" in n for n in r["notes"]) and any("accepting patients are not verified" in n for n in r["notes"])


def test_no_secret_or_key_is_hardcoded_in_the_hospital_files():
    files = list((ROOT / "backend" / "app" / "hospitals").glob("*.py")) + [ROOT / "backend" / "app" / "api" / "hospital_routes.py"]
    for p in files:
        assert not re.search(r"sk-[A-Za-z0-9_-]{16,}|api[_-]?key\s*=\s*[\"'][^\"']+[\"']|AIza[0-9A-Za-z_-]{20,}", p.read_text(encoding="utf-8"), re.I), p
