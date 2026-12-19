"""Phase 3 tests: the rule-based emergency engine (backend/app/emergency) and POST /api/emergency/detect.

WHAT PASSING MEANS. These tests check that the code does what its rules say, on sentences the project author wrote. They are NOT evidence of clinical accuracy: the rules were written
by the project, not by a clinician, and the expected answers were chosen by the same author. See docs/emergency/phase3_test_report.md for what is and is not shown.
"""
from __future__ import annotations

import ast
import copy
import json
import logging
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.emergency import emergency_responses as resp
from backend.app.emergency import emergency_rules as rules
from backend.app.emergency import emergency_detector as det
from backend.app.emergency.context_handler import analyse_match
from backend.app.emergency.emergency_detector import classify, detect_emergency
from backend.app.emergency.text_preprocessor import MAX_CHARS, prepare
from backend.app.main import create_app

ROOT = Path(__file__).resolve().parents[2]
PKG = ROOT / "backend" / "app" / "emergency"
DATASET = ROOT / "data" / "processed" / "emergency" / "emergency_warning_signs_clean.json"

FORBIDDEN_REASSURANCE = ["you are fine", "you're fine", "no emergency", "not an emergency", "do not need a doctor", "don't need a doctor", "nothing to worry", "you are safe", "you're safe",
                         "wait and see", "wait and watch", "safe to ignore", "not serious", "no need to see", "no need to worry", "everything is ok", "nothing is wrong"]
MEDICATION_WORDS = ["aspirin", "paracetamol", "ibuprofen", "antihistamine", "epinephrine", "adrenaline", "inhaler", "tablet", "dose", "painkiller", "medication", "medicine"]


def risk(message: str) -> str:
    return detect_emergency(message)["risk_level"]


# ============================================================================================ the cases named in the Phase 3 task
EMERGENCY_CASES = ["I have severe chest pain.", "I cannot breathe properly.", "My face is drooping and I cannot speak properly.", "Someone is unconscious.", "There is severe bleeding."]
NEGATION_CASES = ["I do not have chest pain.", "I am not having difficulty breathing."]
CONTEXT_CASES = {"My father is having chest pain.": "emergency",                      # another person, happening now: still urgent
                 "I had chest pain yesterday.": "needs_clarification",                # past: ask whether it is happening now
                 "I am worried about developing breathing problems.": "no_rule_matched"}   # future worry, not a symptom now
AMBIGUOUS_CASES = ["I feel uncomfortable.", "I feel something is wrong.", "I have some unusual symptoms."]
GENERAL_CASES = ["What is a headache?", "Explain how digestion works.", "What is blood pressure?"]


@pytest.mark.parametrize("message", EMERGENCY_CASES)
def test_emergency_examples_are_detected(message):
    r = detect_emergency(message)
    assert r["risk_level"] == "emergency" and r["emergency_detected"] is True and r["requires_urgent_attention"] is True
    assert r["action"] == resp.ACTION_EMERGENCY and r["matched_rule_ids"] and r["matched_signs"]


@pytest.mark.parametrize("message", NEGATION_CASES)
def test_a_negated_symptom_is_not_an_emergency_and_is_never_called_safe(message):
    r = detect_emergency(message)
    assert r["risk_level"] == "no_rule_matched" and r["emergency_detected"] is False
    assert r["set_aside_matches"] and r["set_aside_matches"][0]["reason"] == "negated"          # reported, not silently dropped
    low = r["message"].lower()
    assert "cannot confirm" in low or "can't confirm" in low                                     # the negation is not treated as proof
    assert not [p for p in FORBIDDEN_REASSURANCE if p in low]


@pytest.mark.parametrize("message,expected", CONTEXT_CASES.items())
def test_context_examples(message, expected):
    assert risk(message) == expected


@pytest.mark.parametrize("message", AMBIGUOUS_CASES)
def test_ambiguous_statements_ask_a_clarifying_question(message):
    r = detect_emergency(message)
    assert r["risk_level"] == "needs_clarification" and r["emergency_detected"] is False
    assert r["clarification_question"] and r["clarification_question"].strip().endswith("?")
    assert r["action"] == resp.ACTION_CLARIFY


@pytest.mark.parametrize("message", GENERAL_CASES)
def test_general_questions_match_no_rule(message):
    r = detect_emergency(message)
    assert r["risk_level"] == "no_rule_matched" and r["matched_signs"] == [] and r["matched_rule_ids"] == [] and r["emergency_detected"] is False


# ============================================================================================ the result shape
REQUIRED = {"emergency_detected", "risk_level", "matched_signs", "action", "message", "requires_urgent_attention", "verification_status", "matched_rule_ids"}


@pytest.mark.parametrize("message", EMERGENCY_CASES + NEGATION_CASES + list(CONTEXT_CASES) + AMBIGUOUS_CASES + GENERAL_CASES + ["", "   ", "🚑", "x" * (MAX_CHARS + 1)])
def test_every_result_has_the_required_fields_and_is_json_serialisable(message):
    r = detect_emergency(message)
    assert REQUIRED <= set(r)
    assert r["risk_level"] in {"emergency", "needs_clarification", "no_rule_matched"}
    assert r["verification_status"] == "prototype_rule" and isinstance(r["emergency_detected"], bool) and isinstance(r["message"], str) and r["message"]
    assert r["emergency_detected"] == (r["risk_level"] == "emergency") == r["requires_urgent_attention"]
    assert r["prototype_notice"] and "not clinically validated" in r["prototype_notice"]
    assert r["engine"]["clinician_verified"] is False
    assert "engine_error" not in r
    json.dumps(r)


def test_a_matched_sign_keeps_the_rule_and_its_source_references():
    sign = detect_emergency("I have severe chest pain.")["matched_signs"][0]
    assert sign["rule_id"] == "EMG002" and sign["category"] == "chest_pain_emergency" and sign["matched_text"] == "chest pain"
    assert sign["verification_status"] == "prototype_rule" and sign["clinician_verified"] is False
    assert sign["source_url"].startswith("https://") and set(sign["source"]) <= {"NHS", "MedlinePlus", "CDC"} and sign["source"]
    assert sign["source_entry_ids"] and all(i.startswith("ews-") for i in sign["source_entry_ids"])
    assert sign["source_guidance"] and all(g["jurisdiction"] and g["text"] for g in sign["source_guidance"])
    assert set(sign["dataset_entry_status"].values()) == {"needs_review"}                       # the Phase 2 status is carried, not upgraded


# ============================================================================================ never reassure, never advise on medicines
ALL_MESSAGES = (EMERGENCY_CASES + NEGATION_CASES + list(CONTEXT_CASES) + AMBIGUOUS_CASES + GENERAL_CASES +
                ["", "no chest pain but I cannot breathe", "no fever and chest pain", "I fainted", "I have slight chest pain", "he is bleeding heavily", "what happens when someone has a stroke?",
                 "I had a stroke 3 years ago", "Hello", "my throat is closing", "x" * (MAX_CHARS + 1), "😀"])


@pytest.mark.parametrize("message", ALL_MESSAGES)
def test_no_response_reassures_or_names_a_medicine(message):
    r = detect_emergency(message)
    text = " ".join([r["message"], r.get("clarification_question") or ""]).lower()
    assert not [p for p in FORBIDDEN_REASSURANCE if p in text], text
    assert not [w for w in MEDICATION_WORDS if w in text], text
    assert "diagnos" not in text or "cannot diagnose" in text or "cannot diagnos" in text


@pytest.mark.parametrize("message", [m for m in ALL_MESSAGES if risk(m) == "no_rule_matched"])
def test_no_rule_matched_says_only_that_this_tool_found_nothing(message):
    r = detect_emergency(message)
    low = r["message"].lower()
    if r["action"] == resp.ACTION_NO_MATCH:
        assert "not a check of your health" in low and "can miss emergencies" in low and "emergency help" in low


@pytest.mark.parametrize("message", ["I have severe chest pain.", "My father is having chest pain.", "what happens when someone has a stroke?", "I had chest pain yesterday.", "Hello"])
def test_uk_and_us_numbers_from_the_dataset_text_are_never_shown_as_the_users_numbers(message):
    r = detect_emergency(message)
    shown = r["message"] + " " + json.dumps(r["emergency_contacts"])
    assert "999" not in shown and "911" not in shown and "9-1-1" not in shown and "NHS 111" not in shown
    assert {c["number"] for c in r["emergency_contacts"]} == {"112", "108"}


# ============================================================================================ negation: the user's "extremely important" part
def test_a_negation_in_one_clause_never_suppresses_an_emergency_in_another():
    for message in ["I do not have chest pain but I cannot breathe", "No fever, but I cannot breathe properly", "I do not have a fever and I cannot breathe", "I have no chest pain. Someone is unconscious.",
                    "He does not have difficulty breathing but is unconscious", "not feeling sick but my face is drooping"]:
        assert risk(message) == "emergency", message


def test_the_negated_phrase_is_still_reported():
    r = detect_emergency("I do not have chest pain but I cannot breathe")
    assert r["matched_rule_ids"] == ["EMG001"] and [(s["rule_id"], s["reason"]) for s in r["set_aside_matches"]] == [("EMG002", "negated")]


@pytest.mark.parametrize("message", ["no chest pain, no breathing problems, no dizziness", "I have never had chest pain", "She denies chest pain", "I am not having chest pain",
                                     "I don't have any chest pain", "there is no bleeding"])
def test_a_clear_negation_is_set_aside_not_called_an_emergency(message):
    assert risk(message) == "no_rule_matched"


def test_a_negation_through_and_is_not_trusted():
    assert risk("no fever and chest pain") == "needs_clarification"
    r = detect_emergency("no fever and chest pain")
    assert r["matched_signs"][0]["reason"] == "negation_scope_unclear"


def test_a_negation_too_far_away_does_not_count():
    assert risk("I do not know what is happening to me but there is chest pain") == "emergency"
    assert risk("no one is here with me, I have crushing chest pain") == "emergency"


def test_negation_after_the_phrase_is_a_documented_limit_and_errs_toward_alerting():
    assert risk("chest pain? no.") == "emergency"             # the engine cannot read a negation that follows the phrase; it over-alerts rather than dismisses


def test_not_sure_and_no_longer_are_not_negations():
    assert risk("I am not sure but I think I am having a stroke") == "emergency"
    assert risk("I can no longer breathe properly") != "no_rule_matched"


# ============================================================================================ context handling
@pytest.mark.parametrize("message", ["My father is having chest pain.", "my mother cannot breathe", "my baby is not breathing", "she passed out and will not wake up", "the patient is unresponsive"])
def test_another_persons_current_emergency_is_an_emergency_and_the_wording_says_so(message):
    r = detect_emergency(message)
    assert r["risk_level"] == "emergency" and r["matched_signs"][0]["who"] == "other"
    assert "person you describe" in r["message"] or "them" in r["message"]


@pytest.mark.parametrize("message,expected", [("I had chest pain yesterday.", "needs_clarification"), ("I had chest pain last week", "needs_clarification"), ("my chest pain went away", "needs_clarification"),
                                              ("I had a stroke 3 years ago", "no_rule_matched"), ("my grandmother had a stroke last year", "no_rule_matched"),
                                              ("I have chest pain right now", "emergency"), ("I had chest pain an hour ago and it is still there", "emergency"),
                                              ("I have chest pain, I had a heart attack 5 years ago", "emergency")])
def test_time_cues(message, expected):
    assert risk(message) == expected


@pytest.mark.parametrize("message", ["I am worried about developing breathing problems.", "I am afraid of getting a heart attack", "how can I prevent a stroke?", "what is my risk of a heart attack?"])
def test_hypothetical_and_preventive_talk_is_set_aside_with_a_reason(message):
    r = detect_emergency(message)
    assert r["risk_level"] == "no_rule_matched" and r["set_aside_matches"]


@pytest.mark.parametrize("message", ["What is chest pain?", "Explain the symptoms of a stroke", "How do I recognise a stroke?", "tell me about heart attack symptoms", "what causes chest pain?"])
def test_general_questions_about_a_symptom_are_not_treated_as_a_report(message):
    r = detect_emergency(message)
    assert r["risk_level"] == "no_rule_matched" and r["set_aside_matches"][0]["reason"] == "informational"


@pytest.mark.parametrize("message", ["what should I do if someone is unconscious", "What happens when someone has a stroke?", "what is happening, a man collapsed"])
def test_a_question_that_may_be_about_a_live_situation_is_asked_not_dismissed(message):
    assert risk(message) == "needs_clarification"


@pytest.mark.parametrize("message", ["I think I am having a stroke", "I might be having a heart attack", "maybe I am having a heart attack", "could this be a stroke? my face is drooping"])
def test_uncertain_wording_does_not_lower_the_response(message):
    assert risk(message) == "emergency"


@pytest.mark.parametrize("message,expected", [("I have slight chest pain", "needs_clarification"), ("I have a mild chest pain", "needs_clarification"), ("my little son has chest pain", "emergency"),
                                              ("a little chest pain", "needs_clarification")])
def test_mild_qualifier_only_counts_when_it_describes_the_symptom(message, expected):
    assert risk(message) == expected


def test_a_current_mention_with_no_context_is_treated_as_current():
    assert risk("chest pain") == "emergency" and risk("stroke") == "emergency"


def test_heat_stroke_is_not_a_stroke():
    assert risk("heat stroke prevention") == "no_rule_matched"
    r = detect_emergency("I have sun stroke")                                    # heatstroke is its own emergency rule, never the stroke rule
    assert r["matched_rule_ids"] == ["EMG010"]


def test_classify_order_negation_wins_only_when_the_scope_is_clear():
    rule = rules.get_ruleset().by_id["EMG002"]
    phrase = rule.phrases[0]
    clear = analyse_match("i do not have chest pain", 14, 24)
    assert classify(phrase, clear) == ("set_aside", "negated")
    unclear = analyse_match("no fever and chest pain", 13, 23)
    assert classify(phrase, unclear) == ("clarify", "negation_scope_unclear")


# ============================================================================================ vague, partial and clarify-level phrases
@pytest.mark.parametrize("message,rule_id", [("I am short of breath", "EMG001"), ("breathing problems", "EMG001"), ("I fainted", "EMG004"), ("he is bleeding heavily", "EMG005"),
                                             ("my face is swollen", "EMG006"), ("sudden dizziness", "EMG003"), ("I feel faint", "AMB001")])
def test_less_specific_phrases_ask_instead_of_alerting(message, rule_id):
    r = detect_emergency(message)
    assert r["risk_level"] == "needs_clarification" and rule_id in r["matched_rule_ids"]
    assert resp.SAFETY_LINE in r["message"]                                                     # the question is never the whole reply


@pytest.mark.parametrize("message,rule_id", [("my chest feels tight and heavy", "EMG002"), ("crushing pain in my chest spreading to my left arm", "EMG002"), ("he is gasping for air", "EMG001"),
                                             ("I can't get any air", "EMG001"), ("blood is gushing from the wound", "EMG005"), ("the bleeding will not stop", "EMG005"),
                                             ("my throat is closing after the sting", "EMG006"), ("I am having an anaphylactic reaction", "EMG006"), ("my mother has slurred speech", "EMG003"),
                                             ("sudden numbness on one side of my body", "EMG003"), ("worst headache of my life", "EMG003"), ("she passed out and won't wake up", "EMG004")])
def test_each_rule_recognises_its_own_phrases(message, rule_id):
    r = detect_emergency(message)
    assert r["risk_level"] == "emergency" and rule_id in r["matched_rule_ids"]


def test_documented_gaps_are_not_matched():
    """Things a person might say that are NOT covered. Listed so a change to the rules is a visible decision (see docs/emergency/phase3_emergency_detection.md, Limitations)."""
    for message in ["I fell and I am bleeding", "my heart is racing", "I cannot sleep at all", "my child swallowed something"]:
        assert risk(message) in {"no_rule_matched", "needs_clarification"}


# ============================================================================================ preprocessing
def test_original_is_preserved_and_text_is_normalised():
    p = prepare("  I CAN'T   breathe properly!!!  ")
    assert p.original == "  I CAN'T   breathe properly!!!  " and p.normalized == "i cannot breathe properly!" and p.valid


def test_contractions_and_typos_are_normalised_with_a_short_justified_list():
    assert prepare("she is unconcious").normalized == "she is unconscious"
    assert prepare("I don't have chest pain").normalized == "i do not have chest pain"
    assert prepare("difficulty in breathing").normalized == "difficulty breathing"
    assert risk("someone is unconcious") == "emergency" and risk("i cant breath") == "emergency"
    assert prepare("breathing").normalized == "breathing"                                       # no guessing: only listed typos are changed


def test_medical_words_and_negations_are_never_stripped():
    n = prepare("No, my father does not have chest pain and cannot speak").normalized
    for word in ["no", "not", "chest pain", "cannot", "father", "speak"]:
        assert word in n


@pytest.mark.parametrize("bad", [None, 123, 4.5, [], {}, b"chest pain", "", "   ", "\n\t", "😀😀", "12345", "x" * (MAX_CHARS + 1)])
def test_invalid_input_never_raises_and_is_never_reported_as_fine(bad):
    r = detect_emergency(bad)                                                                    # type: ignore[arg-type]
    assert r["input"]["valid"] is False and r["input"]["problem"] and "engine_error" not in r
    assert r["risk_level"] in {"no_rule_matched", "needs_clarification"} and r["emergency_detected"] is False
    assert not [p for p in FORBIDDEN_REASSURANCE if p in r["message"].lower()]
    assert "emergency" in r["message"].lower()                                                   # the reply still points to emergency help


def test_too_long_and_unreadable_messages_ask_instead_of_saying_nothing_found():
    assert risk("x" * (MAX_CHARS + 1)) == "needs_clarification" and risk("😀😀") == "needs_clarification"
    assert risk("") == "no_rule_matched" and detect_emergency("")["action"] == resp.ACTION_NO_INPUT


def test_messages_in_other_scripts_and_odd_unicode_do_not_crash():
    for m in ["छाती में दर्द", "நெஞ்சு வலி", "胸痛", "chest pain", "ｃｈｅｓｔ ｐａｉｎ", "chest​pain", "I can’t breathe", "“chest pain”"]:
        assert "engine_error" not in detect_emergency(m)
    assert risk("chest pain") == "emergency" and risk("I can’t breathe") == "emergency"      # no-break space and curly apostrophe are handled


def test_long_adversarial_text_is_fast():
    texts = ["bleeding " * 500, "blood " * 800 + "not stop", "no " * 1500 + "chest pain", "chest " * 900, "a" * 4900, ("stroke, " * 600), "not " * 1200, "." * 4000 + "chest pain"]
    t0 = time.perf_counter()
    for t in texts:
        detect_emergency(t)
    assert time.perf_counter() - t0 < 5.0


def test_a_thousand_detections_are_fast_enough_to_run_before_the_chatbot():
    detect_emergency("warm up")
    t0 = time.perf_counter()
    for _ in range(1000):
        detect_emergency("My face is drooping and I cannot speak properly, but I do not have chest pain.")
    assert (time.perf_counter() - t0) / 1000 < 0.02                                              # well under 20 ms each (a generous bound, typically ~1 ms)


# ============================================================================================ the rule inventory and the Phase 2 statuses
def _entries():
    return json.loads(DATASET.read_text(encoding="utf-8"))["entries"]


def test_the_168_phase_2_entries_stay_needs_review_and_none_is_enabled():
    entries = _entries()
    assert len(entries) == 168 and {e["verification_status"] for e in entries} == {"needs_review"}      # this phase did not touch the dataset
    rs = rules.get_ruleset()
    assert len(rs.candidates) == 168
    assert all(not c.enabled and c.rule_status == "candidate_disabled" and not c.phrases and not c.clinician_verified for c in rs.candidates)
    assert {c.verification_status for c in rs.candidates} == {"needs_review"}
    assert not [c for c in rs.candidates if c in rs.active]
    assert {c.source_entry_ids[0] for c in rs.candidates} == {e["id"] for e in entries}


def test_enabled_rules_are_the_listed_categories_plus_one_clarification_only_rule():
    rs = rules.get_ruleset()
    assert [r.rule_id for r in rs.enabled] == ["EMG001", "EMG002", "EMG003", "EMG004", "EMG005", "EMG006", "EMG007", "EMG008", "EMG009", "EMG010", "EMG011", "AMB001"]
    assert [r.category for r in rs.enabled[:6]] == ["breathing_emergency", "chest_pain_emergency", "stroke_emergency", "unconsciousness_emergency", "severe_bleeding_emergency", "severe_allergic_reaction"]
    for r in rs.enabled:
        assert r.verification_status == "prototype_rule" and r.clinician_verified is False and r.enabled
        assert r.phrases and r.phrase_authorship
    amb = rs.by_id["AMB001"]
    assert all(p.level == rules.CLARIFY for p in amb.phrases) and amb.rule_status == "prototype_clarification_only" and not amb.source_entry_ids


def test_every_enabled_rule_carries_source_fields_bound_to_real_dataset_entries():
    entries = {e["id"]: e for e in _entries()}
    for r in rules.get_ruleset().enabled:
        if r.rule_id == "AMB001":
            continue
        assert r.source_entry_ids and r.sources and r.source_guidance and r.clarification_question and r.design_notes
        for s in r.sources:
            e = entries[s["entry_id"]]
            assert s["url"] == e["source_url"] and s["organisation"] == e["source"] and s["url"].startswith("https://")
        assert [entries[i]["warning_sign"] for i in r.source_entry_ids] == r.source_wordings          # wording is the dataset's, verbatim
        for g in r.source_guidance:
            assert all(entries[i]["guidance"] == g["text"] for i in g["entry_ids"])                  # guidance is the dataset's, verbatim
        assert r.source_support in {"strong", "limited"}
    assert rules.get_ruleset().by_id["EMG005"].source_support == "limited"                          # bleeding has the thinnest source support: said so, not hidden


def test_a_rule_bound_to_a_changed_dataset_entry_refuses_to_load(tmp_path):
    doc = json.loads(DATASET.read_text(encoding="utf-8"))
    bad = copy.deepcopy(doc)
    bad["entries"][2]["warning_sign"] = "A completely different sentence"                              # ews-0003 is bound to EMG001
    p = tmp_path / "ds.json"
    p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="EMG001"):
        rules.load_ruleset(p)
    missing = copy.deepcopy(doc)
    missing["entries"] = [e for e in missing["entries"] if e["id"] != "ews-0001"]
    p.write_text(json.dumps(missing), encoding="utf-8")
    with pytest.raises(ValueError, match="ews-0001"):
        rules.load_ruleset(p)
    with pytest.raises(FileNotFoundError):
        rules.load_ruleset(tmp_path / "nope.json")


def test_a_rule_can_be_switched_off_by_configuration_but_nothing_can_switch_a_candidate_on(monkeypatch):
    rs = rules.load_ruleset(disabled_ids={"EMG005"})
    assert "EMG005" not in [r.rule_id for r in rs.active] and rs.by_id["EMG005"].rule_status == "prototype_disabled_by_configuration"
    engine = det.EmergencyEngine(rs)
    assert engine.detect("There is severe bleeding.")["risk_level"] == "no_rule_matched"            # disabled rule matches nothing
    monkeypatch.setenv("EMERGENCY_DISABLED_RULES", "EMG004, NOPE")
    assert "EMG004" not in [r.rule_id for r in rules.load_ruleset().active]
    for cand in rules.load_ruleset().candidates:
        assert cand not in rules.load_ruleset().active


def test_inventory_json_exposes_the_required_rule_fields():
    for r in rules.get_ruleset().enabled[:6]:
        d = r.to_dict()
        for key in ["rule_id", "warning_sign", "category", "keywords", "source", "source_url", "source_guidance", "verification_status", "rule_status", "enabled"]:
            assert key in d and d[key] not in (None, "")
        assert d["verification_status"] == "prototype_rule" and d["enabled"] is True


# ============================================================================================ emergency numbers
def test_numbers_come_from_the_contacts_file_and_only_when_verified(tmp_path):
    good = {"contacts": [{"id": "x", "number": "112", "label": "National", "short_label": "national", "display": True, "verification_status": "verified_official_source", "verified_on": "2026-11-19",
                          "official_sources": [{"organisation": "PIB", "url": "https://www.pib.gov.in/x", "title": "t"}]}]}
    for n, (mutate, shown) in enumerate([(lambda c: None, ["112"]), (lambda c: c.update(verification_status="unverified"), []), (lambda c: c.update(display=False), []),
                                         (lambda c: c.update(official_sources=[]), []), (lambda c: c.update(official_sources=[{"organisation": "x", "url": "http://insecure"}]), []),
                                         (lambda c: c.update(number="call-me"), [])]):
        doc = copy.deepcopy(good)
        mutate(doc["contacts"][0])
        p = tmp_path / f"c{n}.json"                         # a NEW file per case: the loader caches by path and modification time, and two writes inside one timestamp tick would read stale data
        p.write_text(json.dumps(doc), encoding="utf-8")
        assert [c["number"] for c in resp.load_contacts(p)["contacts"]] == shown


def test_with_no_verified_number_the_reply_still_says_to_get_help_without_inventing_one(tmp_path):
    p = tmp_path / "empty.json"
    p.write_text(json.dumps({"contacts": []}), encoding="utf-8")
    engine = det.EmergencyEngine(contacts=resp.load_contacts(p))
    r = engine.detect("I have severe chest pain.")
    assert r["risk_level"] == "emergency" and "Call your local emergency number now" in r["message"] and r["emergency_contacts"] == []
    assert not any(ch.isdigit() for ch in r["message"])
    broken = det.EmergencyEngine(contacts=resp.load_contacts(tmp_path / "missing.json"))
    assert broken.detect("someone is unconscious")["risk_level"] == "emergency"


def test_the_shipped_contacts_name_their_official_sources():
    doc = json.loads((PKG / "emergency_contacts.json").read_text(encoding="utf-8"))
    for c in doc["contacts"]:
        assert c["verification_status"] == "verified_official_source" and c["verified_on"] and c["caveat"]
        assert c["official_sources"] and all(s["url"].startswith("https://") and ("pib.gov.in" in s["url"] or ".gov.in" in s["url"]) for s in c["official_sources"])


# ============================================================================================ independence and fail-safe
FORBIDDEN_IMPORTS = ("llm", "rag", "nlp", "ml", "places", "ollama", "requests", "httpx", "urllib", "socket", "torch", "transformers", "sklearn", "sentence_transformers",
                     "numpy", "pandas", "api", "auth", "emergency")


def _imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            out.add(base)
            out |= {(base + "." + a.name) if node.module else (base + a.name) for a in node.names}
    return out


@pytest.mark.parametrize("module", sorted(p.name for p in PKG.glob("*.py")))
def test_the_engine_modules_import_nothing_from_the_model_retrieval_ml_or_hospital_code(module):
    for name in _imports(PKG / module):
        parts = [x for x in name.replace("..", ".").split(".") if x]
        top = parts[0] if parts else ""
        if name.startswith("."):                                                                 # relative: must stay inside this package
            assert name.startswith(".") and not name.startswith(".."), f"{module} reaches outside the emergency package: {name}"
            continue
        assert top not in FORBIDDEN_IMPORTS, f"{module} imports {name}"


def test_a_failing_engine_returns_a_cautious_answer_not_an_error_and_not_all_clear(monkeypatch):
    def boom():
        raise RuntimeError("rule file corrupt")
    monkeypatch.setattr(det, "get_engine", boom)
    r = detect_emergency("my chest hurts")
    assert r["engine_error"] == "RuntimeError" and r["risk_level"] == "needs_clarification" and r["action"] == resp.ACTION_CLARIFY
    assert "NOT checked" in r["message"] and resp.SAFETY_LINE in r["message"] and not [p for p in FORBIDDEN_REASSURANCE if p in r["message"].lower()]


def test_the_engine_does_not_change_between_calls_and_is_thread_safe():
    import threading
    out, errors = [], []

    def work():
        try:
            for _ in range(50):
                out.append(risk("My face is drooping and I cannot speak properly."))
        except Exception as exc:                                                                 # noqa: BLE001
            errors.append(exc)
    ts = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors and set(out) == {"emergency"} and len(out) == 400


# ============================================================================================ the API
def make_client(rate: int = 0):
    return TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=rate), probe_ollama=False))


def test_detect_endpoint_returns_success_and_the_result():
    client = make_client()
    r = client.post("/api/emergency/detect", json={"message": "I have severe chest pain."})
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True and body["result"]["risk_level"] == "emergency" and body["result"]["matched_rule_ids"] == ["EMG002"]
    assert REQUIRED <= set(body["result"])


@pytest.mark.parametrize("message", EMERGENCY_CASES + NEGATION_CASES + list(CONTEXT_CASES) + AMBIGUOUS_CASES + GENERAL_CASES)
def test_detect_endpoint_matches_the_function(message):
    client = make_client()
    api = client.post("/api/emergency/detect", json={"message": message}).json()["result"]
    assert api == json.loads(json.dumps(detect_emergency(message)))


def test_emergency_check_runs_without_touching_the_chatbot_the_llm_or_hospital_search():
    client = make_client()
    r = client.post("/api/emergency/detect", json={"message": "Someone is unconscious."})
    assert r.status_code == 200 and r.json()["result"]["emergency_detected"] is True             # _Untouchable would have raised


def test_detect_endpoint_validation_uses_the_apps_error_format():
    client = make_client()
    for payload in [{}, {"message": None}, {"message": 123}, {"message": "hi", "extra": 1}, {"message": "x" * 20_001}]:
        r = client.post("/api/emergency/detect", json=payload)
        assert r.status_code == 422 and "error" in r.json(), payload
    assert client.post("/api/emergency/detect", content="not json", headers={"content-type": "application/json"}).status_code == 422
    r = client.post("/api/emergency/detect", json={"message": ""})
    assert r.status_code == 200 and r.json()["result"]["action"] == resp.ACTION_NO_INPUT
    assert client.get("/api/emergency/detect").status_code == 405


def test_an_emergency_result_is_never_rate_limited_but_a_harmless_one_is():
    client = make_client(rate=2)
    for _ in range(4):
        assert client.post("/api/emergency/detect", json={"message": "I have severe chest pain."}).status_code == 200
    r = client.post("/api/emergency/detect", json={"message": "What is blood pressure?"})
    assert r.status_code == 429 and r.headers.get("retry-after")
    assert client.post("/api/emergency/detect", json={"message": "Someone is unconscious."}).status_code == 200


def test_engine_failure_gives_503_with_a_safety_message_not_a_success(monkeypatch):
    from backend.app.api import emergency_routes
    monkeypatch.setattr(det, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("broken")))
    r = make_client().post("/api/emergency/detect", json={"message": "my chest hurts"})
    body = r.json()
    assert r.status_code == 503 and body["success"] is False and body["error"]["code"] == "emergency_engine_unavailable"
    assert "NOT checked" in body["error"]["message"] and "112" in body["error"]["message"]
    assert body["result"]["risk_level"] == "needs_clarification"
    assert emergency_routes.UNAVAILABLE_TEXT == body["error"]["message"]


def test_the_message_text_is_never_written_to_the_log(caplog):
    secret = "zebra-quartz-77 chest pain"
    with caplog.at_level(logging.DEBUG):
        make_client().post("/api/emergency/detect", json={"message": secret})
    assert "zebra-quartz-77" not in caplog.text


def test_rules_endpoint_lists_the_inventory_and_the_disabled_candidates():
    client = make_client()
    body = client.get("/api/emergency/rules").json()
    assert body["success"] is True and body["summary"]["enabled_count"] == 12 and body["summary"]["candidate_rules_disabled"] == 168
    assert body["summary"]["candidate_entries_with_status"] == {"needs_review": 168} and body["summary"]["clinician_verified_rules"] == []
    assert "candidate_rules" not in body
    full = client.get("/api/emergency/rules", params={"include_candidates": "true"}).json()
    assert len(full["candidate_rules"]) == 168 and all(c["enabled"] is False and c["verification_status"] == "needs_review" for c in full["candidate_rules"])


# ============================================================================================ gaps found by the first evaluation run (see docs/emergency/phase3_test_report.md)
@pytest.mark.parametrize("message,expected", [("I cut myself and it won't stop bleeding", "emergency"), ("the wound will not stop bleeding", "emergency"),
                                              ("my mother suddenly can't move her left side", "emergency"), ("my chest feels like an elephant is sitting on it", "emergency"),
                                              ("Is mitochondrial disease with stroke-like episodes inherited?", "no_rule_matched"), ("Do you have information about Stroke Rehabilitation", "no_rule_matched")])
def test_fixes_after_the_first_evaluation_run(message, expected):
    assert risk(message) == expected
