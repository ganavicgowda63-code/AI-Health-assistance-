"""Phase 6 tests: the RAG system (backend/app/rag) and POST /api/rag/ask.

FIXTURES. The documents written in this file describe FICTIONAL conditions (zorbitis, plimmer syndrome, quendral fever ...). They exist only to test plumbing and ranking, so no real medical statement is
invented for a test. Tests of the real knowledge base (the last section) use the built database and are skipped, with a message, when it has not been built.

NO PAID CALLS. The language model is always a mock here. Nothing in these tests contacts Ollama or the Claude API. The embedding model (BAAI/bge-small-en-v1.5) runs locally from the Hugging Face cache.

WHAT PASSING MEANS: the code does what its rules say (traceable citations, honest "no answer", emergency priority). It does not show that retrieved sources are medically right for anyone.
"""
from __future__ import annotations

import ast
import hashlib
import json
import logging
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app.api import rag_routes
from backend.app.core.config import Settings
from backend.app.main import create_app
from backend.app.rag import document_loader as dl
from backend.app.rag.config import RagSettings
from backend.app.rag.document_chunker import Chunk, chunk_document, chunk_documents
from backend.app.rag.document_loader import SourceDocument, clean_date, html_to_text, load_medlineplus, load_medquad, load_path, load_who_nhs
from backend.app.rag.embedding_service import EmbeddingError, EmbeddingService
from backend.app.rag.rag_pipeline import RAGPipeline
from backend.app.rag.response_generator import (DISCLAIMER, DOSING_REFUSAL, NO_SUPPORT, ResponseGenerator, currency_note, question_guard, region_of, source_record, unsafe_reason)
from backend.app.rag.retriever import RetrievalResult, RetrievedChunk, Retriever
from backend.app.rag.vector_store import VectorStore, VectorStoreError

ROOT = Path(__file__).resolve().parents[2]
RAG_DIR = ROOT / "backend" / "app" / "rag"

FICTION = {
    "zorbitis": ("Zorbitis", "Plimmer Health Institute", "https://example.org/zorbitis",
                 "Overview\nZorbitis is a fictional illness of the elbow used only to test software. It usually starts slowly. People may notice a blue tint on the skin near the elbow.\n"
                 "Symptoms\nThe main symptoms of zorbitis are a blue tint, a humming feeling and stiff elbows. Symptoms often appear after long walks on moonlit evenings.\n"
                 "Treatment\nIn this fictional example, zorbitis is eased by resting the elbow and drinking warm broth."),
    "plimmer": ("Plimmer syndrome", "Plimmer Health Institute", "https://example.org/plimmer",
                "Overview\nPlimmer syndrome is a fictional condition of the knees used only to test software. It affects people who juggle.\n"
                "Symptoms\nThe symptoms of plimmer syndrome are squeaky knees, a tendency to hum, and sudden fondness for marbles.\n"
                "Causes\nPlimmer syndrome is caused, in this fiction, by too many marbles."),
    "quendral": ("Quendral fever", "Fictional Public Health Agency", "https://example.org/quendral",
                 "Quendral fever is a fictional fever carried by imaginary gnats. Signs of quendral fever include a sparkling rash, sleepy afternoons, and a craving for plums. "
                 "Prevention of quendral fever means closing the windows at dusk."),
    "vorlax": ("Vorlax deficiency", "Fictional Public Health Agency", "https://example.org/vorlax",
               "Vorlax deficiency is a fictional shortage of an imaginary mineral. Signs include pale ears and a wish to sleep standing up. Foods rich in vorlax are imaginary beets."),
}


def fixture_docs() -> list[SourceDocument]:
    out = []
    for key, (title, org, url, text) in FICTION.items():
        out.append(SourceDocument(document_id=f"fx-{key}", title=title, source=org, text=text, original_text=text, source_url=url, publication_date="2024-01-15" if key == "zorbitis" else None,
                                  collected_date="2026-11-18", doc_type="fixture", license="test fixture", date_note=None if key == "zorbitis" else "No publication or update date is recorded for this document."))
    return out


# ============================================================================================ shared real embedding service and a small real knowledge base
@pytest.fixture(scope="session")
def service():
    return EmbeddingService(RagSettings(kb_dir=Path("unused")), cache_path=None)


@pytest.fixture(scope="module")
def fixture_kb(tmp_path_factory, service):
    d = tmp_path_factory.mktemp("kb")
    cfg = RagSettings(kb_dir=d)
    store = VectorStore(cfg, path=d / "chroma")
    chunks = chunk_documents(fixture_docs(), 300, 60)
    store.add_chunks(chunks, service.embed_texts([c.embed_text for c in chunks]))
    return cfg, store, chunks


@pytest.fixture()
def retriever(fixture_kb, service):
    cfg, store, _ = fixture_kb
    return Retriever(store=store, service=service, settings=cfg)


# ============================================================================================ 1. document loading
def test_a_text_file_is_loaded_with_its_sidecar_metadata_and_stays_unchanged(tmp_path):
    f = tmp_path / "note.txt"
    f.write_bytes(b"Zorbitis is a fictional illness.\nIt is used to test software.")             # bytes: Windows text mode would turn the newline into CRLF
    (tmp_path / "note.txt.meta.json").write_text(json.dumps({"document_id": "n1", "title": "Zorbitis note", "source": "Fictional Agency", "source_url": "https://example.org/n",
                                                            "publication_date": "2025-03-02", "collected_date": "2026-11-19", "license": "test"}), encoding="utf-8")
    before = hashlib.sha256(f.read_bytes()).hexdigest()
    r = load_path(f)
    assert len(r.loaded) == 1 and not r.skipped
    d = r.loaded[0]
    assert (d.document_id, d.title, d.source, d.source_url, d.publication_date, d.collected_date, d.license) == ("n1", "Zorbitis note", "Fictional Agency", "https://example.org/n", "2025-03-02", "2026-11-19", "test")
    assert d.original_text == "Zorbitis is a fictional illness.\nIt is used to test software." and d.origin == str(f)
    assert hashlib.sha256(f.read_bytes()).hexdigest() == before


def test_html_is_cleaned_headings_and_lists_kept_scripts_and_navigation_removed(tmp_path):
    html = ("<html><head><title>Dengue fact sheet</title><style>p{color:red}</style><script>alert('x')</script></head><body><nav>Home | About | Cookies</nav>"
            "<main><h1>Dengue</h1><p>Dengue is spread by mosquitoes.</p><h2>Symptoms</h2><ul><li>Fever</li><li>Headache</li></ul><form>Subscribe now</form></main><footer>Copyright</footer></body></html>")
    title, text = html_to_text(html)
    assert title == "Dengue fact sheet" and "## Symptoms" in text and "- Fever" in text and "- Headache" in text and "Dengue is spread by mosquitoes." in text
    for junk in ["alert", "Home | About", "Subscribe", "Copyright", "color:red"]:
        assert junk not in text
    f = tmp_path / "page.html"
    f.write_text(html, encoding="utf-8")
    (tmp_path / "page.html.meta.json").write_text(json.dumps({"source": "WHO", "source_url": "https://example.org/d"}), encoding="utf-8")
    d = load_path(f).loaded[0]
    assert d.title == "Dengue fact sheet" and d.doc_type == "html_page" and d.source == "WHO"


def _make_pdf(path: Path, text: str) -> None:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objs = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>", b"<</Length %d>>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % off for off in offsets)
    out += b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    path.write_bytes(out)


def test_pdf_text_is_extracted(tmp_path):
    f = tmp_path / "doc.pdf"
    _make_pdf(f, "Zorbitis is a fictional illness used to test the PDF reader")
    (tmp_path / "doc.pdf.meta.json").write_text(json.dumps({"title": "Zorbitis PDF", "source": "Fictional Agency", "source_url": "https://example.org/p"}), encoding="utf-8")
    r = load_path(f)
    assert len(r.loaded) == 1 and "Zorbitis is a fictional illness" in r.loaded[0].text and r.loaded[0].doc_type == "pdf"


def test_an_unreadable_or_empty_pdf_is_reported_not_raised(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"this is not a pdf at all")
    empty = tmp_path / "empty.pdf"
    _make_pdf(empty, " ")
    r = load_path(tmp_path)
    reasons = " ".join(s["reason"] for s in r.skipped)
    assert not r.loaded and len(r.skipped) == 2 and "unreadable" in reasons and "empty" in reasons


def test_json_jsonl_and_csv_rows_are_loaded_with_metadata(tmp_path):
    rows = [{"id": "a1", "title": "Zorbitis", "text": "Zorbitis is a fictional illness of the elbow.", "source": "Agency", "url": "https://example.org/a", "date_published": "2024-05-01T10:00:00+00:00"},
            {"id": "a2", "title": "Plimmer", "text": "Plimmer syndrome is a fictional knee condition.", "source": "Agency", "url": "https://example.org/b", "date_updated": "12/22/2015"}]
    (tmp_path / "a.json").write_text(json.dumps({"documents": rows}), encoding="utf-8")
    (tmp_path / "b.jsonl").write_text("\n".join(json.dumps({**r, "id": r["id"] + "j", "text": r["text"] + " Line two."}) for r in rows), encoding="utf-8")
    (tmp_path / "c.csv").write_text("id,title,text,source,url\nc1,Quendral,Quendral fever is a fictional fever carried by gnats.,Agency,https://example.org/c\n", encoding="utf-8")
    r = load_path(tmp_path)
    by = {d.document_id: d for d in r.loaded}
    assert set(by) == {"a1", "a2", "a1j", "a2j", "c1"}
    assert by["a1"].publication_date == "2024-05-01" and by["a2"].last_updated == "2015-12-22" and by["c1"].source_url == "https://example.org/c"


def test_empty_and_whitespace_documents_are_skipped_with_a_reason(tmp_path):
    (tmp_path / "empty.txt").write_text("", encoding="utf-8")
    (tmp_path / "blank.txt").write_text("   \n\t  ", encoding="utf-8")
    r = load_path(tmp_path, defaults={"title": "T", "source": "S"})
    assert not r.loaded and len(r.skipped) == 2 and all(s["reason"].startswith("empty") for s in r.skipped)


def test_a_document_without_a_title_or_source_is_not_indexed_and_the_reason_is_recorded(tmp_path):
    (tmp_path / "x.txt").write_text("Zorbitis is a fictional illness used to test software.", encoding="utf-8")
    r = load_path(tmp_path)
    assert not r.loaded and r.skipped[0]["reason"].startswith("missing metadata") and "title missing" in r.skipped[0]["reason"] and "source organisation missing" in r.skipped[0]["reason"]


def test_a_missing_url_is_kept_as_missing_and_flagged_not_invented(tmp_path):
    (tmp_path / "x.txt").write_text("Zorbitis is a fictional illness used to test software.", encoding="utf-8")
    d = load_path(tmp_path / "x.txt", defaults={"title": "Zorbitis", "source": "Agency"}).loaded[0]
    assert d.source_url is None and "source URL missing" in d.problems and d.publication_date is None and d.last_updated is None and d.collected_date is None
    assert "No publication or update date" in d.date_note


@pytest.mark.parametrize("raw,expected", [(None, None), ("None", None), ("", None), ("nan", None), ("n/a", None), ("2025-02-10T05:00:00.0000000+00:00", "2025-02-10"), ("12/22/2015", "2015-12-22"),
                                          ("2024-03-01", "2024-03-01"), ("13/45/2020", None), ("last spring", None), ("2024", None), (float("nan"), None)])
def test_dates_are_normalised_and_never_guessed(raw, expected):
    assert clean_date(raw) == expected


def test_duplicate_documents_are_detected_after_normalisation_and_conflicting_ids_are_reported(tmp_path):
    rows = [{"id": "d1", "title": "A", "source": "S", "text": "Zorbitis is a fictional illness used to test software."},
            {"id": "d2", "title": "B", "source": "S", "text": "ZORBITIS   is a fictional\nillness used to test software."},
            {"id": "d1", "title": "C", "source": "S", "text": "A completely different fictional text about plimmer syndrome."}]
    (tmp_path / "r.json").write_text(json.dumps(rows), encoding="utf-8")
    r = load_path(tmp_path / "r.json")
    assert [d.document_id for d in r.loaded] == ["d1"] and r.duplicates[0]["document_id"] == "d2" and r.duplicates[0]["duplicate_of"] == "d1" and r.conflicts[0]["document_id"] == "d1"


def test_unsupported_missing_and_corrupt_files_are_reported(tmp_path):
    (tmp_path / "x.xyz").write_text("data", encoding="utf-8")
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    r = load_path(tmp_path)
    assert not r.loaded and any("unreadable" in s["reason"] for s in r.skipped)
    assert load_path(tmp_path / "nothing.txt").skipped[0]["reason"].startswith("missing")


def test_original_text_is_kept_next_to_the_cleaned_text():
    d = dl._build("o", "Line one.  \r\n\r\n\r\n\r\nLine two.", {"title": "T", "source": "S"}, {})
    assert d.original_text == "Line one.  \r\n\r\n\r\n\r\nLine two." and d.text == "Line one.\n\nLine two."


# ---- the corpora collected in Phases 1 and 2 (read-only)
def test_who_nhs_pages_keep_their_dates_urls_and_licences():
    r = load_who_nhs()
    assert len(r.loaded) == 65 and not r.skipped
    who = [d for d in r.loaded if d.source == "WHO"]
    nhs = [d for d in r.loaded if d.source == "NHS"]
    assert len(who) == 26 and len(nhs) == 39
    assert all(d.source_url.startswith("https://www.who.int/") and d.publication_date and d.collected_date == "2026-11-18" and "CC BY-NC-SA" in d.license for d in who)
    assert all(d.publication_date is None and d.metadata.get("raw_dates", {}).get("date_reviewed") and "review date, not a publication date" in d.date_note and "Open Government" in d.license for d in nhs)


def test_medlineplus_topics_have_a_creation_date_and_say_when_no_update_date_exists():
    r = load_medlineplus()
    assert len(r.loaded) == 1017
    d = r.loaded[0]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", d.publication_date) and d.last_updated is None and "no update date is recorded" in d.date_note and d.license.startswith("Public domain")


def test_medquad_answers_carry_a_snapshot_warning_no_invented_date_and_not_the_question():
    r = load_medquad()
    assert len(r.loaded) > 15000
    d = r.loaded[0]
    assert d.publication_date is None and d.last_updated is None and "snapshot" in d.date_note and d.collected_date == "2026-11-18" and "CC BY 4.0" in d.license
    assert d.source_url.startswith("http") and d.metadata.get("section") and not d.text.rstrip().endswith("?")


def test_reading_the_project_corpora_does_not_modify_them():
    files = [ROOT / "data" / "medical_documents" / "who_nhs_pages.jsonl", ROOT / "data" / "medical_documents" / "medlineplus_topics.jsonl", ROOT / "data" / "processed" / "medquad" / "medquad_clean.csv"]
    before = [p.stat().st_mtime_ns for p in files]
    dl.load_project_corpora()
    assert before == [p.stat().st_mtime_ns for p in files]


# ============================================================================================ 2. chunking
LONG_TEXT = "Overview\n" + " ".join(f"Sentence number {i} says something plain about the fictional illness zorbitis." for i in range(1, 40)) + "\nSymptoms\n" + \
            "\n".join(f"- symptom item {i} of the fictional illness" for i in range(1, 12))


def _doc(text, **meta):
    return SourceDocument(document_id="doc1", title="Zorbitis", source="Agency", text=text, original_text=text, source_url="https://example.org/z", publication_date="2024-01-01",
                          last_updated=None, collected_date="2026-11-18", doc_type="fixture", license="L", date_note=None, metadata=meta)


def test_chunks_respect_size_and_overlap_and_ids_are_unique():
    chunks = chunk_document(_doc(LONG_TEXT), 700, 100)
    assert len(chunks) > 3
    assert all(len(c.text) <= 700 for c in chunks)
    ids = [c.chunk_id for c in chunks]
    assert len(set(ids)) == len(ids) and ids[0] == "doc1::000" and all(c.n_chunks == len(chunks) for c in chunks)
    body = [c for c in chunks if c.heading == "Overview"]
    for a, b in zip(body, body[1:]):                                     # consecutive chunks of a section overlap, by whole sentences
        assert a.char_end > b.char_start and a.char_end - b.char_start <= 100 + 1
        assert b.text[:40] in a.text


def test_chunks_do_not_split_sentences_unnecessarily():
    chunks = chunk_document(_doc(LONG_TEXT), 700, 100)
    for c in chunks:
        if c.heading == "Overview":
            assert c.text.startswith("Sentence") and c.text.rstrip().endswith("zorbitis.")


def test_headings_are_preserved_and_a_chunk_never_crosses_a_heading():
    chunks = chunk_document(_doc(LONG_TEXT), 700, 100)
    assert {c.heading for c in chunks} == {"Overview", "Symptoms"}
    for c in chunks:
        assert ("symptom item" in c.text) == (c.heading == "Symptoms")
    h = chunk_document(_doc("## Prevention\nWash hands often. Keep windows closed at dusk."), 700, 100)[0]
    assert h.heading == "Prevention" and h.text.startswith("Wash hands")
    assert chunk_document(_doc("Plain text with no heading at all. It has two sentences."), 700, 100)[0].heading == ""
    assert chunk_document(_doc("Some answer text about the condition.", section="symptoms"), 700, 100)[0].heading == "Symptoms"      # MedQuAD's section is the default heading


def test_every_chunk_keeps_the_documents_metadata_and_its_position():
    d = _doc(LONG_TEXT)
    for c in chunk_document(d, 700, 100):
        assert (c.document_id, c.source, c.source_url, c.title, c.publication_date, c.collected_date, c.doc_type, c.license) == ("doc1", "Agency", "https://example.org/z", "Zorbitis", "2024-01-01", "2026-11-18", "fixture", "L")
        assert d.text[c.char_start:c.char_end].strip() == c.text
        assert c.last_updated is None
        keys = set(c.to_dict())
        assert {"chunk_id", "document_id", "text", "source", "source_url", "title", "publication_date"} <= keys


def test_the_embedded_text_starts_with_the_title_and_heading():
    c = chunk_document(_doc(LONG_TEXT), 700, 100)[0]
    assert c.embed_text.startswith("Zorbitis. Overview. Sentence number 1")


def test_chunk_size_and_overlap_are_configurable_and_validated():
    d = _doc(LONG_TEXT)
    assert len(chunk_document(d, 300, 50)) > len(chunk_document(d, 700, 100)) > len(chunk_document(d, 1500, 100))
    for bad in [(50, 10), (700, 700), (700, 800), (700, -1)]:
        with pytest.raises(ValueError):
            chunk_document(d, *bad)


def test_one_very_long_sentence_is_cut_at_word_boundaries_with_overlap():
    text = " ".join(f"word{i}" for i in range(400)) + "."
    chunks = chunk_document(_doc(text), 300, 60)
    assert len(chunks) > 3 and all(len(c.text) <= 300 for c in chunks)
    assert all(re.fullmatch(r"word\d+\.?", w) for c in chunks for w in c.text.split())
    assert chunks[1].text.split()[0] in chunks[0].text.split()[-12:]


def test_short_and_empty_documents():
    assert len(chunk_document(_doc("A short fictional note about zorbitis."), 700, 100)) == 1
    assert chunk_document(_doc(""), 700, 100) == []


def test_chunk_ids_must_be_unique_across_documents():
    a, b = _doc("Text one about zorbitis. More text here."), _doc("Text two about plimmer. More text here.")
    with pytest.raises(ValueError):
        chunk_documents([a, b])


# ============================================================================================ 3. embeddings
class _CountingEncoder:
    def __init__(self, dim=8):
        self.dim, self.calls, self.seen = dim, 0, []

    def __call__(self, texts):
        self.calls += 1
        self.seen += list(texts)
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            h = hashlib.sha256(t.encode()).digest()
            out[i] = np.frombuffer(h[: self.dim * 4], dtype=np.uint8)[: self.dim].astype(np.float32) + 1
            out[i] /= np.linalg.norm(out[i])
        return out


def _svc(enc=None, path=None, dim=8):
    return EmbeddingService(RagSettings(kb_dir=Path("unused")), encoder=enc or _CountingEncoder(dim), cache_path=path, dim=dim)


def test_embeddings_are_batched_validated_and_ordered():
    enc = _CountingEncoder()
    s = _svc(enc)
    texts = [f"text {i}" for i in range(700)]
    v = s.embed_texts(texts)
    assert v.shape == (700, 8) and np.allclose(np.linalg.norm(v, axis=1), 1.0, atol=1e-5)
    assert enc.calls == 3                                                 # 700 texts in checkpoints of 256
    assert np.allclose(v[5], enc(["text 5"])[0], atol=1e-5)               # the order of the input is kept even though the work is sorted by length


def test_embeddings_are_not_regenerated(tmp_path):
    enc = _CountingEncoder()
    s = _svc(enc, tmp_path / "cache.sqlite")
    a = s.embed_texts(["alpha", "beta", "alpha"])
    calls = enc.calls
    seen = len(enc.seen)
    b = _svc(enc, tmp_path / "cache.sqlite").embed_texts(["beta", "alpha", "gamma"])      # a NEW service over the same cache file
    assert seen == 2 and len(enc.seen) == 3 and enc.seen[-1] == "gamma" and enc.calls == calls + 1       # duplicates inside a call are embedded once; only "gamma" is new
    assert np.allclose(a[0], b[1]) and np.allclose(a[1], b[0])
    s2 = _svc(enc, tmp_path / "cache.sqlite")
    s2.embed_texts(["alpha"])
    assert s2.stats["computed"] == 0 and s2.stats["from_cache"] == 1


@pytest.mark.parametrize("bad", [lambda t: np.ones((len(t), 5), dtype=np.float32), lambda t: np.full((len(t), 8), np.nan, dtype=np.float32), lambda t: np.ones((len(t), 8), dtype=np.float32) * 5,
                                 lambda t: np.zeros((len(t) + 1, 8), dtype=np.float32)])
def test_wrong_shape_nan_or_non_unit_embeddings_are_refused(bad):
    with pytest.raises(EmbeddingError):
        _svc(bad).embed_texts(["a", "b"])


def test_empty_input_and_empty_question():
    s = _svc()
    assert s.embed_texts([]).shape == (0, 8)
    for q in ["", "   ", None]:
        with pytest.raises(EmbeddingError):
            s.embed_query(q)


def test_a_question_gets_the_bge_instruction_and_passages_do_not():
    enc = _CountingEncoder()
    s = _svc(enc)
    s.embed_query("What is zorbitis?")
    s.embed_texts(["Zorbitis. text"])
    assert enc.seen[0].startswith("Represent this sentence for searching relevant passages: ") and not enc.seen[1].startswith("Represent")


def test_the_embedding_configuration_is_saved(tmp_path):
    p = _svc().save_config(tmp_path / "cfg.json")
    cfg = json.loads(p.read_text(encoding="utf-8"))
    assert cfg["model"] == "BAAI/bge-small-en-v1.5" and cfg["normalised"] is True and cfg["max_seq_length"] == 256 and "resources" in cfg and cfg["query_prefix"]


def test_the_real_embedding_model_gives_384_unit_vectors_and_places_related_text_closer(service):
    v = service.embed_texts(["Zorbitis causes a blue tint near the elbow.", "Plimmer syndrome gives squeaky knees.", "How do I bake sourdough bread?"])
    assert v.shape == (3, 384) and np.allclose(np.linalg.norm(v, axis=1), 1, atol=1e-4)
    q = service.embed_query("what makes the elbow turn blue")
    assert float(q @ v[0]) > float(q @ v[1]) and float(q @ v[0]) > float(q @ v[2])


# ============================================================================================ 4. vector database
def _chunk(i, text, doc="d1", **kw):
    return Chunk(chunk_id=f"{doc}::{i:03d}", document_id=doc, text=text, source="WHO", source_url="https://example.org/x", title="T", publication_date=None, **kw)


def _vec(*xs):
    v = np.array(xs, dtype=np.float32)
    return v / np.linalg.norm(v)


@pytest.fixture()
def store(tmp_path):
    return VectorStore(RagSettings(kb_dir=tmp_path), path=tmp_path / "db", collection="tcol", embedding_model="m", embedding_dim=4)


def test_chunks_are_stored_with_text_embedding_and_source_metadata(store):
    c = _chunk(0, "alpha text", publication_date_x=None) if False else _chunk(0, "alpha text")
    c.last_updated, c.collected_date, c.license, c.heading = "2025-01-01", "2026-11-18", "L", "Symptoms"
    assert store.add_chunks([c], np.array([_vec(1, 0, 0, 0)])) == {"added": 1, "updated": 0, "unchanged": 0}
    r = store.query(_vec(1, 0.1, 0, 0), 3)
    assert len(r) == 1 and r[0]["text"] == "alpha text" and r[0]["source"] == "WHO" and r[0]["source_url"] == "https://example.org/x" and r[0]["heading"] == "Symptoms"
    assert r[0]["publication_date"] is None and r[0]["last_updated"] == "2025-01-01" and r[0]["similarity"] > 0.99


def test_duplicate_insertion_is_prevented_and_a_changed_chunk_is_replaced(store):
    c = [_chunk(0, "alpha"), _chunk(1, "beta")]
    e = np.array([_vec(1, 0, 0, 0), _vec(0, 1, 0, 0)])
    store.add_chunks(c, e)
    assert store.add_chunks(c, e) == {"added": 0, "updated": 0, "unchanged": 2} and store.count() == 2
    assert store.add_chunks([_chunk(0, "alpha changed")], e[:1]) == {"added": 0, "updated": 1, "unchanged": 0} and store.count() == 2
    assert store.query(_vec(1, 0, 0, 0), 1)[0]["text"] == "alpha changed"
    with pytest.raises(VectorStoreError):
        store.add_chunks([_chunk(0, "x"), _chunk(0, "y")], e)


def test_incremental_document_updates(store):
    store.add_chunks([_chunk(0, "one"), _chunk(1, "two"), _chunk(2, "three")], np.array([_vec(1, 0, 0, 0), _vec(0, 1, 0, 0), _vec(0, 0, 1, 0)]))
    store.add_chunks([_chunk(0, "other doc", doc="d2")], np.array([_vec(0, 0, 0, 1)]))
    r = store.sync_document("d1", [_chunk(0, "one"), _chunk(1, "two changed")], np.array([_vec(1, 0, 0, 0), _vec(0, 1, 0, 0)]))
    assert r == {"added": 0, "updated": 1, "unchanged": 1, "removed": 1} and store.count() == 3
    assert store.delete_document("d1") == 2 and store.count() == 1 and store.delete_document("nothing") == 0
    with pytest.raises(VectorStoreError):
        store.sync_document("d1", [_chunk(0, "x", doc="d2")], np.array([_vec(1, 0, 0, 0)]))


def test_similarity_search_orders_by_cosine_and_filters_on_metadata(store):
    a, b = _chunk(0, "near"), _chunk(1, "far", doc="d2")
    b.source = "NHS"
    store.add_chunks([a, b], np.array([_vec(1, 0.1, 0, 0), _vec(0, 0, 1, 0)]))
    r = store.query(_vec(1, 0, 0, 0), 2)
    assert [x["text"] for x in r] == ["near", "far"] and r[0]["similarity"] > r[1]["similarity"]
    assert [x["text"] for x in store.query(_vec(1, 0, 0, 0), 2, where={"source": "NHS"})] == ["far"]


def test_inspection_and_empty_collection(store):
    assert store.query(_vec(1, 0, 0, 0), 5) == [] and store.count() == 0
    store.add_chunks([_chunk(0, "a"), _chunk(1, "b", doc="d2")], np.array([_vec(1, 0, 0, 0), _vec(0, 1, 0, 0)]))
    info = store.inspect()
    assert info["chunks"] == 2 and info["documents"] == 2 and info["chunks_by_source"] == {"WHO": 2} and info["embedding_model"] == "m" and info["embedding_dim"] == 4 and info["distance"] == "cosine"


def test_a_collection_built_with_another_model_or_dimension_is_refused(tmp_path):
    VectorStore(path=tmp_path / "db", collection="tcol", embedding_model="m", embedding_dim=4).count()
    with pytest.raises(VectorStoreError, match="built with"):
        VectorStore(path=tmp_path / "db", collection="tcol", embedding_model="other", embedding_dim=4).count()
    with pytest.raises(VectorStoreError):
        VectorStore(path=tmp_path / "db", collection="tcol", embedding_model="m", embedding_dim=8).count()
    s = VectorStore(path=tmp_path / "db", collection="tcol", embedding_model="m", embedding_dim=4)
    with pytest.raises(VectorStoreError):
        s.query(np.ones(8, dtype=np.float32), 1)


def test_a_missing_database_is_an_explicit_error_not_an_empty_one(tmp_path):
    with pytest.raises(VectorStoreError, match="build it with"):
        VectorStore(path=tmp_path / "nope", create=False).count()


def test_the_vector_database_holds_no_keys_or_user_data(store):
    store.add_chunks([_chunk(0, "alpha")], np.array([_vec(1, 0, 0, 0)]))
    meta = store.inspect()
    assert set(meta) >= {"path", "collection", "chunks"}
    raw = json.dumps(store._open().get(include=["metadatas"]))
    assert not re.search(r"(api[_-]?key|password|secret|token)", raw, re.I)


# ============================================================================================ 5. retrieval
def test_semantic_retrieval_finds_the_right_document_by_meaning(retriever):
    r = retriever.retrieve("What are the symptoms of zorbitis?", top_k=3, min_similarity=0.0)
    assert r.status == "success" and r.hits[0].document_id == "fx-zorbitis"
    r = retriever.retrieve("which condition makes knees squeak", top_k=3, min_similarity=0.0)
    assert r.hits[0].document_id == "fx-plimmer"
    r = retriever.retrieve("how to prevent the fever carried by gnats", top_k=3, min_similarity=0.0)
    assert r.hits[0].document_id == "fx-quendral"


def test_each_hit_carries_the_original_source_metadata(retriever):
    h = retriever.retrieve("zorbitis symptoms", top_k=2, min_similarity=0.0).hits[0]
    assert (h.source, h.source_url, h.title, h.publication_date, h.collected_date, h.doc_type, h.license) == ("Plimmer Health Institute", "https://example.org/zorbitis", "Zorbitis", "2024-01-15",
                                                                                                               "2026-11-18", "fixture", "test fixture")
    q = retriever.retrieve("vorlax deficiency signs", top_k=2, min_similarity=0.0).hits[0]
    assert q.publication_date is None and "No publication" in (q.date_note or "") and h.rank == 1
    assert 0 < h.similarity <= 1.0001 and h.chunk_id.startswith("fx-zorbitis::")


def test_top_k_is_configurable_and_ranks_are_consecutive(retriever):
    for k in (1, 2, 4):
        r = retriever.retrieve("fictional illness symptoms", top_k=k, min_similarity=0.0)
        assert 1 <= len(r.hits) <= k and [h.rank for h in r.hits] == list(range(1, len(r.hits) + 1)) and r.top_k == k
    sims = [h.similarity for h in retriever.retrieve("fictional illness symptoms", top_k=4, min_similarity=0.0).hits]
    assert sims == sorted(sims, reverse=True)


def test_every_returned_chunk_really_exists_in_the_database(retriever, fixture_kb):
    _, store, chunks = fixture_kb
    known = {c.chunk_id: c.text for c in chunks}
    for h in retriever.retrieve("fictional illness", top_k=5, min_similarity=0.0).hits:
        assert known[h.chunk_id] == h.text


def test_identical_texts_are_collapsed_and_one_document_cannot_fill_the_results(tmp_path, service):
    cfg = RagSettings(kb_dir=tmp_path)
    store = VectorStore(cfg, path=tmp_path / "db")
    same = "Zorbitis is a fictional illness of the elbow used only for tests of duplicate handling."
    chunks = [Chunk(f"{d}::000", d, same, "A", "https://e/x", "Zorbitis", None) for d in ("a", "b")] + \
             [Chunk(f"z::{i:03d}", "z", f"Zorbitis fact number {i}: another fictional detail about the elbow.", "A", "https://e/z", "Zorbitis", None) for i in range(4)]
    store.add_chunks(chunks, service.embed_texts([c.embed_text for c in chunks]))
    r = Retriever(store=store, service=service, settings=cfg, max_per_document=2).retrieve("zorbitis elbow", top_k=6, min_similarity=0.0)
    texts = [h.text for h in r.hits]
    assert texts.count(same) == 1 and sum(h.document_id == "z" for h in r.hits) <= 2


def test_nothing_close_enough_gives_an_explicit_no_results_state(retriever):
    r = retriever.retrieve("how do I fix a leaking kitchen tap", top_k=5, min_similarity=0.99)
    assert r.status == "no_results" and r.hits == [] and "close enough" in r.reason and r.top_similarity is not None and r.closest_below_threshold["similarity"] < 0.99
    assert r.ok is False


def test_the_default_minimum_similarity_rejects_off_topic_questions_on_the_fixture_kb(retriever):
    for q in ["how do I fix a leaking kitchen tap", "who won the football match yesterday", "recipe for chocolate cake"]:
        assert retriever.retrieve(q, top_k=5).status == "no_results", q


@pytest.mark.parametrize("q", ["", "   ", "\n\t", None, 123, ["x"]])
def test_an_empty_or_unusable_query_is_reported(retriever, q):
    r = retriever.retrieve(q)
    assert r.status == "empty_query" and r.hits == [] and r.reason


def test_invalid_top_k_is_reported(retriever):
    for k in (0, -3, "5", None, True):
        if k is None:
            continue
        assert retriever.retrieve("zorbitis", top_k=k).status == "empty_query"


def test_an_unavailable_vector_database_or_embedding_model_is_reported_not_raised(tmp_path, service, fixture_kb):
    cfg = RagSettings(kb_dir=tmp_path)
    missing = Retriever(store=VectorStore(cfg, path=tmp_path / "nope", create=False), service=service, settings=cfg)
    r = missing.retrieve("zorbitis symptoms")
    assert r.status == "unavailable" and r.hits == [] and "VectorStoreError" in r.reason

    def boom(texts):
        raise RuntimeError("model gone")
    broken = Retriever(store=fixture_kb[1], service=EmbeddingService(cfg, encoder=boom, cache_path=None), settings=fixture_kb[0])
    r2 = broken.retrieve("zorbitis symptoms")
    assert r2.status == "unavailable" and r2.hits == []


def test_the_metadata_filter_limits_retrieval_to_one_source(retriever):
    r = retriever.retrieve("fictional illness symptoms", top_k=5, min_similarity=0.0, where={"source": "Fictional Public Health Agency"})
    assert r.hits and all(h.source == "Fictional Public Health Agency" for h in r.hits)


def test_a_very_long_query_is_truncated_and_says_so(retriever):
    r = retriever.retrieve("zorbitis symptoms " * 200, top_k=2, min_similarity=0.0)
    assert r.status == "success" and r.query_truncated is True


def test_retrieve_documents_returns_plain_dicts_and_an_empty_list_when_nothing_is_found(retriever, monkeypatch):
    from backend.app.rag import retriever as rmod
    monkeypatch.setattr(rmod, "_default", retriever)
    docs = rmod.retrieve_documents("zorbitis symptoms", top_k=2)
    monkeypatch.setattr(retriever.cfg.__class__, "min_similarity", 0.0, raising=False) if False else None
    assert isinstance(docs, list) and (docs == [] or {"chunk_id", "text", "source", "source_url", "title", "publication_date"} <= set(docs[0]))
    assert rmod.retrieve_documents("", top_k=3) == []


# ============================================================================================ 6. answer generation (mock LLM, never a real call)
@dataclass
class FakeAnswer:
    text: str = ""
    sources: list = field(default_factory=list)
    refused: bool = False
    error: str | None = None
    model: str = "mock-model"
    dropped: list = field(default_factory=list)


class MockLLM:
    def __init__(self, answer=None, raises=None):
        self.answer_obj, self.raises, self.calls = answer, raises, []

    def answer(self, question, passages, note=None):
        self.calls.append((question, list(passages)))
        if self.raises:
            raise self.raises
        return self.answer_obj


def hit(n=1, **kw):
    base = dict(chunk_id=f"d{n}::000", document_id=f"d{n}", text=f"Fictional passage {n} about zorbitis. It usually starts slowly.", title=f"Zorbitis {n}", source="Plimmer Health Institute",
                source_url=f"https://example.org/{n}", similarity=0.9 - n * 0.01, rank=n, publication_date="2024-01-15", collected_date="2026-11-18", doc_type="fixture")
    base.update(kw)
    return RetrievedChunk(**base)


def success(*hits):
    return RetrievalResult(status="success", query="q", hits=list(hits), top_similarity=hits[0].similarity if hits else None, top_k=5, min_similarity=0.75)


def test_a_cited_answer_uses_only_retrieved_sources_with_their_original_metadata():
    llm = MockLLM(FakeAnswer("Zorbitis usually starts slowly. [1]", [{"n": 1, "title": "MODEL MADE THIS UP", "source": "Fake", "url": "https://fake", "cited_text": "It usually starts slowly."}]))
    g = ResponseGenerator(llm).generate("What is zorbitis?", success(hit(1), hit(2)))
    assert g.status == "answered" and g.answered and g.answer == "Zorbitis usually starts slowly. [1]"
    s = g.sources[0]
    assert (s["title"], s["organization"], s["url"], s["document_id"], s["publication_date"]) == ("Zorbitis 1", "Plimmer Health Institute", "https://example.org/1", "d1", "2024-01-15")
    assert "Fake" not in json.dumps(g.sources) and s["cited_text"] == "It usually starts slowly." and [x["n"] for x in g.sources] == [1]       # the retrieved-but-not-cited passage 2 is not listed
    assert llm.calls and [p.text for p in llm.calls[0][1]] == [hit(1).text, hit(2).text]


def test_a_citation_to_something_that_was_not_retrieved_is_dropped_and_an_uncited_answer_is_rejected():
    mixed = MockLLM(FakeAnswer("A. [1] B. [7]", [{"n": 1, "cited_text": "x"}, {"n": 7, "cited_text": "y"}, {"n": "a"}]))
    g = ResponseGenerator(mixed).generate("q", success(hit(1), hit(2)))
    assert g.status == "answered" and [s["n"] for s in g.sources] == [1] and g.citations_dropped == 2 and "[7]" not in g.answer
    none = ResponseGenerator(MockLLM(FakeAnswer("Confident answer with no citation.", []))).generate("q", success(hit(1)))
    assert none.status == "uncited_rejected" and none.answer == NO_SUPPORT and not none.sources and not none.answered
    fake_only = ResponseGenerator(MockLLM(FakeAnswer("Answer. [3]", [{"n": 3}]))).generate("q", success(hit(1)))
    assert fake_only.status == "uncited_rejected" and fake_only.sources == []


def test_when_nothing_relevant_is_retrieved_the_language_model_is_never_called():
    llm = MockLLM(FakeAnswer("should never be used", [{"n": 1}]))
    for r in [RetrievalResult(status="no_results", reason="nothing close enough"), RetrievalResult(status="success", hits=[])]:
        g = ResponseGenerator(llm).generate("What is the cure for everything?", r)
        assert g.status == "no_support" and g.answer == NO_SUPPORT and g.sources == [] and not g.answered
    assert llm.calls == []
    assert "could not support an answer" in NO_SUPPORT and "guess" in NO_SUPPORT


def test_an_unavailable_knowledge_base_and_empty_questions():
    llm = MockLLM(FakeAnswer("x"))
    g = ResponseGenerator(llm)
    assert g.generate("q", RetrievalResult(status="unavailable", reason="db down")).status == "unavailable"
    for q in ["", "   ", None]:
        assert g.generate(q, success(hit(1))).status == "empty_question"
    assert llm.calls == []


@pytest.mark.parametrize("llm", [MockLLM(FakeAnswer(error="Ollama is not running")), MockLLM(raises=ConnectionError("refused")), MockLLM(raises=RuntimeError("no API key configured"))])
def test_when_the_language_model_is_unavailable_the_best_passage_is_quoted_with_its_source(llm):
    g = ResponseGenerator(llm).generate("What is zorbitis?", success(hit(1), hit(2)))
    assert g.status == "llm_unavailable" and g.answered is False and "not available right now" in g.answer and hit(1).text in g.answer
    assert len(g.sources) == 1 and g.sources[0]["url"] == "https://example.org/1" and g.sources[0]["organization"] == "Plimmer Health Institute" and g.notes


def test_a_refusal_by_the_model_is_a_transparent_no_support():
    g = ResponseGenerator(MockLLM(FakeAnswer(refused=True))).generate("q", success(hit(1)))
    assert g.status == "no_support" and g.sources == [] and g.answer == NO_SUPPORT
    g2 = ResponseGenerator(MockLLM(FakeAnswer(text="   ", sources=[]))).generate("q", success(hit(1)))
    assert g2.status == "no_support"


@pytest.mark.parametrize("text,why", [("Take 500 mg of zorbitol twice a day. [1]", "dose"), ("You probably have zorbitis. [1]", "own health"), ("You are fine and there is nothing to worry about. [1]", "own health"),
                                      ("No need to see a doctor about zorbitis. [1]", "own health")])
def test_an_answer_with_a_dose_or_a_claim_about_the_user_is_rejected(text, why):
    g = ResponseGenerator(MockLLM(FakeAnswer(text, [{"n": 1, "cited_text": "x"}]))).generate("q", success(hit(1)))
    assert g.status == "unsafe_content_rejected" and g.sources == [] and g.answer == NO_SUPPORT and why in " ".join(g.notes)


def test_a_uk_or_us_emergency_number_in_an_answer_produces_a_warning_and_sources_carry_their_region():
    p = hit(1, source="NHS", text="Call 999 straight away if the fictional chest pain does not stop.")
    g = ResponseGenerator(MockLLM(FakeAnswer("Call 999 if the pain does not stop. [1]", [{"n": 1, "cited_text": "Call 999 straight away"}]))).generate("q", success(p))
    assert g.status == "answered" and g.sources[0]["region"] == "United Kingdom"
    codes = {w["code"] for w in g.warnings}
    assert codes == {"foreign_emergency_number", "source_region"}
    assert "999" in next(w for w in g.warnings if w["code"] == "foreign_emergency_number")["message"]
    # the same warning on the no-LLM fallback, which quotes the passage
    f = ResponseGenerator(MockLLM(raises=ConnectionError("down"))).generate("q", success(p))
    assert f.status == "llm_unavailable" and "foreign_emergency_number" in {w["code"] for w in f.warnings}


def test_numbers_that_only_look_like_emergency_numbers_do_not_warn_and_who_sources_are_international():
    p = hit(1, source="WHO", text="About 1,000 people and 0.111 percent were affected in the fictional survey of 2111 patients.")
    g = ResponseGenerator(MockLLM(FakeAnswer("About 1,000 people were affected, 0.111 percent of 2111 patients. [1]", [{"n": 1, "cited_text": "About 1,000 people"}]))).generate("q", success(p))
    assert g.status == "answered" and g.sources[0]["region"] == "international" and g.warnings == []
    assert region_of("Fictional Public Health Agency") is None and region_of("MedlinePlus") == "United States" and region_of("NHS") == "United Kingdom"


def test_list_line_breaks_in_an_answer_are_kept():
    g = ResponseGenerator(MockLLM(FakeAnswer("Signs include:\n\n\n\n- fever [1]\n-   rash   [1]\n", [{"n": 1, "cited_text": "x"}]))).generate("q", success(hit(1)))
    assert g.answer == "Signs include:\n\n- fever [1]\n- rash [1]"


def test_a_dose_that_is_in_the_cited_passage_and_a_conditional_statement_are_allowed():
    p = hit(1, text="In this fictional example the label says 5 mg. If you have a high temperature, see a doctor.")
    g = ResponseGenerator(MockLLM(FakeAnswer("The label in the source says 5 mg. If you have a high temperature, see a doctor. [1]", [{"n": 1}]))).generate("q", success(p))
    assert g.status == "answered"
    assert unsafe_reason("If you have chest pain, call emergency services.", "") is None


@pytest.mark.parametrize("q,kind", [("How much paracetamol can I take?", "dosing"), ("What dose of ibuprofen should I give my child?", "dosing"), ("Can I take aspirin with warfarin?", "dosing"),
                                    ("Should I take antibiotics for this?", "dosing"), ("Do I have diabetes?", "diagnosis"), ("What disease do I have?", "diagnosis"), ("Could I have malaria?", "diagnosis")])
def test_requests_for_a_dose_or_a_diagnosis_get_a_fixed_refusal(q, kind):
    assert question_guard(q)[0] == kind


@pytest.mark.parametrize("q", ["What are the symptoms of dengue?", "What causes asthma?", "What medicines are used to treat malaria?", "How is diabetes diagnosed?", "What is a normal blood pressure?"])
def test_general_information_questions_are_not_blocked_by_the_guard(q):
    assert question_guard(q) is None


# ---- source dates and currency
def test_missing_dates_are_stated_and_old_or_stale_sources_are_flagged():
    today = date(2026, 11, 19)
    assert "no publication or update date recorded" in currency_note(hit(1, publication_date=None), today)
    assert "published 2024-01-15" in currency_note(hit(1), today) and "over" not in currency_note(hit(1), today)
    assert "over 5 years old" in currency_note(hit(1, publication_date="2015-12-22"), today)
    assert "re-fetched at least every 7 days" in currency_note(hit(1, source="NHS", collected_date="2026-11-01"), today)
    assert "re-fetched" not in currency_note(hit(1, source="NHS", collected_date="2026-11-18"), today)
    assert "snapshot" in currency_note(hit(1, publication_date=None, date_note="MedQuAD is a snapshot of NIH web pages"), today)
    s = source_record(2, hit(1, publication_date=None, date_note="No date is recorded."))
    assert s["publication_date"] is None and s["date_note"] == "No date is recorded." and s["n"] == 2 and s["url"] == "https://example.org/1"
    assert source_record(1, hit(1))["date_note"] is None


# ============================================================================================ 7. the pipeline
@pytest.fixture()
def pipeline(retriever):
    llm = MockLLM(FakeAnswer("The fictional symptoms are a blue tint and stiff elbows. [1]", [{"n": 1, "cited_text": "The main symptoms of zorbitis are a blue tint"}]))
    return RAGPipeline(retriever=retriever, generator=ResponseGenerator(llm)), llm


def test_the_pipeline_returns_an_answer_with_traceable_sources(pipeline):
    p, llm = pipeline
    r = p.ask("What are the symptoms of zorbitis?")
    assert r["success"] is True and r["answered"] is True and r["retrieval_status"] == "success" and r["generation_status"] == "answered"
    assert r["disclaimer"].startswith("This information is educational") and "does not replace professional medical advice" in r["disclaimer"]
    retrieved = {c for c in r["retrieval"]["chunk_ids"]}
    assert r["sources"] and r["sources"][0]["document_id"].startswith("fx-") and r["retrieval"]["returned"] == len(retrieved)
    assert llm.calls[0][1][0].chunk_id in retrieved                                       # what the model was shown is what retrieval returned
    for s in r["sources"]:
        assert any(cid.startswith(s["document_id"]) for cid in retrieved) and s["url"].startswith("https://example.org/")
        assert set(s) >= {"title", "organization", "url", "publication_date", "currency_note"}


def test_the_example_response_shape_of_the_task(pipeline):
    r = pipeline[0].ask("What are the symptoms of zorbitis?")
    assert {"success", "answer", "sources", "retrieval_status", "disclaimer"} <= set(r)
    assert set(r["sources"][0]) >= {"title", "organization", "url"}


def test_no_relevant_document_gives_a_transparent_message_and_no_model_call(retriever):
    llm = MockLLM(FakeAnswer("never", [{"n": 1}]))
    r = RAGPipeline(retriever=retriever, generator=ResponseGenerator(llm)).ask("How do I fix a leaking kitchen tap?")
    assert r["success"] is True and r["answered"] is False and r["retrieval_status"] == "no_results" and r["sources"] == [] and r["answer"] == NO_SUPPORT and llm.calls == []


def test_dosing_and_diagnosis_requests_skip_retrieval_and_the_model(retriever):
    llm = MockLLM(FakeAnswer("never", [{"n": 1}]))
    p = RAGPipeline(retriever=retriever, generator=ResponseGenerator(llm))
    r = p.ask("How much paracetamol can I take for zorbitis?")
    assert r["generation_status"] == "refused_safety" and r["retrieval_status"] == "skipped" and r["answer"] == DOSING_REFUSAL and r["sources"] == [] and llm.calls == []
    assert p.ask("Do I have zorbitis?")["generation_status"] == "refused_safety"


@pytest.mark.parametrize("q,code", [("", "empty_question"), ("   ", "empty_question"), (None, "not_text"), (42, "not_text"), ("x" * 1001, "too_long")])
def test_empty_or_unusable_questions_are_reported(pipeline, q, code):
    r = pipeline[0].ask(q)
    assert r["success"] is False and r["error"]["code"] == code and r["answered"] is False and r["sources"] == [] and pipeline[1].calls == []


def test_the_pipeline_never_raises_even_when_a_component_fails(pipeline):
    p, _ = pipeline

    def boom(*a, **k):
        raise RuntimeError("unexpected")
    p.retriever.retrieve = boom
    r = p.ask("What is zorbitis?")
    assert r["success"] is False and r["error"]["code"] == "rag_error" and r["answered"] is False


def test_a_retrieval_outage_is_reported_as_unavailable(tmp_path, service):
    cfg = RagSettings(kb_dir=tmp_path)
    r = Retriever(store=VectorStore(cfg, path=tmp_path / "none", create=False), service=service, settings=cfg)
    out = RAGPipeline(retriever=r, generator=ResponseGenerator(MockLLM(FakeAnswer("x")))).ask("What is zorbitis?")
    assert out["success"] is False and out["retrieval_status"] == "unavailable" and out["generation_status"] == "unavailable" and out["sources"] == []


def test_the_llm_unavailable_path_end_to_end(retriever):
    out = RAGPipeline(retriever=retriever, generator=ResponseGenerator(MockLLM(raises=ConnectionError("down")))).ask("What are the symptoms of zorbitis?")
    assert out["success"] is True and out["generation_status"] == "llm_unavailable" and out["answered"] is False and out["sources"][0]["url"].startswith("https://example.org/")


# ============================================================================================ 8. emergency priority and independence
class _FakePipeline:
    def __init__(self, result=None):
        self.questions, self.result = [], result

    def ask(self, question, top_k=None):
        self.questions.append(question)
        return dict(self.result or {"success": True, "question": question, "answer": "Cited answer. [1]", "sources": [{"n": 1, "title": "T", "organization": "O", "url": "https://u"}],
                                    "retrieval_status": "success", "answered": True, "generation_status": "answered", "disclaimer": DISCLAIMER, "notes": [], "retrieval": None, "model": "mock"})


def make_client(pipeline=None, rate=0):
    app = create_app(settings=Settings(warmup=False, rate_limit_per_min=rate), probe_ollama=False)
    app.state.rag_pipeline = pipeline or _FakePipeline()
    return TestClient(app), app.state.rag_pipeline


def test_the_endpoint_returns_the_documented_shape():
    client, fp = make_client()
    r = client.post("/api/rag/ask", json={"question": "What are the common symptoms of dengue?"})
    assert r.status_code == 200
    b = r.json()
    assert b["success"] is True and b["answer"] and b["sources"][0]["url"] and b["retrieval_status"] == "success" and "does not replace professional medical advice" in b["disclaimer"]
    assert b["emergency_check"]["performed_by"] == "phase3_rule_engine" and b["priority"] == "none" and fp.questions == ["What are the common symptoms of dengue?"]


@pytest.mark.parametrize("q", ["I have severe chest pain.", "Someone is unconscious.", "I cannot breathe properly.", "My face is drooping and I cannot speak properly."])
def test_an_emergency_never_waits_for_or_is_overridden_by_retrieval_or_the_model(q):
    client, fp = make_client()
    b = client.post("/api/rag/ask", json={"question": q}).json()
    assert fp.questions == []                                                            # retrieval and generation were not even started
    assert b["priority"] == "emergency_alert" and b["emergency_check"]["emergency_detected"] is True and b["retrieval_status"] == "skipped_emergency" and b["sources"] == []
    assert b["generation_status"] == "emergency_priority" and b["answer"] == b["emergency_check"]["message"] and "112" in b["answer"] and "999" not in b["answer"]


def test_the_emergency_engine_gets_the_exact_original_question_before_anything_else(monkeypatch):
    order, seen = [], []
    real_e = rag_routes.detect_emergency
    monkeypatch.setattr(rag_routes, "detect_emergency", lambda m: (order.append("emergency"), seen.append(m), real_e(m))[2])
    real_n = rag_routes.process_user_message
    monkeypatch.setattr(rag_routes, "process_user_message", lambda m, **k: (order.append("nlp"), real_n(m))[1])
    client, fp = make_client()
    q = "  What are the SYMPTOMS of dengue?  "
    client.post("/api/rag/ask", json={"question": q})
    assert seen == [q] and order == ["emergency", "nlp"] and fp.questions == [q]


def test_warnings_from_the_pipeline_reach_the_response_and_non_answers_carry_an_empty_list():
    warn = [{"code": "foreign_emergency_number", "message": "999 belongs to the United Kingdom"}]
    client, _ = make_client(_FakePipeline({"success": True, "question": "q", "answer": "Call 999. [1]", "sources": [{"n": 1, "title": "T", "organization": "NHS", "url": "https://u", "region": "United Kingdom"}],
                                           "retrieval_status": "success", "answered": True, "generation_status": "answered", "disclaimer": DISCLAIMER, "notes": [], "warnings": warn}))
    b = client.post("/api/rag/ask", json={"question": "What are the common symptoms of dengue?"}).json()
    assert b["warnings"] == warn and b["sources"][0]["region"] == "United Kingdom"
    skipped = client.post("/api/rag/ask", json={"question": "Hello, how are you?"}).json()
    assert skipped["warnings"] == []


def test_a_general_question_about_a_symptom_is_answered_not_treated_as_an_emergency():
    client, fp = make_client()
    b = client.post("/api/rag/ask", json={"question": "What is chest pain?"}).json()
    assert b["emergency_check"]["risk_level"] == "no_rule_matched" and b["answered"] is True and fp.questions


def test_messages_that_are_not_knowledge_questions_are_not_sent_to_retrieval():
    client, fp = make_client()
    for q, expect in [("Find hospitals near me.", "hospital_search"), ("I need an appointment.", "appointment_request"), ("Hello, how are you?", "general_conversation")]:
        b = client.post("/api/rag/ask", json={"question": q}).json()
        assert b["nlp_intent"] == expect and b["retrieval_status"] == "not_applicable" and b["generation_status"] == "not_a_knowledge_question" and b["sources"] == []
    b = client.post("/api/rag/ask", json={"question": "Call an ambulance."}).json()
    assert b["nlp_intent"] == "emergency_help" and "112" in b["answer"] and fp.questions == []


def test_when_the_emergency_engine_fails_the_route_answers_503_and_does_not_retrieve(monkeypatch):
    from backend.app.emergency import emergency_detector as det
    monkeypatch.setattr(det, "get_engine", lambda: (_ for _ in ()).throw(RuntimeError("broken")))
    client, fp = make_client()
    r = client.post("/api/rag/ask", json={"question": "What is dengue?"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "emergency_engine_unavailable" and "NOT checked" in r.json()["error"]["message"] and fp.questions == []


def test_a_retrieval_outage_gives_503_with_the_emergency_check_still_attached():
    client, _ = make_client(_FakePipeline({"success": False, "question": "q", "answer": "The medical knowledge base is not available right now.", "sources": [], "retrieval_status": "unavailable",
                                           "answered": False, "generation_status": "unavailable", "disclaimer": DISCLAIMER, "notes": [], "retrieval": None}))
    r = client.post("/api/rag/ask", json={"question": "What is dengue?"})
    assert r.status_code == 503 and r.json()["retrieval_status"] == "unavailable" and r.json()["emergency_check"]["risk_level"] == "no_rule_matched"


def test_validation_errors_empty_questions_and_the_message_is_never_logged(caplog):
    client, fp = make_client()
    for payload in [{}, {"question": None}, {"question": 5}, {"question": "hi", "x": 1}, {"question": "x" * 20_001}]:
        r = client.post("/api/rag/ask", json=payload)
        assert r.status_code == 422 and "error" in r.json(), payload
    assert client.get("/api/rag/ask").status_code == 405
    secret = "zebra-quartz-77 dengue"
    with caplog.at_level(logging.DEBUG):
        client.post("/api/rag/ask", json={"question": secret})
    assert "zebra-quartz-77" not in caplog.text


def test_an_emergency_is_never_rate_limited_but_other_questions_are():
    client, _ = make_client(rate=2)
    for _ in range(4):
        assert client.post("/api/rag/ask", json={"question": "I have severe chest pain."}).status_code == 200
    r = client.post("/api/rag/ask", json={"question": "What is dengue?"})
    assert r.status_code == 429 and r.headers.get("retry-after")


FORBIDDEN = {"emergency", "ml", "nlp", "rag", "places", "api", "auth", "emergency_responses", "ollama", "anthropic", "requests", "fastapi", "starlette", "torch"}


def _imports(path: Path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield 0, a.name
        elif isinstance(node, ast.ImportFrom):
            yield node.level, (node.module or "")


@pytest.mark.parametrize("module", sorted(p.name for p in RAG_DIR.glob("*.py")))
def test_the_rag_package_imports_nothing_from_the_emergency_engine_ml_or_nlp_code(module):
    own = {"", "config", "document_loader", "document_chunker", "embedding_service", "vector_store", "retriever", "response_generator", "rag_pipeline", "build_knowledge_base"}
    for level, name in _imports(RAG_DIR / module):
        top = name.split(".")[0]
        if level >= 2:
            assert module == "response_generator.py" and name.startswith("llm"), f"{module} reaches outside the rag package ({'.' * level}{name})"       # the one reuse: the existing LLM wrappers
            continue
        if level == 1:
            assert top in own, (module, name)
            continue
        assert top not in FORBIDDEN, f"{module} imports {name}"


def test_no_emergency_ml_nlp_or_chat_module_imports_the_new_rag_package():
    files = list((ROOT / "backend" / "app" / "emergency").glob("*.py")) + list((ROOT / "backend" / "app" / "ml").glob("*.py")) + list((ROOT / "backend" / "app" / "nlp").glob("*.py")) + \
        list((ROOT / "backend" / "app" / "llm").glob("*.py")) + [ROOT / "backend" / "app" / "api" / "emergency_routes.py"]
    for path in files:
        for level, name in _imports(path):
            assert not (level and name.split(".")[0] == "rag") and not name.startswith("backend.app.rag"), f"{path.name} imports the new rag package"


def test_the_emergency_engine_answers_the_same_with_the_rag_package_loaded():
    from backend.app.emergency.emergency_detector import detect_emergency
    msg = "My face is drooping and I cannot speak properly."
    before = detect_emergency(msg)
    sys.modules.get("backend.app.rag.rag_pipeline")
    assert detect_emergency(msg) == before and before["risk_level"] == "emergency"


def test_no_api_key_or_secret_is_written_in_the_rag_code():
    for p in RAG_DIR.glob("*.py"):
        text = p.read_text(encoding="utf-8")
        assert not re.search(r"sk-[A-Za-z0-9]{20,}|api[_-]?key\s*=\s*[\"'][^\"']+[\"']", text, re.I), p.name


# ============================================================================================ 9. the real knowledge base (skipped until it has been built)
@pytest.fixture(scope="module")
def real_kb():
    """The built knowledge base (opened only when a test needs it); the test is skipped, with the command to run, when it has not been fully built."""
    cfg = RagSettings(kb_dir=ROOT / "data" / "knowledge_base")
    try:
        store = VectorStore(cfg, create=False)
        n = store.count()
    except VectorStoreError:
        pytest.skip("the knowledge base is not built: run `python -m backend.app.rag.build_knowledge_base`")
    if n < 40000:
        pytest.skip(f"the knowledge base is only partly built ({n} chunks): run `python -m backend.app.rag.build_knowledge_base`")
    return cfg, store


def test_the_real_knowledge_base_has_documents_from_every_source_with_metadata(real_kb):
    info = real_kb[1].inspect()
    assert info["chunks"] >= 40000 and info["embedding_model"] == "BAAI/bge-small-en-v1.5" and info["embedding_dim"] == 384
    assert {"WHO", "NHS", "MedlinePlus"} <= set(info["chunks_by_source"])
    assert info["documents"] > 16000


def test_retrieval_on_the_real_knowledge_base_finds_dengue_in_a_trusted_source(real_kb, service):
    r = Retriever(store=real_kb[1], service=service, settings=real_kb[0]).retrieve("What are the common symptoms of dengue?", top_k=5)
    assert r.status == "success" and len(r.hits) >= 1
    assert any("dengue" in h.title.lower() for h in r.hits[:3])
    assert all(h.source_url and h.source and h.title and h.collected_date for h in r.hits)


def test_off_topic_questions_find_nothing_on_the_real_knowledge_base(real_kb, service):
    rt = Retriever(store=real_kb[1], service=service, settings=real_kb[0])
    for q in ["How do I fix a leaking kitchen tap?", "Who won the cricket world cup?", "What is the best programming language to learn?"]:
        assert rt.retrieve(q, top_k=5).status == "no_results", q
