"""The hospital database (Phase 8): the Phase 2 cleaned hospital file, loaded into SQLite with a spatial (R-tree) index.

WHY SQLITE. The project's only database is SQLite (the account store); there is no MongoDB or any other server, and the data is one read-only table of 63,763 rows. SQLite ships with Python, has a
built-in R-tree for "which points are inside this box", needs no installation or running service, and answers a nearby search in milliseconds. MongoDB would add a server to run and secure for no gain
at this size. The hospital database is a SEPARATE file (data/db/hospitals.sqlite, git-ignored, rebuilt by `python -m backend.app.hospitals.build_hospital_db`), never the accounts file.

SOURCE. data/processed/hospitals/hospitals_clean.csv, read-only. The CSV (not the JSONL) is used because it has the same columns on every row, including the ones Phase 2 added for emergency
information, opening hours, website and possible-duplicate groups. Raw datasets and Phase 2 outputs are never written.

WHAT IS PRESERVED, AND HOW MISSING VALUES ARE TREATED. Every value is stored as the source gave it. A missing value is NULL (never an empty string, never "false", never "none"): an unknown phone number
stays unknown, an unknown emergency service stays "unknown" (not "no"), an unlisted specialty list stays empty with `specialties_status` = "unknown". The original source name, URL, licence, the
record's identifier (an OpenStreetMap object id such as osm-node-123, or a row of a Kaggle file such as kgl-geo-000000), and `verification_status` ("unverified" for every record in this data) are kept.
Records without a valid coordinate pair stay in the database (so they can be found by name, state or PIN code) but are NOT in the spatial index and never appear in a distance-based result.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
import statistics
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator

from .location_service import HospitalRequestError

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE = ROOT / "data" / "processed" / "hospitals" / "hospitals_clean.csv"
DEFAULT_DB = ROOT / "data" / "db" / "hospitals.sqlite"
SCHEMA_VERSION = 1

EMERGENCY_VALUES = ("unknown", "yes_per_source", "no_per_source")       # what the SOURCE says; none of it is verified
_EMERGENCY_FROM_SOURCE = {"yes": "yes_per_source", "no": "no_per_source", "": "unknown"}

csv.field_size_limit(10_000_000)


class HospitalDataUnavailable(RuntimeError):
    """The hospital database file is missing, unreadable or from another schema version."""


# ------------------------------------------------------------------ reading the cleaned file
def _text(value) -> str | None:
    v = (value or "").strip()
    return v or None


def _json_list(value) -> list:
    v = (value or "").strip()
    if not v:
        return []
    try:
        out = json.loads(v)
    except ValueError:
        return []
    return [str(x) for x in out] if isinstance(out, list) else []


def _float(value) -> float | None:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f and abs(f) != float("inf") else None


def normalise_row(row: dict) -> dict:
    """One CSV row -> one record. Missing is None / [] / "unknown"; nothing is guessed."""
    lat, lon = _float(row.get("latitude")), _float(row.get("longitude"))
    usable = (row.get("location_status") or "").strip() == "valid" and lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180 and not (lat == 0 and lon == 0)
    emergency = _EMERGENCY_FROM_SOURCE.get((row.get("emergency_service_in_source") or "").strip().lower(), "unknown")
    specialties = _json_list(row.get("specialties"))
    return {
        "hospital_id": (row.get("hospital_id") or "").strip(), "name": _text(row.get("hospital_name")), "hospital_type": _text(row.get("hospital_type")) or "Unknown",
        "hospital_type_basis": _text(row.get("hospital_type_basis")), "address": _text(row.get("address")), "city": _text(row.get("city")), "state": _text(row.get("state")),
        "district": _text(row.get("district")), "pincode": _text(row.get("pincode")), "latitude": lat if usable else None, "longitude": lon if usable else None,
        "location_status": _text(row.get("location_status")), "phone": _text(row.get("phone")), "phones_all": _json_list(row.get("phones_all")), "specialties": specialties,
        "specialties_status": _text(row.get("specialties_status")) or ("listed_in_source" if specialties else "unknown"), "emergency_services": emergency,
        "facility_class": _text(row.get("facility_class")), "facility_level": _text(row.get("facility_level")), "locality_type": _text(row.get("locality_type")),
        "opening_hours": _text(row.get("opening_hours")), "website": _text(row.get("website")), "source": _text(row.get("source")), "source_url": _text(row.get("source_url")),
        "source_license": _text(row.get("source_license")), "verification_status": _text(row.get("verification_status")) or "unverified", "source_last_edit": _text(row.get("source_last_edit")),
        "source_check_date": _text(row.get("source_check_date")), "quality_flags": _json_list(row.get("quality_flags")),
        "needs_manual_review": 1 if (row.get("needs_manual_review") or "").strip().lower() == "true" else 0,
        "possible_duplicate_group": _text(row.get("possible_duplicate_group")), "also_found_in": _text(row.get("also_found_in")),
    }


def read_cleaned_hospitals(path: Path | str = DEFAULT_SOURCE) -> Iterator[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            yield normalise_row(row)


# ------------------------------------------------------------------ building the database
_COLUMNS = ("hospital_id", "name", "name_l", "hospital_type", "hospital_type_basis", "address", "city", "city_l", "state", "state_l", "district", "district_l", "pincode", "latitude", "longitude",
            "location_status", "phone", "phones_all", "specialties", "specialties_status", "emergency_services", "facility_class", "facility_level", "facility_level_l", "locality_type",
            "opening_hours", "website", "source", "source_url", "source_license", "verification_status", "source_last_edit", "source_check_date", "quality_flags", "needs_manual_review",
            "possible_duplicate_group", "also_found_in")
_SCHEMA = f"""
CREATE TABLE hospitals (
  rid INTEGER PRIMARY KEY,
  hospital_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL, name_l TEXT NOT NULL, hospital_type TEXT NOT NULL, hospital_type_basis TEXT,
  address TEXT, city TEXT, city_l TEXT, state TEXT, state_l TEXT, district TEXT, district_l TEXT, pincode TEXT,
  latitude REAL, longitude REAL, location_status TEXT, phone TEXT, phones_all TEXT NOT NULL, specialties TEXT NOT NULL, specialties_status TEXT NOT NULL,
  emergency_services TEXT NOT NULL CHECK (emergency_services IN ('unknown','yes_per_source','no_per_source')),
  facility_class TEXT, facility_level TEXT, facility_level_l TEXT, locality_type TEXT, opening_hours TEXT, website TEXT,
  source TEXT, source_url TEXT, source_license TEXT, verification_status TEXT NOT NULL, source_last_edit TEXT, source_check_date TEXT,
  quality_flags TEXT NOT NULL, needs_manual_review INTEGER NOT NULL, possible_duplicate_group TEXT, also_found_in TEXT
);
CREATE VIRTUAL TABLE hospital_rtree USING rtree(rid, min_lat, max_lat, min_lon, max_lon);
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
_INDEXES = ("CREATE INDEX ix_state ON hospitals(state_l)", "CREATE INDEX ix_city ON hospitals(city_l)", "CREATE INDEX ix_district ON hospitals(district_l)",
            "CREATE INDEX ix_pincode ON hospitals(pincode)", "CREATE INDEX ix_type ON hospitals(hospital_type)", "CREATE INDEX ix_dupgroup ON hospitals(possible_duplicate_group)",
            "CREATE INDEX ix_level ON hospitals(facility_level_l)")


def _row_values(r: dict) -> tuple:
    lower = lambda v: v.lower() if isinstance(v, str) else None            # noqa: E731
    return (r["hospital_id"], r["name"], r["name"].lower(), r["hospital_type"], r["hospital_type_basis"], r["address"], r["city"], lower(r["city"]), r["state"], lower(r["state"]), r["district"],
            lower(r["district"]), r["pincode"], r["latitude"], r["longitude"], r["location_status"], r["phone"], json.dumps(r["phones_all"]), json.dumps(r["specialties"]), r["specialties_status"],
            r["emergency_services"], r["facility_class"], r["facility_level"], lower(r["facility_level"]), r["locality_type"], r["opening_hours"], r["website"], r["source"], r["source_url"],
            r["source_license"], r["verification_status"], r["source_last_edit"], r["source_check_date"], json.dumps(r["quality_flags"]), r["needs_manual_review"],
            r["possible_duplicate_group"], r["also_found_in"])


def sha256_of(path: Path | str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def build_database(records: Iterable[dict], db_path: Path | str = DEFAULT_DB, source_description: dict | None = None) -> dict:
    """Write the database to a temporary file and move it into place, so a half-built file is never used. Records with an empty id or name, and repeated ids, are skipped and counted."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".building")
    for p in (tmp, Path(str(tmp) + "-journal")):
        if p.exists():
            p.unlink()
    t0 = time.time()
    seen: set[str] = set()
    report = {"loaded": 0, "skipped_no_id_or_name": 0, "skipped_repeated_id": 0, "with_coordinates": 0}
    con = sqlite3.connect(tmp)
    try:
        con.executescript(_SCHEMA)
        batch: list[tuple] = []
        for r in records:
            if not r["hospital_id"] or not r["name"]:
                report["skipped_no_id_or_name"] += 1
                continue
            if r["hospital_id"] in seen:
                report["skipped_repeated_id"] += 1
                continue
            seen.add(r["hospital_id"])
            batch.append(_row_values(r))
            report["loaded"] += 1
            report["with_coordinates"] += r["latitude"] is not None
            if len(batch) >= 5000:
                con.executemany(f"INSERT INTO hospitals ({','.join(_COLUMNS)}) VALUES ({','.join('?' * len(_COLUMNS))})", batch)
                batch.clear()
        if batch:
            con.executemany(f"INSERT INTO hospitals ({','.join(_COLUMNS)}) VALUES ({','.join('?' * len(_COLUMNS))})", batch)
        con.execute("INSERT INTO hospital_rtree SELECT rid, latitude, latitude, longitude, longitude FROM hospitals WHERE latitude IS NOT NULL AND longitude IS NOT NULL")
        for stmt in _INDEXES:
            con.execute(stmt)
        meta = {"schema_version": str(SCHEMA_VERSION), "built_at": time.strftime("%Y-%m-%d %H:%M:%S"), "records": str(report["loaded"]), "records_with_coordinates": str(report["with_coordinates"]),
                "source": json.dumps(source_description or {}, sort_keys=True)}
        con.executemany("INSERT INTO meta VALUES (?, ?)", meta.items())
        con.commit()
        con.execute("PRAGMA optimize")
    finally:
        con.close()
    os.replace(tmp, db_path)
    report.update(seconds=round(time.time() - t0, 1), path=str(db_path), size_mb=round(db_path.stat().st_size / 1e6, 1))
    return report


# ------------------------------------------------------------------ filters
@dataclass(frozen=True)
class HospitalFilters:
    """Every field is optional; a filter that is None is not applied. They only ever match what the SOURCE records: a hospital whose source lists no specialty is simply not matched by a
    specialty filter, which says nothing about whether it offers that specialty."""
    hospital_type: str | None = None        # Government | Private | Other | Unknown
    category: str | None = None             # general | specialty  (from the specialty list the source gives)
    emergency_services: str | None = None   # unknown | yes_per_source | no_per_source
    specialty: str | None = None
    verified_only: bool = False
    state: str | None = None
    city: str | None = None
    district: str | None = None
    pincode: str | None = None
    facility_level: str | None = None
    q: str | None = None                    # text in the name or address

    def applied(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v not in (None, False)}


def _like(text: str) -> str:
    return "%" + text.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def where_clause(f: HospitalFilters | None) -> tuple[str, list]:
    if f is None:
        return "", []
    parts, args = [], []
    if f.hospital_type:
        parts.append("lower(h.hospital_type) = ?"), args.append(f.hospital_type.lower())
    if f.category == "general":
        parts.append("EXISTS (SELECT 1 FROM json_each(h.specialties) WHERE value = 'general')")
    elif f.category == "specialty":
        parts.append("EXISTS (SELECT 1 FROM json_each(h.specialties) WHERE value <> 'general')")
    if f.emergency_services:
        parts.append("h.emergency_services = ?"), args.append(f.emergency_services)
    if f.specialty:
        parts.append("EXISTS (SELECT 1 FROM json_each(h.specialties) WHERE lower(value) = ?)"), args.append(f.specialty.lower())
    if f.verified_only:
        parts.append("h.verification_status = 'verified'")
    for column, value in (("state_l", f.state), ("city_l", f.city), ("district_l", f.district), ("facility_level_l", f.facility_level)):
        if value:
            parts.append(f"h.{column} = ?"), args.append(value.lower())
    if f.pincode:
        parts.append("h.pincode = ?"), args.append(f.pincode)
    if f.q:
        parts.append("(h.name_l LIKE ? ESCAPE '\\' OR lower(h.address) LIKE ? ESCAPE '\\')"), args.extend([_like(f.q), _like(f.q)])
    return (" AND " + " AND ".join(parts)) if parts else "", args


# ------------------------------------------------------------------ reading
def _decode(row: sqlite3.Row) -> dict:
    d = dict(row)
    for key in ("phones_all", "specialties", "quality_flags"):
        d[key] = json.loads(d[key]) if d.get(key) else []
    d["needs_manual_review"] = bool(d["needs_manual_review"])
    for key in ("name_l", "city_l", "state_l", "district_l", "facility_level_l", "rid"):
        d.pop(key, None)
    return d


class HospitalStore:
    """Read-only access to the hospital database. One connection per thread (the web server answers requests on several threads)."""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or os.getenv("HOSPITAL_DB_PATH") or DEFAULT_DB)
        self._local = threading.local()
        self._checked = False

    def _con(self) -> sqlite3.Connection:
        con = getattr(self._local, "con", None)
        if con is None:
            if not self.path.is_file():
                raise HospitalDataUnavailable("the hospital database file does not exist")
            try:
                con = sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, check_same_thread=False)
                con.row_factory = sqlite3.Row
                version = con.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            except sqlite3.Error as exc:
                raise HospitalDataUnavailable(f"the hospital database cannot be read ({type(exc).__name__})") from exc
            if not version or version[0] != str(SCHEMA_VERSION):
                raise HospitalDataUnavailable("the hospital database was built by another version of the code")
            self._local.con = con
        return con

    def available(self) -> bool:
        try:
            self._con()
            return True
        except HospitalDataUnavailable:
            return False

    def meta(self) -> dict:
        return {r["key"]: r["value"] for r in self._con().execute("SELECT key, value FROM meta")}

    def count(self) -> int:
        return self._con().execute("SELECT COUNT(*) FROM hospitals").fetchone()[0]

    def in_box(self, box: tuple[float, float, float, float], filters: HospitalFilters | None = None) -> list[dict]:
        """Hospitals whose coordinates are inside the box (spatial index) that also pass the filters. The caller applies the exact distance."""
        min_lat, max_lat, min_lon, max_lon = box
        extra, args = where_clause(filters)
        sql = ("SELECT h.* FROM hospital_rtree r JOIN hospitals h ON h.rid = r.rid WHERE r.max_lat >= ? AND r.min_lat <= ? AND r.max_lon >= ? AND r.min_lon <= ?" + extra)
        return [_decode(r) for r in self._con().execute(sql, [min_lat, max_lat, min_lon, max_lon, *args])]

    def get(self, hospital_id: str) -> dict | None:
        row = self._con().execute("SELECT * FROM hospitals WHERE hospital_id = ?", (hospital_id,)).fetchone()
        return _decode(row) if row else None

    def siblings(self, group: str, exclude_id: str) -> list[dict]:
        rows = self._con().execute("SELECT hospital_id, name, source, latitude, longitude FROM hospitals WHERE possible_duplicate_group = ? AND hospital_id <> ? ORDER BY hospital_id", (group, exclude_id))
        return [dict(r) for r in rows]

    def search(self, filters: HospitalFilters, limit: int = 20, offset: int = 0) -> tuple[list[dict], int]:
        extra, args = where_clause(filters)
        con = self._con()
        total = con.execute("SELECT COUNT(*) FROM hospitals h WHERE 1=1" + extra, args).fetchone()[0]
        rows = con.execute("SELECT h.* FROM hospitals h WHERE 1=1" + extra + " ORDER BY h.name_l, h.hospital_id LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
        return [_decode(r) for r in rows], total

    def pincode_centroid(self, pincode: str) -> tuple[float, float, int] | None:
        """Median position of the hospitals recorded with this PIN code (and how many that is). An approximation of where the PIN area is, not the PIN area's boundary."""
        rows = self._con().execute("SELECT latitude, longitude FROM hospitals WHERE pincode = ? AND latitude IS NOT NULL", (pincode,)).fetchall()
        if not rows:
            return None
        return statistics.median(r[0] for r in rows), statistics.median(r[1] for r in rows), len(rows)

    def facet_counts(self, column: str) -> dict:
        if column not in ("hospital_type", "emergency_services", "verification_status", "source", "state", "specialties_status", "facility_level", "location_status"):
            raise ValueError("not a countable column")
        return {(r[0] if r[0] is not None else "(missing)"): r[1] for r in self._con().execute(f"SELECT {column}, COUNT(*) FROM hospitals GROUP BY {column} ORDER BY COUNT(*) DESC")}


_stores: dict[str, HospitalStore] = {}
_lock = threading.Lock()


def get_store(path: Path | str | None = None) -> HospitalStore:
    key = str(Path(path or os.getenv("HOSPITAL_DB_PATH") or DEFAULT_DB))
    with _lock:
        if key not in _stores:
            _stores[key] = HospitalStore(key)
        return _stores[key]
