"""Hospital-specific cleaning functions (pure functions, no file access): names, phones, states, types, specialties, coordinates and duplicate detection.

Rule: a value that cannot be standardised with certainty is NOT guessed. It becomes null and is flagged; the original stays in a separate column.
"""
from __future__ import annotations

import math
import re
from collections import defaultdict

from preprocessing.cleaners import clean_text

# ------------------------------------------------------------------ states and union territories
STATES = ["Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chandigarh", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi", "Goa", "Gujarat",
          "Haryana", "Himachal Pradesh", "Jammu and Kashmir", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep", "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland",
          "Odisha", "Puducherry", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal"]


def _key(s: str) -> str:
    return re.sub(r"[^a-z]", "", s.lower().replace("&", "and"))


_STATE_KEYS = {_key(s): s for s in STATES}
_STATE_KEYS.update({_key(k): v for k, v in {
    "A & N Islands": "Andaman and Nicobar Islands", "Andaman Nicobar": "Andaman and Nicobar Islands", "Chattisgarh": "Chhattisgarh", "Chhatisgarh": "Chhattisgarh",
    "NCT of Delhi": "Delhi", "Dadra & Nagar Haveli": "Dadra and Nagar Haveli and Daman and Diu", "Daman & Diu": "Dadra and Nagar Haveli and Daman and Diu",
    "Dadra and Nagar Haveli and Daman and Diu": "Dadra and Nagar Haveli and Daman and Diu", "J&K": "Jammu and Kashmir", "Maharastra": "Maharashtra", "Orissa": "Odisha", "Pondicherry": "Puducherry",
    "Tamilnadu": "Tamil Nadu", "Telengana": "Telangana", "Uttaranchal": "Uttarakhand", "Tamil Nadu": "Tamil Nadu",
}.items()})
# 'Andhra Pradesh Old' in one Kaggle file is the undivided pre-2014 state (it includes districts that are now in Telangana): NOT resolvable without district data, so it maps to None.
UNRESOLVED_STATE_KEYS = {_key("Andhra Pradesh Old")}


def canonical_state(raw: str | None) -> str | None:
    """A state/UT name as spelled in the source -> the standard name, or None when it is empty, unknown or ambiguous. 'Maharashtra;Maharastra' -> 'Maharashtra'."""
    if not raw or not raw.strip():
        return None
    found = set()
    for part in re.split(r"[;|]", raw):
        k = _key(part)
        if not k or k in UNRESOLVED_STATE_KEYS:
            return None
        if k not in _STATE_KEYS:
            return None
        found.add(_STATE_KEYS[k])
    return found.pop() if len(found) == 1 else None


# ------------------------------------------------------------------ names
ACRONYMS = {"ESI", "ESIC", "AIIMS", "PHC", "CHC", "UPHC", "GMC", "ENT", "ICU", "KEM", "JIPMER", "PGIMER", "NIMHANS", "MCH", "SDH", "DH", "GH", "RIMS", "CMC", "BGS", "MGM", "SMS", "TB", "HIV",
            "IVF", "SSG", "VIMS", "KIMS", "AMRI", "BLK", "NICU", "OPD", "ART", "DOTS", "VCTC", "MCW", "CHSC", "ESICS", "NMC", "SKIMS", "IGMC", "LNJP", "RML", "GTB", "MMC", "DMC", "SRM", "BHEL"}
ROMAN = {"I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X"}
SMALL_WORDS = {"of", "and", "the", "for", "in", "at", "on", "a", "an"}
GENERIC_NAMES = {"hospital", "clinic", "nursing home", "dispensary", "health centre", "health center", "medical centre", "medical center", "polyclinic", "health care", "healthcare", "chc", "phc"}


def _smart_case(name: str) -> str:
    """ALL CAPS or all lower case Latin names -> Title Case with known acronyms and Roman numerals kept upper case. Mixed-case and non-Latin names are returned unchanged."""
    letters = [c for c in name if c.isalpha()]
    if not letters or any(ord(c) > 127 for c in letters):
        return name
    if not (name.isupper() or name.islower()):
        return name
    out, first = [], True
    for tok in re.split(r"(\s+|[-/()&,.:])", name):
        if not tok or not tok[0].isalpha():
            out.append(tok)
            continue
        up = tok.upper()
        if up in ACRONYMS or up in ROMAN:
            out.append(up)
        elif tok.lower() in SMALL_WORDS and not first:
            out.append(tok.lower())
        else:
            out.append(tok[0].upper() + tok[1:].lower())
        first = False
    return "".join(out)


def standardize_name(raw: str | None) -> str:
    """Whitespace/quotes normalised, stray leading or trailing punctuation removed, shouting or all-lower-case names given normal capitalisation. Words are never changed."""
    t = clean_text(raw or "")
    t = re.sub(r"^[\s\"'\-.,:;*#]+|[\s\"'\-.,:;*#]+$", "", t)
    return _smart_case(t)


def name_key(name: str) -> str:
    """Comparison key for duplicate detection: lower case, letters/digits only, common filler words removed."""
    t = re.sub(r"[^\w\s]", " ", name.casefold())
    t = re.sub(r"\b(?:the|and|of|pvt|ltd|private|limited)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def is_generic_name(name: str) -> bool:
    return name_key(name) in GENERIC_NAMES or name.casefold() in GENERIC_NAMES


def has_non_latin_letters(name: str) -> bool:
    return any(c.isalpha() and ord(c) > 0x024F for c in name)


# ------------------------------------------------------------------ phone numbers (India)
def standardize_phone(raw: str | None) -> dict:
    """Parse the phone text of one record. Returns {'phones': [valid numbers as '+91XXXXXXXXXX' or '1800...'], 'primary': first valid or None, 'issues': [...]}.
    Valid = a 10-digit national number (a mobile starting 6-9, or a landline with its STD code) possibly preceded by +91 / 91 / 0, or a 1800/1860 toll-free number.
    Anything else (7-digit local numbers without an STD code, 3-digit service codes, too short/long) is NOT repaired: no digits are ever invented."""
    phones, issues = [], []
    if not raw or not raw.strip():
        return {"phones": [], "primary": None, "issues": []}
    for token in re.split(r"[;,/]|\s+or\s+|\s*&\s*", raw):
        digits = re.sub(r"\D", "", token)
        if not digits:
            continue
        national = None
        if digits[:4] in ("1800", "1860") and len(digits) in (10, 11):       # toll-free numbers are kept as they are (no +91 prefix)
            phones.append(digits)
            continue
        if len(digits) == 12 and digits.startswith("91"):
            national = digits[2:]
        elif len(digits) == 13 and digits.startswith("091"):
            national = digits[3:]
        elif len(digits) == 11 and digits.startswith("0"):
            national = digits[1:]
        elif len(digits) == 10:
            national = digits
        if national and len(national) == 10 and national[0] != "0":
            phones.append("+91" + national)
        elif len(digits) <= 3:
            issues.append("short_service_code")
        elif len(digits) < 10:
            issues.append("missing_std_code_or_too_short")
        else:
            issues.append("unrecognised_length")
    phones = list(dict.fromkeys(phones))
    return {"phones": phones, "primary": phones[0] if phones else None, "issues": sorted(set(issues))}


# ------------------------------------------------------------------ facility type, specialties, pincode
def map_hospital_type(operator_type: str | None, operator: str | None) -> tuple[str, str]:
    """(Government | Private | Other | Unknown, basis). Uses ONLY what the source states (operator:type, else the operator's own name). Names like 'Civil Hospital' are not used as proof."""
    ot = (operator_type or "").strip().lower()
    if ot:
        if re.search(r"gov|govt|public|state_primary|military", ot) and "private" not in ot:
            return "Government", "operator:type"
        if re.search(r"private|^pri$|business", ot):
            return "Private", "operator:type"
        if re.search(r"ngo|charit|religious|community|cooperative|university|non_profit", ot):
            return "Other", "operator:type"
        return "Unknown", "operator:type present but not recognised"
    op = (operator or "").strip()
    if re.search(r"government|govt|department of health|health services|health and family welfare|ministry|\bESIC?\b|railway", op, re.I):
        return "Government", "operator name"
    return "Unknown", "not stated"


_SPECIALTY_ALIAS = {"pediatrics": "paediatrics", "gynecology": "gynaecology", "orthopedics": "orthopaedics", "orthopedic": "orthopaedics", "dentist": "dentistry"}


def standardize_specialties(raw: str | None) -> list[str]:
    """OSM 'healthcare:speciality' (values separated by ';') -> lower-case snake_case list, British/US spelling variants unified; nothing is added."""
    out = []
    for tok in re.split(r"[;,]", raw or ""):
        t = re.sub(r"[\s\-]+", "_", tok.strip().lower())
        t = _SPECIALTY_ALIAS.get(t, t)
        if t and t not in out:
            out.append(t)
    return out


def valid_pincode(raw: str | None) -> str | None:
    """Indian PIN codes are 6 digits and never start with 0."""
    p = re.sub(r"\s", "", raw or "")
    return p if re.fullmatch(r"[1-9]\d{5}", p) else None


# ------------------------------------------------------------------ coordinates
INDIA_BOX = (6.0, 38.0, 68.0, 98.0)      # lat_min, lat_max, lon_min, lon_max (generous box around India)


def check_coordinates(lat, lon) -> tuple[float | None, float | None, str]:
    """(lat, lon, status). Coordinates are returned only when valid; otherwise (None, None, reason). Statuses: valid | missing | not_numeric | out_of_range | possibly_swapped | outside_india."""
    def num(v):
        if v is None:
            return None
        s = str(v).strip()
        if s == "" or s.upper() in ("NA", "N/A", "NAN", "NULL", "NONE"):
            return None
        return float(s)
    try:
        la, lo = num(lat), num(lon)
    except ValueError:
        return None, None, "not_numeric"
    if la is None or lo is None:
        return None, None, "missing"
    if math.isnan(la) or math.isnan(lo):
        return None, None, "missing"
    if not (-90 <= la <= 90 and -180 <= lo <= 180):
        return None, None, "out_of_range"
    la_min, la_max, lo_min, lo_max = INDIA_BOX
    if la_min <= la <= la_max and lo_min <= lo <= lo_max:
        return round(la, 7), round(lo, 7), "valid"
    if lo_min <= la <= lo_max and la_min <= lo <= la_max:
        return None, None, "possibly_swapped"
    return None, None, "outside_india"


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


# ------------------------------------------------------------------ possible duplicates (flagged, never removed)
def possible_duplicate_groups(items: list[tuple[int, str, float, float]], max_m: float = 150.0, min_ratio: float = 88.0) -> dict[int, int]:
    """items: (index, name_key, lat, lon). Two records are possible duplicates when their coordinates are within max_m metres AND their names are alike
    (fuzzy ratio >= min_ratio, or one name contained in the other with at least 8 characters). Returns {index: group_id} for records that belong to a group of 2 or more."""
    from rapidfuzz import fuzz
    cell = 0.003                                   # about 330 m
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    for pos, (_, _, la, lo) in enumerate(items):
        grid[(int(la // cell), int(lo // cell))].append(pos)
    parent = list(range(len(items)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for (gx, gy), members in grid.items():
        near = [p for dx in (-1, 0, 1) for dy in (-1, 0, 1) for p in grid.get((gx + dx, gy + dy), [])]
        for a in members:
            _, na, la, lo = items[a]
            for b in near:
                if b <= a:
                    continue
                _, nb, lb, lob = items[b]
                if not na or not nb or haversine_m(la, lo, lb, lob) > max_m:
                    continue
                short, long_ = sorted((na, nb), key=len)
                if fuzz.token_sort_ratio(na, nb) >= min_ratio or (len(short) >= 8 and short in long_):
                    parent[find(a)] = find(b)
    groups: dict[int, list[int]] = defaultdict(list)
    for pos in range(len(items)):
        groups[find(pos)].append(pos)
    out: dict[int, int] = {}
    gid = 0
    for members in groups.values():
        if len(members) > 1:
            gid += 1
            for pos in members:
                out[items[pos][0]] = gid
    return out
