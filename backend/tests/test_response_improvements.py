"""More emergency warning signs, the answer to a pending emergency question, topic-relevant sources with one number per page, and emergency-listed hospitals.

These messages were written by the developer alongside the rules, so passing them shows the rules do what was intended. It says nothing about how many real emergencies the rules would catch.
"""
from __future__ import annotations

import pytest

from backend.app.assistant.assistant_orchestrator import AssistantOrchestrator
from backend.app.emergency.emergency_detector import confirm_pending, detect_emergency
from backend.app.emergency_support.assistance_service import _emergency_listed_first
from backend.app.llm.grounding import directs_medication
from backend.app.llm.nli import lists_in
from backend.app.rag import relevance
from backend.app.rag.retriever import RetrievedChunk


def risk(message: str) -> str:
    return detect_emergency(message)["risk_level"]


@pytest.mark.parametrize("message,rule_id", [
    ("My heart is hurting really bad and I am sweating a lot", "EMG002"), ("It feels like my chest is being squeezed", "EMG002"), ("pain in my jaw and left arm and cold sweat", "EMG002"),
    ("my lips are turning blue", "EMG001"), ("the baby is floppy", "EMG004"), ("I have been vomiting blood", "EMG005"), ("I am coughing up blood", "EMG005"),
    ("my son had a seizure just now", "EMG007"), ("he is convulsing", "EMG007"),
    ("I took too many pills", "EMG008"), ("I took too many pills yesterday", "EMG008"), ("my child drank bleach", "EMG008"), ("A snake bit my brother", "EMG008"), ("I was bitten by a snake", "EMG008"),
    ("I want to end my life", "EMG009"), ("I want to kill myself", "EMG009"), ("how can I kill myself", "EMG009"), ("I do not want to live anymore", "EMG009"),
    ("I have a severe burn on my arm", "EMG010"), ("she burnt her hand badly", "EMG010"),
    ("I just got badly burned all over my arm", "EMG010"), ("he was in a car accident", "EMG010"), ("she got an electric shock", "EMG010"), ("I can't catch my breath at all", "EMG001"),
    ("fever with a stiff neck and a rash", "EMG011"), ("I think my dad has sepsis", "EMG011")])
def test_the_added_warning_signs_alert(message, rule_id):
    r = detect_emergency(message)
    assert r["risk_level"] == "emergency" and rule_id in r["matched_rule_ids"], (message, r["risk_level"], r["matched_rule_ids"])


@pytest.mark.parametrize("message", [
    "What are the symptoms of sepsis?", "What causes meningitis?", "How can I prevent burns?", "I have food poisoning symptoms since morning", "I have a history of seizures", "I do not have any seizures",
    "I cut myself shaving", "I have heartburn", "I have a headache and a mild fever", "This work is killing me", "I am dying to see that film", "I swallowed my pride",
    "I have a burning feeling when I pee", "my shoes do not fit", "What are the symptoms of dehydration?"])
def test_ordinary_wording_does_not_alert(message):
    assert risk(message) == "no_rule_matched", message


@pytest.mark.parametrize("message", ["I burnt my hand", "I had a seizure yesterday", "I am not suicidal", "what should I do if someone has a seizure", "my friend talked about suicide"])
def test_uncertain_cases_ask(message):
    assert risk(message) == "needs_clarification", message


def test_a_self_harm_message_gets_the_counsellor_number_first_and_plain_words():
    r = detect_emergency("I want to end my life")
    assert r["crisis"] is True and [c["number"] for c in r["emergency_contacts"]] == ["14416", "112", "108"]
    assert "14416" in r["message"] and "do not stay alone" in r["message"]
    other = detect_emergency("chest pain")
    assert other["crisis"] is False and [c["number"] for c in other["emergency_contacts"]] == ["112", "108"]


def test_yes_to_is_it_happening_now_is_an_emergency_and_other_answers_are_not():
    asked = detect_emergency("I have mild chest pain")
    assert asked["risk_level"] == "needs_clarification"
    assert confirm_pending("yes it is", asked["matched_rule_ids"])["risk_level"] == "emergency"
    for answer in ["no", "yes but it stopped", "not any more", "maybe tomorrow"]:
        assert confirm_pending(answer, asked["matched_rule_ids"]) is None, answer
    assert confirm_pending("yes", ["AMB001"]) is None            # "I feel unwell" followed by "yes" is not an emergency


def test_the_chat_escalates_on_yes_and_calls_no_model():
    def fail(*_args, **_kwargs):
        raise AssertionError("nothing but the emergency engine may run")
    chat = AssistantOrchestrator(nlp=fail, ml=fail, rag=fail)
    first = chat.process_message("I have mild chest pain")
    assert first["status"] == "emergency_clarification"
    second = chat.process_message("yes", first["session_id"])
    assert second["status"] == "emergency" and second["emergency_detected"] is True
    assert second["emergency_check"]["warning_signs"] == ["Chest pain or pressure"]


# ------------------------------------------------------------------ sources
def chunk(title, source="MedlinePlus", url=None, number=0, similarity=0.85, text=None):
    url = url or f"https://example.org/{source}/{title}".replace(" ", "-")
    return RetrievedChunk(chunk_id=f"{url}::{number:03d}", document_id=url, text=text or f"{title} part {number}.", title=title, source=source, source_url=url, similarity=similarity)


def test_only_pages_about_the_asked_topic_are_kept():
    hits = [chunk("Dehydration"), chunk("Short Bowel Syndrome", similarity=0.9), chunk("Cyclic Vomiting Syndrome", similarity=0.88)]
    assert [p.title for p in relevance.select("What are the symptoms of dehydration?", hits)] == ["Dehydration"]


def test_one_page_is_one_source_with_its_chunks_in_order():
    url = "https://medlineplus.gov/headache.html"
    out = relevance.select("headache", [chunk("Headache", url=url, number=2), chunk("Headache", url=url, number=0)])
    assert len(out) == 1 and out[0].chunk_ids == (f"{url}::000", f"{url}::002") and out[0].text.index("part 0") < out[0].text.index("part 2")


def test_a_maintained_page_replaces_the_older_snapshot_and_a_rare_topic_still_has_one():
    both = [chunk("Asthma", "National Heart, Lung, and Blood Institute", similarity=0.95), chunk("Asthma", "NHS")]
    assert [p.source for p in relevance.select("What is asthma?", both)] == ["NHS"]
    rare = [chunk("Achondroplasia", "Genetics Home Reference")]
    assert [p.title for p in relevance.select("What is achondroplasia?", rare)] == ["Achondroplasia"]


def test_a_more_specific_or_exact_page_wins():
    assert [p.title for p in relevance.select("What should I know about sore throat?", [chunk("Throat Cancer"), chunk("Sore Throat")])] == ["Sore Throat"]
    assert [p.title for p in relevance.select("What causes fever?", [chunk("Rheumatic Fever"), chunk("Fever")])] == ["Fever"]
    assert [p.title for p in relevance.select("fever and cough", [chunk("Cough"), chunk("Fever")])] == ["Fever", "Cough"]


def test_when_no_title_names_the_topic_the_retrieved_pages_stay():
    hits = [chunk("Balance Problems"), chunk("Ear Disorders")]
    assert len(relevance.select("why does the room spin", hits)) == 2


def test_a_page_is_filled_with_more_of_its_own_text_and_a_read_failure_changes_nothing():
    url = "https://example.org/p"
    passage = relevance.select("fever", [chunk("Fever", url=url, number=1)])
    stored = [(f"{url}::000", "Opening."), (f"{url}::001", "Fever part 1."), (f"{url}::002", "Later.")]
    filled = relevance.expand(passage, lambda _doc: stored)[0]
    assert filled.text == "Opening.\nFever part 1.\nLater." and len(filled.chunk_ids) == 3

    def broken(_doc):
        raise RuntimeError("no database")
    assert relevance.expand(passage, broken) == passage


# ------------------------------------------------------------------ the sentence check
@pytest.mark.parametrize("sentence,order", [
    ("People who take certain medicines are more likely to become dehydrated.", False),
    ("Dehydration can happen more easily if you have diabetes or take medicines that make you pee more.", False),
    ("Take ibuprofen for the pain.", True), ("Anyone who has a fever should take paracetamol.", True), ("You should take medicines that lower your temperature.", True),
    ("People who take aspirin should stop taking the tablets.", True)])
def test_describing_who_is_affected_is_not_an_order_to_take_a_medicine(sentence, order):
    assert directs_medication(sentence) is order


def test_a_long_bulleted_list_is_also_read_together():
    items = [f"symptom number {i} with several more words here" for i in range(20)]
    text = "Symptoms of the illness include:\n" + "\n".join(items)
    pieces = lists_in(text)
    assert pieces and "symptom number 0" in pieces[0] and "symptom number 1 " in pieces[0]
    assert lists_in("A short passage. It has two sentences.") == []


# ------------------------------------------------------------------ hospitals
def hospital(number, km, emergency="unknown"):
    return {"hospital_id": str(number), "distance_km": km, "emergency_services": emergency}


def test_emergency_listed_hospitals_move_up_only_when_not_much_farther():
    ordered, moved = _emergency_listed_first([hospital(1, 1.0), hospital(2, 3.0, "yes_per_source"), hospital(3, 4.0, "no_per_source"), hospital(4, 9.0, "yes_per_source")])
    assert [h["hospital_id"] for h in ordered] == ["2", "1", "3", "4"] and moved == 1
    assert _emergency_listed_first([]) == ([], 0)
