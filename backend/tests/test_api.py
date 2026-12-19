"""The web application itself: limits, errors, health, headers, privacy, the live map search and the site it serves. No server, no network, no model."""
import logging
import time

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.limiter import RateLimiter
from backend.app.main import create_app
from backend.app.places import Facility, LocatorResult

SECRET = "my private symptom zebra-quartz-77"
HERE = {"lat": 12.971634, "lon": 77.594612}


def facility(name, km=0.5, direction="NE", **kw):
    return Facility(name=name, kind="hospital", lat=12.9730, lon=77.5960, distance_km=km, direction=direction, **kw)


class FakeLocator:
    """Stands in for the live map search: no network, records every call."""

    def __init__(self, ok=True, error="", center=None):
        self.facilities = [facility("City General Hospital", 0.5, "NE", phone="080 1234 5678", is_24_7=True, emergency_dept=True, address="MG Road, Bengaluru"),
                           facility("Metro Hospital", 1.8, "E", open_now=True, rating=4.1)]
        self.ok, self.error, self.center, self.calls = ok, error, center, []

    def _result(self, kind):
        return LocatorResult(self.ok, list(self.facilities) if self.ok else [], kind=kind, radius_m=3000, error=self.error, center=self.center, source="Test Maps", provider="test",
                             fallback={"maps_search": f"https://maps.example/search/{kind}"})

    def nearby(self, lat, lon, kind="hospital", limit=5, emergency=False, budget_s=20.0):
        self.calls.append(("nearby", lat, lon, kind, limit, emergency, budget_s))
        return self._result(kind)

    def near_place(self, place, kind="hospital", region="ANY", limit=5, emergency=False, budget_s=25.0):
        self.calls.append(("near_place", place, kind, region, limit, emergency, budget_s))
        return self._result(kind)


def make(locator=None, **cfg):
    settings = Settings(warmup=False, rate_limit_per_min=cfg.pop("rate_limit_per_min", 0), **cfg)
    return TestClient(create_app(locator=locator or FakeLocator(), settings=settings, probe_ollama=False))


# ------------------------------------------------------------------ validation and errors
@pytest.mark.parametrize("payload", [{}, {"place": "Pune", "location": HERE}, {"place": "Pune", "kind": "casino"}, {"place": "Pune", "region": "MARS"}, {"place": "Pune", "extra": 1},
                                     {"location": {"lat": 91, "lon": 0}}, {"location": {"lat": 0, "lon": 0}}, {"location": {"lat": "x", "lon": 1}}, {"place": "x"}])
def test_bad_map_requests_are_rejected_with_422(payload):
    assert make().post("/api/hospitals/nearby", json=payload).status_code == 422


def test_validation_errors_do_not_echo_what_was_sent():
    r = make().post("/api/hospitals/nearby", json={"place": SECRET, "region": SECRET, "location": {"lat": 999.123456, "lon": 1}})
    assert r.status_code == 422 and SECRET not in r.text and "999.123456" not in r.text


def test_an_oversized_body_is_refused_before_it_is_read():
    r = make().post("/api/assistant/message", content=b"{" + b" " * 40_000 + b"}", headers={"content-type": "application/json"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


def test_unknown_routes_and_wrong_methods_use_the_same_error_shape():
    client = make()
    assert client.get("/api/nope").json()["error"]["code"] == "not_found"
    assert client.get("/api/assistant/message").json()["error"]["code"] == "method_not_allowed"


def test_the_removed_first_version_endpoints_are_gone():
    client = make()
    for path in ("/api/chat", "/api/emergency/check"):
        assert client.post(path, json={"message": "hello"}).status_code == 404, path


# ------------------------------------------------------------------ rate limit
def test_rate_limit_returns_429_with_retry_after():
    client = make(rate_limit_per_min=3)
    codes = [client.post("/api/hospitals/nearby", json={"location": HERE}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]
    r = client.post("/api/hospitals/nearby", json={"location": HERE})
    assert r.json()["error"]["code"] == "rate_limited" and int(r.headers["retry-after"]) >= 1


def test_the_sliding_window_forgets_old_requests():
    now = [0.0]
    rl = RateLimiter(2, window_s=60, clock=lambda: now[0])
    assert rl.check("a")[0] and rl.check("a")[0] and not rl.check("a")[0]
    assert rl.check("b")[0]                                                           # another client is unaffected
    now[0] = 61
    assert rl.check("a")[0]


# ------------------------------------------------------------------ the live map search
def test_nearby_by_position_and_by_place():
    loc = FakeLocator(center={"name": "Koramangala, Bengaluru", "lat": 12.93, "lon": 77.62})
    client = make(loc)
    r = client.post("/api/hospitals/nearby", json={"location": HERE, "kind": "pharmacy", "limit": 2, "emergency": True})
    assert r.status_code == 200 and r.json()["ok"] and "notes" not in r.json() and r.json()["source"] == "Test Maps"
    assert loc.calls[0] == ("nearby", HERE["lat"], HERE["lon"], "pharmacy", 2, True, 12.0)
    client.post("/api/hospitals/nearby", json={"place": "Koramangala", "region": "in"})
    assert loc.calls[1][:4] == ("near_place", "Koramangala", "hospital", "IN")


def test_a_failed_lookup_hides_provider_details_but_keeps_the_maps_link():
    client = make(FakeLocator(ok=False, error="google: quota exceeded KEY=abc"))
    body = client.post("/api/hospitals/nearby", json={"location": HERE}).json()
    assert body["ok"] is False and body["error"] == "lookup_failed" and "quota" not in str(body) and body["fallback"]["maps_search"]


def test_a_place_that_does_not_exist_is_reported_as_such():
    client = make(FakeLocator(ok=False, error="could not find the place 'zzzz'"))
    assert client.post("/api/hospitals/nearby", json={"place": "zzzz"}).json()["error"] == "place_not_found"


def test_a_successful_lookup_never_carries_provider_error_text():
    client = make(FakeLocator(ok=True, error="overpass: HTTP 502 from https://overpass.example/?key=SECRET"))
    body = client.post("/api/hospitals/nearby", json={"location": HERE}).json()
    assert body["ok"] is True and body["facilities"] and body["error"] == "" and "502" not in str(body) and "SECRET" not in str(body)


def test_the_map_search_is_built_once_and_only_when_first_needed(monkeypatch):
    from backend.app.api import hospital_routes
    built = []
    monkeypatch.setattr(hospital_routes, "get_locator", lambda cfg: built.append(cfg) or FakeLocator())
    client = TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=0), probe_ollama=False))
    assert built == []
    for _ in range(3):
        assert client.post("/api/hospitals/nearby", json={"location": HERE}).status_code == 200
    assert len(built) == 1


# ------------------------------------------------------------------ health, start-up, headers, CORS
def test_health_reports_components_without_secrets():
    client = make(google_maps_api_key="AIza-SECRET-KEY")
    body = client.get("/api/health").json()
    assert body["ready"] is True and body["emergency_detection"] == "always available"
    assert body["components"]["maps"]["google_key_configured"] is True and body["components"]["maps"]["providers_in_order"][0] == "google"
    assert "AIza-SECRET-KEY" not in client.get("/api/health").text


def test_health_reports_whether_the_knowledge_base_is_there(monkeypatch, tmp_path):
    monkeypatch.setenv("RAG_KB_DIR", str(tmp_path))
    body = make().get("/api/health").json()
    assert body["components"]["retrieval_index"] == {"present": False} and body["status"] == "degraded"
    (tmp_path / "chroma_db").mkdir()
    (tmp_path / "chroma_db" / "chroma.sqlite3").write_bytes(b"x")
    assert make().get("/api/health").json()["components"]["retrieval_index"] == {"present": True}


def test_health_says_which_sentence_checker_is_in_use(tmp_path):
    (tmp_path / "model.safetensors").write_bytes(b"x")
    on = make(nli_model_dir=str(tmp_path)).get("/api/health").json()["components"]["sentence_checker"]
    assert on == {"mode": "auto", "meaning_model_on_disk": True, "in_use": "meaning-based"}
    off = make(nli_model_dir=str(tmp_path / "nowhere")).get("/api/health").json()["components"]["sentence_checker"]
    assert off["in_use"] == "word-based" and off["meaning_model_on_disk"] is False
    forced = make(nli_model_dir=str(tmp_path), grounding="lexical").get("/api/health").json()["components"]["sentence_checker"]
    assert forced["in_use"] == "word-based"


def test_health_says_degraded_when_ollama_is_unreachable(monkeypatch):
    import requests

    from backend.app.api import health_routes

    def down(*a, **k):
        raise requests.exceptions.ConnectionError("refused")
    monkeypatch.setattr(health_routes.requests, "get", down)
    app = create_app(settings=Settings(warmup=False), probe_ollama=True)
    body = TestClient(app).get("/api/health").json()
    assert body["status"] == "degraded" and body["components"]["language_model"]["reachable"] is False


def wait_until_ready(app):
    with TestClient(app):
        for _ in range(300):
            if app.state.ready:
                return
            time.sleep(0.02)
    raise AssertionError("the app never became ready")


@pytest.mark.parametrize("fails", [False, True])
def test_start_up_loads_the_components_and_the_local_model_in_the_background(monkeypatch, fails):
    from backend.app.assistant import assistant_orchestrator
    from backend.app.llm import ollama
    from backend.app.nlp import nlp_pipeline
    done = []

    def load(cfg):
        done.append("model")
        if fails:
            raise ConnectionError("ollama is not running")
    monkeypatch.setattr(assistant_orchestrator, "_orchestrator", type("O", (), {"warm": lambda self: done.append("components") or {}})())
    monkeypatch.setattr(nlp_pipeline, "process_user_message", lambda m: None)
    monkeypatch.setattr(ollama, "load_model", load)
    app = create_app(settings=Settings(warmup=True), probe_ollama=False)
    wait_until_ready(app)
    assert done == ["components", "model"] and app.state.warmup_error == ("ConnectionError" if fails else None)


def test_health_tells_the_page_the_message_limit():
    assert make(max_message_chars=777).get("/api/health").json()["limits"] == {"max_message_chars": 777}


def test_every_response_is_uncacheable_and_has_a_request_id():
    client = make()
    r = client.get("/api/health", headers={"X-Request-ID": "abc-123"})
    assert r.headers["x-request-id"] == "abc-123" and r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/health", headers={"X-Request-ID": "bad id\twith junk"}).headers["x-request-id"] != "bad id\twith junk"


def test_cors_allows_the_dev_page_and_refuses_other_origins():
    client = make()
    ok = client.options("/api/hospitals/nearby", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                                                          "Access-Control-Request-Headers": "content-type"})
    assert ok.status_code == 200 and ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    bad = client.options("/api/hospitals/nearby", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers
    plain = client.post("/api/hospitals/nearby", json={"location": HERE}, headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in plain.headers


def test_the_api_documentation_is_served():
    paths = make().get("/openapi.json").json()["paths"].keys()
    assert paths >= {"/api/assistant/message", "/api/health", "/api/hospitals/nearby", "/api/emergency/detect"}


# ------------------------------------------------------------------ privacy
def test_nothing_the_user_typed_or_shared_reaches_the_logs(caplog):
    caplog.set_level(logging.DEBUG)
    client = make(FakeLocator(ok=False, error=SECRET))
    client.post("/api/hospitals/nearby", json={"location": HERE})
    client.post("/api/hospitals/nearby", json={"place": SECRET})
    client.post("/api/hospitals/nearby", json={"location": {"lat": 999.5, "lon": 1}})
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert logged and "healthcare.api" in {r.name for r in caplog.records}
    for private in (SECRET, "12.9716", "77.5946", "999.5"):
        assert private not in logged


# ------------------------------------------------------------------ the web site: the same server serves frontend/
def test_the_home_page_is_served_with_a_content_security_policy_and_no_stale_caching():
    r = make().get("/")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html") and '<div id="root">' in r.text
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "object-src 'none'" in csp and "frame-ancestors 'none'" in csp and "https://tile.openstreetmap.org" in csp
    assert r.headers["cache-control"] == "no-cache"                                  # files may be kept, but must be re-checked


def test_scripts_and_styles_are_served_with_types_a_browser_accepts():
    client = make()
    js = client.get("/js/main.js")
    assert js.status_code == 200 and js.headers["content-type"].startswith("text/javascript")
    assert client.get("/js/app.js").headers["content-type"].startswith("text/javascript")
    assert client.get("/css/styles.css").headers["content-type"].startswith("text/css")
    assert client.get("/vendor/leaflet/leaflet.js").status_code == 200
    assert client.get("/favicon.svg").headers["content-type"].startswith("image/svg")


@pytest.mark.parametrize("path", ["/package.json", "/package-lock.json", "/node_modules/vitest/package.json", "/test/helpers.js", "/e2e/smoke.mjs",
                                  "/js/../package.json", "/js/%2e%2e/package.json", "/css/../js/main.js/../../package.json", "/.env", "/backend/app/main.py"])
def test_only_the_public_parts_of_the_frontend_folder_are_served(path):
    r = make().get(path)
    assert r.status_code == 404 and "workspace" not in r.text and "vitest" not in r.text


def test_the_api_still_answers_in_json_next_to_the_site():
    client = make()
    assert client.get("/api/nope").json()["error"]["code"] == "not_found"
    assert client.get("/api/assistant/message").json()["error"]["code"] == "method_not_allowed"     # the site does not swallow API mistakes
    h = client.get("/api/health")
    assert h.headers["cache-control"] == "no-store" and "content-security-policy" in h.headers


def test_the_interactive_api_docs_are_exempt_from_the_policy_because_they_load_scripts_from_a_cdn():
    assert "content-security-policy" not in make().get("/docs").headers
