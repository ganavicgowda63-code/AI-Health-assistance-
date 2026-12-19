"""Care navigation in the chat: which kind of specialist people usually see, what to tell the doctor, and the honest answer about doctor availability.

Fixed tables and patterns, no model. A specialty suggestion is a general signpost, NOT a diagnosis, and the table has not been reviewed by a clinician. This application holds no doctor records
and no availability (the availability feature was removed and no authorised source was ever connected), so it never names a doctor, a timing or a slot.
"""
from __future__ import annotations

import re

DOCTORS_UNAVAILABLE = "Currently, verified doctor information is unavailable. Please contact the hospital directly to confirm the appropriate specialist."
GENERAL = "General medicine"

# (specialty, the word the hospital directory records, words a person may use for it, symptom or body words that point to it)
_TABLE = (
    ("Cardiology", "cardiology", r"cardiolog\w*|heart (?:doctor|specialist)", r"chest|heart|palpitation|blood pressure"),
    ("Dermatology", "dermatology", r"dermatolog\w*|skin (?:doctor|specialist)", r"skin|rash|itch|acne|hives|mole"),
    ("Ophthalmology", "ophthalmology", r"ophthalmolog\w*|eye (?:doctor|specialist)", r"\beyes?\b|vision|eyesight"),
    ("Orthopaedics", "orthopaedics", r"orthop(?:a)?edic\w*|bone (?:doctor|specialist)", r"bone|joint|knee|shoulder|hip|ankle|elbow|wrist|back pain|neck pain|sprain|fracture"),
    ("Neurology", "neurology", r"neurolog\w*", r"numbness|tingling|tremor|seizure|memory loss|migraine"),
    ("Pulmonology", "pulmonology", r"pulmonolog\w*|lung (?:doctor|specialist)", r"cough|wheez|breath|phlegm|lung"),
    ("Gastroenterology", "gastroenterology", r"gastro(?:enterolog\w*)?|stomach (?:doctor|specialist)", r"stomach|abdom|diarrh|constipation|indigestion|heartburn|nausea|vomit|bloating"),
    ("ENT (ear, nose and throat)", "ent", r"\bent\b|ear,? nose|otolaryngolog\w*", r"\bears?\b|throat|sinus|nose|nosebleed|hearing|tonsil|snor"),
    ("Urology", "urology", r"urolog\w*", r"urin|bladder|kidney"),
    ("Gynaecology", "gynaecology", r"gyn(?:a)?ecolog\w*", r"period|menstru|pregnan|vaginal|pelvic"),
    ("Psychiatry", "psychiatry", r"psychiatr\w*|mental health (?:doctor|specialist)", r"anxiety|depress|insomnia|panic|mood|stress"),
    ("Paediatrics", "paediatrics", r"p(?:a)?ediatric\w*|child (?:doctor|specialist)", r"(?!x)x"),
)
_NAMED = [(name, code, re.compile(rf"\b(?:{words})", re.I)) for name, code, words, _ in _TABLE]
_POINTS_TO = [(name, code, re.compile(points, re.I)) for name, code, _, points in _TABLE]

_NAMES_A_DOCTOR = r"(?:doctor|specialist|physician|surgeon|consultant|\w+(?:olog|p(?:a)?edic|iatr|p(?:a)?ediatric)\w*)"
_AVAILABILITY = re.compile(rf"\b(?:is|are|any|which|find me|name of)\b.{{0,60}}\b{_NAMES_A_DOCTOR}\b.{{0,60}}\b(?:available|availability|on duty|today|tomorrow|now|timings?|slots?)\b|"
                           rf"\b{_NAMES_A_DOCTOR}(?:'s)?\s+(?:name|availability|timings?|schedule|slots?)\b|\b(?:name|timings?|availability) of (?:a |an |the )?{_NAMES_A_DOCTOR}\b|"
                           rf"\b(?:is|are) there (?:a |an |any )?{_NAMES_A_DOCTOR}\b", re.I)
_WHO_TO_SEE = re.compile(rf"\b(?:which|what(?: kind| type)?(?: of)?)\s+{_NAMES_A_DOCTOR}\b|\bwho (?:should|do) i (?:see|consult|visit)\b|"
                         rf"\b(?:i need|i want|need to see|want to see|find|consult|recommend|suggest)\b.{{0,30}}\b{_NAMES_A_DOCTOR}\b|\bshould i (?:see|consult|visit) (?:a |an )?{_NAMES_A_DOCTOR}\b", re.I)
_PREPARE = re.compile(r"\bwhat\b.{0,40}\b(?:tell|say to|inform|share with|ask)\b.{0,20}\b(?:doctor|physician|specialist)\b|\b(?:prepare|get ready) for\b.{0,30}\b(?:doctor|appointment|visit)\b", re.I)
_ABOUT_A_TOPIC = re.compile(r"\bwhat (?:does|is) (?:a |an )?\w+(?:ist|ian|geon)\b", re.I)                 # "What does a cardiologist do?" is a health question
_PLACE = re.compile(r"\b(?:near|around|close to|in|at)\s+(?!(?:me|my|here|the area|this area|nearby|hospital|clinic)\b)([A-Za-z0-9][A-Za-z0-9 ,.'-]{2,60}?)\s*(?:[?.!]|$)", re.I)


def care_question(message: str) -> str | None:
    """"availability" (is there a particular doctor, when), "specialist" (who to see), "prepare" (what to tell the doctor), or None."""
    text = message.strip()
    if _ABOUT_A_TOPIC.search(text):
        return None
    if _PREPARE.search(text):
        return "prepare"
    if _AVAILABILITY.search(text):
        return "availability"
    if _WHO_TO_SEE.search(text):
        return "specialist"
    return None


def named_specialty(message: str) -> tuple[str, str] | None:
    """The specialty a person asked for by name: (display name, directory word)."""
    for name, code, pattern in _NAMED:
        if pattern.search(message):
            return name, code
    return None


def suggest_specialties(symptoms: list[str], body_parts: list[str] | None = None) -> list[dict]:
    """General signposts for the symptoms and body parts a person mentioned: at most two, plus general medicine as the first step when nothing is specific."""
    mentioned = [*symptoms, *(body_parts or [])]
    found: list[dict] = []
    for name, code, pattern in _POINTS_TO:
        hits = [s for s in symptoms if pattern.search(s)] or [b for b in mentioned if pattern.search(b)]
        if hits:
            found.append({"name": name, "directory_word": code, "because": ", ".join(dict.fromkeys(hits[:3]))})
    return found[:2] or [{"name": GENERAL, "directory_word": None, "because": ", ".join(symptoms[:3]) or None}]


def place_in(message: str) -> str | None:
    """A place typed in a hospital request ("hospitals near Koramangala"): only used to fill the location box, which the person can change."""
    match = _PLACE.search(message.strip())
    return " ".join(match.group(1).split()).strip(" ,.") if match else None


def visit_checklist(symptoms: list[str], duration: list[str], severity: list[str]) -> str:
    known = []
    if symptoms:
        known.append("your symptoms: " + ", ".join(symptoms))
    if duration:
        known.append("how long: " + ", ".join(duration))
    if severity:
        known.append("how strong: " + ", ".join(severity))
    lines = ["When each symptom started and whether it is getting better or worse", "What makes it better or worse, and anything you were doing when it began",
             "Any other illnesses or long-term conditions you have", "All medicines and supplements you take, and any allergies", "The questions you most want answered"]
    head = "It helps to write these down before your visit:"
    body = "\n".join(f"- {line}" for line in lines)
    recap = "\n\nFrom this conversation so far, mention " + "; ".join(known) + "." if known else ""
    return f"{head}\n{body}{recap}"


def doctors_block(specialties: list[dict]) -> dict:
    """What every reply about doctors carries. `available` is always False here: there is no verified doctor source."""
    return {"available": False, "message": DOCTORS_UNAVAILABLE, "specialties": specialties,
            "note": "A specialty suggestion is general guidance, not a diagnosis. A general physician is a sensible first step if you are unsure."}
