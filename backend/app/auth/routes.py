"""Accounts: sign up, log in, log out and who am I (Phase 11). E-mail and password only.

Accounts are optional: nothing on the site, least of all emergency help, is behind a login. The login cookie is HttpOnly (page scripts
cannot read it), SameSite=Lax (not sent with requests from other sites) and Secure on https. Passwords are hashed with scrypt. Login
attempts are rate-limited per client address and per e-mail address, answers never say whether an address has an account, and no
e-mail, name or password is ever written to the log.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .passwords import burn_time, hash_password, password_problem, verify_password
from .store import AuthStore, EmailTaken, public_user

router = APIRouter(prefix="/api/auth")
COOKIE = "ha_session"
EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
BAD_LOGIN = "That e-mail and password don't match an account."


# ------------------------------------------------------------------ shapes
class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(max_length=254)
    remember: bool = False

    @field_validator("email")
    @classmethod
    def clean_email(cls, v: str) -> str:
        v = v.strip().lower()
        if not EMAIL.match(v):
            raise ValueError("enter a valid e-mail address")
        return v


class LoginRequest(_Body):
    password: str = Field(min_length=1, max_length=128)


class RegisterRequest(_Body):
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=128)       # not stripped: spaces may be part of a password

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("enter your name")
        return v


# ------------------------------------------------------------------ helpers
def get_store(request: Request) -> AuthStore:
    state = request.app.state
    with state.lock:
        if state.auth_store is None:
            state.auth_store = AuthStore(state.settings.accounts_path)
    return state.auth_store


def _same_origin(request: Request) -> None:
    """Browsers say where a request comes from. A request from another site is refused (the cookie is SameSite=Lax as well)."""
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host", ""):
        raise HTTPException(403, "This request is not allowed from this site.")


def _limit(limiter, key: str) -> None:
    ok, wait = limiter.check(key)
    if not ok:
        raise HTTPException(429, "Too many attempts. Please wait a moment and try again.", headers={"Retry-After": str(wait)})


def _attempt(request: Request, email: str | None = None) -> None:
    """Counts one sign-up or login attempt against the client address and, for a login, against the e-mail address as well."""
    ip = request.client.host if request.client else "unknown"
    _limit(request.app.state.auth_limiter, f"ip:{ip}")
    if email:
        _limit(request.app.state.auth_email_limiter, f"email:{email}")


def _start_session(request: Request, response: Response, user: dict, remember: bool) -> None:
    cfg = request.app.state.settings
    lifetime = cfg.remember_days * 86400 if remember else cfg.session_hours * 3600
    token = get_store(request).create_session(user["id"], lifetime_s=lifetime)
    response.set_cookie(COOKIE, token, max_age=lifetime if remember else None, httponly=True, samesite="lax",
                        secure=cfg.cookie_secure or request.url.scheme == "https", path="/")


def current_user(request: Request) -> dict | None:
    token = request.cookies.get(COOKIE)
    return get_store(request).user_for_token(token) if token else None      # no cookie: nobody to look up, and no database to open


# ------------------------------------------------------------------ e-mail and password
@router.post("/register", status_code=201)
def register(body: RegisterRequest, request: Request, response: Response):
    _same_origin(request)
    _attempt(request)
    problem = password_problem(body.password, email=body.email, name=body.name)
    if problem:
        raise HTTPException(422, problem)
    try:
        user = get_store(request).create_user(body.email, body.name, password_hash=hash_password(body.password))
    except EmailTaken:
        raise HTTPException(409, "An account with this e-mail address already exists. Try logging in instead.") from None
    _start_session(request, response, user, body.remember)
    request.state.log_extra = "auth=register"
    return {"user": public_user(user)}


@router.post("/login")
def login(body: LoginRequest, request: Request, response: Response):
    _same_origin(request)
    _attempt(request, body.email)                                # one address cannot be guessed at from many places either
    user = get_store(request).by_email(body.email)
    stored = user["password_hash"] if user else None
    if stored:
        ok = verify_password(body.password, stored)
    else:
        burn_time(body.password)                                 # an unknown address costs the same time as a wrong password
        ok = False
    if not (user and ok):
        request.state.log_extra = "auth=login failed"
        raise HTTPException(401, BAD_LOGIN)
    _start_session(request, response, user, body.remember)
    request.state.log_extra = "auth=login ok"
    return {"user": public_user(user)}


@router.post("/logout")
def logout(request: Request, response: Response):
    _same_origin(request)
    get_store(request).end_session(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")
    request.state.log_extra = "auth=logout"
    return {"ok": True}


@router.get("/me")
def me(request: Request):
    """Always 200: "nobody is logged in" is a normal answer, not an error."""
    return {"user": public_user(current_user(request))}
