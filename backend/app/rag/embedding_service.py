"""Text embeddings for the RAG knowledge base (Phase 6; educational prototype).

    svc = EmbeddingService()                  # local Sentence Transformers model, no API, no network after the first download
    vectors = svc.embed_texts(["...", "..."]) # float32 array (n, 384), unit length
    q = svc.embed_query("What are the symptoms of dengue?")

MODEL: BAAI/bge-small-en-v1.5, chosen in the first build's evaluation (docs/archive/first_version/rag.md): 384 dimensions, about 130 MB on disk, about 0.5 GB of memory, CPU only is fine. On the project's laptop (12 cores,
no GPU use) it embeds about 9 chunks per second, so the full knowledge base (about 47,000 chunks) takes roughly 1.5 hours ONCE. Questions need the model too (a few milliseconds each).
bge models expect a fixed instruction in front of a QUESTION (not in front of passages); `embed_query` adds it.

WHAT THE SERVICE DOES
  * runs locally (the model is read from the Hugging Face cache; nothing is sent anywhere);
  * embeds in batches, sorted by length so short texts do not wait for long ones; texts longer than the model's input limit (256 tokens, set below; a 700-character chunk with its title is about 170)
    are truncated by the model, and `truncated_count` reports how many were near the limit so long chunks are noticed, not silent;
  * VALIDATES every vector: the right shape and dimension, finite numbers, unit length. A wrong or damaged result raises EmbeddingError instead of being stored;
  * NEVER RE-EMBEDS what it has already embedded: an on-disk cache (SQLite, data/knowledge_base/metadata/embedding_cache.sqlite) keyed by the model name and the exact text. A build that is interrupted
    resumes where it stopped, and a rebuild after a small change embeds only the changed chunks;
  * saves its configuration (model, dimension, prefix, versions) to data/knowledge_base/metadata/embedding_config.json. The vector store refuses a collection built with a different model or dimension.
`encoder=` lets tests inject a small deterministic encoder; nothing else in the pipeline changes.
This module imports nothing from the emergency, ML, NLP or language-model code.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from .config import RagSettings, get_rag_settings

log = logging.getLogger("healthcare.rag")
MAX_SEQ_LENGTH = 256


class EmbeddingError(RuntimeError):
    pass


class EmbeddingCache:
    """key = sha256(model + text) -> float32 vector. SQLite, so a crash never corrupts earlier entries."""

    def __init__(self, path: Path | None):
        self.path = path
        self._lock = threading.Lock()
        if path is None:
            self._mem: dict[str, bytes] = {}
            self._db = None
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("CREATE TABLE IF NOT EXISTS emb (key TEXT PRIMARY KEY, dim INTEGER NOT NULL, vec BLOB NOT NULL)")
        self._db.commit()

    @staticmethod
    def key(model: str, text: str) -> str:
        return hashlib.sha256((model + "\x00" + text).encode("utf-8")).hexdigest()

    def get_many(self, keys: list[str]) -> dict[str, np.ndarray]:
        out: dict[str, np.ndarray] = {}
        with self._lock:
            if self._db is None:
                return {k: np.frombuffer(self._mem[k], dtype=np.float32) for k in keys if k in self._mem}
            for i in range(0, len(keys), 500):
                part = keys[i:i + 500]
                q = "SELECT key, vec FROM emb WHERE key IN (%s)" % ",".join("?" * len(part))
                for k, blob in self._db.execute(q, part):
                    out[k] = np.frombuffer(blob, dtype=np.float32)
        return out

    def put_many(self, items: dict[str, np.ndarray]) -> None:
        with self._lock:
            if self._db is None:
                for k, v in items.items():
                    self._mem[k] = np.asarray(v, dtype=np.float32).tobytes()
                return
            self._db.executemany("INSERT OR REPLACE INTO emb (key, dim, vec) VALUES (?, ?, ?)", [(k, int(v.shape[0]), np.asarray(v, dtype=np.float32).tobytes()) for k, v in items.items()])
            self._db.commit()

    def __len__(self) -> int:
        with self._lock:
            if self._db is None:
                return len(self._mem)
            return self._db.execute("SELECT COUNT(*) FROM emb").fetchone()[0]

    def close(self) -> None:
        if self._db is not None:
            self._db.close()


class EmbeddingService:
    def __init__(self, settings: RagSettings | None = None, encoder: Callable[[list[str]], np.ndarray] | None = None, cache_path: Path | None | str = "default", dim: int | None = None):
        self.cfg = settings or get_rag_settings()
        self.model_name = self.cfg.embedding_model
        self.dim = dim or self.cfg.embedding_dim
        self._encoder = encoder
        self._model = None
        self._load_lock = threading.Lock()
        if cache_path == "default":
            cache_path = self.cfg.metadata_dir / "embedding_cache.sqlite"
        self.cache = EmbeddingCache(Path(cache_path) if cache_path else None)
        self.stats = {"requested": 0, "from_cache": 0, "computed": 0, "near_limit": 0, "seconds": 0.0}
        self.truncated_count = 0

    # ---- the model (loaded on first use, never at import)
    def _load(self):
        with self._load_lock:
            if self._model is None:
                from sentence_transformers import SentenceTransformer
                try:
                    self._model = SentenceTransformer(self.model_name, device="cpu")
                except Exception as exc:                                      # noqa: BLE001  a missing model must be a clear error, not a stack trace
                    raise EmbeddingError(f"the embedding model {self.model_name!r} could not be loaded ({type(exc).__name__}); download it once with network access") from exc
                self._model.max_seq_length = MAX_SEQ_LENGTH
        return self._model

    def _encode(self, texts: list[str]) -> np.ndarray:
        if self._encoder is not None:
            return np.asarray(self._encoder(texts), dtype=np.float32)
        model = self._load()
        return np.asarray(model.encode(texts, batch_size=self.cfg.embed_batch_size, normalize_embeddings=True, show_progress_bar=False), dtype=np.float32)

    def validate(self, vectors: np.ndarray, n: int) -> np.ndarray:
        v = np.asarray(vectors, dtype=np.float32)
        if v.ndim != 2 or v.shape != (n, self.dim):
            raise EmbeddingError(f"unexpected embedding shape {v.shape}; expected ({n}, {self.dim}) for {self.model_name}")
        if not np.all(np.isfinite(v)):
            raise EmbeddingError("the embeddings contain NaN or infinite values")
        norms = np.linalg.norm(v, axis=1)
        if np.any(norms < 0.5) or np.any(norms > 1.5):
            raise EmbeddingError("the embeddings are not unit length (a damaged result or a model that does not normalise)")
        return v / norms[:, None]

    # ---- public
    def embed_texts(self, texts: list[str], progress: Callable[[int, int], None] | None = None, checkpoint_every: int = 256) -> np.ndarray:
        """Embeddings of passages, in the order given. Cached texts are not recomputed."""
        texts = [t if isinstance(t, str) else str(t) for t in texts]
        t0 = time.perf_counter()
        n = len(texts)
        if n == 0:
            return np.zeros((0, self.dim), dtype=np.float32)
        keys = [EmbeddingCache.key(self.model_name, t) for t in texts]
        have = self.cache.get_many(list(dict.fromkeys(keys)))
        missing = [i for i, k in enumerate(keys) if k not in have]
        unique_missing = list(dict.fromkeys(keys[i] for i in missing))
        first_index = {keys[i]: i for i in reversed(missing)}
        todo = sorted(unique_missing, key=lambda k: len(texts[first_index[k]]))
        self.stats["requested"] += n
        self.stats["from_cache"] += n - len(missing)
        done = 0
        for s in range(0, len(todo), checkpoint_every):
            batch_keys = todo[s:s + checkpoint_every]
            batch_texts = [texts[first_index[k]] for k in batch_keys]
            vecs = self.validate(self._encode(batch_texts), len(batch_texts))
            self.cache.put_many({k: v for k, v in zip(batch_keys, vecs)})
            for k, v in zip(batch_keys, vecs):
                have[k] = v
            self.stats["near_limit"] += sum(1 for t in batch_texts if len(t) > 900)
            done += len(batch_keys)
            self.stats["computed"] += len(batch_keys)
            if progress:
                progress(done, len(todo))
        self.stats["seconds"] += time.perf_counter() - t0
        out = np.stack([have[k] for k in keys]).astype(np.float32)
        return self.validate(out, n)

    def embed_query(self, question: str) -> np.ndarray:
        """One question -> a (dim,) vector (with the bge instruction in front). Questions are not cached on disk."""
        if not isinstance(question, str) or not question.strip():
            raise EmbeddingError("an empty question cannot be embedded")
        v = self.validate(self._encode([self.cfg.query_prefix + question.strip()]), 1)
        return v[0]

    # ---- configuration record
    def config_record(self) -> dict:
        import sentence_transformers
        return {"model": self.model_name, "dimension": self.dim, "normalised": True, "similarity": "cosine (dot product of unit vectors)", "max_seq_length": MAX_SEQ_LENGTH,
                "query_prefix": self.cfg.query_prefix, "batch_size": self.cfg.embed_batch_size, "device": "cpu", "sentence_transformers": sentence_transformers.__version__,
                "numpy": np.__version__, "passage_text": "title + heading + chunk text (document_chunker.Chunk.embed_text)",
                "resources": "about 130 MB model on disk, about 0.5 GB RAM, about 9 chunks per second on CPU"}

    def save_config(self, path: Path | None = None) -> Path:
        p = Path(path or self.cfg.metadata_dir / "embedding_config.json")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.config_record(), indent=1), encoding="utf-8")
        return p
