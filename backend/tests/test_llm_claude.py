"""The Claude wrapper on its own: request shape, citations and errors. No network and no API spend: the client is a fake."""
from types import SimpleNamespace as NS

import anthropic
import httpx2
import pytest

from backend.app.core.config import Settings
from backend.app.llm import GroundedLLM, prompts
from backend.tests.passages import Hit


# ------------------------------------------------------------------ fakes
def hit(i=0, title="Glaucoma", dense=0.85, text="Glaucoma damages the optic nerve and can cause vision loss."):
    return Hit(f"c{i}", f"d{i}", title, "NIH test source", f"https://example.org/{i}", text, 0.5, "", "public", "medquad", dense)


def text_block(text, *doc_indexes):
    return NS(type="text", text=text, citations=[NS(document_index=i, cited_text=f"quote {i}") for i in doc_indexes] or None)


def resp(*blocks, stop="end_turn"):
    return NS(content=list(blocks), stop_reason=stop, model="claude-opus-5-5", _request_id="req_1",
              usage=NS(input_tokens=1200, output_tokens=150, cache_read_input_tokens=0, cache_creation_input_tokens=0))


class FakeClient:
    def __init__(self, response=None, exc=None):
        self.calls, self._response, self._exc = [], response, exc
        self.beta = NS(messages=NS(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if self._exc:
            raise self._exc
        return self._response


def llm_with(response=None, exc=None, **cfg):
    client = FakeClient(response, exc)
    return GroundedLLM(Settings(**cfg), client=client), client


def err(cls, status):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx2.Response(status, request=req), body=None)


# ------------------------------------------------------------------ llm wrapper
def test_request_shape():
    llm, client = llm_with(resp(text_block("ok", 0)))
    llm.answer("What is glaucoma?", [hit(0), hit(1, "Cataract")])
    kw = client.calls[0]
    docs = [b for b in kw["messages"][0]["content"] if b["type"] == "document"]
    assert len(docs) == 2 and all(d["citations"] == {"enabled": True} for d in docs)
    assert docs[0]["title"] == "Glaucoma (NIH test source)" and docs[0]["context"] == "https://example.org/0"
    assert kw["messages"][0]["content"][-1] == {"type": "text", "text": "Question: What is glaucoma?"}
    assert kw["system"] == prompts.SYSTEM_PROMPT and kw["output_config"] == {"effort": "medium"}
    assert kw["model"] == "claude-opus-5-5" and kw["betas"] and kw["fallbacks"] == "default"
    # parameters removed on current models must never be sent
    assert not {"temperature", "top_p", "top_k", "thinking", "tool_choice"} & set(kw)


def test_fallbacks_can_be_turned_off():
    llm, client = llm_with(resp(text_block("ok", 0)), use_fallbacks=False)
    llm.answer("q", [hit()])
    assert "fallbacks" not in client.calls[0] and "betas" not in client.calls[0]


def test_citations_become_markers_and_sources():
    llm, _ = llm_with(resp(text_block("Glaucoma harms the optic nerve.", 0), text_block(" Cataracts cloud the lens.", 1, 0),
                           text_block(" Wash your hands.")))
    out = llm.answer("q", [hit(0), hit(1, "Cataract")])
    assert out.text == "Glaucoma harms the optic nerve. [1] Cataracts cloud the lens. [2] [1] Wash your hands."
    assert [s["n"] for s in out.sources] == [1, 2] and out.sources[1]["title"] == "Cataract"
    assert out.sources[0]["url"] == "https://example.org/0" and out.cited and out.ok
    assert out.usage["input_tokens"] == 1200 and out.request_id == "req_1"


def test_out_of_range_citation_is_ignored():
    llm, _ = llm_with(resp(text_block("Text.", 5)))
    assert llm.answer("q", [hit()]).sources == []


def test_refusal_and_truncation_flags():
    llm, _ = llm_with(resp(stop="refusal"))
    assert llm.answer("q", [hit()]).refused
    llm, _ = llm_with(resp(text_block("cut", 0), stop="max_tokens"))
    assert llm.answer("q", [hit()]).truncated


def test_no_passages_makes_no_call():
    llm, client = llm_with(resp(text_block("x", 0)))
    assert llm.answer("q", []).error == "no passages" and client.calls == []


@pytest.mark.parametrize("exc,needle", [
    (err(anthropic.AuthenticationError, 401), "authentication"),
    (err(anthropic.RateLimitError, 429), "rate limited"),
    (err(anthropic.NotFoundError, 404), "model not found"),
    (err(anthropic.InternalServerError, 500), "500"),
    (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x")), "network"),
])
def test_api_errors_never_raise(exc, needle):
    llm, _ = llm_with(exc=exc)
    out = llm.answer("q", [hit()])
    assert needle in out.error and not out.ok
