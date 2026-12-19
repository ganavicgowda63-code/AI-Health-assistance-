"""The accounts database (Phase 11): users and login sessions, in one SQLite file.

What is kept about a person: a name, an e-mail address, and either a password hash or "signed in with Google/GitHub". Nothing from the
conversation and no location ever goes in here. A login session is a random token; only its SHA-256 is stored, so a copy of the database
cannot be used to log in as anyone. Every query is parameterised.
"""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    password_hash TEXT,                 -- NULL for people who signed in with Google or GitHub
    provider      TEXT,                 -- 'google' | 'github' | NULL
    provider_id   TEXT,
    created_at    INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS users_provider ON users (provider, provider_id) WHERE provider IS NOT NULL;
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    created_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions (expires_at);
"""


class EmailTaken(Exception):
    """An account with this e-mail address already exists."""


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii", "ignore")).hexdigest()


def public_user(row: sqlite3.Row | None) -> dict | None:
    """What the page may know about a person. Never the password hash."""
    return None if row is None else {"id": row["id"], "name": row["name"], "email": row["email"], "provider": row["provider"]}


class AuthStore:
    def __init__(self, path: Path | str, clock=time.time):
        self.path = Path(path)
        self._clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    # ------------------------------------------------------------------ people
    def create_user(self, email: str, name: str, *, password_hash: str | None = None, provider: str | None = None, provider_id: str | None = None) -> dict:
        try:
            with closing(self._connect()) as db, db:
                cur = db.execute(
                    "INSERT INTO users (email, name, password_hash, provider, provider_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (email, name, password_hash, provider, provider_id, int(self._clock())),
                )
                row = db.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        except sqlite3.IntegrityError as e:
            raise EmailTaken from e
        return dict(row)

    def by_email(self, email: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        return dict(row) if row else None

    def by_provider(self, provider: str, provider_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT * FROM users WHERE provider = ? AND provider_id = ?", (provider, provider_id)).fetchone()
        return dict(row) if row else None

    def set_password(self, email: str, password_hash: str) -> bool:
        with closing(self._connect()) as db, db:
            return db.execute("UPDATE users SET password_hash = ? WHERE email = ?", (password_hash, email)).rowcount == 1

    def delete_user(self, email: str) -> bool:
        with closing(self._connect()) as db, db:
            return db.execute("DELETE FROM users WHERE email = ?", (email,)).rowcount == 1

    def list_users(self) -> list[dict]:
        with closing(self._connect()) as db:
            return [dict(r) for r in db.execute("SELECT id, email, name, provider, created_at FROM users ORDER BY id")]

    # ------------------------------------------------------------------ logins
    def create_session(self, user_id: int, *, lifetime_s: int) -> str:
        token = secrets.token_urlsafe(32)
        now = int(self._clock())
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))        # tidy up old logins as people log in
            db.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)", (_hash_token(token), user_id, now, now + lifetime_s))
        return token

    def user_for_token(self, token: str | None) -> dict | None:
        if not token or len(token) > 200:
            return None
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ? AND s.expires_at > ?",
                (_hash_token(token), int(self._clock())),
            ).fetchone()
        return dict(row) if row else None

    def end_session(self, token: str | None) -> None:
        if token:
            with closing(self._connect()) as db, db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))

    def session_count(self) -> int:
        with closing(self._connect()) as db:
            return db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
