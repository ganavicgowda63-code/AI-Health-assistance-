"""Mechanical grounding checks for models that have no native citations (Phase 8, Ollama path).

A small local model can mis-cite or add facts. So every sentence it writes is checked against the passages before the
user sees it:

  - its content words (stemmed) must mostly appear in a passage (`SUPPORT_MIN`)
  - every number in it must appear in that passage (stops invented doses, ages, percentages)
  - if the model cited the wrong passage, the sentence is re-attributed to a passage that really supports it
    (`find_support`); if no passage supports it, it is dropped
  - generic safety advice ("talk to a doctor") is allowed without support, but only if it contains no other claim

The word-based screen below is the Phase 8 checker and is now the FALLBACK. When the meaning-based model is installed
(scripts/tools/fetch_nli_model.py, llm/nli.py) it decides "does the passage say this?" instead: the word screen let wrong sentences
through when they reused the passage's words, and threw right sentences away when they used other words (docs/archive/first_version/evaluation.md).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .text import stem as _stem_cached, tokenize

SUPPORT_MIN = 0.6     # share of a sentence's content words that must occur in the supporting passage
_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_WORD = re.compile(r"[a-z]+")
# words that raise the strength of a claim: a small model likes to add them ("seek URGENT care", "this CURES"), so the
# source must contain them too
_STRONG = {"urgent", "urgently", "emergency", "immediately", "immediate", "fatal", "deadly", "cure", "cured", "cures",
           "guaranteed", "always", "never", "completely", "definitely", "must"}
_NEGATION = re.compile(r"\b(?:no|not|never|cannot|neither|nor|none)\b|n't\b", re.I)
_SUBORDINATE = re.compile(r"\b(?:if|unless|until|when|whether|although|though)\b[^,.;]*", re.I)
_SAFETY = re.compile(
    r"\b(?:see|talk to|speak (?:to|with)|consult|ask|contact|visit)\b.{0,40}\b(?:doctor|physician|nurse|pharmacist|health ?care (?:provider|professional)|clinic)\b"
    r"|\bcall (?:your )?(?:local )?emergency\b|\bseek (?:urgent |immediate |emergency )?medical (?:care|help|attention)\b"
    r"|\bgo to (?:the )?(?:nearest )?(?:hospital|emergency)\b", re.I)
_SENT = re.compile(r"(?<=[.!?])\s+|\n+")


def stems(text: str) -> set[str]:
    return {t for t in tokenize(text) if not t.isdigit() and len(t) >= 3}


# words that carry no claim of their own inside a safety sentence
_SAFETY_STEMS = stems("doctor physician nurse pharmacist talk speak consult ask contact visit health care provider professional "
                      "medical urgent immediate emergency call local seek attention help hospital nearest clinic important "
                      "recommended advised worse persist continue symptom condition problem please also should recommend")


def numbers(text: str) -> set[str]:
    return set(_NUMBER.findall(text))


_MED_WORDS = (r"(?:medicines?|medications?|drugs?|pills?|tablets?|capsules?|syrups?|aspirin|ibuprofen|paracetamol|acetaminophen|"
              r"antibiotics?|painkillers?|pain relievers?|decongestants?|antihistamines?|steroids?|cough drops|sprays?|over-the-counter)")
# base-form verbs only: "use OTC medicines", "do not give aspirin" are orders; "may be prescribed" or "using eye drops" are not
_MED_DIRECTIVE = re.compile(rf"\b(?:take|use|give|buy|apply|try|start|stop|avoid)\b[^.;]{{0,60}}?\b{_MED_WORDS}\b", re.I)


# wording that describes who is affected, not what to do: "people who take certain medicines", "take medicines that make you pee more" (a cause of dehydration)
_MED_DESCRIPTION = re.compile(r"\bwho\s+(?:take|takes|use|uses|are taking|are using)\b[^,.;]*?(?=\b(?:should|must|need|needs|ought)\b|[,.;]|$)|"
                              r"\b(?:take|taking)\s+(?:certain\s+|some\s+)?(?:medicines?|medications?|drugs?)\s+that\s+(?:make you (?:pee|urinate|sweat)|weaken)\b[^,.;]*", re.I)


def directs_medication(sentence: str) -> bool:
    """True if the sentence tells the reader to take, give, start or stop a medicine. The assistant never does that: whether a
    medicine is right depends on age, other illnesses and other medicines, which only a doctor or pharmacist can judge.
    Advice to ask a doctor or pharmacist is fine, and so are descriptions ("anti-inflammatory drugs may be prescribed")."""
    return bool(_MED_DIRECTIVE.search(_MED_DESCRIPTION.sub(" ", sentence))) and not _SAFETY.search(sentence)


@dataclass
class Verdict:
    ok: bool
    score: float
    reason: str = ""


def is_generic_safety(sentence: str) -> bool:
    """'Talk to your doctor if it gets worse.' yes; 'Seek medical care if you have severe headaches or blurred vision.' no
    (that one makes its own claim about warning signs, so it must be supported by the sources)."""
    return bool(_SAFETY.search(sentence)) and len(stems(sentence) - _SAFETY_STEMS) <= 1


def check_sentence(sentence: str, cited_texts: list[str], nli=None, entail_min: float = 0.8) -> Verdict:
    """cited_texts: full text of the passages to check against (empty list = no valid citation).

    Always enforced, because they are cheap and exact: every number in the sentence must be in the passages, and wording that is
    stronger than the sources ("cures", "always", "urgent") must be in them too.
    The question "does the passage actually say this?" is answered by `nli` (the meaning-based checker, Phase 12) when one is given,
    otherwise by counting shared words, negation words and cause words (the Phase 8 checker, kept as the fallback)."""
    if is_generic_safety(sentence):
        return Verdict(True, 1.0, "generic safety advice")
    if not cited_texts:
        return Verdict(False, 0.0, "no valid citation")
    pool_stems, pool_nums = set(), set()
    for t in cited_texts:
        pool_stems |= stems(t)
        pool_nums |= numbers(t)
    s = stems(sentence)
    score = len(s & pool_stems) / len(s) if s else 1.0
    bad_nums = numbers(sentence) - pool_nums
    if bad_nums:
        return Verdict(False, score, f"number(s) not in the sources: {sorted(bad_nums)}")
    if nli is None and score < SUPPORT_MIN:
        return Verdict(False, score, f"only {score:.0%} of its words appear in the cited passage(s)")
    pool_words = {_stem_cached(w) for t in cited_texts for w in _WORD.findall(t.lower())}
    unsourced = sorted(w for w in _WORD.findall(sentence.lower()) if w in _STRONG and _stem_cached(w) not in pool_words)
    if unsourced:
        return Verdict(False, score, f"stronger wording than the sources: {unsourced}")
    if nli is not None:
        support = nli.best_support(sentence, cited_texts)
        if support.entail >= entail_min:
            return Verdict(True, support.entail)
        return Verdict(False, support.entail, f"the cited passage(s) do not support it ({support.entail:.0%} supported, {support.contradict:.0%} contradicted)")
    closest = _closest_sentences(sentence, cited_texts)
    conflict = _negation_conflict(sentence, closest) or _relation_conflict(sentence, closest)
    if conflict:
        return Verdict(False, score, conflict)
    return Verdict(True, score)


def _negated(text: str) -> bool:
    """Negation in the main clause. 'blindness if it is not treated' does not negate the claim, so conditional clauses are ignored."""
    return bool(_NEGATION.search(_SUBORDINATE.sub(" ", text)))


def _closest_sentences(sentence: str, texts: list[str]) -> list[str]:
    """The source sentences that are about as relevant to `sentence` as the best-matching one (at most three)."""
    target = stems(sentence)
    scored = [(len(target & stems(c)), c) for t in texts for c in _SENT.split(t.strip()) if c.strip()]
    best = max((n for n, _ in scored), default=0)
    if best == 0:
        return []
    return [c for n, c in sorted(scored, key=lambda x: -x[0]) if n >= max(1.0, 0.7 * best)][:3]


def _negation_conflict(sentence: str, closest: list[str]) -> str:
    """A bag-of-words check cannot see 'does not cause' turning into 'causes'. The sentence's negation must agree with the
    closest source sentences: it must not add a 'not' they all lack, nor drop one they all carry."""
    if not closest:
        return ""
    flags = [_negated(c) for c in closest]
    has_neg = _negated(sentence)
    if has_neg and not any(flags):
        return "adds a negation that the sources do not contain"
    if not has_neg and all(flags):
        return "drops a negation that the sources contain"
    return ""


# claims about how things relate; a paraphrase within a group ("raises" / "increases") is fine, a different relation is not
_RELATIONS = {name: {_stem_cached(w) for w in words.split()} for name, words in {
    "CAUSE": "cause causes caused causing lead leads led leading result results resulting trigger triggers triggered produce produces",
    "INCREASE": "increase increases increased raise raises raised worsen worsens worse higher",
    "REDUCE": "reduce reduces reduced lower lowers lowered decrease decreases decreased",
    "PREVENT": "prevent prevents prevented protect protects protected",
    "CURE": "cure cures cured",
    "TREAT": "treat treats treated",
}.items()}


def _relations(text: str) -> set[str]:
    words = {_stem_cached(w) for w in _WORD.findall(text.lower())}
    return {name for name, group in _RELATIONS.items() if words & group}


def _relation_conflict(sentence: str, closest: list[str]) -> str:
    """'Stress can cause a burning stomach pain, which is the most common symptom of an ulcer' was stitched together from
    different source sentences: every word was in the passage, but nothing there says stress causes anything. A causal or
    effect word in the sentence must be stated by the closest source sentences."""
    need = _relations(sentence)
    if not need or not closest:
        return ""
    missing = need - set().union(*(_relations(c) for c in closest))
    return f"relation not stated in the closest source sentence: {sorted(missing)}" if missing else ""


def near_duplicate(new_stems: set[str], previous: list[set[str]], threshold: float = 0.75) -> bool:
    """True if a sentence says (almost) the same as one already kept: small models repeat themselves with new wording."""
    return any(len(new_stems & p) / max(len(new_stems | p), 1) >= threshold for p in previous)


def find_support(sentence: str, passage_texts: list[str], top: int = 2, nli=None, entail_min: float = 0.8) -> list[int]:
    """1-based numbers of the passages that, each on its own, support the sentence (best first).
    Used to repair a wrong citation: the facts are in the sources, the model just pointed at the wrong passage."""
    if nli is not None:
        best = nli.best_support(sentence, passage_texts)             # the evidence that says it best, from any of the passages
        if not best.passages:
            return []
        v = check_sentence(sentence, [passage_texts[i] for i in best.passages], nli, entail_min)
        return [i + 1 for i in best.passages][:3] if v.ok and v.reason != "generic safety advice" else []
    scored = []
    for i, text in enumerate(passage_texts, 1):
        v = check_sentence(sentence, [text])
        if v.ok and v.reason != "generic safety advice":
            scored.append((v.score, -i, i))
    return [i for _, _, i in sorted(scored, reverse=True)[:top]]


def best_quote(sentence: str, passage_text: str, max_words: int = 60) -> str:
    """The sentence of the passage that shares the most words with `sentence` (shown to the user as the evidence)."""
    target = stems(sentence)
    best, best_n = passage_text, -1
    for cand in _SENT.split(passage_text.strip()):
        n = len(target & stems(cand))
        if n > best_n:
            best, best_n = cand, n
    words = best.split()
    return " ".join(words[:max_words]) + ("..." if len(words) > max_words else "")
