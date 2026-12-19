"""Entity extraction for the Phase 5 NLP pipeline (educational prototype).

Entity types: severity expressions, duration, body parts, age (only when explicitly stated) and location references (only when explicitly stated). Symptoms and negation come from
symptom_extractor.py and negation_detector.py; the pipeline puts them together.

    "I have severe stomach pain for two days."  ->  severity ["severe"], duration ["two days"], body_parts ["stomach"]
    "I am 25 years old and have a headache."    ->  age 25

RULES (each is tested)
  * NOTHING IS INFERRED. No age, duration, severity or place is ever filled in from context or guessed. A missing entity is absent (None or an empty list), not "unknown".
  * Severity is reported AS WRITTEN ("severe", "mild"); it is never turned into a number or a level, and "not bad" is not reported as "bad".
  * Duration covers "for two days", "since yesterday", "for the past week", "three days ago", "all night". The value is parsed only when the quantity is a number or a number word; "a few days" is
    approximate and has no value. "a week" is 1 week (stated), "the past week" has no value (not stated).
  * Body parts come from the text ("my back hurts") and from the matched symptom's own name ("headache" contains head); they are marked with their source. A body word used as something else
    ("come back", "on the other hand") is not reported: it needs a determiner or modifier, a symptom match, or a complaint word beside it.
  * Age needs an explicit statement: "25 years old", "25 year old", "age 25", "aged 25", "25 yo", "I am 25 and ...". 0 to 120 years. In months, weeks or days it is not an `age` in years: it is kept in
    age_details. It records WHO it refers to (self, other, unspecified) by the nearest subject word ("my son is 5 years old" -> other). Two different ages in one message give age = null.
  * Location: "near me" style references, a 6-digit postal code next to "pin", "pincode", "postal code", "zip" or a place word, and place names from the Phase 2 hospital data after a place word (in, near,
    at, around, from, to). Lower-case names are found because the list is data, not capitalisation. It does not geocode, resolve or guess.
  * NOT EXTRACTED, by design: names, phone numbers, e-mail addresses, street addresses, gender, ethnicity, religion, occupation, identity numbers. They are not needed by any Phase 5 function.
This module imports nothing from the emergency, ML, language-model, retrieval or hospital code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .lexicons import APPROX_QUANTITY, INTENSIFIERS, NUMBER_WORDS, SEVERITY, TIME_UNITS
from .intent_classifier import question_spans
from .text_preprocessing import PreparedMessage, lemma_of
from .vocabulary import body_part_index, gazetteer

_SELF = frozenset({"i", "me", "my", "myself", "mine", "we", "our", "us"})
_OTHER = frozenset({"he", "she", "they", "him", "her", "them", "his", "hers", "their", "someone", "somebody", "father", "dad", "mother", "mom", "mum", "parent", "husband", "wife", "son", "daughter",
                    "child", "baby", "kid", "toddler", "brother", "sister", "grandfather", "grandmother", "grandpa", "grandma", "friend", "patient", "uncle", "aunt", "boy", "girl", "man", "woman",
                    "colleague", "neighbour", "neighbor", "infant", "newborn", "cousin"})
_BODY_MODIFIERS = frozenset({"my", "the", "his", "her", "their", "our", "your", "a", "an", "left", "right", "upper", "lower", "whole", "entire", "both", "sore", "swollen", "aching", "painful", "stiff",
                             "numb", "dry", "red", "itchy", "bad"})
_PLACE_PREPS = frozenset({"in", "near", "at", "around", "from", "to", "of", "outside", "close"})
_RELATIVE_LOCATION = (("near", "me"), ("nearby",), ("near", "here"), ("around", "me"), ("close", "to", "me"), ("in", "my", "area"), ("near", "my", "location"), ("closest", "to", "me"), ("around", "here"))
_DAY_WORDS = frozenset({"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"})
_PART_OF_DAY = frozenset({"morning", "afternoon", "evening", "night"})
_AGE_NOUNS = frozenset({"man", "woman", "male", "female", "boy", "girl", "child", "patient", "person", "lady", "guy", "infant", "baby", "toddler", "kid"})
_POSSESSIVES = frozenset({"my", "our", "his", "her", "their", "your"})


@dataclass
class Entity:
    type: str
    text: str                                   # the value reported ("severe", "two days", "stomach")
    original_phrase: str                        # the user's words
    start: int
    end: int
    first: int = -1
    last: int = -1
    details: dict = field(default_factory=dict)


@dataclass
class EntityResult:
    severity: list[Entity] = field(default_factory=list)
    duration: list[Entity] = field(default_factory=list)
    body_parts: list[Entity] = field(default_factory=list)
    locations: list[Entity] = field(default_factory=list)
    age: int | None = None
    age_details: dict | None = None
    ages_found: list[dict] = field(default_factory=list)


def subject_of(prepared: PreparedMessage, idx: int) -> str:
    """"self" | "other" | "unspecified": the nearest subject word before token idx in the same sentence (within 8 tokens), else after it ("a 40 year old man")."""
    toks = prepared.tokens
    if not toks or idx >= len(toks):
        return "unspecified"
    sent = toks[idx].sentence
    for k in range(idx, max(-1, idx - 9), -1):
        t = toks[k]
        if t.kind != "word" or t.sentence != sent:
            continue
        if t.norm in _OTHER:
            return "other"
        if t.norm in _SELF:
            return "self"
    return "unspecified"


def _qty(prepared: PreparedMessage, i: int):
    """Quantity starting at token i: (value or None, approximate, last token index, quantity words) or None."""
    toks = prepared.tokens
    n = len(toks)
    if i >= n or toks[i].kind == "punct":
        return None
    t = toks[i]
    if t.kind == "number":
        try:
            v = float(t.norm)
        except ValueError:
            return None
        return (int(v) if v == int(v) else v, False, i)
    w = t.norm
    if w in NUMBER_WORDS:
        v = NUMBER_WORDS[w]
        if i + 1 < n and toks[i + 1].norm in NUMBER_WORDS and NUMBER_WORDS[toks[i + 1].norm] < 10 and v >= 20:      # "twenty five"
            return (v + NUMBER_WORDS[toks[i + 1].norm], False, i + 1)
        return (v, False, i)
    if w in ("a", "an"):
        if i + 1 < n and toks[i + 1].norm in APPROX_QUANTITY:
            j = i + 1
            if j + 1 < n and toks[j + 1].norm == "of":
                j += 1
            return (None, True, j)
        return (1, False, i)
    if w in APPROX_QUANTITY:
        j = i
        if j + 1 < n and toks[j + 1].norm == "of":
            j += 1
        return (None, True, j)
    return None


def _unit(prepared: PreparedMessage, i: int):
    toks = prepared.tokens
    if i < len(toks) and toks[i].kind == "word":
        u = TIME_UNITS.get(toks[i].lemma) or TIME_UNITS.get(toks[i].norm)
        if u:
            return u
    return None


def _severity(prepared: PreparedMessage, symptom_spans) -> list[Entity]:
    toks = prepared.tokens
    out: list[Entity] = []
    asked = question_spans(prepared)                                             # "Is a headache serious?" asks about severity; it does not state one
    for i, t in enumerate(toks):
        if t.kind != "word" or t.norm not in SEVERITY or any(a <= i <= b for a, b in asked):
            continue
        if i >= 1 and toks[i - 1].norm in ("not", "no", "never", "without") and toks[i - 1].sentence == t.sentence:
            continue                                                             # "not bad", "not severe": the severity is denied, not reported
        first = i
        if i >= 1 and toks[i - 1].norm in INTENSIFIERS and toks[i - 1].sentence == t.sentence:
            first = i - 1
        ent = Entity("severity", SEVERITY[t.norm], prepared.span_text(first, i), toks[first].start, t.end, first, i)
        for s in symptom_spans:                                                  # attached only if the symptom follows directly ("severe stomach pain")
            if 0 < s[0] - i <= 3 and all(toks[k].kind == "word" for k in range(i + 1, s[0])):
                ent.details["attached_to"] = s[2]
                break
        out.append(ent)
    return out


def _duration(prepared: PreparedMessage) -> list[Entity]:
    toks = prepared.tokens
    n = len(toks)
    out: list[Entity] = []
    used = [False] * n
    sent = lambda a, b: all(toks[k].sentence == toks[a].sentence and toks[k].kind != "punct" for k in range(a, b + 1))        # noqa: E731

    def emit(first: int, last: int, text_from: int, kind: str, value, unit, approximate: bool = False):
        text = prepared.span_text(text_from, last).lower()
        out.append(Entity("duration", re.sub(r"\s+", " ", text), prepared.span_text(first, last), toks[first].start, toks[last].end, first, last,
                          {"kind": kind, "value": value, "unit": unit, "approximate": approximate}))
        for k in range(first, last + 1):
            used[k] = True

    for i in range(n):
        if used[i] or toks[i].kind == "punct":
            continue
        w = toks[i].norm
        # since ...
        if w == "since" and i + 1 < n:
            j = i + 1
            nxt = toks[j].norm
            if nxt == "yesterday" or (nxt in ("this", "last") and j + 1 < n and (toks[j + 1].norm in _PART_OF_DAY or _unit(prepared, j + 1))):
                last = j if nxt == "yesterday" else j + 1
                if sent(i, last):
                    emit(i, last, i, "since", None, None)
                    continue
            if nxt in _DAY_WORDS and sent(i, j):
                emit(i, j, i, "since", None, None)
                continue
            if nxt == "the" and j + 1 < n and toks[j + 1].norm in _PART_OF_DAY and sent(i, j + 1):
                emit(i, j + 1, i, "since", None, None)
                continue
            q = _qty(prepared, j)
            if q and q[2] + 1 < n and _unit(prepared, q[2] + 1) and sent(i, q[2] + 1):
                emit(i, q[2] + 1, i, "since", q[0], _unit(prepared, q[2] + 1), q[1])
                continue
        # for/over/during (the) (past|last) QTY UNIT, and "QTY UNIT" after "for"
        if w in ("for", "over", "during", "about", "around", "nearly", "almost"):
            j = i + 1
            if j < n and toks[j].norm == "the":
                j += 1
            had_past = False
            if j < n and toks[j].norm in ("past", "last"):
                had_past = True
                j += 1
            q = _qty(prepared, j) if j < n else None
            if q and q[2] + 1 < n and _unit(prepared, q[2] + 1) and sent(i, q[2] + 1):
                emit(i, q[2] + 1, i + 1 if w == "for" else i, "length", q[0], _unit(prepared, q[2] + 1), q[1])
                continue
            if had_past and j < n and _unit(prepared, j) and sent(i, j):
                emit(i, j, i + 1 if w == "for" else i, "length", None, _unit(prepared, j))
                continue
            if w == "for" and j + 1 < n and toks[j].norm == "a" and toks[j + 1].norm in ("long", "while") and sent(i, j + 1):
                last = j + 1
                if toks[j + 1].norm == "long" and j + 2 < n and toks[j + 2].norm == "time":
                    last = j + 2
                emit(i, last, i + 1, "vague", None, None)
                continue
        # QTY UNIT ago
        q = _qty(prepared, i)
        if q and q[2] + 2 < n and _unit(prepared, q[2] + 1) and toks[q[2] + 2].norm == "ago" and sent(i, q[2] + 2):
            emit(i, q[2] + 2, i, "ago", q[0], _unit(prepared, q[2] + 1), q[1])
            continue
        if w == "all" and i + 1 < n and (toks[i + 1].norm in _PART_OF_DAY or toks[i + 1].norm in ("day", "week", "month")) and sent(i, i + 1):
            emit(i, i + 1, i, "span", None, TIME_UNITS.get(toks[i + 1].norm))
    return out


def _age(prepared: PreparedMessage) -> list[dict]:
    """Every explicit age statement: dicts with value, unit, refers_to, the phrase and its token span. Nothing is inferred; a bare number is never an age."""
    toks = prepared.tokens
    n = len(toks)
    found: list[dict] = []
    word = lambda k: toks[k].norm if 0 <= k < n else ""                                  # noqa: E731
    for i in range(n):
        if toks[i].kind != "number":
            continue
        try:
            v = float(toks[i].norm)
        except ValueError:
            continue
        if v != int(v) or not 0 <= v <= 120:
            continue
        v = int(v)
        unit, pattern, first, last = None, "", i, i
        if word(i + 1) in ("year", "years", "yr", "yrs") and word(i + 2) == "old":
            unit, pattern, last = "year", "N years old", i + 2
        elif word(i + 1) in ("year", "years") and word(i + 2) == "of" and word(i + 3) == "age":
            unit, pattern, last = "year", "N years of age", i + 3
        elif word(i + 1) == "yo":
            unit, pattern, last = "year", "N yo", i + 1
        elif word(i + 1) == "y" and word(i + 2) == "o":
            unit, pattern, last = "year", "N y o", i + 2
        elif word(i + 1) in ("month", "months", "week", "weeks", "day", "days") and word(i + 2) == "old":
            unit, pattern, last = TIME_UNITS.get(lemma_of(word(i + 1)), "month"), "N months old", i + 2
        elif word(i - 1) in ("age", "aged"):
            unit, pattern, first = "year", "age N", i - 1
        elif word(i - 2) == "i" and word(i - 1) in ("am", "was") and (i + 1 >= n or toks[i + 1].kind == "punct" or word(i + 1) in ("and", "but", "with", "since", "female", "male")):
            unit, pattern, first = "year", "I am N", i - 2
        if not unit:
            continue
        if pattern == "I am N":
            refers = "self"
        else:
            refers = subject_of(prepared, first)
            after = word(last + 1)
            if after in _AGE_NOUNS:                                                        # "a 40 year old man": who is not stated, unless "I am a 40 year old man" or "my 6 month old baby"
                before = [word(k) for k in range(max(0, first - 3), first)]
                refers = "self" if before[-3:] in (["i", "am", "a"], ["i", "am", "an"]) or before[-2:] == ["i", "am"] else "other" if any(b in _POSSESSIVES for b in before) else "unspecified"
            elif after in _OTHER:                                                          # "my 5 year old son"
                refers = "other"
        found.append({"value": v, "unit": unit, "refers_to": refers, "original_phrase": prepared.span_text(first, last), "start": toks[first].start, "end": toks[last].end,
                      "pattern": pattern, "first": first, "last": last})
    return found


def _locations(prepared: PreparedMessage) -> list[Entity]:
    toks = prepared.tokens
    n = len(toks)
    out: list[Entity] = []
    used = [False] * n
    for i in range(n):
        for rel in _RELATIVE_LOCATION:
            L = len(rel)
            if i + L <= n and tuple(t.norm for t in toks[i:i + L]) == rel and not any(used[i:i + L]):
                out.append(Entity("location", prepared.span_text(i, i + L - 1).lower(), prepared.span_text(i, i + L - 1), toks[i].start, toks[i + L - 1].end, i, i + L - 1, {"type": "relative_to_user"}))
                for k in range(i, i + L):
                    used[k] = True
                break
    for i, t in enumerate(toks):                                                  # postal code
        if t.kind == "number" and re.fullmatch(r"[1-9]\d{5}", t.norm) and not used[i]:
            prev = [toks[k].norm for k in range(max(0, i - 3), i)]
            if any(p in ("pin", "pincode", "postal", "postcode", "zip", "code", "near", "in", "at", "area") for p in prev):
                out.append(Entity("location", t.norm, t.text, t.start, t.end, i, i, {"type": "postal_code"}))
                used[i] = True
    places = gazetteer()
    for i in range(n):
        if used[i] or toks[i].kind != "word" or i == 0 or toks[i - 1].norm not in _PLACE_PREPS:
            continue
        for L in (3, 2, 1):
            if i + L <= n and all(toks[k].kind == "word" for k in range(i, i + L)):
                key = tuple(toks[k].norm for k in range(i, i + L))
                if key in places and not any(used[i:i + L]):
                    out.append(Entity("location", " ".join(key), prepared.span_text(i, i + L - 1), toks[i].start, toks[i + L - 1].end, i, i + L - 1,
                                      {"type": places[key], "source": "Phase 2 hospital data place names"}))
                    for k in range(i, i + L):
                        used[k] = True
                    break
    out.sort(key=lambda e: e.first)
    return out


def _body_parts(prepared: PreparedMessage, symptom_spans) -> list[Entity]:
    toks = prepared.tokens
    idx = body_part_index()
    out: list[Entity] = []
    in_span = {k for s in symptom_spans for k in range(s[0], s[1] + 1)}
    for i, t in enumerate(toks):
        if t.kind != "word":
            continue
        part = idx.get(t.lemma) or idx.get(t.norm)
        if not part:
            continue
        prev = toks[i - 1].norm if i >= 1 and toks[i - 1].sentence == t.sentence else ""
        nxt = toks[i + 1].lemma if i + 1 < len(toks) and toks[i + 1].sentence == t.sentence else ""
        why = "symptom_phrase" if i in in_span else "text" if prev in _BODY_MODIFIERS or nxt in ("hurt", "ache", "pain", "sore", "swell", "itch", "burn", "sting", "throb") else ""
        if not why:
            continue
        out.append(Entity("body_part", part, prepared.span_text(i, i), t.start, t.end, i, i, {"source": why}))
    for s in symptom_spans:                                                       # compound symptom names: headache -> head, toothache -> tooth
        for k in range(s[0], s[1] + 1):
            w = toks[k].lemma if toks[k].lemma.endswith("ache") else toks[k].norm                 # "headaches" -> lemma "headache"
            if w.endswith("ache") and len(w) > 4 and w[:-4] in idx and not any(e.first == k for e in out):
                out.append(Entity("body_part", idx[w[:-4]], prepared.span_text(k, k), toks[k].start, toks[k].end, k, k, {"source": "symptom_name", "derived_from": w}))
    out.sort(key=lambda e: e.first)
    return out


def extract_entities(prepared: PreparedMessage, symptom_spans=None) -> EntityResult:
    """symptom_spans: list of (first_token, last_token, name) of the matched symptoms (used to attach severity and to find body parts inside symptom names)."""
    res = EntityResult()
    if not prepared.valid or not prepared.tokens:
        return res
    spans = list(symptom_spans or [])
    res.severity = _severity(prepared, spans)
    res.duration = _duration(prepared)
    res.body_parts = _body_parts(prepared, spans)
    res.locations = _locations(prepared)
    ages = _age(prepared)
    res.ages_found = ages
    if ages:
        selfs = [a for a in ages if a["refers_to"] == "self" and a["unit"] == "year"]
        years = [a for a in ages if a["unit"] == "year"]
        pick = None
        if len(selfs) == 1:
            pick = selfs[0]
        elif len(years) == 1 and len({a["value"] for a in ages}) == 1:
            pick = years[0]
        elif len(ages) == 1:
            pick = ages[0]
        if pick:
            res.age_details = {k: v for k, v in pick.items() if k not in ("first", "last")}
            if pick["unit"] == "year" and pick["refers_to"] != "other":                      # another person's age stays in age_details; `age` is not attributed to the user
                res.age = pick["value"]
    return res
