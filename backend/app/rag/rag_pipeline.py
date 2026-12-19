"""The Phase 6 RAG pipeline: question -> guard -> retrieval -> grounded, cited answer. Educational prototype.

    from backend.app.rag.rag_pipeline import ask
    ask("What are the common symptoms of dengue?")      # a dict, see below

    {"success": true, "answer": "...[1]", "sources": [{"n": 1, "title": "...", "organization": "WHO", "url": "https://...", ...}],
     "retrieval_status": "success", "answered": true, "generation_status": "answered", "disclaimer": "...", ...}

ORDER OF WORK
  1. validate the question (empty / not text / too long);
  2. a GUARD on the question: a request for a dose, a medicine to take, or a diagnosis gets a fixed refusal, with no retrieval and no model;
  3. retrieval (retriever.py): the original source metadata comes with every chunk;
  4. generation (response_generator.py): only if retrieval succeeded; the answer is kept only if it cites retrieved passages and passes the safety checks;
  5. the result: the answer or a transparent "the knowledge base could not support an answer", the sources actually cited, the retrieval state, and the disclaimer.

`success` means the request was handled (an answer OR an honest "could not answer"); it is false only for an unusable question or a system failure (the vector database is down).
`answered` is true only when a language model wrote a cited, checked answer. If no relevant document is found, no confident answer is generated from anything else.

THE EMERGENCY ENGINE IS NOT HERE, ON PURPOSE. This pipeline imports nothing from it and cannot override it. The API route (api/rag_routes.py) runs the Phase 3 engine on the original question FIRST and
skips this pipeline entirely when it reports an emergency. A trusted source retrieved here never overrides an emergency decision.
"""
from __future__ import annotations

import logging
import re
import threading

from . import relevance
from .config import RagSettings, get_rag_settings
from .response_generator import DISCLAIMER, EMPTY, GeneratedAnswer, ResponseGenerator, question_guard
from .retriever import SIMILARITY_NOTE, Retriever

log = logging.getLogger("healthcare.rag")
MAX_QUESTION_CHARS = 1000
_SYMPTOM_LIST = re.compile(r"What should I know about ([^?]+)\? General information about [^?]*\.$")      # the chat's own question for a symptom report, not a follow-up built on it
LIMITATIONS = ("Answers are general information taken from the listed sources. They are not a diagnosis, not advice for the person asking, and not clinically validated; a trusted source does not make "
               "an answer right for a particular patient. Sources may be out of date: check each source's dates.")


class RAGPipeline:
    def __init__(self, retriever: Retriever | None = None, generator: ResponseGenerator | None = None, settings: RagSettings | None = None):
        self.cfg = settings or get_rag_settings()
        self.retriever = retriever or Retriever(settings=self.cfg, max_per_document=3)
        self.generator = generator or ResponseGenerator()

    def ask(self, question, top_k: int | None = None, history=None, retrieval_question: str | None = None, note: str | None = None) -> dict:
        """history, retrieval_question and note serve a follow-up in the chat assistant: the search uses `retrieval_question` (the earlier topic plus the new words) while the model is
        asked the new question, with the earlier turns for reference."""
        try:
            return self._ask(question, top_k, history, retrieval_question, note)
        except Exception as exc:                                              # noqa: BLE001  never an exception to the caller
            log.error("rag pipeline failed type=%s", type(exc).__name__)
            return self._result(question if isinstance(question, str) else "", GeneratedAnswer("unavailable", None), None, False, error={"code": "rag_error", "message": "The question could not be processed."})

    def _ask(self, question, top_k, history=None, retrieval_question=None, note=None) -> dict:
        if not isinstance(question, str):
            return self._result("", GeneratedAnswer("empty_question", EMPTY), None, False, error={"code": "not_text", "message": "The question is not text."})
        q = question.strip()
        if not q:
            return self._result(question, GeneratedAnswer("empty_question", EMPTY), None, False, error={"code": "empty_question", "message": EMPTY})
        if len(q) > MAX_QUESTION_CHARS:
            return self._result(question, GeneratedAnswer("empty_question", None), None, False, error={"code": "too_long", "message": f"The question is longer than {MAX_QUESTION_CHARS} characters."})
        search = (retrieval_question or q).strip()[-MAX_QUESTION_CHARS:]
        guard = question_guard(q) or (question_guard(search) if search != q else None)
        if guard:
            return self._result(question, GeneratedAnswer("refused_safety", guard[1], notes=[f"{guard[0]} request: answered with fixed text, no retrieval and no model"]), None, True, retrieval_status="skipped")
        retrieval = self._search(search, top_k)
        extra = {k: v for k, v in (("history", history), ("note", note)) if v}
        gen = self.generator.generate(q, retrieval, **extra)
        return self._result(question, gen, retrieval, success=retrieval.status != "unavailable", retrieval_status=retrieval.status)

    def _search(self, search: str, top_k: int | None):
        """Retrieve a wider pool, then keep the pages that are about the asked topic, one passage per page (relevance.py)."""
        if top_k is not None and (not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1):
            return self.retriever.retrieve(search, top_k=top_k)                      # the retriever says what is wrong with it
        retrieval = self.retriever.retrieve(search, top_k=max(20, 4 * (top_k or 0)))
        if retrieval.status != "success" or not retrieval.hits:
            return retrieval
        hits = list(retrieval.hits)
        if isinstance(self.retriever, Retriever):
            maintained = self.retriever.retrieve(search, top_k=12, where={"source": {"$in": list(relevance.PREFERRED)}})
            hits += [h for h in (maintained.hits if maintained.status == "success" else []) if h.chunk_id not in {x.chunk_id for x in hits}]
        listed = _SYMPTOM_LIST.match(search)
        names = listed.group(1).split(" and ") if listed else []
        if len(names) > 1:                                                           # "fever and cough": one search can be taken over by one of the two
            for name in names[:4]:
                terms = relevance.topic_terms(name)
                if not terms or any(relevance.about(h.title, terms) for h in hits):
                    continue
                extra = self.retriever.retrieve(f"What is {name}?", top_k=8)
                hits += [h for h in (extra.hits if extra.status == "success" else []) if relevance.about(h.title, terms) and h.chunk_id not in {x.chunk_id for x in hits}]
        retrieval.hits = relevance.select(search, hits, top_k or relevance.MAX_DOCUMENTS)
        if top_k is None:
            store = getattr(self.retriever, "store", None) if isinstance(self.retriever, Retriever) else None
            if store is not None:
                retrieval.hits = relevance.expand(retrieval.hits, store.document_chunks)
        return retrieval

    def _result(self, question: str, gen: GeneratedAnswer, retrieval, success: bool, retrieval_status: str | None = None, error: dict | None = None) -> dict:
        out = {
            "success": bool(success), "question": question, "answer": gen.answer, "sources": gen.sources, "retrieval_status": retrieval_status or (retrieval.status if retrieval else "not_run"),
            "answered": gen.answered, "generation_status": gen.status, "disclaimer": DISCLAIMER, "limitations": LIMITATIONS, "similarity_note": SIMILARITY_NOTE,
            "model": gen.model or None, "notes": gen.notes, "warnings": gen.warnings,
            "retrieval": ({"top_similarity": None if retrieval.top_similarity is None else round(retrieval.top_similarity, 4), "min_similarity": retrieval.min_similarity,
                           "returned": sum(len(getattr(h, "chunk_ids", None) or [h.chunk_id]) for h in retrieval.hits), "reason": retrieval.reason or None, "chunk_ids": [c for h in retrieval.hits for c in (getattr(h, "chunk_ids", None) or [h.chunk_id])]} if retrieval else None),
        }
        if error:
            out["error"] = error
        if gen.llm:
            out["llm"] = gen.llm
        if gen.sections:
            out["sections"] = gen.sections
        return out


_pipeline: RAGPipeline | None = None
_pipeline_lock = threading.Lock()


def get_pipeline() -> RAGPipeline:
    global _pipeline
    with _pipeline_lock:                              # the start-up thread and the first question can ask at the same moment: one pipeline, one model in memory
        if _pipeline is None:
            _pipeline = RAGPipeline(generator=ResponseGenerator.from_settings())
    return _pipeline


def ask(question, top_k: int | None = None) -> dict:
    return get_pipeline().ask(question, top_k)
