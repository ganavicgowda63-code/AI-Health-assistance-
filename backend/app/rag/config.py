"""Settings and paths of the Phase 6 RAG system (educational prototype). Everything can be overridden with an environment variable; nothing secret is stored here.

    RAG_KB_DIR            where the knowledge base lives (default: <project>/knowledge_base)
    RAG_EMBEDDING_MODEL   Sentence Transformers model (default BAAI/bge-small-en-v1.5)
    RAG_CHUNK_SIZE        characters per chunk (default 700)       RAG_CHUNK_OVERLAP  characters of overlap (default 100)
    RAG_TOP_K             chunks handed to the answer step (default 5)
    RAG_MIN_SIMILARITY    best cosine similarity needed to answer at all (default 0.75; see docs/rag/phase6_retrieval_evaluation.md for how it was checked)
    RAG_COLLECTION        ChromaDB collection name

The LLM is NOT configured here: the existing settings in backend/app/core/config.py (LLM_PROVIDER, OLLAMA_MODEL, ANTHROPIC_API_KEY ...) are reused.
This package imports nothing from the emergency, ML or NLP code.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PHASE1_DOCS = ROOT / "data" / "medical_documents"
MEDQUAD_CLEAN = ROOT / "data" / "processed" / "medquad" / "medquad_clean.csv"


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class RagSettings:
    kb_dir: Path
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    query_prefix: str = "Represent this sentence for searching relevant passages: "          # what bge models expect in front of a QUESTION (not in front of passages)
    chunk_size: int = 700
    chunk_overlap: int = 100
    top_k: int = 5
    min_similarity: float = 0.75
    collection: str = "healthassist_medical_kb"
    embed_batch_size: int = 32
    max_query_chars: int = 1000

    @property
    def documents_dir(self) -> Path:
        return self.kb_dir / "documents"

    @property
    def processed_dir(self) -> Path:
        return self.kb_dir / "processed"

    @property
    def chroma_dir(self) -> Path:
        return self.kb_dir / "chroma_db"

    @property
    def metadata_dir(self) -> Path:
        return self.kb_dir / "metadata"


def get_rag_settings() -> RagSettings:
    return RagSettings(kb_dir=Path(os.getenv("RAG_KB_DIR") or ROOT / "data" / "knowledge_base"), embedding_model=os.getenv("RAG_EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5"),
                       chunk_size=_int("RAG_CHUNK_SIZE", 700), chunk_overlap=_int("RAG_CHUNK_OVERLAP", 100), top_k=_int("RAG_TOP_K", 5),
                       min_similarity=_float("RAG_MIN_SIMILARITY", 0.75), collection=os.getenv("RAG_COLLECTION", "healthassist_medical_kb"))
