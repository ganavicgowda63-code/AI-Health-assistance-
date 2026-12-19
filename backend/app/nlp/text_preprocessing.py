"""NLP preprocessing for the Phase 5 pipeline (educational prototype).

    prepare_message("I don't have a headache, but my stomach's been hurting.")  ->  PreparedMessage

What it does:
  * validates the input (None, non-text, empty, too long, no letters or digits) and NEVER raises: an unusable message comes back flagged;
  * keeps the ORIGINAL message exactly as given (`.original`); every token keeps its character offsets into that original, so a matched phrase can always be quoted as the user wrote it;
  * tokenises into words, numbers and punctuation; expands contractions ("don't" -> "do not", "can't" -> "cannot"); lower-cases; fixes a SHORT list of unambiguous spellings (lexicons.SPELLING_VARIANTS);
  * lemmatises where appropriate (WordNet through NLTK when its data is installed, else a small deterministic rule set): headaches -> headache, hurting -> hurt. No network access, ever;
  * handles stop-words SELECTIVELY: they are flagged, and `content_tokens()` leaves them out, but they are never deleted from the token list, and a protected set is never treated as droppable:
    negations (no, not, never, without, neither, nor, none, nothing, cannot), degree and quantity words, and the prepositions that locate a symptom or time it (in, behind, since, for ...).

THE EMERGENCY ENGINE IS NOT GIVEN NORMALISED TEXT. `message_for_emergency_engine()` returns the original string, unchanged, and a test pins that. Nothing in this module can alter what the
Phase 3 rule engine sees. This module imports nothing from the emergency, ML, language-model, retrieval or hospital code.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from .lexicons import SPELLING_VARIANTS

MAX_CHARS = 5000
SENTENCE_END = frozenset({".", "!", "?", ";"})
_TOKEN = re.compile(r"[^\W\d_]+(?:['’`´][^\W\d_]+)*|\d+(?:[.,]\d+)*|[.,;:!?]")

_CONTRACTIONS: dict[str, tuple[str, ...]] = {
    "can't": ("cannot",), "cant": ("cannot",), "cannot": ("cannot",), "won't": ("will", "not"), "wont": ("will", "not"), "don't": ("do", "not"), "dont": ("do", "not"),
    "doesn't": ("does", "not"), "doesnt": ("does", "not"), "didn't": ("did", "not"), "didnt": ("did", "not"), "isn't": ("is", "not"), "isnt": ("is", "not"), "aren't": ("are", "not"),
    "arent": ("are", "not"), "wasn't": ("was", "not"), "wasnt": ("was", "not"), "weren't": ("were", "not"), "werent": ("were", "not"), "haven't": ("have", "not"), "havent": ("have", "not"),
    "hasn't": ("has", "not"), "hasnt": ("has", "not"), "hadn't": ("had", "not"), "hadnt": ("had", "not"), "couldn't": ("could", "not"), "couldnt": ("could", "not"),
    "shouldn't": ("should", "not"), "shouldnt": ("should", "not"), "wouldn't": ("would", "not"), "wouldnt": ("would", "not"), "ain't": ("is", "not"),
    "i'm": ("i", "am"), "im": ("i", "am"), "i've": ("i", "have"), "ive": ("i", "have"), "i'll": ("i", "will"), "i'd": ("i", "would"), "it's": ("it", "is"), "that's": ("that", "is"),
    "there's": ("there", "is"), "he's": ("he", "is"), "she's": ("she", "is"), "what's": ("what", "is"), "you're": ("you", "are"), "we're": ("we", "are"), "they're": ("they", "are"),
    "you've": ("you", "have"), "we've": ("we", "have"), "they've": ("they", "have"), "let's": ("let", "us"),
}
_POSSESSIVE = re.compile(r"^(\w+)'s$")          # "stomach's" -> "stomach"

# --------------------------------------------------------------------------------------------- stop-words, handled selectively
_FALLBACK_STOPWORDS = frozenset("""i me my myself we our ours ourselves you your yours yourself he him his himself she her hers herself it its itself they them their theirs themselves what which who whom
this that these those am is are was were be been being have has had having do does did doing a an the and but if or because as until while of at by for with about against between into through during
before after above below to from up down in out on off over under again further then once here there when where why how all any both each few more most other some such no nor not only own same so
than too very s t can will just don should now""".split())
PROTECTED = frozenset("""no nor not never without neither none nothing cannot can unable few more most less very too only all any some each both enough than same other
in on at by to from up down out off over under above below behind between through into around near of for with since until before after during while again""".split())


@lru_cache(maxsize=1)
def _stopwords() -> frozenset[str]:
    try:
        from nltk.corpus import stopwords
        return frozenset(stopwords.words("english"))
    except Exception:                                        # noqa: BLE001  corpus not installed: use the built-in copy, never download
        return _FALLBACK_STOPWORDS


def is_droppable_stopword(word: str) -> bool:
    return word in _stopwords() and word not in PROTECTED


# --------------------------------------------------------------------------------------------- lemmatisation
_IRREGULAR = {"feet": "foot", "teeth": "tooth", "calves": "calf", "knives": "knife", "lives": "life", "mice": "mouse", "children": "child", "men": "man", "women": "woman",
              "people": "person", "swollen": "swell", "swelling": "swell", "bowels": "bowel", "lungs": "lung", "gums": "gum", "diabetes": "diabetes", "measles": "measles", "mumps": "mumps",
              "herpes": "herpes", "rabies": "rabies", "shingles": "shingles", "chills": "chill", "cramps": "cramp", "pains": "pain", "aches": "ache", "headaches": "headache", "coughs": "cough",
              "sweats": "sweat", "glands": "gland", "nodes": "node", "eyes": "eye", "legs": "leg", "arms": "arm"}
# words that must not be lemmatised, whatever WordNet or the fallback says
_KEEP = frozenset({"diabetes", "measles", "mumps", "herpes", "rabies", "shingles", "gas", "bronchitis", "arthritis", "tonsillitis", "sinusitis", "gastritis", "hepatitis", "appendicitis",
                   "pneumonia", "nausea", "malaise", "lethargy", "polyuria", "less", "dizzy", "feverish", "nauseous", "itchy", "sickness", "illness", "dizziness", "tiredness", "weakness", "numbness"})


@lru_cache(maxsize=1)
def _wordnet():
    try:
        from nltk.stem import WordNetLemmatizer
        lem = WordNetLemmatizer()
        lem.lemmatize("tests")                                    # raises LookupError if the corpus is missing
        return lem
    except Exception:                                            # noqa: BLE001
        return None


def lemmatizer_backend() -> str:
    return "wordnet" if _wordnet() is not None else "rules"


_E_STEMS = frozenset({"ach", "sneez", "bruis", "chok", "wheez", "caus", "breath", "diagnos", "swell"})


def _rule_lemma(w: str) -> str:
    """Deterministic fallback when WordNet data is not installed: plural, -ing and -ed endings only. It only has to be CONSISTENT (the vocabulary and the user text both pass through it),
    not pretty: aches / aching / ache all give 'ache'."""
    cand = w
    if w.endswith("ies") and len(w) > 4:
        cand = w[:-3] + "y"
    elif w.endswith(("ches", "shes", "sses", "xes", "zes")):
        cand = w[:-2]
    elif w.endswith("ing") and len(w) > 5:
        cand = w[:-3]
        if len(cand) > 2 and cand[-1] == cand[-2] and cand[-1] not in "lsz":
            cand = cand[:-1]
    elif w.endswith("ed") and len(w) > 4:
        cand = w[:-2]
        if len(cand) > 2 and cand[-1] == cand[-2] and cand[-1] not in "lsz":
            cand = cand[:-1]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")) and len(w) > 3:
        cand = w[:-1]
    return cand + "e" if cand in _E_STEMS else cand


@lru_cache(maxsize=60_000)
def lemma_of(word: str) -> str:
    """Lemma of one lower-case word. Stop-words, numbers and very short words are returned as they are."""
    if not word.isalpha() or len(word) <= 2 or word in _stopwords() or word in _KEEP:
        return word
    if word in _IRREGULAR:
        return _IRREGULAR[word]
    wn = _wordnet()
    if wn is None:
        return _rule_lemma(word)
    v, n = wn.lemmatize(word, "v"), wn.lemmatize(word, "n")
    if word.endswith(("ing", "ed")) and v != word:
        return v
    return n if n != word else v


# --------------------------------------------------------------------------------------------- data classes
@dataclass(frozen=True)
class Token:
    text: str            # exactly as written in the original message
    norm: str            # lower-case, contraction expanded, spelling normalised
    lemma: str
    start: int           # character offsets into the ORIGINAL message
    end: int
    index: int
    kind: str            # "word" | "number" | "punct"
    sentence: int
    expanded: bool = False          # produced by expanding a contraction ("don't" -> do, not): both parts share the offsets of the original word


@dataclass(frozen=True)
class PreparedMessage:
    original: object                                  # the caller's value, untouched
    valid: bool
    problem: str = ""                                 # "" | "missing" | "not_text" | "empty" | "too_long" | "no_text_content"
    normalized: str = ""                              # normalised text, punctuation spaced out: "i do not have a headache ."
    tokens: tuple[Token, ...] = ()
    changes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def text(self) -> str:
        return self.original if isinstance(self.original, str) else ""

    def span_text(self, first: int, last: int) -> str:
        """The user's own words from token `first` to token `last` (inclusive), cut from the original message."""
        if not self.tokens:
            return ""
        return self.text[self.tokens[first].start:self.tokens[last].end]

    def sentence_bounds(self) -> list[tuple[int, int]]:
        """(first token, last token) of each sentence."""
        out: list[tuple[int, int]] = []
        start = 0
        for i, t in enumerate(self.tokens):
            if t.kind == "punct" and t.norm in SENTENCE_END:
                if i > start:
                    out.append((start, i))
                start = i + 1
        if start < len(self.tokens):
            out.append((start, len(self.tokens) - 1))
        return out

    def content_tokens(self) -> list[Token]:
        """Words and numbers with the droppable stop-words left out (selective stop-word handling). Negations and the protected words stay."""
        return [t for t in self.tokens if t.kind != "punct" and not is_droppable_stopword(t.norm)]


# --------------------------------------------------------------------------------------------- the entry points
def validate_message(message) -> tuple[bool, str]:
    if message is None:
        return False, "missing"
    if not isinstance(message, str):
        return False, "not_text"
    if not message.strip():
        return False, "empty"
    if len(message) > MAX_CHARS:
        return False, "too_long"
    if not re.search(r"[^\W_]", message):
        return False, "no_text_content"
    return True, ""


def normalize_word(word: str) -> tuple[str, ...]:
    """Lower-case, apostrophes made plain, contractions expanded, one spelling per variant. Returns one or two words."""
    w = word.lower().replace("’", "'").replace("`", "'").replace("´", "'")
    if w in _CONTRACTIONS:
        return _CONTRACTIONS[w]
    if w.endswith("n't") and len(w) > 3:
        return (w[:-3], "not")
    m = _POSSESSIVE.match(w)
    if m and m.group(1) not in ("it", "he", "she", "that", "there", "what", "let"):
        w = m.group(1)
    return (SPELLING_VARIANTS.get(w, w),)


def prepare_message(message) -> PreparedMessage:
    """Validate, tokenise and normalise. Never raises; the original is kept exactly as given."""
    ok, problem = validate_message(message)
    if not ok:
        return PreparedMessage(original=message, valid=False, problem=problem)
    text: str = message
    tokens: list[Token] = []
    sentence = 0
    changes: set[str] = set()
    for m in _TOKEN.finditer(text):
        raw = m.group(0)
        start, end = m.span()
        if raw in ".,;:!?":
            tokens.append(Token(raw, raw, raw, start, end, len(tokens), "punct", sentence))
            if raw in SENTENCE_END:
                sentence += 1
            continue
        if raw[0].isdigit():
            tokens.append(Token(raw, raw.replace(",", ""), raw, start, end, len(tokens), "number", sentence))
            continue
        parts = normalize_word(raw)
        if len(parts) > 1:
            changes.add("contractions expanded")
        elif parts[0] != raw.lower():
            changes.add("spelling or apostrophes normalised")
        for p in parts:
            tokens.append(Token(raw, p, lemma_of(p), start, end, len(tokens), "word", sentence, expanded=len(parts) > 1))
    if text != text.lower():
        changes.add("lower-cased")
    normalized = " ".join(t.norm for t in tokens)
    return PreparedMessage(original=message, valid=True, normalized=normalized, tokens=tuple(tokens), changes=tuple(sorted(changes)))


def normalize_text(text) -> str:
    """Just the normalised string (lower-case, contractions expanded, spacing and punctuation regularised). Empty for unusable input."""
    return prepare_message(text).normalized


def message_for_emergency_engine(message) -> str:
    """The text to hand to the Phase 3 emergency engine: THE ORIGINAL, unchanged (never normalised, lemmatised or tokenised). A non-string becomes "" (the engine handles that safely)."""
    if isinstance(message, PreparedMessage):
        message = message.original
    return message if isinstance(message, str) else ""
