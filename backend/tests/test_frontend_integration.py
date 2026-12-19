"""Frontend and backend integration: what the web site depends on, pinned from both sides.

WHAT THESE CHECK. (1) Every address the site's single API service (frontend/js/api.js) calls is a route the application really registers, with the
right method. (2) The recorded server answers the site's tests use (frontend/test/fixtures/api_*.json) still have the shape the server produces now,
so a change on this side fails here instead of on somebody's screen. (3) The server's error answers carry a readable `error.message` whatever the route.
(4) The files the site is made of are served, and follow the project's design and launch rules (no gradients, no pill shapes, no emoji, no dashes
as punctuation, no animation tied to scrolling or the cursor, no fake counters, a favicon, a privacy page and a terms page, no "made with" tag).
WHAT PASSING DOES NOT MEAN. Nothing about the medical content, and nothing about how the pages look: that is what the browser test and a person are for.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.hospitals.hospital_store import DEFAULT_DB as HOSPITAL_DB, HospitalStore
from backend.app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
FRONTEND = ROOT / "frontend"
FIXTURES = FRONTEND / "test" / "fixtures"
needs_hospitals = pytest.mark.skipif(not HospitalStore(HOSPITAL_DB).available(), reason="the hospital database has not been built (python -m backend.app.hospitals.build_hospital_db)")
BLR = {"latitude": 12.9716, "longitude": 77.5946}
HID = "osm-way-38750705"


@pytest.fixture(scope="module")
def app():
    return create_app(settings=Settings(warmup=False, rate_limit_per_min=0), probe_ollama=False)


@pytest.fixture(scope="module")
def client(app):
    return TestClient(app)


def js_files() -> list[Path]:
    return sorted((FRONTEND / "js").rglob("*.js"))


# ============================================================================================ 1. the addresses the site calls are registered routes
def frontend_calls() -> set[tuple[str, str]]:
    """(METHOD, path with {} for every parameter) for each call in js/api.js."""
    text = (FRONTEND / "js" / "api.js").read_text(encoding="utf-8")
    calls = set()
    for method, path in re.findall(r"\b(get|post)\(\s*[`'](/api/[^`']+)[`']", text):
        calls.add((method.upper(), path))
    for path, method in re.findall(r"request\(\s*'(/api/[^']+)'\s*,\s*\{\s*method:\s*'(GET|POST)'", text):
        calls.add((method, path))
    normalised = set()
    for method, path in calls:
        path = re.sub(r"\$\{query\([^}]*\)\}", "", path)          # the optional ?filters
        path = re.sub(r"\$\{[^}]+\}", "{}", path)                  # ${enc(id)} and ${provider}
        normalised.add((method, path))
    return normalised


def registered_routes(app) -> set[tuple[str, str]]:
    found = set()
    for route in app.routes:
        methods = getattr(route, "methods", None)
        if methods:
            for m in methods - {"HEAD", "OPTIONS"}:
                found.add((m, re.sub(r"\{[^}]+\}", "{}", route.path)))
    return found


def test_the_site_calls_only_routes_the_application_registers(app):
    calls, registered = frontend_calls(), registered_routes(app)
    assert len(calls) >= 10, calls                                # the parser found the api object
    missing = sorted(c for c in calls if c not in registered)
    assert missing == [], f"api.js calls routes that do not exist: {missing}"


def test_every_phase_7_to_11_route_the_pages_need_is_called_by_the_service(app):
    needed = {
        ("POST", "/api/assistant/message"),
        ("GET", "/api/emergency/contacts"), ("GET", "/api/emergency/assistance-status"), ("POST", "/api/emergency/assistance"), ("POST", "/api/emergency/nearby-hospitals"),
        ("GET", "/api/ambulance/status"),
        ("POST", "/api/hospitals/nearby"), ("GET", "/api/hospitals/search"), ("GET", "/api/hospitals/{}"),
    }
    assert needed <= frontend_calls(), sorted(needed - frontend_calls())
    assert needed <= registered_routes(app), sorted(needed - registered_routes(app))


def test_no_page_or_state_file_holds_an_address_of_its_own():
    offenders = [str(p.relative_to(ROOT)) for p in js_files() if p.name != "api.js" and re.search(r"[`'\"]/api/", p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_the_server_address_comes_from_one_meta_tag_and_the_api_service_uses_it():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<meta name="api-base" content="[^"]*"', html)
    assert "document.querySelector('meta[name=\"api-base\"]')" in (FRONTEND / "js" / "api.js").read_text(encoding="utf-8")


# ============================================================================================ 2. the recorded answers still have the server's shape
def shape(value):
    if isinstance(value, dict):
        return {k: shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    return type(value).__name__


def fixture(name: str):
    return json.loads((FIXTURES / f"api_{name}.json").read_text(encoding="utf-8"))


def assert_same_shape(recorded, live, where):
    """The same keys with the same kinds of values. An empty list on either side matches any list (data differs between machines)."""
    if isinstance(recorded, dict) and isinstance(live, dict):
        assert recorded.keys() == live.keys(), f"{where}: keys differ: only recorded {sorted(recorded.keys() - live.keys())}, only live {sorted(live.keys() - recorded.keys())}"
        for key in recorded:
            assert_same_shape(recorded[key], live[key], f"{where}.{key}")
    elif isinstance(recorded, list) and isinstance(live, list):
        if recorded and live:
            assert_same_shape(recorded[0], live[0], f"{where}[0]")
    else:
        # a null may be a value here and a string there (an optional field): that is the same field
        assert recorded is None or live is None or type(recorded) is type(live) or {type(recorded), type(live)} <= {int, float}, f"{where}: {type(recorded).__name__} vs {type(live).__name__}"


DETERMINISTIC = [
    ("emergency_contacts", "GET", "/api/emergency/contacts", None, 200, False),
    ("ambulance_status", "GET", "/api/ambulance/status", None, 200, False),
    ("emergency_assistance", "POST", "/api/emergency/assistance", {"message": "I have severe chest pain"}, 200, False),
    ("emergency_assistance_clear", "POST", "/api/emergency/assistance", {"message": "I would like a recipe for lentil soup"}, 200, False),
    ("assistant_emergency", "POST", "/api/assistant/message", {"message": "I have severe chest pain right now"}, 200, False),
    ("assistant_greeting", "POST", "/api/assistant/message", {"message": "hello"}, 200, False),
    ("assistant_hospital", "POST", "/api/assistant/message", {"message": "find hospitals near me"}, 200, False),
    ("assistant_appointment", "POST", "/api/assistant/message", {"message": "I want to book an appointment"}, 200, False),
    ("assistant_dose_refusal", "POST", "/api/assistant/message", {"message": "How much paracetamol can I give my two-year-old child?"}, 200, False),
    ("assistant_rejected", "POST", "/api/assistant/message", {"message": "   "}, 422, False),
    ("emergency_nearby", "POST", "/api/emergency/nearby-hospitals", {**BLR, "limit": 3}, 200, True),
    ("hospitals_nearby", "POST", "/api/hospitals/nearby", {**BLR, "radius_km": 5, "limit": 3}, 200, True),
    ("hospitals_nearby_empty", "POST", "/api/hospitals/nearby", {"latitude": 25.0, "longitude": 60.0, "radius_km": 5, "limit": 3}, 200, True),
    ("hospitals_search", "GET", "/api/hospitals/search?city=Bengaluru&limit=3", None, 200, True),
    ("hospital_detail", "GET", f"/api/hospitals/{HID}", None, 200, True),
]


@pytest.mark.parametrize("name,method,path,body,status,needs_db", DETERMINISTIC, ids=[d[0] for d in DETERMINISTIC])
def test_the_recorded_answer_the_site_tests_use_still_has_the_servers_shape(client, name, method, path, body, status, needs_db):
    if needs_db and not HospitalStore(HOSPITAL_DB).available():
        pytest.skip("the hospital database has not been built")
    response = client.get(path) if method == "GET" else client.post(path, json=body)
    assert response.status_code == status
    assert_same_shape(fixture(name), response.json(), name)


def test_the_two_model_written_answers_were_recorded_with_the_fields_the_page_reads():
    for name in ("assistant_question", "assistant_symptom"):
        data = fixture(name)
        for key in ("response", "status", "intent", "answered", "sources", "warnings", "components", "emergency_check", "safety_notice", "disclaimer", "ml_classification", "understood", "session_id"):
            assert key in data, (name, key)
        for source in data["sources"]:
            assert {"n", "title", "organization", "url", "collected_date", "currency_note", "license", "cited_text"} <= source.keys()
    assert fixture("assistant_symptom")["ml_classification"].get("experimental") is True


# ============================================================================================ 3. errors are readable by the page
ERROR_CASES = [
    ("POST", "/api/hospitals/nearby", {"latitude": 999, "longitude": 0}, 422),
    ("POST", "/api/hospitals/nearby", {"latitude": 12.9, "longitude": 77.5, "location_text": "Pune"}, 422),
    ("POST", "/api/emergency/nearby-hospitals", {"pincode": "12"}, 422),
    ("POST", "/api/emergency/assistance", {"message": "   "}, 422),
    ("POST", "/api/assistant/message", {"message": "   "}, 422),
    ("POST", "/api/assistant/message", {"nonsense": 1}, 422),
    ("GET", "/api/hospitals/this-id-does-not-exist", None, 404),
    ("GET", "/api/definitely-not-a-route", None, 404),
    ("GET", "/api/hospitals/nearby", None, 405),
]


@pytest.mark.parametrize("method,path,body,status", ERROR_CASES, ids=[f"{m} {p} {s}" for m, p, _, s in ERROR_CASES])
def test_every_error_is_json_with_a_readable_message_and_no_internal_text(client, method, path, body, status):
    if path.startswith("/api/hospitals/this-id") and not HospitalStore(HOSPITAL_DB).available():
        pytest.skip("the hospital database has not been built")
    response = client.get(path) if method == "GET" else client.post(path, json=body)
    assert response.status_code == status, response.text[:300]
    assert response.headers["content-type"].startswith("application/json")
    assert response.json().get("success") is False                       # one shape for every error: {"success": false, "error": {code, message}}
    error = response.json().get("error")
    assert isinstance(error, dict) and isinstance(error.get("message"), str) and error["message"], response.text[:300]   # the page reads error.message
    assert not re.search(r"Traceback|\.py\b|sqlite|[A-Z]:\\|OperationalError|chromadb", response.text, re.I)


def test_an_id_with_slashes_or_odd_characters_never_reaches_a_server_error(client):
    for odd in ("a%2Fb", "..%2F..%2Fetc", "%00", "a%20b", "x" * 300, "'%3B%20DROP%20TABLE%20hospitals%3B--"):
        for suffix in ("",):
            response = client.get(f"/api/hospitals/{odd}{suffix}")
            assert response.status_code in (400, 404, 422), (odd, suffix, response.status_code)
            assert "Traceback" not in response.text


def test_a_rate_limited_answer_carries_retry_after_and_a_message():
    limited = TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=2), probe_ollama=False))
    codes = [limited.get("/api/hospitals/search").status_code for _ in range(5)]
    assert 429 in codes
    blocked = limited.get("/api/hospitals/search")
    assert blocked.status_code == 429 and blocked.headers.get("Retry-After") and blocked.json()["error"]["message"]


def test_the_assistant_emergency_check_failure_body_is_what_the_page_displays(client, monkeypatch):
    """The page shows the 503 body of /api/assistant/message as a reply. These are the fields it reads."""
    from backend.app.assistant import assistant_orchestrator as orchestrator

    def broken(_message):
        raise RuntimeError("engine down")

    from backend.app.assistant import AssistantOrchestrator, get_orchestrator
    failing = AssistantOrchestrator(emergency=broken)
    monkeypatch.setattr(client.app.state, "assistant_orchestrator", failing, raising=False)
    response = client.post("/api/assistant/message", json={"message": "I have severe chest pain"})
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "emergency_check_unavailable" and body["success"] is False and body["emergency_detected"] is False
    assert body["risk_level"] == "unchecked" and "NOT checked" in body["response"]
    assert not re.search(r"you are safe|no emergency|nothing to worry", body["response"], re.I)
    assert "emergency_check" in body and "components" in body
    assert orchestrator and get_orchestrator                              # (imported to prove the names the page's tests describe still exist)


# ============================================================================================ 4. the emergency numbers and the ambulance status agree
def test_the_numbers_in_every_emergency_answer_are_the_verified_contacts(client):
    verified = {c["number"] for c in client.get("/api/emergency/contacts").json()["contacts"]}
    assert verified == {"112", "108"}
    emergency = client.post("/api/assistant/message", json={"message": "I have severe chest pain right now"}).json()
    assert {c["number"] for c in emergency["emergency_check"]["emergency_contacts"]} == verified
    assistance = client.post("/api/emergency/assistance", json={"message": "I have severe chest pain"}).json()
    assert {c["number"] for c in assistance["emergency_contacts"]["contacts"]} == verified


def test_the_server_reports_no_ambulance_integration(client):
    status = client.get("/api/ambulance/status").json()
    assert status["ambulance_dispatch_available"] is False and status["booking_supported"] is False and status["tracking_supported"] is False and status["live_integrations"] == []


def test_the_ambulance_data_the_page_shows_as_empty_is_empty():
    """The empty state the page shows is true of the shipped database. If data is ever loaded, the pages need a second look, not a silent change."""
    import sqlite3
    for name, tables in (("ambulance.sqlite", ("providers",)),):
        db = HOSPITAL_DB.parent / name
        if not db.exists():
            pytest.skip(f"{name} has not been created")
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
        try:
            existing = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
            for table in tables:
                if table in existing:
                    assert con.execute(f"select count(*) from {table}").fetchone()[0] == 0, (name, table)
        finally:
            con.close()


# ============================================================================================ 5. the files the site is made of are served
@pytest.mark.parametrize("path,kind", [("/", "text/html"), ("/js/main.js", "javascript"), ("/js/api.js", "javascript"), ("/js/pages/emergencyPage.js", "javascript"), ("/js/pages/home.js", "javascript"), ("/css/styles.css", "text/css"), ("/favicon.svg", "svg")])
def test_the_site_files_are_served(client, path, kind):
    response = client.get(path)
    assert response.status_code == 200, path
    assert kind in response.headers["content-type"], (path, response.headers["content-type"])


def test_every_module_the_site_imports_exists_and_is_served(client):
    for source in js_files():
        for target in re.findall(r"from '(\.[^']+)'|import\('(\.[^']+)'\)", source.read_text(encoding="utf-8")):
            relative = target[0] or target[1]
            resolved = (source.parent / relative).resolve()
            assert resolved.exists(), f"{source.name} imports {relative}"
            url = "/" + resolved.relative_to(FRONTEND.resolve()).as_posix()
            assert client.get(url).status_code == 200, url


def test_the_page_loads_nothing_from_another_site_and_has_no_inline_script():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"<(?:script|link|img|iframe)[^>]+(?:src|href)=\"https?://", html)
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>\s*\S", html)          # no script with code inside it (the content-security-policy forbids it)
    for source in js_files():
        text = source.read_text(encoding="utf-8")
        assert not re.search(r"\b(?:import|from)\s*\(?\s*['\"]https?://", text), source.name


# ============================================================================================ 6. design and launch rules, as checks
def css() -> str:
    return (FRONTEND / "css" / "styles.css").read_text(encoding="utf-8")


def site_text() -> dict[str, str]:
    files = {str(p.relative_to(FRONTEND)): p.read_text(encoding="utf-8") for p in js_files()}
    files["index.html"] = (FRONTEND / "index.html").read_text(encoding="utf-8")
    files["css/styles.css"] = css()
    return files


def test_no_gradients_no_purple_and_no_pill_shapes_in_the_styles():
    text = css()
    assert "gradient" not in text.replace("no gradients", "").lower() or not re.search(r"(?:linear|radial|conic)-gradient\(", text)
    assert not re.search(r"(?:linear|radial|conic)-gradient\(", text)
    assert "purple" not in text.lower()
    assert not re.search(r"#(?:5b21b6|efe9ff|c4b0ff|2a1f4d)\b", text, re.I)
    assert not re.search(r"border-radius:\s*(?:999|9999)\w*", text)                  # a pill
    for match in re.finditer(r"border-radius:\s*(\d+)px", text):
        assert int(match.group(1)) <= 20, match.group(0)                              # small corners everywhere (the chat panel is the largest)


def test_buttons_are_never_pill_shaped():
    text = css()
    for selector in (".btn", ".btn.big", ".btn.small", ".chip-button", ".nav-link", ".btn-login", ".btn-signup", ".btn-logout", ".btn.send-round", ".tag", ".chip"):
        for block in re.finditer(re.escape(selector) + r"[^{]*\{([^}]*)\}", text):
            radius = re.search(r"border-radius:\s*([^;]+);", block.group(1))
            if radius:
                assert re.fullmatch(r"\d{1,2}px|var\(--radius(?:-sm)?\)", radius.group(1).strip()), (selector, radius.group(1))


def test_no_scroll_or_cursor_animation_and_only_loading_indicators_move():
    text = css()
    assert re.findall(r"@keyframes\s+([\w-]+)", text) == ["spin", "blink"]          # the spinner and the typing dots, nothing else
    assert "animation-timeline" not in text and "scroll-snap" not in text and "parallax" not in text.lower()
    assert "cursor: none" not in text
    for source, body in site_text().items():
        if source.endswith(".js"):
            assert not re.search(r"IntersectionObserver|mousemove|pointermove|requestAnimationFrame|parallax|addEventListener\(.wheel|scroll-driven", body), source


def test_no_emoji_and_no_dashes_as_punctuation_in_the_site_files():
    for source, body in site_text().items():
        assert not re.search("[\U0001F300-\U0001FAFF☀-➿⭐✅❓❗]", body), f"emoji in {source}"
        assert "—" not in body and "–" not in body, f"an em or en dash in {source}"


def test_no_made_with_tag_no_fake_counters_reviews_or_testimonials():
    for source, body in site_text().items():
        lowered = body.lower()
        for phrase in ("made with ai", "built with ai", "powered by ai", "made with claude", "generated by ai", "testimonial", "customers", "trusted by", "5-star", "five-star", "users served", "patients helped", "happy "):
            assert phrase not in lowered, f"{phrase!r} in {source}"
        assert not re.search(r"setInterval\([^)]*(?:count|\+\+)", body), source


def test_the_launch_pages_exist_the_favicon_is_linked_and_the_footer_links_to_the_legal_pages():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<link rel="icon"[^>]+href="favicon\.svg"', html) and (FRONTEND / "favicon.svg").read_text(encoding="utf-8").lstrip().startswith("<svg")
    router = (FRONTEND / "js" / "router.js").read_text(encoding="utf-8")
    for route in ("'/privacy': 'privacy'", "'/terms': 'terms'", "'/disclaimer': 'disclaimer'"):
        assert route in router
    footer = (FRONTEND / "js" / "components" / "siteFooter.js").read_text(encoding="utf-8")
    for link in ("hrefFor('privacy')", "hrefFor('terms')", "hrefFor('disclaimer')"):
        assert link in footer
    info = (FRONTEND / "js" / "pages" / "info.js").read_text(encoding="utf-8")
    assert "export function termsPage" in info and "export function privacyPage" in info


def test_the_site_never_contains_a_secret_or_a_key():
    for source, body in site_text().items():
        assert not re.search(r"AIza[0-9A-Za-z_-]{20,}|sk-ant-|ghp_[0-9A-Za-z]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY", body), source


# ============================================================================================ 7. the light and dark theme
TOKEN_BLOCKS = (re.compile(r"^:root \{.*?^\}", re.S | re.M), re.compile(r"^:root\[data-theme='dark'\] \{.*?^\}", re.S | re.M))


def token_names(block: str) -> set[str]:
    return set(re.findall(r"^\s*(--[\w-]+):", block, re.M))


def test_the_theme_script_is_served_and_runs_before_the_stylesheet(client):
    response = client.get("/js/theme-init.js")
    assert response.status_code == 200 and "javascript" in response.headers["content-type"]
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    assert html.index('src="js/theme-init.js"') < html.index('href="css/styles.css"')          # so the first paint already has the right colours
    assert not re.search(r"<script\b(?![^>]*\bsrc=)[^>]*>\s*\S", html)                          # still no inline script (the content-security-policy forbids it)
    assert "script-src 'self'" in client.get("/").headers["content-security-policy"]
    init = (FRONTEND / "js" / "theme-init.js").read_text(encoding="utf-8")
    assert "healthassist.theme" in init and "prefers-color-scheme: dark" in init and "data-theme" in init
    assert not re.search(r"\b(?:import|export)\b|fetch\(|XMLHttpRequest|innerHTML", init)


def test_the_light_and_dark_themes_define_the_same_tokens():
    text = css()
    light, dark = (m.search(text) for m in TOKEN_BLOCKS)
    assert light and dark
    light_names, dark_names = token_names(light.group(0)), token_names(dark.group(0))
    assert (light_names - {"--radius", "--radius-sm", "--font"}) == dark_names, sorted(light_names ^ dark_names)       # shape tokens are shared, every colour is defined twice
    for name in ("--bg", "--surface", "--surface-2", "--text", "--muted", "--border", "--primary", "--primary-hover", "--accent", "--accent-2", "--nav-bg", "--danger", "--warn-text", "--ok-text", "--info-text"):
        assert name in light_names, name
    assert "color-scheme: light" in light.group(0) and "color-scheme: dark" in dark.group(0)


def test_the_palette_is_the_one_that_was_asked_for():
    text = css()
    light, dark = (m.search(text).group(0).lower() for m in TOKEN_BLOCKS)
    for token, value in {"--primary": "#2563eb", "--primary-hover": "#1d4ed8", "--accent": "#14b8a6", "--accent-2": "#0ea5e9", "--bg": "#f8fafc", "--surface": "#ffffff", "--text": "#0f172a", "--muted": "#475569", "--border": "#e2e8f0", "--nav-bg": "#ffffff"}.items():
        assert f"{token}: {value};" in light, token
    for token, value in {"--primary": "#2563eb", "--bg": "#0b1120", "--surface": "#111c30", "--surface-2": "#17243a", "--text": "#f8fafc", "--muted": "#a8b6cc", "--border": "#263750", "--nav-bg": "#0b1120"}.items():
        assert f"{token}: {value};" in dark, token


def test_no_colour_is_written_outside_the_theme_tokens():
    """Every colour the pages use comes from a token, so a theme is changed in one place. Allowed: the white outline of a map pin and neutral shadows."""
    text = css()
    for m in TOKEN_BLOCKS:
        text = m.sub("", text)
    literals = re.findall(r"#[0-9a-fA-F]{3,8}\b", text)
    assert literals == ["#fff", "#fff"], literals                                          # the map pin's white text and outline, and nothing else
    assert "prefers-color-scheme" not in text                                                # the theme is chosen by data-theme, set by the script and the toggle
    for line in text.splitlines():
        if "rgb(" in line and "var(--" not in line:
            assert "box-shadow" in line or "--shadow" in line or "border-top-color" in line, line.strip()


def test_the_toggle_and_the_theme_code_follow_the_design_rules():
    header = (FRONTEND / "js" / "components" / "siteHeader.js").read_text(encoding="utf-8")
    assert "theme-toggle" in header and "Switch to light mode" in header and "Switch to dark mode" in header and "'moon'" in header and "'sun'" in header
    theme = (FRONTEND / "js" / "state" / "theme.js").read_text(encoding="utf-8")
    assert "healthassist.theme" in theme and "try {" in theme                               # every storage access is guarded
    assert not re.search(r"requestAnimationFrame|setInterval|IntersectionObserver", theme)
    css_text = css()
    assert "html.theme-changing" in css_text and "prefers-reduced-motion: reduce" in css_text
