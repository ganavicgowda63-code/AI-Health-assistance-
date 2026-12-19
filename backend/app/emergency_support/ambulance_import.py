"""The ONLY way an ambulance provider can enter the directory (Phase 11): a validating importer for ENTITLED sources.

    python -m backend.app.emergency_support.ambulance_import init                    # create an EMPTY directory
    python -m backend.app.emergency_support.ambulance_import import FILE [--dry-run] # all-or-nothing import of a curated file
    python -m backend.app.emergency_support.ambulance_import counts

There is no HTTP write endpoint, the web app never writes, and the project ships no provider and no sample file with data. A file is brought by someone entitled to supply it (a provider that agreed to be
listed, a state ambulance service, an official directory, or a person transcribing an official page with permission), after the source is registered with the agreement or permission it rests on.

The importer refuses: a verified provider without a registered source, a source name, a verification time (ISO 8601 with a time zone, not in the future) and a validity time after it; a contact number that is
not a plausible phone number; a non-https source URL; statuses outside the lists; control characters; unknown field names; placeholder names (test, sample, demo, ...) unless `allow_test_data` is set, which
only the automated tests do on a temporary database. One rejection rejects the whole file. It never invents a value: a field that is not supplied stays empty and availability stays `unknown`.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import uuid
from contextlib import contextmanager
from pathlib import Path

from .verification import AVAILABILITY_STATUSES, FUTURE_TOLERANCE, ID_PATTERN, VERIFICATION_STATUSES, format_timestamp, parse_timestamp, utcnow
from .ambulance_store import DEFAULT_DB, SOURCE_KINDS, AmbulanceStore, get_store, init_database

_PHONE = re.compile(r"^\+?[0-9][0-9 \-]{1,18}[0-9]$")
_PLACEHOLDER = re.compile(r"\b(?:test|testing|sample|demo|dummy|fake|lorem|ipsum|example|placeholder|john doe|jane doe|xxx+)\b", re.I)      # text that marks invented data
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

class ImportRejected(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class AmbulanceImporter:
    def __init__(self, store: AmbulanceStore | None = None, clock=utcnow, allow_test_data: bool = False):
        self.store, self.clock, self.allow_test_data = store or get_store(), clock, allow_test_data
        self._con: sqlite3.Connection | None = None

    @contextmanager
    def transaction(self):
        if self._con is not None:
            yield self._con
            return
        con = self.store.write_connection()
        self._con = con
        try:
            yield con
            con.commit()
        except BaseException:
            con.rollback()
            raise
        finally:
            self._con = None
            con.close()

    def _text(self, name: str, value, maximum: int, required: bool = False) -> str | None:
        if value is None or (isinstance(value, str) and not value.strip()):
            if required:
                raise ImportRejected(f"missing_{name}", f"{name} is required.")
            return None
        if not isinstance(value, str) or len(value.strip()) > maximum or _CONTROL.search(value):
            raise ImportRejected(f"invalid_{name}", f"{name} must be text of at most {maximum} characters without control characters.")
        return value.strip()

    def _url(self, value) -> str | None:
        v = self._text("source_url", value, 300)
        if v is not None and not re.match(r"^https://[^\s/]+\.[^\s]*$", v):
            raise ImportRejected("invalid_source_url", "source_url must be an https address.")
        return v

    def _timestamp(self, name: str, value) -> str | None:
        if value in (None, ""):
            return None
        dt = parse_timestamp(value)
        if dt is None:
            raise ImportRejected(f"invalid_{name}", f"{name} must be an ISO-8601 time with a time zone, for example 2026-11-20T09:30:00Z.")
        return format_timestamp(dt)

    def _insert(self, con: sqlite3.Connection, table: str, values: dict) -> None:
        cols = list(values)
        try:
            con.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [values[c] for c in cols])      # table and column names are fixed in this module
        except sqlite3.IntegrityError as exc:
            raise ImportRejected("constraint_violation", "The record breaks a database rule (status lists, verified-record requirements or a repeated id).") from exc

    def register_source(self, source_id: str, name: str, kind: str, reference: str, url: str | None = None, notes: str | None = None) -> str:
        if not isinstance(source_id, str) or not ID_PATTERN.match(source_id):
            raise ImportRejected("invalid_source_id", "source_id has 1 to 80 letters, digits or _ . : -")
        if kind not in SOURCE_KINDS:
            raise ImportRejected("invalid_source_kind", f"kind must be one of: {', '.join(SOURCE_KINDS)}.")
        with self.transaction() as con:
            self._insert(con, "data_sources", {"source_id": source_id, "name": self._text("name", name, 200, True), "kind": kind, "reference": self._text("reference", reference, 500, True),
                                               "url": self._url(url), "registered_at": format_timestamp(self.clock()), "notes": self._text("notes", notes, 500)})
        return source_id

    def add_provider(self, provider_name: str, contact_number: str, service_area: str, availability_status: str = "unknown", provider_id: str | None = None, **provenance) -> str:
        unknown = set(provenance) - {"source", "source_id", "source_url", "verification_status", "last_verified_at", "valid_until"}
        if unknown:
            raise ImportRejected("unknown_field", f"Unknown field(s): {', '.join(sorted(map(str, unknown)))}.")
        name = self._text("provider_name", provider_name, 150, True)
        if not self.allow_test_data and _PLACEHOLDER.search(name):
            raise ImportRejected("placeholder_data", "provider_name looks like placeholder or test data, which is never loaded.")
        number = self._text("contact_number", contact_number, 25, True)
        if not _PHONE.match(number):
            raise ImportRejected("invalid_contact_number", "contact_number must look like a phone number (digits, optional leading +, spaces or hyphens).")
        area = self._text("service_area", service_area, 200, True)
        if availability_status not in AVAILABILITY_STATUSES:
            raise ImportRejected("invalid_availability_status", "availability_status must be available, unavailable or unknown.")
        if provider_id is not None and (not isinstance(provider_id, str) or not ID_PATTERN.match(provider_id)):
            raise ImportRejected("invalid_provider_id", "provider_id has 1 to 80 letters, digits or _ . : -")
        status = provenance.get("verification_status", "unverified")
        if status not in VERIFICATION_STATUSES:
            raise ImportRejected("invalid_verification_status", "verification_status must be verified or unverified.")
        now = self.clock()
        verified_at, valid_until = self._timestamp("last_verified_at", provenance.get("last_verified_at")), self._timestamp("valid_until", provenance.get("valid_until"))
        if verified_at and parse_timestamp(verified_at) > now + FUTURE_TOLERANCE:
            raise ImportRejected("timestamp_in_future", "last_verified_at is in the future.")
        if verified_at and valid_until and parse_timestamp(valid_until) <= parse_timestamp(verified_at):
            raise ImportRejected("invalid_valid_until", "valid_until must be after last_verified_at.")
        with self.transaction() as con:
            source_id = self._text("source_id", provenance.get("source_id"), 80)
            row = con.execute("SELECT * FROM data_sources WHERE source_id = ?", (source_id,)).fetchone() if source_id else None
            if source_id and row is None:
                raise ImportRejected("unknown_source", "source_id is not a registered data source: register the source first.")
            source = self._text("source", provenance.get("source"), 200) or (row["name"] if row else None)
            if status == "verified":
                for field, present in (("source_id", source_id), ("source", source), ("last_verified_at", verified_at), ("valid_until", valid_until)):
                    if not present:
                        raise ImportRejected(f"verified_record_missing_{field}", f"A verified record needs {field}.")
            pid = provider_id or "amb-" + uuid.uuid4().hex[:16]
            self._insert(con, "ambulance_providers", {"provider_id": pid, "provider_name": name, "contact_number": number, "service_area": area, "availability_status": availability_status, "source": source,
                                                      "source_id": source_id, "source_url": self._url(provenance.get("source_url")) or (row["url"] if row and row["url"] else None), "verification_status": status,
                                                      "last_verified_at": verified_at, "valid_until": valid_until, "created_at": format_timestamp(now), "updated_at": format_timestamp(now)})
        return pid

    def import_document(self, doc: dict, dry_run: bool = False) -> dict:
        if not isinstance(doc, dict) or set(doc) - {"sources", "providers", "_readme"}:
            raise ImportRejected("invalid_document", "The file must be a JSON object with only the sections sources and providers.")
        report, where = {"sources": 0, "providers": 0, "dry_run": dry_run}, ""
        try:
            with self.transaction():
                for section, writer in (("sources", self.register_source), ("providers", self.add_provider)):
                    items = doc.get(section) or []
                    if not isinstance(items, list):
                        raise ImportRejected("invalid_section", f"{section} must be a list.")
                    for n, item in enumerate(items, 1):
                        where = f" ({section} #{n})"
                        if not isinstance(item, dict):
                            raise ImportRejected("invalid_record", f"{section} #{n} must be an object.")
                        try:
                            writer(**item)
                        except TypeError as exc:
                            raise ImportRejected("invalid_fields", f"{section} #{n}: unknown or missing field.") from exc
                        report[section] += 1
                if dry_run:
                    raise _DryRun()
        except _DryRun:
            pass
        except ImportRejected as exc:
            raise ImportRejected(exc.code, exc.message + where) from exc
        return report


class _DryRun(Exception):
    pass


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Manage the ambulance provider directory (entitled, curated records only).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("init", "counts"):
        sub.add_parser(name).add_argument("--db", type=Path, default=DEFAULT_DB)
    imp = sub.add_parser("import")
    imp.add_argument("file", type=Path)
    imp.add_argument("--db", type=Path, default=DEFAULT_DB)
    imp.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    store = AmbulanceStore(args.db)
    if args.cmd == "init":
        existed = args.db.exists()
        init_database(args.db)
        print(("already exists (not changed): " if existed else "created an EMPTY ambulance directory: ") + str(args.db))
        return 0
    if args.cmd == "counts":
        print(json.dumps(store.counts(), indent=1))
        return 0
    try:
        print(json.dumps(AmbulanceImporter(store).import_document(json.loads(args.file.read_text(encoding="utf-8")), args.dry_run), indent=1))
        return 0
    except (OSError, ValueError) as exc:
        print("rejected:" if isinstance(exc, ImportRejected) else "cannot read the file:", exc if isinstance(exc, ImportRejected) else type(exc).__name__)
        print("nothing was written.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
