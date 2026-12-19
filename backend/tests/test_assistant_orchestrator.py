"""Phase 7 tests: the assistant orchestrator (backend/app/assistant) and POST /api/assistant/message.

WHAT PASSING MEANS. The tests show that the orchestrator calls the existing components in the required order, never lets a later component change an emergency result, keeps ML abstention and RAG sources
exactly as they came back, degrades safely when a component fails, and keeps conversation state free of the user's words. Components are replaced by recording fakes (and, where the real RAG
pipeline is used, by a mock language model and a fake retriever), so no paid call is ever made. They do NOT show medical correctness: that is not measured anywhere in this phase.
"""
from __future__ import annotations

import ast
import json
import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.assistant import assistant_orchestrator as orch_mod
from backend.app.assistant import responses as R
from backend.app.assistant.assistant_orchestrator import AssistantOrchestrator, process_message
from backend.app.assistant.session_store import SessionStore
from backend.app.core.config import Settings
from backend.app.emergency.emergency_detector import detect_emergency
from backend.app.main import create_app
from backend.app.rag.rag_pipeline import RAGPipeline
from backend.app.rag.response_generator import ResponseGenerator
from backend.app.rag.retriever import RetrievalResult, RetrievedChunk

ROOT = Path(__file__).resolve().parents[2]
EMERGENCY = "I have severe chest pain"
CLARIFY = "I have mild chest pain"


# ============================================================================================ recording fakes
class Calls(list):
    pass


def nlp_result(intent="medical_question", symptoms=(), status=None, duration=(), clarify=False, prompt=None):
    syms = [{"name": n, "status": "affirmed", "negated": False, "uncertain": False, "subject": "self"} for n in symptoms]
    return {"success": True, "intent": intent, "symptoms": syms, "symptom_status": status or ("affirmed" if syms else "none_recognised"), "requires_clarification": clarify, "clarification_prompt": prompt,
            "entities": {"duration": list(duration), "severity": [], "body_parts": [], "negated_symptoms": []}}


def rag_result(answer="Dengue causes fever and rash. [1]", chunk="d1::000", answered=True, status="success", gen="answered", sources=None, warnings=None, chunk_ids=None):
    src = sources if sources is not None else [{"n": 1, "title": "Dengue", "organization": "WHO", "url": "https://who.int/dengue", "document_id": "d1", "chunk_ids": [chunk], "publication_date": "2024-01-01",
                                                "last_updated": None, "cited_text": "fever and rash"}]
    return {"success": status != "unavailable", "question": "q", "answer": answer, "sources": src, "retrieval_status": status, "answered": answered, "generation_status": gen, "warnings": warnings or [],
            "retrieval": {"chunk_ids": chunk_ids if chunk_ids is not None else [chunk]}}


def build(emergency=detect_emergency, nlp=None, ml=None, rag=None, guard=None, **kw):
    calls = Calls()

    def wrap(name, fn):
        def inner(*a):
            calls.append((name, a[0] if a else None))
            return fn(*a)
        return inner

    def forbidden(name):
        def inner(*a):
            raise AssertionError(f"{name} must not be called here")
        return inner
    o = AssistantOrchestrator(emergency=wrap("emergency", emergency), nlp=wrap("nlp", nlp or forbidden("nlp")), ml=wrap("ml", ml or forbidden("ml")), rag=wrap("rag", rag or forbidden("rag")),
                              guard=guard or (lambda q: None), **kw)
    return o, calls


def names(calls):
    return [c[0] for c in calls]


ABSTAIN = {"predicted_category": None, "abstained": True, "abstain_reason": "low_confidence", "model_name": "linear_svm"}
PREDICT = {"predicted_category": "fever", "abstained": False, "abstain_reason": None, "confidence": 0.9, "confidence_meaning": "a relative score, NOT a probability of disease", "model_name": "linear_svm"}


# ============================================================================================ 1-3. emergency priority
@pytest.mark.parametrize("message", [EMERGENCY, "Someone is unconscious.", "I cannot breathe properly.", "My face is drooping and I cannot speak properly."])
def test_an_emergency_message_returns_before_nlp_ml_and_rag(message):
    o, calls = build()                                                      # nlp, ml, rag and the guard are "forbidden" fakes that raise if touched
    r = o.process_message(message, "s1")
    assert names(calls) == ["emergency"]
    assert r["emergency_detected"] is True and r["risk_level"] == "emergency" and r["requires_urgent_attention"] is True and r["status"] == "emergency" and r["success"] is True
    assert r["response"] == detect_emergency(message)["message"] and "112" in r["response"] and r["sources"] == [] and r["intent"] is None
    assert r["components"]["nlp"] == "skipped" and r["components"]["rag"] == "skipped" and r["components"]["llm"] == "skipped" and r["next_step"]["separate_component"] is True


def test_the_emergency_engine_receives_the_exact_original_message_first():
    seen = []
    o, calls = build(emergency=lambda m: (seen.append(m), detect_emergency(m))[1], nlp=lambda m: nlp_result("general_conversation"))
    msg = "   What are the SYMPTOMS of dengue?  \n"
    o.process_message(msg)
    assert seen == [msg] and names(calls)[:2] == ["emergency", "nlp"] and calls[1][1] == msg                # the same, untrimmed, un-normalised text reaches NLP too


def test_nothing_downstream_can_override_or_soften_an_emergency():
    boom = lambda *_: (_ for _ in ()).throw(AssertionError("downstream component called after an emergency"))     # noqa: E731
    o, calls = build(nlp=boom, ml=boom, rag=boom, guard=boom)
    r = o.process_message(EMERGENCY)
    assert names(calls) == ["emergency"] and "get emergency help now" in r["response"].lower() and "safe" not in r["response"].lower().replace("this tool cannot", "")
    assert r["emergency_check"]["performed_by"] == "phase3_rule_engine" and r["emergency_check"]["risk_level"] == "emergency"
    # even a hostile downstream (NLP says "small talk", RAG says "you are fine") is irrelevant, because it is never reached; and the same message through an orchestrator whose later parts are all wrong:
    o2 = AssistantOrchestrator(emergency=detect_emergency, nlp=lambda m: nlp_result("general_conversation"), ml=lambda m: PREDICT, rag=lambda q: rag_result("You are fine, nothing to worry about. [1]"))
    assert o2.process_message(EMERGENCY)["status"] == "emergency"


def test_an_unexpected_failure_inside_the_orchestrator_still_delivers_the_emergency_alert(monkeypatch):
    o, _ = build()
    monkeypatch.setattr(o, "_process", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("bug")))
    r = o.process_message(EMERGENCY)
    assert r["emergency_detected"] is True and r["status"] == "emergency" and r["components"]["orchestrator"] == "failed_after_emergency_screening"
    r2 = o.process_message("What causes high blood pressure?")                  # not an emergency: an honest error, no all-clear, the number is shown
    assert r2["success"] is False and r2["status"] == "error" and "112" in r2["response"] and r2["emergency_detected"] is False and "RuntimeError" not in json.dumps(r2)


def test_an_emergency_engine_failure_returns_a_safe_error_and_nothing_else_runs(monkeypatch):
    o, calls = build(emergency=lambda m: (_ for _ in ()).throw(RuntimeError("engine down")))
    r = o.process_message("What are the symptoms of dengue?")
    assert names(calls) == ["emergency"] and r["success"] is False and r["status"] == "emergency_check_unavailable" and r["risk_level"] == "unchecked" and r["emergency_check_failed"] is True
    assert "NOT checked" in r["response"] and "112" in r["response"] and r["emergency_detected"] is False and r["sources"] == [] and r["answered"] is False
    assert "RuntimeError" not in json.dumps(r) and "engine down" not in json.dumps(r)
    # the engine's own fail-safe result (engine_error set) is treated the same way
    import backend.app.emergency.emergency_detector as ed
    monkeypatch.setattr(ed, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("rules missing")))
    o2, calls2 = build()
    r2 = o2.process_message("hello")
    assert r2["status"] == "emergency_check_unavailable" and names(calls2) == ["emergency"] and "NOT checked" in r2["response"]


def test_no_rule_matched_is_never_presented_as_an_all_clear():
    o, _ = build(nlp=lambda m: nlp_result("general_conversation"))
    r = o.process_message("hello")
    assert r["risk_level"] == "no_rule_matched" and r["emergency_detected"] is False
    assert "not a check of your health" in r["safety_notice"] and "can miss emergencies" in r["safety_notice"]
    assert not re.search(r"\byou are (?:safe|fine|healthy|ok)\b|\bno emergency\b|\bnothing to worry\b", json.dumps(r).lower())


def test_an_emergency_clarification_returns_the_engines_question_and_attempts_nothing_else():
    o, calls = build()
    r = o.process_message(CLARIFY, "s2")
    assert names(calls) == ["emergency"] and r["status"] == "emergency_clarification" and r["requires_clarification"] is True and r["clarification_question"]
    assert "emergency help now" in r["response"] and "112" in r["response"] and r["emergency_detected"] is False and r["sources"] == []


def test_the_follow_up_to_an_emergency_clarification_keeps_the_safety_line():
    o, _ = build(nlp=lambda m: nlp_result("general_conversation"))
    o.process_message(CLARIFY, "s3")
    r = o.process_message("since lunch", "s3")
    assert "get emergency help immediately" in r["response"] and "112" in r["response"] and r["requires_clarification"] is True
    later = o.process_message("hello", "s3")                                   # the pending question was answered once: the note is not repeated forever
    assert "get emergency help immediately" not in later["response"]


# ============================================================================================ 4-6. NLP and ML
def test_a_normal_symptom_message_reaches_nlp_and_is_understood():
    o, calls = build(nlp=lambda m: nlp_result("symptom_report", ["headache", "fever"], duration=["since yesterday"]), ml=lambda m: ABSTAIN, rag=lambda q: rag_result("Headache has many causes. [1]"))
    r = o.process_message("I have a headache and fever since yesterday", "s4")
    assert names(calls) == ["emergency", "nlp", "ml", "rag"] and r["intent"] == "symptom_report"
    assert [s["name"] for s in r["understood"]["symptoms"]] == ["headache", "fever"] and r["understood"]["duration"] == ["since yesterday"]
    assert "headache, fever (since yesterday)" in r["response"] and "I cannot tell what is causing symptoms" in r["response"] and "Please see a doctor" in r["response"]
    assert calls[3][1] == "What should I know about headache and fever? General information about what it is, common causes and when to get medical care."        # only symptom names go to RAG/LLM


def test_a_supported_classification_reaches_the_ml_model_and_is_not_a_diagnosis():
    o, calls = build(nlp=lambda m: nlp_result("symptom_report", ["fever"]), ml=lambda m: PREDICT, rag=lambda q: rag_result())
    msg = "I have a fever"
    r = o.process_message(msg)
    assert ("ml", msg) in calls                                                 # the ORIGINAL message, not a normalised one
    ml = r["ml_classification"]
    assert ml["status"] == "used" and ml["category"] == "fever" and ml["experimental"] is True and ml["not_a_diagnosis"] is True and "NOT a probability" in ml["score_meaning"]
    assert "not a diagnosis" in r["response"] and "closest to the symptom category \"fever\"" in r["response"] and "not the chance of any condition" in r["response"]
    assert r["components"]["ml"] == "used"


def test_ml_abstention_is_preserved_and_never_forced_into_a_prediction():
    o, _ = build(nlp=lambda m: nlp_result("symptom_report", ["fever"]), ml=lambda m: ABSTAIN, rag=lambda q: rag_result())
    r = o.process_message("I have a fever")
    ml = r["ml_classification"]
    assert ml["status"] == "abstained" and ml["abstained"] is True and ml["category"] is None and ml["reason"] == "low_confidence"
    assert "symptom category" not in r["response"] and "experimental text-matching" not in r["response"]


def test_an_unavailable_or_failing_ml_model_does_not_break_the_general_information_reply():
    unavailable = {**ABSTAIN, "abstain_reason": "model_unavailable"}
    for ml in (lambda m: unavailable, lambda m: (_ for _ in ()).throw(RuntimeError("model file changed")), lambda m: "not a dict"):
        o, _ = build(nlp=lambda m: nlp_result("symptom_report", ["cough"]), ml=ml, rag=lambda q: rag_result("A cough is a reflex. [1]"))
        r = o.process_message("I have a cough")
        assert r["status"] == "answered" and r["ml_classification"]["category"] is None and r["ml_classification"]["status"] in ("unavailable", "failed")
        assert "A cough is a reflex. [1]" in r["response"] and r["sources"]


def test_ml_is_not_used_for_questions_greetings_or_unsuitable_symptom_input():
    o, calls = build(nlp=lambda m: nlp_result("medical_question"), ml=lambda m: PREDICT, rag=lambda q: rag_result())
    o.process_message("What causes high blood pressure?")
    assert "ml" not in names(calls)
    negated = {**nlp_result("symptom_report", ["fever"]), "symptom_status": "only_negated"}
    o2, calls2 = build(nlp=lambda m: negated, ml=lambda m: PREDICT, rag=lambda q: rag_result())
    r = o2.process_message("I don't have a fever")
    assert "ml" not in names(calls2) and "rag" not in names(calls2) and r["status"] == "clarification" and r["requires_clarification"] is True
    uncertain = {**nlp_result("symptom_report", ["fever"]), "symptom_status": "only_uncertain_or_ambiguous"}
    o3, calls3 = build(nlp=lambda m: uncertain, ml=lambda m: PREDICT, rag=lambda q: rag_result())
    assert o3.process_message("maybe a fever")["status"] == "clarification" and "ml" not in names(calls3)


def test_the_real_ml_model_is_reached_through_its_existing_interface():
    o = AssistantOrchestrator(emergency=detect_emergency, nlp=lambda m: nlp_result("symptom_report", ["itchy rash"]), rag=lambda q: rag_result())
    r = o.process_message("I have an itchy rash on my arm")
    ml = r["ml_classification"]
    assert ml["status"] in ("used", "abstained", "unavailable") and ml["experimental"] is True                      # whatever the model decides, it is reported as it is
    if ml["status"] == "used":
        assert ml["category"] and ml["not_a_diagnosis"] is True
    else:
        assert ml["category"] is None


def test_nlp_failure_gives_a_safe_rephrase_reply_and_no_retrieval():
    for nlp in (lambda m: (_ for _ in ()).throw(RuntimeError("nlp down")), lambda m: {"success": False, "intent": None}):
        o, calls = build(nlp=nlp, rag=lambda q: rag_result())
        r = o.process_message("What is glaucoma?")
        assert r["status"] == "nlp_unavailable" and r["degraded"] is True and "rag" not in names(calls) and r["sources"] == [] and r["components"]["nlp"] == "failed"
        assert r["risk_level"] == "no_rule_matched" and "not a check of your health" in r["safety_notice"]


# ============================================================================================ 7-9. RAG
def test_a_general_medical_question_reaches_rag_with_the_question():
    o, calls = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result())
    r = o.process_message("What are the common symptoms of dengue?")
    assert names(calls) == ["emergency", "nlp", "rag"] and calls[2][1] == "What are the common symptoms of dengue?" and r["intent"] == "medical_question"
    assert r["status"] == "answered" and r["answered"] is True and r["retrieval_status"] == "success" and r["components"]["rag"] == "answered"


def test_rag_sources_and_their_metadata_are_preserved_exactly():
    src = [{"n": 1, "title": "Dengue", "organization": "WHO", "url": "https://who.int/dengue", "document_id": "d1", "chunk_ids": ["d1::000"], "publication_date": "2024-01-01", "last_updated": "2025-08-21",
            "cited_text": "fever and rash", "region": "international"},
           {"n": 2, "title": "Dengue", "organization": "MedlinePlus", "url": "https://medlineplus.gov/dengue.html", "document_id": "d2", "chunk_ids": ["d2::001"], "publication_date": None, "last_updated": None}]
    o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result("Fever and rash. [1] [2]", sources=src, chunk_ids=["d1::000", "d2::001", "d3::000"]))
    r = o.process_message("What is dengue?")
    assert r["sources"] == src
    assert "[1] Dengue, WHO (updated 2025-08-21): https://who.int/dengue" in r["response"] and "[2] Dengue, MedlinePlus (no date recorded): https://medlineplus.gov/dengue.html" in r["response"]


def test_rag_warnings_such_as_a_foreign_emergency_number_are_passed_on():
    w = [{"code": "foreign_emergency_number", "message": "999 belongs to the UK"}]
    o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result("Call 999. [1]", warnings=w))
    assert o.process_message("What are the signs of sepsis?")["warnings"] == w


def test_no_results_from_rag_is_reported_honestly_without_sources():
    nores = {"success": True, "answer": "The medical knowledge base I have could not support an answer to this question, so I would rather not guess.", "sources": [], "retrieval_status": "no_results",
             "answered": False, "generation_status": "no_support", "warnings": [], "retrieval": {"chunk_ids": []}}
    o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: dict(nores))
    r = o.process_message("What is the cure for everything?")
    assert r["status"] == "no_support" and r["answered"] is False and r["sources"] == [] and r["retrieval_status"] == "no_results" and "could not support" in r["response"]
    assert r["success"] is True and r["degraded"] is False and "Sources:" not in r["response"]


def test_an_unavailable_knowledge_base_or_a_rag_timeout_is_a_clear_message_with_no_fabricated_source():
    for rag in (lambda q: (_ for _ in ()).throw(TimeoutError("slow")), lambda q: {"success": False, "retrieval_status": "unavailable", "answer": None, "sources": [], "answered": False}, lambda q: None):
        o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=rag)
        r = o.process_message("What is glaucoma?")
        assert r["status"] == "knowledge_base_unavailable" and r["degraded"] is True and r["sources"] == [] and "not available" in r["response"] and r["answered"] is False
        assert "TimeoutError" not in json.dumps(r)
    o2, _ = build(nlp=lambda m: nlp_result("symptom_report", ["cough"]), ml=lambda m: ABSTAIN, rag=lambda q: (_ for _ in ()).throw(ConnectionError("db")))
    r2 = o2.process_message("I have a cough")
    assert r2["status"] == "knowledge_base_unavailable" and r2["sources"] == [] and "Please see a doctor" in r2["response"] and r2["success"] is True


def test_the_llm_unavailable_fallback_quotes_the_retrieved_source_and_says_so():
    fallback = rag_result("The part of the assistant that writes explanations is not available right now. Best passage: Dengue causes fever. [1]", answered=False, gen="llm_unavailable")
    o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: fallback)
    r = o.process_message("What is dengue?")
    assert r["status"] == "degraded_llm_unavailable" and r["degraded"] is True and r["answered"] is False and r["sources"] and "not available right now" in r["response"]


class FakeRetriever:
    def __init__(self, hits=None, status="success"):
        self.hits, self.status = hits or [], status

    def retrieve(self, query, top_k=None, **kw):
        return RetrievalResult(status=self.status, query=query, hits=list(self.hits), top_similarity=self.hits[0].similarity if self.hits else None, top_k=5, min_similarity=0.75,
                               reason="" if self.hits else "nothing close enough")


def chunk(n=1):
    return RetrievedChunk(chunk_id=f"d{n}::000", document_id=f"d{n}", text=f"Fictional passage {n} about zorbitis. It usually starts slowly.", title=f"Zorbitis {n}", source="Plimmer Health Institute",
                          source_url=f"https://example.org/{n}", similarity=0.9, rank=n, publication_date="2024-01-15", collected_date="2026-11-18", doc_type="fixture")


class MockLLM:
    def __init__(self, text="", sources=(), raises=None, error=None):
        self.text, self.sources, self.raises, self.error, self.calls = text, list(sources), raises, error, []

    def answer(self, question, passages, note=None):
        self.calls.append((question, [p.chunk_id for p in passages]))
        if self.raises:
            raise self.raises
        from types import SimpleNamespace
        return SimpleNamespace(text=self.text, sources=self.sources, refused=False, error=self.error, model="mock", dropped=[])


def real_rag(retriever, llm):
    return RAGPipeline(retriever=retriever, generator=ResponseGenerator(llm)).ask


def test_end_to_end_with_the_real_rag_pipeline_a_mock_llm_and_a_fake_retriever():
    llm = MockLLM("Zorbitis usually starts slowly. [1]", [{"n": 1, "title": "MADE UP", "source": "Fake", "url": "https://fake", "cited_text": "It usually starts slowly."}])
    o = AssistantOrchestrator(emergency=detect_emergency, nlp=lambda m: nlp_result("medical_question"), rag=real_rag(FakeRetriever([chunk(1), chunk(2)]), llm))
    r = o.process_message("What is zorbitis?")
    assert r["status"] == "answered" and r["answered"] is True and "Zorbitis usually starts slowly. [1]" in r["response"]
    assert [(s["title"], s["organization"], s["url"]) for s in r["sources"]] == [("Zorbitis 1", "Plimmer Health Institute", "https://example.org/1")]          # from the chunk, not from the model
    assert "MADE UP" not in json.dumps(r) and "https://fake" not in json.dumps(r) and llm.calls                                                        # the LLM was called (mock), and its invention is not shown


def test_no_fabricated_citation_survives_the_real_pipeline_and_the_orchestrator():
    llm = MockLLM("Zorbitis is mild. [7]", [{"n": 7, "title": "Invented", "source": "Nobody", "url": "https://invented.example", "cited_text": "x"}])
    o = AssistantOrchestrator(emergency=detect_emergency, nlp=lambda m: nlp_result("medical_question"), rag=real_rag(FakeRetriever([chunk(1)]), llm))
    r = o.process_message("What is zorbitis?")
    assert r["answered"] is False and r["sources"] == [] and "invented" not in json.dumps(r).lower() and "could not support" in r["response"]


def test_a_source_that_was_not_among_the_retrieved_chunks_is_dropped_and_an_answer_without_a_verified_source_is_withheld():
    forged = [{"n": 1, "title": "Dengue", "organization": "WHO", "url": "https://who.int/dengue", "document_id": "dX", "chunk_ids": ["dX::999"]}]
    o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result("Dengue is serious. [1]", sources=forged, chunk_ids=["d1::000"]))
    r = o.process_message("What is dengue?")
    assert r["sources"] == [] and r["answered"] is False and r["status"] == "no_support" and "Dengue is serious" not in r["response"]
    assert {w["code"] for w in r["warnings"]} >= {"unverified_source_dropped", "answer_withheld_no_verified_source"}
    mixed = forged + [{"n": 2, "title": "Dengue", "organization": "NHS", "url": "https://nhs.uk/dengue", "document_id": "d1", "chunk_ids": ["d1::000"]}]
    o2, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result("Dengue is serious. [2]", sources=mixed, chunk_ids=["d1::000"]))
    r2 = o2.process_message("What is dengue?")
    assert [s["n"] for s in r2["sources"]] == [2] and r2["answered"] is True


# ============================================================================================ 10-12. safe fallbacks and input validation
def test_a_failing_llm_through_the_real_pipeline_gives_the_quoted_source_fallback():
    o = AssistantOrchestrator(emergency=detect_emergency, nlp=lambda m: nlp_result("medical_question"), rag=real_rag(FakeRetriever([chunk(1)]), MockLLM(raises=ConnectionError("refused"))))
    r = o.process_message("What is zorbitis?")
    assert r["status"] == "degraded_llm_unavailable" and r["degraded"] is True and r["answered"] is False and "not available right now" in r["response"] and "Fictional passage 1" in r["response"]
    assert [s["url"] for s in r["sources"]] == ["https://example.org/1"] and "ConnectionError" not in json.dumps(r)


@pytest.mark.parametrize("intent,expected_status", [("unknown", "clarification"), (None, "clarification"), ("something_new", "clarification")])
def test_an_unknown_intent_gets_a_safe_clarification_and_no_retrieval(intent, expected_status):
    o, calls = build(nlp=lambda m: {**nlp_result("unknown"), "intent": intent, "requires_clarification": True, "clarification_prompt": "I could not tell what you would like."},
                     ml=lambda m: PREDICT, rag=lambda q: rag_result())
    r = o.process_message("asdf qwer")
    assert r["status"] == expected_status and r["requires_clarification"] is True and r["clarification_question"] and names(calls) == ["emergency", "nlp"] and r["sources"] == [] and r["answered"] is False


@pytest.mark.parametrize("message", ["", "   ", "\n\t", None, 12, ["hi"], {"m": 1}])
def test_empty_or_non_text_input_is_rejected_and_no_component_runs(message):
    o, calls = build()
    r = o.process_message(message, "s5")
    assert r["success"] is False and r["status"] == "rejected" and r["error"]["code"] in ("empty_message", "not_text") and calls == [] and r["response"]
    assert r["emergency_detected"] is False and r["risk_level"] == "unchecked"


def test_a_message_over_the_limit_is_still_screened_for_an_emergency_first():
    o, calls = build(max_chars=100)
    r = o.process_message("x" * 150 + " " + EMERGENCY)
    assert r["status"] == "emergency" and names(calls) == ["emergency"]
    r2 = o.process_message("hello there " * 20)
    assert r2["status"] == "rejected" and r2["error"]["code"] == "too_long" and "get emergency help" in r2["response"] and names(calls) == ["emergency", "emergency"]
    r3 = o.process_message("a" * 25_000)
    assert r3["status"] == "rejected" and r3["error"]["code"] == "too_long" and names(calls) == ["emergency", "emergency"]


@pytest.mark.parametrize("intent,needle,separate", [("hospital_search", "separate part of this application", True), ("appointment_request", "Booking appointments", False),
                                                    ("general_conversation", "Hello", False), ("emergency_help", "This tool cannot call anyone", False)])
def test_messages_that_are_not_knowledge_questions_get_fixed_text_and_no_retrieval(intent, needle, separate):
    o, calls = build(nlp=lambda m: nlp_result(intent), ml=lambda m: PREDICT, rag=lambda q: rag_result())
    r = o.process_message("some message")
    assert needle in r["response"] and names(calls) == ["emergency", "nlp"] and r["status"] == "not_a_knowledge_question" and r["sources"] == []
    assert bool(r["next_step"] and r["next_step"]["separate_component"]) is separate
    if intent == "emergency_help":
        assert "112" in r["response"]


def test_a_request_for_a_dose_or_a_diagnosis_is_refused_before_rag_even_inside_a_symptom_report():
    from backend.app.rag.response_generator import question_guard
    o, calls = build(nlp=lambda m: nlp_result("symptom_report", ["cough", "fever"]), ml=lambda m: PREDICT, rag=lambda q: rag_result(), guard=question_guard)
    r = o.process_message("I have a cough and fever, which tablet should I take?")
    assert r["status"] == "refused_safety" and "can't advise on which medicine" in r["response"] and "rag" not in names(calls) and "ml" not in names(calls) and r["sources"] == []
    o2, calls2 = build(nlp=lambda m: nlp_result("unknown"), rag=lambda q: rag_result(), guard=question_guard)
    assert o2.process_message("Can I take aspirin with warfarin?")["status"] == "refused_safety" and "rag" not in names(calls2)
    o3, calls3 = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result(), guard=question_guard)
    assert o3.process_message("Do I have diabetes?")["status"] == "refused_safety" and "rag" not in names(calls3)


def test_concurrent_llm_use_is_bounded_and_a_busy_assistant_says_so_while_emergencies_never_wait():
    o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result(), llm_concurrency=1, llm_wait_s=0.05)
    assert o._slots.acquire(timeout=1)                                         # another request holds the only LLM slot
    try:
        busy = o.process_message("What is dengue?")
        assert busy["status"] == "busy" and busy["degraded"] is True and busy["sources"] == [] and "try again" in busy["response"]
        assert o.process_message(EMERGENCY)["status"] == "emergency"
    finally:
        o._slots.release()


# ============================================================================================ 13. sessions
def test_session_handling_keeps_conversations_apart_and_stores_no_message_text():
    o, _ = build(nlp=lambda m: nlp_result("general_conversation"))
    a1 = o.process_message("hello", "alpha")
    a2 = o.process_message("hello again with a secret migraine detail", "alpha")
    b1 = o.process_message("hello", "beta")
    assert (a1["session_id"], a1["turn"], a2["session_id"], a2["turn"], b1["session_id"], b1["turn"]) == ("alpha", 1, "alpha", 2, "beta", 1)
    stored = " ".join(repr(vars(o.sessions.peek(s))) for s in ("alpha", "beta"))
    assert "migraine" not in stored and "secret" not in stored and "hello" not in stored
    assert set(vars(o.sessions.peek("alpha"))) == {"session_id", "created", "last_seen", "turns", "last_intent", "last_risk_level", "awaiting_emergency_clarification", "pending_rules"}


def test_an_emergency_clarification_in_one_session_does_not_leak_into_another():
    o, _ = build(nlp=lambda m: nlp_result("general_conversation"))
    o.process_message(CLARIFY, "one")
    other = o.process_message("hello", "two")
    assert "get emergency help immediately" not in other["response"]
    mine = o.process_message("hello", "one")
    assert "get emergency help immediately" in mine["response"]


def test_a_missing_or_malformed_session_id_gets_a_fresh_safe_one():
    o, _ = build(nlp=lambda m: nlp_result("general_conversation"))
    r1, r2 = o.process_message("hello"), o.process_message("hello", None)
    assert re.fullmatch(r"s_[0-9a-f]{24}", r1["session_id"]) and r1["session_id"] != r2["session_id"] and r1["turn"] == 1
    for bad in ("../../etc/passwd", "a b", "x" * 65, "<script>", 123, ""):
        r = o.process_message("hello", bad)
        assert re.fullmatch(r"s_[0-9a-f]{24}", r["session_id"]) and r["turn"] == 1
        if bad != "":
            assert "invalid_session_id_replaced" in r["notes"]
    # an id that someone else is using is not reachable through a malformed variant of it
    o.process_message("hello", "victim")
    assert o.process_message("hello", "victim ")["session_id"] == "victim"


def test_sessions_expire_and_the_store_is_bounded():
    now = [0.0]
    store = SessionStore(max_sessions=3, ttl_s=10, clock=lambda: now[0])
    s, _ = store.open("a")
    store.update(s, "x", "no_rule_matched", True)
    now[0] = 11
    s2, _ = store.open("a")
    assert s2.turns == 0 and s2.awaiting_emergency_clarification is False
    for i in range(6):
        store.open(f"id{i}")
    assert len(store) == 3 and store.peek("id0") is None and store.peek("id5") is not None


def test_the_module_function_process_message_uses_the_shared_orchestrator(monkeypatch):
    o, _ = build(nlp=lambda m: nlp_result("general_conversation"))
    monkeypatch.setattr(orch_mod, "_orchestrator", o)
    r = process_message("hello", "mod")
    assert r["session_id"] == "mod" and r["intent"] == "general_conversation"


# ============================================================================================ 14-15. no diagnosis, no fabricated citation, no unneeded personal data
BATTERY = [("I have a headache and fever since yesterday", nlp_result("symptom_report", ["headache", "fever"], duration=["since yesterday"])), ("What causes migraines?", nlp_result("medical_question")),
           ("hello", nlp_result("general_conversation")), ("asdf", nlp_result("unknown")), ("find a hospital", nlp_result("hospital_search")), ("I don't have a fever", {**nlp_result("symptom_report", ["fever"]), "symptom_status": "only_negated"})]
DIAGNOSING = re.compile(r"\byou (?:probably |likely |definitely |may well |must )?(?:have|are suffering from|are having)\b(?! to\b)|\byou(?:'re| are) (?:safe|fine|healthy|ok|okay)\b|\bnothing to worry\b|"
                        r"\bno need to (?:see|visit|call)\b|\byou (?:do not|don't) have\b|\bdiagnos(?:is|ed) (?:is|as)\b", re.I)


@pytest.mark.parametrize("message,nlp", BATTERY)
def test_no_diagnosis_or_all_clear_is_presented_in_any_reply(message, nlp):
    o, _ = build(nlp=lambda m: nlp, ml=lambda m: PREDICT, rag=lambda q: rag_result("It can have several causes and a doctor can tell which. [1]"))
    r = o.process_message(message)
    text = r["response"] + " " + (r["safety_notice"] or "")
    assert not DIAGNOSING.search(text), text
    if r["ml_classification"] and r["ml_classification"].get("category"):
        assert "not a diagnosis" in text


def test_the_orchestrator_only_returns_sources_that_rag_returned():
    o, _ = build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result("No source here.", sources=[], answered=False, gen="no_support"))
    r = o.process_message("What is glaucoma?")
    assert r["sources"] == [] and "Sources:" not in r["response"] and "http" not in r["response"]


def test_only_the_question_or_symptom_names_are_sent_to_rag_and_the_llm_never_sees_the_session():
    seen = []
    o, _ = build(nlp=lambda m: nlp_result("symptom_report", ["fever"]), ml=lambda m: ABSTAIN, rag=lambda q: (seen.append(q), rag_result())[1])
    o.process_message("I am Asha Rao, age 34, phone 9999999999, and I have a fever", "private-session-1")
    assert len(seen) == 1 and "Asha" not in seen[0] and "9999999999" not in seen[0] and "private-session-1" not in seen[0] and "fever" in seen[0]


def test_logging_never_contains_the_message_text(caplog):
    o, _ = build(nlp=lambda m: nlp_result("general_conversation"))
    with caplog.at_level(logging.DEBUG, logger="healthcare"):
        o.process_message("my secret symptom is a purple elbow", "s9")
        o.process_message(EMERGENCY, "s9")
        build(emergency=lambda m: (_ for _ in ()).throw(RuntimeError("x purple")))[0].process_message("my secret symptom is a purple elbow")
    assert "purple" not in caplog.text.replace("x purple", "") and "elbow" not in caplog.text and "chest pain" not in caplog.text


# ============================================================================================ API route
def make_client(orch=None, rate=0):
    app = create_app(settings=Settings(warmup=False, rate_limit_per_min=rate), probe_ollama=False)
    app.state.assistant_orchestrator = orch or build(nlp=lambda m: nlp_result("medical_question"), rag=lambda q: rag_result())[0]
    return TestClient(app)


def test_the_endpoint_returns_the_documented_shape():
    c = make_client()
    r = c.post("/api/assistant/message", json={"message": "What are the common symptoms of dengue?", "session_id": "session_123"})
    assert r.status_code == 200
    b = r.json()
    for key in ("success", "response", "intent", "emergency_detected", "risk_level", "sources", "requires_clarification", "requires_urgent_attention", "status", "session_id", "disclaimer", "emergency_check", "components"):
        assert key in b
    assert b["success"] is True and b["intent"] == "medical_question" and b["emergency_detected"] is False and b["session_id"] == "session_123" and b["sources"][0]["url"] == "https://who.int/dengue"
    assert r.headers["cache-control"] == "no-store"


def test_the_endpoint_returns_the_emergency_shape_and_never_calls_downstream():
    c = make_client(build()[0])
    b = c.post("/api/assistant/message", json={"message": EMERGENCY}).json()
    assert b["success"] is True and b["emergency_detected"] is True and b["risk_level"] == "emergency" and b["requires_urgent_attention"] is True and b["sources"] == [] and re.fullmatch(r"s_[0-9a-f]{24}", b["session_id"])


def test_the_endpoint_rejects_empty_messages_with_422_and_unknown_fields():
    c = make_client()
    for body in ({"message": ""}, {"message": "   "}):
        r = c.post("/api/assistant/message", json=body)
        assert r.status_code == 422 and r.json()["error"]["code"] == "empty_message" and r.json()["success"] is False
    assert c.post("/api/assistant/message", json={"message": "hi", "extra": 1}).status_code == 422
    assert c.post("/api/assistant/message", json={}).status_code == 422
    assert c.post("/api/assistant/message", json={"message": 5}).status_code == 422


def test_the_endpoint_answers_503_with_the_safe_text_when_the_emergency_engine_is_down():
    c = make_client(build(emergency=lambda m: (_ for _ in ()).throw(RuntimeError("down")))[0])
    r = c.post("/api/assistant/message", json={"message": "What is glaucoma?"})
    assert r.status_code == 503 and r.json()["status"] == "emergency_check_unavailable" and "NOT checked" in r.json()["response"] and r.json()["success"] is False


def test_the_rate_limit_never_blocks_an_emergency_but_does_block_other_requests():
    c = make_client(rate=2)
    for _ in range(2):
        assert c.post("/api/assistant/message", json={"message": "What is glaucoma?"}).status_code == 200
    assert c.post("/api/assistant/message", json={"message": "What is glaucoma?"}).status_code == 429
    e = c.post("/api/assistant/message", json={"message": EMERGENCY})
    assert e.status_code == 200 and e.json()["emergency_detected"] is True


def test_the_endpoint_does_not_echo_the_message_in_errors_or_logs(caplog):
    c = make_client()
    with caplog.at_level(logging.DEBUG):
        r = c.post("/api/assistant/message", json={"message": "my purple elbow hurts", "bogus": 1})
        c.post("/api/assistant/message", json={"message": "my purple elbow hurts"})
    assert "purple" not in r.text and "purple" not in caplog.text


def test_the_assistant_and_the_routes_beside_it_are_registered():
    app = create_app(settings=Settings(warmup=False), probe_ollama=False)
    paths = {r.path for r in app.routes}
    assert {"/api/assistant/message", "/api/emergency/detect", "/api/nlp/process", "/api/rag/ask", "/api/hospitals/nearby", "/api/health"} <= paths


# ============================================================================================ independence and secrets
def _imports(path: Path) -> set[str]:
    out = set()
    for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom):
            out.add(("." * n.level) + (n.module or ""))
        elif isinstance(n, ast.Import):
            out.update(a.name for a in n.names)
    return out


def test_the_assistant_package_reaches_the_phases_only_through_their_public_interfaces_and_the_llm_only_through_rag():
    src = list((ROOT / "backend" / "app" / "assistant").glob("*.py"))
    assert {p.name for p in src} >= {"assistant_orchestrator.py", "session_store.py", "responses.py", "__init__.py"}
    allowed = {"..emergency.emergency_detector", "..emergency", "..nlp.nlp_pipeline", "..ml.predict", "..rag.rag_pipeline", "..rag.response_generator", "..core.config"}
    for p in src:
        for imp in _imports(p):
            if imp.startswith(".."):
                assert imp in allowed, f"{p.name} imports {imp}"
            assert "llm" not in imp.lower() and "anthropic" not in imp and "ollama" not in imp.lower() and "api" not in imp.split("."), f"{p.name} imports {imp}"


def test_no_earlier_phase_imports_the_assistant_package():
    for pkg in ("emergency", "ml", "nlp", "rag", "llm", "auth"):
        for p in (ROOT / "backend" / "app" / pkg).rglob("*.py"):
            assert not any("assistant" in i.split(".")[-1] and "llm" not in i for i in _imports(p) if i.startswith("..assistant") or i.endswith("app.assistant")), p


def test_no_secret_is_hardcoded_in_the_assistant_files():
    for p in list((ROOT / "backend" / "app" / "assistant").glob("*.py")) + [ROOT / "backend" / "app" / "api" / "assistant_routes.py"]:
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"sk-[A-Za-z0-9_-]{16,}|api[_-]?key\s*=\s*[\"'][^\"']+[\"']|ANTHROPIC_API_KEY\s*=", text, re.I), p


def test_the_phase_interfaces_the_orchestrator_depends_on_exist_with_the_expected_signatures():
    import inspect

    from backend.app.ml.predict import predict_symptom_category
    from backend.app.nlp.nlp_pipeline import process_user_message
    from backend.app.rag.rag_pipeline import RAGPipeline as P
    assert list(inspect.signature(detect_emergency).parameters)[:1] == ["user_message"]
    assert list(inspect.signature(process_user_message).parameters)[:1] and list(inspect.signature(predict_symptom_category).parameters)[:1] == ["text"]
    assert list(inspect.signature(P.ask).parameters)[:2] == ["self", "question"]


def test_warm_up_loads_the_components_without_calling_the_language_model_and_never_raises():
    o, calls = build(nlp=lambda m: nlp_result("general_conversation"), ml=lambda m: ABSTAIN, rag=lambda q: rag_result())
    done = o.warm()
    assert done == {"nlp": "ready", "ml": "ready", "rag": "ready"} and names(calls) == ["nlp", "ml"]          # an injected RAG is left alone; nothing is asked of any model here
    broken, _ = build(nlp=lambda m: (_ for _ in ()).throw(RuntimeError("x")), ml=lambda m: ABSTAIN, rag=lambda q: rag_result())
    assert broken.warm()["nlp"] == "failed:RuntimeError"
