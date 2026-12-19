"""Negation detection for the Phase 5 NLP pipeline (educational prototype).

    detect_negation(prepared, spans)  ->  one NegationResult per span:
        {"symptom": "headache", "negated": true, "original_phrase": "do not have a headache", "status": "negated", "cue": "not", ...}

THIS MODULE DOES NOT DECIDE ANYTHING ABOUT EMERGENCIES. The independent Phase 3 emergency engine has its own negation and context handling, and that is the only one that counts for emergency
decisions. This detector only describes, for the structured NLP output, which extracted phrases the user said they do NOT have. A negation here never makes anything "safe".

HOW IT WORKS (rule-based, transparent; every decision carries its cue)
  1. CUES: no, not (also from don't, haven't ...), never, without, neither, nor, none, nothing, denies / denied, "free of", "absence of", "lack of", "ruled out". Not cues: "cannot" / "unable" (an
     inability, such as "cannot sleep", IS the symptom); "no" before a comma or the end of the sentence (an answer, "No, I have a headache"); "no one / no matter / no doubt / no idea / no way";
     "not sure / not certain / not only / not just"; "not" before know, understand, remember, think, care, mind, want ("I do not know why I have a headache" negates the knowing, not the headache).
  2. SCOPE: from the cue forward to the first terminator: sentence or clause punctuation (. ! ? ; :), a contrast word (but, however, although, though, yet, except, whereas), a new clause ("and I have",
     ", she has"), a new verb of having after "and" ("and have a cough"), or ten tokens, whichever comes first. So "I have fever but no cough" negates the cough only, and "no fever. I have a cough" negates nothing.
  3. LISTS: inside the scope, "or", "nor" and commas CARRY the negation ("no headache, fever or chills": all three negated). A bare "and" between two items ("no fever and cough") is AMBIGUOUS: it may or may not
     cover the second item. The second item is then reported status "ambiguous" with negated = false (the cautious reading: it is not treated as denied) and the message asks for clarification.
     "A, B and C" after a comma is a list and carries the negation.
  4. DOUBLE NEGATION ("not without fever") and a negation that cannot be tied to its phrase are reported ambiguous, never guessed.
  5. After-the-phrase denials are read only in a few forms: "<symptom> (is|was) absent / negative / ruled out / not present". "headache? no." and similar are NOT read (documented limit).
original_phrase is cut from the original message: from the auxiliary before "not" ("do not have a headache") or from the cue ("never experienced fever", "without chest pain") through the end of the phrase.

LIMITS: English only; no sarcasm, no negated questions ("don't you have a fever?"), no ellipsis ("my mother has no fever but I do"), no cue in other forms ("negative for", "nil"). Imports nothing from the emergency, ML, language-model, retrieval or hospital code.
"""
from __future__ import annotations

from dataclasses import dataclass

from .text_preprocessing import PreparedMessage

CUE_WORDS = frozenset({"no", "not", "never", "without", "neither", "nor", "none", "nothing", "denies", "denied", "deny", "denying"})
_CONTRAST = frozenset({"but", "however", "although", "though", "yet", "except", "whereas"})
_CLAUSE_PUNCT = frozenset({".", "!", "?", ";", ":"})
_SUBJECTS = frozenset({"i", "he", "she", "they", "we", "it", "there", "you", "my", "his", "her", "their", "our"})
_HAVE_VERBS = frozenset({"have", "has", "had", "having", "got", "get", "gets", "feel", "feels", "feeling", "felt", "experience", "experiences", "experiencing", "experienced", "suffer", "suffers",
                         "suffering", "suffered", "notice", "noticed", "noticing", "develop", "developed", "developing", "complain", "complains", "complaining", "report", "reports", "reported"})
_AUX = frozenset({"do", "does", "did", "is", "are", "was", "were", "have", "has", "had", "am", "will", "would", "should", "could", "can"})
_NOT_AFTER_NO = frozenset({"one", "matter", "doubt", "idea", "way", "wonder", "more", "problem", "worries"})
_NOT_AFTER_NOT = frozenset({"sure", "certain", "only", "just", "even", "necessarily", "quite", "very", "always", "yet", "know", "understand", "remember", "recall", "think", "care", "mind",
                            "want", "like", "need", "really", "exactly", "to", "bad", "severe", "serious", "good", "well", "great", "too", "so", "that", "as", "much", "many", "enough", "bothering"})
_POST_NEG_PHRASES = (("absent",), ("negative",), ("ruled", "out"), ("not", "present"), ("not", "there"), ("denied",))
_POST_COPULA = frozenset({"is", "was", "are", "were", "seems", "seemed", "came", "come", "has", "been", "be"})
SCOPE_MAX_TOKENS = 10
MULTIWORD_CUES = (("free", "of"), ("free", "from"), ("absence", "of"), ("lack", "of"), ("ruled", "out"))


@dataclass
class Cue:
    text: str
    first: int
    last: int
    start: int                     # character offsets of the cue WITH a preceding auxiliary ("do not")
    end: int
    scope_last: int                # last token the cue governs


@dataclass
class NegationResult:
    index: int                     # position of the span in the list that was passed in
    label: str
    status: str                    # "affirmed" | "negated" | "ambiguous"
    negated: bool                  # True only for status "negated"
    cue: str = ""
    original_phrase: str = ""      # cue through the phrase, as the user wrote it
    reason: str = ""
    cue_original: str = ""
    phrase_start: int = -1         # character range of original_phrase in the original message
    phrase_end: int = -1


def _is_cue_at(prepared: PreparedMessage, i: int) -> tuple[bool, int, str]:
    """(is a negation cue, last token index of the cue, cue text) at token i."""
    toks = prepared.tokens
    t = toks[i]
    if t.kind != "word":
        return False, i, ""
    for mc in MULTIWORD_CUES:
        if i + len(mc) <= len(toks) and tuple(x.norm for x in toks[i:i + len(mc)]) == mc:
            return True, i + len(mc) - 1, " ".join(mc)
    w = t.norm
    if w not in CUE_WORDS:
        return False, i, ""
    nxt = toks[i + 1] if i + 1 < len(toks) else None
    if w == "no":
        if nxt is None or nxt.kind == "punct" or nxt.norm in _NOT_AFTER_NO:
            return False, i, ""
        if nxt.norm == "longer":
            return True, i + 1, "no longer"
    if w == "not" and nxt is not None and nxt.kind == "word" and nxt.norm in _NOT_AFTER_NOT:
        return False, i, ""
    return True, i, w


def find_cues(prepared: PreparedMessage) -> list[Cue]:
    """Every negation cue in the message with the token where its scope ends."""
    out: list[Cue] = []
    toks = prepared.tokens
    i = 0
    while i < len(toks):
        ok, last, text = _is_cue_at(prepared, i)
        if not ok:
            i += 1
            continue
        first = i
        start_tok = first
        if text == "not" and first > 0 and toks[first - 1].kind == "word" and toks[first - 1].norm in _AUX and toks[first - 1].sentence == toks[first].sentence:
            start_tok = first - 1                                      # a preceding auxiliary belongs to the phrase: "do not have", "is not having"
        out.append(Cue(text=text, first=first, last=last, start=toks[start_tok].start, end=toks[last].end, scope_last=_scope_end(prepared, last)))
        i = last + 1
    return out


def _scope_end(prepared: PreparedMessage, cue_last: int) -> int:
    toks = prepared.tokens
    end = cue_last
    limit = min(len(toks) - 1, cue_last + SCOPE_MAX_TOKENS)
    k = cue_last + 1
    while k <= limit:
        t = toks[k]
        if t.kind == "punct":
            if t.norm in _CLAUSE_PUNCT:
                break
            nxt = toks[k + 1] if k + 1 < len(toks) else None           # a comma: the scope goes on for a list, but stops when a new clause starts
            if nxt is not None and nxt.kind == "word" and (nxt.norm in _SUBJECTS or nxt.norm in _CONTRAST or nxt.norm in CUE_WORDS):
                break
            end = k
            k += 1
            continue
        if t.norm in _CONTRAST:
            break
        if t.norm in CUE_WORDS and t.norm not in ("nor", "neither") and k > cue_last + 2:
            break                                                       # a second cue starts its own scope (right after the first it is a double negation: "not without fever")
        if t.norm in ("and", "or") and k + 1 < len(toks):
            nxt = toks[k + 1]
            if nxt.kind == "word" and (nxt.norm in _SUBJECTS or (t.norm == "and" and nxt.norm in _HAVE_VERBS)):
                break                                                   # "and I have ...", "and have a cough": a new clause or predicate
        end = k
        k += 1
    return end


def _connector_between(prepared: PreparedMessage, a: int, b: int) -> str:
    """How the tokens strictly between a and b join two items: "or" | "nor" | "comma" | "and" | "none" | "other"."""
    toks = prepared.tokens
    words = [t.norm for t in toks[a + 1:b] if t.kind == "word"]
    saw_comma = any(t.kind == "punct" and t.norm == "," for t in toks[a + 1:b])
    if "nor" in words:
        return "nor"
    if "or" in words:
        return "or"
    if "and" in words:
        return "and"
    if not words and saw_comma:
        return "comma"
    if not words:
        return "none"
    return "other"


def detect_negation(prepared: PreparedMessage, spans) -> list[NegationResult]:
    """One result per span. `spans` is a list of (first_token, last_token, label) tuples or objects with .first, .last and .name/.text. Never raises on a valid message."""
    norm_spans: list[tuple[int, int, str]] = []
    for s in spans:
        if isinstance(s, tuple):
            norm_spans.append((s[0], s[1], str(s[2])))
        else:
            norm_spans.append((s.first, s.last, getattr(s, "name", None) or getattr(s, "text", "")))
    results = [NegationResult(i, lab, "affirmed", False) for i, (_, _, lab) in enumerate(norm_spans)]
    if not prepared.valid or not prepared.tokens or not norm_spans:
        return results
    toks = prepared.tokens
    text = prepared.text
    cues = find_cues(prepared)
    order = sorted(range(len(norm_spans)), key=lambda i: norm_spans[i][0])
    for idx in order:
        first, last, _label = norm_spans[idx]
        res = results[idx]
        governing = [c for c in cues if c.last < first and first <= c.scope_last and toks[c.last].sentence == toks[first].sentence]
        if governing:
            cue = governing[-1]
            res.cue, res.cue_original = cue.text, text[cue.start:cue.end]
            res.original_phrase = text[cue.start:toks[last].end]
            res.phrase_start, res.phrase_end = cue.start, toks[last].end
            if len(governing) >= 2 and governing[-2].text not in ("neither",) and cue.text != "nor":
                res.status, res.negated, res.reason = "ambiguous", False, "two negation cues before this phrase (double negation)"
                continue
            between = [j for j in order if norm_spans[j][0] > cue.last and norm_spans[j][1] < first and norm_spans[j][0] <= cue.scope_last]
            status, reason = "negated", ""
            if between:
                conn = _connector_between(prepared, norm_spans[between[-1]][1], first)
                has_comma = any(t.kind == "punct" and t.norm == "," for t in toks[cue.last + 1:first])
                if conn == "and" and not has_comma:
                    status, reason = "ambiguous", "a bare 'and' joins this phrase to a negated one: the negation may or may not cover it"
                elif conn == "other":
                    status, reason = "ambiguous", "words between this phrase and the previous negated one make the negation's reach unclear"
            res.status, res.negated, res.reason = status, status == "negated", reason
            continue
        k = last + 1                                                       # a denial AFTER the phrase: "<symptom> is absent"
        if k < len(toks) and toks[k].kind == "word" and toks[k].norm in _POST_COPULA:
            k += 1
        for ph in _POST_NEG_PHRASES:
            n = len(ph)
            if k + n <= len(toks) and tuple(x.norm for x in toks[k:k + n]) == ph and all(toks[q].sentence == toks[first].sentence for q in range(k, k + n)):
                res.status, res.negated, res.cue, res.reason = "negated", True, " ".join(ph), "denied after the phrase"
                res.original_phrase = text[toks[first].start:toks[k + n - 1].end]
                res.phrase_start, res.phrase_end = toks[first].start, toks[k + n - 1].end
                res.cue_original = text[toks[k].start:toks[k + n - 1].end]
                break
    return results
