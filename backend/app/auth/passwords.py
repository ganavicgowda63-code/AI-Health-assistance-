"""Password hashing and the rules for choosing a password (accounts, Phase 11).

scrypt from the standard library (memory-hard, so guessing is slow even with fast hardware), a fresh random salt for every password,
and a constant-time comparison. The stored text carries its own parameters, so they can be raised later without breaking old accounts.
A password is never logged, echoed, or kept anywhere in plain form.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os

N, R, P = 2**15, 8, 1                 # about 100 ms and 32 MB per check: noticeable to an attacker, not to a person logging in
MIN_LENGTH, MAX_LENGTH = 8, 128       # the maximum only stops someone from sending megabytes to be hashed

# the passwords that fill every "most common passwords" list; refusing them stops the cheapest guesses
COMMON = frozenset("""password password1 password12 password123 passw0rd p@ssw0rd p@ssword 12345678 123456789 1234567890 123123123 11111111
00000000 qwertyui qwerty123 qwertyuiop 1q2w3e4r 1q2w3e4r5t iloveyou abc12345 abcd1234 admin123 welcome1 welcome123 letmein1 letmein123
monkey123 dragon123 football1 baseball1 sunshine1 princess1 trustno1 changeme changeme123 healthassist healthcare health123""".split())


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _derive(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=128 * n * r * 2 + (1 << 20))


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"scrypt${N}${R}${P}${_b64(salt)}${_b64(_derive(password, salt, N, R, P))}"


def verify_password(password: str, stored: str) -> bool:
    """True if `password` is the one that made `stored`. Malformed or unknown stored text is simply "no", never an error."""
    try:
        kind, n, r, p, salt, expected = stored.split("$")
        if kind != "scrypt":
            return False
        want = base64.b64decode(expected, validate=True)
        got = _derive(password, base64.b64decode(salt, validate=True), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


_dummy: str | None = None


def burn_time(password: str) -> None:
    """Does the same work as a real check. Used when the account does not exist, so that "no such account" and "wrong password"
    take equally long and the response time does not tell a stranger which e-mail addresses have accounts."""
    global _dummy
    if _dummy is None:
        _dummy = hash_password("not-a-real-password")
    verify_password(password, _dummy)


def password_problem(password: str, *, email: str = "", name: str = "") -> str | None:
    """Why this password should not be used, in words for the person, or None if it is fine. Length matters more than odd characters."""
    if len(password) < MIN_LENGTH:
        return f"Use at least {MIN_LENGTH} characters."
    if len(password) > MAX_LENGTH:
        return f"Use at most {MAX_LENGTH} characters."
    low = password.lower()
    if low in COMMON or len(set(low)) <= 2:
        return "That password is too easy to guess. Choose a longer or less common one."
    local = email.split("@")[0].lower()
    if (len(local) >= 4 and local in low and len(low) <= len(local) + 3) or (len(name) >= 4 and low == name.lower()):
        return "Do not use your name or e-mail address as your password."
    return None
