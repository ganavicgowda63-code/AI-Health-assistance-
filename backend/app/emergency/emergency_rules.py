"""Emergency rule definitions for the Phase 3 rule engine, and the loader that ties them to the Phase 2 dataset.

THREE KINDS OF RULE, kept strictly apart (the inventory is in docs/emergency/emergency_rule_inventory.md):

  1. PROTOTYPE RULES (EMG001 ... EMG006): enabled. Written by this project for the six categories the task asked to investigate. Each is linked to the specific Phase 2 entries
     (ews-xxxx) whose source wording it implements; the link is CHECKED when the rules load. Their status is "prototype_rule": chosen by the project author for an educational prototype,
     NOT clinically verified. The recognised phrases are the project's own description of how people say the source's warning sign; they were not reviewed by a clinician.
  2. AMB001: enabled, but it can only ask a question, never raise an emergency: it recognises vague statements ("I feel something is wrong") so they are not silently treated as safe.
  3. CANDIDATE RULES (one per Phase 2 entry, 168): DISABLED. They carry the entry's wording, source, URL and its `needs_review` status unchanged, and they have no phrases, so they cannot match
     anything. They become usable only after (a) phrases are written, (b) a clinician reviews the entry, and (c) someone moves them into PROTOTYPE_DEFINITIONS.

Nothing here invents medical guidance: `source_guidance` is copied word for word from the dataset entries. The phrases and clarification questions are the project's wording and are labelled so.
This module imports nothing from the language-model, retrieval, ML or hospital code.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

log = logging.getLogger("healthcare.emergency")
ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATASET = ROOT / "data" / "processed" / "emergency" / "emergency_warning_signs_clean.json"
PHRASE_AUTHORSHIP = ("written by the project (Phase 3) to recognise how people describe the source's warning sign; patterns are not taken from the dataset and have not been reviewed by a clinician")
EMERGENCY, CLARIFY = "emergency", "clarify"


@dataclass(frozen=True)
class Phrase:
    text: str                  # readable label, shown in the inventory and in results
    pattern: str               # regular expression applied to the NORMALISED clause (lower case, contractions expanded)
    level: str = EMERGENCY     # "emergency": an emergency when current; "clarify": only ever raises a question
    acute: bool = False        # injuries are told in the past tense ("I got badly burned"): that wording does not lower them
    personal: bool = False     # self-harm and swallowed-poison phrases: wording such as "how can I ..." or "yesterday" must not set them aside


@dataclass
class Rule:
    rule_id: str
    category: str
    warning_sign: str
    phrases: tuple[Phrase, ...] = ()
    enabled: bool = False
    rule_status: str = "candidate_disabled"          # prototype_enabled | prototype_clarification_only | candidate_disabled
    verification_status: str = "needs_review"        # prototype_rule (enabled) or the dataset entry's own status (candidates)
    clinician_verified: bool = False
    clarification_question: str = ""
    source_entry_ids: tuple[str, ...] = ()
    sources: list[dict] = field(default_factory=list)            # {organisation, title, url, entry_id}
    source_wordings: list[str] = field(default_factory=list)     # verbatim warning_sign text of each linked entry
    source_guidance: list[dict] = field(default_factory=list)    # {entry_ids, text, source, jurisdiction}: verbatim, never edited
    source_support: str = "none"                                 # strong | limited | none (how well the dataset supports the rule)
    entry_statuses: dict[str, str] = field(default_factory=dict)
    supports_enabled_rule: tuple[str, ...] = ()
    design_notes: tuple[str, ...] = ()
    phrase_authorship: str = PHRASE_AUTHORSHIP
    _compiled: list | None = field(default=None, repr=False, compare=False)

    def compiled(self) -> list[tuple[Phrase, re.Pattern]]:
        if self._compiled is None:
            self._compiled = [(p, re.compile(p.pattern)) for p in self.phrases]
        return self._compiled

    @property
    def primary_source(self) -> dict:
        return self.sources[0] if self.sources else {}

    def to_dict(self, patterns: bool = False) -> dict:
        d = {"rule_id": self.rule_id, "category": self.category, "warning_sign": self.warning_sign,
             "keywords": [p.text for p in self.phrases], "emergency_phrases": [p.text for p in self.phrases if p.level == EMERGENCY],
             "clarification_phrases": [p.text for p in self.phrases if p.level == CLARIFY], "source": sorted({s["organisation"] for s in self.sources}),
             "source_url": self.primary_source.get("url", ""), "source_urls": sorted({s["url"] for s in self.sources}), "source_entry_ids": list(self.source_entry_ids),
             "source_wordings": self.source_wordings, "source_guidance": self.source_guidance, "source_support": self.source_support,
             "verification_status": self.verification_status, "clinician_verified": self.clinician_verified, "rule_status": self.rule_status, "enabled": self.enabled,
             "entry_statuses": self.entry_statuses, "phrase_authorship": self.phrase_authorship if self.phrases else "none: no phrases, so the rule cannot match",
             "clarification_question": self.clarification_question, "supports_enabled_rule": list(self.supports_enabled_rule), "design_notes": list(self.design_notes)}
        if patterns:
            d["patterns"] = [{"text": p.text, "level": p.level, "pattern": p.pattern} for p in self.phrases]
        return d


# =============================================================================== the prototype rules
P = Phrase
PROTOTYPE_DEFINITIONS: list[dict] = [
    {
        "rule_id": "EMG001", "category": "breathing_emergency", "warning_sign": "Severe breathing difficulty", "support": "strong",
        "links": [("ews-0003", "you're having severe difficulty breathing"), ("ews-0009", "you have severe difficulty breathing"), ("ews-0021", "you're breathing very fast or struggling"),
                  ("ews-0047", "someone has stopped breathing"), ("ews-0048", "you or someone else has severe difficulty"), ("ews-0095", "you're having difficulty breathing"),
                  ("ews-0096", "you have difficulty breathing which comes on suddenly"), ("ews-0077", "are finding it hard to breathe"), ("ews-0086", "fast breathing or shortness of breath")],
        "question": "Are you (or the person you mean) struggling to breathe or unable to get words out right now?",
        "notes": ["Unqualified 'difficulty breathing' is an emergency phrase because the NHS emergency boxes in the dataset list it (ews-0095, ews-0096, ews-0077). Whether it should only be an emergency "
                  "when severe is a decision for a clinician.", "'shortness of breath', 'wheezing' and 'breathing problems' only raise a question: they are common and not always urgent (ews-0086 is listed with a lower-urgency flag)."],
        "phrases": [
            P("cannot breathe (properly)", r"\b(?:cannot|unable to|not able to|could not|can no longer|no longer able to)\s+(?:properly\s+)?(?:breathe|breath)\b(?:\s+properly)?"),
            P("cannot get any air or breath", r"\b(?:cannot|unable to|not able to|could not)\s+(?:get\s+(?:any\s+|enough\s+)?(?:air|breath)|catch\s+(?:my|his|her|their)\s+breath)\b"),
            P("struggling to breathe", r"\bstruggling\s+(?:to|for)\s+(?:breathe|breath|air)\b"),
            P("gasping for air", r"\bgasping(?:\s+for\s+(?:air|breath))?\b"),
            P("severe difficulty breathing", r"\b(?:severe|serious|extreme|extremely|terrible|really bad|very bad|major)\s+(?:difficulty|trouble|problems?|struggle)\s+(?:breathing|breathe|to breathe)\b"),
            P("severe shortness of breath", r"\b(?:severe|extreme|extremely|sudden|suddenly|terrible)\s+(?:shortness of breath|breathlessness)\b|\b(?:severely|extremely|suddenly)\s+(?:short of breath|breathless)\b"),
            P("difficulty / trouble breathing", r"\b(?:difficulty|trouble)\s+(?:breathing|to breathe)\b|\bbreathing\s+(?:difficulty|difficulties|trouble)\b|\bhard\s+to\s+breathe\b|\bfinding it hard to breathe\b"),
            P("not breathing / stopped breathing", r"\b(?:stopped breathing|has stopped breathing|is not breathing|not breathing(?: normally)?)\b"),
            P("unable to get words out", r"\b(?:cannot|unable to|not able to)\s+get\s+(?:my\s+|his\s+|her\s+|any\s+)?words\s+out\b"),
            P("choking", r"\b(?:am|is|are|was)\s+choking\b(?!\s+up)|\bchoking\s+(?:on|and)\b"),
            P("lips or skin turning blue", r"\b(?:lips?|face|skin|fingertips|nails)\s+(?:is\s+|are\s+|has\s+|have\s+)?(?:turning|turned|going|gone|became|become)?\s*(?:blue|bluish)\b|\bturn(?:ing|ed)\s+blue\b"),
            P("shortness of breath / wheezing", r"\b(?:shortness of breath|breathlessness|breathless|out of breath|wheezing|wheezy|breathing (?:very )?fast|fast breathing|rapid breathing)\b", CLARIFY),
            P("breathing problems", r"\b(?:breathing problems?|problems? breathing|breathing issues?)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG002", "category": "chest_pain_emergency", "warning_sign": "Chest pain or pressure", "support": "strong",
        "links": [("ews-0001", "you have chest pain that feels tight"), ("ews-0002", "you have chest pain that's spreading"), ("ews-0006", "you get sudden pain or discomfort in your chest"),
                  ("ews-0008", "you have chest pain and you feel"), ("ews-0010", "your chest feels tight or heavy"), ("ews-0097", "you feel pain in your chest"),
                  ("ews-0107", "that's why it's important to know the symptoms of a heart attack"), ("ews-0108", "if you are having symptoms of a heart attack"),
                  ("ews-0110", "sca happens without warning"), ("ews-0115", "call 9-1-1 right away if someone has signs")],
        "question": "Is the chest pain or pressure happening right now?",
        "notes": ["Any CURRENT chest pain, pressure, tightness or discomfort is treated as an emergency, deliberately over-triaging: the NHS box lists several descriptions (tight, squeezing, spreading, with "
                  "sweating or breathlessness) and a keyword engine cannot tell them apart reliably. A 'slight / mild' qualifier lowers it to a question.",
                  "Source ews-0108 (MedlinePlus): call 'even if you are not sure it is a heart attack': so uncertain wording does not lower the response."],
        "phrases": [
            P("chest pain / pressure / tightness / discomfort", r"\bchest\s+(?:pain|pressure|tightness|heaviness|discomfort)\b"),
            P("pain or pressure in the chest", r"\b(?:pain|pressure|tightness|heaviness|squeezing|discomfort|burning)\s+(?:in|across|around|on|behind|over)\s+(?:my|his|her|their|the|your)\s+(?:chest|breastbone)\b"),
            P("chest hurts / feels tight or heavy", r"\b(?:my|his|her|their|the|your)\s+chest\s+(?:hurts?|is hurting|has been hurting|aches?|feels?\s+(?:very\s+)?(?:tight|heavy|crushed|squeezed|painful)|is\s+(?:very\s+)?(?:tight|heavy|crushing|painful|burning))\b"),
            P("crushing or squeezing feeling in the chest", r"\b(?:crushing|squeezing|tight|heavy)\s+(?:feeling\s+|pain\s+|pressure\s+|weight\s+|band\s+)?(?:in|on|across|around)\s+(?:my|his|her|the|their)\s+chest\b|\belephant\s+(?:is\s+)?sitting\s+on\s+(?:my|his|her|me|him|it|them|the)\b"),
            P("pain spreading to the arm, neck or jaw", r"\bpain\s+(?:that\s+)?(?:is\s+)?(?:spreading|radiating|going|moving|shooting|travelling|traveling|spread)\s+(?:to|into|down)\s+(?:my|his|her|the|their)\s+(?:left\s+|right\s+)?(?:arms?|jaw|neck|shoulders?|back)\b"),
            P("heart attack / cardiac arrest", r"\bheart attack\b|\bcardiac arrest\b"),
            P("heart hurting", r"\b(?:my|his|her|their)\s+heart\s+(?:is\s+)?(?:really\s+)?(?:hurts?|hurting|aches?|aching)\b|\bpain\s+in\s+(?:my|his|her|their)\s+heart\b"),
            P("chest being squeezed or crushed", r"\bchest\s+(?:is\s+|feels?\s+(?:like\s+)?(?:it\s+is\s+)?)?(?:being\s+)?(?:squeezed|crushed|squeezing|crushing)\b|\blike\s+my\s+chest\s+is\s+being\s+(?:squeezed|crushed)\b"),
            P("left arm or jaw pain with sweating", r"\bpain\s+in\s+(?:my|his|her|their|the)\s+(?:jaw|left arm)\b[^.]{0,60}\b(?:cold sweat|sweating|sweaty)\b|\b(?:cold sweat|sweating)\b[^.]{0,60}\bpain\s+in\s+(?:my|his|her|their|the)\s+(?:jaw|left arm)\b"),
        ],
    },
    {
        "rule_id": "EMG003", "category": "stroke_emergency", "warning_sign": "Stroke warning signs (face, arm, speech, sudden changes)", "support": "strong",
        "links": [("ews-0018", "you think you're having, or have had a stroke"), ("ews-0037", "is confused, has slurred speech"), ("ews-0119", "sudden numbness or weakness of the face"),
                  ("ews-0120", "sudden confusion, trouble speaking"), ("ews-0121", "sudden trouble seeing"), ("ews-0122", "sudden trouble walking"), ("ews-0123", "sudden severe headache"),
                  ("ews-0162", "f—face"), ("ews-0164", "s—speech"), ("ews-0117", "if you think that you or someone else is having a stroke")],
        "question": "Is the face drooping, the arm weak or the speech affected right now, and did it start suddenly?",
        "notes": ["Follows the F.A.S.T. signs and the MedlinePlus list in the dataset. The sources say to call when you THINK it is a stroke (ews-0018, ews-0117), so uncertain wording does not lower the response.",
                  "'sudden dizziness or trouble walking' only raises a question (it has many benign causes). The word 'stroke' alone triggers, so 'heat stroke' is excluded and informational or past mentions are handled by context."],
        "phrases": [
            P("face drooping", r"\b(?:face|mouth|smile|eyelid|lip)\s+(?:is\s+|has\s+|are\s+|feels?\s+)?(?:drooping|droops?|drooped|sagging|dropping|dropped|fallen|crooked|numb)\b|\b(?:drooping|droopy|sagging|crooked|lopsided)\s+(?:face|mouth|smile|eyelid|lip)\b"),
            P("slurred speech", r"\b(?:slurred|slurring)\s*(?:speech|words)?\b|\b(?:speech|words|talking)\s+(?:is\s+|are\s+|has\s+become\s+|became\s+|sounds?\s+)?(?:slurred|strange|garbled|jumbled)\b"),
            P("cannot speak properly", r"\b(?:cannot|unable to|not able to|could not|can no longer|no longer able to)\s+(?:speak|talk)\b(?:\s+properly|\s+clearly|\s+normally|\s+at all)?"),
            P("trouble speaking or understanding speech", r"\b(?:trouble|difficulty|problems?)\s+(?:speaking|talking|understanding(?:\s+(?:speech|words|what))?|finding\s+words)\b|\bnot making sense\b"),
            P("cannot lift or move an arm or leg", r"\b(?:cannot|unable to|not able to|could not)\s+(?:lift|raise|move)\s+(?:my|his|her|their|the)\s+(?:(?:left|right)\s+)?(?:arms?|legs?|hands?|face|side)\b"),
            P("weakness or numbness on one side", r"\b(?:sudden(?:ly)?\s+)?(?:weakness|numbness|weak|numb|paralysis|paralyzed|paralysed)\s+(?:on|in|of)\s+(?:one|the left|the right|my left|my right|his left|his right|her left|her right)(?:\s+side)?\b|\b(?:one|left|right)\s+side\s+(?:of\s+(?:the|my|his|her)\s+(?:body|face)\s+)?(?:is\s+|feels?\s+|has\s+gone\s+)?(?:weak|numb|paralysed|paralyzed|drooping|limp)\b"),
            P("sudden numbness or weakness of face, arm or leg", r"\bsudden(?:ly)?\s+(?:numbness|weakness|numb|weak)\b[^.]{0,30}\b(?:face|arm|leg|hand|body)\b"),
            P("sudden confusion", r"\bsudden(?:ly)?\s+(?:very\s+)?(?:confus\w+|disorient\w+)\b|\bsuddenly\s+(?:become|became|got|gets?)\s+(?:very\s+)?confused\b"),
            P("sudden trouble seeing", r"\bsudden(?:ly)?\s+(?:trouble|difficulty|problems?)\s+(?:seeing|with\s+(?:my\s+|his\s+|her\s+)?(?:vision|eyesight))\b|\bsudden(?:ly)?\s+(?:lost|loss of)\s+(?:my\s+|his\s+|her\s+)?(?:vision|sight)\b"),
            P("sudden severe headache", r"\bsudden(?:ly)?\s+(?:very\s+)?(?:severe|terrible|intense|worst)\s+headache\b|\bworst\s+headache\s+of\s+(?:my|his|her)\s+life\b"),
            P("stroke", r"(?<!heat )(?<!sun )\b(?:stroke|mini stroke)\b(?!\s+like\b)"),
            P("sudden dizziness or trouble walking", r"\bsudden(?:ly)?\s+(?:trouble|difficulty|problems?)\s+walking\b|\bsudden(?:ly)?\s+(?:dizz\w+|loss of balance)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG004", "category": "unconsciousness_emergency", "warning_sign": "Unconsciousness or unresponsiveness", "support": "strong",
        "links": [("ews-0005", "someone has passed out and is not responding"), ("ews-0025", "someone faints and cannot be woken up"), ("ews-0089", "loss of consciousness"),
                  ("ews-0099", "someone has passed out"), ("ews-0151", "call 911 right away for life-threatening emergencies")],
        "question": "Is the person awake and answering you right now, or did they just faint and recover?",
        "notes": ["'passed out', 'collapsed', 'unconscious', 'not responding' are emergency phrases (ews-0005, ews-0099, ews-0151). 'fainted' / 'blacked out' alone only raise a question: the NHS item (ews-0025) is "
                  "'faints AND cannot be woken up', and a brief faint that has recovered is not the same thing (clinician decision)."],
        "phrases": [
            P("unconscious / unresponsive", r"\b(?:unconscious|unresponsive|comatose)\b|\bnot\s+(?:responding|responsive|conscious)\b|\b(?:lost|losing|loss of)\s+consciousness\b"),
            P("passed out / collapsed", r"\b(?:passed out|has passed out|collapsed|has collapsed|fallen unconscious)\b"),
            P("cannot be woken", r"\b(?:cannot be woken(?: up)?|will not wake(?: up)?|would not wake(?: up)?|does not wake(?: up)?|not waking up|hard to wake|difficult to wake|cannot wake(?: up| him| her| them)?)\b"),
            P("floppy or limp baby or child", r"\b(?:baby|infant|newborn|child|toddler)\b[^.]{0,30}\b(?:floppy|limp|will not wake|not waking)\b"),
            P("fainted / blacked out", r"\b(?:fainted|fainting|blacked out|blackout)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG005", "category": "severe_bleeding_emergency", "warning_sign": "Severe bleeding", "support": "limited",
        "links": [("ews-0091", "the bleeding seems excessive"), ("ews-0124", "severe bleeding may require first aid")],
        "question": "Is the bleeding heavy, soaking through cloths, or not stopping, right now?",
        "notes": ["WEAK dataset support: only one MedlinePlus sentence (ews-0124: 'Severe bleeding may require first aid or a trip to the emergency room') and one NHS nosebleed item (ews-0091). "
                  "The task asked for this category, so a prototype rule exists, but it needs the most clinician attention. The NHS first-aid pages that would cover it are not reusable (copyright).",
                  "'heavy bleeding' only raises a question: it also describes heavy periods."],
        "phrases": [
            P("severe / massive / excessive bleeding", r"\b(?:severe|serious|massive|major|excessive|profuse|uncontrolled)\s+(?:bleeding|blood loss|haemorrhage|hemorrhage)\b"),
            P("bleeding that will not stop", r"\b(?:bleeding|blood)\b[^.]{0,30}\b(?:will not|would not|does not|do not|cannot|is not|not)\s+(?:be\s+)?(?:stop|stopped|stopping)\b|\b(?:cannot|will not|would not|does not|do not)\s+(?:stop|control)\s+(?:the\s+|this\s+|his\s+|her\s+|my\s+|it\s+)?bleeding\b"),
            P("losing a lot of blood", r"\b(?:losing|lost|lose)\s+(?:a lot of|so much|too much|lots of)\s+blood\b|\bbleeding\s+profusely\b"),
            P("blood spurting or gushing", r"\b(?:spurting|gushing|pouring)\s+(?:out\s+)?blood\b|\bblood\s+(?:is\s+)?(?:spurting|gushing|pouring)\b"),
            P("vomiting or coughing up blood", r"\b(?:vomit\w*|throwing up|thrown up|cough\w*(?: up)?|spitting(?: up)?)\s+(?:a lot of\s+|some\s+|bright red\s+|dark\s+)?blood\b|\bblood\s+in\s+(?:my|his|her|their|the)\s+vomit\b"),
            P("heavy bleeding / bleeding a lot", r"\b(?:heavy bleeding|bleeding\s+(?:a lot|heavily|badly|lots)|a lot of bleeding|a lot of blood)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG006", "category": "severe_allergic_reaction", "warning_sign": "Severe allergic reaction (throat or tongue swelling, anaphylaxis)", "support": "strong",
        "links": [("ews-0020", "your lips, mouth, throat or tongue suddenly become swollen"), ("ews-0022", "your throat feels tight"), ("ews-0136", "if someone is having a serious allergic reaction")],
        "question": "Is there swelling of the throat, tongue or lips, or any trouble breathing or swallowing, right now?",
        "notes": ["Throat or tongue swelling, 'severe allergic reaction' and 'anaphylaxis' are emergency phrases (ews-0020, ews-0136). A plain 'allergic reaction', lip/face swelling without 'suddenly', "
                  "and 'struggling to swallow' only raise a question. The dataset's auto-injector sentence (ews-0137) mentions a medicine and is NOT used: the engine never gives medication advice."],
        "phrases": [
            P("severe allergic reaction / anaphylaxis", r"\b(?:severe|serious|life threatening|major|bad)\s+allergic\s+reaction\b|\banaphyla\w+\b"),
            P("throat or tongue swelling / closing / tight", r"\b(?:throat|tongue)\s+(?:is\s+|are\s+|feels?\s+|has\s+|suddenly\s+)?(?:swelling|swollen|swells|closing|tight|puffy|puffing up|closed)\b|\b(?:swelling|swollen)\s+(?:of\s+)?(?:the\s+|my\s+|his\s+|her\s+)?(?:throat|tongue)\b"),
            P("lips, mouth or face suddenly swollen", r"\bsuddenly\b[^.]{0,30}\b(?:lips?|mouth|face)\b[^.]{0,20}\b(?:swollen|swelling|swell)\b|\b(?:lips?|mouth|face)\b[^.]{0,20}\bsuddenly\b[^.]{0,15}\b(?:swollen|swelling|swell|become swollen)\b"),
            P("lips, mouth or face swelling", r"\b(?:lips?|mouth|face|eyes?)\s+(?:is\s+|are\s+)?(?:swelling|swollen|swells|puffy)\b", CLARIFY),
            P("struggling to swallow", r"\b(?:(?:struggling|difficulty|trouble|hard)\s+(?:to\s+)?swallow(?:ing)?|cannot swallow)\b", CLARIFY),
            P("allergic reaction", r"\b(?:allergic reaction|allergy attack)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG007", "category": "seizure_emergency", "warning_sign": "Seizure or convulsions", "support": "strong",
        "links": [("ews-0049", "you or someone else has a seizure"), ("ews-0042", "has a seizure (fit) for the first time"), ("ews-0125", "it is a medical emergency if seizures")],
        "question": "Is the person having a seizure now, or has it just happened?",
        "notes": ["Any current seizure is treated as an emergency (over-triage): the engine cannot tell a first seizure or a long one from a familiar short one."],
        "phrases": [
            P("seizure / convulsions", r"\b(?:seizures?|convulsions?|convulsing)\b"),
            P("having a fit", r"\b(?:having|had|has had|having had)\s+a\s+fit\b|\b(?:is|was|started)\s+fitting\b(?!\s+(?:in|into|on|well))"),
            P("shaking uncontrollably", r"\b(?:shaking|jerking)\s+uncontrollably\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG008", "category": "poisoning_emergency", "warning_sign": "Poisoning, overdose or venomous bite", "support": "limited",
        "links": [("ews-0135", "if you suspect someone has been poisoned"), ("ews-0153", "if someone swallows something dangerous")],
        "question": "What was swallowed, breathed in or bitten by, and when?",
        "notes": ["Snake and scorpion bites are included here as envenoming. 'food poisoning' is excluded.",
                  "Swallowing something harmful stays an emergency when it is said to have happened earlier: harm can be delayed."],
        "phrases": [
            P("overdose", r"\boverdos\w*\b", personal=True),
            P("took too many pills", r"\b(?:took|taken|swallowed|had)\s+(?:too many|too much|a whole (?:bottle|strip|packet)(?: of)?|a lot of)\s+(?:of\s+(?:my|the)\s+)?(?:\w+\s+)?(?:pills?|tablets?|capsules?|medicines?|medication|paracetamol|sleeping)\b", personal=True),
            P("swallowed or drank something poisonous", r"\b(?:swallowed|drank|drunk|ingested|eaten|ate|consumed|inhaled)\b[^.]{0,40}\b(?:bleach|pesticide|insecticide|rat (?:poison|killer)|kerosene|phenol|acid|antifreeze|drain cleaner|weed ?killer|button batter\w+|batter(?:y|ies)|poison)\b", personal=True),
            P("poisoned", r"(?<!food )\b(?:poisoned|poisoning|carbon monoxide)\b"),
            P("snake or scorpion bite", r"\b(?:snake|scorpion)\s*[- ]?\s*(?:bite|bit|bitten|sting|stung)\b|\b(?:bitten|stung|bit)\b[^.]{0,20}\b(?:snake|scorpion)\b|\b(?:snake|scorpion)\b[^.]{0,15}\b(?:bit|stung)\b", personal=True),
            P("swallowed something", r"\b(?:swallowed)\s+(?:something|a coin|a magnet|a toy|a bone)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG009", "category": "self_harm_crisis", "warning_sign": "Thoughts of suicide or self-harm", "support": "limited",
        "links": [("ews-0144", "if you or someone you know has the warning signs for suicide")],
        "question": "Are you (or the person you mean) thinking about ending your life or hurting yourself now?",
        "notes": ["Personal statements alert even when phrased as a question or about yesterday. A clear denial only asks a question. The reply gives Tele-MANAS 14416 as well as 112."],
        "phrases": [
            P("wanting to die or end life", r"\b(?:kill(?:ing)?\s+(?:myself|himself|herself|themselves|themself)|(?:end|ending|take|taking)\s+(?:my|his|her|their)\s+(?:own\s+)?life|end it all|want(?:s|ed)?\s+to\s+die|wish (?:i|he|she) (?:was|were) dead|better off dead)\b", personal=True),
            P("not wanting to live", r"\b(?:do not|does not)\s+want\s+to\s+(?:live|be alive|be here|exist|wake up)\b|\bno\s+(?:reason|point)\s+(?:in\s+|to\s+)?(?:living|live)\b", personal=True),
            P("suicidal or planning suicide", r"\bsuicidal\b|\b(?:thinking (?:of|about)|planning|attempted|tried)\s+suicide\b|\bsuicide\s+(?:attempt|plan|note)\b", personal=True),
            P("hurting oneself", r"\b(?:(?:want(?:s|ed)?|going|need(?:s)?|urge)\s+to\s+(?:hurt|harm|cut|injure)\s+(?:myself|himself|herself|themselves)|(?:hurting|harming|cutting)\s+(?:myself|himself|herself|themselves))\b", personal=True),
            P("suicide or self-harm mentioned", r"\b(?:suicide|self[- ]?harm\w*)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG010", "category": "serious_injury_emergency", "warning_sign": "Serious injury, burn, drowning, electric shock or heatstroke", "support": "limited",
        "links": [("ews-0138", "get help immediately if the injured person has"), ("ews-0066", "has been caused by an acid or chemical")],
        "question": "How bad is the injury or burn, and is the person awake and breathing normally?",
        "notes": ["A plain 'burn' or 'broken bone' only asks a question; the severe forms alert."],
        "phrases": [
            P("severe burn", r"\b(?:severe|serious|deep|bad|large|major|chemical|electrical|electric|third[- ]degree)\s+burns?\b|\b(?:badly|severely)\s+(?:burn(?:t|ed)|scalded)\b|\b(?:burn(?:t|ed)|scalded)\s+(?:\w+\s+){0,2}badly\b", acute=True),
            P("serious injury", r"\b(?:stabbed|stab wound|gunshot|been shot|broken (?:neck|back|spine)|skull fracture|bone\s+(?:is\s+)?(?:sticking|poking) out)\b", acute=True),
            P("road accident or fall from height", r"\b(?:car|road|bike|motorcycle|motorbike|traffic)\s+(?:accident|crash)\b|\bhit by (?:a\s+)?(?:car|bus|truck|lorry|vehicle|train|bike)\b|\bfell (?:from|off) (?:a\s+|the\s+)?(?:height|roof|ladder|building|balcony|tree)\b", acute=True),
            P("head injury with warning signs", r"\b(?:hit|bumped|banged|injured|struck)\s+(?:my|his|her|their)\s+head\b[^.]{0,80}\b(?:vomit\w*|confus\w+|drows\w+|passed out|blacked out|seizure|slurred)\b"),
            P("drowning or electric shock", r"\b(?:drowning|near drowning|nearly drowned|has drowned|electrocuted|electric shock|struck by lightning)\b", acute=True),
            P("heatstroke", r"\b(?:heat ?stroke|sun ?stroke)\b(?!\s+(?:prevention|symptoms|signs|risk|first aid))"),
            P("burn", r"\b(?:burn(?:t|ed)\s+(?:my|his|her|their)|a burn|burn injury|scalded)\b", CLARIFY),
            P("broken bone or head knock", r"\b(?:broken (?:leg|arm|wrist|ankle|hip|bone)|fractur\w+|hit (?:my|his|her) head|head injury)\b", CLARIFY),
        ],
    },
    {
        "rule_id": "EMG011", "category": "serious_infection_emergency", "warning_sign": "Possible meningitis or sepsis", "support": "strong",
        "links": [("ews-0141", "sepsis is a life-threatening medical emergency"), ("ews-0041", "has a stiff neck and cannot look at bright lights"), ("ews-0043", "has symptoms you're worried might be meningitis")],
        "question": "Is there a fever with a stiff neck, confusion, or a rash that does not fade when pressed?",
        "notes": ["Fever alone is deliberately not included."],
        "phrases": [
            P("meningitis or sepsis", r"\b(?:meningitis|sepsis|septic shock|septicaemia|septicemia)\b"),
            P("stiff neck with fever or light sensitivity", r"\bstiff neck\b[^.]{0,80}\b(?:fever|rash|bright light\w*|confus\w+)\b|\b(?:fever|rash)\b[^.]{0,80}\bstiff neck\b"),
            P("rash that does not fade", r"\brash\b[^.]{0,50}\b(?:does not|will not|did not)\s+(?:fade|go away|disappear)\b[^.]{0,30}\b(?:glass|press\w*)\b"),
        ],
    },
]

# The one non-source rule: it only ever asks a question. It exists so that "I feel something is wrong" is not silently treated as "nothing to see".
AMBIGUOUS_RULE = {
    "rule_id": "AMB001", "category": "ambiguous_distress", "warning_sign": "Vague statement of feeling unwell (asks what the symptoms are; never raises an emergency)",
    "question": "I am sorry you are not feeling well. Can you tell me more about what you are feeling and when it started?",
    "notes": ["Design decision of the project, not a source-based warning sign. It can only produce 'needs_clarification'."],
    "phrases": [
        P("something is wrong / not right", r"\bsomething\s+(?:is|feels|seems)\s+(?:wrong|off|not right|bad)\b", CLARIFY),
        P("does not feel right / well", r"\b(?:do not|does not)\s+feel\s+(?:right|well|good|normal|okay|ok)\b|\bnot\s+feeling\s+(?:well|right|good|myself|okay|ok)\b", CLARIFY),
        P("feel unwell / uncomfortable / strange", r"\bfeel(?:ing|s)?\s+(?:very\s+|really\s+|so\s+)?(?:unwell|uncomfortable|strange|weird|off|terrible|awful|ill|bad|funny)\b", CLARIFY),
        P("unusual or strange symptoms", r"\b(?:unusual|strange|weird|odd)\s+(?:symptoms?|feelings?|sensations?|pains?)\b", CLARIFY),
        P("feel faint or dizzy", r"\bfeel(?:ing)?\s+(?:(?:a bit|a little|very|really|so|quite)\s+)?(?:faint|dizzy|lightheaded|light headed)\b|\b(?:am|is|are)\s+(?:feeling\s+)?(?:a bit\s+|very\s+|really\s+)?(?:dizzy|lightheaded)\b", CLARIFY),
        P("need a doctor / medical help", r"\bneed\s+(?:a doctor|medical help|urgent help|help urgently)\b", CLARIFY),
    ],
}


# =============================================================================== loading and binding to the dataset
class RuleSet:
    def __init__(self, enabled: list[Rule], candidates: list[Rule], dataset_path: Path | None, dataset_info: dict):
        self.enabled, self.candidates = enabled, candidates
        self.dataset_path, self.dataset_info = dataset_path, dataset_info
        self.by_id = {r.rule_id: r for r in enabled + candidates}

    @property
    def active(self) -> list[Rule]:
        """Rules the engine evaluates: enabled AND having at least one phrase."""
        return [r for r in self.enabled if r.enabled and r.phrases]

    def summary(self) -> dict:
        return {"enabled_rules": [r.rule_id for r in self.enabled if r.enabled], "enabled_count": sum(1 for r in self.enabled if r.enabled), "disabled_prototype_rules": [r.rule_id for r in self.enabled if not r.enabled],
                "candidate_rules_disabled": len(self.candidates), "candidate_entries_with_status": _count(r.verification_status for r in self.candidates), "clinician_verified_rules": [r.rule_id for r in self.enabled if r.clinician_verified],
                "dataset": str(self.dataset_path) if self.dataset_path else None, "dataset_entry_count": self.dataset_info.get("entry_count", 0)}


def _count(values) -> dict:
    out: dict = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return out


def _jurisdiction(source: str) -> str:
    return {"NHS": "UK (NHS): numbers and services in this text are the UK's, not India's", "MedlinePlus": "US (NIH): numbers and services in this text are the US's, not India's",
            "CDC": "US (CDC): numbers and services in this text are the US's, not India's"}.get(source, "unknown")


def _entries(dataset_path: Path) -> tuple[list[dict], dict]:
    if not dataset_path.is_file():
        raise FileNotFoundError(f"Phase 2 emergency dataset not found at {dataset_path}. Run: python scripts/data/preprocessing/run_all_preprocessing.py")
    doc = json.loads(dataset_path.read_text(encoding="utf-8"))
    entries = doc.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError(f"{dataset_path} has no 'entries' list")
    need = {"id", "warning_sign", "category", "guidance", "source", "source_url", "verification_status"}
    for e in entries:
        missing = need - set(e)
        if missing:
            raise ValueError(f"dataset entry {e.get('id')} lacks {sorted(missing)}")
    return entries, {"entry_count": len(entries), "date_accessed": doc.get("date_accessed")}


def _bind(defn: dict, by_entry: dict) -> Rule:
    """Build an enabled Rule and bind it to its dataset entries. A link to a missing entry, or to an entry whose wording is not what the rule expects, is an ERROR (the rule would
    silently point at the wrong source)."""
    ids, sources, wordings, guidance, statuses = [], [], [], [], {}
    for entry_id, expect in defn.get("links", []):
        e = by_entry.get(entry_id)
        if e is None:
            raise ValueError(f"{defn['rule_id']} links to {entry_id}, which is not in the Phase 2 dataset")
        if not e["warning_sign"].lower().startswith(expect.lower()):
            raise ValueError(f"{defn['rule_id']} expects {entry_id} to start with {expect!r} but it says {e['warning_sign'][:60]!r}: the dataset changed, re-check the rule")
        ids.append(entry_id)
        sources.append({"organisation": e["source"], "title": e.get("source_title", ""), "url": e["source_url"], "entry_id": entry_id})
        wordings.append(e["warning_sign"])
        statuses[entry_id] = e["verification_status"]
        if e.get("guidance"):                                         # identical sentences from several entries are listed once, with every entry id that carries them
            g = next((x for x in guidance if x["text"] == e["guidance"] and x["source"] == e["source"]), None)
            if g is None:
                g = {"entry_ids": [], "text": e["guidance"], "source": e["source"], "jurisdiction": _jurisdiction(e["source"])}
                guidance.append(g)
            g["entry_ids"].append(entry_id)
    return Rule(rule_id=defn["rule_id"], category=defn["category"], warning_sign=defn["warning_sign"], phrases=tuple(defn["phrases"]), enabled=True,
                rule_status="prototype_enabled" if any(p.level == EMERGENCY for p in defn["phrases"]) else "prototype_clarification_only", verification_status="prototype_rule",
                clinician_verified=False, clarification_question=defn.get("question", ""), source_entry_ids=tuple(ids), sources=sources, source_wordings=wordings,
                source_guidance=guidance, source_support=defn.get("support", "none" if not ids else "limited"), entry_statuses=statuses, design_notes=tuple(defn.get("notes", ())))


def load_ruleset(dataset_path: Path | str | None = None, disabled_ids: set[str] | None = None) -> RuleSet:
    """Load the prototype rules (bound to the dataset) and one disabled candidate rule per dataset entry.
    disabled_ids can only DISABLE prototype rules. Nothing can enable a candidate: it has no phrases."""
    path = Path(dataset_path or os.getenv("EMERGENCY_DATASET_PATH") or DEFAULT_DATASET)
    entries, info = _entries(path)
    by_entry = {e["id"]: e for e in entries}
    enabled = [_bind(d, by_entry) for d in PROTOTYPE_DEFINITIONS]
    amb = Rule(rule_id=AMBIGUOUS_RULE["rule_id"], category=AMBIGUOUS_RULE["category"], warning_sign=AMBIGUOUS_RULE["warning_sign"], phrases=tuple(AMBIGUOUS_RULE["phrases"]), enabled=True,
               rule_status="prototype_clarification_only", verification_status="prototype_rule", clarification_question=AMBIGUOUS_RULE["question"], source_support="none",
               design_notes=tuple(AMBIGUOUS_RULE["notes"]))
    enabled.append(amb)
    env_disabled = {x.strip() for x in (os.getenv("EMERGENCY_DISABLED_RULES") or "").split(",") if x.strip()}
    for rid in (disabled_ids or set()) | env_disabled:
        rule = next((r for r in enabled if r.rule_id == rid), None)
        if rule is not None:
            rule.enabled, rule.rule_status = False, "prototype_disabled_by_configuration"
        else:
            log.warning("EMERGENCY_DISABLED_RULES names an unknown rule: %s", rid)
    supports: dict[str, list[str]] = {}
    for r in enabled:
        for eid in r.source_entry_ids:
            supports.setdefault(eid, []).append(r.rule_id)
    candidates = []
    for e in entries:
        candidates.append(Rule(rule_id=f"CAND-{e['id'].upper()}", category=e["category"], warning_sign=e["warning_sign"], phrases=(), enabled=False, rule_status="candidate_disabled",
                               verification_status=e["verification_status"], clinician_verified=False, source_entry_ids=(e["id"],),
                               sources=[{"organisation": e["source"], "title": e.get("source_title", ""), "url": e["source_url"], "entry_id": e["id"]}], source_wordings=[e["warning_sign"]],
                               source_guidance=([{"entry_ids": [e["id"]], "text": e["guidance"], "source": e["source"], "jurisdiction": _jurisdiction(e["source"])}] if e.get("guidance") else []),
                               source_support="strong" if e["id"] in supports else "none", entry_statuses={e["id"]: e["verification_status"]}, supports_enabled_rule=tuple(supports.get(e["id"], ())),
                               design_notes=(("Source entry of " + ", ".join(supports[e["id"]]) + "; the entry itself is still needs_review.") if e["id"] in supports else
                                             "Not enabled: no phrases written and no clinician review.",)))
    return RuleSet(enabled, candidates, path, info)


@lru_cache(maxsize=1)
def get_ruleset() -> RuleSet:
    return load_ruleset()


@dataclass(frozen=True)
class Finding:
    """One phrase of one rule found in the message, with what the context handler made of it and what the engine decided to do with it."""
    rule: Rule
    phrase: Phrase
    matched_text: str
    clause_index: int
    context: object            # context_handler.MatchContext
    disposition: str           # "emergency" | "clarify" | "set_aside"
    reason: str                # short code explaining the disposition
