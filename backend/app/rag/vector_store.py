"""The persistent vector database of the RAG knowledge base: ChromaDB (Phase 6; educational prototype).

    store = VectorStore()                         # opens (or creates) data/knowledge_base/chroma_db, collection "healthassist_medical_kb"
    store.add_chunks(chunks, embeddings)          # {"added": n, "updated": n, "unchanged": n}
    store.query(query_vector, k=5)                # nearest chunks with their metadata and cosine similarity

WHAT IS STORED, per chunk: the chunk text, its embedding (computed by embedding_service, NOT by Chroma), and flat metadata: document id, title, source organisation, source URL, publication and
last-updated dates (an empty string where the source gave none: Chroma cannot hold None, and `query` turns "" back into None), collection date, document type, licence, heading, chunk position, the
chunk's SHA-256. No API key, password or user data is ever stored. The collection's own metadata records the embedding model and dimension, and the distance (cosine).

SAFETY RULES
  * DUPLICATES: a chunk id is stored once. Adding the same chunk again does nothing (`unchanged`); the same id with different text replaces it (`updated`). Duplicate ids inside one call are an error.
  * INCREMENTAL UPDATES: `sync_document` makes a document's stored chunks equal to a new list (adds, replaces, and removes chunks that no longer exist); `delete_document` removes one document.
  * COMPATIBILITY: opening a collection that was built with a different embedding model or dimension raises VectorStoreError instead of mixing vector spaces.
  * UNAVAILABLE DATABASE: every failure of Chroma surfaces as VectorStoreError (the retriever turns it into an explicit "unavailable" state, never into an invented result).
  * `inspect()` shows what is in the collection (count, per-source and per-type counts, model, dimension, path).
This module imports nothing from the emergency, ML, NLP or language-model code.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path

import numpy as np

from .config import RagSettings, get_rag_settings
from .document_chunker import Chunk

log = logging.getLogger("healthcare.rag")
META_FIELDS = ("document_id", "title", "source", "source_url", "publication_date", "last_updated", "collected_date", "doc_type", "license", "heading", "date_note", "content_sha256")


class VectorStoreError(RuntimeError):
    pass


def _flat(c: Chunk) -> dict:
    d = c.to_dict()
    m = {k: ("" if d.get(k) is None else str(d[k])) for k in META_FIELDS}
    m["chunk_index"] = int(c.chunk_index)
    m["n_chunks"] = int(c.n_chunks)
    m["char_start"] = int(c.char_start)
    m["char_end"] = int(c.char_end)
    return m


def _unflat(meta: dict) -> dict:
    out = {k: (meta.get(k) if meta.get(k, "") != "" else None) for k in META_FIELDS}
    for k in ("chunk_index", "n_chunks", "char_start", "char_end"):
        out[k] = meta.get(k)
    out["heading"] = meta.get("heading") or ""
    return out


_OPEN_LOCK = threading.RLock()


class VectorStore:
    def __init__(self, settings: RagSettings | None = None, path: Path | str | None = None, collection: str | None = None, embedding_model: str | None = None,
                 embedding_dim: int | None = None, create: bool = True):
        self.cfg = settings or get_rag_settings()
        self.path = Path(path or self.cfg.chroma_dir)
        self.name = collection or self.cfg.collection
        self.model = embedding_model or self.cfg.embedding_model
        self.dim = embedding_dim or self.cfg.embedding_dim
        self._client = None
        self._col = None
        self._create = create

    # ---- connection
    def _open(self):
        if self._col is not None:
            return self._col
        with _OPEN_LOCK:                              # Chroma fails ("could not connect to tenant") when two threads create a client at once, as at start-up
            return self._col if self._col is not None else self._connect()

    def _connect(self):
        try:
            import chromadb
            from chromadb.config import Settings as ChromaSettings
            if not self._create and not self.path.exists():
                raise VectorStoreError(f"no vector database at {self.path}; build it with: python -m backend.app.rag.build_knowledge_base")
            self.path.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self.path), settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True))
            existing = {c.name if hasattr(c, "name") else c for c in self._client.list_collections()}
            if self.name not in existing and not self._create:
                raise VectorStoreError(f"collection {self.name!r} does not exist in {self.path}; build it with: python -m backend.app.rag.build_knowledge_base")
            col = self._client.get_or_create_collection(name=self.name, metadata={"hnsw:space": "cosine", "embedding_model": self.model, "embedding_dim": self.dim}, embedding_function=None)
        except VectorStoreError:
            raise
        except Exception as exc:                                              # noqa: BLE001
            raise VectorStoreError(f"the vector database could not be opened ({type(exc).__name__}: {str(exc)[:160]})") from exc
        meta = col.metadata or {}
        if meta.get("embedding_model") not in (None, self.model) or meta.get("embedding_dim") not in (None, self.dim):
            raise VectorStoreError(f"the collection was built with {meta.get('embedding_model')} ({meta.get('embedding_dim')} dimensions), not {self.model} ({self.dim}): rebuild it or use the same model")
        self._col = col
        return col

    def _guard(self, fn):
        try:
            return fn()
        except VectorStoreError:
            raise
        except Exception as exc:                                              # noqa: BLE001
            raise VectorStoreError(f"vector database error ({type(exc).__name__}: {str(exc)[:160]})") from exc

    def _batch(self) -> int:
        try:
            return max(100, min(5000, int(self._client.get_max_batch_size())))
        except Exception:                                                     # noqa: BLE001
            return 2000

    # ---- reading
    def count(self) -> int:
        return self._guard(lambda: self._open().count())

    def existing_hashes(self, ids: list[str]) -> dict[str, str]:
        """id -> stored content hash, for the ids that exist."""
        col = self._open()
        out: dict[str, str] = {}

        def run():
            for i in range(0, len(ids), 2000):
                r = col.get(ids=ids[i:i + 2000], include=["metadatas"])
                for cid, m in zip(r["ids"], r["metadatas"]):
                    out[cid] = (m or {}).get("content_sha256", "")
        self._guard(run)
        return out

    def document_chunk_ids(self, document_id: str) -> list[str]:
        col = self._open()
        return self._guard(lambda: col.get(where={"document_id": document_id}, include=[])["ids"])

    def document_chunks(self, document_id: str) -> list[tuple[str, str]]:
        """(chunk id, text) of one stored document."""
        col = self._open()
        r = self._guard(lambda: col.get(where={"document_id": document_id}, include=["documents"]))
        return list(zip(r["ids"], r["documents"]))

    def query(self, vector, k: int = 5, where: dict | None = None) -> list[dict]:
        """The k nearest chunks. Each result: chunk_id, text, similarity (cosine, 1 = identical direction), and the unflattened metadata. Empty list when the collection is empty."""
        col = self._open()
        v = np.asarray(vector, dtype=np.float32).reshape(-1)
        if v.shape[0] != self.dim:
            raise VectorStoreError(f"query vector has {v.shape[0]} dimensions, the collection has {self.dim}")
        n = self._guard(col.count)
        if n == 0:
            return []
        r = self._guard(lambda: col.query(query_embeddings=[v.tolist()], n_results=min(max(1, k), n), where=where, include=["documents", "metadatas", "distances"]))
        out = []
        for cid, doc, meta, dist in zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0]):
            out.append({"chunk_id": cid, "text": doc, "similarity": float(1.0 - dist), **_unflat(meta or {})})
        return out

    def inspect(self, sample: int = 3) -> dict:
        col = self._open()
        meta = col.metadata or {}
        n = self._guard(col.count)
        by_source: dict = {}
        by_type: dict = {}
        docs: set = set()
        for i in range(0, n, 5000):
            r = self._guard(lambda: col.get(limit=5000, offset=i, include=["metadatas"]))
            for m in r["metadatas"]:
                by_source[m.get("source", "")] = by_source.get(m.get("source", ""), 0) + 1
                by_type[m.get("doc_type", "")] = by_type.get(m.get("doc_type", ""), 0) + 1
                docs.add(m.get("document_id"))
        s = self._guard(lambda: col.get(limit=sample, include=["documents", "metadatas"]))
        return {"path": str(self.path), "collection": self.name, "chunks": n, "documents": len(docs), "chunks_by_source": by_source, "chunks_by_document_type": by_type,
                "embedding_model": meta.get("embedding_model"), "embedding_dim": meta.get("embedding_dim"), "distance": meta.get("hnsw:space"),
                "sample": [{"chunk_id": i, "text": (d or "")[:120], "source": (m or {}).get("source")} for i, d, m in zip(s["ids"], s["documents"], s["metadatas"])]}

    # ---- writing
    def add_chunks(self, chunks: list[Chunk], embeddings: np.ndarray) -> dict:
        """Store chunks with their embeddings. Same id and same text: skipped. Same id, different text: replaced. Duplicate ids inside the call raise VectorStoreError."""
        if len(chunks) != len(embeddings):
            raise VectorStoreError(f"{len(chunks)} chunks but {len(embeddings)} embeddings")
        ids = [c.chunk_id for c in chunks]
        if len(ids) != len(set(ids)):
            raise VectorStoreError("duplicate chunk ids in one call")
        emb = np.asarray(embeddings, dtype=np.float32)
        if len(chunks) and (emb.ndim != 2 or emb.shape[1] != self.dim or not np.all(np.isfinite(emb))):
            raise VectorStoreError(f"embeddings must be finite with {self.dim} dimensions, got shape {emb.shape}")
        col = self._open()
        have = self.existing_hashes(ids)
        added = updated = unchanged = 0
        todo_idx = []
        for i, c in enumerate(chunks):
            if c.chunk_id in have and have[c.chunk_id] == c.content_sha256:
                unchanged += 1
            else:
                todo_idx.append(i)
                if c.chunk_id in have:
                    updated += 1
                else:
                    added += 1
        step = self._batch()
        for s in range(0, len(todo_idx), step):
            part = todo_idx[s:s + step]
            self._guard(lambda: col.upsert(ids=[chunks[i].chunk_id for i in part], embeddings=emb[part].tolist(), documents=[chunks[i].text for i in part], metadatas=[_flat(chunks[i]) for i in part]))
        return {"added": added, "updated": updated, "unchanged": unchanged}

    def delete_document(self, document_id: str) -> int:
        ids = self.document_chunk_ids(document_id)
        if ids:
            col = self._open()
            self._guard(lambda: col.delete(ids=ids))
        return len(ids)

    def sync_document(self, document_id: str, chunks: list[Chunk], embeddings: np.ndarray) -> dict:
        """Make the stored chunks of one document exactly `chunks`: add new, replace changed, remove stale."""
        if any(c.document_id != document_id for c in chunks):
            raise VectorStoreError("sync_document received a chunk of another document")
        result = self.add_chunks(chunks, embeddings) if chunks else {"added": 0, "updated": 0, "unchanged": 0}
        keep = {c.chunk_id for c in chunks}
        stale = [i for i in self.document_chunk_ids(document_id) if i not in keep]
        if stale:
            col = self._open()
            self._guard(lambda: col.delete(ids=stale))
        result["removed"] = len(stale)
        return result

    def reset(self) -> None:
        """Delete the collection (for a full rebuild and for tests)."""
        self._open()
        self._guard(lambda: self._client.delete_collection(self.name))
        self._col = None
