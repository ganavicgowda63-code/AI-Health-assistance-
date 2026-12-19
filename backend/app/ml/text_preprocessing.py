"""Text preprocessing for the Phase 4 symptom-category model (EXPERIMENTAL; not a diagnostic tool).

One representation is used everywhere (training, evaluation, prediction), so the model never sees text prepared one way and is asked about text prepared another:

    original  ->  normalize_text()  ->  mark_negation()  ->  to_model_text()

  * lower-case, unicode (NFC), curly quotes and odd spaces made plain, whitespace collapsed;
  * contractions expanded ("can't" -> "cannot", "don't" -> "do not") so that "no", "not", "never", "without" survive as words;
  * punctuation is turned into spaces EXCEPT that sentence/clause marks are kept for one step, because a negation must not reach across them;
  * NEGATION IS PRESERVED, never stripped: the words stay in the text, and the (up to) 3 words a negation governs are tagged ("no fever" -> "no neg_fever"), so a negated symptom
    does not vote for that symptom. The training data contains no negated symptom at all (its only negations are "not sure what" and "no relief"), so the model cannot learn what a
    negated symptom means; tagging keeps it from reading "no fever" as "fever". This is a behaviour of the code, checked by tests, NOT a measured accuracy on negated text (no labelled negated text exists);
  * no stop-word removal, no stemming, no spelling correction: medically meaningful words are never dropped or guessed at;
  * missing or unusable values (None, NaN, numbers, empty, no letters, very long) never raise: they come back flagged and the predictor abstains.

This module imports nothing from the emergency engine, the language-model code, retrieval or hospital code: the ML component must stay independent of them.
It does not read or modify any dataset.
"""
from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

MAX_CHARS = 2000                    # the training texts are at most 28 words; anything much longer is not a symptom description of the kind this model knows
NEG_WINDOW = 3                      # words after a negation cue that it governs
NEG_PREFIX = "neg_"

# Words that negate what follows. "cannot" / "unable" are NOT here: an inability ("cannot sleep") is itself the symptom.
NEGATION_CUES = frozenset({"no", "not", "never", "without", "none", "neither", "nor", "nothing", "denies", "denied", "deny"})
# Words that end a negation's reach ("no fever but cough": the cough is not negated).
_CONTRAST = frozenset({"but", "however", "although", "though", "yet", "except", "whereas"})
_BOUNDARY = frozenset({".", ",", ";", ":", "!", "?"})

_UNICODE_MAP = str.maketrans({
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", "　": " ", "​": "", "‌": "", "‍": "", "﻿": "", "­": "",
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "`": "'", "´": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": ".",
})
_CONTRACTIONS = [(re.compile(p), r) for p, r in [
    (r"\bcan'?t\b", "cannot"), (r"\bcan not\b", "cannot"), (r"\bwon'?t\b", "will not"), (r"\bdon'?t\b", "do not"), (r"\bdoesn'?t\b", "does not"), (r"\bdidn'?t\b", "did not"),
    (r"\bisn'?t\b", "is not"), (r"\baren'?t\b", "are not"), (r"\bwasn'?t\b", "was not"), (r"\bweren'?t\b", "were not"), (r"\bhaven'?t\b", "have not"), (r"\bhasn'?t\b", "has not"),
    (r"\bhadn'?t\b", "had not"), (r"\bcouldn'?t\b", "could not"), (r"\bshouldn'?t\b", "should not"), (r"\bwouldn'?t\b", "would not"), (r"\bain'?t\b", "is not"),
    (r"\bi'm\b", "i am"), (r"\bi've\b", "i have"), (r"\bi'll\b", "i will"), (r"\bi'd\b", "i would"), (r"\bit's\b", "it is"), (r"\b(\w+)n't\b", r"\1 not"),
]]
_PUNCT_KEEP_BOUNDARY = re.compile(r"[^a-z0-9\s.,;:!?']")
_BOUNDARY_SPACING = re.compile(r"\s*([.,;:!?])\s*")
_LETTER = re.compile(r"[a-z]")


@dataclass(frozen=True)
class PreparedText:
    original: object                 # exactly what the caller gave (not changed)
    normalized: str                  # lower-case, expanded, clause punctuation kept
    model_text: str                  # what the vectoriser sees: negation-tagged, punctuation removed
    valid: bool = True
    problem: str = ""                # "" | "missing" | "not_text" | "empty" | "too_long" | "no_letters"
    negation_detected: bool = False
    n_words: int = 0


def clean_value(value) -> tuple[str, str]:
    """(text, problem) for any input: None, NaN, numbers, bytes and containers give ("", problem); nothing raises."""
    if value is None:
        return "", "missing"
    if isinstance(value, float) and math.isnan(value):
        return "", "missing"
    if not isinstance(value, str):
        return "", "not_text"
    if not value.strip():
        return "", "empty"
    if len(value) > MAX_CHARS:
        return "", "too_long"
    return value, ""


def normalize_text(text: str) -> str:
    """Lower-case, unicode and whitespace normalisation, contractions expanded. Clause punctuation (. , ; : ! ?) is kept, spaced, for the negation step. Negation words are kept."""
    t = unicodedata.normalize("NFC", str(text)).translate(_UNICODE_MAP).lower()
    for rx, rep in _CONTRACTIONS:
        t = rx.sub(rep, t)
    t = t.replace("&", " and ").replace("/", " or ")
    t = _PUNCT_KEEP_BOUNDARY.sub(" ", t)
    t = re.sub(r"(?<![a-z])'|'(?![a-z])", " ", t)                    # stray apostrophes; keeps the inside of words like "child's"
    t = _BOUNDARY_SPACING.sub(r" \1 ", t)
    return re.sub(r"\s+", " ", t).strip()


def mark_negation(normalized: str, window: int = NEG_WINDOW) -> tuple[str, bool]:
    """Tag the words a negation governs: "no relief with pain" -> "no neg_relief neg_with neg_pain". The cue word itself is kept as is.
    The reach ends at punctuation or a contrast word ("but", "however"), and after `window` words. Returns (text, any negation cue present)."""
    out: list[str] = []
    left = 0
    seen_cue = False
    for tok in normalized.split():
        if tok in _BOUNDARY or tok in _CONTRAST:
            left = 0
            out.append(tok)
        elif tok in NEGATION_CUES:
            seen_cue = True
            left = window
            out.append(tok)
        elif left > 0:
            out.append(NEG_PREFIX + tok)
            left -= 1
        else:
            out.append(tok)
    return " ".join(out), seen_cue


def to_model_text(normalized_marked: str) -> str:
    """Remove the clause punctuation. What is left is the string the TF-IDF vectoriser reads."""
    return re.sub(r"\s+", " ", " ".join(t for t in normalized_marked.split() if t not in _BOUNDARY)).strip()


def prepare_text(value) -> PreparedText:
    """The one entry point. Never raises. The original value is kept untouched in `.original`."""
    text, problem = clean_value(value)
    if problem:
        return PreparedText(original=value, normalized="", model_text="", valid=False, problem=problem)
    normalized = normalize_text(text)
    if not _LETTER.search(normalized):
        return PreparedText(original=value, normalized=normalized, model_text="", valid=False, problem="no_letters")
    marked, negated = mark_negation(normalized)
    model_text = to_model_text(marked)
    return PreparedText(original=value, normalized=normalized, model_text=model_text, valid=True, negation_detected=negated, n_words=len(model_text.split()))


def preprocess_series(values) -> list[str]:
    """Model text for every value; an unusable value gives "" (it is flagged by prepare_text, and the predictor abstains on it). Used for training and evaluation."""
    return [prepare_text(v).model_text for v in values]


def inspect_duplicates(texts, labels=None) -> dict:
    """Duplicate inspection of a text column (and optionally its labels), after normalisation. Read-only; nothing is dropped here."""
    norm = [prepare_text(t).model_text for t in texts]                       # punctuation-insensitive, negation-tagged: "no fever" and "fever" are different texts
    n = len(norm)
    distinct = len(set(norm))
    out = {"rows": n, "distinct_normalised_texts": distinct, "duplicate_rows": n - distinct, "empty_after_cleaning": sum(1 for s in norm if not s)}
    if labels is not None:
        by: dict[str, set] = {}
        for s, lab in zip(norm, labels):
            by.setdefault(s, set()).add(lab)
        conflict = {s for s, labs in by.items() if len(labs) > 1 and s}
        out["texts_under_several_labels"] = len(conflict)
        out["rows_in_conflict"] = sum(1 for s in norm if s in conflict)
    return out
