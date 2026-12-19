"""Claude wrapper that writes answers grounded in retrieved passages, with native citations (Phase 8; the chat assistant uses it when LLM_PROVIDER=anthropic).

Each retrieved passage is sent as a plain-text `document` block with `citations` enabled. Claude's answer then carries
structured citations (document index + the exact quoted passage text), so every [n] marker in the final text is
verifiable, not something the model typed.

    llm = GroundedLLM()
    out = llm.answer("What causes glaucoma?", passages)     # passages: retrieved chunks
    out.text            # "Glaucoma is ... [1] ..."
    out.sources         # [{"n": 1, "title", "source", "url", "cited_text"}]
    out.error_code      # None, or a short code: not_configured, auth_failed, rate_limited, timeout, network, unavailable, empty_response ...

WHAT THIS CLASS NEVER DOES. It never decides whether something is an emergency (the rule engine does that, before this is ever called), and it never answers without passages.

KEY AND SETTINGS. The model, effort, token ceiling, timeout, retries and call limit come from backend/app/core/config.py (.env). The API key is read by the official SDK from the
environment (ANTHROPIC_API_KEY): it is never stored on this object, logged, put in a message or returned. Failures never raise to the caller: `out.error` and `out.error_code` are set and the
assistant shows the source passage instead (or the local model's answer, if LLM_FALLBACK=ollama, which is always disclosed).
"""
from __future__ import annotations

import logging
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field

import anthropic

from ..core.config import Settings, get_settings
from .cache import CACHE_TTL_S, AnswerCache  # noqa: F401  (CACHE_TTL_S is read by the tests)
from .prompts import CHAT_SYSTEM_PROMPT, SYSTEM_PROMPT

log = logging.getLogger("healthcare.api")

FALLBACK_BETA = "server-side-fallback-2026-07-01"
SERVER_FALLBACK_MODELS = ("claude-fable-5", "claude-opus-5", "claude-sonnet-5-5")     # models that accept the server-side refusal fallback
NO_EFFORT_MODELS = ("claude-haiku-4", "claude-sonnet-4-5", "claude-sonnet-4-0", "claude-3")   # older models that reject output_config.effort
HISTORY_QUESTION_CHARS, HISTORY_ANSWER_CHARS = 500, 1500  # how much of an earlier turn is sent with a follow-up

NOT_CONFIGURED = "ANTHROPIC_API_KEY is not set: add it to the .env file on the server and restart it"


@dataclass
class LLMAnswer:
    text: str = ""
    sources: list[dict] = field(default_factory=list)
    refused: bool = False
    truncated: bool = False
    error: str | None = None
    model: str = ""
    request_id: str | None = None
    usage: dict = field(default_factory=dict)
    dropped: list[str] = field(default_factory=list)   # sentences removed by the grounding check (local-model path)
    model_answerable: bool | None = None               # the local model's own "the passages answer this" flag (None for Claude)
    checker: str = ""                                   # which sentence checker ran: "nli" (meaning) or "lexical" (words)
    repaired: int = 0                                  # sentences whose citation was corrected to the passage that really supports them
    provider: str = ""                                 # "anthropic" for Claude; "ollama" when the local model answered in Claude's place
    error_code: str | None = None                      # a short, safe code for what went wrong (never the provider's text)
    fallback_from: str | None = None                   # set when another model answered because the configured one could not
    fallback_reason: str | None = None
    cached: bool = False                               # served from the short in-memory cache: no API call was made
    sections: list = field(default_factory=list)        # [{id, title, items: [text with [n] markers]}] when the model's answer is organised (Gemini)

    @property
    def ok(self) -> bool:
        return not self.error and not self.refused and bool(self.text.strip())

    @property
    def cited(self) -> bool:
        return bool(self.sources)


def passage_to_document(p) -> dict:
    return {"type": "document", "source": {"type": "text", "media_type": "text/plain", "data": p.text},
            "title": f"{p.title} ({p.source})", "context": getattr(p, "url", None) or getattr(p, "source_url", "") or "", "citations": {"enabled": True}}


class CallBudget:
    """At most `per_min` paid calls in any rolling minute, for the whole server process (0 = no limit). A second line behind the per-address rate limit."""

    def __init__(self, per_min: int, clock=time.monotonic):
        self.per_min, self._clock = per_min, clock
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def take(self) -> bool:
        if self.per_min <= 0:
            return True
        now = self._clock()
        with self._lock:
            while self._calls and now - self._calls[0] >= 60:
                self._calls.popleft()
            if len(self._calls) >= self.per_min:
                return False
            self._calls.append(now)
            return True


class GroundedLLM:
    provider = "anthropic"
    supports_chat = True                      # accepts `history` and `conversational` (the local-model wrapper does not)

    def __init__(self, settings: Settings | None = None, client=None, budget: CallBudget | None = None, clock=time.monotonic):
        self.cfg = settings or get_settings()
        self._client = client
        self._clock = clock
        self.budget = budget or CallBudget(self.cfg.llm_calls_per_min, clock)
        self.cache = AnswerCache(clock)

    @property
    def configured(self) -> bool:
        """True when a request can be authenticated: a client was injected (tests), or a key (or token) is in the environment."""
        return self._client is not None or self.cfg.has_api_key

    @property
    def client(self):
        if self._client is None:
            self._client = anthropic.Anthropic(timeout=self.cfg.timeout_s, max_retries=self.cfg.llm_max_retries)
        return self._client

    # ------------------------------------------------------------------ the request
    def _request(self, user_text: str, passages: list, history=(), conversational: bool = False) -> dict:
        messages: list[dict] = []
        for question, answer in history:
            messages.append({"role": "user", "content": question[:HISTORY_QUESTION_CHARS]})
            messages.append({"role": "assistant", "content": answer[:HISTORY_ANSWER_CHARS]})
        messages.append({"role": "user", "content": [*[passage_to_document(p) for p in passages], {"type": "text", "text": user_text}]})
        req = dict(model=self.cfg.model, max_tokens=self.cfg.max_tokens, system=CHAT_SYSTEM_PROMPT if conversational else SYSTEM_PROMPT, messages=messages)
        if not self.cfg.model.startswith(NO_EFFORT_MODELS):
            req["output_config"] = {"effort": self.cfg.effort}
        if self.cfg.use_fallbacks and self.cfg.model.startswith(SERVER_FALLBACK_MODELS):
            req.update(betas=[FALLBACK_BETA], fallbacks="default")
        return req

    def answer(self, question: str, passages: list, note: str | None = None, history=None, conversational: bool = False) -> LLMAnswer:
        """question: the user's words. note: extra task context, appended to the question. history: [(earlier question, earlier answer), ...] for a follow-up."""
        if not passages:
            return LLMAnswer(error="no passages", provider=self.provider)
        if not self.configured:                                         # checked before any request: nothing is sent without a key
            log.error("claude not configured: ANTHROPIC_API_KEY is missing")
            return self._failed(NOT_CONFIGURED, "not_configured")
        turns = list(history or [])[-self.cfg.history_turns:] if self.cfg.history_turns else []
        user_text = f"Question: {question.strip()}" + (f"\n\n{note.strip()}" if note else "")
        request = self._request(user_text, passages, turns, conversational)
        key = self.cache.key(request) if conversational else None
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        if not self.budget.take():
            log.warning("claude call limit reached (%d per minute)", self.budget.per_min)
            return self._failed("the call limit of this server was reached, try again shortly", "rate_limited_local")
        try:
            resp = self.client.beta.messages.create(**request)
        except anthropic.AuthenticationError:
            return self._failed("authentication failed: check ANTHROPIC_API_KEY in .env", "auth_failed")
        except anthropic.PermissionDeniedError:
            return self._failed("the API key lacks permission for this model", "permission_denied")
        except anthropic.NotFoundError:
            return self._failed(f"model not found: {self.cfg.model}", "model_not_found")
        except anthropic.BadRequestError:
            return self._failed("bad request: the API rejected it, check the model name and settings", "bad_request")
        except anthropic.RateLimitError:
            return self._failed("rate limited, try again shortly", "rate_limited")
        except anthropic.APITimeoutError:                               # a subclass of APIConnectionError: it must come first
            return self._failed(f"the Claude API did not answer within {self.cfg.timeout_s:.0f}s (timeout)", "timeout")
        except anthropic.APIConnectionError:
            return self._failed("network error reaching the Claude API", "network")
        except anthropic.APIStatusError as e:
            return self._failed(f"Claude API error {e.status_code}", "unavailable")
        except Exception as exc:                                        # noqa: BLE001  e.g. an answer the SDK cannot read
            return self._failed(f"the Claude API answer could not be read ({type(exc).__name__})", "invalid_response")
        try:
            out = self._parse(resp, passages)
        except Exception as exc:                                        # noqa: BLE001  a response shaped unlike anything expected
            return self._failed(f"the Claude API answer could not be read ({type(exc).__name__})", "invalid_response")
        log.info("claude answer model=%s stop=%s input_tokens=%s output_tokens=%s error=%s", out.model, getattr(resp, "stop_reason", None),
                 out.usage.get("input_tokens"), out.usage.get("output_tokens"), out.error_code or "-")       # counts only: never the text or the key
        if out.ok:
            self.cache.put(key, out)
        return out

    def _failed(self, message: str, code: str) -> LLMAnswer:
        if code not in ("not_configured",):
            log.warning("claude request failed code=%s", code)
        return LLMAnswer(error=message, error_code=code, provider=self.provider, model=self.cfg.model)

    # ------------------------------------------------------------------ response handling
    def _parse(self, resp, passages: list) -> LLMAnswer:
        out = LLMAnswer(model=getattr(resp, "model", self.cfg.model), request_id=getattr(resp, "_request_id", None),
                        usage=_usage(resp), provider=self.provider)
        if getattr(resp, "stop_reason", None) == "refusal":
            out.refused = True
            return out
        out.truncated = getattr(resp, "stop_reason", None) == "max_tokens"
        pieces: list[str] = []
        cited: dict[int, dict] = {}
        for block in resp.content:
            if block.type != "text":
                continue
            marks: list[int] = []
            for c in getattr(block, "citations", None) or []:
                idx = getattr(c, "document_index", None)
                if idx is None or not 0 <= idx < len(passages):
                    continue
                n = idx + 1
                if n not in marks:
                    marks.append(n)
                p = passages[idx]
                cited.setdefault(n, {"n": n, "title": p.title, "source": p.source,
                                     "url": getattr(p, "url", None) or getattr(p, "source_url", ""),
                                     "license": getattr(p, "license", ""), "cited_text": getattr(c, "cited_text", "")})
            core = block.text.rstrip()
            piece = core + "".join(f" [{n}]" for n in marks) + block.text[len(core):]     # the marker sits at the end of the cited words; line breaks stay
            if pieces and pieces[-1] and not pieces[-1][-1].isspace() and piece and not piece[0].isspace():
                pieces.append(" ")
            pieces.append(piece)
        out.text = _tidy("".join(pieces))
        out.sources = [cited[n] for n in sorted(cited)]
        if not out.text:
            out.error, out.error_code = "the model returned no text", "empty_response"
        return out


class FallbackLLM:
    """The hosted model first (Claude or Gemini); if it FAILS (never when it refuses), the local model writes the answer from the same passages, and the answer says which model wrote it and why.
    Only used when LLM_FALLBACK=ollama. The same checks run afterwards on either model's text (backend/app/rag/response_generator.py)."""
    supports_chat = True

    def __init__(self, primary, backup):
        self.primary, self.backup = primary, backup

    @property
    def provider(self) -> str:
        return self.primary.provider

    @property
    def cfg(self) -> Settings:
        return self.primary.cfg

    def answer(self, question: str, passages: list, note: str | None = None, history=None, conversational: bool = False) -> LLMAnswer:
        first = self.primary.answer(question, passages, note, history=history, conversational=conversational)
        if first.refused or not first.error or first.error_code is None:
            return first                                                # a refusal is a decision, not a failure: no other model is asked
        second = self.backup.answer(question, passages, note)
        if second.error:
            return first
        second.provider, second.fallback_from, second.fallback_reason = "ollama", self.primary.provider, first.error_code
        log.warning("%s unavailable (%s): the local model wrote this answer", self.primary.provider, first.error_code)
        return second


_server_budgets: dict[int, CallBudget] = {}


def server_budget(per_min: int) -> CallBudget:
    """One call limit for the whole server process, shared by every wrapper `get_llm` builds."""
    return _server_budgets.setdefault(per_min, CallBudget(per_min))


def generation_limits(settings: Settings | None = None) -> dict:
    """How many answers may be written at once, and how long a request waits for a free slot."""
    cfg = settings or get_settings()
    return {"wait_s": cfg.llm_wait_s, "concurrency": cfg.llm_concurrency}


def get_llm(settings: Settings | None = None):
    """The configured backend: local Ollama (default), Google Gemini (LLM_PROVIDER=gemini) or the Claude API (LLM_PROVIDER=anthropic). A hosted model can have the local one as a disclosed fallback."""
    cfg = settings or get_settings()
    if cfg.provider in ("anthropic", "gemini"):
        if cfg.provider == "gemini":
            from .gemini import GeminiGroundedLLM
            hosted = GeminiGroundedLLM(cfg, budget=server_budget(cfg.llm_calls_per_min))
        else:
            hosted = GroundedLLM(cfg, budget=server_budget(cfg.llm_calls_per_min))
        if cfg.llm_fallback == "ollama":
            from .ollama import OllamaGroundedLLM
            return FallbackLLM(hosted, OllamaGroundedLLM(cfg))
        return hosted
    from .ollama import OllamaGroundedLLM
    return OllamaGroundedLLM(cfg)


_DASHES = ((re.compile("\\s*\u2014\\s*"), ", "), (re.compile("\u2013"), "-"))


def _tidy(text: str) -> str:
    """The site does not use dashes as punctuation; blank lines are kept single."""
    for pattern, replacement in _DASHES:
        text = pattern.sub(replacement, text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _usage(resp) -> dict:
    u = getattr(resp, "usage", None)
    if u is None:
        return {}
    return {k: getattr(u, k, 0) or 0 for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
