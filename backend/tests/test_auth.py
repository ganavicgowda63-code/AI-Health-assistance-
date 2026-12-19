"""Phase 11 tests: accounts (e-mail and password). A temporary database per test and fast hashing: nothing leaves the machine."""
import logging
import time

import pytest
from fastapi.testclient import TestClient

from backend.app.auth import passwords
from backend.app.core.config import Settings
from backend.app.main import create_app

PASSWORD = "Correct-horse-battery-1"
EMAIL = "zed.private@example.com"
NAME = "Zed Private"
SIGNUP = {"name": NAME, "email": EMAIL, "password": PASSWORD}


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    monkeypatch.setattr(passwords, "N", 2**10)         # the real cost (2**15) is for real passwords, not for 40 tests


def make(tmp_path, base_url="http://testserver", **cfg):
    cfg.setdefault("auth_rate_limit_per_min", 0)
    settings = Settings(warmup=False, rate_limit_per_min=0, auth_db=str(tmp_path / "users.sqlite3"), **cfg)
    return TestClient(create_app(settings=settings, probe_ollama=False), base_url=base_url)


def post(client, path, body, **kw):
    return client.post(f"/api/auth/{path}", json=body, **kw)


# ------------------------------------------------------------------ passwords
def test_a_password_hash_verifies_only_that_password_and_differs_every_time():
    a, b = passwords.hash_password(PASSWORD), passwords.hash_password(PASSWORD)
    assert a != b and a.startswith("scrypt$") and PASSWORD not in a                # a new salt each time
    assert passwords.verify_password(PASSWORD, a) and not passwords.verify_password(PASSWORD + "x", a) and not passwords.verify_password("", a)


@pytest.mark.parametrize("stored", ["", "nonsense", "scrypt$1$2$3", "bcrypt$a$b$c$d$e", "scrypt$x$y$z$!!$!!", None])
def test_a_broken_stored_hash_is_simply_no(stored):
    assert passwords.verify_password(PASSWORD, stored or "") is False


@pytest.mark.parametrize("password, why", [("short1", "at least"), ("password123", "easy to guess"), ("aaaaaaaaaa", "easy to guess"),
                                           ("x" * 129, "at most"), ("zed.private", "name or e-mail")])
def test_weak_passwords_are_refused_with_a_reason(password, why):
    assert why in passwords.password_problem(password, email=EMAIL, name=NAME)


def test_a_long_plain_sentence_is_a_fine_password():
    assert passwords.password_problem("the blue kettle sings at noon") is None


# ------------------------------------------------------------------ sign up, who am I, log out
def test_nobody_is_logged_in_at_first_and_asking_does_not_create_the_database(tmp_path):
    client = make(tmp_path)
    body = client.get("/api/auth/me").json()
    assert body == {"user": None}
    assert not (tmp_path / "users.sqlite3").exists()


def test_signing_up_creates_the_account_and_logs_in_with_a_protected_cookie(tmp_path):
    client = make(tmp_path)
    r = post(client, "register", SIGNUP)
    assert r.status_code == 201 and r.json()["user"] == {"id": 1, "name": NAME, "email": EMAIL, "provider": None}
    assert "password" not in r.text
    cookie = r.headers["set-cookie"]
    assert "ha_session=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    assert "Secure" not in cookie and "Max-Age" not in cookie                       # plain http on this machine; ends with the browser
    assert client.get("/api/auth/me").json()["user"]["email"] == EMAIL


def test_the_cookie_is_secure_on_https_and_lasts_a_month_with_remember_me(tmp_path):
    client = make(tmp_path, base_url="https://testserver")
    cookie = post(client, "register", {**SIGNUP, "remember": True}).headers["set-cookie"]
    assert "Secure" in cookie and "Max-Age=2592000" in cookie


def test_the_secure_flag_can_be_forced(tmp_path):
    assert "Secure" in post(make(tmp_path, cookie_secure=True), "register", SIGNUP).headers["set-cookie"]


def test_the_e_mail_is_kept_in_lower_case_and_duplicates_are_refused(tmp_path):
    client = make(tmp_path)
    assert post(client, "register", {**SIGNUP, "email": "  Zed.Private@Example.COM "}).json()["user"]["email"] == EMAIL
    again = post(client, "register", {**SIGNUP, "name": "Someone Else", "email": "ZED.PRIVATE@example.com"})
    assert again.status_code == 409 and "already exists" in again.json()["error"]["message"]


@pytest.mark.parametrize("body", [
    {**SIGNUP, "email": "not-an-email"}, {**SIGNUP, "email": "a@b"}, {**SIGNUP, "email": "x" * 300 + "@example.com"},
    {**SIGNUP, "name": ""}, {**SIGNUP, "name": "   "}, {**SIGNUP, "name": "n" * 81},
    {**SIGNUP, "password": "short"}, {**SIGNUP, "password": "x" * 129}, {**SIGNUP, "password": "password123"},
    {**SIGNUP, "role": "admin"}, {"email": EMAIL, "password": PASSWORD}])
def test_bad_sign_ups_are_refused_and_never_echo_the_password(tmp_path, body):
    client = make(tmp_path)
    r = post(client, "register", body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"
    assert body["password"] not in r.text and "set-cookie" not in r.headers


def test_logging_out_ends_the_login_everywhere(tmp_path):
    client = make(tmp_path)
    post(client, "register", SIGNUP)
    token = client.cookies.get("ha_session")
    assert post(client, "logout", {}).json() == {"ok": True}
    assert client.get("/api/auth/me").json()["user"] is None
    client.cookies.set("ha_session", token)                                          # the old cookie, replayed, no longer works
    assert client.get("/api/auth/me").json()["user"] is None


# ------------------------------------------------------------------ logging in
def test_logging_in_with_the_right_password(tmp_path):
    client = make(tmp_path)
    post(client, "register", SIGNUP)
    other = TestClient(client.app, base_url="http://testserver")
    r = post(other, "login", {"email": EMAIL.upper(), "password": PASSWORD})
    assert r.status_code == 200 and r.json()["user"]["name"] == NAME
    assert other.get("/api/auth/me").json()["user"]["email"] == EMAIL


def test_a_wrong_password_and_an_unknown_address_get_the_same_answer(tmp_path):
    client = make(tmp_path)
    post(client, "register", SIGNUP)
    other = TestClient(client.app, base_url="http://testserver")
    wrong = post(other, "login", {"email": EMAIL, "password": "Wrong-password-1"})
    unknown = post(other, "login", {"email": "nobody@example.com", "password": "Wrong-password-1"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() and "set-cookie" not in wrong.headers       # nothing says which addresses have accounts
    assert other.get("/api/auth/me").json()["user"] is None


def test_the_login_lasts_twelve_hours_or_a_month_with_remember_me(tmp_path):
    short, long_ = make(tmp_path), None
    post(short, "register", SIGNUP)
    long_ = TestClient(short.app, base_url="http://testserver")
    post(long_, "login", {"email": EMAIL, "password": PASSWORD, "remember": True})
    store = short.app.state.auth_store
    store._clock = lambda: time.time() + 13 * 3600
    assert short.get("/api/auth/me").json()["user"] is None                         # 13 hours: the short login has ended
    assert long_.get("/api/auth/me").json()["user"]["email"] == EMAIL                # the remembered one has not
    store._clock = lambda: time.time() + 31 * 86400
    assert long_.get("/api/auth/me").json()["user"] is None


def test_too_many_attempts_from_one_address_are_slowed_down(tmp_path):
    client = make(tmp_path, auth_rate_limit_per_min=3)
    codes = [post(client, "login", {"email": f"a{i}@example.com", "password": "x"}).status_code for i in range(4)]
    assert codes == [401, 401, 401, 429]
    r = post(client, "login", {"email": "a9@example.com", "password": "x"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1


def test_one_account_cannot_be_guessed_at_endlessly_even_from_new_addresses(tmp_path):
    client = make(tmp_path, auth_rate_limit_per_min=1000)
    codes = [post(client, "login", {"email": EMAIL, "password": f"Guess-{i}-aaaa"}).status_code for i in range(10)]
    assert codes[:8] == [401] * 8 and codes[8:] == [429, 429]
    assert post(client, "login", {"email": "someone.else@example.com", "password": "x"}).status_code == 401      # others are unaffected


def test_a_request_from_another_site_is_refused(tmp_path):
    client = make(tmp_path)
    evil = post(client, "register", SIGNUP, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403 and "set-cookie" not in evil.headers
    assert post(client, "logout", {}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert post(client, "register", SIGNUP, headers={"Origin": "http://testserver"}).status_code == 201


# ------------------------------------------------------------------ what is stored, and what is logged
def test_the_database_holds_no_password_and_no_login_token(tmp_path):
    client = make(tmp_path)
    post(client, "register", SIGNUP)
    token = client.cookies.get("ha_session")
    raw = (tmp_path / "users.sqlite3").read_bytes()
    for wal in tmp_path.glob("users.sqlite3-*"):
        raw += wal.read_bytes()
    assert PASSWORD.encode() not in raw and token.encode() not in raw                # only the hashes
    assert b"scrypt$" in raw


def test_nothing_private_reaches_the_log(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    client = make(tmp_path)
    post(client, "register", SIGNUP)
    other = TestClient(client.app, base_url="http://testserver")
    post(other, "login", {"email": EMAIL, "password": "Wrong-password-1"})
    post(other, "login", {"email": EMAIL, "password": PASSWORD})
    post(other, "logout", {})
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "auth=register" in logged and "auth=login failed" in logged and "auth=login ok" in logged
    for private in (EMAIL, "zed.private", NAME, "Zed", PASSWORD, "Wrong-password-1", client.cookies.get("ha_session") or "-"):
        assert private not in logged


def test_auth_answers_are_never_cached(tmp_path):
    client = make(tmp_path)
    for r in (client.get("/api/auth/me"), post(client, "register", SIGNUP), post(client, "login", {"email": EMAIL, "password": "x"})):
        assert r.headers["cache-control"] == "no-store"
