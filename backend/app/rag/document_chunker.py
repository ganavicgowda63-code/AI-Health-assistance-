"""Splitting medical documents into chunks for retrieval (Phase 6; educational prototype).

    chunks = chunk_document(doc, size=700, overlap=100)

RULES
  * `size` (default 700) is the most characters in a chunk; `overlap` (default 100) is how much of the end of one chunk is repeated at the start of the next. Both are configurable
    (RAG_CHUNK_SIZE, RAG_CHUNK_OVERLAP). They are EXPERIMENTAL: docs/rag/phase6_retrieval_evaluation.md compares settings.
  * Sentences are not split unless one sentence is longer than `size` (then it is cut at word boundaries). A list item ("- item") is one unit. Overlap is made of whole units, so a chunk never starts
    in the middle of a sentence.
  * HEADINGS are kept: a heading line ("## Symptoms", or a short line with no end punctuation above a paragraph, as in the WHO and NHS pages) starts a new section, a chunk never crosses a heading,
    and every chunk records the heading it sits under. A document with no heading uses its `metadata["section"]` (MedQuAD's "symptoms", "treatment" ...) when it has one.
  * EVERY chunk carries the document's metadata (source, URL, title, dates, licence, type), a unique id `<document_id>::<index>`, its position (`char_start`, `char_end` in `document.text`) and
    `document_id`, so it can always be traced back to its document. Nothing is invented: a missing date stays None.
  * `embed_text` is what gets embedded: the title and heading in front of the chunk, because a passage like "It usually starts slowly" means nothing without the name of the condition.
This module imports nothing from the emergency, ML, NLP or language-model code.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from .config import get_rag_settings
from .document_loader import SourceDocument

_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"')\]]*\s+(?=[\"'(\[]?[A-Z0-9])")
_END_PUNCT = re.compile(r"[.!?:;,)]$")
MIN_TAIL = 80                                         # a last chunk shorter than this is merged into the one before when that stays reasonable


@dataclass
class Chunk:
    chunk_id: str
    document_id: str
    text: str
    source: str
    source_url: str | None
    title: str
    publication_date: str | None
    last_updated: str | None = None
    collected_date: str | None = None
    doc_type: str = "document"
    license: str | None = None
    heading: str = ""
    chunk_index: int = 0
    n_chunks: int = 1
    char_start: int = 0
    char_end: int = 0
    date_note: str | None = None
    content_sha256: str = ""
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.content_sha256:
            self.content_sha256 = hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    @property
    def embed_text(self) -> str:
        head = f"{self.heading}. " if self.heading else ""
        return f"{self.title}. {head}{self.text}"

    def to_dict(self) -> dict:
        return {"chunk_id": self.chunk_id, "document_id": self.document_id, "text": self.text, "source": self.source, "source_url": self.source_url, "title": self.title,
                "publication_date": self.publication_date, "last_updated": self.last_updated, "collected_date": self.collected_date, "doc_type": self.doc_type, "license": self.license,
                "heading": self.heading, "chunk_index": self.chunk_index, "n_chunks": self.n_chunks, "char_start": self.char_start, "char_end": self.char_end, "date_note": self.date_note,
                "content_sha256": self.content_sha256}


def _is_heading(line: str, next_line: str | None) -> str | None:
    s = line.strip()
    if s.startswith("## "):
        return s[3:].strip() or None
    if not s or len(s) > 80 or s.startswith("-") or _END_PUNCT.search(s) or not s[0].isupper() or len(s.split()) > 9:
        return None
    if next_line is not None and len(next_line.strip()) > len(s) + 20:                    # a short line with no end punctuation above a longer paragraph
        return s
    return None


def _units(text: str):
    """Yield ("heading", heading_text) and ("unit", start, end) in document order. A unit is a sentence or a list item, with offsets into `text`."""
    lines = text.split("\n")
    pos = 0
    offsets = []
    for ln in lines:
        offsets.append(pos)
        pos += len(ln) + 1
    for i, ln in enumerate(lines):
        if not ln.strip():
            continue
        h = _is_heading(ln, next((x for x in lines[i + 1:] if x.strip()), None))
        if h:
            yield ("heading", h)
            continue
        base = offsets[i]
        if ln.lstrip().startswith("- "):
            lead = len(ln) - len(ln.lstrip())
            yield ("unit", base + lead, base + len(ln.rstrip()))
            continue
        start = 0
        stripped = ln.rstrip()
        for m in _SENT_SPLIT.finditer(stripped):
            # the match covers trailing quote/paren plus whitespace: the sentence ends where the whitespace starts
            ws = re.search(r"\s+$", m.group(0))
            sentence_end = m.end() - (len(ws.group(0)) if ws else 0)
            if sentence_end > start:
                yield ("unit", base + start + (len(stripped[start:]) - len(stripped[start:].lstrip())), base + sentence_end)
            start = m.end()
        tail = stripped[start:]
        if tail.strip():
            yield ("unit", base + start + (len(tail) - len(tail.lstrip())), base + len(stripped))


def _split_long(text: str, start: int, end: int, size: int, overlap: int):
    """A single unit longer than `size`: cut at word boundaries, with word-level overlap."""
    words = [(m.start() + start, m.end() + start) for m in re.finditer(r"\S+", text[start:end])]
    out, i = [], 0
    while i < len(words):
        j, length = i, 0
        while j < len(words) and (words[j][1] - words[i][0]) <= size:
            j += 1
        j = max(j, i + 1)
        out.append((words[i][0], words[j - 1][1]))
        if j >= len(words):
            break
        k = j
        while k > i + 1 and words[j - 1][1] - words[k - 1][0] < overlap:
            k -= 1
        i = k
    return out


def chunk_document(doc: SourceDocument, size: int | None = None, overlap: int | None = None) -> list[Chunk]:
    cfg = get_rag_settings()
    size = cfg.chunk_size if size is None else size
    overlap = cfg.chunk_overlap if overlap is None else overlap
    if size < 100 or overlap < 0 or overlap >= size:
        raise ValueError(f"chunk size must be >= 100 and larger than the overlap (got size={size}, overlap={overlap})")
    text = doc.text
    default_heading = str(doc.metadata.get("section") or "").strip().capitalize()
    sections: list[tuple[str, list[tuple[int, int]]]] = []
    heading = default_heading
    current: list[tuple[int, int]] = []
    for item in _units(text):
        if item[0] == "heading":
            if current:
                sections.append((heading, current))
            heading, current = item[1], []
        else:
            current.append((item[1], item[2]))
    if current:
        sections.append((heading, current))

    raw: list[tuple[str, int, int]] = []                       # (heading, start, end)
    for heading, units in sections:
        expanded: list[tuple[int, int]] = []
        for s, e in units:
            expanded += _split_long(text, s, e, size, overlap) if e - s > size else [(s, e)]
        i = 0
        while i < len(expanded):
            j = i
            while j < len(expanded) and expanded[j][1] - expanded[i][0] <= size:
                j += 1
            j = max(j, i + 1)
            raw.append((heading, expanded[i][0], expanded[j - 1][1]))
            if j >= len(expanded):
                break
            k = j                                              # overlap: whole units from the end of this chunk, up to `overlap` characters
            while k > i + 1 and expanded[j - 1][1] - expanded[k - 1][0] <= overlap:
                k -= 1
            i = k
    merged: list[list] = []
    for h, s, e in raw:                                        # a very short last chunk of a section joins the previous chunk of the same heading
        if merged and merged[-1][0] == h and (e - s) < MIN_TAIL and e - merged[-1][1] <= int(size * 1.25) and s >= merged[-1][1] - overlap - 1:
            merged[-1][2] = e
        else:
            merged.append([h, s, e])
    out: list[Chunk] = []
    for idx, (h, s, e) in enumerate(merged):
        piece = text[s:e].strip()
        if not piece:
            continue
        out.append(Chunk(chunk_id=f"{doc.document_id}::{idx:03d}", document_id=doc.document_id, text=piece, source=doc.source, source_url=doc.source_url, title=doc.title,
                         publication_date=doc.publication_date, last_updated=doc.last_updated, collected_date=doc.collected_date, doc_type=doc.doc_type, license=doc.license, heading=h,
                         chunk_index=idx, char_start=s, char_end=e, date_note=doc.date_note))
    for c in out:
        c.n_chunks = len(out)
    return out


def chunk_documents(docs, size: int | None = None, overlap: int | None = None) -> list[Chunk]:
    out: list[Chunk] = []
    for d in docs:
        out += chunk_document(d, size, overlap)
    ids = [c.chunk_id for c in out]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate chunk ids: document ids must be unique")
    return out
