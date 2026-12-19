"""What kind of place the user is looking for, and how OpenStreetMap tags it (Phase 9)."""
from __future__ import annotations

import re

# OpenStreetMap tag filters per kind: (key, value) pairs, any of which counts
OSM_FILTERS: dict[str, list[tuple[str, str]]] = {
    "hospital": [("amenity", "hospital"), ("healthcare", "hospital")],
    "clinic": [("amenity", "clinic"), ("amenity", "doctors"), ("healthcare", "clinic"), ("healthcare", "doctor")],
    "pharmacy": [("amenity", "pharmacy"), ("healthcare", "pharmacy")],
    "dentist": [("amenity", "dentist"), ("healthcare", "dentist")],
    "laboratory": [("healthcare", "laboratory")],
    "blood_bank": [("healthcare", "blood_donation"), ("healthcare", "blood_bank")],
}

LABELS = {"hospital": "hospitals", "clinic": "clinics and doctors", "pharmacy": "pharmacies", "dentist": "dentists",
          "laboratory": "diagnostic labs", "blood_bank": "blood banks"}

# search radii in metres: start small, widen only if too few results (every widening is another request)
RADII = {"hospital": (3000, 8000, 20000, 50000), "clinic": (1500, 4000, 10000), "pharmacy": (1000, 3000, 8000),
         "dentist": (1500, 4000, 10000), "laboratory": (2000, 6000, 15000), "blood_bank": (5000, 15000, 40000)}

_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("pharmacy", re.compile(r"\b(?:pharmac(?:y|ies)|chemists?|medical stores?|medicine shops?|drug ?stores?)\b", re.I)),
    ("dentist", re.compile(r"\b(?:dentists?|dental (?:clinics?|hospitals?)|tooth)\b", re.I)),
    ("blood_bank", re.compile(r"\bblood banks?\b", re.I)),
    ("laboratory", re.compile(r"\b(?:labs?|laborator(?:y|ies)|diagnostic (?:centres?|centers?)|blood tests?)\b", re.I)),
    ("clinic", re.compile(r"\b(?:clinics?|doctors?|physicians?|gp|specialists?|cardiologists?|dermatologists?|neurologists?|"
                          r"paediatricians?|pediatricians?|gynaecologists?|gynecologists?|orthop(?:a)?edic\w*|health (?:centres?|centers?))\b", re.I)),
    ("hospital", re.compile(r"\b(?:hospitals?|er|emergency (?:room|department|ward)|icu|trauma (?:centres?|centers?)|nursing homes?|"
                            r"ambulances?|casualty)\b", re.I)),
]
_AMBULANCE = re.compile(r"\bambulances?\b", re.I)


def facility_kind(text: str) -> str:
    """The kind of facility a message asks for; 'hospital' when unclear (the safe default in an emergency)."""
    for kind, pat in _PATTERNS:
        if pat.search(text or ""):
            return kind
    return "hospital"


def asks_for_ambulance(text: str) -> bool:
    return bool(_AMBULANCE.search(text or ""))
