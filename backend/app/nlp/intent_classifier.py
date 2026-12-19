"""Intent classification for the Phase 5 NLP pipeline (educational prototype): rule-based, explainable, no training data.

Intents:  symptom_report | medical_question | hospital_search | emergency_help | appointment_request | general_conversation | unknown

NO MODEL, NO INVENTED CONFIDENCE. There is no labelled intent dataset in this project, so none is invented and nothing is trained. Every decision is a readable rule, and every result lists the cues that
fired (`evidence`). `confidence` is always None.

HOW A MESSAGE BECOMES AN INTENT
  1. The message is split into sentences. For each sentence the rules below look for cues in the normalised words (contractions expanded) and use what the symptom extractor found.
  2. Cues found anywhere in the message nominate intents. One intent is chosen by a fixed precedence (an explicit request outranks a description, a description outranks a question, a question
     outranks small talk):
         emergency_help > appointment_request > hospital_search > symptom_report > medical_question > general_conversation
     The other nominated intents are listed as `secondary_intents` ("I have a headache, find a hospital near me" -> hospital_search, secondary symptom_report).
  3. If nothing fires, or only a WEAK cue fires (the bare words "doctor", "help", "specialist"), the intent is `unknown` and `requires_clarification` is true. `ambiguous` is true when a weak cue
     nominated something: the candidates are listed, none is forced.

THE RULES
  emergency_help       an explicit request for emergency help: "call an ambulance", "I need emergency help", "this is an emergency", "send help now". A question ABOUT emergencies or ambulances
                       ("what is an emergency?", "how do ambulances work?") is not a request.
  appointment_request  book / schedule / arrange / need / want + appointment | consultation | checkup | slot; "I want to see a doctor".
  hospital_search      a facility word (hospital, clinic, pharmacy, ...) with a search cue (find, nearest, where, near me, a place name).
  symptom_report       a statement (not a question) with a symptom the extractor found, or a complaint it could not match ("my toe hurts"), or a vague complaint ("I feel unwell"). A negated symptom
                       ("I do not have a headache") still makes it a symptom report (the user is describing symptoms); the pipeline's `symptom_status` says when nothing is affirmed.
  medical_question     a question or information request ("what is ...", "tell me about ...", "how is ... treated") about a health topic: a symptom, a condition, a general health word, or a health
                       question frame ("symptoms of", "treatment for", "side effects of").
  general_conversation greetings, thanks, goodbyes, "how are you", "who are you", "what can you do".

THE EMERGENCY ENGINE STAYS IN CHARGE. This classifier never decides whether a message is an emergency: `emergency_help` only records that the USER ASKED for help. The Phase 3 rule engine reads the original
message independently, first, and its answer can never be changed by anything here. Imports nothing from the emergency, ML, language-model, retrieval or hospital code.

LIMITS: English; keyword and phrase rules miss unusual wording, sarcasm, and mixed requests in one long sentence; a statement with a health word but no symptom ("my blood pressure is high") may come out `unknown`.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .text_preprocessing import PreparedMessage
from .vocabulary import get_vocabulary

INTENTS = ("symptom_report", "medical_question", "hospital_search", "emergency_help", "appointment_request", "general_conversation", "unknown")
PRECEDENCE = ("emergency_help", "appointment_request", "hospital_search", "symptom_report", "medical_question", "general_conversation")

_QUESTION_WORDS = frozenset({"what", "whats", "why", "how", "when", "where", "which", "who", "whom", "whose", "can", "could", "does", "do", "did", "is", "are", "will", "would", "should", "shall",
                             "may", "might", "tell", "explain", "define", "describe", "list", "give"})
_INFO_REQUEST = re.compile(r"^(?:please )?(?:tell me|explain|define|describe|give me|i want to know|i would like to know|i need to know|i want to learn|i would like to learn|teach me|information (?:about|on)|info (?:about|on)|"
                           r"learn about|what do you know about|can you explain|could you explain|can you tell me)\b|\b(?:tell me about|information (?:about|on)|difference between|meaning of|what does .{1,30} mean)\b")
_HEALTH_FRAMES = re.compile(r"\b(?:symptoms? of|signs? of|causes? of|what causes|treatments? (?:for|of)|how (?:to )?(?:treat|prevent|cure|manage|diagnose)|how is .{1,40} (?:treated|diagnosed|caused|spread)|"
                            r"risk factors?|side effects?|is it (?:safe|contagious|normal|serious|dangerous|curable)|how long does .{1,30} (?:last|take)|can .{1,30} be (?:cured|prevented|treated)|"
                            r"normal range|home remedies|first aid|how common|life expectancy|outlook for|prognosis|stages? of|(?:at risk|risk) (?:for|of)|survival rates?|clinical trials?|"
                            r"how many people (?:are )?(?:affected|diagnosed)|support groups? for|complications? of|is being done for|is .{1,40} (?:contagious|hereditary|inherited|curable|serious|dangerous)|genetic changes|inherited)\b")
_EMERGENCY_REQUEST = (
    re.compile(r"\b(?:call|get|send|need|want|require|arrange|bring|request|dial|phone|ring|summon)\b(?: \w+){0,4} (?:an? )?(?:ambulances?|paramedics?|emergency (?:services?|help|care|assistance|number|response|team)|112|108|911|999|102)\b"),
    re.compile(r"\b(?:this is|it is|its|there is|there was) an? emergency\b"),
    re.compile(r"\b(?:i need|we need|i want|we want|please send|send|get me|i require)\b(?: \w+){0,2} (?:emergency|urgent|immediate) (?:help|assistance|care|medical help|attention)\b"),
    re.compile(r"\b(?:i need|we need|please give me|send)\b(?: \w+){0,2} help (?:now|immediately|urgently|right away|asap)\b"),
    re.compile(r"\b(?:help me|please help)\b(?: \w+){0,3} (?:now|urgent|urgently|immediately|asap|quickly|fast)\b"),
    re.compile(r"\b(?:urgent|emergency) help\b"),
)
_EMERGENCY_TOPIC_ONLY = re.compile(r"^(?:what|why|how|when|where|which|who)\b")
_REQUEST_FRAME = re.compile(r"\b(?:i|we|please|can you|could you|will you|would you|someone|anyone)\b")
_APPOINTMENT = (
    re.compile(r"\b(?:book|booking|schedule|scheduling|reserve|arrange|fix|make|set up|get|need|want|request|would like|like to have)\b(?: \w+){0,4} (?:an? |the |my )?(?:appointments?|consultations?|check ?ups?|check up|slot|booking)\b"),
    re.compile(r"\b(?:i|we) (?:need|want|would like|wish) (?:to )?(?:see|meet|consult|visit|talk to|speak to|speak with)\b(?: \w+){0,2} (?:doctor|physician|gp|specialist|dentist|cardiologist|dermatologist|neurologist|paediatrician|pediatrician|gynaecologist|gynecologist|therapist|psychiatrist)\b"),
    re.compile(r"\bappointments?\b(?: \w+){0,4} (?:with|for|at|tomorrow|today|next|on)\b"),
)
_FACILITY = re.compile(r"\b(?:hospitals?|clinics?|pharmac(?:y|ies)|chemists?|medical stores?|dispensar(?:y|ies)|health ?care (?:centers?|centres?)|health (?:centers?|centres?)|nursing homes?|emergency rooms?|trauma (?:centers?|centres?)|"
                       r"urgent care|diagnostic (?:centers?|centres?)|labs?|blood banks?|ambulance services?|dentists?|doctors?|specialists?|cardiologists?|dermatologists?|neurologists?|gynaecologists?|gynecologists?|paediatricians?|pediatricians?)\b")
_FACILITY_STRONG = re.compile(r"\b(?:hospitals?|clinics?|pharmac(?:y|ies)|chemists?|medical stores?|dispensar(?:y|ies)|health ?care (?:centers?|centres?)|health (?:centers?|centres?)|nursing homes?|emergency rooms?|trauma (?:centers?|centres?)|"
                              r"urgent care|diagnostic (?:centers?|centres?)|blood banks?)\b")
_SEARCH_CUE = re.compile(r"\b(?:find|finding|locate|search(?:ing)? for|looking for|look for|show me|show|where(?: is| are| can| do| to)?|nearest|nearby|near me|closest|close to|directions? to|address of|which|any|recommend|suggest|list of|is there|are there)\b")
_GREETING = re.compile(r"^(?:hi+|hello+|hey+|hii+|hola|namaste|greetings|howdy|yo|good (?:morning|afternoon|evening|day|night))\b")
_SMALLTALK = re.compile(r"\b(?:thanks?|thank you|thx|appreciate it|cheers|bye+|goodbye|see you|take care|how are you|how do you do|how is it going|how's it going|what's up|whats up|who are you|"
                        r"what can you do|what are you|your name|nice to meet you|are you (?:a )?(?:bot|robot|human|ai)|good night)\b|^(?:ok|okay|yes|yeah|no|nope|sure|alright|fine|great|cool)$")
_WEAK = (
    (re.compile(r"^(?:please )?(?:help|help me|i need help|need help|please help)$"), ("emergency_help",)),
    (re.compile(r"^(?:i need |i want |need |want )?(?:a |an |the )?(?:doctor|physician|specialist|gp|dentist)$"), ("appointment_request", "hospital_search")),
    (re.compile(r"^(?:a |the )?(?:hospital|clinic|pharmacy)$"), ("hospital_search",)),
)
_ADVICE_FRAME = re.compile(r"\b(?:what should i do|what can i do|what do i do|should i (?:worry|see|be worried)|is (?:it|this|that) (?:serious|normal|dangerous)|what could (?:it|this|that) be|what does (?:it|this|that) mean)\b")
_FIRST_PERSON = frozenset({"i", "me", "my", "myself", "we", "our", "mine"})


@dataclass
class IntentResult:
    intent: str
    secondary_intents: list[str] = field(default_factory=list)
    evidence: list[dict] = field(default_factory=list)          # {"intent", "cue", "sentence"}
    ambiguous: bool = False
    candidates: list[str] = field(default_factory=list)         # for ambiguous / unknown results: what the weak cues pointed at
    requires_clarification: bool = False
    reason: str = ""
    method: str = "rule_based"
    confidence: None = None                                      # never invented


def _is_question(words: list[str], last_token_norm: str, flat: str) -> bool:
    """A sentence is a question when it ends with '?', or starts with a question word or an information-request frame. "do not ..." and "can not ..." are statements."""
    if last_token_norm == "?":
        return True
    if not words:
        return False
    if words[0] in ("do", "does", "did", "can", "could", "will", "would", "should", "is", "are", "may", "might") and len(words) > 1 and words[1] == "not":
        return False
    if words[0] in _QUESTION_WORDS and words[0] != "give":
        return True
    return bool(_INFO_REQUEST.search(flat))


def clause_bounds(prepared: PreparedMessage) -> list[tuple[int, int]]:
    """(first, last) token ranges of the sentences, with a sentence split at a comma that is followed by a question word or "please" ("I have a cough, can you find a hospital?" -> two clauses)."""
    toks = prepared.tokens
    out: list[tuple[int, int]] = []
    for first, last in prepared.sentence_bounds():
        start = first
        for k in range(first, last):
            if toks[k].kind == "punct" and toks[k].norm == "," and k + 1 <= last and toks[k + 1].kind == "word" and (toks[k + 1].norm in _QUESTION_WORDS or toks[k + 1].norm == "please"):
                if sum(1 for t in toks[start:k] if t.kind == "word") >= 2:
                    out.append((start, k - 1))
                    start = k + 1
        out.append((start, last))
    return out


def question_spans(prepared: PreparedMessage) -> list[tuple[int, int]]:
    """Token ranges of the clauses that are questions or information requests (used to flag a symptom or a severity word that was only ASKED ABOUT)."""
    out: list[tuple[int, int]] = []
    toks = prepared.tokens
    for first, last in clause_bounds(prepared):
        words = [t.norm for t in toks[first:last + 1] if t.kind == "word"]
        if words and _is_question(words, toks[last].norm, " ".join(words)):
            out.append((first, last))
    return out


def _health_topic(prepared: PreparedMessage, first: int, last: int) -> bool:
    terms = get_vocabulary().health_terms
    lem = [t.lemma for t in prepared.tokens[first:last + 1] if t.kind == "word"]
    for i in range(len(lem)):
        for L in range(min(4, len(lem) - i), 0, -1):
            if tuple(lem[i:i + L]) in terms:
                return True
    return False


def classify_intent(prepared: PreparedMessage, extraction=None, negations=None) -> IntentResult:
    """Classify a prepared message. `extraction` is the symptom extractor's result and `negations` the negation results (indexes: matches first, then unmatched), both optional."""
    if not prepared.valid:
        return IntentResult("unknown", requires_clarification=True, reason=f"the message cannot be processed ({prepared.problem})")
    matches = list(getattr(extraction, "matches", []) or [])
    unmatched = list(getattr(extraction, "unmatched", []) or [])
    nres = list(negations or [])
    toks = prepared.tokens
    evidence: list[dict] = []
    nominated: dict[str, int] = {}
    weak: list[str] = []

    def hit(intent: str, cue: str, sent: int) -> None:
        nominated[intent] = nominated.get(intent, 0) + 1
        evidence.append({"intent": intent, "cue": cue, "sentence": sent})

    bounds = clause_bounds(prepared)
    rel_location = any(t.kind == "word" and t.norm in ("nearby",) for t in toks) or " ".join(t.norm for t in toks if t.kind == "word").find("near me") >= 0
    for sent_no, (first, last) in enumerate(bounds):
        stoks = [t for t in toks[first:last + 1] if t.kind == "word"]
        if not stoks:
            continue
        words = [t.norm for t in stoks]
        flat = " ".join(words)
        is_q = _is_question(words, toks[last].norm, flat)
        starts_wh = bool(_EMERGENCY_TOPIC_ONLY.match(flat))
        in_sentence = [m for m in matches if first <= m.first <= last]
        in_unmatched = [u for u in unmatched if first <= u.first <= last]
        # ---- emergency_help: an explicit request, not a question about emergencies
        for rx in _EMERGENCY_REQUEST:
            m = rx.search(flat)
            if m and not (starts_wh and not _REQUEST_FRAME.search(flat)):
                hit("emergency_help", m.group(0), sent_no)
                break
        # ---- appointment_request
        for rx in _APPOINTMENT:
            m = rx.search(flat)
            if m:
                hit("appointment_request", m.group(0), sent_no)
                break
        # ---- hospital_search
        fac = _FACILITY.search(flat)
        if fac:
            search = _SEARCH_CUE.search(flat)
            strong = _FACILITY_STRONG.search(flat)
            has_place = rel_location or any(t.kind == "word" and (t.norm in ("in", "near", "around")) for t in stoks) and strong
            if strong and (search or has_place) and not (starts_wh and words[:2] in (["what", "is"], ["what", "are"]) and not search):
                hit("hospital_search", (search.group(0) if search else "place word") + " + " + strong.group(0), sent_no)
            elif search and not strong:
                weak.append("hospital_search")
        # ---- general conversation
        sm = _GREETING.search(flat) or _SMALLTALK.search(flat)
        if sm:
            hit("general_conversation", sm.group(0), sent_no)
        # ---- health question / symptom report
        topic = bool(in_sentence) or _health_topic(prepared, first, last) or bool(_HEALTH_FRAMES.search(flat))
        if (is_q or bool(_INFO_REQUEST.search(flat))) and topic and not (sm and not in_sentence and not _HEALTH_FRAMES.search(flat) and not _health_topic(prepared, first, last)):
            hit("medical_question", "question or information request about a health topic", sent_no)
        if not is_q:
            if in_sentence and any(m.kind == "symptom" for m in in_sentence):
                hit("symptom_report", "symptom: " + ", ".join(m.name for m in in_sentence if m.kind == "symptom"), sent_no)
            elif in_unmatched:
                hit("symptom_report", "complaint not in the vocabulary: " + ", ".join(u.text for u in in_unmatched), sent_no)
        if is_q and _ADVICE_FRAME.search(flat) and (matches or unmatched):
            hit("medical_question", "asks what to do or what it means, after describing symptoms", sent_no)
        for rx, cands in _WEAK:
            if rx.match(flat):
                weak.extend(cands)
                break

    result = IntentResult("unknown", evidence=evidence)
    names = [n for n in PRECEDENCE if n in nominated]
    if names:
        result.intent = names[0]
        result.secondary_intents = names[1:]
        result.reason = "explicit cue" if result.intent in ("emergency_help", "appointment_request", "hospital_search") else "cue found"
        return result
    result.requires_clarification = True
    if weak:
        cands = [w for w in dict.fromkeys(weak)]
        result.ambiguous, result.candidates = True, cands
        result.reason = "only a weak cue was found (a bare 'help', 'doctor' or facility word); the intent is not forced"
    else:
        conds = [m for m in matches if m.kind == "condition"]
        result.reason = ("a health condition was named but no symptom, question or request" if conds else "no cue for any supported intent was found")
    return result
