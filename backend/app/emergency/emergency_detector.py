"""Phase 3 rule-based emergency detector (educational prototype: NOT clinically validated).

    from backend.app.emergency.emergency_detector import detect_emergency
    result = detect_emergency("I have severe chest pain.")      # a plain dict, see below

HOW IT WORKS
  1. text_preprocessor.prepare(): validate, lower-case, expand contractions, fix a few unambiguous typos, split into clauses (the original message is kept).
  2. Every ENABLED rule's phrases are searched clause by clause (emergency_rules.py). Candidate rules (the 168 Phase 2 entries) have no phrases and are never evaluated.
  3. For each phrase found, context_handler.analyse_match() reads the clause around it: negation, who it is about, when it happened, hypothetical, general question, uncertain, mild.
  4. classify() turns that into one of three dispositions (below). The most serious disposition anywhere in the message decides the result:
         any "emergency"  ->  risk_level "emergency"
         else any "clarify" -> "needs_clarification"
         else              ->  "no_rule_matched"   (this is NOT "safe": the message says so)
  5. emergency_responses.build_result() adds the wording, the verified emergency numbers, and the source references carried by the rule.

DISPOSITION OF ONE MATCH (the first line that applies; the order is the safety design)
  negated, scope clear (e.g. "I do not have chest pain")      -> set aside
  negated, but separated by "and" ("no fever and chest pain")  -> clarify   (the denial may not cover this phrase)
  asks what to do ("what should I do if someone is unconscious") -> clarify
  hypothetical ("worried about developing ...", "risk of ...") -> set aside
  general question ("what is chest pain?")                     -> set aside
  long ago ("5 years ago", "history of")                       -> set aside
  recent / unspecified past / resolved ("yesterday", "had ...") -> clarify   ("is it happening now?")
  a phrase of level "clarify" (vague or less specific)         -> clarify
  "mild / slight" in front of an emergency phrase              -> clarify
  everything else, including another person's current symptom and uncertain wording ("I think it is a stroke") -> EMERGENCY

SAFETY PROPERTIES (each is tested in backend/tests/test_emergency_detector.py)
  * a negation only affects the phrase it precedes within 5 words in the same clause: a denial elsewhere never suppresses an emergency;
  * a set-aside match is reported in `set_aside_matches` with the reason, never silently dropped;
  * "no_rule_matched" never says the person is fine, safe or does not need a doctor;
  * the engine imports nothing from the language-model, retrieval, ML or hospital code, so none of them can delay or override it;
  * if the engine itself fails, detect_emergency returns a cautious needs_clarification result carrying the safety line, not an exception and not "safe".
"""
from __future__ import annotations

import logging
import re
import threading

from . import emergency_responses as resp
from .context_handler import MatchContext, analyse_match
from .emergency_rules import CLARIFY, Finding, Phrase, RuleSet, get_ruleset
from .text_preprocessor import PreparedMessage, prepare

log = logging.getLogger("healthcare.emergency")

DISPOSITION_EMERGENCY, DISPOSITION_CLARIFY, DISPOSITION_SET_ASIDE = "emergency", "clarify", "set_aside"


def classify(phrase: Phrase, ctx: MatchContext) -> tuple[str, str]:
    """(disposition, reason) for one phrase match. The order of these tests IS the safety design: read it top to bottom."""
    if phrase.personal and phrase.level != CLARIFY:          # self-harm, overdose, venom: only a denial or distant history lowers it, and never to nothing
        if ctx.negated:
            return DISPOSITION_CLARIFY, "denied"
        if ctx.temporality == "remote_past":
            return DISPOSITION_CLARIFY, "past_event"
        return DISPOSITION_EMERGENCY, "current_warning_sign" + ("_other_person" if ctx.experiencer == "other" else "")
    if ctx.negated:
        if ctx.negation_scope_unclear:
            return DISPOSITION_CLARIFY, "negation_scope_unclear"
        return DISPOSITION_SET_ASIDE, "negated"
    if ctx.how_to_help:
        return DISPOSITION_CLARIFY, "asks_what_to_do"
    if ctx.hypothetical:
        return DISPOSITION_SET_ASIDE, "hypothetical"
    if ctx.informational:
        return DISPOSITION_SET_ASIDE, "informational"
    if ctx.temporality == "remote_past":
        return DISPOSITION_SET_ASIDE, "remote_past"
    if ctx.temporality == "resolved" or (ctx.temporality in ("recent_past", "unspecified_past") and not phrase.acute):
        return DISPOSITION_CLARIFY, "past_event"
    if phrase.level == CLARIFY:
        return DISPOSITION_CLARIFY, "less_specific_phrase"
    if ctx.mild:
        return DISPOSITION_CLARIFY, "mild_qualifier"
    return DISPOSITION_EMERGENCY, "current_warning_sign" + ("_other_person" if ctx.experiencer == "other" else "") + ("_uncertain" if ctx.uncertain else "")


class EmergencyEngine:
    """Holds a RuleSet and the contacts. Stateless between calls (thread-safe for concurrent requests)."""

    def __init__(self, ruleset: RuleSet | None = None, contacts: dict | None = None):
        self.ruleset = ruleset or get_ruleset()
        self._fixed_contacts = contacts

    @property
    def contacts(self) -> dict:
        """Read on every call (cheap: cached by file modification time), so a corrected number in emergency_contacts.json applies without a restart."""
        return self._fixed_contacts if self._fixed_contacts is not None else resp.load_contacts()

    # ---- matching
    def find(self, prepared: PreparedMessage) -> list[Finding]:
        findings: list[Finding] = []
        for clause in prepared.clauses:
            for rule in self.ruleset.active:
                for phrase, rx in rule.compiled():
                    for m in rx.finditer(clause.text):
                        ctx = analyse_match(clause.text, m.start(), m.end())
                        disposition, reason = classify(phrase, ctx)
                        findings.append(Finding(rule, phrase, clause.text[m.start():m.end()].strip(), clause.index, ctx, disposition, reason))
        return findings

    # ---- the public operation
    def detect(self, user_message) -> dict:
        prepared = prepare(user_message)
        if not prepared.valid:
            level = resp.LEVEL_NONE if prepared.problem in ("empty", "not_text") else resp.LEVEL_CLARIFY
            return resp.build_result(level, [], [], [], prepared, self.ruleset, self.contacts)
        findings = self.find(prepared)
        emergency = [f for f in findings if f.disposition == DISPOSITION_EMERGENCY]
        clarify = [f for f in findings if f.disposition == DISPOSITION_CLARIFY]
        aside = [f for f in findings if f.disposition == DISPOSITION_SET_ASIDE]
        level = resp.LEVEL_EMERGENCY if emergency else resp.LEVEL_CLARIFY if clarify else resp.LEVEL_NONE
        return resp.build_result(level, emergency, clarify, aside, prepared, self.ruleset, self.contacts)


_engine: EmergencyEngine | None = None
_lock = threading.Lock()


def get_engine() -> EmergencyEngine:
    """The shared engine, built on first use. Raises if the Phase 2 dataset or a rule binding is broken (the API turns that into a 503 safety response)."""
    global _engine
    if _engine is None:
        with _lock:
            if _engine is None:
                _engine = EmergencyEngine()
    return _engine


def reset_engine() -> None:
    """For tests: forget the cached engine, rule set and contacts."""
    global _engine
    with _lock:
        _engine = None
    get_ruleset.cache_clear()
    resp._read_contacts.cache_clear()


def _engine_failure_result(exc: Exception, user_message) -> dict:
    """Fail safe: a broken engine must not look like 'nothing found'. Ask the user to describe what is happening and show the safety line."""
    contacts = resp.load_contacts()
    text = user_message if isinstance(user_message, str) else ""
    return {
        "emergency_detected": False, "risk_level": resp.LEVEL_CLARIFY, "matched_signs": [], "action": resp.ACTION_CLARIFY,
        "message": ("The emergency check could not run, so your message was NOT checked. " + resp.SAFETY_LINE + " " + resp._call_line(contacts)),
        "requires_urgent_attention": False, "verification_status": resp.VERIFICATION_STATUS, "matched_rule_ids": [],
        "clarification_question": "Please describe in words what is happening.", "emergency_contacts": contacts.get("contacts", []), "set_aside_matches": [], "context_notes": [],
        "input": {"valid": isinstance(user_message, str), "problem": None, "characters": len(text), "normalisation_steps": []},
        "prototype_notice": resp.PROTOTYPE_NOTICE, "engine_error": type(exc).__name__,
        "engine": {"name": resp.ENGINE_NAME, "version": resp.ENGINE_VERSION, "rules_enabled": [], "candidate_rules_disabled": 0, "clinician_verified": False,
                   "independent_of": ["language model", "retrieval (RAG)", "machine-learning model", "hospital search"]},
    }


_YES = re.compile(r"^\s*(?:yes|yeah|yep|yup|haan|it is|i am|they are|he is|she is|right now|still|happening now|it is happening|it's happening|getting worse|it is getting worse|correct)\b", re.I)
_BUT_NO = re.compile(r"\b(?:not|no longer|stopped|gone|better|but no)\b", re.I)


def confirm_pending(user_message, rule_ids) -> dict | None:
    """The person answered "yes" to "is this happening now?". Returns the emergency result for the rules that asked, or None when this is not a clear yes.
    Only the emergency rules count (never the vague-statement rule), and anything that also says it stopped or is not happening is left alone."""
    if not isinstance(user_message, str) or len(user_message) > 120 or not _YES.match(user_message) or _BUT_NO.search(user_message):
        return None
    try:
        engine = get_engine()
        rules = [engine.ruleset.by_id[r] for r in rule_ids or [] if r != "AMB001" and r in engine.ruleset.by_id and engine.ruleset.by_id[r].enabled]
        if not rules:
            return None
        ctx = MatchContext(notes=("confirmed by the person's answer",))
        findings = [Finding(rule, rule.phrases[0], rule.warning_sign.lower(), 0, ctx, DISPOSITION_EMERGENCY, "confirmed_by_answer") for rule in rules]
        return resp.build_result(resp.LEVEL_EMERGENCY, findings, [], [], prepare(user_message), engine.ruleset, engine.contacts)
    except Exception:                                                # noqa: BLE001
        log.exception("could not confirm a pending emergency question")
        return None


def detect_emergency(user_message: str) -> dict:
    """Check one message against the enabled rules. Never raises.

    Returns a dict with (among others): emergency_detected (bool), risk_level ("emergency" | "needs_clarification" | "no_rule_matched"), matched_signs, action, message,
    requires_urgent_attention, verification_status ("prototype_rule"), matched_rule_ids. See emergency_responses.build_result for every field.
    """
    try:
        return get_engine().detect(user_message)
    except Exception as exc:                                       # noqa: BLE001: a safety layer must degrade to a cautious answer, not crash the chat
        log.exception("emergency engine failure")
        return _engine_failure_result(exc, user_message)
