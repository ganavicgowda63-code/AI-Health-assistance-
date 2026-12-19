"""Phase 5 tests: the NLP pipeline (backend/app/nlp) and POST /api/nlp/process.

WHAT PASSING MEANS. The tests show that the code does what its rules say, that the original text is preserved, that every output is well formed, and that the NLP part cannot change, hide or
override the independent Phase 3 emergency engine. They do NOT show clinical accuracy. See docs/nlp/phase5_nlp_evaluation.md for what the evaluation does and does not measure.
"""
from __future__ import annotations

import ast
import json
import logging
import random
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.api import nlp_routes
from backend.app.core.config import Settings
from backend.app.emergency.emergency_detector import detect_emergency
from backend.app.main import create_app
from backend.app.nlp import vocabulary
from backend.app.nlp.entity_extractor import extract_entities, subject_of
from backend.app.nlp.intent_classifier import INTENTS, classify_intent
from backend.app.nlp.negation_detector import detect_negation, find_cues
from backend.app.nlp.nlp_pipeline import process_user_message as process
from backend.app.nlp.symptom_extractor import extract_symptoms
from backend.app.nlp.text_preprocessing import MAX_CHARS, is_droppable_stopword, lemma_of, message_for_emergency_engine, normalize_text, prepare_message

ROOT = Path(__file__).resolve().parents[2]
NLP_DIR = ROOT / "backend" / "app" / "nlp"


def symptoms(message: str) -> dict:
    return {s["name"]: s["status"] for s in process(message)["symptoms"]}


def names(message: str) -> list[str]:
    return [s["name"] for s in process(message)["symptoms"]]


# ============================================================================================ symptom extraction (the cases named in the task)
@pytest.mark.parametrize("message,expected", [("I have a headache.", {"headache"}), ("I have fever and cough.", {"fever", "cough"}), ("My stomach has been hurting.", {"stomach pain"}),
                                              ("I am experiencing back pain.", {"back pain"}), ("I have a headache and fever.", {"headache", "fever"})])
def test_symptom_extraction_examples(message, expected):
    r = process(message)
    assert r["success"] and {s["name"] for s in r["symptoms"]} == expected and r["intent"] == "symptom_report"


def test_a_symptom_keeps_the_users_own_words_and_offsets():
    msg = "I have SEVERE HEADACHES since yesterday"
    s = process(msg)["symptoms"][0]
    assert s["name"] == "headache" and s["original_phrase"] == "HEADACHES" and msg[s["start"]:s["end"]] == "HEADACHES"


def test_a_pattern_match_says_it_is_a_pattern_and_keeps_the_words():
    s = process("My stomach has been hurting since yesterday")["symptoms"][0]
    assert s["name"] == "stomach pain" and s["match_type"] == "body_part_pattern" and s["exact_wording"] is False
    assert s["original_phrase"] == "stomach has been hurting" and "stomach ache" in s["alternatives"]
    t = process("There is pain in my chest.")["symptoms"][0]
    assert t["name"] == "chest pain" and t["match_type"] == "pain_location_pattern" and t["original_phrase"] == "pain in my chest"
    u = process("My legs are swollen.")["symptoms"][0]
    assert u["name"] == "swollen legs" and u["match_type"] in ("swelling_pattern", "adjective_after_body_part_pattern")
    assert process("I have swelling in my legs")["symptoms"][0]["match_type"] == "swelling_pattern"
    v = process("My eyes are red.")["symptoms"][0]
    assert v["name"] == "red eyes" and v["match_type"] == "adjective_after_body_part_pattern"


def test_different_symptoms_are_never_merged():
    assert names("I have fever and cough.") == ["fever", "cough"]
    assert names("I have joint pain and back pain and neck pain.") == ["joint pain", "back pain", "neck pain"]
    for a, b in [("stomach pain", "stomach ache"), ("belly pain", "abdominal pain"), ("fever", "mild fever")]:
        assert a != b and names(f"I have {a}.") == [a] and names(f"I have {b}.") == [b]


def test_a_multiword_symptom_is_one_match_not_its_parts():
    assert names("I have a sore throat.") == ["sore throat"] and names("I have a runny nose.") == ["runny nose"]
    assert names("I have chest pain") == ["chest pain"]


def test_spelling_variants_plurals_and_derived_forms():
    assert names("I have been vomitting and have diarhea.") == ["vomiting", "diarrhoea"]
    assert names("I have headaches and coughs") == ["headache", "cough"]
    s = process("I feel nauseous")["symptoms"][0]
    assert s["name"] == "nausea" and s["match_type"] == "derived_form"
    assert names("She has a stomachache.") == ["stomach ache"] and names("my head ache is back") == ["headache"]


def test_nothing_is_invented_for_text_with_no_symptom():
    for m in ["What is the capital of France?", "Hello there", "I am going to the market", "The weather is lovely today.", "I need an appointment."]:
        assert process(m)["symptoms"] == [], m


def test_every_returned_symptom_is_a_phase_2_vocabulary_name():
    vocab = vocabulary.get_vocabulary()
    allowed = {e.canonical for e in vocab.symptoms()}
    rnd = random.Random(3)
    words = ["headache", "fever", "pain", "stomach", "my", "i", "have", "no", "not", "and", "cough", "sore", "throat", "back", "hurts", "swollen", "legs", "since", "yesterday", "dizzy", "rash"]
    for _ in range(400):
        msg = " ".join(rnd.choice(words) for _ in range(rnd.randint(1, 9)))
        for s in process(msg)["symptoms"]:
            assert s["name"] in allowed, (msg, s["name"])


def test_conditions_are_reported_separately_and_never_as_symptoms():
    r = process("I think I have diabetes and a headache.")
    assert [s["name"] for s in r["symptoms"]] == ["headache"]
    c = r["conditions_mentioned"][0]
    assert c["name"] == "diabetes" and c["uncertain"] is True and "not assessed" in c["note"]
    assert process("I have malaria.")["symptoms"] == []


def test_vocabulary_comes_from_phase_2_and_excludes_what_is_not_a_symptom():
    v = vocabulary.get_vocabulary()
    assert not v.problems
    s = v.summary()
    assert s["from_catalog"] == 122 and s["from_symptom_labels"] == 105 and s["symptom_entries"] == 208 and s["condition_entries"] > 200
    for excluded in ["extra_marital_contacts", "family_history", "history_of_alcohol_consumption", "receiving_blood_transfusion", "receiving_unsterile_injections", "coma", "toxic_look_typhos",
                     "dischromic_patches", "scurring"]:
        assert excluded in v.excluded and excluded.replace("_", " ") not in v.entries
        assert process(f"I have {excluded.replace('_', ' ')}")["symptoms"] == []
    assert "headache" in v.entries and set(v.entries["headache"].sources) == {"symptom_catalog", "symptom_labels_augmented"}
    assert v.entries["skin rash"].sources == ("symptom_catalog",) and v.entries["sore throat"].sources == ("symptom_labels_augmented",)


def test_every_vocabulary_entry_comes_back_as_itself_affirmed_and_negated():
    for e in vocabulary.get_vocabulary().entries.values():
        r = process(f"I have {e.canonical}.")
        assert e.canonical in [s["name"] for s in r["symptoms"] + r["conditions_mentioned"]], e.canonical
        r = process(f"I do not have {e.canonical}.")
        assert any(i["name"] == e.canonical and i["negated"] for i in r["symptoms"] + r["conditions_mentioned"]), e.canonical


def test_the_synonyms_inside_the_augmented_texts_are_not_used_as_aliases():
    for phrase in ["rhinovirus", "convulsive episode", "syncope", "foggy thinking"]:
        assert process(f"I have {phrase}")["symptoms"] == [], phrase


def test_reading_the_vocabulary_does_not_modify_the_dataset_files():
    paths = [vocabulary.CATALOG, vocabulary.LABEL_FILE, vocabulary.DISEASE_MAP, vocabulary.HOSPITALS]
    before = [p.stat().st_mtime_ns for p in paths]
    vocabulary.get_vocabulary.cache_clear()
    vocabulary.gazetteer.cache_clear()
    vocabulary.get_vocabulary()
    vocabulary.gazetteer()
    assert before == [p.stat().st_mtime_ns for p in paths]


def test_unmatched_and_vague_phrases_are_reported_not_forced():
    r = process("My toe hurts and I have trouble sleeping.")
    assert r["symptoms"] == [] and {u["text"] for u in r["unmatched_phrases"]} >= {"toe hurts", "trouble sleeping"}
    assert r["requires_clarification"] is True and r["clarification_prompt"]
    for m in ["I feel unwell.", "Something is wrong.", "I have some unusual symptoms.", "I'm not feeling well."]:
        r = process(m)
        assert r["symptoms"] == [] and r["unmatched_phrases"][0]["reason"] == "vague_complaint" and r["requires_clarification"] is True, m
    r = process("I am short of breath.")
    assert r["symptoms"] == [] and r["unmatched_phrases"][0]["text"] == "short of breath"            # not silently turned into 'shortness of breath'


def test_hedged_statements_are_flagged_uncertain_and_kept():
    for m in ["Maybe I have a fever.", "I think I have a fever.", "I am not sure if I have a fever.", "It could be a fever."]:
        s = process(m)["symptoms"]
        assert [x["name"] for x in s] == ["fever"] and s[0]["uncertain"] is True and s[0]["status"] == "affirmed", m


# ============================================================================================ negation
@pytest.mark.parametrize("message,expected", [
    ("I do not have a headache.", {"headache": "negated"}), ("I have fever but no cough.", {"fever": "affirmed", "cough": "negated"}), ("I never experienced chest pain.", {"chest pain": "negated"}),
    ("I am without chest pain.", {"chest pain": "negated"}), ("I never experienced fever.", {"fever": "negated"}), ("I have a headache without nausea.", {"headache": "affirmed", "nausea": "negated"}),
    ("No headache, fever or chills.", {"headache": "negated", "fever": "negated", "chills": "negated"}), ("I have no fever, cough and headache.", {"fever": "negated", "cough": "negated", "headache": "negated"}),
    ("Neither fever nor cough.", {"fever": "negated", "cough": "negated"}), ("I do not have a fever or a cough.", {"fever": "negated", "cough": "negated"}),
    ("I do not have a fever and I have a cough.", {"fever": "negated", "cough": "affirmed"}), ("I have fever and I do not have cough.", {"fever": "affirmed", "cough": "negated"}),
    ("He doesn't have a fever but she has a cough.", {"fever": "negated", "cough": "affirmed"}), ("I have a headache. No fever.", {"headache": "affirmed", "fever": "negated"}),
    ("There is no pain in my chest.", {"chest pain": "negated"}), ("Headache is absent.", {"headache": "negated"}),
])
def test_negation_cases(message, expected):
    assert symptoms(message) == expected


def test_negation_is_reported_with_the_cue_and_the_users_words():
    r = process("I do not have a headache.")
    s = r["symptoms"][0]
    assert s["negated"] is True and s["negation"]["cue"] == "not" and s["negation"]["original_phrase"] == "do not have a headache" and s["name"] == "headache"
    assert r["entities"]["negated_symptoms"] == ["headache"]
    s2 = process("I never experienced fever.")["symptoms"][0]
    assert s2["negation"]["original_phrase"] == "never experienced fever"
    s3 = process("I don't have a cough")["symptoms"][0]
    assert s3["negation"]["original_phrase"] == "don't have a cough" and s3["negation"]["cue_original"] == "don't"


def test_a_negation_does_not_reach_across_but_a_sentence_or_a_new_clause():
    assert symptoms("I do not have a fever but I have a cough.") == {"fever": "negated", "cough": "affirmed"}
    assert symptoms("I do not have a fever. I have a cough.") == {"fever": "negated", "cough": "affirmed"}
    assert symptoms("I have no fever and have a cough") == {"fever": "negated", "cough": "affirmed"}
    assert symptoms("I have no fever, I have a cough") == {"fever": "negated", "cough": "affirmed"}


def test_a_bare_and_after_a_negation_is_ambiguous_and_not_treated_as_denied():
    r = process("I have no fever and cough.")
    st = {s["name"]: s for s in r["symptoms"]}
    assert st["fever"]["status"] == "negated" and st["cough"]["status"] == "ambiguous" and st["cough"]["negated"] is False
    assert "bare 'and'" in st["cough"]["negation"]["reason"]
    assert r["requires_clarification"] is True and any(x["code"] == "ambiguous_negation" for x in r["clarification_reasons"]) and "cough" in r["clarification_prompt"]


def test_double_negation_is_ambiguous():
    assert symptoms("I am not without fever.") == {"fever": "ambiguous"}


@pytest.mark.parametrize("message", ["I don't know why I have a headache.", "I am not sure if I have a fever.", "No, I have a headache.", "I can't stop coughing.", "It is not only a headache.",
                                     "I do not want to miss my headache medicine, my headache is bad.", "I do not think I have a fever, maybe a cough."])
def test_things_that_look_like_negations_but_are_not(message):
    assert all(v != "negated" for k, v in symptoms(message).items() if k in ("headache", "fever", "cough")), message


def test_cannot_and_unable_are_not_negations_because_the_inability_is_the_symptom():
    assert symptoms("I cannot sleep and I have a cough.") == {"cough": "affirmed"}
    assert not [c for c in find_cues(prepare_message("I cannot breathe, I am unable to walk"))]


def test_not_bad_does_not_negate_the_symptom_that_follows():
    r = process("It is not bad, just a slight cough.")
    assert r["symptoms"][0]["status"] == "affirmed" and r["entities"]["severity"] == ["slight"]


def test_negation_of_unmatched_phrases_and_conditions():
    r = process("I do not have trouble sleeping.")
    assert r["unmatched_phrases"][0]["negated"] is True and r["requires_clarification"] is False
    c = process("I do not have malaria.")["conditions_mentioned"][0]
    assert c["negated"] is True


def test_negation_detector_works_on_plain_spans():
    p = prepare_message("no pain but fever")
    toks = {t.norm: t.index for t in p.tokens}
    res = detect_negation(p, [(toks["pain"], toks["pain"], "pain"), (toks["fever"], toks["fever"], "fever")])
    assert [(r.label, r.status) for r in res] == [("pain", "negated"), ("fever", "affirmed")]
    assert detect_negation(prepare_message(""), [(0, 0, "x")])[0].status == "affirmed"


# ============================================================================================ duration and severity
def test_duration_and_severity_examples():
    r = process("I have severe headaches since yesterday")
    assert r["entities"]["severity"] == ["severe"] and r["entities"]["duration"] == ["since yesterday"] and r["entities"]["body_parts"] == ["head"] and r["entities"]["age"] is None
    r = process("I have had a mild fever for two days.")
    assert r["entities"]["severity"] == ["mild"] and r["entities"]["duration"] == ["two days"]
    r = process("I have been coughing for one week.")
    assert r["entities"]["duration"] == ["one week"] and [s["name"] for s in r["symptoms"]] == ["cough"]
    r = process("I have severe stomach pain for two days.")
    assert r["entities"] == {"severity": ["severe"], "duration": ["two days"], "body_parts": ["stomach"], "age": None, "location": [], "negated_symptoms": []}


@pytest.mark.parametrize("message,text,value,unit,kind", [
    ("pain for 3 days", "3 days", 3, "day", "length"), ("pain for the past week", "the past week", None, "week", "length"), ("pain for the last 3 days", "the last 3 days", 3, "day", "length"),
    ("pain since last night", "since last night", None, None, "since"), ("pain since monday", "since monday", None, None, "since"), ("pain two days ago", "two days ago", 2, "day", "ago"),
    ("pain for a week", "a week", 1, "week", "length"), ("pain for a few days", "a few days", None, "day", "length"), ("pain all night", "all night", None, None, "span"),
    ("pain for twenty five days", "twenty five days", 25, "day", "length"), ("pain for 2 hours", "2 hours", 2, "hour", "length"),
])
def test_duration_forms(message, text, value, unit, kind):
    d = process(message)["entity_details"]["duration"][0]
    assert d["text"] == text and d["value"] == value and d["unit"] == unit and d["kind"] == kind


def test_a_few_days_is_approximate_and_has_no_value_and_nothing_is_inferred():
    d = process("I have a cough for a few days")["entity_details"]["duration"][0]
    assert d["approximate"] is True and d["value"] is None
    r = process("I have a cough")
    assert r["entities"]["duration"] == [] and r["entities"]["severity"] == [] and r["entities"]["age"] is None and r["entities"]["location"] == []


def test_severity_is_reported_as_written_and_a_denied_severity_is_not_reported():
    assert process("I have unbearable back pain")["entities"]["severity"] == ["unbearable"]
    assert process("I have very severe back pain")["entity_details"]["severity"][0]["original_phrase"] == "very severe"
    assert process("It is not bad")["entities"]["severity"] == [] and process("not severe")["entities"]["severity"] == []
    assert process("Is a headache serious?")["entities"]["severity"] == []                    # a question asks about severity, it does not state one
    r = process("I do not have severe pain")
    assert r["entities"]["severity"] == [] and r["entity_details"]["severity_dropped_inside_negated_phrase"]
    assert process("I have a severe headache but no fever")["entities"]["severity"] == ["severe"]


def test_severity_is_attached_only_to_the_symptom_right_after_it():
    d = process("I have severe stomach pain")["entity_details"]["severity"][0]
    assert d["attached_to"] == "stomach pain"
    assert "attached_to" not in process("My headache is severe")["entity_details"]["severity"][0]


# ============================================================================================ age, body parts, location, sensitive data
def test_age_only_when_explicitly_stated():
    assert process("I am 25 years old and have a headache.")["entities"]["age"] == 25
    assert process("I'm 25 and have a cough")["entities"]["age"] == 25
    assert process("age 34 with back pain")["entities"]["age"] == 34
    assert process("a 40 year old man with chest pain")["entities"]["age"] == 40
    for m in ["I have 25 headaches", "I am 25 minutes away", "I have a cough", "he is 200 years old", "call 112", "my phone number is 9876543210"]:
        assert process(m)["entities"]["age"] is None, m


def test_the_age_of_another_person_is_not_attributed_to_the_user():
    r = process("My 5 year old son has a fever.")
    assert r["entities"]["age"] is None and r["entity_details"]["age"]["value"] == 5 and r["entity_details"]["age"]["refers_to"] == "other"
    assert process("I am 25 and my son is 5 years old")["entities"]["age"] == 25
    r = process("My 6 months old baby has a rash")
    assert r["entities"]["age"] is None and r["entity_details"]["age"]["unit"] == "month" and r["entity_details"]["age"]["value"] == 6


def test_body_parts_from_text_and_from_symptom_names_but_not_other_senses_of_the_word():
    assert process("I have a headache")["entities"]["body_parts"] == ["head"]
    assert process("My back hurts all night")["entities"]["body_parts"] == ["back"]
    assert process("I have a toothache")["entities"]["body_parts"] == ["tooth"]
    for m in ["I came back yesterday", "on the other hand it is fine", "we head to the hospital", "learn it by heart"]:
        assert process(m)["entities"]["body_parts"] == [], m
    d = process("I have a headache")["entity_details"]["body_parts"][0]
    assert d["source"] == "symptom_name"


def test_location_references_only_when_explicit():
    assert process("Find hospitals near me.")["entities"]["location"] == ["near me"]
    r = process("hospitals in Mysore")
    assert r["entities"]["location"] == ["Mysore"] and r["entity_details"]["location"][0]["type"] in ("city", "district")
    assert process("hospital in mysore")["entities"]["location"] == ["mysore"]                  # no capital letter needed: the place list is data
    assert process("hospital near pincode 560001")["entities"]["location"] == ["560001"]
    for m in ["I have a headache", "I live in a house", "Mysore is nice", "my number is 560001"]:
        assert process(m)["entities"]["location"] == [], m


def test_sensitive_data_that_is_not_needed_is_never_extracted():
    r = process("My name is Asha Rao, phone 9876543210, email asha@example.com, I live at 12 Main Street, I am female and a nurse.")
    assert r["entities"] == {"severity": [], "duration": [], "body_parts": [], "age": None, "location": [], "negated_symptoms": []} and r["symptoms"] == []
    blob = json.dumps({k: v for k, v in r.items() if k not in ("original_text", "normalized_text")})
    for secret in ["Asha", "9876543210", "example.com", "Main Street"]:
        assert secret not in blob


def test_subject_of_distinguishes_self_other_and_unspecified():
    p = prepare_message("My father has a headache")
    assert subject_of(p, 4) == "other"
    assert subject_of(prepare_message("I have a headache"), 3) == "self"
    assert subject_of(prepare_message("Headache"), 0) == "unspecified"
    assert process("My father has a headache")["symptoms"][0]["subject"] == "other"


# ============================================================================================ intent classification
@pytest.mark.parametrize("message,intent", [
    ("What is blood pressure?", "medical_question"), ("I am experiencing a headache.", "symptom_report"), ("Find hospitals near me.", "hospital_search"), ("I need an appointment.", "appointment_request"),
    ("Hello, how are you?", "general_conversation"), ("I have fever and cough.", "symptom_report"), ("What causes a fever?", "medical_question"), ("Tell me about diabetes.", "medical_question"),
    ("How is pneumonia treated?", "medical_question"), ("Where is the nearest pharmacy?", "hospital_search"), ("I am looking for a hospital in Mysore.", "hospital_search"),
    ("I want to book an appointment with a doctor.", "appointment_request"), ("I would like to see a cardiologist.", "appointment_request"), ("Call an ambulance.", "emergency_help"),
    ("I need emergency help now.", "emergency_help"), ("This is an emergency.", "emergency_help"), ("Thanks, bye.", "general_conversation"), ("Who are you?", "general_conversation"),
    ("What is the outlook for Hairy Cell Leukemia?", "medical_question"), ("What are the symptoms of malaria?", "medical_question"), ("My stomach has been hurting.", "symptom_report"),
])
def test_intent_cases(message, intent):
    r = process(message)
    assert r["intent"] == intent and r["confidence"] is None and r["intent_details"]["method"] == "rule_based" and r["intent_details"]["evidence"]


def test_a_request_outranks_a_description_and_the_secondary_intents_are_listed():
    r = process("I have a cough, can you find a hospital near me?")
    assert r["intent"] == "hospital_search" and r["intent_details"]["secondary_intents"] == ["symptom_report"] and [s["name"] for s in r["symptoms"]] == ["cough"]
    r = process("Good morning, I have a fever.")
    assert r["intent"] == "symptom_report" and "general_conversation" in r["intent_details"]["secondary_intents"]
    assert process("I have a fever. What should I do?")["intent_details"]["secondary_intents"] == ["medical_question"]


def test_a_symptom_inside_a_question_is_flagged_as_asked_about():
    s = process("What causes a fever?")["symptoms"][0]
    assert s["in_question"] is True
    assert process("I have a fever.")["symptoms"][0]["in_question"] is False


def test_negated_symptoms_are_still_a_symptom_report():
    r = process("I do not have a headache.")
    assert r["intent"] == "symptom_report" and r["symptom_status"] == "only_negated"
    assert process("Maybe I have a fever.")["symptom_status"] == "only_uncertain_or_ambiguous" and process("I have a fever.")["symptom_status"] == "affirmed"


@pytest.mark.parametrize("message", ["What is the capital of France?", "How do I reset my password?", "blah blah xyz", "The weather is lovely today.", "12345", "I think I have diabetes.", "What is an emergency?"])
def test_unrelated_or_unclear_text_is_unknown_and_asks_for_clarification(message):
    r = process(message)
    assert r["intent"] == "unknown" and r["requires_clarification"] is True and r["clarification_prompt"] and any(x["code"] == "intent_unclear" for x in r["clarification_reasons"])


@pytest.mark.parametrize("message,candidates", [("help", {"emergency_help"}), ("I need a doctor.", {"appointment_request", "hospital_search"}), ("doctor", {"appointment_request", "hospital_search"})])
def test_a_weak_cue_is_ambiguous_and_is_not_forced_into_an_intent(message, candidates):
    r = process(message)
    assert r["intent"] == "unknown" and r["intent_details"]["ambiguous"] is True and set(r["intent_details"]["candidates"]) == candidates and r["requires_clarification"] is True


def test_a_question_about_emergencies_is_not_a_request_for_emergency_help():
    for m in ["What is an emergency?", "How do ambulances work?", "What number do I call in an emergency?"]:
        assert process(m)["intent"] != "emergency_help", m


def test_the_intent_is_always_one_of_the_supported_intents():
    rnd = random.Random(9)
    words = "hello help doctor hospital find near me appointment book i have fever cough what is the how are you thanks bye ambulance emergency please call need want see a an pain".split()
    for _ in range(300):
        msg = " ".join(rnd.choice(words) for _ in range(rnd.randint(1, 10))) + rnd.choice(["", "?", "."])
        assert process(msg)["intent"] in INTENTS


# ============================================================================================ preprocessing
def test_original_text_is_preserved_exactly_and_separately_from_normalised_text():
    for msg in ["I have a headache.", "  MY   Stomach's  hurting!!  ", "I can’t breathe", "Dont know if I've a fever", "tab\tand\nnewline", "Mixed CASE and üñíçødé", "I have a headache" * 3]:
        r = process(msg)
        assert r["original_text"] == msg and r["original_text"] is not None
        p = prepare_message(msg)
        assert p.original is msg and p.text == msg
    assert process("  MY   Stomach's  hurting!!  ")["normalized_text"] == "my stomach hurting ! !"


def test_normalisation_lower_cases_spaces_punctuation_and_expands_contractions():
    assert normalize_text("I CAN'T   sleep,   it's bad!!") == "i cannot sleep , it is bad ! !"
    assert normalize_text("I don’t have a fever") == "i do not have a fever"
    assert normalize_text("She hasn't had a cough") == "she has not had a cough"
    assert normalize_text("Im having a headache") == "i am having a headache"
    p = prepare_message("don't")
    assert [t.norm for t in p.tokens] == ["do", "not"] and all((t.start, t.end) == (0, 5) for t in p.tokens) and all(t.expanded for t in p.tokens)
    assert normalize_text("vomitting and diarhea") == "vomiting and diarrhoea"


def test_tokens_keep_character_offsets_into_the_original():
    msg = "My  HEAD hurts, a lot."
    p = prepare_message(msg)
    for t in p.tokens:
        assert msg[t.start:t.end] == t.text
    assert p.span_text(1, 2) == "HEAD hurts" and [t.kind for t in p.tokens][-1] == "punct"
    assert len(p.sentence_bounds()) == 1


def test_lemmatisation_of_symptom_words():
    for w, lem in [("headaches", "headache"), ("hurting", "hurt"), ("coughing", "cough"), ("vomiting", "vomit"), ("legs", "leg"), ("teeth", "tooth"), ("chills", "chill"), ("swollen", "swell"),
                   ("diabetes", "diabetes"), ("bowels", "bowel"), ("aching", "ache"), ("aches", "ache")]:
        assert lemma_of(w) == lem, (w, lemma_of(w))
    assert lemma_of("not") == "not" and lemma_of("is") == "is" and lemma_of("123") == "123"


def test_the_fallback_lemmatiser_is_consistent_when_wordnet_is_not_installed(monkeypatch):
    from backend.app.nlp import text_preprocessing as tp
    monkeypatch.setattr(tp, "_wordnet", lambda: None)
    tp.lemma_of.cache_clear()
    try:
        assert tp.lemmatizer_backend() == "rules"
        assert len({tp.lemma_of(w) for w in ["ache", "aches", "aching"]}) == 1
        assert len({tp.lemma_of(w) for w in ["cough", "coughs", "coughing"]}) == 1
        assert len({tp.lemma_of(w) for w in ["headache", "headaches"]}) == 1
        assert [s["name"] for s in process("I have headaches and I am coughing")["symptoms"]] in (["headache", "cough"],)
    finally:
        tp.lemma_of.cache_clear()


def test_stop_words_are_flagged_selectively_and_negations_are_never_dropped():
    for w in ["no", "not", "never", "without", "neither", "nor", "none", "nothing", "cannot", "in", "behind", "since", "for", "very", "few", "more"]:
        assert not is_droppable_stopword(w), w
    for w in ["the", "a", "i", "my", "is", "have"]:
        assert is_droppable_stopword(w), w
    p = prepare_message("I do not have the headache without any nausea")
    kept = [t.norm for t in p.content_tokens()]
    assert "not" in kept and "without" in kept and "headache" in kept and "the" not in kept
    assert len(p.tokens) == len(prepare_message("I do not have the headache without any nausea").tokens) and "the" in [t.norm for t in p.tokens]         # tokens are never deleted


def test_invalid_input_never_raises_and_is_reported():
    cases = [("", "empty"), ("   ", "empty"), ("\n\t", "empty"), (None, "missing"), (123, "not_text"), (["x"], "not_text"), ({"a": 1}, "not_text"), ("!!!", "no_text_content"), ("😀😀", "no_text_content"),
             ("x" * (MAX_CHARS + 1), "too_long")]
    for bad, code in cases:
        r = process(bad)
        assert r["success"] is False and r["error"]["code"] == code and r["intent"] is None and r["symptoms"] == [] and r["confidence"] is None
        assert r["original_text"] == (bad if isinstance(bad, str) else None)
        assert {"intent", "symptoms", "entities", "requires_clarification", "emergency_note"} <= set(r)


def test_odd_text_does_not_crash_and_is_processed_or_reported():
    rnd = random.Random(5)
    odd = ["".join(rnd.choice("abc ,.;!?'\"-012é中") for _ in range(rnd.randint(1, 200))) for _ in range(200)] + ["छाती में दर्द", "胸痛", "\x00\x01", "no " * 1000, "headache, " * 500, "a" * 4999, "' " * 700]
    for m in odd:
        r = process(m)
        assert r["success"] in (True, False) and isinstance(r["symptoms"], list)


def test_the_pipeline_is_fast_enough_to_run_in_front_of_a_chat():
    process("warm up")
    t0 = time.perf_counter()
    for _ in range(500):
        process("I have fever but no cough, and my stomach has been hurting for two days.")
    assert (time.perf_counter() - t0) / 500 < 0.03


# ============================================================================================ the structured output
REQUIRED = {"success", "original_text", "normalized_text", "intent", "intent_details", "symptoms", "conditions_mentioned", "unmatched_phrases", "entities", "entity_details", "symptom_status", "confidence",
            "requires_clarification", "clarification_reasons", "clarification_prompt", "emergency_note", "warnings", "pipeline_version"}


@pytest.mark.parametrize("message", ["I have severe headaches since yesterday", "What is blood pressure?", "Find hospitals near me.", "I need an appointment.", "Hello, how are you?", "blah blah xyz", "",
                                     "I do not have a headache.", "I have no fever and cough.", "My toe hurts.", "x" * (MAX_CHARS + 1)])
def test_every_result_has_the_documented_shape_and_is_json_serialisable(message):
    r = process(message)
    assert REQUIRED <= set(r) and set(r["entities"]) == {"severity", "duration", "body_parts", "age", "location", "negated_symptoms"}
    assert r["confidence"] is None and isinstance(r["requires_clarification"], bool) and isinstance(r["success"], bool)
    assert "not an emergency assessment" in r["emergency_note"] and "priority" in r["emergency_note"]
    json.dumps(r)
    for s in r["symptoms"]:
        assert {"name", "original_phrase", "negated", "status", "negation", "uncertain", "subject", "match_type", "exact_wording", "vocabulary_sources"} <= set(s)


def test_the_example_output_of_the_task():
    r = process("I have severe headaches since yesterday")
    assert r["success"] is True and r["original_text"] == "I have severe headaches since yesterday" and r["intent"] == "symptom_report"
    assert r["symptoms"][0]["name"] == "headache" and r["symptoms"][0]["original_phrase"] == "headaches" and r["symptoms"][0]["negated"] is False
    assert r["entities"]["severity"] == ["severe"] and r["entities"]["duration"] == ["since yesterday"] and r["entities"]["body_parts"] == ["head"] and r["entities"]["age"] is None
    assert r["confidence"] is None and r["requires_clarification"] is False


def test_confidence_is_never_invented():
    for m in ["I have a headache", "What is blood pressure?", "hello", "blah"]:
        r = process(m)
        assert r["confidence"] is None and r["intent_details"].get("confidence") is None
        assert "confidence" not in json.dumps(r["symptoms"]) and "probability" not in json.dumps(r).lower()


def test_tokens_can_be_included_on_request():
    r = process("I have a headache", include_tokens=True)
    assert [t["norm"] for t in r["tokens"]] == ["i", "have", "a", "headache"] and "tokens" not in process("I have a headache")


# ============================================================================================ emergency safety: NLP never changes, hides or overrides Phase 3
def test_the_emergency_engine_is_given_the_original_message_unchanged():
    for m in ["I have SEVERE chest pain.", "  I can’t   breathe!!  ", "I don't have chest pain but I CAN'T breathe", "x"]:
        assert message_for_emergency_engine(m) == m and message_for_emergency_engine(prepare_message(m)) == m
        assert message_for_emergency_engine(m) is m
    assert message_for_emergency_engine(None) == "" and message_for_emergency_engine(5) == ""


EMERGENCY_MESSAGES = ["I have severe chest pain.", "I cannot breathe properly.", "My face is drooping and I cannot speak properly.", "Someone is unconscious.", "There is severe bleeding.",
                      "I do not have chest pain but I cannot breathe", "My father is having chest pain.", "I had chest pain yesterday.", "What is a headache?", "I do not have chest pain.", ""]


@pytest.mark.parametrize("message", EMERGENCY_MESSAGES)
def test_running_the_nlp_pipeline_cannot_change_what_the_emergency_engine_returns(message):
    before = detect_emergency(message)
    r = process(message)
    after = detect_emergency(message)
    assert before == after and isinstance(r, dict)


def test_nlp_negation_does_not_override_the_emergency_engine():
    msg = "I do not have chest pain but I cannot breathe"
    nlp = process(msg)
    assert {s["name"]: s["status"] for s in nlp["symptoms"]} == {"chest pain": "negated"}
    em = detect_emergency(msg)
    assert em["risk_level"] == "emergency" and em["matched_rule_ids"] == ["EMG001"]               # the engine's own context handling decides, and it sees the breathing problem
    client = make_client()
    body = client.post("/api/nlp/process", json={"message": msg}).json()
    assert body["emergency_check"]["emergency_detected"] is True and body["emergency_check"]["risk_level"] == "emergency" and body["priority"] == "emergency_alert"
    assert body["symptoms"][0]["negated"] is True                                                 # NLP says what it says; the alert is not touched by it


def test_the_nlp_intent_cannot_suppress_an_emergency():
    client = make_client()
    for msg in ["Hello, how are you? I have severe chest pain.", "What is chest pain? I have severe chest pain right now.", "Find hospitals near me, my father is unconscious"]:
        body = client.post("/api/nlp/process", json={"message": msg}).json()
        assert body["emergency_check"]["emergency_detected"] is True and body["priority"] == "emergency_alert", msg


def test_an_nlp_symptom_is_not_an_emergency_rule_and_the_nlp_package_has_no_emergency_logic():
    assert "emergency_detected" not in process("I have severe chest pain.")
    for p in NLP_DIR.glob("*.py"):
        assert "detect_emergency" not in p.read_text(encoding="utf-8").replace("`detect_emergency", ""), p.name


FORBIDDEN = {"emergency", "ml", "llm", "rag", "places", "ollama", "anthropic", "requests", "httpx", "urllib", "socket", "fastapi", "starlette", "torch", "transformers", "sklearn",
             "sentence_transformers", "api", "auth", "emergency_responses"}


def _imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield 0, a.name
        elif isinstance(node, ast.ImportFrom):
            yield node.level, (node.module or "")


@pytest.mark.parametrize("module", sorted(p.name for p in NLP_DIR.glob("*.py")))
def test_the_nlp_package_imports_nothing_from_the_emergency_engine_ml_llm_retrieval_hospital_or_web_code(module):
    allowed_relative = {"", "lexicons", "text_preprocessing", "vocabulary", "symptom_extractor", "negation_detector", "intent_classifier", "entity_extractor", "nlp_pipeline"}
    for level, name in _imports(NLP_DIR / module):
        top = name.split(".")[0]
        if level >= 2:
            pytest.fail(f"{module} reaches outside the nlp package ({'.' * level}{name})")
        if level == 1:
            assert top in allowed_relative, (module, name)
            continue
        assert top not in FORBIDDEN, f"{module} imports {name}"


def test_no_emergency_ml_or_chat_module_imports_the_new_nlp_package():
    files = list((ROOT / "backend" / "app" / "emergency").glob("*.py")) + list((ROOT / "backend" / "app" / "ml").glob("*.py")) + list((ROOT / "backend" / "app" / "llm").glob("*.py")) + \
        [ROOT / "backend" / "app" / "api" / "health_routes.py", ROOT / "backend" / "app" / "api" / "emergency_routes.py", ROOT / "backend" / "app" / "api" / "schemas.py"]
    for path in files:
        for level, name in _imports(path):
            assert not (level and name.split(".")[0] == "nlp") and not name.startswith("backend.app.nlp"), f"{path.name} imports the new nlp package"


def test_phase_4_model_files_are_unchanged_and_still_verify():
    from backend.app.ml.model_loader import clear_model_cache, load_model
    clear_model_cache()
    assert load_model().model_name in ("linear_svm", "logistic_regression", "multinomial_nb")        # loading verifies every file against its recorded SHA-256


# ============================================================================================ the API
def make_client(rate: int = 0) -> TestClient:
    return TestClient(create_app(settings=Settings(warmup=False, rate_limit_per_min=rate), probe_ollama=False))


def test_nlp_endpoint_returns_the_structure_and_the_emergency_check():
    client = make_client()
    r = client.post("/api/nlp/process", json={"message": "I have severe headaches since yesterday"})
    assert r.status_code == 200
    b = r.json()
    assert b["success"] is True and b["intent"] == "symptom_report" and b["symptoms"][0]["name"] == "headache" and b["symptoms"][0]["negated"] is False
    assert b["entities"]["severity"] == ["severe"] and b["entities"]["duration"] == ["since yesterday"]
    ec = b["emergency_check"]
    assert ec["performed_by"] == "phase3_rule_engine" and ec["applied_to"] == "original_message" and ec["risk_level"] == "no_rule_matched" and b["priority"] == "none"
    assert "priority over every other field" in ec["priority_note"] and b["confidence"] is None


def test_the_route_gives_the_emergency_engine_the_exact_original_text(monkeypatch):
    seen = []
    real = nlp_routes.detect_emergency
    monkeypatch.setattr(nlp_routes, "detect_emergency", lambda message: (seen.append(message), real(message))[1])
    msg = "  I DON'T have a Headache,   but I can’t breathe!!  "
    r = make_client().post("/api/nlp/process", json={"message": msg}).json()
    assert len(seen) == 1 and seen[0] == msg and r["original_text"] == msg
    assert r["emergency_check"]["emergency_detected"] is True


def test_the_emergency_check_runs_before_the_nlp_pipeline(monkeypatch):
    order = []
    real_e, real_n = nlp_routes.detect_emergency, nlp_routes.process_user_message
    monkeypatch.setattr(nlp_routes, "detect_emergency", lambda m: (order.append("emergency"), real_e(m))[1])
    monkeypatch.setattr(nlp_routes, "process_user_message", lambda m, **k: (order.append("nlp"), real_n(m))[1])
    make_client().post("/api/nlp/process", json={"message": "I have a headache"})
    assert order == ["emergency", "nlp"]


def test_the_emergency_result_is_returned_even_when_the_nlp_pipeline_fails(monkeypatch):
    monkeypatch.setattr(nlp_routes, "process_user_message", lambda m, **k: {"success": False, "error": {"code": "nlp_error", "message": "x"}, "intent": None, "symptoms": []})
    b = make_client().post("/api/nlp/process", json={"message": "I have severe chest pain."}).json()
    assert b["success"] is False and b["emergency_check"]["emergency_detected"] is True and b["priority"] == "emergency_alert"


def test_when_the_emergency_engine_fails_the_route_says_so_with_503_and_never_looks_checked(monkeypatch):
    from backend.app.emergency import emergency_detector as det
    monkeypatch.setattr(det, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("broken")))
    r = make_client().post("/api/nlp/process", json={"message": "my chest hurts"})
    b = r.json()
    assert r.status_code == 503 and b["success"] is False and b["error"]["code"] == "emergency_engine_unavailable" and "NOT checked" in b["error"]["message"]
    assert b["emergency_check"]["risk_level"] == "needs_clarification" and "intent" not in b


def test_an_explicit_request_for_help_adds_the_verified_emergency_numbers_but_changes_nothing_else():
    b = make_client().post("/api/nlp/process", json={"message": "Call an ambulance."}).json()
    assert b["intent"] == "emergency_help" and b["safety_notice"] and "112" in b["safety_notice"] and "999" not in b["safety_notice"]
    assert b["emergency_check"]["risk_level"] == "no_rule_matched"                         # the intent did not create an emergency decision
    assert make_client().post("/api/nlp/process", json={"message": "Find hospitals near me."}).json()["safety_notice"] is None


def test_validation_errors_use_the_apps_format_and_empty_text_is_a_normal_unsuccessful_result():
    client = make_client()
    for payload in [{}, {"message": None}, {"message": 5}, {"message": "hi", "x": 1}, {"message": "x" * 20_001}]:
        r = client.post("/api/nlp/process", json=payload)
        assert r.status_code == 422 and "error" in r.json(), payload
    b = client.post("/api/nlp/process", json={"message": ""}).json()
    assert b["success"] is False and b["error"]["code"] == "empty" and b["emergency_check"]["risk_level"] == "no_rule_matched"
    b = client.post("/api/nlp/process", json={"message": "x" * (MAX_CHARS + 1)}).json()
    assert b["success"] is False and b["error"]["code"] == "too_long" and b["emergency_check"]["risk_level"] == "needs_clarification"
    assert client.get("/api/nlp/process").status_code == 405


def test_an_emergency_is_never_rate_limited_but_other_messages_are():
    client = make_client(rate=2)
    for _ in range(4):
        assert client.post("/api/nlp/process", json={"message": "I have severe chest pain."}).status_code == 200
    r = client.post("/api/nlp/process", json={"message": "What is blood pressure?"})
    assert r.status_code == 429 and r.headers.get("retry-after")
    assert client.post("/api/nlp/process", json={"message": "Someone is unconscious."}).status_code == 200


def test_the_route_does_not_touch_the_assistant_and_never_logs_the_message(caplog):
    secret = "zebra-quartz-77 headache"
    with caplog.at_level(logging.DEBUG):
        r = make_client().post("/api/nlp/process", json={"message": secret})
    assert r.status_code == 200 and "zebra-quartz-77" not in caplog.text


def test_the_existing_routes_still_work_alongside():
    client = make_client()
    assert client.post("/api/emergency/detect", json={"message": "I have severe chest pain."}).json()["result"]["risk_level"] == "emergency"


def test_the_nlp_vocabulary_can_be_warmed_without_the_assistant():
    from backend.app.nlp.vocabulary import get_vocabulary
    assert get_vocabulary().summary()["symptom_entries"] == 208
    r = classify_intent(prepare_message("hello"), extract_symptoms(prepare_message("hello")))
    assert r.intent == "general_conversation" and r.confidence is None
    assert extract_entities(prepare_message("")).age is None
