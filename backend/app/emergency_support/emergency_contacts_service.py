"""Emergency contact numbers for display (Phase 11): the Phase 3 configuration, shown with its sources.

The numbers come ONLY from `backend/app/emergency/emergency_contacts.json`, through the Phase 3 loader (`emergency_responses.load_contacts`), which already decides what may be shown: a number is displayed
only if it is marked `verified_official_source`, lists at least one https official source and has `display: true`. This module adds nothing to that decision and invents no number:
  * it never adds, edits or replaces a contact, and it never writes the file;
  * the official source of each shown number (organisation, title, link) is read from the same file for display, and only for numbers the Phase 3 loader chose to show;
  * contacts the loader holds back (unverified, switched off, no official source) are COUNTED, never shown, and a warning says so;
  * with no verified contact the answer says "call your local emergency number" and shows no number at all.
`scope` is derived from the file's own wording (a label that says "national" is national; one that speaks of a state or states is state-dependent; anything else is "unspecified"): it is not a new fact.
A number is never assumed to work in every place: each carries the file's own caveat, and the response says so. A tel: link is only a link; nothing here places a call.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ..emergency import emergency_responses as er

COVERAGE_NOTE = ("A number may not work in every location or from every phone, and which services answer it differs by state. Each number's own caveat is shown. If a number does not connect, try another "
                 "listed number or your local emergency number.")
NO_AUTO_CALL = "Tapping a number only opens your phone's dialler. No call is placed until you press call yourself."
NO_VERIFIED_WARNING = "No verified emergency number is configured, so none is shown. Call your local emergency number now."


def _raw_contacts(path: Path) -> dict:
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else {}
    except (OSError, ValueError):
        return {}


def derive_scope(label: str, short_label: str, caveat: str) -> str:
    head = f"{label} {short_label}".lower()
    if "national" in head:
        return "national"
    if re.search(r"\bstates?\b", f"{head} {caveat}".lower()):
        return "state_dependent"
    return "unspecified"


def tel_url(number: str) -> str | None:
    """tel:<digits> for a number the Phase 3 loader already validated as 2 to 5 digits; None otherwise."""
    return f"tel:{number}" if isinstance(number, str) and re.fullmatch(r"\d{2,5}", number) else None


def get_emergency_contacts(path: Path | str | None = None) -> dict:
    """The contacts block used by every Phase 11 response. Never raises: a missing or unreadable file gives the loader's safe answer (no number, a fallback sentence)."""
    p = Path(path or os.getenv("EMERGENCY_CONTACTS_PATH") or er.CONTACTS_PATH)
    loaded = er.load_contacts(p)
    raw = _raw_contacts(p)
    by_number = {str(c.get("number", "")): c for c in raw.get("contacts", []) if isinstance(c, dict)}
    shown = []
    for c in loaded.get("contacts", []):
        r = by_number.get(c["number"], {})
        sources = [{"organisation": s.get("organisation"), "title": s.get("title"), "url": s.get("url")} for s in r.get("official_sources", [])
                   if isinstance(s, dict) and str(s.get("url", "")).startswith("https://") and s.get("organisation")]
        shown.append({"number": c["number"], "label": c["label"], "short_label": c["short_label"], "scope": derive_scope(c["label"], c["short_label"], c.get("caveat", "")), "tel_url": tel_url(c["number"]),
                      "verification_status": c["verification_status"], "verified_on": c.get("verified_on"), "official_sources": sources, "caveat": c.get("caveat") or None})
    held_back = loaded.get("held_back", [])
    warnings = []
    if not shown:
        warnings.append(NO_VERIFIED_WARNING)
    if held_back:
        warnings.append(f"{len(held_back)} configured contact(s) are not shown because they are unverified, switched off or have no official source.")
    if loaded.get("problem"):
        warnings.append("The emergency contact configuration could not be read; no number is shown.")
    return {"region": loaded.get("region"), "last_checked": loaded.get("last_checked"), "has_verified_contact": bool(shown), "contacts": shown, "not_displayed_count": len(held_back),
            "fallback_text": loaded.get("fallback_text") or er.GENERIC_FALLBACK, "warnings": warnings, "numbers_work_everywhere": False, "notes": [COVERAGE_NOTE, NO_AUTO_CALL]}


def call_line(contacts: dict) -> str:
    """A one-line instruction built only from the shown numbers: 'Call 112 (national emergency number) or 108 (...).' or the fallback."""
    if not contacts["contacts"]:
        return contacts["fallback_text"]
    return "Call " + " or ".join(f"{c['number']} ({c['short_label']})" for c in contacts["contacts"]) + "."
