"""The rules that decide what an availability record may be called (Phase 9). Every endpoint goes through `assess`; nothing else decides.

DEFINITIONS (a record is one row about one hospital service, one doctor, or one appointment day)
  availability status   available | unavailable | unknown      what a record says; `unknown` is also what is returned when there is no record, and it is NEVER turned into `unavailable`
  verification status   verified | unverified                  `verified` is only ever set by an authorised import that supplies a registered source, a source name and a verification time
  booking status        open | full | closed | unknown
  freshness             current | expired | not_verified       `expired`: the time it was verified or its stated validity is in the past

A record is CONFIRMED (and only then may its status be shown as a fact) when ALL of these hold:
  1. verification_status is `verified`;
  2. it has a source name and a source id (a registered data source) and a verification time (the database also refuses to store a verified row without them, and this module re-checks, so a row
     edited by hand cannot slip through);
  3. the verification time is a valid ISO-8601 time with a time zone, and is not in the future;
  4. now is before the record's expiry: the EARLIEST of its own `valid_until`, `last_verified_at` + the maximum age for its kind (below), and, for an appointment, the end of the appointment day.
Anything else is shown with status `unknown` and `confirmed: false`, and says why. An expired record keeps its old status only as `last_known_status`, clearly labelled as past information.

The maximum ages are this project's policy, not clinical values: availability changes quickly (beds and slots in hours), a doctor's profile slowly. They are the ceiling; a source may state an earlier expiry.
Nothing here infers one fact from another: a doctor's registration says nothing about availability, a hospital's existence nothing about appointments, a hospital's type nothing about its emergency service.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

AVAILABILITY_STATUSES = ("available", "unavailable", "unknown")
VERIFICATION_STATUSES = ("verified", "unverified")
BOOKING_STATUSES = ("open", "full", "closed", "unknown")
SERVICE_CATEGORIES = ("emergency_department", "beds", "icu", "ambulance", "outpatient", "diagnostics", "pharmacy", "blood_bank", "other")
KINDS = ("service", "doctor_availability", "appointment", "doctor_profile")

MAX_AGE = {"service": timedelta(hours=24), "doctor_availability": timedelta(hours=12), "appointment": timedelta(hours=6), "doctor_profile": timedelta(days=365)}
FUTURE_TOLERANCE = timedelta(minutes=5)                       # a clock a few minutes fast is not a forged timestamp
INDIA_TZ = timezone(timedelta(hours=5, minutes=30))           # the hospital data covers India; an appointment day ends at midnight there
ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,80}\Z")          # \Z, not $: "$" would also accept a trailing newline after the id
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:?\d{2})$")

STATUS_MESSAGES = {
    "no_record": "No availability information is held for this, so it is unknown.",
    "unverified": "A source reported something, but it has not been verified, so it is not shown as availability.",
    "verified_record_missing_source": "This record is marked verified but has no source, so it is treated as unverified.",
    "verified_record_missing_timestamp": "This record is marked verified but has no verification time, so it is treated as unverified.",
    "invalid_timestamp": "This record's verification time is not a valid time with a time zone, so it is treated as unverified.",
    "timestamp_in_future": "This record's verification time is in the future, so it is treated as unverified.",
    "invalid_valid_until": "This record's stated validity time is not valid, so it is treated as unverified.",
    "expired": "This information was verified earlier but has expired, so it is not current. The last known status is shown only as history.",
    "current": "Verified by the named source and still within its validity period. It is a snapshot, not a live feed.",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_timestamp(value) -> datetime | None:
    """An ISO-8601 time WITH a time zone (`2026-11-20T09:30:00Z` or `+05:30`) as an aware UTC datetime, else None. A time without a zone is refused: it cannot be compared with `now`."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if not isinstance(value, str) or not _TIMESTAMP.match(value.strip()):
        return None
    text = value.strip().replace(" ", "T")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo else None


def format_timestamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_day(value) -> date | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def end_of_day_utc(day: date) -> datetime:
    """The moment the given calendar day ends in India (midnight at +05:30), as UTC."""
    return (datetime(day.year, day.month, day.day, tzinfo=INDIA_TZ) + timedelta(days=1)).astimezone(timezone.utc)


@dataclass(frozen=True)
class Assessment:
    verification_status: str          # effective: `verified` only if the record really qualifies as verified
    freshness: str                    # current | expired | not_verified
    confirmed: bool                   # may the record's status be shown as a fact?
    reason: str                       # a key of STATUS_MESSAGES
    expires_at: str | None
    last_verified_at: str | None

    @property
    def message(self) -> str:
        return STATUS_MESSAGES[self.reason]


def assess(record: dict, kind: str, now: datetime | None = None) -> Assessment:
    """Decide what a stored record may be called. `record` needs verification_status, source, source_id, last_verified_at, valid_until (and appointment_date for kind 'appointment')."""
    if kind not in KINDS:
        raise ValueError("unknown kind")
    now = now or utcnow()
    unverified = lambda reason: Assessment("unverified", "not_verified", False, reason, None, None)       # noqa: E731
    if record.get("verification_status") != "verified":
        return unverified("unverified")
    if not (record.get("source") or "").strip() or not record.get("source_id"):
        return unverified("verified_record_missing_source")
    stamp = record.get("last_verified_at")
    if stamp in (None, ""):
        return unverified("verified_record_missing_timestamp")
    verified_at = parse_timestamp(stamp)
    if verified_at is None:
        return unverified("invalid_timestamp")
    if verified_at > now + FUTURE_TOLERANCE:
        return unverified("timestamp_in_future")
    expiry = verified_at + MAX_AGE[kind]
    if record.get("valid_until") not in (None, ""):
        until = parse_timestamp(record["valid_until"])
        if until is None:
            return unverified("invalid_valid_until")
        expiry = min(expiry, until)
    if kind == "appointment":
        day = parse_day(record.get("appointment_date"))
        if day is None:
            return unverified("invalid_timestamp")
        expiry = min(expiry, end_of_day_utc(day))
    stamp_text = format_timestamp(verified_at)
    if now >= expiry:
        return Assessment("verified", "expired", False, "expired", format_timestamp(expiry), stamp_text)
    return Assessment("verified", "current", True, "current", format_timestamp(expiry), stamp_text)


def shown_status(recorded: str | None, a: Assessment) -> str:
    """The status a client may rely on: the record's own status only when confirmed; otherwise `unknown`. Never `unavailable` unless a confirmed record says exactly that."""
    return recorded if a.confirmed and recorded in AVAILABILITY_STATUSES else "unknown"


def provenance(record: dict, a: Assessment) -> dict:
    return {"verification_status": a.verification_status, "freshness": a.freshness, "confirmed": a.confirmed, "last_verified_at": a.last_verified_at, "valid_until": a.expires_at,
            "source": record.get("source") or None, "source_url": record.get("source_url") or None, "message": a.message}
