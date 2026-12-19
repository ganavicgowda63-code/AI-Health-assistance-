"""Context and negation handling for the emergency rule engine (Phase 3).

For every phrase an emergency rule recognised, this module answers six questions about the CLAUSE it was found in. It is deliberately simple, transparent and conservative:
every answer comes from a short list of word patterns written below, and an unclear case is never turned into "safe".

  negated        "I do not have chest pain", "no signs of stroke", "denies difficulty breathing"
                 A negation cue counts only if it is within 5 words BEFORE the phrase, in the same clause, with no "but / however / and I have" in between.
  experiencer    self / other / unspecified: "My father is having chest pain" -> other. The nearest subject word before the phrase decides.
  temporality    current | recent_past | remote_past | unspecified_past | resolved. "yesterday", "last week", "had ..." are not treated as proof of safety:
                 only remote history ("5 years ago", "history of") is set aside. "an hour ago", "still", "now" make a past-sounding sentence current.
  hypothetical   "worried about developing ...", "what if I get ...", "risk of ...": talk about the future, not a symptom now.
  informational  "What is chest pain?", "Explain the symptoms of a stroke": a question about the topic, with nothing personal between the question word and the phrase.
  how_to_help    "What should I do if someone is unconscious?": may be live, may be learning; the engine asks and gives the safety line.
  uncertain / mild   noted. Uncertain wording ("I think I am having a stroke") does NOT lower the response: the sources say to call even if unsure.
                 "slight / mild" lowers an emergency phrase to a clarification question.

LIMITS (also in docs/emergency/phase3_emergency_detection.md): this is pattern matching on English text. It does not understand grammar. Examples it can get wrong: "I can't say I don't
have chest pain", negation AFTER the phrase ("chest pain? no."), sarcasm, mixed languages, a negation more than 5 words away, a negation of one list item that should not cover another.
A negation never proves the person is safe: the engine only stops treating that phrase as a warning sign, and the response still carries the safety line.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

NEG_WINDOW = 5          # words between a negation cue and the phrase

_OTHER_WORDS = ("father|dad|daddy|mother|mom|mum|mummy|parent|parents|husband|wife|spouse|partner|son|daughter|child|children|kid|kids|baby|infant|toddler|brother|sister|grandfather|"
                "grandmother|grandpa|grandma|grandparent|uncle|aunt|cousin|friend|neighbour|neighbor|colleague|coworker|classmate|patient|boss|teacher|man|woman|boy|girl|someone|"
                "somebody|person|people|stranger|guy|lady|driver|passenger|victim|he|she|they|him|them")
_OTHER = re.compile(rf"\b(?:{_OTHER_WORDS})\b|\b(?:his|hers?|their|theirs)\b")
_SELF_I = re.compile(r"\b(?:i|me|myself)\b")
_MY = re.compile(rf"\bmy\b(?!\s+(?:{_OTHER_WORDS})\b)")            # "my chest" is self; "my father" is not

_NEG_CUE = re.compile(r"\b(?:no|not|never|without|denies|denied|deny|nor|neither|negative for|free of|free from|absence of|lack of)\b")
_NEG_NOT_A_NEGATION = re.compile(r"^\s*(?:sure|certain|only|just|longer|idea|even|necessarily|yet|always|a problem)\b")     # "not sure" is uncertainty, "no longer" is resolved
_NEG_RESET = re.compile(r"\b(?:but|however|although|though|yet|except|whereas|now|then)\b|\band\s+(?:i|he|she|they|we|there|it|my|his|her|their)\b|[:;]")

_CURRENT = re.compile(r"\b(?:right now|just now|now|currently|at the moment|still|ongoing|keeps? (?:getting|happening|coming)|continues?|continuing|(?:an|one|two|three|few|\d+) (?:hours?|minutes?|mins?) ago|"
                      r"minutes? ago|just (?:started|began|happened)|started (?:suddenly|just|an? hour)|for the (?:last|past) (?:hour|few hours|\d+ (?:hours|minutes))|since (?:this morning|an hour)|"
                      r"this moment|is happening|as we speak|tonight|today)\b")
_REMOTE = re.compile(r"\b(?:years? ago|months? ago|(?:last|previous) year|history of|used to|in the past|as a (?:child|kid)|when i was (?:a )?(?:child|kid|young|little)|long (?:time )?ago|"
                     r"decades? ago|family history)\b")
_RECENT_PAST = re.compile(r"\b(?:yesterday|last night|last week|last month|(?:a |one |two |three |four |five |six |seven |few |couple of |several |\d+ )?(?:days?|weeks?) ago|earlier today|"
                          r"this morning|earlier|previously|before|the other day|recently)\b")
_RESOLVED = re.compile(r"\b(?:went away|has gone|have gone|is gone|are gone|gone away|has stopped|have stopped|stopped|resolved|is better|has passed|no longer|settled|subsided|eased|"
                       r"disappeared|got better|goes away)\b")
_PAST_VERB = re.compile(r"(?<!have )(?<!has )(?<!'ve )\b(?:had|was having|were having|was|were|experienced|felt|noticed|suffered|got)\b")
_PRESENT_PERFECT = re.compile(r"\b(?:have|has|'ve)\s+(?:had|been)\b")

_HYPOTHETICAL = re.compile(r"\b(?:worried about (?:developing|getting|having|catching|my risk of)|worry about (?:developing|getting|having)|afraid (?:of|that)(?: i| he| she)? (?:might|may|could|will|get|developing|getting)|"
                           r"scared of (?:getting|developing|having)|fear of (?:getting|developing|having)|risk of|prevent(?:ing)?|avoid(?:ing)?|might (?:develop|get)|may (?:develop|get)|could (?:develop|get)|"
                           r"if i (?:get|develop|ever|had)|what if|in case|in the future|later in life|developing|how (?:can|do|to) i (?:prevent|avoid|reduce)|chances? of|likely to (?:get|develop))\b")
_HOW_TO_HELP = re.compile(r"\b(?:what (?:should|do|can|to)(?: i| we| you)? do|what to do|how (?:do|can|should|to)(?: i| we| you)? (?:help|treat|handle|deal with|stop|manage|respond|react|give first aid))"
                          r" (?:if|when|in case|for|about|with|someone|a person)\b")
_INFO_START = re.compile(r"^(?:(?:please|pls|hi|hello|hey|ok|so|and|also|um|well)[ ,]+)*(?:what|why|how|when|which|who|where|explain|define|describe|tell me|can you (?:explain|tell|describe)|"
                         r"give me (?:information|an overview)|do you have (?:any )?(?:information|info)|difference between|is it true|are there|do you know|meaning of|definition of)\b")
_IMPERSONAL_I = re.compile(r"\b(?:do|can|could|should|would|will|to|may|might)\s+(?:i|we|you)\b")
_PERSONAL = re.compile(r"\b(?:i|me|my|myself|mine|his|her|hers|their|our|we|us|he|she|they)\b")
_UNCERTAIN = re.compile(r"\b(?:i think|i believe|i guess|maybe|perhaps|possibly|might be|could be|may be|not sure|unsure|not certain|seems like|i suspect|could this be|might this be|probably)\b")
# Only a qualifier that sits right before the phrase (at most one word between): "a little chest pain" is mild, "my little son has chest pain" is not.
_MILD = re.compile(r"\b(?:slight|slightly|mild|mildly|minor|tiny|dull|occasional|a little|a bit of|a small|a light)(?:\s+\w+)?\s*$")
_AND_BETWEEN = re.compile(r"\band\b")


@dataclass(frozen=True)
class MatchContext:
    negated: bool = False
    experiencer: str = "unspecified"           # self | other | unspecified
    temporality: str = "current"               # current | recent_past | remote_past | unspecified_past | resolved
    hypothetical: bool = False
    informational: bool = False
    how_to_help: bool = False
    uncertain: bool = False
    mild: bool = False
    negation_scope_unclear: bool = False       # "no fever and chest pain": does the "no" reach the second item? Unknown, so the engine asks instead of dismissing it
    notes: tuple[str, ...] = ()


def _tokens_between(text: str) -> int:
    return len(text.split())


def find_negation(prefix: str) -> str | None:
    """The negation cue that applies to a phrase starting right after `prefix`, or None. Judges only the clause text given (clauses are split at 'but', 'however' ...)."""
    best = None
    for m in _NEG_CUE.finditer(prefix):
        if _NEG_NOT_A_NEGATION.match(prefix[m.end():]):
            continue
        best = m                                                     # keep the LAST usable cue: the closest one to the phrase
    if best is None:
        return None
    between = prefix[best.end():]
    if _tokens_between(between) > NEG_WINDOW or _NEG_RESET.search(between):
        return None
    return best.group(0)


def experiencer_of(prefix: str) -> str:
    """Who has the symptom: the nearest subject word before the phrase. 'other' for a named person or pronoun, 'self' for I/me/my (own body)."""
    last_end, who = -1, "unspecified"
    for rx, label in ((_OTHER, "other"), (_SELF_I, "self"), (_MY, "self")):
        for m in rx.finditer(prefix):
            if m.end() > last_end:
                last_end, who = m.end(), label
    return who


def temporality_of(prefix: str, suffix: str) -> str:
    near_after = " ".join(suffix.split()[:8])
    if _RESOLVED.search(near_after):
        return "resolved"
    whole = prefix + " " + suffix
    if _CURRENT.search(whole):                       # a "now / still / an hour ago" anywhere in the clause makes it current (over-triage on purpose)
        return "current"
    near = " ".join(prefix.split()[-7:]) + " " + " ".join(suffix.split()[:7])      # a PAST cue must sit close to the phrase to count
    if _REMOTE.search(near):
        return "remote_past"
    if _RECENT_PAST.search(near):
        return "recent_past"
    near_before = " ".join(prefix.split()[-4:])
    if _PAST_VERB.search(near_before) and not _PRESENT_PERFECT.search(near_before):
        return "unspecified_past"
    return "current"


def analyse_match(clause: str, start: int, end: int) -> MatchContext:
    """Context of the phrase clause[start:end]. All judgements use ONLY this clause."""
    prefix, suffix = clause[:start], clause[end:]
    notes: list[str] = []

    cue = find_negation(prefix)
    negated = cue is not None
    unclear = False
    if negated:
        notes.append(f"negation cue '{cue}' before '{clause[start:end]}' (a negation does not prove the person is safe)")
        last = None
        for m in re.finditer(rf"\b{re.escape(cue)}\b", prefix):
            last = m
        unclear = bool(last and _AND_BETWEEN.search(prefix[last.end():]))
        if unclear:
            notes.append("the negation is separated from the phrase by 'and': it may not cover this phrase, so it is not treated as a denial")

    who = experiencer_of(prefix)
    if who == "other":
        notes.append("reported about another person")

    temporality = temporality_of(prefix, suffix)
    if temporality != "current":
        notes.append(f"time cue: {temporality.replace('_', ' ')}")

    near_prefix = " ".join(prefix.split()[-8:])
    hypothetical = bool(_HYPOTHETICAL.search(near_prefix))
    if hypothetical:
        notes.append("future / hypothetical wording")

    how = bool(_HOW_TO_HELP.search(near_prefix))
    informational = False
    stripped = prefix.strip()
    m = _INFO_START.match(stripped) if stripped else None
    if m is not None and not how:
        rest = _IMPERSONAL_I.sub(" ", stripped[m.end():])           # "how do I recognise a stroke" is a general question; "how do I know if I have a stroke" is not
        if _PERSONAL.search(rest):
            pass                                                    # the question is about the speaker or a named person: treat as a real report
        elif _OTHER.search(rest):
            how = True                                              # "what happens when someone has a stroke" / "what is happening, a man collapsed": may be live, so ask
        else:
            informational = True
            notes.append("general information question")
    if how:
        notes.append("asks what to do (may be a live situation)")

    uncertain = bool(_UNCERTAIN.search(" ".join(prefix.split()[-6:])))
    if uncertain:
        notes.append("uncertain wording (does not lower the response)")
    mild = bool(_MILD.search(prefix.strip()))
    if mild:
        notes.append("mild qualifier")
    return MatchContext(negated, who, temporality, hypothetical, informational, how, uncertain, mild, unclear, tuple(notes))
