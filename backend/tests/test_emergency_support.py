"""Phase 11 tests: emergency assistance and ambulance information (backend/app/emergency_support) and its endpoints.

WHAT PASSING MEANS. Every hospital and ambulance provider below is FICTIONAL and lives in a temporary database; the real databases and the real emergency contact file are never written
(contact-file tests write NEW temporary files, one per case, because the Phase 3 loader caches by file time). The tests show that the module reads the Phase 3 verified contacts without changing them, answers
emergencies from local data before anything optional, never claims that an ambulance was or can be dispatched, booked or tracked, never invents a provider, number or availability, labels hospital emergency
information as unverified, and stays apart from the emergency engine. They do NOT show that any listed hospital or number will work for a person in an emergency.
"""
from __future__ import annotations

import ast
import copy
import json
import logging
import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app.assistant import AssistantOrchestrator
from backend.app.core.config import Settings
from backend.app.emergency import emergency_responses as er
from backend.app.emergency.emergency_detector import detect_emergency
from backend.app.emergency_support import ambulance_service, assistance_service
from backend.app.emergency_support.ambulance_import import AmbulanceImporter, ImportRejected, main as ambulance_main
from backend.app.emergency_support.ambulance_service import LIVE_INTEGRATIONS, get_ambulance_status, list_ambulance_providers
from backend.app.emergency_support.ambulance_store import AmbulanceDataUnavailable, AmbulanceStore, init_database as init_ambulance
from backend.app.emergency_support.assistance_service import build_assistance, nearby_emergency_hospitals
from backend.app.emergency_support.verification import format_timestamp
from backend.app.emergency_support.emergency_contacts_service import call_line, derive_scope, get_emergency_contacts
from backend.app.hospitals.hospital_store import HospitalDataUnavailable, HospitalStore, build_database, normalise_row
from backend.app.hospitals.location_service import HospitalRequestError
from backend.app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
REAL_CONTACTS = ROOT / "backend" / "app" / "emergency" / "emergency_contacts.json"
HERE = (12.9716, 77.5946)                         # example coordinates, used only as a point on the map
KM = 1 / 111.19
NOW = datetime.now(timezone.utc)


def iso(dt):
    return format_timestamp(dt)


def row(hid, name, dlat_km=0.0, dlon_km=0.0, **kw) -> dict:
    lat = HERE[0] + dlat_km * KM
    lon = HERE[1] + dlon_km * KM / math.cos(math.radians(HERE[0]))
    base = {"hospital_id": hid, "hospital_name": name, "hospital_type": "Unknown", "state": "Karnataka", "latitude": f"{lat:.6f}", "longitude": f"{lon:.6f}", "specialties": "[]", "source": "Test source",
            "source_url": f"https://example.org/{hid}", "verification_status": "unverified", "source_license": "test", "location_status": "valid", "emergency_service_in_source": "", "quality_flags": "[]",
            "needs_manual_review": "False", "possible_duplicate_group": ""}
    base.update(kw)
    return base


ROWS = [
    row("e-001", "Alpha Test Hospital", 1.0, 0.0, hospital_type="Government", phone="+918000000001", address="1 Test Road", emergency_service_in_source="yes", pincode="560001"),
    row("e-002", "Bravo Test Hospital", 0.0, 2.0, pincode="560001"),                                                    # no phone, emergency unknown
    row("e-003", "Charlie Test Hospital", -3.0, 0.0, emergency_service_in_source="no"),
    row("e-004", "Delta Test Hospital (no position)", latitude="", longitude="", location_status="missing"),
    row("e-005", "Echo Test Hospital", 40.0, 0.0),
]


def contacts_file(tmp_path: Path, contacts: list[dict], **extra) -> Path:
    """A NEW contact file for each call (the Phase 3 loader caches by path and file time, so a file is never rewritten)."""
    doc = {"region": "Testland", "last_checked": "2026-11-19", "contacts": contacts, "fallback_text": "Call your local emergency number now.", **extra}
    p = tmp_path / f"contacts-{uuid.uuid4().hex}.json"
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def good(number="112", **kw) -> dict:
    c = {"id": f"t-{number}", "number": number, "label": "National emergency number (test)", "short_label": "national emergency number", "display": True, "verification_status": "verified_official_source",
         "verified_on": "2026-11-19", "official_sources": [{"organisation": "Test Authority", "title": "Test page", "url": "https://example.gov/page", "supports": "x"}], "caveat": "Test caveat."}
    c.update(kw)
    return c


@pytest.fixture()
def world(tmp_path, monkeypatch):
    hospitals = tmp_path / "hospitals.sqlite"
    build_database((normalise_row(r) for r in ROWS), hospitals)
    amb = AmbulanceStore(tmp_path / "ambulance.sqlite")
    init_ambulance(amb.path)
    monkeypatch.setenv("HOSPITAL_DB_PATH", str(hospitals))
    monkeypatch.setenv("AMBULANCE_DB_PATH", str(amb.path))
    app = create_app(settings=Settings(warmup=False, rate_limit_per_min=0), probe_ollama=False)
    return SimpleNamespace(tmp=tmp_path, hospitals=HospitalStore(hospitals), hospitals_path=hospitals, amb=amb, client=TestClient(app), app=app)


def walk(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


FALSE_CLAIM = re.compile(r"(?:ambulance|help|unit|vehicle)[^.]{0,40}\b(?:has been|have been|is being|was|will be)\s+(?:dispatched|sent|booked|requested|called|on its way|arriving)|"
                         r"\bon (?:its|the) way\b|\bwill arrive\b|\barriv(?:es|ing) in\b|\bbooking (?:confirmed|id)\b|\bdispatch(?:ed)? (?:confirmed|successful)\b|\byour ambulance\b|\bETA\b", re.I)
SAFETY_CLAIM = re.compile(r"\byou(?:'re| are) (?:safe|fine|ok|okay)\b|\bthere (?:is|was) no emergency\b|\bnothing to worry\b|\bthis is not an emergency\b|\bsafest hospital\b|\bmost suitable hospital\b", re.I)
TRACKING_KEYS = {"eta", "eta_minutes", "vehicle", "vehicle_id", "driver", "driver_name", "tracking_id", "tracking_url", "booking_id", "dispatch_id", "ambulance_position", "live_location"}


# ============================================================================================ emergency contacts
def test_the_real_contacts_are_read_from_the_phase_3_file_with_their_sources_and_caveats(world):
    c = get_emergency_contacts()
    assert c["region"] == "India" and c["has_verified_contact"] is True and c["not_displayed_count"] == 0 and c["warnings"] == []
    by = {x["number"]: x for x in c["contacts"]}
    assert set(by) == {"112", "108"}
    assert by["112"]["scope"] == "national" and by["108"]["scope"] == "state_dependent"
    assert by["112"]["tel_url"] == "tel:112" and by["108"]["tel_url"] == "tel:108"
    for x in c["contacts"]:
        assert x["verification_status"] == "verified_official_source" and x["verified_on"] == "2026-11-19" and x["caveat"]
        assert x["official_sources"] and all(s["url"].startswith("https://") and s["organisation"] and s["title"] for s in x["official_sources"])
    assert "does not run in every state" not in by["108"]["caveat"] and "not all" in by["108"]["caveat"]
    assert c["numbers_work_everywhere"] is False and any("may not work in every location" in n for n in c["notes"]) and any("No call is placed until you press call yourself" in n for n in c["notes"])
    r = world.client.get("/api/emergency/contacts")
    assert r.status_code == 200 and r.json()["success"] is True and r.json()["contacts"] == c["contacts"] and r.headers["cache-control"] == "no-store"
    assert call_line(c) == "Call 112 (national emergency number) or 108 (ambulance, where the service runs in your state)."


def test_the_contact_file_is_never_written_or_changed_by_this_module():
    before = REAL_CONTACTS.read_bytes()
    get_emergency_contacts()
    assistance_service.build_assistance(detect_emergency("I have severe chest pain"))
    assert REAL_CONTACTS.read_bytes() == before
    svc = (ROOT / "backend" / "app" / "emergency_support" / "emergency_contacts_service.py").read_text(encoding="utf-8")
    assert "write_text" not in svc and "write_bytes" not in svc and not re.search(r"open\([^)]*,\s*[\"'][wa]", svc)                 # the contacts service has no way to write a file



def test_numbers_come_from_the_file_only_nothing_is_added_in_code(tmp_path):
    only_999 = contacts_file(tmp_path, [good("999")])
    c = get_emergency_contacts(only_999)
    assert [x["number"] for x in c["contacts"]] == ["999"] and "112" not in json.dumps(c) and "108" not in json.dumps(c)
    assert call_line(c) == "Call 999 (national emergency number)."
    two = get_emergency_contacts(contacts_file(tmp_path, [good("112"), good("108", label="Ambulance service (state-run in many states)", short_label="ambulance, where the service runs in your state", caveat="Exists in many states but not all.")]))
    assert {x["number"]: x["scope"] for x in two["contacts"]} == {"112": "national", "108": "state_dependent"}
    assert derive_scope("Helpline", "helpline", "") == "unspecified"


def test_missing_emergency_contact_information_shows_no_number_and_a_warning(tmp_path, monkeypatch):
    for case in (tmp_path / "does-not-exist.json", contacts_file(tmp_path, []), None):
        if case is None:
            case = tmp_path / f"broken-{uuid.uuid4().hex}.json"
            case.write_text("{not json", encoding="utf-8")
        c = get_emergency_contacts(case)
        assert c["contacts"] == [] and c["has_verified_contact"] is False and c["fallback_text"] == "Call your local emergency number now." and any("No verified emergency number is configured" in w for w in c["warnings"])
        assert call_line(c) == "Call your local emergency number now." and not re.search(r"\d", json.dumps(c["contacts"]))
        instr = assistance_service.emergency_instructions(c)
        assert instr[0].startswith("Call your local emergency number now.") and not re.search(r"\b(112|108|911|999)\b", " ".join(instr))
    monkeypatch.setenv("EMERGENCY_CONTACTS_PATH", str(tmp_path / "gone.json"))
    app = create_app(settings=Settings(warmup=False), probe_ollama=False)
    r = TestClient(app).post("/api/emergency/assistance", json={"message": "I have severe chest pain"})
    assert r.status_code == 200 and r.json()["emergency_detected"] is True and r.json()["emergency_contacts"]["contacts"] == [] and "Call your local emergency number now." in r.json()["instructions"][0]


@pytest.mark.parametrize("mutate", [lambda c: c.update(verification_status="unverified"), lambda c: c.update(display=False), lambda c: c.update(official_sources=[]),
                                    lambda c: c.update(official_sources=[{"organisation": "x", "url": "http://insecure.example"}]), lambda c: c.update(number="call-me"), lambda c: c.update(verification_status="verified_by_rumour")])
def test_unverified_contacts_are_counted_with_a_warning_and_never_shown(tmp_path, mutate):
    bad = good("100")
    mutate(bad)
    c = get_emergency_contacts(contacts_file(tmp_path, [good("112"), bad]))
    assert [x["number"] for x in c["contacts"]] == ["112"] and c["not_displayed_count"] == 1 and any("not shown because they are unverified" in w for w in c["warnings"])
    only_bad = get_emergency_contacts(contacts_file(tmp_path, [bad]))
    assert only_bad["contacts"] == [] and only_bad["has_verified_contact"] is False and "100" not in json.dumps(only_bad["contacts"])


# ============================================================================================ ambulance integration status
def test_the_ambulance_integration_status_says_nothing_is_connected(world):
    assert LIVE_INTEGRATIONS == []
    s = get_ambulance_status(store=world.amb)
    assert (s["ambulance_dispatch_available"], s["live_integrations"], s["booking_supported"], s["tracking_supported"], s["message"]) == (False, [], False, False, "Live ambulance dispatch is not connected.")
    assert "cannot call, send, book or track an ambulance" in s["limits"] and [n["number"] for n in s["ambulance_numbers"]] == ["108"]
    assert "does not run in every state" in s["ambulance_number_note"] and s["provider_directory"]["providers_total"] == 0 and "empty" in s["provider_directory"]["message"]
    assert all(i["implemented"] is False for i in s["investigated_sources"] if "manual" not in i["name"].lower()) and sum(i["implemented"] for i in s["investigated_sources"]) == 1
    r = world.client.get("/api/ambulance/status").json()
    assert r["ambulance_dispatch_available"] is False and r["live_integrations"] == [] and r["booking_supported"] is False and r["tracking_supported"] is False
    assert [i["name"] for i in r["investigated_sources"]][0].startswith("112 India / ERSS")


def test_the_status_is_still_true_when_the_ambulance_directory_cannot_be_read(world):
    world.amb.path.write_bytes(b"corrupt" * 100)
    s = get_ambulance_status(store=AmbulanceStore(world.amb.path))
    assert s["ambulance_dispatch_available"] is False and s["provider_directory"]["readable"] is False and s["provider_directory"]["providers_total"] is None and "could not be read" in s["provider_directory"]["message"]
    from backend.app.emergency_support import ambulance_store
    ambulance_store._stores.clear()
    ok = world.client.get("/api/ambulance/status")
    assert ok.status_code == 200 and ok.json()["message"] == "Live ambulance dispatch is not connected."
    bad = world.client.get("/api/ambulance/providers")
    assert bad.status_code == 503 and bad.json()["error"]["code"] == "ambulance_directory_unavailable" and bad.json()["emergency_contacts"]["has_verified_contact"] is True
    assert str(world.amb.path) not in bad.text and "sqlite" not in bad.text.lower()


# ============================================================================================ the provider directory
def test_an_empty_or_missing_provider_directory_returns_no_provider_and_invents_none(world, tmp_path):
    r = list_ambulance_providers(store=world.amb)
    assert r["providers"] == [] and r["total_results"] == 0 and "No verified ambulance provider information is held" in r["message"] and r["ambulance_dispatch_available"] is False
    missing = list_ambulance_providers(store=AmbulanceStore(tmp_path / "none.sqlite"))
    assert missing["providers"] == [] and not (tmp_path / "none.sqlite").exists()
    assert world.client.get("/api/ambulance/providers").json()["providers"] == []


@pytest.fixture()
def providers(world):
    imp = AmbulanceImporter(world.amb, allow_test_data=True)
    imp.register_source("src-1", "Test Provider Agreement", "provider_agreement", "Fictional agreement TEST-AMB")
    ok = {"verification_status": "verified", "source_id": "src-1", "last_verified_at": iso(NOW - timedelta(hours=1)), "valid_until": iso(NOW + timedelta(days=30))}
    imp.add_provider("Fresh Test Provider", "+91 80 0000 0001", "Test District", "available", provider_id="p-fresh", **ok)                                                         # verified an hour ago
    imp.add_provider("Older Test Provider", "080-0000-0002", "Test District", "available", provider_id="p-older", **{**ok, "last_verified_at": iso(NOW - timedelta(days=3))})      # listing current, availability older than 24 h
    imp.add_provider("Unverified Test Provider", "080-0000-0003", "Test District", "available", provider_id="p-unverified", source="A web page")
    imp.add_provider("Expired Test Provider", "080-0000-0004", "Test District", "available", provider_id="p-expired", **{**ok, "last_verified_at": iso(NOW - timedelta(days=400)), "valid_until": iso(NOW + timedelta(days=1))})
    imp.add_provider("Unknown Status Test Provider", "080-0000-0005", "Other Area", provider_id="p-unknown", **ok)
    return SimpleNamespace(imp=imp, store=world.amb)


def test_only_verified_current_provider_listings_are_shown_and_availability_is_unknown_unless_fresh(world, providers):
    r = list_ambulance_providers(store=providers.store)
    by = {p["provider_id"]: p for p in r["providers"]}
    assert set(by) == {"p-fresh", "p-older", "p-unknown"} and r["withheld"] == {"unverified_listings": 1, "expired_listings": 1}
    assert by["p-fresh"]["availability_status"] == "available" and by["p-fresh"]["availability"]["confirmed"] is True and by["p-fresh"]["tel_url"] == "tel:+918000000001"
    assert by["p-older"]["availability_status"] == "unknown" and by["p-older"]["availability"]["freshness"] == "expired" and by["p-older"]["availability"]["last_known_status"] == "available"
    assert by["p-older"]["listing"]["freshness"] == "current" and by["p-unknown"]["availability_status"] == "unknown"
    for p in r["providers"]:
        assert (p["dispatch_supported"], p["booking_supported"], p["tracking_supported"]) == (False, False, False)
    assert "Unverified Test Provider" not in json.dumps(r) and "Expired Test Provider" not in json.dumps(r) and "080-0000-0003" not in json.dumps(r) and "080-0000-0004" not in json.dumps(r)
    assert [p["provider_id"] for p in list_ambulance_providers("other", store=providers.store)["providers"]] == ["p-unknown"]


def test_expired_provider_information_is_not_displayed_as_current(world, providers):
    r = list_ambulance_providers(store=providers.store, now=NOW + timedelta(days=2))                                  # two days later: even the fresh listing's own valid_until stays, but its availability is old
    fresh = {p["provider_id"]: p for p in r["providers"]}["p-fresh"]
    assert fresh["availability_status"] == "unknown" and fresh["availability"]["freshness"] == "expired" and fresh["listing"]["freshness"] == "current"
    later = list_ambulance_providers(store=providers.store, now=NOW + timedelta(days=40))                             # past every valid_until: nothing is listed
    assert later["providers"] == [] and later["withheld"]["expired_listings"] >= 4 and "No verified ambulance provider information is held" in later["message"]


def test_provider_availability_is_never_inferred_from_a_hospital_and_unknown_is_never_unavailable(world, providers):
    status = get_ambulance_status(store=providers.store)
    assert status["ambulance_dispatch_available"] is False and status["provider_directory"]["verified_and_current"] == 3
    r = list_ambulance_providers(store=providers.store)
    assert "unavailable" not in {p["availability_status"] for p in r["providers"]}
    nearby = nearby_emergency_hospitals(*HERE, limit=3, hospital_store=world.hospitals)
    assert not any(re.search(r"ambulance", json.dumps(h["emergency_services"]), re.I) and "available" in h["emergency_services"]["label"].lower() for h in nearby["hospitals"])
    assert nearby["ambulance"]["ambulance_dispatch_available"] is False                                              # providers in the directory do not turn dispatch on


def test_the_provider_importer_refuses_dishonest_or_unsafe_providers(world):
    strict = AmbulanceImporter(world.amb, clock=lambda: NOW)
    strict.register_source("s", "Source", "state_ambulance_service", "A state letter")
    ok = {"verification_status": "verified", "source_id": "s", "last_verified_at": iso(NOW - timedelta(hours=1)), "valid_until": iso(NOW + timedelta(days=1))}
    for kwargs, code in [({"provider_name": "Sample Ambulance Co", "contact_number": "080 1111 2222", "service_area": "A", **ok}, "placeholder_data"),
                         ({"provider_name": "Real Co", "contact_number": "call me", "service_area": "A"}, "invalid_contact_number"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": "A", "verification_status": "verified"}, "verified_record_missing_source_id"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": "A", "verification_status": "verified", "source_id": "ghost", "last_verified_at": iso(NOW), "valid_until": iso(NOW + timedelta(days=1))}, "unknown_source"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": "A", **{**ok, "last_verified_at": "2026-11-20 09:00"}}, "invalid_last_verified_at"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": "A", **{**ok, "last_verified_at": iso(NOW + timedelta(hours=3)), "valid_until": iso(NOW + timedelta(days=2))}}, "timestamp_in_future"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": "A", "availability_status": "free"}, "invalid_availability_status"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": "A", "dispatch": True}, "unknown_field"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": ""}, "missing_service_area"),
                         ({"provider_name": "Real Co", "contact_number": "080 1111 2222", "service_area": "A", "source_url": "http://insecure.example"}, "invalid_source_url")]:
        with pytest.raises(ImportRejected, match=code):
            strict.add_provider(**kwargs)
    assert world.amb.counts()["ambulance_providers"] == 0
    with pytest.raises(ImportRejected, match="invalid_source_kind"):
        strict.register_source("x", "N", "scraper", "r")
    assert strict.add_provider("Real Co", "080 1111 2222", "A").startswith("amb-") and world.amb.providers()[0]["verification_status"] == "unverified"        # the default is unverified, and availability unknown
    assert world.amb.providers()[0]["availability_status"] == "unknown"


def test_a_provider_file_import_is_all_or_nothing_and_the_command_line_is_safe(world, tmp_path, capsys):
    imp = AmbulanceImporter(world.amb, clock=lambda: NOW, allow_test_data=True)
    doc = {"sources": [{"source_id": "s", "name": "S", "kind": "official_directory", "reference": "r"}], "providers": [{"provider_name": "Test A", "contact_number": "080 1111 2222", "service_area": "A"}]}
    assert imp.import_document(doc, dry_run=True)["dry_run"] is True and world.amb.counts() == {"data_sources": 0, "ambulance_providers": 0}
    bad = {**doc, "providers": doc["providers"] + [{"provider_name": "Test B", "contact_number": "x", "service_area": "A"}]}
    with pytest.raises(ImportRejected, match=r"invalid_contact_number.*providers #2"):
        imp.import_document(bad)
    assert world.amb.counts() == {"data_sources": 0, "ambulance_providers": 0}
    for broken in ({"surprise": []}, [1], {"providers": "x"}, {"providers": [5]}):
        with pytest.raises(ImportRejected):
            imp.import_document(broken)
    db = tmp_path / "cli.sqlite"
    assert ambulance_main(["init", "--db", str(db)]) == 0 and "EMPTY" in capsys.readouterr().out
    assert ambulance_main(["counts", "--db", str(db)]) == 0 and json.loads(capsys.readouterr().out) == {"data_sources": 0, "ambulance_providers": 0}
    f = tmp_path / "f.json"
    f.write_text(json.dumps({"providers": [{"provider_name": "Real Co", "contact_number": "bad"}]}), encoding="utf-8")
    assert ambulance_main(["import", str(f), "--db", str(db)]) == 1 and "nothing was written" in capsys.readouterr().out and AmbulanceStore(db).counts()["ambulance_providers"] == 0


def test_the_database_itself_refuses_a_verified_provider_without_provenance(world):
    import sqlite3
    con = sqlite3.connect(world.amb.path)
    base = "INSERT INTO ambulance_providers (provider_id, provider_name, contact_number, service_area, verification_status, source, source_id, last_verified_at, valid_until, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)"
    for source, source_id, stamp, until in [(None, "s", "t", "t"), ("", "s", "t", "t"), ("S", None, "t", "t"), ("S", "s", None, "t"), ("S", "s", "t", None)]:
        with pytest.raises(sqlite3.IntegrityError):
            con.execute(base, ("x", "N", "080", "A", "verified", source, source_id, stamp, until, "t", "t"))
    con.close()


# ============================================================================================ the emergency assistance response and its priority
def test_an_emergency_message_gets_the_structured_assistance_at_once_with_the_contacts_first(world):
    r = world.client.post("/api/emergency/assistance", json={"message": "I have severe chest pain"})
    b = r.json()
    assert r.status_code == 200 and b["success"] is True and b["status"] == "emergency" and b["emergency_detected"] is True and b["risk_level"] == "emergency" and b["requires_urgent_attention"] is True
    assert b["priority"] == "emergency_contacts_first" and b["message"] == detect_emergency("I have severe chest pain")["message"]
    keys = list(b)
    assert keys.index("emergency_contacts") < keys.index("nearby_hospitals") < keys.index("ambulance") and keys.index("instructions") < keys.index("nearby_hospitals")
    assert [c["number"] for c in b["emergency_contacts"]["contacts"]] == ["112", "108"] and b["emergency_contacts"]["contacts"][0]["tel_url"] == "tel:112"
    assert b["instructions"][0].startswith("Call 112 (national emergency number) or 108") and "Do not wait for this page" in b["instructions"][0]
    assert b["nearby_hospitals"] == {"optional": True, "after_calling": True, "endpoint": "/api/emergency/nearby-hospitals", "method": "POST", "needs": "your location (only with your permission) or a PIN code",
                                     "note": "Not searched now: nothing here waits for it."}
    assert b["ambulance"]["ambulance_dispatch_available"] is False and b["ambulance"]["message"] == "Live ambulance dispatch is not connected." and b["appointment_booking_offered"] is False
    assert b["emergency_check"]["performed_by"] == "phase3_rule_engine" and "Phase 3" not in b["disclaimer"] and "call, send or track an ambulance" in " ".join(b["instructions"])
    text = json.dumps(b).lower()
    assert "appointment" not in text.replace("appointment_booking_offered", "") and "book" not in text.replace("booking_supported", "").replace("appointment_booking_offered", "")


def test_the_emergency_answer_uses_no_database_search_model_or_other_phase(world, monkeypatch):
    """Everything optional is made to fail: the emergency answer must not touch any of it."""
    def boom(*a, **k):
        raise AssertionError("an optional service was used for the emergency answer")
    from backend.app.emergency_support import ambulance_store as am
    from backend.app.hospitals import hospital_store as hs
    for target in (hs.HospitalStore, am.AmbulanceStore):
        monkeypatch.setattr(target, "query", boom, raising=False)
    monkeypatch.setattr(hs.HospitalStore, "in_box", boom)
    monkeypatch.setattr(hs.HospitalStore, "get", boom)
    monkeypatch.setattr(assistance_service, "find_nearby_hospitals", boom)
    monkeypatch.setattr(assistance_service, "get_hospital_store", boom)
    for message in ("I have severe chest pain", "Someone is unconscious", "I cannot breathe properly", "My face is drooping and I cannot speak properly"):
        b = world.client.post("/api/emergency/assistance", json={"message": message}).json()
        assert b["emergency_detected"] is True and b["emergency_contacts"]["has_verified_contact"] is True and b["success"] is True
    assert world.client.get("/api/emergency/contacts").status_code == 200                                              # the contacts come from a local file only


def test_emergency_assistance_does_not_import_or_call_rag_llm_nlp_or_ml():
    for p in list((ROOT / "backend" / "app" / "emergency_support").glob("*.py")) + [ROOT / "backend" / "app" / "api" / "emergency_support_routes.py"]:
        for node in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            mod = node.module if isinstance(node, ast.ImportFrom) else None
            names = [mod or ""] + ([a.name for a in node.names] if isinstance(node, (ast.Import, ast.ImportFrom)) else [])
            for n in names:
                assert not any(part in n.split(".") for part in ("rag", "nlp", "ml", "assistant", "services", "llm", "anthropic", "ollama")), f"{p.name}: {n}"


def test_detection_failure_returns_the_safe_failure_response_and_never_an_all_clear(world, monkeypatch):
    import backend.app.emergency.emergency_detector as ed
    monkeypatch.setattr(ed, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("rules missing")))
    r = world.client.post("/api/emergency/assistance", json={"message": "I have a headache"})
    b = r.json()
    assert r.status_code == 503 and b["success"] is False and b["status"] == "emergency_check_unavailable" and b["emergency_detected"] is False and b["risk_level"] == "unchecked"
    assert "NOT checked" in b["message"] and b["error"]["code"] == "emergency_engine_unavailable" and b["emergency_contacts"]["has_verified_contact"] is True and b["instructions"][0].startswith("Call 112")
    assert not SAFETY_CLAIM.search(json.dumps(b)) and "RuntimeError" not in r.text and "rules missing" not in r.text


def test_an_ordinary_message_is_never_declared_safe_and_a_question_from_the_engine_is_passed_on(world):
    n = world.client.post("/api/emergency/assistance", json={"message": "hello there"}).json()
    assert n["status"] == "no_warning_phrase_found" and n["emergency_detected"] is False and any("NOT proof that no emergency exists" in x for x in n["notes"]) and not SAFETY_CLAIM.search(json.dumps(n))
    assert n["emergency_contacts"]["has_verified_contact"] is True                                                    # the numbers are there whatever the message said
    q = world.client.post("/api/emergency/assistance", json={"message": "I have mild chest pain"}).json()
    assert q["status"] == "clarification_needed" and q["clarification_question"] and q["emergency_detected"] is False and "emergency help now" in q["message"]
    e = world.client.post("/api/emergency/assistance", json={"message": "   "})
    assert e.status_code == 422 and e.json()["error"]["code"] == "empty_message" and e.json()["emergency_contacts"]["has_verified_contact"] is True
    assert world.client.post("/api/emergency/assistance", json={"message": "hi", "extra": 1}).status_code == 422
    assert world.client.post("/api/emergency/assistance", json={"message": "x" * 20_001}).status_code == 422


def test_emergencies_are_never_rate_limited_but_other_requests_to_the_assistance_route_are(world, monkeypatch):
    monkeypatch.setenv("HOSPITAL_DB_PATH", str(world.hospitals_path))
    c = TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=2), probe_ollama=False))
    assert [c.post("/api/emergency/assistance", json={"message": "hello"}).status_code for _ in range(3)] == [200, 200, 429]
    limited = c.post("/api/emergency/assistance", json={"message": "hello"})
    assert limited.json()["emergency_contacts"]["has_verified_contact"] is True and "Retry-After" in limited.headers                               # even a refusal carries the numbers
    assert c.post("/api/emergency/assistance", json={"message": "I have severe chest pain"}).json()["emergency_detected"] is True                     # while over the limit
    assert all(c.get("/api/emergency/contacts").status_code == 200 for _ in range(6)) and all(c.get("/api/ambulance/status").status_code == 200 for _ in range(6))
    assert all(c.get("/api/emergency/assistance-status").status_code == 200 for _ in range(6))


def test_the_assistant_and_the_phase_3_engine_do_not_depend_on_this_module(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("emergency support was used by the emergency reply")
    monkeypatch.setattr(assistance_service, "build_assistance", boom)
    monkeypatch.setattr(assistance_service, "nearby_emergency_hospitals", boom)
    monkeypatch.setattr(ambulance_service, "get_ambulance_status", boom)
    o = AssistantOrchestrator(emergency=detect_emergency)
    r = o.process_message("I have severe chest pain", "s")
    assert r["status"] == "emergency" and r["emergency_detected"] is True and "112" in r["response"]


# ============================================================================================ nearby hospitals
def test_nearby_hospitals_come_after_the_contacts_and_are_ordered_by_distance_only(world):
    r = world.client.post("/api/emergency/nearby-hospitals", json={"latitude": HERE[0], "longitude": HERE[1], "radius_km": 10, "limit": 5})
    b = r.json()
    assert r.status_code == 200 and b["success"] is True and b["priority"] == "emergency_contacts_first"
    assert list(b)[:4] == ["success", "priority", "emergency_contacts", "instructions"] and list(b).index("hospitals") > list(b).index("instructions")
    assert [h["hospital_id"] for h in b["hospitals"]] == ["e-001", "e-002", "e-003"] and [h["distance_km"] for h in b["hospitals"]] == sorted(h["distance_km"] for h in b["hospitals"])
    assert b["ordering"].startswith("straight-line distance only") and b["total_results"] == 3 and b["search_radius_km"] == 10 and b["appointment_booking_offered"] is False
    h = b["hospitals"][0]
    assert h["name"] == "Alpha Test Hospital" and h["phone"] == "+918000000001" and h["call_url"] == "tel:+918000000001" and h["address"] == "1 Test Road" and h["directions_url"].startswith("https://www.google.com/maps/dir/?api=1&destination=")
    assert h["verification_status"] == "unverified" and h["distance_type"] == "straight_line" and h["source_url"] == "https://example.org/e-001"
    notes = " ".join(b["notes"])
    assert "call your local emergency number first (112 in India)" in notes and "not necessarily the safest" in notes and "straight-line" in notes.lower() and "none of the listed hospitals has confirmed" in notes.lower()
    assert set(b["not_confirmed"]) >= {"that any hospital has available beds", "ICU capacity", "ambulance availability", "that any hospital is accepting emergency patients"}


def test_hospital_emergency_information_is_labelled_exactly_and_is_never_a_confirmation(world):
    b = nearby_emergency_hospitals(*HERE, radius_km=10, limit=5, hospital_store=world.hospitals)
    by = {h["hospital_id"]: h for h in b["hospitals"]}
    assert by["e-001"]["emergency_services"]["per_source"] == "yes_per_source" and "unverified" in by["e-001"]["emergency_services"]["label"] and "not a confirmation" in by["e-001"]["emergency_services"]["label"]
    assert by["e-002"]["emergency_services"]["per_source"] == "unknown" and by["e-002"]["emergency_services"]["label"] == "Emergency service: not recorded (unknown)."
    assert by["e-003"]["emergency_services"]["per_source"] == "no_per_source" and "unverified" in by["e-003"]["emergency_services"]["label"]
    assert all(h["emergency_services"]["accepting_emergency_patients_confirmed"] is False and h["emergency_services"]["verification_status"] == "unverified" for h in b["hospitals"])


def test_a_hospital_without_a_phone_has_none_and_one_without_coordinates_is_never_returned(world):
    b = nearby_emergency_hospitals(*HERE, radius_km=100, limit=20, hospital_store=world.hospitals)
    by = {h["hospital_id"]: h for h in b["hospitals"]}
    assert by["e-002"]["phone"] is None and by["e-002"]["call_url"] is None and "e-004" not in by and "e-005" in by
    assert all(h["latitude"] is not None and h["directions_url"] for h in b["hospitals"])
    assert world.hospitals.get("e-004")["latitude"] is None                                                          # it exists in the directory but has no position


def test_invalid_coordinates_pin_codes_and_options_are_rejected_and_the_numbers_are_still_returned(world):
    for body, code in [({"latitude": 95, "longitude": 77}, "invalid_latitude"), ({"latitude": 12, "longitude": 190}, "invalid_longitude"), ({"latitude": "12.9", "longitude": 77}, "invalid_latitude"), ({}, "missing_location"),
                       ({"latitude": 0, "longitude": 0}, "invalid_coordinates"), ({"pincode": "12"}, "invalid_pincode"), ({"pincode": "000000"}, "invalid_pincode"), ({"pincode": "999999"}, "pincode_not_found"),
                       ({"latitude": 12.9, "longitude": 77.5, "pincode": "560001"}, "ambiguous_location"), ({"latitude": 12.9, "longitude": 77.5, "radius_km": 0}, "invalid_radius"),
                       ({"latitude": 12.9, "longitude": 77.5, "limit": 21}, "invalid_limit"), ({"latitude": 12.9, "longitude": 77.5, "limit": 0}, "invalid_limit")]:
        r = world.client.post("/api/emergency/nearby-hospitals", json=body)
        j = r.json()
        assert r.status_code == 422 and j["success"] is False and j["error"]["code"] == code, body
        assert j["emergency_contacts"]["has_verified_contact"] is True and j["instructions"][0].startswith("Call 112")
    assert world.client.post("/api/emergency/nearby-hospitals", json={"latitude": 12.9, "longitude": 77.5, "message": "chest pain"}).status_code == 422       # no free text about a person
    ok = world.client.post("/api/emergency/nearby-hospitals", json={"pincode": "560001", "radius_km": 5})
    assert ok.status_code == 200 and ok.json()["location_approximate"] is True and ok.json()["location_source"] == "pincode_centroid" and any("PIN code" in n for n in ok.json()["notes"])


def test_a_typed_place_works_in_the_emergency_list_and_the_numbers_come_first(world):
    from backend.app.places.geocode import GeoPlace, GeocodeError

    class Geo:
        def search(self, place, region="ANY"):
            if place == "Down Town":
                raise GeocodeError("Timeout")
            return GeoPlace(HERE[0], HERE[1], "Test Road, Test Town, Test State, India")
    world.app.state.geocoder = Geo()
    b = world.client.post("/api/emergency/nearby-hospitals", json={"location_text": "Test Town"}).json()
    assert list(b)[:4] == ["success", "priority", "emergency_contacts", "instructions"] and b["location_name"] == "Test Road, Test Town, Test State" and b["hospitals"]
    r = world.client.post("/api/emergency/nearby-hospitals", json={"location_text": "Down Town"})
    j = r.json()
    assert r.status_code == 503 and j["error"]["code"] == "place_search_unavailable" and j["emergency_contacts"]["has_verified_contact"] is True and "Timeout" not in r.text
    pin = world.client.post("/api/emergency/nearby-hospitals", json={"location_text": "560001", "radius_km": 5}).json()
    assert pin["location_source"] == "pincode_centroid"


def test_an_empty_result_is_honest_and_does_not_invent_a_hospital(world):
    b = world.client.post("/api/emergency/nearby-hospitals", json={"latitude": 28.6139, "longitude": 77.2090, "radius_km": 5}).json()
    assert b["hospitals"] == [] and b["total_results"] == 0 and any("No hospital in this data is within the search radius" in n for n in b["notes"]) and b["emergency_contacts"]["has_verified_contact"] is True


def test_database_failures_never_remove_the_emergency_numbers(world, tmp_path, monkeypatch):
    monkeypatch.setenv("HOSPITAL_DB_PATH", str(tmp_path / "gone.sqlite"))
    r = world.client.post("/api/emergency/nearby-hospitals", json={"latitude": 12.9, "longitude": 77.5})
    j = r.json()
    assert r.status_code == 503 and j["error"]["code"] == "hospital_data_unavailable" and j["emergency_contacts"]["has_verified_contact"] is True and j["instructions"][0].startswith("Call 112")
    assert str(tmp_path) not in r.text and "sqlite" not in r.text.lower() and "Traceback" not in r.text
    with pytest.raises(HospitalDataUnavailable):
        nearby_emergency_hospitals(12.9, 77.5, hospital_store=HospitalStore(tmp_path / "gone.sqlite"))
    monkeypatch.setenv("HOSPITAL_DB_PATH", str(world.hospitals_path))


def test_a_rate_limited_nearby_search_still_returns_the_numbers(world, monkeypatch):
    c = TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=1), probe_ollama=False))
    body = {"latitude": HERE[0], "longitude": HERE[1]}
    assert c.post("/api/emergency/nearby-hospitals", json=body).status_code == 200
    r = c.post("/api/emergency/nearby-hospitals", json=body)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited" and r.json()["emergency_contacts"]["has_verified_contact"] is True and "Retry-After" in r.headers


def test_a_hospital_search_failure_cannot_delay_or_remove_the_emergency_answer(world, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("search exploded")
    monkeypatch.setattr(assistance_service, "find_nearby_hospitals", broken)
    r = world.client.post("/api/emergency/nearby-hospitals", json={"latitude": HERE[0], "longitude": HERE[1]})
    assert r.status_code == 503 and r.json()["emergency_contacts"]["has_verified_contact"] is True and "search exploded" not in r.text and "RuntimeError" not in r.text
    a = world.client.post("/api/emergency/assistance", json={"message": "I have severe chest pain"})
    assert a.status_code == 200 and a.json()["emergency_detected"] is True                                            # the assistance route never uses the search


# ============================================================================================ nothing false is ever said or shown
ALL_GETS = ["/api/emergency/contacts", "/api/emergency/assistance-status", "/api/ambulance/status", "/api/ambulance/providers"]


def test_no_endpoint_confirms_a_dispatch_a_booking_a_tracking_or_an_arrival_and_none_has_such_a_field(world, providers):
    responses = [world.client.get(p).json() for p in ALL_GETS]
    responses += [world.client.post("/api/emergency/assistance", json={"message": m}).json() for m in ("I have severe chest pain", "hello", "I have mild chest pain")]
    responses.append(world.client.post("/api/emergency/nearby-hospitals", json={"latitude": HERE[0], "longitude": HERE[1]}).json())
    for r in responses:
        text = json.dumps(r)
        assert not FALSE_CLAIM.search(text), FALSE_CLAIM.search(text).group(0)
        assert not (TRACKING_KEYS & {k.lower() for k in walk(r)})
        assert not SAFETY_CLAIM.search(text), SAFETY_CLAIM.search(text).group(0)
        if "ambulance" in r:
            a = r["ambulance"]
            assert (a["ambulance_dispatch_available"], a["live_integrations"], a["booking_supported"], a["tracking_supported"]) == (False, [], False, False)
    for r in responses:
        for key in ("ambulance_dispatch_available", "booking_supported", "tracking_supported", "dispatch_supported"):
            assert all(v is False for k, v in _items(r) if k == key), key


def _items(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k, v
            yield from _items(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _items(v)


def test_there_is_no_endpoint_that_could_book_dispatch_track_or_call(world):
    paths = {r.path: r.methods for r in world.app.routes if hasattr(r, "methods") and ("ambulance" in r.path or "emergency" in r.path)}
    for path in paths:
        assert not re.search(r"book|dispatch|track|call|request-ambulance|send", path.split("/api/")[-1]), path
    for path in ("/api/ambulance/status", "/api/ambulance/providers", "/api/emergency/contacts", "/api/emergency/assistance-status"):
        assert paths[path] == {"GET"}
        for method in ("post", "put", "delete", "patch"):
            assert world.client.request(method.upper(), path, json={"x": 1}).status_code in (404, 405)
    assert world.client.post("/api/ambulance/book", json={}).status_code in (404, 405) and world.client.post("/api/ambulance/dispatch", json={}).status_code in (404, 405)


def test_the_real_ambulance_directory_and_its_status_hold_no_provider_and_no_fake_integration():
    real = AmbulanceStore()
    if real.exists():
        counts = real.counts()
        from backend.app.emergency_support.ambulance_import import _PLACEHOLDER
        for p in real.providers():
            assert p["verification_status"] == "verified" and p["source"] and p["source_id"] and p["last_verified_at"] and p["valid_until"] and not _PLACEHOLDER.search(p["provider_name"])
        assert isinstance(counts, dict)
    assert LIVE_INTEGRATIONS == [] and get_ambulance_status(contacts=get_emergency_contacts())["live_integrations"] == []


def test_the_pages_never_start_a_call_by_themselves_and_no_integration_exists(world):
    """The pages only offer a link the person taps. If an ambulance integration is ever connected, this test fails and the pages must be reviewed."""
    assert world.client.get("/api/ambulance/status").json()["ambulance_dispatch_available"] is False
    for name in ("emergency.js", "emergencyParts.js"):
        js = (ROOT / "frontend" / "js" / "components" / name).read_text(encoding="utf-8")
        for banned in ("book an ambulance", "track your ambulance", "ambulance is on its way", "ambulance has been"):
            assert banned not in js.lower()
        assert "window.location" not in js and "location.href" not in js


# ============================================================================================ status, privacy, separation
def test_the_status_endpoint_lists_capabilities_and_what_is_not_provided(world):
    b = world.client.get("/api/emergency/assistance-status").json()
    assert b["emergency_contacts"]["has_verified_contact"] is True and b["emergency_contacts"]["verified_and_shown"] == 2 and b["emergency_detection"]["available"] is True
    assert b["nearby_hospitals"]["available"] is True and b["nearby_hospitals"]["emergency_information_verified"] is False and b["nearby_hospitals"]["needs_location_permission"] is True
    assert b["ambulance"]["ambulance_dispatch_available"] is False and b["appointment_booking"] is False and b["real_time_availability"] is False
    assert {"ambulance dispatch", "ambulance booking", "ambulance tracking", "bed or ICU availability", "appointments"} <= set(b["not_provided"])


def test_the_position_the_pin_code_and_the_message_are_neither_logged_echoed_nor_stored(world, caplog):
    with caplog.at_level(logging.DEBUG):
        a = world.client.post("/api/emergency/nearby-hospitals", json={"latitude": 12.987654, "longitude": 77.123456})
        b = world.client.post("/api/emergency/nearby-hospitals", json={"latitude": 12.987654, "longitude": "77.123456"})
        c = world.client.post("/api/emergency/nearby-hospitals", json={"pincode": "560001"})
        d = world.client.post("/api/emergency/assistance", json={"message": "my purple elbow and chest pain"})
    server = " | ".join(r.getMessage() for r in caplog.records if r.name.startswith("healthcare"))
    for blob in (a.text, b.text, c.text, server):
        assert "12.987654" not in blob and "77.123456" not in blob
    assert "560001" not in server and "purple" not in server and "chest pain" not in server and "purple" not in d.text
    assert "results=" in server and "radius=10" in server


def test_emergency_support_is_independent_of_the_other_packages_in_both_directions():
    def imports(path):
        out = set()
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.ImportFrom):
                out.add(("." * n.level) + (n.module or ""))
            elif isinstance(n, ast.Import):
                out.update(a.name for a in n.names)
        return out
    for pkg in ("emergency", "ml", "nlp", "rag", "assistant", "llm", "hospitals"):
        for p in (ROOT / "backend" / "app" / pkg).rglob("*.py"):
            assert not any("emergency_support" in i.split(".") or i.endswith("emergency_support_routes") for i in imports(p)), p
    for p in (ROOT / "backend" / "app" / "emergency_support").glob("*.py"):
        for imp in imports(p):
            assert not any(part in imp.split(".") for part in ("nlp", "ml", "rag", "assistant", "services")), f"{p.name} imports {imp}"


def test_no_secret_is_hardcoded_and_no_other_emergency_number_is_written_in_the_new_code():
    files = list((ROOT / "backend" / "app" / "emergency_support").glob("*.py")) + [ROOT / "backend" / "app" / "api" / "emergency_support_routes.py"]
    for p in files:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"sk-[A-Za-z0-9_-]{16,}|api[_-]?key\s*=\s*[\"'][^\"']+[\"']|AIza[0-9A-Za-z_-]{20,}", text, re.I), p
        code = re.sub(r"(\"\"\"[\s\S]*?\"\"\"|#.*)", "", text)
        for number in re.findall(r"[\"'](\d{3})[\"']", code):                                                         # a quoted three-digit literal could be a hardcoded emergency number
            assert False, f"{p.name} hardcodes {number}"
        assert not re.search(r"\b(?:tel:)\d", code), p
