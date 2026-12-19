"""The ambulance provider directory (Phase 11): a foundation that is EMPTY and stays empty until a legitimate source supplies verified providers.

A separate SQLite file, `data/db/ambulance.sqlite`, created EMPTY by `python -m backend.app.emergency_support.ambulance_import init`. This project ships no provider, no number and no sample: a provider
in this table would have to come from an entitled source (a provider's own agreement, a state ambulance service, an official directory) through the validating importer. A missing file is the same as an
empty one. No code here, in a test or in the documentation creates a provider in this file.

Fields (the task's list plus what the verification rules need): provider_name, contact_number, service_area, availability_status (available / unavailable / unknown), source, source_id, source_url,
verification_status (verified / unverified), last_verified_at, valid_until. The database refuses a `verified` row without a source name, a registered source id, a verification time and a validity time.
There is NO field for dispatch, booking, tracking, a vehicle or a position: none of that exists in this project.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB = ROOT / "data" / "db" / "ambulance.sqlite"
SCHEMA_VERSION = 1
SOURCE_KINDS = ("provider_agreement", "state_ambulance_service", "official_directory", "official_website_manual_entry")
SCHEMA = f"""
CREATE TABLE data_sources (
  source_id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ({','.join(repr(k) for k in SOURCE_KINDS)})),
  reference TEXT NOT NULL, url TEXT, registered_at TEXT NOT NULL, notes TEXT
);
CREATE TABLE ambulance_providers (
  provider_id TEXT PRIMARY KEY, provider_name TEXT NOT NULL, contact_number TEXT NOT NULL, service_area TEXT NOT NULL,
  availability_status TEXT NOT NULL DEFAULT 'unknown' CHECK (availability_status IN ('available','unavailable','unknown')),
  source TEXT, source_id TEXT REFERENCES data_sources(source_id), source_url TEXT,
  verification_status TEXT NOT NULL DEFAULT 'unverified' CHECK (verification_status IN ('verified','unverified')),
  last_verified_at TEXT, valid_until TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  CHECK (verification_status = 'unverified' OR (source IS NOT NULL AND source <> '' AND source_id IS NOT NULL AND last_verified_at IS NOT NULL AND valid_until IS NOT NULL))
);
CREATE INDEX ix_provider_area ON ambulance_providers(service_area);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
TABLES = ("data_sources", "ambulance_providers")


class AmbulanceDataUnavailable(RuntimeError):
    """The directory file exists but cannot be read, or is from another schema version (a database error is not 'no providers')."""


def init_database(path: Path | str = DEFAULT_DB) -> Path:
    """Create an EMPTY directory. Does nothing if the file exists. Built aside and moved into place, so a failed build never leaves a half-made file."""
    path = Path(path)
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".building")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        con.execute("INSERT INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        con.commit()
    finally:
        con.close()
    os.replace(tmp, path)
    return path


class AmbulanceStore:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or os.getenv("AMBULANCE_DB_PATH") or DEFAULT_DB)
        self._local = threading.local()

    def exists(self) -> bool:
        return self.path.is_file()

    def _read(self) -> sqlite3.Connection | None:
        if not self.exists():
            return None
        con = getattr(self._local, "con", None)
        if con is None:
            try:
                con = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
                con.row_factory = sqlite3.Row
                version = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            except sqlite3.Error as exc:
                raise AmbulanceDataUnavailable("the ambulance directory cannot be read") from exc
            if not version or version[0] != str(SCHEMA_VERSION):
                raise AmbulanceDataUnavailable("the ambulance directory is from another version")
            self._local.con = con
        return con

    def query(self, sql: str, args: tuple | list = ()) -> list[dict]:
        con = self._read()
        if con is None:
            return []
        try:
            return [dict(r) for r in con.execute(sql, args)]
        except sqlite3.Error as exc:
            raise AmbulanceDataUnavailable("the ambulance directory cannot be read") from exc

    def providers(self) -> list[dict]:
        return self.query("SELECT * FROM ambulance_providers ORDER BY service_area, provider_name, provider_id")

    def counts(self) -> dict:
        return {t: (self.query(f"SELECT COUNT(*) AS n FROM {t}") or [{"n": 0}])[0]["n"] for t in TABLES}      # table names are the constants above, never request data

    def write_connection(self) -> sqlite3.Connection:
        init_database(self.path)
        con = sqlite3.connect(self.path)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        return con


_stores: dict[str, AmbulanceStore] = {}
_lock = threading.Lock()


def get_store(path: Path | str | None = None) -> AmbulanceStore:
    key = str(Path(path or os.getenv("AMBULANCE_DB_PATH") or DEFAULT_DB))
    with _lock:
        if key not in _stores:
            _stores[key] = AmbulanceStore(key)
        return _stores[key]
