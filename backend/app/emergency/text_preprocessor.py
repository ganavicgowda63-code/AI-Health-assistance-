"""Text preprocessing for the Phase 3 emergency rule engine.

What it does (and what it deliberately does not do):
  * validates the input (None, non-text, empty, too long) and never raises: an invalid message gives a flagged, usable result;
  * keeps the ORIGINAL message untouched, for the caller and for context;
  * lower-cases, normalises unicode spaces and quote styles, expands contractions ("can't" -> "cannot"), fixes a SHORT list of unambiguous typos,
    normalises a few phrase variants ("difficulty in breathing" -> "difficulty breathing"), normalises punctuation and whitespace;
  * splits the text into CLAUSES (sentences, and the two halves of "X but Y"), because negation and context are judged clause by clause;
  * never removes medical words, never stems, never drops stop words: "not", "no", "my", "cannot" are all kept, because the context handler needs them.

No spell-checking by similarity is done: a guessed correction could change the medical meaning. Only the typos listed in SPELLING_FIXES are fixed.
This module imports nothing from the language-model, retrieval, ML or hospital code: the emergency engine must stay independent of them.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

MAX_CHARS = 5000

_UNICODE_MAP = str.maketrans({
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", "　": " ",
    "​": "", "‌": "", "‍": "", "﻿": "", "­": "",
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "`": "'", "´": "'",
    "“": '"', "”": '"', "„": '"', "–": "-", "—": "-", "…": ".",
})

# Contractions: expanded so that "can't breathe" and "cannot breathe" are the same phrase, and "don't have" is a plain negation.
# Apostrophe-less forms ("cant", "dont") are common in chat and are expanded only where they cannot be another word.
_CONTRACTIONS = [
    (r"\bcan'?t\b", "cannot"), (r"\bcan not\b", "cannot"), (r"\bwon'?t\b", "will not"), (r"\bdon'?t\b", "do not"), (r"\bdoesn'?t\b", "does not"), (r"\bdidn'?t\b", "did not"),
    (r"\bisn'?t\b", "is not"), (r"\baren'?t\b", "are not"), (r"\bwasn'?t\b", "was not"), (r"\bweren'?t\b", "were not"), (r"\bhaven'?t\b", "have not"), (r"\bhasn'?t\b", "has not"),
    (r"\bhadn'?t\b", "had not"), (r"\bcouldn'?t\b", "could not"), (r"\bshouldn'?t\b", "should not"), (r"\bwouldn'?t\b", "would not"), (r"\bain'?t\b", "is not"),
    (r"\bi'm\b", "i am"), (r"\bi've\b", "i have"), (r"\bi'll\b", "i will"), (r"\bi'd\b", "i would"), (r"\bit's\b", "it is"), (r"\bthat's\b", "that is"), (r"\bthere's\b", "there is"),
    (r"\b(you|we|they)'re\b", r"\1 are"), (r"\b(you|we|they)'ve\b", r"\1 have"),
    (r"\bim\b(?= (?:having|not|feeling|so|very|unable|struggling|really|scared|afraid|worried|dying))", "i am"),
]
# Only typos that cannot be anything else. Anything uncertain is left alone.
SPELLING_FIXES = {
    "unconcious": "unconscious", "unconscous": "unconscious", "unconsious": "unconscious", "unconcius": "unconscious", "dificulty": "difficulty", "difficulity": "difficulty",
    "diffculty": "difficulty", "breathin": "breathing", "brething": "breathing", "bleading": "bleeding", "bleedin": "bleeding", "slured": "slurred", "droping": "dropping",
    "anaphalaxis": "anaphylaxis", "anaphalactic": "anaphylactic", "alergic": "allergic", "allergc": "allergic",
}
# Phrase variants that mean the same thing for matching. Each is a plain re-wording of the SAME words, not a new meaning.
_PHRASES = [
    (r"\bdifficulty (?:in|with|of) ", "difficulty "), (r"\btrouble (?:in|with|of) ", "trouble "), (r"\bproblems? (?:in|with|of) (?=breath)", "problems "),
    (r"\bshort of breath\b", "shortness of breath"), (r"\bchest pains\b", "chest pain"),
    (r"\bcannot (?:properly )?breath\b", "cannot breathe"), (r"\bcannot (\w+) (?:properly|clearly|normally|well)\b", r"cannot \1 properly"),
    (r"\b(?:a )?(?:lot|lots) of blood\b", "a lot of blood"), (r"\bpassing out\b", "passed out"),
]
_COMPILED_CONTRACTIONS = [(re.compile(p, re.I), r) for p, r in _CONTRACTIONS]
_COMPILED_PHRASES = [(re.compile(p, re.I), r) for p, r in _PHRASES]
_SPELL = re.compile(r"\b(" + "|".join(sorted(map(re.escape, SPELLING_FIXES), key=len, reverse=True)) + r")\b")
_DROP = re.compile(r"[^a-z0-9\s.,;:!?'\-]")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|\n+")
# The two halves of "X but Y" are separate clauses: a negation in one must not reach into the other ("no fever but cannot breathe").
_CONTRAST = re.compile(r"\s+(?:but|however|although|though|yet|whereas|except that|even though)\s+")
# A new subject also starts a new clause: "I have chest pain, I had a heart attack 5 years ago" and "I do not have fever and I cannot breathe" are each two statements,
# so a time cue or a negation in one cannot reach into the other. Lists such as "no fever, cough or chest pain" have no new subject and stay whole.
_SUBJECT_SPLIT = re.compile(r",\s+(?=(?:i|he|she|they|we)\s)|\s+and\s+(?=(?:i|he|she|they|we)\s)")


@dataclass(frozen=True)
class Clause:
    text: str            # normalised text of the clause, with its sentence punctuation kept at the end
    index: int


@dataclass(frozen=True)
class PreparedMessage:
    original: str                                   # exactly what the caller sent
    normalized: str                                 # lower-case, expanded, cleaned
    clauses: tuple[Clause, ...] = ()
    valid: bool = True
    problem: str = ""                               # why the input is not usable: "not_text" | "empty" | "too_long" | "no_letters"
    changes: tuple[str, ...] = field(default_factory=tuple)      # which normalisation steps changed something (for transparency)


def validate_message(message) -> tuple[bool, str]:
    """(ok, problem). Never raises."""
    if message is None or not isinstance(message, str):
        return False, "not_text"
    if not message.strip():
        return False, "empty"
    if len(message) > MAX_CHARS:
        return False, "too_long"
    if not re.search(r"[A-Za-zÀ-ɏ]", message):
        return False, "no_letters"
    return True, ""


def normalize_text(text: str) -> tuple[str, list[str]]:
    """The normalised text and the list of steps that changed it."""
    steps: list[str] = []
    t = unicodedata.normalize("NFC", text)
    t2 = t.translate(_UNICODE_MAP)
    if t2 != t:
        steps.append("unicode spaces and quote styles")
    t = t2.replace("\r", "\n").lower()
    before = t
    for pat, rep in _COMPILED_CONTRACTIONS:
        t = pat.sub(rep, t)
    if t != before:
        steps.append("contractions expanded")
    before = t
    t = _SPELL.sub(lambda m: SPELLING_FIXES[m.group(1)], t)
    if t != before:
        steps.append("unambiguous typos fixed")
    t = t.replace("&", " and ").replace("/", " or ")
    t = _DROP.sub(" ", t)
    t = re.sub(r"(?<=\w)-(?=\w)", " ", t)                 # "life-threatening" -> "life threatening"
    t = re.sub(r"\s-\s|^-|-$", " ", t)
    t = re.sub(r"([.!?;])\1+", r"\1", t)                  # "!!!" and "..." -> one mark
    t = re.sub(r"\s*([.!?;,:])\s*", r"\1 ", t)
    t = re.sub(r"[ \t]+", " ", t).strip()
    before = t
    for pat, rep in _COMPILED_PHRASES:
        t = pat.sub(rep, t)
    if t != before:
        steps.append("phrase variants normalised")
    t = re.sub(r"\s+", " ", t).strip()
    return t, steps


def split_clauses(normalized: str) -> tuple[Clause, ...]:
    """Sentences, the halves of 'X but Y', and 'X, I Y' / 'X and I Y'. Other commas do NOT split: 'no fever, cough or chest pain' stays one list."""
    out: list[Clause] = []
    for sentence in (s for s in _SENTENCE_END.split(normalized) if s and s.strip()):
        for half in _CONTRAST.split(" " + sentence + " "):
            for part in _SUBJECT_SPLIT.split(half.strip()):
                part = part.strip()
                if re.search(r"[a-z0-9]", part):
                    out.append(Clause(part, len(out)))
    return tuple(out)


def prepare(message) -> PreparedMessage:
    """Validate, normalise and split. Always returns a PreparedMessage; the original is kept as given."""
    ok, problem = validate_message(message)
    original = message if isinstance(message, str) else ("" if message is None else str(message))
    if not ok:
        return PreparedMessage(original=original, normalized="", clauses=(), valid=False, problem=problem)
    normalized, steps = normalize_text(message)
    return PreparedMessage(original=original, normalized=normalized, clauses=split_clauses(normalized), valid=True, changes=tuple(steps))
