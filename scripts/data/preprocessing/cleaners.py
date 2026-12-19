"""Text, symptom-name and label cleaning functions (pure functions: easy to test, no file access).

Design rule: change FORMATTING, never MEANING. Medical wording, numbers, units and comparison signs are preserved ("< 45 ug/dL" is not an HTML tag).
"""
from __future__ import annotations

import html
import re
import unicodedata

# ------------------------------------------------------------------ text
# Only characters that are spaces/invisible or typographic quotes are normalised; dashes, degree signs, micro signs, accents and Greek letters are kept.
_UNICODE_MAP = str.maketrans({
    " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", " ": " ", "　": " ",      # non-breaking and other spaces
    "​": "", "‌": "", "‍": "", "﻿": "", "­": "",                                          # zero-width characters and soft hyphen
    "‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"',        # curly quotes
})
_HTML_TAGS = ("a|abbr|b|blockquote|br|caption|center|dd|div|dl|dt|em|font|h[1-6]|hr|i|img|li|ol|p|pre|span|strong|sub|sup|"
              "table|tbody|td|th|thead|tr|u|ul")
# A tag is "<" + a KNOWN html element + optional attributes + ">". "<10 ug/dL" and "x < y > z" are not tags and must survive.
_TAG = re.compile(rf"</?(?:{_HTML_TAGS})(?:\s[^<>]*)?/?>", re.I)
_ENTITY = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]{1,8});")
_SPACES = re.compile(r"\s+")


def normalize_unicode(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(_UNICODE_MAP)


def strip_html(text: str) -> str:
    """Remove real HTML tags (each becomes a space so words do not run together) and decode HTML entities (&amp; -> &)."""
    text = _TAG.sub(" ", text)
    if _ENTITY.search(text):
        text = html.unescape(text)
    return text


def normalize_whitespace(text: str) -> str:
    return _SPACES.sub(" ", text).strip()


def clean_text(text: str | None) -> str:
    """HTML out, odd spaces/quotes normalised, whitespace collapsed. Returns '' for None."""
    if text is None:
        return ""
    return normalize_whitespace(normalize_unicode(strip_html(str(text))))


def clean_question(text: str | None) -> str:
    """clean_text plus the one MedQuAD formatting quirk: ' ?' at the end becomes '?' ("What is (are) Asthma ?" -> "What is (are) Asthma?")."""
    return re.sub(r"\s+\?$", "?", clean_text(text))


def dedupe_key(text: str) -> str:
    """Case-insensitive, whitespace-insensitive comparison key (used only to FIND duplicates; the stored text keeps its case)."""
    return normalize_whitespace(text).casefold()


def non_space_signature(text: str) -> str:
    """The text without any whitespace: two strings with the same signature differ only by spaces/line breaks."""
    return _SPACES.sub("", text)


# ------------------------------------------------------------------ symptom names
# Spelling corrections that are certain (a plural that is not English, a misspelt medical word). Everything else is only flagged for review.
SYMPTOM_SPELLING_FIXES = {"cold_hands_and_feets": "cold_hands_and_feet", "swollen_extremeties": "swollen_extremities"}
# Names that look misspelt but are NOT changed because the intended symptom is not certain: reported for manual review.
SYMPTOM_REVIEW = {"scurring": "possibly 'scarring'", "dischromic_patches": "possibly 'dyschromic patches'", "extra_marital_contacts": "a risk factor rather than a symptom",
                  "toxic_look_typhos": "unusual label ('toxic look (typhos)')", "altered_sensorium": "clinical term for altered mental state"}


def standardize_symptom_name(raw: str) -> tuple[str, str]:
    """Returns (standard_name, change_type). Standard form: lower case, words joined by single underscores, no brackets or stray spaces.
    change_type: 'unchanged' | 'format' (case/space/bracket only) | 'spelling' (a certain correction from SYMPTOM_SPELLING_FIXES)."""
    s = raw.strip().lower()
    s = re.sub(r"[()]", "", s)
    s = re.sub(r"\s*_\s*", "_", s)                 # "dischromic _patches" -> "dischromic_patches"
    s = re.sub(r"\s+", "_", s)                      # "spotting urination" -> "spotting_urination"
    s = re.sub(r"_+", "_", s).strip("_")
    fixed = SYMPTOM_SPELLING_FIXES.get(s, s)
    if fixed != s:
        return fixed, "spelling"
    return s, ("unchanged" if s == raw else "format")


def display_name(standard: str) -> str:
    return standard.replace("_", " ")


# ------------------------------------------------------------------ disease labels
# Certain corrections only: misspellings, an acronym written in full everywhere else, an alias in brackets. Merging DIFFERENT diseases is never done.
LABEL_FIXES = {
    "(vertigo) paroymsal positional vertigo": ("(vertigo) paroxysmal positional vertigo", "spelling: 'Paroymsal' -> 'Paroxysmal'"),
    "peptic ulcer diseae": ("peptic ulcer disease", "spelling: 'diseae' -> 'disease'"),
    "dimorphic hemmorhoids(piles)": ("dimorphic hemorrhoids", "spelling 'hemmorhoids' and the alias '(piles)' dropped, to match the other datasets"),
    "gerd": ("gastroesophageal reflux disease", "acronym written in full, as in the other datasets"),
}


def standardize_label(raw: str) -> tuple[str, str]:
    """Returns (clean_label, change). Lower case, single spaces; then the certain fixes above. change is '' when only case/space changed or nothing changed."""
    s = normalize_whitespace(normalize_unicode(raw)).lower()
    if s in LABEL_FIXES:
        fixed, why = LABEL_FIXES[s]
        return fixed, why
    change = "" if s == raw else "format (case/spaces)"
    return s, change


def imbalance_summary(counts: dict[str, int], small_share: float = 0.5) -> dict:
    """Describes how uneven a class distribution is. A class is 'small' when it has under half the median class size."""
    if not counts:
        return {"classes": 0}
    vals = sorted(counts.values())
    median = vals[len(vals) // 2] if len(vals) % 2 else (vals[len(vals) // 2 - 1] + vals[len(vals) // 2]) / 2
    return {"classes": len(counts), "min": vals[0], "median": median, "max": vals[-1], "ratio_max_to_min": round(vals[-1] / vals[0], 2) if vals[0] else None,
            "small_classes": sorted([k for k, v in counts.items() if v < small_share * median]), "highly_imbalanced": bool(vals[0] and vals[-1] / vals[0] >= 3)}
