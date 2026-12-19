"""Build (or update) the RAG knowledge base: documents -> chunks -> embeddings -> ChromaDB.

    python -m backend.app.rag.build_knowledge_base                 # everything (about 1.5 hours the first time on a CPU; safe to stop and run again)
    python -m backend.app.rag.build_knowledge_base --no-medquad    # only WHO, NHS and MedlinePlus (about 10 minutes)
    python -m backend.app.rag.build_knowledge_base --limit 500     # a small test build

INCREMENTAL AND RESUMABLE: embeddings are cached on disk by model and exact text, and chunks already in the database with the same text are skipped, so running it again after an interruption or a small
change does only the missing work. `--prune` also removes chunks whose documents are gone. `--reset` deletes the collection first (a full rebuild; cached embeddings are still reused).

INPUTS (read only; nothing in the source data is modified): the Phase 1 WHO/NHS pages and MedlinePlus topics, the Phase 2 cleaned MedQuAD answers, and any TXT/PDF/HTML/JSON/CSV files you put in
data/knowledge_base/documents/ (with an optional `<file>.meta.json` of metadata: see document_loader.py).
OUTPUTS in knowledge_base/: metadata/source_inventory.json and load_report.json (every document's metadata, what was skipped and why, duplicates), processed/chunks.jsonl, metadata/embedding_config.json,
metadata/build_report.json, and chroma_db/ (the vector database).
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from .config import RagSettings, get_rag_settings
from .document_chunker import chunk_documents
from .document_loader import LoadReport, load_path, load_project_corpora
from .embedding_service import EmbeddingService
from .vector_store import VectorStore

log = logging.getLogger("healthcare.rag")
MIN_CHUNK_CHARS = 40           # a chunk shorter than this (an image caption, a repeated question) carries no information


def collect_documents(cfg: RagSettings, include_medquad: bool = True, include_user_files: bool = True) -> LoadReport:
    report = load_project_corpora(include_medquad=include_medquad)
    if include_user_files and cfg.documents_dir.is_dir():
        extra = load_path(cfg.documents_dir)
        known = {d.document_id for d in report.loaded}
        for d in extra.loaded:
            if d.document_id in known:
                report.conflicts.append({"document_id": d.document_id, "origin": d.origin, "reason": "same id as a project corpus document"})
            else:
                report.loaded.append(d)
        report.skipped += extra.skipped
        report.duplicates += extra.duplicates
        report.conflicts += extra.conflicts
    return report


def write_inventory(cfg: RagSettings, report: LoadReport) -> None:
    cfg.metadata_dir.mkdir(parents=True, exist_ok=True)
    by: dict = {}
    for d in report.loaded:
        k = (d.source, d.doc_type)
        e = by.setdefault(k, {"source": d.source, "doc_type": d.doc_type, "documents": 0, "characters": 0, "with_publication_date": 0, "with_last_updated": 0, "with_url": 0, "licences": set(),
                               "collected": set()})
        e["documents"] += 1
        e["characters"] += len(d.text)
        e["with_publication_date"] += bool(d.publication_date)
        e["with_last_updated"] += bool(d.last_updated)
        e["with_url"] += bool(d.source_url)
        if d.license:
            e["licences"].add(d.license)
        if d.collected_date:
            e["collected"].add(d.collected_date)
    summary = [{**{k: v for k, v in e.items() if k not in ("licences", "collected")}, "licences": sorted(e["licences"]), "collected": sorted(e["collected"])} for e in by.values()]
    (cfg.metadata_dir / "source_inventory.json").write_text(json.dumps({"summary": summary, "documents": [d.record() for d in report.loaded]}, ensure_ascii=False), encoding="utf-8")
    (cfg.metadata_dir / "load_report.json").write_text(json.dumps({"summary": report.summary(), "skipped": report.skipped, "duplicates": report.duplicates, "conflicts": report.conflicts}, indent=1,
                                                                    ensure_ascii=False), encoding="utf-8")


def build(cfg: RagSettings | None = None, include_medquad: bool = True, limit: int | None = None, reset: bool = False, prune: bool = False, group: int = 1000,
          service: EmbeddingService | None = None, store: VectorStore | None = None, log_fn=print) -> dict:
    cfg = cfg or get_rag_settings()
    t0 = time.time()
    report = collect_documents(cfg, include_medquad)
    docs = report.loaded if limit is None else report.loaded[:limit]
    log_fn(f"documents: {len(docs):,} loaded ({report.summary()})")
    write_inventory(cfg, report)
    chunks = [c for c in chunk_documents(docs, cfg.chunk_size, cfg.chunk_overlap) if len(c.text) >= MIN_CHUNK_CHARS]
    short = sum(1 for _ in chunk_documents(docs, cfg.chunk_size, cfg.chunk_overlap)) - len(chunks)
    cfg.processed_dir.mkdir(parents=True, exist_ok=True)
    with open(cfg.processed_dir / "chunks.jsonl", "w", encoding="utf-8") as fh:
        for c in chunks:
            fh.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")
    log_fn(f"chunks: {len(chunks):,} (size {cfg.chunk_size}, overlap {cfg.chunk_overlap}; {short} dropped as shorter than {MIN_CHUNK_CHARS} characters)")
    service = service or EmbeddingService(cfg)
    store = store or VectorStore(cfg)
    if reset:
        store.reset()
    totals = {"added": 0, "updated": 0, "unchanged": 0}
    for s in range(0, len(chunks), group):
        part = chunks[s:s + group]
        vecs = service.embed_texts([c.embed_text for c in part])
        r = store.add_chunks(part, vecs)
        for k in totals:
            totals[k] += r[k]
        log_fn(f"  {min(s + group, len(chunks)):,}/{len(chunks):,} chunks | computed {service.stats['computed']:,}, from cache {service.stats['from_cache']:,} | stored {store.count():,} | {time.time() - t0:.0f} s")
    pruned = 0
    if prune:
        keep = {c.chunk_id for c in chunks}
        col = store._open()
        stored = col.get(include=[])["ids"]
        stale = [i for i in stored if i not in keep]
        for i in range(0, len(stale), 2000):
            col.delete(ids=stale[i:i + 2000])
        pruned = len(stale)
    service.save_config()
    out = {"built": time.strftime("%Y-%m-%d %H:%M:%S"), "documents": len(docs), "chunks": len(chunks), "chunk_size": cfg.chunk_size, "chunk_overlap": cfg.chunk_overlap, "embedding_model": cfg.embedding_model,
           "stored_chunks": store.count(), "pruned": pruned, **totals, "embedding_stats": service.stats, "load_summary": report.summary(), "seconds": round(time.time() - t0, 1),
           "stored_chunks_by_source": store.inspect()["chunks_by_source"]}
    (cfg.metadata_dir / "build_report.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    log_fn(f"done in {out['seconds']} s: {out['stored_chunks']:,} chunks stored")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--no-medquad", action="store_true", help="WHO, NHS and MedlinePlus only")
    ap.add_argument("--limit", type=int, default=None, help="only the first N documents (test build)")
    ap.add_argument("--reset", action="store_true", help="delete the collection first")
    ap.add_argument("--prune", action="store_true", help="remove stored chunks that are no longer produced by the documents")
    args = ap.parse_args(argv)
    build(include_medquad=not args.no_medquad, limit=args.limit, reset=args.reset, prune=args.prune)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
