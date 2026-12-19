"""Symptom phrase extraction (Phase 5). Finds the symptom and condition names of the Phase 2 vocabulary (vocabulary.py) in a prepared message. It does not diagnose and does not guess.

    prepared = prepare_message("I have a headache and fever, and my stomach has been hurting.")
    extract_symptoms(prepared).matches     # headache, fever, stomach pain (the last through a documented pattern)

HOW A PHRASE IS FOUND
  1. EXACT VOCABULARY MATCH, longest first, on lemmas: "headaches", "Head ache" and "headache" all meet the entry "headache"; "sore throat" is one match, not "sore" plus "throat".
     Different symptoms are never merged: "fever and cough" is two matches; "stomach pain", "stomach ache" and "belly pain" are three different entries.
  2. THREE TRANSPARENT PATTERNS, used only when the result is an entry that EXISTS in the vocabulary (otherwise the phrase is reported as unmatched, not invented):
       body part + hurting     "my stomach has been hurting"      -> "stomach pain" (or "stomach ache"); match_type "body_part_pattern"
       pain + in + body part   "pain in my chest"                 -> "chest pain";                          match_type "pain_location_pattern"
       body part + swollen     "my legs are swollen"              -> "swollen legs";                        match_type "swelling_pattern"
     Pattern matches say so (`exact_wording: false`): the user said "hurting", not "pain". Nothing says the two mean exactly the same to a clinician.
  3. DERIVED FORMS from a short list ("nauseous" for "nausea", "dizzy" for "dizziness"), match_type "derived_form".
THE ORIGINAL PHRASE is always the user's own words, cut from the original message by character offsets.

WHAT IS REPORTED AS UNMATCHED (never as a symptom)
  * a complaint word the vocabulary does not cover ("my toe hurts", "trouble sleeping", "I feel weak"): reason "complaint_not_in_vocabulary";
  * a vague complaint with no symptom named ("I feel unwell", "something is wrong", "I am not feeling well"): reason "vague_complaint".
UNCERTAIN statements ("maybe", "I think", "might be") flag the match `uncertain`; the match is kept.

LIMITS (docs/nlp/phase5_nlp_development.md): the vocabulary is the Phase 2 data, so everyday wording outside it is missed or reported as unmatched ("tummy ache", "hard to breathe", "throwing up", "cold" as in "I have a cold").
Text is read as English only. Misspellings outside lexicons.SPELLING_VARIANTS are not repaired.
This module imports nothing from the emergency, ML, language-model, retrieval or hospital code.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .lexicons import COMPLAINT_PHRASES, COMPLAINT_WORDS, HEDGES, HURT_WORDS, INTENSIFIERS, VAGUE_FEELING_WORDS
from .text_preprocessing import PreparedMessage, Token, is_droppable_stopword, lemma_of
from .vocabulary import Entry, Vocabulary, body_part_index, derived_form_keys, get_vocabulary

_COMPLAINT_LEMMAS = frozenset(lemma_of(w) for w in COMPLAINT_WORDS)
_HURT_LEMMAS = frozenset(lemma_of(w) for w in HURT_WORDS) | {"hurt", "ache", "sore", "painful", "throb", "burn", "sting"}
_FILLER = frozenset({"is", "are", "was", "were", "has", "have", "had", "been", "being", "be", "keeps", "keep", "kept", "getting", "gets", "get", "started", "starting", "begun", "really", "very",
                     "so", "too", "quite", "always", "constantly", "still", "also", "now", "again", "often", "sometimes", "just", "badly", "a", "bit", "little", "lot"})
_DETERMINERS = frozenset({"my", "the", "his", "her", "their", "our", "a", "an", "your", "this", "that"})
_LOCATION_PREPS = frozenset({"in", "at", "around", "behind", "on", "over", "near", "of"})
_PAIN_NOUNS = frozenset({"pain", "ache", "soreness", "discomfort"})
_HEDGE_WORDS = frozenset(h for h in HEDGES if " " not in h)
_HEDGE_PHRASES = tuple(tuple(h.split()) for h in HEDGES if " " in h)
_VAGUE_FRAMES = ({"something"}, {"is", "feels", "feel", "seems", "seem"}, {"wrong", "off", "odd", "strange", "not"})
_NOT_WELL = frozenset({"well", "right", "good", "myself", "okay", "ok", "great"})


@dataclass
class SymptomMatch:
    name: str
    kind: str                                    # "symptom" | "condition"
    first: int                                   # token indices (inclusive)
    last: int
    start: int                                   # character offsets into the original message
    end: int
    original_phrase: str                         # the user's own words
    match_type: str                              # "vocabulary" | "derived_form" | "body_part_pattern" | "pain_location_pattern" | "swelling_pattern"
    exact_wording: bool                          # True when the user's words are the vocabulary name (up to case, spelling variant and plural)
    sources: tuple[str, ...] = ()
    alternatives: tuple[str, ...] = ()           # other vocabulary entries a pattern could equally have chosen
    note: str = ""
    uncertain: bool = False
    uncertainty_cue: str = ""
    sentence: int = 0


@dataclass
class UnmatchedPhrase:
    text: str
    first: int
    last: int
    start: int
    end: int
    reason: str                                  # "complaint_not_in_vocabulary" | "vague_complaint"
    cue: str = ""
    sentence: int = 0


@dataclass
class ExtractionResult:
    matches: list[SymptomMatch] = field(default_factory=list)
    unmatched: list[UnmatchedPhrase] = field(default_factory=list)


def _lemmas(tokens: tuple[Token, ...]) -> list[str | None]:
    return [t.lemma if t.kind == "word" else None for t in tokens]


def _span_ok(tokens: tuple[Token, ...], i: int, j: int) -> bool:
    """Tokens i..j (inclusive) are all words of one sentence."""
    return all(tokens[k].kind == "word" and tokens[k].sentence == tokens[i].sentence for k in range(i, j + 1))


def _make(prepared: PreparedMessage, entry: Entry, i: int, j: int, match_type: str, exact: bool, alternatives: tuple[str, ...] = ()) -> SymptomMatch:
    t = prepared.tokens
    return SymptomMatch(name=entry.canonical, kind=entry.kind, first=i, last=j, start=t[i].start, end=t[j].end, original_phrase=prepared.span_text(i, j), match_type=match_type, exact_wording=exact,
                        sources=entry.sources, alternatives=alternatives, note=entry.note, sentence=t[i].sentence)


def _lookup(vocab: Vocabulary, *forms: tuple[str, ...]) -> list[Entry]:
    out, seen = [], set()
    for f in forms:
        e = vocab.index.get(f)
        if e is not None and e.canonical not in seen:
            seen.add(e.canonical)
            out.append(e)
    return out


def _hedge_before(prepared: PreparedMessage, first: int) -> str:
    """A hedge word or phrase in the same sentence within the five tokens before `first` (or the word 'not sure' style): the statement is uncertain."""
    t = prepared.tokens
    lo = max(0, first - 7)
    window = [x for x in t[lo:first] if x.kind == "word" and x.sentence == t[first].sentence]
    words = [x.norm for x in window]
    for w in words:
        if w in _HEDGE_WORDS:
            return w
    for ph in _HEDGE_PHRASES:
        n = len(ph)
        for k in range(len(words) - n + 1):
            if tuple(words[k:k + n]) == ph:
                return " ".join(ph)
    return ""


def extract_symptoms(prepared: PreparedMessage, vocabulary: Vocabulary | None = None) -> ExtractionResult:
    """Matches (symptoms and conditions, in message order) and unmatched phrases. Never raises on a valid PreparedMessage; an invalid one gives an empty result."""
    res = ExtractionResult()
    if not prepared.valid or not prepared.tokens:
        return res
    vocab = vocabulary or get_vocabulary()
    toks = prepared.tokens
    lem = _lemmas(toks)
    n = len(toks)
    covered = [False] * n
    derived_keys = derived_form_keys()

    def exact_pass(min_words: int, max_words: int) -> None:
        i = 0
        while i < n:
            hit = None
            if lem[i] is not None and not covered[i]:
                for L in range(min(max_words, n - i), min_words - 1, -1):
                    j = i + L - 1
                    if not _span_ok(toks, i, j) or any(covered[k] for k in range(i, j + 1)):
                        continue
                    key = tuple(lem[i:j + 1])
                    e = vocab.index.get(key)
                    if e is not None:
                        hit = (e, j, key)
                        break
            if hit:
                e, j, key = hit
                derived = key in derived_keys and key not in e.forms
                words = tuple(t.norm for t in toks[i:j + 1])
                exact = not derived and any(tuple(lemma_of(w) for w in words) == f for f in e.forms)
                res.matches.append(_make(prepared, e, i, j, "derived_form" if derived else "vocabulary", exact and not derived))
                for k in range(i, j + 1):
                    covered[k] = True
                i = j + 1
            else:
                i += 1

    # ---- 1: exact vocabulary names of two or more words first, longest first ("chest pain", "sore throat")
    exact_pass(2, vocab.max_len)

    # ---- 2: body-part patterns (only onto entries that exist). They run BEFORE single-word matches so that "my legs are swollen" becomes "swollen legs", not the bare word "swelling".
    bp = body_part_index()
    for i in range(n):
        if covered[i] or lem[i] is None:
            continue
        part = bp.get(lem[i]) or bp.get(toks[i].norm)
        if part is None:
            continue
        found = _pattern_for_body_part(prepared, vocab, lem, covered, i, part)
        if found:
            res.matches.append(found)
            for k in range(found.first, found.last + 1):
                covered[k] = True
            if found.match_type == "body_part_pattern":                      # "my stomach and back hurt": the earlier body part hurts too
                extra = _coordinated_earlier_part(prepared, vocab, lem, covered, found, bp)
                if extra:
                    res.matches.append(extra)
                    for k in range(extra.first, extra.last + 1):
                        covered[k] = True

    # ---- 3: single-word vocabulary names and derived forms ("cough", "nauseous")
    exact_pass(1, 1)
    res.matches.sort(key=lambda m: m.first)

    # ---- hedging
    for m in res.matches:
        cue = _hedge_before(prepared, m.first)
        if cue:
            m.uncertain, m.uncertainty_cue = True, cue

    # ---- unmatched: vague complaints, then complaint words nothing covered
    _find_vague(prepared, covered, res)
    _find_complaint_phrases(prepared, covered, res)
    _find_uncovered_complaints(prepared, covered, res)
    res.unmatched.sort(key=lambda u: u.first)
    return res


def _pattern_for_body_part(prepared: PreparedMessage, vocab: Vocabulary, lem, covered, i: int, part: str) -> SymptomMatch | None:
    toks = prepared.tokens
    n = len(toks)
    part_lemma = lemma_of(part)
    # (a) "BODY PART (filler)* HURT-WORD": my stomach has been hurting
    j = i + 1
    while j < n and j - i <= 5 and toks[j].kind == "word" and toks[j].sentence == toks[i].sentence and not covered[j]:
        if lem[j] in _HURT_LEMMAS:
            entries = _lookup(vocab, (part_lemma, "pain"), (part_lemma, "ache"))
            if entries:
                return _make(prepared, entries[0], i, j, "body_part_pattern", False, tuple(e.canonical for e in entries[1:]))
            return None
        if toks[j].norm not in _FILLER:
            break
        j += 1
    # (b) "HURT-ADJECTIVE BODY PART": a sore stomach
    if i >= 1 and not covered[i - 1] and toks[i - 1].kind == "word" and toks[i - 1].sentence == toks[i].sentence and lem[i - 1] in _HURT_LEMMAS:
        entries = _lookup(vocab, (part_lemma, "pain"), (part_lemma, "ache"))
        if entries:
            return _make(prepared, entries[0], i - 1, i, "body_part_pattern", False, tuple(e.canonical for e in entries[1:]))
    # (c) "PAIN in/at/around (my) BODY PART": the pain noun comes BEFORE the body part
    k = i - 1
    while k >= 0 and toks[k].kind == "word" and toks[k].norm in _DETERMINERS and not covered[k]:
        k -= 1
    if k >= 0 and toks[k].kind == "word" and toks[k].norm in _LOCATION_PREPS and not covered[k]:
        k2 = k - 1
        if k2 >= 0 and toks[k2].kind == "word" and not covered[k2] and lem[k2] in _PAIN_NOUNS and toks[k2].sentence == toks[i].sentence:
            entries = _lookup(vocab, (part_lemma, "pain"), (part_lemma, "ache"), (part_lemma, "discomfort"))
            if entries:
                return _make(prepared, entries[0], k2, i, "pain_location_pattern", False, tuple(e.canonical for e in entries[1:]))
        if k2 >= 0 and toks[k2].kind == "word" and not covered[k2] and lem[k2] == "swell" and toks[i].sentence == toks[k2].sentence:
            entries = _lookup(vocab, ("swell", part_lemma), ("swell", "of", part_lemma), (part_lemma, "swell"))
            if entries:
                return _make(prepared, entries[0], k2, i, "swelling_pattern", False, tuple(e.canonical for e in entries[1:]))
    # (e) "BODY PART (is/are) ADJECTIVE" -> the entry "ADJECTIVE BODY PART" when it exists ("my eyes are red" -> "red eyes", "my skin is dry" -> "dry skin")
    j = i + 1
    while j < n and j - i <= 3 and toks[j].kind == "word" and toks[j].sentence == toks[i].sentence and not covered[j]:
        if toks[j].norm not in _FILLER:
            entries = _lookup(vocab, (lem[j], part_lemma))
            if entries and toks[j].norm not in _DETERMINERS:
                return _make(prepared, entries[0], i, j, "adjective_after_body_part_pattern", False)
            break
        j += 1
    # (d) "BODY PART (is/are) swollen"
    j = i + 1
    while j < n and j - i <= 3 and toks[j].kind == "word" and toks[j].sentence == toks[i].sentence and not covered[j]:
        if lem[j] == "swell":
            entries = _lookup(vocab, ("swell", part_lemma), (part_lemma, "swell"), ("swell", "of", part_lemma))
            if entries:
                return _make(prepared, entries[0], i, j, "swelling_pattern", False, tuple(e.canonical for e in entries[1:]))
            return None
        if toks[j].norm not in _FILLER:
            break
        j += 1
    return None


def _coordinated_earlier_part(prepared: PreparedMessage, vocab: Vocabulary, lem, covered, found: SymptomMatch, bp: dict) -> SymptomMatch | None:
    """"stomach and back hurt": `found` is back pain; the part before "and" shares the verb, so it gets its own match over the same words."""
    toks = prepared.tokens
    first_part = next((k for k in range(found.first, found.last + 1) if (bp.get(lem[k]) or bp.get(toks[k].norm))), None)
    if first_part is None:
        return None
    k = first_part - 1
    if k < 0 or toks[k].norm not in ("and", "or") or toks[k].sentence != toks[first_part].sentence:
        return None
    k -= 1
    if k < 0 or toks[k].kind != "word" or covered[k]:
        return None
    part = bp.get(lem[k]) or bp.get(toks[k].norm)
    if part is None:
        return None
    entries = _lookup(vocab, (lemma_of(part), "pain"), (lemma_of(part), "ache"))
    if not entries:
        return None
    return _make(prepared, entries[0], k, found.last, "body_part_pattern", False, tuple(e.canonical for e in entries[1:]))


def _find_vague(prepared: PreparedMessage, covered, res: ExtractionResult) -> None:
    toks = prepared.tokens
    words = [(k, t) for k, t in enumerate(toks) if t.kind == "word"]
    norms = [t.norm for _, t in words]
    used: set[int] = set()

    def add(a: int, b: int, cue: str) -> None:
        ia, ib = words[a][0], words[b][0]
        if any(covered[k] or k in used for k in range(ia, ib + 1)):
            return
        used.update(range(ia, ib + 1))
        res.unmatched.append(UnmatchedPhrase(prepared.span_text(ia, ib), ia, ib, toks[ia].start, toks[ib].end, "vague_complaint", cue, toks[ia].sentence))

    for a in range(len(words)):
        w = norms[a]
        if w in ("feel", "feeling", "felt", "am", "is", "are", "been", "was", "look", "looks", "seem", "seems") and a + 1 < len(words):
            b = a + 1
            while b < len(words) and norms[b] in INTENSIFIERS and words[b][1].sentence == words[a][1].sentence:
                b += 1
            if b < len(words) and norms[b] in VAGUE_FEELING_WORDS and words[b][1].sentence == words[a][1].sentence:
                add(a, b, norms[b])
        if w in ("feel", "feeling", "felt") and a >= 1 and norms[a - 1] == "not" and a + 1 < len(words) and norms[a + 1] in _NOT_WELL:
            add(a - 1, a + 1, "not feeling well")
        if w == "something" and a + 2 < len(words) and norms[a + 1] in _VAGUE_FRAMES[1] and norms[a + 2] in _VAGUE_FRAMES[2]:
            end = a + 2
            if norms[a + 2] == "not" and a + 3 < len(words) and norms[a + 3] == "right":
                end = a + 3
            add(a, end, "something is wrong")
        if w in ("unusual", "strange", "weird", "odd", "new") and a + 1 < len(words) and norms[a + 1] in ("symptom", "symptoms", "feeling", "feelings", "sensation", "sensations", "pain", "pains"):
            add(a, a + 1, "unusual symptoms")


def _find_complaint_phrases(prepared: PreparedMessage, covered, res: ExtractionResult) -> None:
    """Multiword complaint cues ("short of breath", "throwing up"): reported as unmatched, never as a symptom."""
    toks = prepared.tokens
    taken = set()
    for u in res.unmatched:
        taken.update(range(u.first, u.last + 1))
    for i in range(len(toks)):
        for ph in COMPLAINT_PHRASES:
            L = len(ph)
            if i + L <= len(toks) and tuple(t.norm for t in toks[i:i + L]) == ph and not any(covered[k] or k in taken for k in range(i, i + L)) and _span_ok(toks, i, i + L - 1):
                res.unmatched.append(UnmatchedPhrase(prepared.span_text(i, i + L - 1), i, i + L - 1, toks[i].start, toks[i + L - 1].end, "complaint_not_in_vocabulary", " ".join(ph), toks[i].sentence))
                taken.update(range(i, i + L))
                break


def _find_uncovered_complaints(prepared: PreparedMessage, covered, res: ExtractionResult) -> None:
    toks = prepared.tokens
    n = len(toks)
    bp_index = body_part_index()
    taken = [False] * n
    for u in res.unmatched:
        for k in range(u.first, u.last + 1):
            taken[k] = True
    for i, t in enumerate(toks):
        if t.kind != "word" or covered[i] or taken[i]:
            continue
        if not (t.norm in COMPLAINT_WORDS or t.lemma in _COMPLAINT_LEMMAS):
            continue
        weak = t.lemma in ("trouble", "difficulty", "problem")
        # the phrase: up to two content words before, up to one after, inside the sentence and not over a matched or taken token
        lo, hi = i, i
        if lo - 2 >= 0 and toks[lo - 1].norm in ("is", "are", "feels", "feel", "looks") and (bp_index.get(toks[lo - 2].lemma) or bp_index.get(toks[lo - 2].norm)) and not covered[lo - 2] and not taken[lo - 2]:
            lo -= 2                                                          # "chest is tight": keep the body part with the complaint
        for _ in range(2 if lo == i else 0):
            k = lo - 1
            if k >= 0 and toks[k].kind == "word" and toks[k].sentence == t.sentence and not covered[k] and not taken[k] and not is_droppable_stopword(toks[k].norm) and toks[k].norm not in {"have", "has", "had", "having", "got", "feel", "feeling", "am", "is", "are", "been", "with", "and", "but"}:
                lo = k
            else:
                break
        k = hi + 1
        if k < n and toks[k].kind == "word" and toks[k].sentence == t.sentence and not covered[k] and not taken[k] and not is_droppable_stopword(toks[k].norm) and toks[k].norm not in {"and", "but", "since", "for"}:
            hi = k
        if weak and hi == i and lo == i:
            continue
        for k in range(lo, hi + 1):
            taken[k] = True
        res.unmatched.append(UnmatchedPhrase(prepared.span_text(lo, hi), lo, hi, toks[lo].start, toks[hi].end, "complaint_not_in_vocabulary", t.norm, t.sentence))
