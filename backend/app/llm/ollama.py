"""Local LLM through Ollama, grounded in retrieved passages (Phase 8). No API key, no cost, data stays on this machine.

Same interface as the Claude version (`answer(question, passages, note) -> LLMAnswer`), so the assistant does not care which
one is configured. Because Ollama models have no built-in citations:
  * the model must return JSON {"answerable": bool, "sentences": [{"text", "sources": [passage numbers]}]}; Ollama
    enforces that schema while generating, so even a small model cannot return malformed output
  * every sentence is then verified against the passages it cites (grounding.py); unsupported sentences are dropped
Errors never raise to the caller: `out.error` is set and the assistant shows the trusted passage text instead.
"""
from __future__ import annotations

import json
import logging
import re

import requests

from ..core.config import Settings, get_settings
from .claude import LLMAnswer
from .nli import get_checker
from .prompts import SYSTEM_PROMPT
from .verify import check_items

log = logging.getLogger("healthcare.api")

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "answerable": {"type": "boolean"},
        "sentences": {"type": "array", "maxItems": 6, "items": {
            "type": "object",
            "properties": {"text": {"type": "string"},
                           "sources": {"type": "array", "items": {"type": "integer"}, "maxItems": 3}},
            "required": ["text", "sources"]}},
    },
    "required": ["answerable", "sentences"],
}

FORMAT_RULES = """

Output format: reply with JSON only, shaped like {"answerable": true, "sentences": [{"text": "...", "sources": [1]}]}.
- The passages are numbered [1], [2], ... Every sentence must list in "sources" the number(s) of the passage(s) that support it.
- Copy the facts and, where possible, the wording from the passages. Do not add any fact, number or name that is not in them.
- If the passages do not answer the question, reply {"answerable": false, "sentences": []}.
- Write 2 to 5 short sentences in plain language. Always write in English, whatever the question asks.
- If a sentence lists several items, separate them with commas.
- Never write about "the user" or "the passage"; speak directly about the health topic.
Format example only (a made-up topic, never use it as a fact), for the question "What is zorbitis?":
{"answerable": true, "sentences": [{"text": "Zorbitis is a rare illness of the elbow.", "sources": [1]}, {"text": "Rest helps it heal.", "sources": [1]}]}"""

SYSTEM = SYSTEM_PROMPT.replace("under 180 words: one to three short paragraphs, or up to five bullet points. No headings, no tables.",
                               "under 120 words.") + FORMAT_RULES


def load_model(settings: Settings | None = None, session=None) -> None:
    """Asks Ollama to load the configured model into memory (a request without a prompt does only that). Raises when Ollama cannot be reached."""
    cfg = settings or get_settings()
    reply = (session or requests).post(f"{cfg.ollama_host}/api/generate", json={"model": cfg.ollama_model, "keep_alive": cfg.ollama_keep_alive}, timeout=max(cfg.ollama_timeout_s, 120))
    reply.raise_for_status()


class OllamaGroundedLLM:
    def __init__(self, settings: Settings | None = None, session=None):
        self.cfg = settings or get_settings()
        self.http = session or requests
        self._nli = None
        self._nli_resolved = False

    @property
    def nli(self):
        """The meaning-based sentence checker, loaded on first use; None means "use the word-based one" (not installed, or switched off)."""
        if not self._nli_resolved:
            self._nli_resolved = True
            if self.cfg.grounding in ("auto", "nli"):
                self._nli = get_checker(self.cfg.nli_path)
                if self._nli is None and self.cfg.grounding == "nli":
                    log.warning("GROUNDING=nli but the meaning-based model is missing: using the word-based check (python scripts/tools/fetch_nli_model.py)")
        return self._nli

    # ------------------------------------------------------------------ request
    def _payload(self, question: str, passages: list, note: str | None) -> dict:
        docs = "\n\n".join(f"[{i}] {p.title} ({p.source})\n{p.text}" for i, p in enumerate(passages, 1))
        # the closing reminder matters for a small model: instructions inside the question ("reply in French") otherwise win
        user = (f"PASSAGES:\n{docs}\n\nQuestion: {question.strip()}" + (f"\n\n{note.strip()}" if note else "")
                + "\n\n(Reminder: use only the passages above and answer in English.)")
        return {"model": self.cfg.ollama_model, "stream": False, "format": OUTPUT_SCHEMA,
                "keep_alive": self.cfg.ollama_keep_alive,
                "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                "options": {"temperature": 0, "seed": 7, "num_ctx": self.cfg.ollama_num_ctx, "num_predict": 450}}

    def answer(self, question: str, passages: list, note: str | None = None) -> LLMAnswer:
        if not passages:
            return LLMAnswer(error="no passages")
        try:
            r = self.http.post(f"{self.cfg.ollama_host}/api/chat", json=self._payload(question, passages, note),
                               timeout=self.cfg.ollama_timeout_s)
        except requests.exceptions.ConnectionError:
            return LLMAnswer(error=f"Ollama is not running at {self.cfg.ollama_host}: start it with `ollama serve`")
        except requests.exceptions.Timeout:
            return LLMAnswer(error=f"Ollama took longer than {self.cfg.ollama_timeout_s:.0f}s (model still loading or too large)")
        except requests.exceptions.RequestException as e:
            return LLMAnswer(error=f"Ollama request failed: {e}")
        if r.status_code == 404:
            return LLMAnswer(error=f"model '{self.cfg.ollama_model}' is not installed: run `ollama pull {self.cfg.ollama_model}`")
        if r.status_code != 200:
            return LLMAnswer(error=f"Ollama error {r.status_code}: {str(getattr(r, 'text', ''))[:200]}")
        try:
            body = r.json()
            data = json.loads(body["message"]["content"])
        except (ValueError, KeyError, TypeError):
            return LLMAnswer(error="the local model returned unreadable output")
        return self._verify(data, passages, body)

    # ------------------------------------------------------------------ verification
    def _verify(self, data: dict, passages: list, body: dict) -> LLMAnswer:
        out = LLMAnswer(model=self.cfg.ollama_model, usage={"input_tokens": body.get("prompt_eval_count", 0),
                                                            "output_tokens": body.get("eval_count", 0)})
        out.truncated = body.get("done_reason") == "length"
        out.model_answerable = bool(data.get("answerable"))
        if not data.get("answerable"):
            return out                                              # empty text, no sources -> the assistant says "not covered"
        nli = self.nli
        out.checker = "nli" if nli is not None else "lexical"
        checked = check_items([(None, s.get("text", ""), s.get("sources")) for s in data.get("sentences") or []], passages, nli, self.cfg.nli_entail_min)
        out.text = " ".join(checked.text_of())
        out.sources, out.dropped, out.repaired = checked.sources, checked.dropped, checked.repaired
        return out
