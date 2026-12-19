"""Loading medical source documents for the RAG knowledge base (Phase 6; educational prototype).

WHAT IT DOES
  * reads TXT, PDF (pypdf), HTML (BeautifulSoup), JSON, JSONL and CSV, and the three corpora collected in Phases 1 and 2 (WHO/NHS pages, MedlinePlus topics, MedQuAD answers);
  * extracts text (HTML: scripts, styles, navigation removed, headings kept as "## Heading", list items as "- item"; PDF: page by page);
  * keeps the ORIGINAL text next to the cleaned text, and every piece of metadata the source gave: id, title, organisation, URL, publication date, last-updated date, collection date, type, licence;
  * NEVER invents metadata. A missing date stays None (the strings "None", "", "nan" become None; the raw value is kept in `metadata`). A source with no recorded date says so in `date_note`.
    A document without a title, an organisation or text is not indexed: it is reported in `LoadReport.skipped` with the reason, not silently dropped;
  * reports duplicates (same text after case and whitespace normalisation) and conflicting ids, keeping the first copy and recording the others;
  * never modifies a source file: every loader opens files read-only, and the project corpora are read from data/ without writing to them.

SIDECAR METADATA for a TXT/PDF/HTML file: put `<name>.meta.json` next to it with any of: document_id, title, source, source_url, publication_date, last_updated, collected_date, doc_type, license, date_note.

This module imports nothing from the emergency, ML, NLP or language-model code.
"""
from __future__ import annotations

import csv
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .config import MEDQUAD_CLEAN, PHASE1_DOCS

log = logging.getLogger("healthcare.rag")
MIN_CHARS = 20                                   # a document shorter than this is "empty" for retrieval purposes
SUPPORTED = {".txt", ".md", ".pdf", ".html", ".htm", ".json", ".jsonl", ".csv"}
_MISSING = {"", "none", "nan", "null", "n/a", "na", "-"}
MEDQUAD_DATING_NOTE = ("MedQuAD is a snapshot of NIH web pages (the MedQuAD paper is dated 2019). No date is recorded for this answer, and the page may have changed since. "
                       "Do not read it as current guidance.")


@dataclass
class SourceDocument:
    document_id: str
    title: str
    source: str                                   # the organisation that wrote it ("WHO", "NHS", "MedlinePlus", "National Cancer Institute" ...)
    text: str                                     # cleaned text (what is chunked)
    original_text: str                            # exactly what the source file held
    source_url: str | None = None
    publication_date: str | None = None           # ISO date (YYYY-MM-DD) when the source stated one, else None. Never guessed.
    last_updated: str | None = None
    collected_date: str | None = None             # when this project collected it
    doc_type: str = "document"
    license: str | None = None
    language: str = "en"
    date_note: str | None = None                  # why a date is missing or how far to trust it
    metadata: dict = field(default_factory=dict)  # everything else the source gave (raw dates, collection, section, review dates ...)
    origin: str = ""                              # file or corpus row this came from
    content_sha256: str = ""
    problems: list[str] = field(default_factory=list)       # missing metadata notes

    def __post_init__(self):
        if not self.content_sha256:
            self.content_sha256 = hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    @property
    def citable(self) -> bool:
        return bool(self.title and self.source and self.text.strip())

    def record(self) -> dict:
        """Everything except the (large) texts, for the source inventory."""
        return {"document_id": self.document_id, "title": self.title, "source": self.source, "source_url": self.source_url, "publication_date": self.publication_date,
                "last_updated": self.last_updated, "collected_date": self.collected_date, "doc_type": self.doc_type, "license": self.license, "date_note": self.date_note,
                "characters": len(self.text), "content_sha256": self.content_sha256, "origin": self.origin, "problems": list(self.problems), "metadata": self.metadata}


@dataclass
class LoadReport:
    loaded: list[SourceDocument] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)               # {"origin", "reason"}
    duplicates: list[dict] = field(default_factory=list)            # {"document_id", "duplicate_of", "origin"}
    conflicts: list[dict] = field(default_factory=list)             # same id, different text

    def summary(self) -> dict:
        return {"loaded": len(self.loaded), "skipped": len(self.skipped), "duplicates": len(self.duplicates), "conflicts": len(self.conflicts),
                "skipped_reasons": _count(s["reason"].split(":")[0] for s in self.skipped)}

    def extend(self, other: "LoadReport") -> None:
        self.loaded += other.loaded
        self.skipped += other.skipped
        self.duplicates += other.duplicates
        self.conflicts += other.conflicts


def _count(items) -> dict:
    out: dict = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


# ------------------------------------------------------------------------------------------------ small helpers
def clean_date(value) -> str | None:
    """An ISO date (YYYY-MM-DD) from what a source gave, or None. Accepts ISO dates and datetimes and MM/DD/YYYY. Anything else, or a missing marker, is None (never guessed)."""
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    s = str(value).strip()
    if s.lower() in _MISSING:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", s)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            return None
    return None


def _clean_str(value) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return None if s.lower() in _MISSING else s


def normalise_for_hash(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


def clean_text(text: str) -> str:
    """Whitespace tidy-up only: line breaks are kept (headings and lists need them), runs of blank lines and trailing spaces are removed, control characters dropped."""
    t = text.replace("\r\n", "\n").replace("\r", "\n").replace(" ", " ").replace("​", "")
    t = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t)
    t = "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in t.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def _doc_id(prefix: str, text: str, hint: str = "") -> str:
    return f"{prefix}-{hashlib.sha256((hint + text[:2000]).encode('utf-8')).hexdigest()[:10]}"


def _build(origin: str, text: str, defaults: dict, meta: dict) -> SourceDocument | None:
    """One SourceDocument from raw text and a metadata dict (keys as in the sidecar file). Returns None for an unusable document, after the caller has reported why."""
    original = text
    cleaned = clean_text(text)
    d = {**defaults, **{k: v for k, v in meta.items() if v is not None}}
    title = _clean_str(d.get("title"))
    source = _clean_str(d.get("source") or d.get("organization") or d.get("organisation"))
    url = _clean_str(d.get("source_url") or d.get("url"))
    pub, upd = clean_date(d.get("publication_date") or d.get("date_published")), clean_date(d.get("last_updated") or d.get("date_updated"))
    raw_dates = {k: d.get(k) for k in ("publication_date", "date_published", "last_updated", "date_updated", "date_created", "date_reviewed", "next_review_due") if _clean_str(d.get(k))}
    problems = [p for p, v in (("title missing", title), ("source organisation missing", source), ("source URL missing", url)) if not v]
    note = _clean_str(d.get("date_note"))
    if not (pub or upd) and not note:
        note = "No publication or update date is recorded for this document."
    doc_id = _clean_str(d.get("document_id") or d.get("doc_id") or d.get("id")) or _doc_id("doc", cleaned, origin)
    extra = {k: v for k, v in d.items() if k not in ("document_id", "doc_id", "id", "title", "source", "organization", "organisation", "source_url", "url", "publication_date", "date_published",
                                                       "last_updated", "date_updated", "collected_date", "retrieved_date", "doc_type", "license", "text", "date_note", "content", "body", "language")}
    extra = {k: v for k, v in extra.items() if isinstance(v, (str, int, float, bool)) and _clean_str(v) is not None}
    if raw_dates:
        extra["raw_dates"] = {k: str(v) for k, v in raw_dates.items()}
    return SourceDocument(document_id=doc_id, title=title or "", source=source or "", text=cleaned, original_text=original, source_url=url, publication_date=pub, last_updated=upd,
                          collected_date=clean_date(d.get("collected_date") or d.get("retrieved_date")), doc_type=_clean_str(d.get("doc_type")) or "document", license=_clean_str(d.get("license")),
                          language=_clean_str(d.get("language")) or "en", date_note=note, metadata=extra, origin=origin, problems=problems)


def _accept(report: LoadReport, doc: SourceDocument | None, origin: str, seen_ids: dict, seen_hash: dict) -> None:
    if doc is None:
        return
    if len(doc.text) < MIN_CHARS:
        report.skipped.append({"origin": origin, "reason": "empty: no usable text"})
        return
    if not doc.citable:
        report.skipped.append({"origin": origin, "reason": "missing metadata: " + ", ".join(doc.problems if doc.problems else ["title or source"])})
        return
    h = hashlib.sha256(normalise_for_hash(doc.text).encode("utf-8")).hexdigest()
    if h in seen_hash:
        report.duplicates.append({"document_id": doc.document_id, "duplicate_of": seen_hash[h], "origin": origin})
        return
    if doc.document_id in seen_ids:
        report.conflicts.append({"document_id": doc.document_id, "origin": origin, "reason": "same id, different text"})
        return
    seen_hash[h] = doc.document_id
    seen_ids[doc.document_id] = origin
    report.loaded.append(doc)


# ------------------------------------------------------------------------------------------------ format readers (read-only)
def html_to_text(html: str) -> tuple[str, str]:
    """(title, text). Scripts, styles, navigation, headers, footers, forms and asides are removed; headings become '## Heading'; list items '- item'; paragraphs are separated by a blank line."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    title = (soup.title.get_text(" ", strip=True) if soup.title else "") or ""
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "iframe", "template"]):
        tag.decompose()
    root = soup.find("main") or soup.find("article") or soup.body or soup
    lines: list[str] = []
    for el in root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "td", "th", "pre", "blockquote", "div"]):
        if el.name == "div" and el.find(["p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div"]):
            continue
        txt = re.sub(r"\s+", " ", el.get_text(" ", strip=True))
        if not txt:
            continue
        if el.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            lines.append("\n## " + txt)
        elif el.name == "li":
            lines.append("- " + txt)
        else:
            lines.append(txt)
    if not title:
        h1 = soup.find("h1")
        title = h1.get_text(" ", strip=True) if h1 else ""
    return re.sub(r"\s+", " ", title).strip(), "\n".join(lines)


def pdf_to_text(path: Path) -> tuple[str, str]:
    """(title from the PDF's own metadata or "", text). Raises ValueError for an encrypted or unreadable file."""
    from pypdf import PdfReader
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ValueError("encrypted PDF")
        pages = [(p.extract_text() or "").strip() for p in reader.pages]
        title = ""
        if reader.metadata and reader.metadata.title:
            title = str(reader.metadata.title).strip()
    except ValueError:
        raise
    except Exception as exc:                                  # noqa: BLE001  any parser failure means "unreadable", reported by the caller
        raise ValueError(f"unreadable PDF ({type(exc).__name__})") from exc
    return title, "\n\n".join(p for p in pages if p)


def _read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _sidecar(path: Path) -> dict:
    p = path.with_suffix(path.suffix + ".meta.json")
    alt = path.with_name(path.stem + ".meta.json")
    for c in (p, alt):
        if c.is_file():
            try:
                data = json.loads(c.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except (OSError, ValueError):
                return {}
    return {}


# ------------------------------------------------------------------------------------------------ public loaders
def load_path(path: Path | str, defaults: dict | None = None, text_column: str = "text") -> LoadReport:
    """Load one file (any supported format) or, for a directory, every supported file inside it. Never raises for a bad file: it is reported."""
    path = Path(path)
    report = LoadReport()
    seen_ids: dict = {}
    seen_hash: dict = {}
    files = sorted(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.endswith(".meta.json")) if path.is_dir() else [path]
    for f in files:
        _load_file(f, defaults or {}, text_column, report, seen_ids, seen_hash)
    return report


def _load_file(f: Path, defaults: dict, text_column: str, report: LoadReport, seen_ids: dict, seen_hash: dict) -> None:
    origin = str(f)
    suffix = f.suffix.lower()
    try:
        if not f.is_file():
            report.skipped.append({"origin": origin, "reason": "missing: file not found"})
            return
        if suffix in (".txt", ".md"):
            meta = _sidecar(f)
            _accept(report, _build(origin, _read_text_file(f), defaults, {**meta, "doc_type": meta.get("doc_type") or "text"}), origin, seen_ids, seen_hash)
        elif suffix in (".html", ".htm"):
            title, text = html_to_text(_read_text_file(f))
            meta = _sidecar(f)
            meta.setdefault("title", title or None)
            _accept(report, _build(origin, text, defaults, {**meta, "doc_type": meta.get("doc_type") or "html_page"}), origin, seen_ids, seen_hash)
        elif suffix == ".pdf":
            title, text = pdf_to_text(f)
            meta = _sidecar(f)
            meta.setdefault("title", title or None)
            if not text.strip():
                report.skipped.append({"origin": origin, "reason": "empty: the PDF has no extractable text (a scanned image?)"})
                return
            _accept(report, _build(origin, text, defaults, {**meta, "doc_type": meta.get("doc_type") or "pdf"}), origin, seen_ids, seen_hash)
        elif suffix == ".json":
            data = json.loads(_read_text_file(f))
            rows = data.get("documents", data) if isinstance(data, dict) and isinstance(data.get("documents", None), list) else (data if isinstance(data, list) else [data])
            _load_rows(rows, f, defaults, text_column, report, seen_ids, seen_hash)
        elif suffix == ".jsonl":
            rows = [json.loads(ln) for ln in _read_text_file(f).splitlines() if ln.strip()]
            _load_rows(rows, f, defaults, text_column, report, seen_ids, seen_hash)
        elif suffix == ".csv":
            with open(f, encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
            _load_rows(rows, f, defaults, text_column, report, seen_ids, seen_hash)
        else:
            report.skipped.append({"origin": origin, "reason": f"unsupported: {suffix or 'no extension'}"})
    except (ValueError, OSError, UnicodeError) as exc:
        report.skipped.append({"origin": origin, "reason": f"unreadable: {type(exc).__name__}: {str(exc)[:120]}"})


def _load_rows(rows, f: Path, defaults: dict, text_column: str, report: LoadReport, seen_ids: dict, seen_hash: dict) -> None:
    for i, row in enumerate(rows):
        origin = f"{f}#{i}"
        if not isinstance(row, dict):
            report.skipped.append({"origin": origin, "reason": "unsupported: a row that is not an object"})
            continue
        text = row.get(text_column) or row.get("content") or row.get("body") or ""
        if not isinstance(text, str):
            text = str(text)
        meta = {k: v for k, v in row.items() if k not in (text_column, "content", "body")}
        meta.setdefault("doc_type", "record")
        _accept(report, _build(origin, text, defaults, meta), origin, seen_ids, seen_hash)


# ------------------------------------------------------------------------------------------------ the corpora collected in Phases 1 and 2
def load_who_nhs(path: Path | None = None) -> LoadReport:
    """65 WHO fact sheets and NHS condition pages (Phase 1). WHO keeps its publication date; NHS pages carry a review date, which is kept as `date_reviewed` (never relabelled as a publication date)."""
    p = Path(path or PHASE1_DOCS / "who_nhs_pages.jsonl")
    report = LoadReport()
    seen_ids, seen_hash = {}, {}
    for i, line in enumerate(_read_text_file(p).splitlines()):
        if not line.strip():
            continue
        r = json.loads(line)
        org = r.get("source")
        meta = {"document_id": r.get("doc_id"), "title": r.get("title"), "source": org, "source_url": r.get("url"), "publication_date": r.get("date_published"), "last_updated": r.get("date_updated"),
                "collected_date": r.get("retrieved_date"), "doc_type": "who_fact_sheet" if org == "WHO" else "nhs_condition_page", "license": r.get("license"), "language": "en",
                "date_reviewed": r.get("date_reviewed"), "next_review_due": r.get("next_review_due"), "content_sha256_source": r.get("content_sha256")}
        if org == "NHS":
            meta["date_note"] = ("NHS pages carry a review date, not a publication date. NHS terms ask that republished content is kept up to date (re-fetch at least every 7 days); "
                                 "this copy was collected on its collection date and may be out of date.")
        _accept(report, _build(f"{p.name}#{i}", r.get("text") or "", {}, meta), f"{p.name}#{i}", seen_ids, seen_hash)
    return report


def load_medlineplus(path: Path | None = None) -> LoadReport:
    """1,017 MedlinePlus health topics (Phase 1; public domain). `date_created` is the topic's creation date, kept as the publication date; the update date is None when the record has none."""
    p = Path(path or PHASE1_DOCS / "medlineplus_topics.jsonl")
    report = LoadReport()
    seen_ids, seen_hash = {}, {}
    for i, line in enumerate(_read_text_file(p).splitlines()):
        if not line.strip():
            continue
        r = json.loads(line)
        meta = {"document_id": r.get("doc_id"), "title": r.get("title"), "source": "MedlinePlus", "source_url": r.get("url"), "publication_date": r.get("date_created"),
                "last_updated": r.get("date_updated"), "collected_date": r.get("retrieved_date"), "doc_type": "medlineplus_health_topic", "license": r.get("license"), "language": "en",
                "primary_institute": r.get("primary_institute"), "dataset_version": r.get("dataset_version")}
        if not clean_date(r.get("date_updated")):
            meta["date_note"] = "The creation date is the topic's first publication; no update date is recorded in this copy. The page may have been revised since " + (clean_date(r.get("retrieved_date")) or "collection") + "."
        _accept(report, _build(f"{p.name}#{i}", r.get("text") or "", {}, meta), f"{p.name}#{i}", seen_ids, seen_hash)
    return report


def load_medquad(path: Path | None = None) -> LoadReport:
    """MedQuAD answers from the Phase 2 cleaned file (CC BY 4.0; text written by the NIH source in `source_institution`). Each answer is one document: the page's section (symptoms, treatment ...) for
    one condition. The QUESTION is not part of the document text, so evaluating retrieval with these questions does not leak the answer. No date is recorded; the dating note says so."""
    import pandas as pd
    p = Path(path or MEDQUAD_CLEAN)
    df = pd.read_csv(p)
    report = LoadReport()
    seen_ids, seen_hash = {}, {}
    for r in df.itertuples(index=False):
        meta = {"document_id": r.id, "title": r.medical_focus, "source": r.source_institution, "source_url": r.source_url, "collected_date": "2026-11-18", "doc_type": "medquad_answer_section",
                "license": r.license, "language": "en", "date_note": MEDQUAD_DATING_NOTE, "section": r.question_type, "collection": r.source, "category": r.category}
        _accept(report, _build(f"{p.name}:{r.id}", "" if pd.isna(r.answer) else str(r.answer), {}, meta), f"{p.name}:{r.id}", seen_ids, seen_hash)
    return report


def load_project_corpora(include_medquad: bool = True) -> LoadReport:
    """WHO/NHS + MedlinePlus (+ MedQuAD). Duplicates are detected ACROSS corpora too: a later copy of a text already loaded is reported, not indexed twice."""
    parts = [load_who_nhs(), load_medlineplus()] + ([load_medquad()] if include_medquad else [])
    merged = LoadReport()
    seen_hash: dict = {}
    seen_ids: dict = {}
    for part in parts:
        merged.skipped += part.skipped
        merged.duplicates += part.duplicates
        merged.conflicts += part.conflicts
        for d in part.loaded:
            h = hashlib.sha256(normalise_for_hash(d.text).encode("utf-8")).hexdigest()
            if h in seen_hash:
                merged.duplicates.append({"document_id": d.document_id, "duplicate_of": seen_hash[h], "origin": d.origin})
            elif d.document_id in seen_ids:
                merged.conflicts.append({"document_id": d.document_id, "origin": d.origin, "reason": "same id, different text"})
            else:
                seen_hash[h], seen_ids[d.document_id] = d.document_id, d.origin
                merged.loaded.append(d)
    return merged
