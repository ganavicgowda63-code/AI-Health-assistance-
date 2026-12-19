"""Wording and result building for the Phase 3 emergency engine.

Rules this module keeps:
  * it NEVER diagnoses, names a medicine or dose, or gives first-aid steps (those would be medical guidance the project cannot verify);
  * it never says "wait and see", and never says the person is fine, safe, or does not need a doctor: the "no_rule_matched" text says only that THIS tool's small rule list found nothing;
  * the Phase 2 source wording and URL travel with every match (matched_signs[].source_guidance / source_url), unedited. That text may contain UK or US phone numbers; those stay
    inside the labelled source quotation and are never put into `message` or `emergency_contacts`;
  * emergency numbers come from emergency_contacts.json and are shown only when marked verified against an official source there (see load_contacts).
No language-model, retrieval, ML or hospital code is imported.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path

CONTACTS_PATH = Path(__file__).with_name("emergency_contacts.json")
VERIFICATION_STATUS = "prototype_rule"
ENGINE_NAME, ENGINE_VERSION = "healthassist-rule-engine", "phase3-0.1"
GENERIC_FALLBACK = "Call your local emergency number now."

PROTOTYPE_NOTICE = ("Educational prototype using simple word-matching rules. It is not clinically validated, cannot diagnose, and can miss emergencies. "
                    "If you think someone may be in danger, do not wait for this tool: get emergency help.")

ACTION_EMERGENCY = "seek_emergency_help_now"
ACTION_CLARIFY = "ask_clarifying_question"
ACTION_NO_MATCH = "no_emergency_rule_matched"
ACTION_NO_INPUT = "no_message_to_check"

LEVEL_EMERGENCY, LEVEL_CLARIFY, LEVEL_NONE = "emergency", "needs_clarification", "no_rule_matched"


# ------------------------------------------------------------------------------------------------------ contacts
@lru_cache(maxsize=8)
def _read_contacts(path_str: str, mtime_ns: int) -> dict:
    """Cached per (path, modification time): editing emergency_contacts.json takes effect on the next request, with no restart."""
    p = Path(path_str)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("not an object")
    except (OSError, ValueError) as exc:
        return {"contacts": [], "fallback_text": GENERIC_FALLBACK, "problem": f"contacts file unusable ({type(exc).__name__}); no number is shown"}
    shown, held_back = [], []
    for c in doc.get("contacts", []):
        number = str(c.get("number", ""))
        sources = [s for s in c.get("official_sources", []) if str(s.get("url", "")).startswith("https://") and s.get("organisation")]
        if c.get("display") is True and c.get("verification_status") == "verified_official_source" and re.fullmatch(r"\d{2,5}", number) and sources:
            shown.append({"number": number, "label": c.get("label", ""), "short_label": c.get("short_label") or c.get("label", ""), "verified_on": c.get("verified_on"),
                          "verification_status": "verified_official_source", "official_source_urls": [s["url"] for s in sources], "caveat": c.get("caveat", "")})
        else:
            held_back.append(c.get("id") or number)          # not displayed: unverified, switched off, or no official source
    crisis = [{"number": str(c.get("number", "")), "label": c.get("label", ""), "short_label": c.get("short_label", ""), "verified_on": c.get("verified_on"), "verification_status": c.get("verification_status"),
               "official_source_urls": [s["url"] for s in c.get("official_sources", []) if str(s.get("url", "")).startswith("https://")], "caveat": c.get("caveat", "")}
              for c in doc.get("crisis_contacts", []) if c.get("display") is True and c.get("verification_status") == "verified_official_source" and re.fullmatch(r"\d{4,5}", str(c.get("number", "")))]
    return {"crisis_contacts": crisis, "contacts": shown, "held_back": held_back, "region": doc.get("region"), "last_checked": doc.get("last_checked"), "fallback_text": doc.get("fallback_text") or GENERIC_FALLBACK, "problem": ""}


def load_contacts(path: Path | str | None = None) -> dict:
    p = Path(path or os.getenv("EMERGENCY_CONTACTS_PATH") or CONTACTS_PATH)
    try:
        mtime = p.stat().st_mtime_ns
    except OSError:
        mtime = -1                                          # missing file: _read_contacts returns the safe 'no number shown' answer
    return _read_contacts(str(p), mtime)


def contact_phrase(contacts: dict) -> str:
    """'112 (national emergency number) or 108 (ambulance, ...)', or the generic fallback when nothing is verified."""
    items = [f"{c['number']} ({c['short_label']})" for c in contacts.get("contacts", [])]
    if not items:
        return contacts.get("fallback_text", GENERIC_FALLBACK).rstrip(".")
    return " or ".join(items)


def _call_line(contacts: dict) -> str:
    if contacts.get("contacts"):
        return f"Call {contact_phrase(contacts)}."
    return contacts.get("fallback_text", GENERIC_FALLBACK)


# ------------------------------------------------------------------------------------------------------ wording
SAFETY_LINE = ("If it is happening right now, or if there is any trouble breathing, chest pain or pressure, sudden weakness, confusion or trouble speaking, loss of consciousness, "
               "severe bleeding, or swelling of the throat or tongue, get emergency help now.")

SET_ASIDE_NOTE = {
    "negated": "You said you do not have {sign}, so I did not treat it as a warning sign. I cannot confirm that from text alone, so if it changes or you are worried, get help.",
    "hypothetical": "Your message talks about a possible future problem ({sign}), not one happening now.",
    "informational": "Your message looks like a general question about {sign}, not a description of a problem happening now.",
    "remote_past": "You mention {sign} from a long time ago, which I did not treat as a warning sign for now.",
}
CLARIFY_TEXT = {
    "past_event": "You describe {sign} as something that may have already happened. Is it happening now, or has it come back?",
    "negation_scope_unclear": "I could not tell from the wording whether you meant that you do NOT have {sign}. Can you say plainly whether it is happening?",
    "asks_what_to_do": "Is someone in this situation right now?",
    "mild_qualifier": "You describe {sign} as mild, but I cannot judge how serious something is from text. Is it happening right now, and is it getting worse?",
    "less_specific_phrase": None,            # the rule's own question is used
    "denied": None,
}
GENERIC_CLARIFY = "Can you tell me more about what is happening and when it started?"


def _signs_text(findings) -> str:
    seen, out = set(), []
    for f in findings:
        if f.rule.warning_sign not in seen:
            seen.add(f.rule.warning_sign)
            out.append(f.rule.warning_sign.lower())
    return "; ".join(out)


def sign_dict(f) -> dict:
    r, ctx = f.rule, f.context
    return {"rule_id": r.rule_id, "category": r.category, "warning_sign": r.warning_sign, "matched_phrase": f.phrase.text, "matched_text": f.matched_text, "phrase_level": f.phrase.level,
            "decision": f.disposition, "reason": f.reason, "who": ctx.experiencer, "timing": ctx.temporality, "context_notes": list(ctx.notes),
            "source": sorted({s["organisation"] for s in r.sources}), "source_url": r.primary_source.get("url", ""), "source_urls": sorted({s["url"] for s in r.sources}),
            "source_entry_ids": list(r.source_entry_ids), "source_guidance": r.source_guidance, "source_support": r.source_support,
            "verification_status": VERIFICATION_STATUS, "dataset_entry_status": r.entry_statuses, "clinician_verified": False}


def _dedupe(findings):
    seen, out = set(), []
    for f in findings:
        key = (f.rule.rule_id, f.phrase.text, f.disposition, f.reason)
        if key not in seen:
            seen.add(key)
            out.append(f)
    return out


SELF_HARM = "self_harm_crisis"


def crisis_message(about_other: bool, contacts: dict) -> str:
    line = contacts.get("crisis_contacts") or []
    talk = f"Call {line[0]['number']} ({line[0]['short_label']}) to talk to a counsellor now. " if line else ""
    if about_other:
        return (f"This is serious and help is available now. {talk}If they are in immediate danger, {_call_line(contacts)[0].lower()}{_call_line(contacts)[1:]} "
                "Stay with them and, if you safely can, move away anything they could use to hurt themselves.")
    return (f"I am very sorry you are feeling this way. You deserve help right now. {talk}If you are in immediate danger, {_call_line(contacts)[0].lower()}{_call_line(contacts)[1:]} "
            "If you can, do not stay alone: contact someone you trust and tell them. Move away from anything you could use to hurt yourself.")


def emergency_message(findings, contacts: dict) -> str:
    if any(f.rule.category == SELF_HARM for f in findings):
        other = all(f.context.experiencer == "other" for f in findings)
        rest = [f for f in findings if f.rule.category != SELF_HARM]
        return crisis_message(other, contacts) + (" " + emergency_message(rest, contacts) if rest else "")
    about_other = all(f.context.experiencer == "other" for f in findings)
    sign = _signs_text(findings)
    who = "The person you describe may be having a medical emergency." if about_other else "This may be a medical emergency."
    do = "Get emergency help for them now." if about_other else "Get emergency help now."
    extra = "If you are with them, call now." if about_other else "If you are alone, ask someone nearby to help you call."
    return (f"{who} Your message mentions a warning sign that health organisations list for urgent care: {sign}. {do} {_call_line(contacts)} "
            f"{extra} Do not wait for this chat to continue. This tool cannot diagnose; it only matched wording.")


def clarification_message(findings, contacts: dict) -> tuple[str, str]:
    """(message, the question). The first finding decides the question; the safety line always follows."""
    f = next((x for x in findings if x.rule.category == SELF_HARM), findings[0])
    if f.rule.category == SELF_HARM:
        question = f.rule.clarification_question
        line = contacts.get("crisis_contacts") or []
        talk = f" You can talk to a counsellor on {line[0]['number']} ({line[0]['short_label']})." if line else ""
        return f"{question}{talk} If anyone is in immediate danger, call now. {_call_line(contacts)}", question
    template = CLARIFY_TEXT.get(f.reason)
    sign = f.rule.warning_sign.lower()
    question = template.format(sign=sign) if template else (f.rule.clarification_question or GENERIC_CLARIFY)
    return f"{question} {SAFETY_LINE} {_call_line(contacts)}", question


def no_match_message(set_aside, contacts: dict, problem: str = "") -> str:
    if problem in ("empty", "not_text"):
        return f"No message was received, so nothing was checked. If this is an emergency, get help now. {_call_line(contacts)}"
    note = ""
    if set_aside:
        f = set_aside[0]
        tpl = SET_ASIDE_NOTE.get(f.reason)
        if tpl:
            note = tpl.format(sign=f.rule.warning_sign.lower()) + " "
    found = "Nothing else from this tool's small rule list was found" if note else "No warning sign from this tool's small rule list was found"
    return (f"{note}{found} in your message. This is not a check of your health: the tool looks for a few phrases only and can "
            f"miss emergencies. If you or someone near you seems seriously unwell, get emergency help. {_call_line(contacts)}")


def invalid_input_message(problem: str, contacts: dict) -> str:
    if problem == "too_long":
        return f"That message is too long for this check, so it was not checked. Please send a short description of what is happening. If this is an emergency, get help now. {_call_line(contacts)}"
    return f"I could not find any words to check. Please describe in words what is happening. If this is an emergency, get help now. {_call_line(contacts)}"


# ------------------------------------------------------------------------------------------------------ the result
def build_result(level: str, emergency_f, clarify_f, set_aside_f, prepared, ruleset, contacts: dict) -> dict:
    emergency_f, clarify_f, set_aside_f = _dedupe(emergency_f), _dedupe(clarify_f), _dedupe(set_aside_f)
    question = None
    if level == LEVEL_EMERGENCY:
        shown, message, action = emergency_f, emergency_message(emergency_f, contacts), ACTION_EMERGENCY
    elif level == LEVEL_CLARIFY:
        shown, action = clarify_f, ACTION_CLARIFY
        if clarify_f:
            message, question = clarification_message(clarify_f, contacts)
        else:                                            # invalid but unreadable input: ask for words
            message, question = invalid_input_message(prepared.problem, contacts), "Please describe in words what is happening."
    else:
        shown, message = [], no_match_message(set_aside_f, contacts, prepared.problem if not prepared.valid else "")
        action = ACTION_NO_INPUT if not prepared.valid else ACTION_NO_MATCH
    order = {r.rule_id: i for i, r in enumerate(ruleset.enabled)}
    rule_ids = sorted({f.rule.rule_id for f in shown}, key=lambda x: order.get(x, 99))
    notes: list[str] = []
    for f in shown + set_aside_f:
        for n in f.context.notes:
            if n not in notes:
                notes.append(n)
    return {
        "emergency_detected": level == LEVEL_EMERGENCY,
        "risk_level": level,
        "matched_signs": [sign_dict(f) for f in shown],
        "action": action,
        "message": message,
        "requires_urgent_attention": level == LEVEL_EMERGENCY,
        "verification_status": VERIFICATION_STATUS,
        "matched_rule_ids": rule_ids,
        "clarification_question": question,
        "emergency_contacts": (contacts.get("crisis_contacts", []) if any(f.rule.category == SELF_HARM for f in shown) else []) + contacts.get("contacts", []),
        "crisis": any(f.rule.category == SELF_HARM for f in shown),
        "set_aside_matches": [sign_dict(f) for f in set_aside_f],
        "context_notes": notes,
        "input": {"valid": prepared.valid, "problem": prepared.problem or None, "characters": len(prepared.original), "normalisation_steps": list(prepared.changes)},
        "prototype_notice": PROTOTYPE_NOTICE,
        "engine": {"name": ENGINE_NAME, "version": ENGINE_VERSION, "rules_enabled": [r.rule_id for r in ruleset.enabled if r.enabled], "candidate_rules_disabled": len(ruleset.candidates),
                   "clinician_verified": False, "independent_of": ["language model", "retrieval (RAG)", "machine-learning model", "hospital search"]},
    }
