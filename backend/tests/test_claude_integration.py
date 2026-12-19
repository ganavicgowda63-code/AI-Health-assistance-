"""The Claude API integration of the chat assistant (LLM_PROVIDER=anthropic).

WHAT PASSING MEANS. With a stand-in for the Anthropic client, the real orchestrator, emergency engine, NLP, RAG pipeline and generator behave as documented in docs/assistant/claude_api_integration.md: Claude is
called only after the emergency check and only with retrieved passages, failures degrade to the source passage with a plain reason, fallbacks are disclosed, and the key never leaves the server's
environment. NO REAL API CALL IS MADE (see conftest.py), so nothing here shows what a real Claude model would write, and nothing is medically validated.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace as NS

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from backend.app.assistant import assistant_orchestrator as orch_mod
from backend.app.assistant.assistant_orchestrator import AssistantOrchestrator, is_follow_up
from backend.app.assistant.session_store import SessionStore
from backend.app.core.config import Settings, get_settings
from backend.app.emergency.emergency_detector import detect_emergency
from backend.app.main import create_app
from backend.app.nlp.nlp_pipeline import process_user_message
from backend.app.rag.rag_pipeline import RAGPipeline
from backend.app.rag.response_generator import LLM_MESSAGES, ResponseGenerator, question_guard, strip_unlisted_urls
from backend.app.rag.retriever import RetrievalResult, RetrievedChunk
from backend.app.llm import GroundedLLM, LLMAnswer, prompts
from backend.app.llm.claude import CACHE_TTL_S, CallBudget, FallbackLLM, get_llm
from backend.app.llm.ollama import OllamaGroundedLLM

ROOT = Path(__file__).resolve().parents[2]
FAKE_KEY = "sk-ant-test-0000-not-a-real-key"
PASSAGE = "Asthma is a long-term condition of the airways. Common symptoms are wheezing, coughing and shortness of breath."
URL = "https://www.nhs.uk/conditions/asthma/"
CITED = "Common symptoms are wheezing, coughing and shortness of breath."
ABSTAIN = {"predicted_category": None, "abstained": True, "abstain_reason": "low_confidence", "model_name": "linear_svm"}
EMERGENCIES = ["I have severe chest pain", "Someone is unconscious.", "I cannot breathe properly.", "My face is drooping and I cannot speak properly."]


def chunk(i=1, text=PASSAGE, url=URL):
    return RetrievedChunk(chunk_id=f"d{i}::000", document_id=f"d{i}", text=text, title="Asthma", source="NHS", source_url=url, similarity=0.9, rank=i, last_updated="2025-01-10")


def block(text, cited=(0,), cited_text=CITED):
    return NS(type="text", text=text, citations=[NS(document_index=i, cited_text=cited_text) for i in cited] or None)


def response(*blocks, stop="end_turn", model="claude-opus-5-5"):
    return NS(content=list(blocks) or [block("Asthma often causes wheezing and coughing.")], stop_reason=stop, model=model, usage=NS(input_tokens=100, output_tokens=20), _request_id="req_test")


class FakeClient:
    """Stands in for anthropic.Anthropic: records every request; returns `responses` in turn (the last one repeats) or raises `exc`."""

    def __init__(self, *responses, exc=None, events=None):
        self.calls, self._responses, self._exc, self._events = [], list(responses) or [response()], exc, events
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **request):
        self.calls.append(request)
        if self._events is not None:
            self._events.append("claude")
        if self._exc is not None:
            raise self._exc
        return self._responses[min(len(self.calls), len(self._responses)) - 1]


class FakeRetriever:
    def __init__(self, hits=None, status="success"):
        self.queries, self.hits, self.status = [], hits if hits is not None else [chunk()], status

    def retrieve(self, query, top_k=None):
        self.queries.append(query)
        return RetrievalResult(self.status, query=query, hits=self.hits if self.status == "success" else [], reason="" if self.status == "success" else "nothing close enough")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def settings(**over):
    return Settings(**{"provider": "anthropic", "llm_calls_per_min": 0, **over})


def build(client=None, cfg=None, llm=None, retriever=None, emergency=detect_emergency, ml=None, **kw):
    """The real assistant in Claude mode, with a fake client and a fake retriever."""
    cfg = cfg or settings()
    client = client or FakeClient()
    llm = llm or GroundedLLM(cfg, client=client)
    retriever = retriever or FakeRetriever()
    pipeline = RAGPipeline(retriever=retriever, generator=ResponseGenerator(llm=llm, concurrency=2))
    o = AssistantOrchestrator(emergency=emergency, nlp=process_user_message, ml=ml or (lambda m: ABSTAIN), rag=lambda q, **extra: pipeline.ask(q, **extra), guard=question_guard,
                              conversational=True, remember_turns=cfg.history_turns, **kw)
    return NS(o=o, client=client, retriever=retriever, llm=llm)


def sent_text(request) -> str:
    return request["messages"][-1]["content"][-1]["text"]


def api_error(cls, status):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("PROVIDER-DETAIL-boom", response=httpx2.Response(status, request=req), body=None)


REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
FAILURES = [
    (api_error(anthropic.AuthenticationError, 401), "auth_failed"),
    (api_error(anthropic.PermissionDeniedError, 403), "permission_denied"),
    (api_error(anthropic.NotFoundError, 404), "model_not_found"),
    (api_error(anthropic.BadRequestError, 400), "bad_request"),
    (api_error(anthropic.RateLimitError, 429), "rate_limited"),
    (anthropic.APITimeoutError(request=REQUEST), "timeout"),
    (anthropic.APIConnectionError(request=REQUEST), "network"),
    (api_error(anthropic.InternalServerError, 500), "unavailable"),
    (ValueError("PROVIDER-DETAIL-boom"), "invalid_response"),
]


# ============================================================================================ success, context, sources
def test_a_successful_answer_is_written_by_claude_from_the_retrieved_passage():
    s = build()
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["status"] == "answered" and r["answered"] is True and r["degraded"] is False and len(s.client.calls) == 1
    assert "Asthma often causes wheezing and coughing. [1]" in r["response"]
    assert r["llm"] == {"provider": "anthropic", "model": "claude-opus-5-5", "status": "ok", "fallback_from": None, "fallback_reason": None, "cached": False}
    assert r["components"]["llm"] == "used" and r["risk_level"] == "no_rule_matched" and r["safety_notice"] and r["disclaimer"]


def test_claude_receives_the_retrieved_passages_with_citations_and_the_chat_rules():
    s = build(retriever=FakeRetriever([chunk(1), chunk(2, "Triggers include dust and smoke.", "https://medlineplus.gov/asthma.html")]))
    s.o.process_message("What are the symptoms of asthma?", "a")
    req = s.client.calls[0]
    docs = [c for c in req["messages"][-1]["content"] if c["type"] == "document"]
    assert [d["source"]["data"] for d in docs] == [PASSAGE, "Triggers include dust and smoke."]
    assert [d["context"] for d in docs] == [URL, "https://medlineplus.gov/asthma.html"] and all(d["citations"] == {"enabled": True} for d in docs)
    assert sent_text(req) == "Question: What are the symptoms of asthma?"
    assert req["system"] == prompts.CHAT_SYSTEM_PROMPT and len(req["messages"]) == 1
    assert req["model"] == "claude-opus-5-5" and req["max_tokens"] == 8000 and not {"temperature", "top_p", "top_k", "thinking", "tools"} & set(req)
    for rule in ("diagnos", "dose", "never", "emergency"):
        assert rule in req["system"].lower()


def test_only_cited_retrieved_sources_are_attributed_and_invented_links_are_removed():
    said = "Asthma often causes wheezing. See https://invented.example.org/cure for more."
    s = build(FakeClient(response(block(said, cited=(0, 7)))), retriever=FakeRetriever([chunk(1), chunk(2, "Another passage.", "https://example.invalid/other")]))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert [(x["n"], x["url"], x["organization"]) for x in r["sources"]] == [(1, URL, "NHS")]
    assert "invented.example.org" not in json.dumps(r) and "[8]" not in r["response"] and URL in r["response"]


def test_a_link_that_is_in_the_sources_is_kept():
    assert strip_unlisted_urls(f"Read {URL} today.", URL.lower()) == f"Read {URL} today."
    assert "evil" not in strip_unlisted_urls("More (www.evil.example) here.", URL.lower())


def test_an_answer_without_a_citation_is_never_shown():
    s = build(FakeClient(response(block("Asthma is cured by drinking warm water.", cited=()))))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["status"] == "no_support" and r["answered"] is False and r["sources"] == [] and "warm water" not in json.dumps(r)


def test_claude_is_not_called_when_nothing_relevant_is_retrieved():
    s = build(retriever=FakeRetriever(status="no_relevant_results"))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert s.client.calls == [] and r["status"] == "no_support" and "llm" not in r


def test_dashes_are_replaced_and_line_breaks_are_kept():
    s = build(FakeClient(response(block("General information\n- wheezing — a whistling sound\n- coughing for 2–3 weeks"))))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert "General information\n- wheezing, a whistling sound\n- coughing for 2-3 weeks [1]" in r["response"] and "—" not in r["response"]


def test_a_cut_off_answer_says_so():
    s = build(FakeClient(response(block("Asthma often causes wheezing."), stop="max_tokens")))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert "answer_cut_off" in [w["code"] for w in r["warnings"]]


# ============================================================================================ configuration and the key
def test_without_a_key_nothing_is_sent_and_the_reason_is_clear(monkeypatch, caplog):
    def never(*a, **k):
        raise AssertionError("no client may be built without a key")
    monkeypatch.setattr(anthropic, "Anthropic", never)
    s = build(llm=GroundedLLM(settings()))
    with caplog.at_level(logging.INFO):
        r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["status"] == "degraded_llm_unavailable" and r["degraded"] is True and r["llm"]["status"] == "not_configured"
    assert PASSAGE in r["response"] and r["sources"][0]["url"] == URL
    assert {"code": "llm_not_configured", "message": LLM_MESSAGES["not_configured"]} in r["warnings"]
    assert "ANTHROPIC_API_KEY is missing" in caplog.text


def test_the_key_is_read_by_the_sdk_only_and_timeouts_come_from_the_settings(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    llm = GroundedLLM(settings(timeout_s=7.0, llm_max_retries=0))
    assert llm.configured and llm.client.timeout == 7.0 and llm.client.max_retries == 0 and llm.client.api_key == FAKE_KEY
    assert FAKE_KEY not in repr(llm.cfg) and FAKE_KEY not in repr(vars(llm))


def test_model_and_limits_are_configurable_from_the_environment(monkeypatch):
    assert get_settings().model == "claude-opus-5-5"
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_MODEL", " claude-sonnet-5-5 ")
    monkeypatch.setenv("ANTHROPIC_MAX_TOKENS", "1200")
    monkeypatch.setenv("LLM_HISTORY_TURNS", "99")
    cfg = get_settings()
    assert (cfg.provider, cfg.model, cfg.max_tokens, cfg.history_turns) == ("anthropic", "claude-sonnet-5-5", 1200, 10)
    req = GroundedLLM(cfg, client=FakeClient())._request("Question: x", [chunk()])
    assert req["model"] == "claude-sonnet-5-5" and req["max_tokens"] == 1200 and req["fallbacks"] == "default"


@pytest.mark.parametrize("model, effort, fallback", [("claude-opus-5-5", True, True), ("claude-sonnet-5-5", True, True), ("claude-haiku-5-5", True, False), ("claude-haiku-4-5", False, False)])
def test_request_options_match_what_the_chosen_model_accepts(model, effort, fallback):
    req = GroundedLLM(settings(model=model), client=FakeClient())._request("Question: x", [chunk()])
    assert ("output_config" in req) is effort and ("fallbacks" in req) is fallback and ("betas" in req) is fallback


def test_the_refusal_fallback_can_be_switched_off():
    assert "fallbacks" not in GroundedLLM(settings(use_fallbacks=False), client=FakeClient())._request("Question: x", [chunk()])


# ============================================================================================ errors
@pytest.mark.parametrize("exc, code", FAILURES, ids=[c for _, c in FAILURES])
def test_every_api_failure_shows_the_source_passage_and_a_plain_reason(exc, code, caplog):
    s = build(FakeClient(exc=exc))
    with caplog.at_level(logging.INFO):
        r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["success"] is True and r["status"] == "degraded_llm_unavailable" and r["answered"] is False and r["degraded"] is True
    assert r["llm"]["status"] == code and {"code": "llm_" + code, "message": LLM_MESSAGES[code]} in r["warnings"]
    assert PASSAGE in r["response"] and r["sources"][0]["url"] == URL
    assert "PROVIDER-DETAIL" not in json.dumps(r) and "PROVIDER-DETAIL" not in caplog.text and "Traceback" not in caplog.text


@pytest.mark.parametrize("reply, code", [(response(block("   ", cited=())), "empty_response"), (NS(content=None, stop_reason="end_turn", model="m", usage=None), "invalid_response"),
                                         (NS(), "invalid_response")])
def test_empty_and_unreadable_responses_are_failures_not_answers(reply, code):
    s = build(FakeClient(reply))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["status"] == "degraded_llm_unavailable" and r["llm"]["status"] == code and PASSAGE in r["response"]


def test_a_refusal_is_not_shown_as_an_answer():
    s = build(FakeClient(response(block("partial text"), stop="refusal")))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["status"] == "no_support" and r["llm"]["status"] == "refused" and "partial text" not in json.dumps(r)


# ============================================================================================ cost controls
def test_the_server_wide_call_limit_stops_further_paid_calls():
    clock, client = Clock(), FakeClient()
    cfg = settings(llm_calls_per_min=2)
    llm = GroundedLLM(cfg, client=client, clock=clock)
    codes = [llm.answer(f"question {i}", [chunk()]).error_code for i in range(3)]
    assert codes == [None, None, "rate_limited_local"] and len(client.calls) == 2
    clock.now += 61
    assert llm.answer("later", [chunk()]).ok and len(client.calls) == 3


def test_every_part_of_the_server_shares_one_call_limit():
    cfg = Settings(provider="anthropic", llm_calls_per_min=7)
    assert get_llm(cfg).budget is get_llm(cfg).budget
    assert get_llm(Settings(provider="anthropic", llm_calls_per_min=7, llm_fallback="ollama")).primary.budget is get_llm(cfg).budget


def test_the_call_budget_can_be_switched_off():
    assert all(CallBudget(0).take() for _ in range(100))


def test_an_identical_chat_request_is_not_paid_for_twice_for_a_short_while():
    clock, client = Clock(), FakeClient()
    llm = GroundedLLM(settings(), client=client, clock=clock)
    first = llm.answer("What is asthma?", [chunk()], conversational=True)
    again = llm.answer("What is asthma?", [chunk()], conversational=True)
    assert len(client.calls) == 1 and first.cached is False and again.cached is True and again.text == first.text
    llm.answer("What is asthma?", [chunk(text="A different passage.")], conversational=True)
    assert len(client.calls) == 2                                                       # other passages: another request
    clock.now += CACHE_TTL_S + 1
    llm.answer("What is asthma?", [chunk()], conversational=True)
    assert len(client.calls) == 3


def test_failures_are_not_cached():
    client = FakeClient(exc=anthropic.APIConnectionError(request=REQUEST))
    llm = GroundedLLM(settings(), client=client)
    llm.answer("q", [chunk()], conversational=True)
    llm.answer("q", [chunk()], conversational=True)
    assert len(client.calls) == 2


def test_an_over_long_message_never_reaches_claude():
    s = build(max_chars=100)
    r = s.o.process_message("What is asthma? " * 20, "a")
    assert r["status"] == "rejected" and s.client.calls == []


@pytest.mark.parametrize("message", ["hello", "find hospitals near me", "I want to book a doctor appointment"])
def test_messages_that_need_no_writing_cost_nothing(message):
    s = build()
    r = s.o.process_message(message, "a")
    assert s.client.calls == [] and "llm" not in r


# ============================================================================================ follow-up questions
def test_a_follow_up_is_searched_with_the_earlier_topic_and_sent_with_the_earlier_turn():
    s = build()
    s.o.process_message("What is asthma?", "a")
    r = s.o.process_message("How is it treated?", "a")
    assert r["status"] == "answered" and "follow_up" in r["notes"] and r["intent"] == "medical_question"
    assert s.retriever.queries[-1] == "What is asthma? How is it treated?"
    req = s.client.calls[-1]
    assert [m["role"] for m in req["messages"]] == ["user", "assistant", "user"]
    assert req["messages"][0]["content"] == "What is asthma?" and req["messages"][1]["content"] == "Asthma often causes wheezing and coughing."      # no citation markers
    assert sent_text(req) == "Question: How is it treated?" and any(c["type"] == "document" for c in req["messages"][-1]["content"])


def test_only_a_few_recent_turns_are_sent_never_the_whole_conversation():
    s = build(cfg=settings(history_turns=2))
    s.o.process_message("What is asthma?", "a")
    for q in ("How is it treated?", "What causes it?", "Is it common?", "Can it go away?"):
        s.o.process_message(q, "a")
    req = s.client.calls[-1]
    assert len(req["messages"]) == 5 and "What is asthma?" not in json.dumps(req["messages"][:-1])
    assert s.retriever.queries[-1] == "What is asthma? Can it go away?"


def test_conversations_do_not_share_memory():
    s = build()
    s.o.process_message("What is asthma?", "a")
    s.o.process_message("How is it treated?", "b")
    assert len(s.client.calls[-1]["messages"]) == 1 and s.retriever.queries[-1] == "How is it treated?"


def test_with_history_switched_off_nothing_is_kept():
    s = build(cfg=settings(history_turns=0))
    s.o.process_message("What is asthma?", "a")
    s.o.process_message("How is it treated?", "a")
    assert len(s.client.calls[-1]["messages"]) == 1 and s.o.sessions.recall(s.o.sessions.peek("a")) == ([], None)


def test_by_default_the_assistant_keeps_no_message_text():
    o = AssistantOrchestrator(emergency=detect_emergency, nlp=process_user_message, rag=lambda q: {"success": True, "answered": True, "answer": "x", "sources": [], "retrieval_status": "success"})
    o.process_message("What is asthma?", "a")
    assert o.sessions.recall(o.sessions.peek("a")) == ([], None) and "asthma" not in repr(vars(o.sessions.peek("a"))).lower()


def test_memory_is_dropped_when_the_session_expires_or_is_pushed_out():
    clock = Clock()
    store = SessionStore(max_sessions=1, ttl_s=10, clock=clock)
    a, _ = store.open("a")
    store.remember(a, "q", "answer", "q", 3)
    store.open("b")
    assert store._memory == {}
    b = store.peek("b")
    store.remember(b, "q", "answer", "q", 3)
    store.remember(a, "late", "answer", "late", 3)                       # a session that is gone keeps nothing
    assert list(store._memory) == ["b"]
    clock.now += 11
    store.open("c")
    assert store._memory == {}


@pytest.mark.parametrize("text, expected", [("How is it treated?", True), ("And in children?", True), ("what about adults", True), ("What causes asthma?", False), ("thanks that helps", False)])
def test_follow_up_detection_is_narrow(text, expected):
    assert is_follow_up(text) is expected


# ============================================================================================ emergency priority
@pytest.mark.parametrize("message", EMERGENCIES)
def test_an_emergency_never_reaches_claude(message):
    s = build()
    r = s.o.process_message(message, "a")
    assert r["status"] == "emergency" and r["emergency_detected"] is True and r["response"] == detect_emergency(message)["message"]
    assert s.client.calls == [] and s.retriever.queries == [] and "llm" not in r and r["components"]["llm"] == "skipped"


def test_the_emergency_check_runs_before_claude_on_every_message():
    events = []

    def engine(m):
        events.append("emergency")
        return detect_emergency(m)
    s = build(FakeClient(events=events), emergency=engine)
    s.o.process_message("What is asthma?", "a")
    s.o.process_message("How is it treated?", "a")
    assert events == ["emergency", "claude", "emergency", "claude"]


def test_an_emergency_during_a_conversation_is_not_treated_as_a_follow_up_or_remembered():
    s = build()
    s.o.process_message("What is asthma?", "a")
    r = s.o.process_message("And now I cannot breathe properly, is it that?", "a")
    assert r["status"] == "emergency" and len(s.client.calls) == 1
    s.o.process_message("How is it treated?", "a")
    assert "breathe" not in json.dumps(s.client.calls[-1]["messages"])


def test_an_emergency_clarification_does_not_call_claude():
    s = build()
    r = s.o.process_message("I have mild chest pain", "a")
    assert r["status"] == "emergency_clarification" and s.client.calls == []


@pytest.mark.parametrize("engine", [lambda m: (_ for _ in ()).throw(RuntimeError("down")), lambda m: {"engine_error": True, "message": "The message was NOT checked."}, lambda m: None])
def test_when_the_emergency_check_fails_the_fail_safe_reply_is_returned_and_claude_is_not_called(engine):
    s = build(emergency=engine)
    r = s.o.process_message("What is asthma?", "a")
    assert r["status"] == "emergency_check_unavailable" and r["emergency_check_failed"] is True and r["risk_level"] == "unchecked" and s.client.calls == []


def test_claude_cannot_declare_someone_safe():
    for said in ("You are safe, there is nothing to worry about.", "You probably have asthma."):
        s = build(FakeClient(response(block(said))))
        r = s.o.process_message("What are the symptoms of asthma?", "a")
        assert r["answered"] is False and said not in r["response"] and r["safety_notice"]


# ============================================================================================ diagnosis, dosage, ML
@pytest.mark.parametrize("message", ["Do I have asthma? Please diagnose me", "What dose of paracetamol should I take?", "How many tablets should I take for a headache?"])
def test_diagnosis_and_dosage_requests_are_refused_without_calling_claude(message):
    s = build()
    r = s.o.process_message(message, "a")
    assert r["status"] == "refused_safety" and s.client.calls == []


def test_a_dosage_question_as_a_follow_up_is_refused_too():
    s = build()
    s.o.process_message("What is asthma?", "a")
    r = s.o.process_message("What dose of it should I take?", "a")
    assert r["status"] == "refused_safety" and len(s.client.calls) == 1


def test_a_dose_that_is_not_in_the_sources_is_never_shown():
    s = build(FakeClient(response(block("Adults usually take 400 mg of this medicine."))))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["answered"] is False and "400 mg" not in json.dumps(r)


def test_a_symptom_report_sends_the_symptom_names_and_forbids_a_diagnosis_and_keeps_ml_abstention():
    s = build()
    r = s.o.process_message("I have a cough and a runny nose for 3 days", "a")
    text = sent_text(s.client.calls[0])
    assert "reports these symptoms:" in text and "cough" in text and "Do not say or suggest what the person has." in text
    assert r["ml_classification"]["status"] == "abstained" and r["ml_classification"]["category"] is None and "experimental model" not in r["response"].lower()


def test_an_experimental_ml_category_is_labelled_by_the_assistant_and_not_handed_to_claude():
    predicted = {"predicted_category": "respiratory_marker", "abstained": False, "confidence": 0.9, "confidence_meaning": "a relative score", "model_name": "linear_svm"}
    s = build(ml=lambda m: predicted)
    r = s.o.process_message("I have a cough and a runny nose for 3 days", "a")
    assert "respiratory_marker" not in json.dumps(s.client.calls[0]) and "respiratory_marker" in r["response"]
    assert r["ml_classification"]["experimental"] is True and r["ml_classification"]["not_a_diagnosis"] is True


# ============================================================================================ the optional local fallback
class Backup:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def answer(self, question, passages, note=None):
        self.calls.append((question, passages, note))
        if self.error:
            return LLMAnswer(error=self.error)
        return LLMAnswer(text="Asthma often causes coughing [1].", sources=[{"n": 1, "cited_text": CITED}], model="qwen2.5:3b")


def test_the_local_fallback_answers_only_when_claude_fails_and_says_so():
    backup = Backup()
    cfg = settings(llm_fallback="ollama")
    claude = GroundedLLM(cfg, client=FakeClient(exc=api_error(anthropic.RateLimitError, 429)))
    s = build(cfg=cfg, llm=FallbackLLM(claude, backup))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["status"] == "answered" and len(backup.calls) == 1
    assert r["llm"] == {"provider": "ollama", "model": "qwen2.5:3b", "status": "ok", "fallback_from": "anthropic", "fallback_reason": "rate_limited", "cached": False}
    assert "llm_fallback" in [w["code"] for w in r["warnings"]] and r["sources"][0]["url"] == URL


def test_the_fallback_is_not_used_when_claude_succeeds_refuses_or_the_check_stops_the_message():
    for client in (FakeClient(), FakeClient(response(block("x"), stop="refusal"))):
        backup = Backup()
        s = build(client=client, llm=FallbackLLM(GroundedLLM(settings(), client=client), backup))
        s.o.process_message("What are the symptoms of asthma?", "a")
        s.o.process_message("I have severe chest pain", "a")
        s.o.process_message("What dose of paracetamol should I take?", "a")
        assert backup.calls == []


def test_an_unsafe_fallback_answer_is_rejected_by_the_same_checks():
    class Unsafe(Backup):
        def answer(self, question, passages, note=None):
            return LLMAnswer(text="You are safe [1].", sources=[{"n": 1, "cited_text": CITED}], model="qwen2.5:3b")
    s = build(llm=FallbackLLM(GroundedLLM(settings(), client=FakeClient(exc=anthropic.APIConnectionError(request=REQUEST))), Unsafe()))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["answered"] is False and "You are safe" not in r["response"]


def test_when_both_models_fail_the_claude_reason_is_reported():
    claude = GroundedLLM(settings(), client=FakeClient(exc=anthropic.APITimeoutError(request=REQUEST)))
    s = build(llm=FallbackLLM(claude, Backup(error="ollama is not running")))
    r = s.o.process_message("What are the symptoms of asthma?", "a")
    assert r["status"] == "degraded_llm_unavailable" and r["llm"]["status"] == "timeout" and r["llm"]["fallback_from"] is None


def test_the_provider_switch_builds_the_right_wrapper():
    assert isinstance(get_llm(Settings(provider="anthropic")), GroundedLLM)
    both = get_llm(Settings(provider="anthropic", llm_fallback="ollama"))
    assert isinstance(both, FallbackLLM) and isinstance(both.backup, OllamaGroundedLLM)
    assert isinstance(get_llm(Settings(provider="ollama", llm_fallback="ollama")), OllamaGroundedLLM)


@pytest.mark.parametrize("provider, conversational, turns", [("anthropic", True, 3), ("ollama", False, 0)])
def test_the_server_turns_conversation_memory_on_for_claude_only(monkeypatch, provider, conversational, turns):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    monkeypatch.setattr(orch_mod, "_orchestrator", None)
    o = orch_mod.get_orchestrator()
    assert (o.conversational, o.remember_turns) == (conversational, turns)


# ============================================================================================ the web API and secrets
def client_for(orchestrator, **cfg):
    app = create_app(settings=settings(warmup=False, rate_limit_per_min=0, **cfg), probe_ollama=False)
    app.state.assistant_orchestrator = orchestrator
    return TestClient(app)


def test_the_chat_endpoint_returns_the_claude_answer_sources_and_model_for_the_page(monkeypatch, caplog):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    s = build()
    http = client_for(s.o)
    with caplog.at_level(logging.DEBUG):
        res = http.post("/api/assistant/message", json={"message": "What are the symptoms of asthma?", "session_id": "web1"})
        follow = http.post("/api/assistant/message", json={"message": "How is it treated?", "session_id": "web1"})
        health = http.get("/api/health")
    body = res.json()
    assert res.status_code == 200 and body["answered"] and body["sources"][0]["url"] == URL and body["llm"]["provider"] == "anthropic"
    assert follow.status_code == 200 and "follow_up" in follow.json()["notes"]
    model = health.json()["components"]["language_model"]
    assert model == {"provider": "anthropic", "model": "claude-opus-5-5", "configured": True, "fallback": None}
    everything = res.text + follow.text + health.text + caplog.text + str(res.headers)
    assert FAKE_KEY not in everything and "sk-ant" not in everything
    assert "asthma" not in " ".join(r.getMessage() for r in caplog.records if r.name.startswith("healthcare")).lower()      # the app's own logs never hold the question


def test_health_reports_a_missing_key_without_revealing_anything():
    body = client_for(build().o, llm_fallback="ollama").get("/api/health").json()
    assert body["status"] == "degraded" and body["components"]["language_model"] == {"provider": "anthropic", "model": "claude-opus-5-5", "configured": False, "fallback": "ollama"}


def test_the_chat_endpoint_rejects_a_key_or_model_sent_by_the_browser():
    s = build()
    res = client_for(s.o).post("/api/assistant/message", json={"message": "What is asthma?", "api_key": FAKE_KEY})
    assert res.status_code == 422 and FAKE_KEY not in res.text and s.client.calls == []


def test_start_up_logs_a_configuration_error_and_makes_no_paid_call(monkeypatch, caplog):
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call at start-up")))
    monkeypatch.setattr(orch_mod, "_orchestrator", NS(warm=lambda: {"ok": True}))
    app = create_app(settings=settings(warmup=True), probe_ollama=False)
    with caplog.at_level(logging.ERROR, logger="healthcare.api"):
        with TestClient(app):
            for _ in range(200):
                if app.state.ready:
                    break
                __import__("time").sleep(0.02)
    assert app.state.ready is True and "ANTHROPIC_API_KEY is not set" in caplog.text


# ============================================================================================ repository hygiene
def test_env_files_are_ignored_and_the_example_holds_placeholders_only():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8-sig").split()
    assert ".env" in ignored and ".env.*" in ignored and "!.env.example" in ignored
    example = (ROOT / ".env.example").read_text(encoding="utf-8-sig")
    assert "ANTHROPIC_API_KEY=your_api_key_here" in example and "ANTHROPIC_MODEL=" in example
    assert not re.search(r"sk-ant-[A-Za-z0-9_-]{8,}", example)


def test_no_key_is_written_in_the_code_or_the_page():
    files = [p for folder, pattern in (("backend", "*.py"), ("frontend/js", "*.js"), ("scripts", "*.py"), ("docs", "*.md")) for p in (ROOT / folder).rglob(pattern) if "tests" not in p.parts]
    assert len(files) > 50
    for p in files:
        text = p.read_text(encoding="utf-8", errors="ignore")
        assert not re.search(r"sk-ant-[A-Za-z0-9_-]{8,}", text), p
        if p.suffix == ".js":
            assert "ANTHROPIC" not in text and "api.anthropic.com" not in text and "x-api-key" not in text.lower(), p
