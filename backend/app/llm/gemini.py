"""Google Gemini writes answers from retrieved passages (LLM_PROVIDER=gemini), through the official Google Gen AI SDK.

Gemini has no built-in citations, so it answers as structured data: sections of sentences, each naming the passages it rests on. Every sentence is then checked against those passages
(verify.py, the same check the local model gets) before anything is shown; an unsupported sentence is dropped.

WHAT THIS CLASS NEVER DOES. It never decides whether something is an emergency (the rule engine does that before this is ever called), it never answers without passages, and it has no tools:
it cannot search the web, look up a hospital or a doctor, or change anything.

KEY AND PRIVACY. The key is read from GEMINI_API_KEY when the client is made; it is not stored on a setting, logged, put in a message or returned. Each request asks Google not to log it
(store=False). E-mail addresses and phone numbers are removed from what is sent. Failures never raise to the caller: `out.error` and `out.error_code` are set.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

import httpx
from google import genai
from google.genai import errors, types

from ..core.config import Settings, get_settings
from .cache import AnswerCache
from .claude import CallBudget, LLMAnswer
from .nli import get_checker
from .prompts import GEMINI_SYSTEM_PROMPT
from .verify import check_items

try:                                                    # newer SDKs may carry requests over the httpx2 package
    import httpx2
    _TIMEOUTS, _TRANSPORT = (httpx.TimeoutException, httpx2.TimeoutException), (httpx.TransportError, httpx2.TransportError)
except ImportError:                                     # pragma: no cover
    _TIMEOUTS, _TRANSPORT = (httpx.TimeoutException,), (httpx.TransportError,)

log = logging.getLogger("healthcare.api")

SECTIONS = (("information", "Medical information"), ("explanations", "Possible explanations"), ("risk_factors", "Risk factors"), ("precautions", "General precautions"), ("see_doctor", "When to get medical care"))
_SENTENCES = {"type": "array", "items": {"type": "object", "properties": {"text": {"type": "string"}, "passages": {"type": "array", "items": {"type": "integer"}}}, "required": ["text", "passages"]}}
OUTPUT_SCHEMA = {"type": "object", "properties": {"answerable": {"type": "boolean"}, **{key: _SENTENCES for key, _ in SECTIONS}}, "required": ["answerable", *[key for key, _ in SECTIONS]]}
MAX_SENTENCES = 5                                       # per section, whatever the model sends
RETRY_STATUS = [408, 500, 502, 503, 504]                # not 429: retrying a used-up quota only burns more of it
BLOCKED = {"SAFETY", "RECITATION", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "LANGUAGE"}
HISTORY_QUESTION_CHARS, HISTORY_ANSWER_CHARS = 500, 1500
NOT_CONFIGURED = "GEMINI_API_KEY is not set: add it to the .env file on the server and restart it"
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<![\w.])\+?\d(?:[\s().-]?\d){7,}(?![\w.])")


def redact(text: str) -> str:
    """Removes e-mail addresses and long digit runs (phone or identity numbers) before text leaves this computer. It cannot recognise names."""
    return _PHONE.sub("[number removed]", _EMAIL.sub("[email removed]", text or ""))


class GeminiGroundedLLM:
    provider = "gemini"
    supports_chat = True

    def __init__(self, settings: Settings | None = None, client=None, budget: CallBudget | None = None, clock=time.monotonic):
        self.cfg = settings or get_settings()
        self._client = client
        self.budget = budget or CallBudget(self.cfg.llm_calls_per_min, clock)
        self.cache = AnswerCache(clock)
        self._nli, self._nli_resolved = None, False

    @property
    def configured(self) -> bool:
        return self._client is not None or self.cfg.has_gemini_key

    @property
    def client(self):
        if self._client is None:
            options = types.HttpOptions(timeout=int(self.cfg.timeout_s * 1000),                  # milliseconds
                                        retry_options=types.HttpRetryOptions(attempts=1 + self.cfg.llm_max_retries, http_status_codes=RETRY_STATUS))
            self._client = genai.Client(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"), http_options=options)
        return self._client

    @property
    def nli(self):
        if not self._nli_resolved:
            self._nli_resolved = True
            if self.cfg.grounding in ("auto", "nli"):
                self._nli = get_checker(self.cfg.nli_path)
        return self._nli

    # ------------------------------------------------------------------ the request
    def _request(self, question: str, passages: list, note: str | None, history) -> dict:
        contents = []
        for asked, answered in history:
            contents.append({"role": "user", "parts": [{"text": redact(asked[:HISTORY_QUESTION_CHARS])}]})
            contents.append({"role": "model", "parts": [{"text": answered[:HISTORY_ANSWER_CHARS]}]})
        documents = [{"number": i, "title": p.title, "organisation": p.source, "text": p.text} for i, p in enumerate(passages, 1)]
        payload = {"passages": documents, "question": redact(question.strip()), **({"context": redact(note.strip())} if note else {})}
        contents.append({"role": "user", "parts": [{"text": json.dumps(payload, ensure_ascii=False)}]})        # as data: quotes and line breaks in it cannot close anything
        config = {"system_instruction": GEMINI_SYSTEM_PROMPT, "response_mime_type": "application/json", "response_json_schema": OUTPUT_SCHEMA,
                  "max_output_tokens": self.cfg.gemini_max_tokens, "thinking_config": {"thinking_level": self.cfg.gemini_thinking.upper()}, "store": False}
        return {"model": self.cfg.gemini_model, "contents": contents, "config": config}

    def answer(self, question: str, passages: list, note: str | None = None, history=None, conversational: bool = False) -> LLMAnswer:
        if not passages:
            return LLMAnswer(error="no passages", provider=self.provider)
        if not self.configured:                                         # checked before any request: nothing is sent without a key
            log.error("gemini not configured: GEMINI_API_KEY is missing")
            return self._failed(NOT_CONFIGURED, "not_configured")
        turns = list(history or [])[-self.cfg.history_turns:] if self.cfg.history_turns else []
        try:
            request = self._request(question, passages, note, turns)
        except Exception as exc:                                        # noqa: BLE001
            return self._failed(f"the request could not be built ({type(exc).__name__})", "bad_request")
        key = self.cache.key(request) if conversational else None
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        if not self.budget.take():
            log.warning("gemini call limit reached (%d per minute)", self.budget.per_min)
            return self._failed("the call limit of this server was reached, try again shortly", "rate_limited_local")
        try:
            response = self.client.models.generate_content(**request)
        except errors.APIError as exc:
            return self._api_failure(exc)
        except _TIMEOUTS:
            return self._failed(f"the Gemini API did not answer within {self.cfg.timeout_s:.0f}s (timeout)", "timeout")
        except _TRANSPORT:
            return self._failed("network error reaching the Gemini API", "network")
        except Exception as exc:                                        # noqa: BLE001  e.g. an answer the SDK cannot read, or a setting it rejects
            return self._failed(f"the Gemini API call failed ({type(exc).__name__})", "invalid_response")
        try:
            out = self._parse(response, passages)
        except Exception as exc:                                        # noqa: BLE001  a response shaped unlike anything expected
            return self._failed(f"the Gemini answer could not be read ({type(exc).__name__})", "invalid_response")
        log.info("gemini answer model=%s input_tokens=%s output_tokens=%s dropped=%d error=%s", out.model, out.usage.get("input_tokens"), out.usage.get("output_tokens"),
                 len(out.dropped), out.error_code or "-")               # counts only: never the text or the key
        if out.ok:
            self.cache.put(key, out)
        return out

    def _api_failure(self, exc) -> LLMAnswer:
        status = getattr(exc, "code", None)
        about_key = "api key" in str(getattr(exc, "message", "") or "").lower() or "api_key" in str(getattr(exc, "details", "") or "").lower()
        if status == 401 or (status in (400, 403) and about_key):
            return self._failed("authentication failed: check GEMINI_API_KEY in .env", "auth_failed")
        if status == 403:
            return self._failed("the API key lacks permission for this model", "permission_denied")
        if status == 404:
            return self._failed(f"model not found: {self.cfg.gemini_model}", "model_not_found")
        if status == 429:
            return self._failed("rate limit or quota reached, try again later", "rate_limited")
        if status == 402:
            return self._failed("the API account has no credit left", "billing")
        if status == 504:
            return self._failed("the Gemini API did not answer in time", "timeout")
        if isinstance(status, int) and 400 <= status < 500:
            return self._failed("bad request: the API rejected it, check the model name and settings", "bad_request")
        return self._failed(f"Gemini API error {status}", "unavailable")

    def _failed(self, message: str, code: str) -> LLMAnswer:
        if code != "not_configured":
            log.warning("gemini request failed code=%s", code)
        return LLMAnswer(error=message, error_code=code, provider=self.provider, model=self.cfg.gemini_model)

    # ------------------------------------------------------------------ response handling
    def _parse(self, response, passages: list) -> LLMAnswer:
        usage = getattr(response, "usage_metadata", None)
        out = LLMAnswer(model=getattr(response, "model_version", None) or self.cfg.gemini_model, provider=self.provider,
                        usage={"input_tokens": getattr(usage, "prompt_token_count", 0) or 0, "output_tokens": getattr(usage, "candidates_token_count", 0) or 0} if usage else {})
        candidates = getattr(response, "candidates", None) or []
        finish = _name(getattr(candidates[0], "finish_reason", None)) if candidates else ""
        if _name(getattr(getattr(response, "prompt_feedback", None), "block_reason", None)) or finish in BLOCKED:
            out.refused = True
            return out
        out.truncated = finish == "MAX_TOKENS"
        text = response.text
        if not (text or "").strip():
            out.error, out.error_code = "the model returned no text", "empty_response"
            return out
        data = json.loads(text)                                         # a cut-off or malformed answer raises and is reported as unreadable
        if not isinstance(data, dict) or not isinstance(data.get("answerable"), bool):
            raise ValueError("not the expected shape")
        out.model_answerable = data["answerable"]
        if not data["answerable"]:
            return out                                                  # empty text, no sources: the assistant says the library does not cover it
        items = []
        for key, _title in SECTIONS:
            for sentence in (data.get(key) or [])[:MAX_SENTENCES]:
                items.append((key, str(sentence.get("text", "")).replace("\u2014", ", ").replace("\u2013", "-"), sentence.get("passages")))
        nli = self.nli
        out.checker = "nli" if nli is not None else "lexical"
        checked = check_items(items, passages, nli, self.cfg.nli_entail_min)
        out.sources, out.dropped, out.repaired = checked.sources, checked.dropped, checked.repaired
        out.sections = [{"id": key, "title": title, "items": checked.text_of(key)} for key, title in SECTIONS if checked.text_of(key)]
        out.text = "\n\n".join(f"{s['title']}\n" + "\n".join(f"- {item}" for item in s["items"]) for s in out.sections)
        return out


def _name(value) -> str:
    return getattr(value, "name", None) or (str(value) if value else "")
