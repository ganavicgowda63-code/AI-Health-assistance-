"""Semantic retrieval from the knowledge base (Phase 6; educational prototype).

    result = retrieve("What are the common symptoms of dengue?", top_k=5)
    result.status        # "success" | "no_results" | "empty_query" | "unavailable"
    result.hits          # list[RetrievedChunk]: the text, the ORIGINAL source metadata and the cosine similarity of each chunk
    retrieve_documents(query, top_k=5)   # the same hits as plain dicts (an empty list for every state except "success")

STATES (never a silent failure, never an invented document)
  success      at least one chunk reached the minimum similarity; `hits` are real chunks from the database, with the metadata of the documents they came from.
  no_results   the database answered, but nothing was close enough (best similarity below `min_similarity`), or it is empty. `hits` is EMPTY: nothing below the threshold is passed on.
  empty_query  the question is empty, whitespace or not text.
  unavailable  the embedding model or the vector database could not be used (`reason` says why).

WHAT A SIMILARITY SCORE IS: how close the wording of the question and the passage are in the embedding model's space. It is NOT evidence that a passage is medically correct, current, or applies to
the person asking. Off-topic questions can score fairly high when they sound medical (dosage questions are the known example) and relevant passages can score low when the question is phrased
unusually; the minimum similarity (default 0.75, RAG_MIN_SIMILARITY) was checked on a small set, see docs/rag/phase6_retrieval_evaluation.md.

POST-PROCESSING: the database is asked for more candidates than `top_k`; identical texts (the same text stored under two documents) are collapsed to the best-scoring copy; at most
`max_per_document` chunks of one document are kept so one long page cannot fill the context; chunks far less similar than the best (`relative_margin`) are dropped; then the top `top_k` remain.
This module imports nothing from the emergency, ML, NLP or language-model code.
"""
from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field

from .config import RagSettings, get_rag_settings
from .embedding_service import EmbeddingError, EmbeddingService
from .vector_store import VectorStore, VectorStoreError

log = logging.getLogger("healthcare.rag")
SIMILARITY_NOTE = ("Similarity says how close the wording is, not that the passage is medically correct, current or right for the person asking.")


@dataclass
class RetrievedChunk:
    chunk_id: str
    document_id: str
    text: str
    title: str
    source: str
    source_url: str | None
    similarity: float
    rank: int = 0
    publication_date: str | None = None
    last_updated: str | None = None
    collected_date: str | None = None
    doc_type: str = "document"
    license: str | None = None
    heading: str = ""
    date_note: str | None = None

    def to_dict(self) -> dict:
        return {"chunk_id": self.chunk_id, "document_id": self.document_id, "text": self.text, "title": self.title, "source": self.source, "source_url": self.source_url,
                "similarity": round(self.similarity, 4), "rank": self.rank, "publication_date": self.publication_date, "last_updated": self.last_updated, "collected_date": self.collected_date,
                "doc_type": self.doc_type, "license": self.license, "heading": self.heading, "date_note": self.date_note}

    # the attribute names the existing LLM wrappers (backend/app/llm) read from a passage
    @property
    def url(self) -> str:
        return self.source_url or ""


@dataclass
class RetrievalResult:
    status: str
    query: str = ""
    hits: list[RetrievedChunk] = field(default_factory=list)
    top_similarity: float | None = None
    reason: str = ""
    top_k: int = 0
    min_similarity: float = 0.0
    candidates: int = 0
    closest_below_threshold: dict | None = None       # for diagnostics only; never passed on as a source
    query_truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.status == "success" and bool(self.hits)

    def to_dict(self) -> dict:
        return {"status": self.status, "reason": self.reason, "top_similarity": None if self.top_similarity is None else round(self.top_similarity, 4), "top_k": self.top_k,
                "min_similarity": self.min_similarity, "returned": len(self.hits), "candidates_considered": self.candidates, "query_truncated": self.query_truncated,
                "hits": [h.to_dict() for h in self.hits], "note": SIMILARITY_NOTE}


def _norm_hash(text: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", text.casefold()).strip().encode("utf-8")).hexdigest()


class Retriever:
    def __init__(self, store: VectorStore | None = None, service: EmbeddingService | None = None, settings: RagSettings | None = None, max_per_document: int = 2, relative_margin: float = 0.15):
        self.cfg = settings or get_rag_settings()
        self._store = store
        self._service = service
        self.max_per_document = max_per_document
        self.relative_margin = relative_margin

    @property
    def store(self) -> VectorStore:
        if self._store is None:
            self._store = VectorStore(self.cfg, create=False)
        return self._store

    @property
    def service(self) -> EmbeddingService:
        if self._service is None:
            self._service = EmbeddingService(self.cfg)
        return self._service

    def retrieve(self, query, top_k: int | None = None, where: dict | None = None, min_similarity: float | None = None) -> RetrievalResult:
        k = self.cfg.top_k if top_k is None else top_k
        floor = self.cfg.min_similarity if min_similarity is None else min_similarity
        base = RetrievalResult(status="empty_query", top_k=max(0, int(k)) if isinstance(k, int) else 0, min_similarity=floor)
        if not isinstance(query, str) or not query.strip():
            base.reason = "the question is empty"
            return base
        if not isinstance(k, int) or isinstance(k, bool) or k < 1:
            base.status, base.reason = "empty_query", "top_k must be a positive integer"
            return base
        q = query.strip()
        base.query = q
        if len(q) > self.cfg.max_query_chars:
            q, base.query_truncated = q[:self.cfg.max_query_chars], True
        try:
            vec = self.service.embed_query(q)
            raw = self.store.query(vec, k=max(k * 4, 20), where=where)
        except (EmbeddingError, VectorStoreError) as exc:
            base.status, base.reason = "unavailable", f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("retrieval unavailable: %s", base.reason)
            return base
        except Exception as exc:                                              # noqa: BLE001
            base.status, base.reason = "unavailable", f"unexpected {type(exc).__name__}"
            log.error("retrieval failed type=%s", type(exc).__name__)
            return base
        base.candidates = len(raw)
        if not raw:
            base.status, base.reason = "no_results", "the knowledge base is empty or has no document matching the filter"
            return base
        base.top_similarity = raw[0]["similarity"]
        if raw[0]["similarity"] < floor:
            base.status = "no_results"
            base.reason = f"nothing in the knowledge base is close enough to the question (best similarity {raw[0]['similarity']:.2f}, minimum {floor:.2f})"
            base.closest_below_threshold = {"title": raw[0]["title"], "source": raw[0]["source"], "similarity": round(raw[0]["similarity"], 4)}
            return base
        best = raw[0]["similarity"]
        seen_text: set[str] = set()
        per_doc: dict[str, int] = {}
        hits: list[RetrievedChunk] = []
        for r in raw:
            if r["similarity"] < best - self.relative_margin or r["similarity"] < floor - 0.10:
                continue
            h = _norm_hash(r["text"])
            if h in seen_text or per_doc.get(r["document_id"], 0) >= self.max_per_document:
                continue
            seen_text.add(h)
            per_doc[r["document_id"]] = per_doc.get(r["document_id"], 0) + 1
            hits.append(RetrievedChunk(chunk_id=r["chunk_id"], document_id=r["document_id"], text=r["text"], title=r["title"] or "", source=r["source"] or "", source_url=r["source_url"],
                                       similarity=r["similarity"], publication_date=r["publication_date"], last_updated=r["last_updated"], collected_date=r["collected_date"],
                                       doc_type=r["doc_type"] or "document", license=r["license"], heading=r["heading"] or "", date_note=r["date_note"]))
            if len(hits) >= k:
                break
        for i, h in enumerate(hits, 1):
            h.rank = i
        base.status, base.hits = ("success", hits) if hits else ("no_results", [])
        return base


_default: Retriever | None = None


def get_retriever() -> Retriever:
    global _default
    if _default is None:
        _default = Retriever()
    return _default


def reset_default_retriever() -> None:
    global _default
    _default = None


def retrieve(query, top_k: int = 5, **kw) -> RetrievalResult:
    return get_retriever().retrieve(query, top_k=top_k, **kw)


def retrieve_documents(query: str, top_k: int = 5) -> list:
    """The retrieved chunks as plain dicts (original source metadata included). Empty for every non-success state: use `retrieve()` when the reason matters."""
    r = retrieve(query, top_k=top_k)
    return [h.to_dict() for h in r.hits] if r.ok else []
