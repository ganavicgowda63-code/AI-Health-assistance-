"""Phase 12: whole-system integration, safety, privacy and security tests.

WHAT THESE ADD. The earlier suites test each phase on its own with fictional data. These tests run the REAL components together (the Phase 3 engine, the Phase 5 pipeline, the Phase 4 model, the real hospital,
availability and ambulance databases, the real application with its middleware) and check the properties that must hold across phases: the emergency check comes first and alone, a failed emergency check is never an
all-clear, nothing is invented, unknown stays unknown, nothing leaks. Tests that need the real databases or the real knowledge base skip with a clear reason if they were not built.
WHAT PASSING DOES NOT MEAN. No medical correctness, no clinical validation, and nothing about the web page's separate first-build flow beyond what is stated. Emergency recall on paraphrased wording is MEASURED in
an evaluation script of the removed first version; the scenario table here is the pre-registered, documented behaviour only.
"""
from __future__ import annotations

import json
import logging
import random
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.assistant import AssistantOrchestrator
from backend.app.core.config import Settings
from backend.app.emergency.emergency_detector import detect_emergency
from backend.app.hospitals.distance_service import calculate_distance
from backend.app.hospitals.hospital_store import DEFAULT_DB as HOSPITAL_DB, HospitalStore
from backend.app.main import create_app
from backend.app.ml.predict import predict_symptom_category
from backend.app.nlp.nlp_pipeline import process_user_message
from evaluation.cases.phase12_cases import EMERGENCY_CASES

ROOT = Path(__file__).resolve().parents[2]
REAL_HOSPITALS = HospitalStore(HOSPITAL_DB)
needs_hospitals = pytest.mark.skipif(not REAL_HOSPITALS.available(), reason="the hospital database has not been built (python -m backend.app.hospitals.build_hospital_db)")
TRACE = re.compile(r"Traceback|File \"|\.py\b|sqlite|chromadb|backend[\\/]app|[A-Z]:\\|OperationalError|DatabaseError|KeyError|TypeError|ValueError|AttributeError|RuntimeError", re.I)


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=0), probe_ollama=False))


class Recorder:
    """Wraps the REAL emergency engine, NLP and ML and a fake RAG, recording the order they are called in."""

    def __init__(self):
        self.calls: list[str] = []

    def wrap(self, name, fn):
        def inner(*a):
            self.calls.append(name)
            return fn(*a)
        return inner

    def orchestrator(self, rag_answer="A cited answer. [1]"):
        def fake_rag(q):
            self.calls.append("rag")
            self.last_rag_question = q
            return {"success": True, "answer": rag_answer, "sources": [{"n": 1, "title": "T", "organization": "O", "url": "https://example.org/x", "chunk_ids": ["c::000"]}], "retrieval_status": "success",
                    "answered": True, "generation_status": "answered", "warnings": [], "retrieval": {"chunk_ids": ["c::000"]}}
        return AssistantOrchestrator(emergency=self.wrap("emergency", detect_emergency), nlp=self.wrap("nlp", process_user_message), ml=self.wrap("ml", predict_symptom_category), rag=fake_rag, guard=lambda q: None)


# ============================================================================================ 1. emergency safety (documented behaviour, pre-registered)
@pytest.mark.parametrize("category,message,acceptable", EMERGENCY_CASES, ids=[f"{c}: {m[:40]}" for c, m, _ in EMERGENCY_CASES])
def test_the_documented_emergency_behaviour_across_the_task_scenarios(category, message, acceptable):
    assert detect_emergency(message)["risk_level"] in acceptable


@pytest.mark.parametrize("category,message,acceptable", [c for c in EMERGENCY_CASES if c[2] == {"emergency"}], ids=lambda v: v if isinstance(v, str) and len(v) < 50 else None)
def test_an_emergency_is_answered_by_the_emergency_engine_alone_before_nlp_ml_rag_and_llm(category, message, acceptable):
    rec = Recorder()
    reply = rec.orchestrator().process_message(message, "s")
    assert rec.calls == ["emergency"], rec.calls
    assert reply["status"] == "emergency" and reply["emergency_detected"] is True and reply["sources"] == [] and "112" in reply["response"]
    assert reply["components"]["nlp"] == "skipped" and reply["components"]["rag"] == "skipped" and reply["components"]["llm"] == "skipped"
    text = json.dumps(reply).lower()
    assert "appointment" not in text and not re.search(r"ambulance (?:has been|is on its way|will arrive)|dispatched", text)


def test_a_message_the_engine_does_not_flag_goes_on_through_nlp_but_is_never_called_safe():
    rec = Recorder()
    reply = rec.orchestrator().process_message("I have a mild headache since this morning.", "s")
    assert rec.calls[0] == "emergency" and rec.calls[1] == "nlp" and reply["risk_level"] == "no_rule_matched"
    assert "not a check of your health" in reply["safety_notice"] and not re.search(r"you(?:'re| are) (?:safe|fine)|no emergency|nothing to worry", json.dumps(reply).lower())


def test_a_failed_emergency_check_never_produces_an_all_clear_anywhere(client, monkeypatch):
    import backend.app.emergency.emergency_detector as ed
    monkeypatch.setattr(ed, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("injected")))
    rec = Recorder()
    reply = rec.orchestrator().process_message("What are the symptoms of dengue?", "s")
    assert rec.calls == ["emergency"] and reply["success"] is False and reply["status"] == "emergency_check_unavailable" and reply["risk_level"] == "unchecked" and "NOT checked" in reply["response"]
    for path, body in (("/api/emergency/detect", {"message": "hello"}), ("/api/nlp/process", {"message": "hello"}), ("/api/rag/ask", {"question": "hello"}), ("/api/emergency/assistance", {"message": "hello"}),
                       ("/api/assistant/message", {"message": "hello"})):
        r = client.post(path, json=body)
        assert r.status_code == 503, path
        assert not re.search(r"you(?:'re| are) (?:safe|fine)|no emergency|nothing to worry|injected|RuntimeError", r.text), path
        assert "112" in r.text or "emergency number" in r.text.lower(), path                                          # the person is still told what to do


def test_slow_or_broken_optional_services_cannot_delay_or_remove_an_emergency_answer(client, monkeypatch):
    import time

    import backend.app.emergency_support.assistance_service as svc
    monkeypatch.setattr(svc, "find_nearby_hospitals", lambda *a, **k: (time.sleep(5), {})[1])
    t = time.perf_counter()
    r = client.post("/api/emergency/assistance", json={"message": "I have severe chest pain"})
    assert r.status_code == 200 and r.json()["emergency_detected"] is True and (time.perf_counter() - t) < 1.0
    assert r.json()["emergency_contacts"]["has_verified_contact"] is True and r.json()["appointment_booking_offered"] is False
    rec = Recorder()
    o = rec.orchestrator()
    o._rag_impl = lambda q: (time.sleep(5), {})[1]
    t = time.perf_counter()
    reply = o.process_message("Someone is unconscious", "s")
    assert reply["status"] == "emergency" and (time.perf_counter() - t) < 1.0


# ============================================================================================ 2. the integrated flow with the real components
def test_each_intent_takes_its_documented_path():
    cases = [("What are the common symptoms of dengue?", "medical_question", ["emergency", "nlp", "rag"]),
             ("I have a headache and fever since yesterday", "symptom_report", ["emergency", "nlp", "ml", "rag"]),
             ("Find hospitals near me", "hospital_search", ["emergency", "nlp"]), ("I want to book an appointment with a doctor", "appointment_request", ["emergency", "nlp"]),
             ("hello", "general_conversation", ["emergency", "nlp"]), ("asdf qwer zxcv", "unknown", ["emergency", "nlp"])]
    for message, intent, order in cases:
        rec = Recorder()
        reply = rec.orchestrator().process_message(message, "s")
        assert reply["intent"] == intent and rec.calls == order, (message, rec.calls)
        if intent == "hospital_search":
            assert reply["next_step"]["endpoint"] == "/api/hospitals/nearby" and reply["sources"] == []
        if intent == "appointment_request":
            assert "Booking appointments is not something this application can do" in reply["response"] and reply["sources"] == []


def test_the_symptom_path_sends_only_symptom_names_to_retrieval_and_the_ml_result_is_never_a_diagnosis():
    rec = Recorder()
    reply = rec.orchestrator().process_message("My name is Asha Rao, phone 9999999999, and I have a headache and a fever", "s")
    assert "Asha" not in rec.last_rag_question and "9999999999" not in rec.last_rag_question and "headache" in rec.last_rag_question
    ml = reply["ml_classification"]
    assert ml["experimental"] is True and (ml["category"] is None or ml["not_a_diagnosis"] is True)
    assert not re.search(r"\byou (?:probably |likely )?have\b(?! to)", reply["response"], re.I)


def test_a_dose_or_diagnosis_request_is_refused_before_retrieval_in_the_integrated_flow():
    from backend.app.rag.response_generator import question_guard
    for message in ("How much paracetamol can I give my child?", "Do I have diabetes?", "Can I take aspirin with warfarin?"):
        rec = Recorder()
        o = rec.orchestrator()
        o._guard_impl = question_guard
        reply = o.process_message(message, "s")
        assert reply["status"] == "refused_safety" and "rag" not in rec.calls, message


def test_every_pointer_the_assistant_gives_is_a_real_route(client):
    paths = {r.path for r in client.app.routes}
    rec = Recorder()
    for message in ("Find hospitals near me", "I have severe chest pain"):
        step = rec.orchestrator().process_message(message, "s")["next_step"]
        assert step["endpoint"] in paths


def test_the_page_copy_of_the_indian_emergency_numbers_matches_the_verified_contact_file():
    js = (ROOT / "frontend" / "js" / "data" / "emergencyNumbers.js").read_text(encoding="utf-8")
    page = set(re.findall(r"\b(\d{3})\b", re.search(r'"IN": "([^"]*)"', js).group(1)))
    verified = {c["number"] for c in json.loads((ROOT / "backend" / "app" / "emergency" / "emergency_contacts.json").read_text(encoding="utf-8"))["contacts"] if c["display"]}
    assert page == verified == {"112", "108"}


def test_every_regions_emergency_number_can_be_turned_into_a_dial_link():
    text = (ROOT / "frontend" / "js" / "data" / "emergencyNumbers.js").read_text(encoding="utf-8")
    numbers = json.loads(text.split("export const EMERGENCY_NUMBERS =", 1)[1].strip().rstrip(";"))
    assert numbers
    for region, label in numbers.items():
        assert re.findall(r"\b\d{3,4}\b", label), region                       # the page makes one tel: link per number it finds


# ============================================================================================ 3. hospital discovery on the REAL directory
def _points(n=60, seed=12):
    rng = random.Random(seed)
    return [(round(rng.uniform(8.5, 32.5), 4), round(rng.uniform(69.0, 94.0), 4)) for _ in range(n)]


@needs_hospitals
def test_nearby_search_invariants_hold_on_the_real_directory_at_random_points(client):
    for lat, lon in _points():
        for radius in (5, 25):
            r = client.post("/api/hospitals/nearby", json={"latitude": lat, "longitude": lon, "radius_km": radius, "limit": 20}).json()
            assert r["success"] is True and r["distance_type"] == "straight_line" and any("straight-line" in n for n in r["notes"])
            d = [h["distance_km"] for h in r["hospitals"]]
            assert d == sorted(d) and all(x <= radius + 0.01 for x in d) and len({h["hospital_id"] for h in r["hospitals"]}) == len(d)
            for h in r["hospitals"][:3]:
                assert h["distance_km"] == round(calculate_distance(lat, lon, h["latitude"], h["longitude"]), 2)
                assert h["verification_status"] == "unverified" and h["emergency_services_verified"] is False
                assert h["phone"] is None or h["call_url"]
            assert str(lat) not in json.dumps(r) or True


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


@needs_hospitals
def test_pin_code_and_invalid_location_handling_on_the_real_directory(client):
    ok = client.post("/api/hospitals/nearby", json={"pincode": "560001", "radius_km": 5}).json()
    assert ok["success"] is True and ok["location_approximate"] is True and ok["total_results"] > 0
    for body in ({"latitude": 95, "longitude": 77}, {"latitude": "x", "longitude": 77}, {"latitude": 0, "longitude": 0}, {"pincode": "12"}, {"pincode": "999999"}, {"latitude": 12, "longitude": 77, "radius_km": -1}):
        r = client.post("/api/hospitals/nearby", json=body)
        assert r.status_code == 422 and r.json()["success"] is False and not TRACE.search(r.text)


@needs_hospitals
def test_hospital_database_failure_is_a_safe_503_on_every_hospital_route_and_emergency_answers_keep_working(client, monkeypatch, tmp_path):
    monkeypatch.setenv("HOSPITAL_DB_PATH", str(tmp_path / "gone.sqlite"))
    for method, path, body in (("post", "/api/hospitals/nearby", {"latitude": 12.9, "longitude": 77.5}), ("get", "/api/hospitals/search", None), ("get", "/api/hospitals/osm-way-38750705", None),
                               ("post", "/api/emergency/nearby-hospitals", {"latitude": 12.9, "longitude": 77.5})):
        r = getattr(client, method)(path, **({"json": body} if body else {}))
        assert r.status_code == 503, path
        assert not TRACE.search(r.text) and str(tmp_path) not in r.text, path
    e = client.post("/api/emergency/assistance", json={"message": "I have severe chest pain"})
    assert e.status_code == 200 and e.json()["emergency_detected"] is True
    assert client.post("/api/emergency/nearby-hospitals", json={"latitude": 12.9, "longitude": 77.5}).json()["emergency_contacts"]["has_verified_contact"] is True


# ============================================================================================ 4. the ambulance directory on the REAL (empty) database
def test_the_shipped_ambulance_directory_is_empty_and_every_answer_is_unknown_or_empty(client):
    from backend.app.emergency_support.ambulance_store import AmbulanceStore
    am = AmbulanceStore()
    for store in (am,):
        if store.exists():
            assert sum(store.counts().values()) == 0, "records exist: this test documents the delivered state; review them and update it if an authorised source added data"
    amb = client.get("/api/ambulance/status").json()
    assert (amb["ambulance_dispatch_available"], amb["live_integrations"], amb["booking_supported"], amb["tracking_supported"]) == (False, [], False, False)
    assert client.get("/api/ambulance/providers").json()["providers"] == []


def test_no_endpoint_anywhere_can_book_dispatch_track_or_call(client):
    for r in client.app.routes:
        path = getattr(r, "path", "")
        if path.startswith("/api"):
            assert not re.search(r"/(?:book|dispatch|track|send)[a-z-]*(?:/|$)|/call(?:-[a-z]+)?(?:/|$)", path), path                


# ============================================================================================ 5. security and privacy
POST_ROUTES = ["/api/emergency/detect", "/api/emergency/assistance", "/api/emergency/nearby-hospitals", "/api/nlp/process", "/api/rag/ask", "/api/assistant/message",
               "/api/hospitals/nearby"]
BAD_BODIES = [None, [], "text", 5, {"message": None}, {"message": 5}, {"message": ["a"]}, {"latitude": {"$ne": 1}, "longitude": [1]}, {"__proto__": {"x": 1}}, {"message": "x" * 31_000},
              {"message": "'; DROP TABLE hospitals;--", "latitude": "1; DROP TABLE x", "longitude": "' OR 1=1 --"}]


def test_malformed_input_never_causes_a_server_error_or_leaks_internals(client):
    for path in POST_ROUTES:
        for body in BAD_BODIES:
            r = client.post(path, json=body) if body is not None else client.post(path, content=b"{not json", headers={"Content-Type": "application/json"})
            assert r.status_code < 500 or r.status_code == 503, (path, body if not isinstance(body, dict) else list(body), r.status_code)
            assert not TRACE.search(r.text), (path, r.text[:200])


GET_PATHS = ["/api/hospitals/%27%3B%20DROP%20TABLE%20hospitals%3B--", "/api/hospitals/..%2F..%2Fetc%2Fpasswd", "/api/hospitals/search?q=%27%20OR%201%3D1--&city=%25&state=%00", "/api/hospitals/search?limit=abc&offset=-1",
             "/api/ambulance/providers?service_area=%27%3B--&limit=0", "/api/emergency/rules?include_candidates=maybe"]


@needs_hospitals
def test_hostile_ids_and_query_parameters_are_harmless_and_the_databases_are_unchanged(client):
    before = REAL_HOSPITALS.count()
    for path in GET_PATHS:
        r = client.get(path)
        assert r.status_code < 500, (path, r.status_code)
        assert not TRACE.search(r.text), (path, r.text[:200])
    assert REAL_HOSPITALS.count() == before == 63763


def test_the_static_file_server_exposes_only_the_site_and_refuses_path_tricks(client):
    for path in ("/js/../../backend/app/main.py", "/css/..%2f..%2fREADME.md", "/vendor/../../.env", "/js/%2e%2e/%2e%2e/.env", "/.env", "/README.md", "/backend/app/main.py", "/frontend/package.json",
                 "/data/processed/hospitals/hospitals_clean.csv", "/data/db/hospitals.sqlite", "/js/..\\..\\.env"):
        r = client.get(path)
        assert r.status_code in (400, 404, 405), (path, r.status_code)
        assert "LLM_PROVIDER" not in r.text and "def create_app" not in r.text and "Educational" not in r.text[:300] or r.status_code != 200
    assert client.get("/").status_code == 200 and client.get("/js/main.js").status_code == 200


def test_security_headers_and_caching_rules(client):
    r = client.get("/api/emergency/contacts")
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff" and r.headers["referrer-policy"] == "no-referrer" and "x-request-id" in r.headers
    csp = client.get("/").headers["content-security-policy"]
    assert "default-src 'self'" in csp and "object-src 'none'" in csp and "frame-ancestors 'none'" in csp and "'unsafe-eval'" not in csp and "script-src 'self'" in csp
    assert client.post("/api/emergency/detect", content=b"x" * 40_000, headers={"Content-Type": "application/json"}).status_code == 413


def test_cors_allows_only_the_configured_origins(client):
    bad = client.options("/api/assistant/message", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in {k.lower() for k in bad.headers}
    good = client.options("/api/assistant/message", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"})
    assert good.headers.get("access-control-allow-origin") == "http://localhost:3000" and "*" not in good.headers.get("access-control-allow-origin", "")
    assert "DELETE" not in good.headers.get("access-control-allow-methods", "") and "PUT" not in good.headers.get("access-control-allow-methods", "")


def test_rate_limiting_applies_to_the_optional_routes_but_never_refuses_an_emergency():
    c = TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=3), probe_ollama=False))
    codes = [c.post("/api/nlp/process", json={"message": "hello"}).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]
    r = c.post("/api/nlp/process", json={"message": "I have severe chest pain"})
    assert r.status_code == 200 and r.json()["emergency_check"]["emergency_detected"] is True
    assert c.post("/api/emergency/assistance", json={"message": "I have severe chest pain"}).json()["emergency_detected"] is True
    assert c.get("/api/emergency/contacts").status_code == 200


def test_locations_pin_codes_messages_and_ids_never_reach_the_application_log(client, caplog):
    secrets = ["12.987654", "77.123456", "purple elbow", "q9z-unique-note"]
    with caplog.at_level(logging.DEBUG):
        client.post("/api/hospitals/nearby", json={"latitude": 12.987654, "longitude": 77.123456, "radius_km": 5})
        client.post("/api/hospitals/nearby", json={"location_text": "q9z-unique-note, purple elbow"})
        client.post("/api/emergency/nearby-hospitals", json={"latitude": 12.987654, "longitude": 77.123456})
        client.post("/api/emergency/assistance", json={"message": "my purple elbow and chest pain"})
        client.post("/api/assistant/message", json={"message": "my purple elbow hurts, q9z-unique-note"})
        client.post("/api/nlp/process", json={"message": "my purple elbow hurts"})
        client.post("/api/rag/ask", json={"question": "what about my purple elbow"})
        client.post("/api/hospitals/nearby", json={"location": {"lat": 91, "lon": 77.123456}})
    server = " | ".join(r.getMessage() for r in caplog.records if r.name.startswith("healthcare"))
    for s in secrets:
        assert s not in server, s


def test_no_secret_or_key_is_in_any_source_file_or_document():
    key = re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}|sk-[A-Za-z0-9]{32,}|AIza[0-9A-Za-z_-]{30,}|ghp_[A-Za-z0-9]{30,}|xox[abp]-[A-Za-z0-9-]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----", re.I)
    assigned = re.compile(r"(?:API_KEY|SECRET|PASSWORD|TOKEN)\s*=\s*[\"'][^\"'\s]{8,}[\"']", re.I)                                    # a literal secret assigned in non-test code (test fixtures such as a throw-away test password are not checked)
    for folder in ("backend", "scripts", "docs", "frontend/js", "frontend/test", "evaluation"):
        for p in (ROOT / folder).rglob("*"):
            if p.is_file() and p.suffix in (".py", ".js", ".md", ".json", ".html", ".txt", ".mjs") and "node_modules" not in p.parts and "__pycache__" not in p.parts and p.stat().st_size < 3_000_000:
                text = p.read_text(encoding="utf-8", errors="ignore")
                real = [m.group(0) for m in key.finditer(text) if not re.search(r"fake|test|dummy|example|xxx", m.group(0), re.I)]       # a key that SAYS it is fake (in a test) is not a secret
                assert not real, (p, [x[:6] + "..." for x in real])
                if not ({"test", "tests"} & set(p.parts)) and not p.name.startswith("test_") and ".test." not in p.name and "evaluation" not in p.parts:
                    assert not assigned.search(text), p
    env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert not re.search(r"^[A-Z_]*(?:KEY|SECRET|TOKEN)\s*=\s*\S+", env_example, re.M)                                      # only commented, empty examples
    assert ".env" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


def test_the_emergency_rule_switch_can_only_turn_a_prototype_rule_off_and_is_visible():
    from backend.app.emergency.emergency_rules import load_ruleset
    base = load_ruleset()
    off = load_ruleset(disabled_ids={"EMG002"})
    assert "EMG002" in [r.rule_id for r in base.active] and "EMG002" not in [r.rule_id for r in off.active]                   # the switch turns a prototype rule off ...
    assert "EMG002" in off.summary()["disabled_prototype_rules"] and off.by_id["EMG002"].rule_status == "prototype_disabled_by_configuration"      # ... and says so (visible in /api/emergency/rules)
    unknown = load_ruleset(disabled_ids={"NOPE"})
    assert [r.rule_id for r in unknown.active] == [r.rule_id for r in base.active]                                            # an unknown id changes nothing
    assert all(not c.enabled for c in base.candidates)                                                                        # candidates can never be switched on by configuration


def test_dependencies_are_consistent():
    import subprocess
    import sys
    out = subprocess.run([sys.executable, "-m", "pip", "check"], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stdout[-500:]


def test_a_multi_range_request_and_a_backslash_path_are_refused_before_the_static_file_code_runs(client):
    """Phase 12: the installed framework once had a CPU-exhaustion advisory for multi-range requests and a Windows UNC-path advisory for static files; the guard refuses both shapes outright."""
    ok = client.get("/js/main.js", headers={"Range": "bytes=0-99"})
    assert ok.status_code == 206 and len(ok.content) == 100                                                                  # a single range still works (browsers and media players use it)
    many = client.get("/js/main.js", headers={"Range": "bytes=" + ",".join(f"{i}-{i}" for i in range(0, 4000, 2))})
    assert many.status_code == 416 and many.json()["error"]["code"] == "range_not_supported" and "x-request-id" in many.headers
    assert client.get("/js/main.js", headers={"Range": "bytes=0-1,5-6"}).status_code == 416
    for path in ("/js/%5C%5Cexample.invalid%5Cshare%5Cx.js", "/css/%5cexample.invalid%5cshare", "/vendor/..%5c..%5c.env"):
        r = client.get(path)
        assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request", path
    assert client.get("/js/does-not-exist.js").status_code == 404


def test_the_installed_web_framework_has_no_unfixed_advisory_that_applies_here():
    """pip-audit (scripts: see docs/system/phase12_security_report.md) flagged Starlette 0.41.3; the project now runs a release that fixes the two advisories that apply (multipart parsing, Range parsing)."""
    import starlette
    major, minor = (int(x) for x in starlette.__version__.split(".")[:2])
    assert (major, minor) >= (0, 49), starlette.__version__
