"""The Phase 5 NLP pipeline: one function that turns a user message into a structured, explainable representation. Educational prototype. It does not diagnose, advise or assess risk.

    from backend.app.nlp.nlp_pipeline import process_user_message
    process_user_message("I have severe headaches since yesterday")

STEPS (backend/app/nlp/*)
  1. validate the input and keep the ORIGINAL text exactly as given          text_preprocessing
  2. normalise and tokenise (lower-case, contractions, spelling, lemmas)      text_preprocessing
  3. find symptom (and condition) phrases in the Phase 2 vocabulary           symptom_extractor
  4. decide for each phrase whether the user said they do NOT have it         negation_detector
  5. extract severity, duration, body parts, age and location references      entity_extractor
  6. classify the intent with readable rules                                  intent_classifier
  7. assemble one JSON-ready dict, with what could not be understood

HONESTY RULES
  * `confidence` is always None: the extraction is rule-based and there is no calibrated score to report. Nothing is invented.
  * Anything not understood is REPORTED (unmatched_phrases, ambiguous negation, unknown intent) and `requires_clarification` is set; nothing is forced into a symptom or an intent.
  * `symptoms` holds only names from the Phase 2 symptom vocabulary. A named condition goes to `conditions_mentioned`, never to `symptoms`. Nothing here says what a symptom means.

EMERGENCY SAFETY (this module is independent of it, on purpose)
  This pipeline NEVER calls, imports or alters the Phase 3 emergency engine, and it can never suppress or soften an emergency alert. The expected order is: the ORIGINAL message goes to the
  emergency engine FIRST; its result has priority over everything in this output; only then is this pipeline's output used. `message_for_emergency_engine()` returns the original text unchanged.
  The API route (backend/app/api/nlp_routes.py) composes the two in that order. Negation detected here has no effect on the emergency decision.

process_user_message never raises. An unusable message returns success = False with an error code and the same keys (empty), so a client can always read the shape.
"""
from __future__ import annotations

import logging

from . import vocabulary
from .entity_extractor import EntityResult, extract_entities, subject_of
from .intent_classifier import classify_intent, question_spans
from .negation_detector import detect_negation
from .symptom_extractor import extract_symptoms
from .text_preprocessing import MAX_CHARS, lemmatizer_backend, message_for_emergency_engine, prepare_message

log = logging.getLogger("healthcare.nlp")

EMERGENCY_NOTE = ("This is not an emergency assessment. The original message must be checked by the emergency engine first, and its result takes priority over everything here. "
                  "Nothing in this output can lower, suppress or replace an emergency alert.")
PIPELINE_VERSION = "phase5-0.1"
ERRORS = {
    "missing": "No message was given.", "not_text": "The message is not text.", "empty": "The message is empty.", "too_long": f"The message is longer than {MAX_CHARS} characters.",
    "no_text_content": "The message has no letters or digits to read.",
}


def _empty_entities() -> dict:
    return {"severity": [], "duration": [], "body_parts": [], "age": None, "location": [], "negated_symptoms": []}


def _failure(original, code: str, message: str) -> dict:
    return {"success": False, "original_text": original if isinstance(original, str) else None, "normalized_text": "", "intent": None,
            "intent_details": {"secondary_intents": [], "evidence": [], "ambiguous": False, "candidates": [], "method": "rule_based", "reason": message},
            "symptoms": [], "conditions_mentioned": [], "unmatched_phrases": [], "entities": _empty_entities(), "entity_details": {}, "symptom_status": "none_recognised",
            "confidence": None, "requires_clarification": False, "clarification_reasons": [], "clarification_prompt": None,
            "error": {"code": code, "message": message}, "emergency_note": EMERGENCY_NOTE, "warnings": [], "pipeline_version": PIPELINE_VERSION}


def _neg_dict(r) -> dict | None:
    if r.status == "affirmed":
        return None
    return {"status": r.status, "cue": r.cue, "cue_original": r.cue_original, "original_phrase": r.original_phrase, "reason": r.reason or None}


def _entity_dict(e) -> dict:
    return {"text": e.text, "original_phrase": e.original_phrase, "start": e.start, "end": e.end, **e.details}


def process_user_message(message, include_tokens: bool = False) -> dict:
    """Structured representation of one message. See the module docstring. Never raises."""
    try:
        return _process(message, include_tokens)
    except Exception as exc:                                       # noqa: BLE001  a language layer must degrade to "could not process", never crash the caller
        log.error("nlp pipeline failed type=%s", type(exc).__name__)                # the message text is never logged
        return _failure(message, "nlp_error", "The message could not be processed.")


def _process(message, include_tokens: bool) -> dict:
    prepared = prepare_message(message)
    if not prepared.valid:
        return _failure(message, prepared.problem, ERRORS.get(prepared.problem, "The message cannot be processed."))
    vocab = vocabulary.get_vocabulary()
    extraction = extract_symptoms(prepared, vocab)
    spans = list(extraction.matches) + list(extraction.unmatched)
    negations = detect_negation(prepared, spans)
    n_match = len(extraction.matches)
    match_neg, unmatched_neg = negations[:n_match], negations[n_match:]
    intent = classify_intent(prepared, extraction, match_neg)

    symptom_spans = [(m.first, m.last, m.name) for m in extraction.matches if m.kind == "symptom"]
    entities: EntityResult = extract_entities(prepared, symptom_spans)

    asked = question_spans(prepared)
    symptoms, conditions = [], []
    for m, ng in zip(extraction.matches, match_neg):
        item = {"name": m.name, "original_phrase": m.original_phrase, "negated": ng.negated, "status": ng.status, "negation": _neg_dict(ng), "uncertain": m.uncertain,
                "uncertainty_cue": m.uncertainty_cue or None, "in_question": any(a <= m.first <= b for a, b in asked), "subject": subject_of(prepared, m.first), "match_type": m.match_type, "exact_wording": m.exact_wording,
                "alternatives": list(m.alternatives), "vocabulary_sources": list(m.sources), "note": m.note or None, "start": m.start, "end": m.end}
        if m.kind == "symptom":
            symptoms.append(item)
        else:
            item["note"] = "named by the user; it is not a symptom and it is not assessed here"
            conditions.append(item)
    unmatched = []
    for u, ng in zip(extraction.unmatched, unmatched_neg):
        unmatched.append({"text": u.text, "reason": u.reason, "cue": u.cue, "negated": ng.negated, "negation": _neg_dict(ng), "start": u.start, "end": u.end})

    live = [s for s in symptoms]
    if not live:
        status = "none_recognised"
    elif any(s["status"] == "affirmed" and not s["uncertain"] for s in live):
        status = "affirmed"
    elif all(s["status"] == "negated" for s in live):
        status = "only_negated"
    else:
        status = "only_uncertain_or_ambiguous"

    reasons: list[dict] = []
    if intent.intent == "unknown":
        reasons.append({"code": "intent_unclear", "detail": intent.reason})
    for u in unmatched:
        if u["negated"]:
            continue
        reasons.append({"code": "vague_complaint" if u["reason"] == "vague_complaint" else "unmatched_phrase", "detail": u["text"]})
    for s in symptoms + conditions:
        if s["status"] == "ambiguous":
            reasons.append({"code": "ambiguous_negation", "detail": f"{s['original_phrase']} ({s['name']})"})
    prompt = _prompt(reasons)

    negated_ranges = [(r.phrase_start, r.phrase_end) for r in negations if r.negated and r.phrase_start >= 0]
    kept_severity = [e for e in entities.severity if not any(a <= e.start and e.end <= b for a, b in negated_ranges)]       # "I do not have severe pain": the severity belongs to a denied phrase
    dropped_severity = [e for e in entities.severity if e not in kept_severity]
    entities.severity = kept_severity
    out_entities = {
        "severity": [e.text for e in entities.severity], "duration": [e.text for e in entities.duration], "body_parts": list(dict.fromkeys(e.text for e in entities.body_parts)),
        "age": entities.age, "location": [e.original_phrase for e in entities.locations], "negated_symptoms": [s["name"] for s in symptoms if s["negated"]],
    }
    details = {"severity": [_entity_dict(e) for e in entities.severity], "duration": [_entity_dict(e) for e in entities.duration], "body_parts": [_entity_dict(e) for e in entities.body_parts],
               "age": entities.age_details, "ages_found": [{k: v for k, v in a.items() if k not in ("first", "last")} for a in entities.ages_found], "location": [_entity_dict(e) for e in entities.locations],
               "severity_dropped_inside_negated_phrase": [_entity_dict(e) for e in dropped_severity]}
    warnings = list(vocab.problems)
    out = {
        "success": True, "original_text": prepared.original, "normalized_text": prepared.normalized, "intent": intent.intent,
        "intent_details": {"secondary_intents": intent.secondary_intents, "evidence": intent.evidence, "ambiguous": intent.ambiguous, "candidates": intent.candidates, "method": intent.method,
                           "reason": intent.reason},
        "symptoms": symptoms, "conditions_mentioned": conditions, "unmatched_phrases": unmatched, "entities": out_entities, "entity_details": details, "symptom_status": status,
        "confidence": None, "requires_clarification": bool(reasons), "clarification_reasons": reasons, "clarification_prompt": prompt, "emergency_note": EMERGENCY_NOTE,
        "warnings": warnings, "pipeline_version": PIPELINE_VERSION, "lemmatizer": lemmatizer_backend(),
    }
    if include_tokens:
        out["tokens"] = [{"text": t.text, "norm": t.norm, "lemma": t.lemma, "start": t.start, "end": t.end, "kind": t.kind} for t in prepared.tokens]
    return out


def _prompt(reasons: list[dict]) -> str | None:
    if not reasons:
        return None
    parts: list[str] = []
    codes = {r["code"] for r in reasons}
    if "ambiguous_negation" in codes:
        item = next(r["detail"] for r in reasons if r["code"] == "ambiguous_negation")
        parts.append(f"I was not sure whether you meant that you do NOT have this: \"{item.split(' (')[0]}\". Can you say clearly whether you have it?")
    if "unmatched_phrase" in codes:
        item = next(r["detail"] for r in reasons if r["code"] == "unmatched_phrase")
        parts.append(f"I did not recognise \"{item}\". Can you describe it in other words?")
    if "vague_complaint" in codes:
        parts.append("Can you tell me more about what you are feeling and when it started?")
    if "intent_unclear" in codes and not parts:
        parts.append("I could not tell what you would like. You can describe symptoms, ask a health question, or ask me to find a hospital.")
    return " ".join(parts[:2]) or None


__all__ = ["process_user_message", "message_for_emergency_engine"]
