"""The vocabulary the Phase 5 pipeline recognises. It comes from the PHASE 2 PROCESSED DATA, read-only. Nothing in data/ is ever written, and no symptom is invented here.

SYMPTOMS (what the extractor may return as a symptom)
  1. data/processed/symptoms/symptom_catalog.csv       the 131 Kaggle symptom names (display_name, e.g. "skin rash"). 9 are NOT used, with the reason recorded (EXCLUDED_FROM_CATALOG):
                                                          risk factors, history items, a clinical state and three labels Phase 2 flagged as unclear.
  2. text_symptom_labels_augmented_clean.csv (`label`)    the 105 symptom labels of the augmented set ("head ache", "hard to breath", "sore throat").
  A name that appears in both is one entry with both sources. The catalogue's wording wins when two spellings differ.
  NOT used as aliases: the ~500 synonym phrases found inside the augmented texts (for example "rhinovirus" for "cold symptoms"): they are a generator's equivalences, not verified ones.

CONDITIONS (reported separately, never as symptoms): the disease names of the Phase 2 disease-labelled sets (disease_label_map.csv). A name that is also a symptom stays a symptom.

PLACES: the city, district and state names of data/processed/hospitals/hospitals_clean.csv, so that "near koramangala" can be recognised without a capital letter.

Matching is on LEMMAS with the same normalisation as the user's text (text_preprocessing), so "headaches", "Headache" and "head ache" meet the entry "headache". A compound ("head ache") also gets its one-word form ("headache"), and the
reverse for "-ache" words. Different entries are never merged: "stomach pain", "stomach ache", "belly pain" and "abdominal pain" stay four entries.

If a Phase 2 file is missing the vocabulary is smaller and `Vocabulary.problems` says which; the pipeline still works, and reports the problem.
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .lexicons import BODY_PARTS, DERIVED_FORMS, HEALTH_NOUNS
from .text_preprocessing import lemma_of, normalize_word

ROOT = Path(__file__).resolve().parents[3]
SYMPTOM_DIR = ROOT / "data" / "processed" / "symptoms"
CATALOG = SYMPTOM_DIR / "symptom_catalog.csv"
LABEL_FILE = SYMPTOM_DIR / "text_symptom_labels_augmented_clean.csv"
DISEASE_MAP = SYMPTOM_DIR / "disease_label_map.csv"
HOSPITALS = ROOT / "data" / "processed" / "hospitals" / "hospitals_clean.csv"

EXCLUDED_FROM_CATALOG = {
    "extra_marital_contacts": "a risk factor rather than a symptom (Phase 2 review note)",
    "family_history": "history item, not something a person reports as a current symptom",
    "history_of_alcohol_consumption": "history item, not a current symptom",
    "receiving_blood_transfusion": "history item, not a current symptom",
    "receiving_unsterile_injections": "history item, not a current symptom",
    "coma": "a clinical state, not something a person types about themselves",
    "toxic_look_typhos": "unusual label flagged by Phase 2 for manual review",
    "dischromic_patches": "label flagged by Phase 2 as possibly misspelt ('dyschromic patches'); meaning unclear",
    "scurring": "label flagged by Phase 2 as possibly misspelt ('scarring'); meaning unclear",
}
_CONDITION_LIKE = re.compile(r"\b(infection|injury|fracture|sprain|poisoning|burn|wound|exhaustion|acne|hemorrhoids|concussion|sunburn|attack|symptoms|disease|issues?|problems?|failure)\b")


@dataclass(frozen=True)
class Entry:
    canonical: str                                  # the name reported to the caller, as Phase 2 spells it ("stomach pain")
    kind: str                                       # "symptom" | "condition"
    sources: tuple[str, ...]                        # ("symptom_catalog", "symptom_labels_augmented") ...
    forms: tuple[tuple[str, ...], ...]              # lemma tuples that match this entry
    note: str = ""                                  # e.g. "the name looks like a condition or injury rather than a symptom; reported as the dataset names it"


@dataclass
class Vocabulary:
    entries: dict[str, Entry] = field(default_factory=dict)                         # canonical -> Entry
    index: dict[tuple[str, ...], Entry] = field(default_factory=dict)               # lemma tuple -> Entry
    max_len: int = 1
    excluded: dict[str, str] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    health_terms: frozenset = frozenset()                                           # lemma tuples that mark a text as being about health

    def symptoms(self) -> list[Entry]:
        return [e for e in self.entries.values() if e.kind == "symptom"]

    def conditions(self) -> list[Entry]:
        return [e for e in self.entries.values() if e.kind == "condition"]

    def summary(self) -> dict:
        sy, co = self.symptoms(), self.conditions()
        both = [e for e in sy if len(e.sources) > 1]
        return {"symptom_entries": len(sy), "from_catalog": sum("symptom_catalog" in e.sources for e in sy), "from_symptom_labels": sum("symptom_labels_augmented" in e.sources for e in sy),
                "in_both_sources": len(both), "condition_entries": len(co), "excluded_catalog_names": dict(self.excluded), "lemma_forms_indexed": len(self.index), "longest_form_words": self.max_len,
                "symptoms_whose_name_looks_like_a_condition": sorted(e.canonical for e in sy if e.note), "problems": list(self.problems)}


def lemma_tuple(phrase: str) -> tuple[str, ...]:
    """The same normalisation the user's text gets: lower-case, one spelling per variant, lemmas."""
    words = re.findall(r"[a-z]+", phrase.lower().replace("_", " "))
    out: list[str] = []
    for w in words:
        for part in normalize_word(w):
            out.append(lemma_of(part))
    return tuple(out)


def _forms_for(name: str) -> set[tuple[str, ...]]:
    base = lemma_tuple(name)
    forms = {base}
    if len(base) == 2:                                           # "head ache" -> "headache"
        forms.add((lemma_of(base[0] + base[1]),))
    if len(base) == 1 and base[0].endswith("ache") and len(base[0]) > 4:          # "headache" -> "head ache"
        forms.add((lemma_of(base[0][:-4]), "ache"))
    return {f for f in forms if f}


def _read_column(path: Path, column: str) -> list[str]:
    with open(path, encoding="utf-8", newline="") as fh:
        return [row[column] for row in csv.DictReader(fh) if row.get(column)]


@lru_cache(maxsize=1)
def get_vocabulary() -> Vocabulary:
    v = Vocabulary(excluded=dict(EXCLUDED_FROM_CATALOG))
    pending: dict[str, dict] = {}                                   # canonical -> {"sources": [...], "names": set()}

    def add(canonical: str, source: str, extra_names: set[str] | None = None):
        slot = pending.setdefault(canonical, {"sources": [], "names": set()})
        if source not in slot["sources"]:
            slot["sources"].append(source)
        slot["names"].add(canonical)
        slot["names"] |= extra_names or set()

    try:
        with open(CATALOG, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                if row["standard_name"] in EXCLUDED_FROM_CATALOG:
                    continue
                add(row["display_name"].strip().lower(), "symptom_catalog", {row["standard_name"].replace("_", " ")})
    except OSError as exc:
        v.problems.append(f"symptom_catalog.csv not readable ({type(exc).__name__})")
    by_form: dict[tuple[str, ...], str] = {}
    for canon, slot in pending.items():
        for name in slot["names"]:
            for f in _forms_for(name):
                by_form.setdefault(f, canon)
    try:
        seen = set()
        for label in _read_column(LABEL_FILE, "label"):
            label = label.strip().lower()
            if label in seen:
                continue
            seen.add(label)
            existing = next((by_form[f] for f in _forms_for(label) if f in by_form), None)
            if existing:
                add(existing, "symptom_labels_augmented", {label})            # same name written another way: one entry, two sources
            else:
                add(label, "symptom_labels_augmented")
                for f in _forms_for(label):
                    by_form.setdefault(f, label)
    except OSError as exc:
        v.problems.append(f"text_symptom_labels_augmented_clean.csv not readable ({type(exc).__name__})")

    def finalise(canon: str, slot: dict, kind: str):
        forms: set[tuple[str, ...]] = set()
        for n in slot["names"]:
            forms |= _forms_for(n)
        note = "the name looks like a condition or an injury rather than a symptom; it is reported as the dataset names it" if kind == "symptom" and _CONDITION_LIKE.search(canon) else ""
        v.entries[canon] = Entry(canon, kind, tuple(slot["sources"]), tuple(sorted(forms)), note)

    for canon, slot in pending.items():
        finalise(canon, slot, "symptom")

    cond_pending: dict[str, dict] = {}
    try:
        with open(DISEASE_MAP, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                if row["dataset"] == "symptom_labels_augmented":
                    continue
                name = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", row["label_clean"].lower())).strip()
                if len(name) < 4 or name in v.entries:
                    continue
                cond_pending.setdefault(name, {"sources": ["disease_label_map"], "names": {name}})
    except OSError as exc:
        v.problems.append(f"disease_label_map.csv not readable ({type(exc).__name__})")
    taken = {f for e in v.entries.values() for f in e.forms}
    for canon, slot in cond_pending.items():
        if all(f in taken for f in _forms_for(canon)):                  # a disease name that is also a symptom name stays a symptom
            continue
        finalise(canon, slot, "condition")

    for e in v.entries.values():
        for f in e.forms:
            v.index.setdefault(f, e)
            v.max_len = max(v.max_len, len(f))
    derived = {}
    for word, target in DERIVED_FORMS.items():                           # "nauseous" -> the entry "nausea" (a morphological variant, flagged in the match)
        tgt = lemma_tuple(target)
        if tgt in v.index:
            derived[lemma_tuple(word)] = v.index[tgt]
    for f, e in derived.items():
        if f not in v.index:
            v.index[f] = e
    terms = {lemma_tuple(n) for n in HEALTH_NOUNS} | set(v.index)
    v.health_terms = frozenset(t for t in terms if t)
    return v


@lru_cache(maxsize=1)
def derived_form_keys() -> frozenset:
    return frozenset(lemma_tuple(w) for w in DERIVED_FORMS)


# --------------------------------------------------------------------------------------------- body parts and places
@lru_cache(maxsize=1)
def body_part_index() -> dict[str, str]:
    """lemma of a surface form -> canonical body part."""
    out = {}
    for canon, forms in BODY_PARTS.items():
        for f in forms:
            out[lemma_of(f)] = canon
            out[f] = canon
    return out


@lru_cache(maxsize=1)
def gazetteer() -> dict[tuple[str, ...], str]:
    """lower-case place name (as a tuple of words) -> the kind it was found as ("city", "district", "state"). From the Phase 2 hospitals file."""
    places: dict[tuple[str, ...], str] = {}
    try:
        with open(HOSPITALS, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                for col in ("city", "district", "state"):
                    val = (row.get(col) or "").strip().lower()
                    if not val or not re.fullmatch(r"[a-z]+(?: [a-z]+){0,2}", val) or len(val) < 4:
                        continue
                    places.setdefault(tuple(val.split()), col)
    except OSError:
        return {}
    return places
