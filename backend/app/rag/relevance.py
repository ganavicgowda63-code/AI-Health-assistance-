"""Which retrieved passages are really about the question, and one numbered source per page.

The similarity search returns text that sounds close, which is not the same as being about the asked topic ("symptoms of dehydration" also finds rare bowel diseases that list dehydration).
This step, after retrieval and before the model:
  1. keeps the pages whose TITLE names the topic of the question, when at least one does;
  2. among those, prefers maintained public pages (NHS, WHO, MedlinePlus) over the older MedQuAD question and answer snapshot;
  3. joins the chunks of one page into one passage, so a page is cited once and the model sees more of it.
It only removes, orders and joins what retrieval returned: it never adds text or a source of its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from .retriever import RetrievedChunk

MAX_DOCUMENTS = 4
MAX_PASSAGE_CHARS = 1800            # one page's joined text: enough for context, small enough for the local model's window
PREFERRED = ("NHS", "WHO", "MedlinePlus")
_STOP = set("""a about after all also am an and any are around as at be because been before being better between but by can cause caused causes causing come common commonly could did do does doing during
each explain feel feeling for from general get gets getting give had has have having help her him his how i if in information into is it its know last later long make may me mean means medical might more
most much must my need needs no not now of off often on one or other our out over people person please possible precaution precautions prevent preventing prevention risk risks factor factors see seek
should sign signs since so some symptom symptoms take tell than that the their them then there these they thing this those to too treat treated treating treatment type types us very was way ways we what
when where which while who why will with without would you your care doctor day days week weeks month months year years ago today yesterday morning night bad mild severe serious something feels go going goes away again back still""".split())


@dataclass
class Passage(RetrievedChunk):
    chunk_ids: tuple = ()


def _stem(word: str) -> str:
    """Just enough to match "headaches" with "headache" and "coughing" with "cough"."""
    for end in ("ing", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 4:
            return word[:-len(end)]
    return word


def topic_terms(question: str) -> list[str]:
    out: list[str] = []
    for word in re.findall(r"[a-z][a-z'-]+", (question or "").lower()):
        word = word.strip("'-")
        if len(word) > 2 and word not in _STOP and _stem(word) not in out:
            out.append(_stem(word))
    return out


def about(title: str, terms: list[str]) -> set[str]:
    """The topic terms this page title names."""
    words = {_stem(w) for w in re.findall(r"[a-z][a-z'-]+", (title or "").lower())}
    return {t for t in terms if t in words}


def _only_topic(title: str, terms: list[str]) -> bool:
    """Every meaningful word of the title is one of the asked words."""
    words = [_stem(w) for w in re.findall(r"[a-z][a-z'-]+", (title or "").lower()) if w not in _STOP]
    return bool(words) and all(w in terms for w in words)


def missing_topics(terms: list[str], hits: list[RetrievedChunk]) -> list[str]:
    """Asked words that no retrieved page title names."""
    return [t for t in terms if not any(about(h.title, [t]) for h in hits)]


def _preferred(hit: RetrievedChunk) -> bool:
    return hit.source in PREFERRED


def _order_id(chunk_id: str) -> tuple:
    tail = chunk_id.rsplit("::", 1)[-1]
    return (0, int(tail)) if tail.isdigit() else (1, 0)


def _order(chunk: RetrievedChunk) -> tuple:
    return _order_id(chunk.chunk_id)


def _join(chunks: list[RetrievedChunk]) -> Passage:
    best = max(chunks, key=lambda c: c.similarity)
    text, used = "", []
    for c in sorted(chunks, key=_order):
        piece = c.text.strip()
        if used and len(text) + len(piece) > MAX_PASSAGE_CHARS:
            continue
        text, used = (f"{text}\n{piece}" if text else piece), [*used, c.chunk_id]
    fields = {name: getattr(best, name) for name in RetrievedChunk.__dataclass_fields__}
    return Passage(**{**fields, "text": text}, chunk_ids=tuple(used))


def expand(passages: list[Passage], fetch) -> list[Passage]:
    """Fill each chosen page up to the size limit with more of its own text: its opening part first (what the condition is), then the rest in order.
    `fetch(document_id)` returns [(chunk_id, text)] from the knowledge base. A page that cannot be read stays as it was."""
    out = []
    for p in passages:
        try:
            stored = sorted(fetch(p.document_id), key=lambda pair: _order_id(pair[0]))
        except Exception:                                       # noqa: BLE001  more context is a bonus, never a reason to fail
            stored = []
        have = set(p.chunk_ids)
        chosen = {cid: text.strip() for cid, text in stored if cid in have}
        size = sum(map(len, chosen.values()))
        for cid, text in stored:
            if cid in chosen:
                continue
            if size + len(text.strip()) > MAX_PASSAGE_CHARS:
                break
            chosen[cid] = text.strip()
            size += len(text.strip())
        if len(chosen) <= len(have) or not have <= set(chosen):
            out.append(p)
            continue
        ids = sorted(chosen, key=_order_id)
        out.append(replace(p, text="\n".join(chosen[i] for i in ids), chunk_ids=tuple(ids)))
    return out


def select(question: str, hits: list[RetrievedChunk], limit: int = MAX_DOCUMENTS) -> list[Passage]:
    if not hits:
        return []
    terms = topic_terms(question)
    pages: dict[str, list[RetrievedChunk]] = {}
    for h in hits:                                              # the same page can arrive as several chunks
        pages.setdefault((h.source_url or h.document_id).lower().rstrip("/"), []).append(h)
    groups = list(pages.values())

    named = [g for g in groups if about(g[0].title, terms)]
    if named:
        # "Sore throat" beats "Throat cancer" (a page naming only part of what another page names), and "Fever" beats "Rheumatic fever" (a page about exactly the word asked)
        matches = [about(g[0].title, terms) for g in named]
        plain = {t for g, m in zip(named, matches) if m and _only_topic(g[0].title, terms) for t in m}
        groups = [g for g, m in zip(named, matches) if not any(m < other for other in matches) and (_only_topic(g[0].title, terms) or not m <= plain)]
    chosen: list[list[RetrievedChunk]] = []
    covered = sorted({t for g in groups for t in about(g[0].title, terms)}, key=terms.index)

    def rank(g):
        return (0 if _preferred(g[0]) else 1, -len(about(g[0].title, terms)), -max(c.similarity for c in g))

    ordered = sorted(groups, key=rank)
    for term in covered:                                        # "fever and cough": each asked topic gets its best page first
        best = next((g for g in ordered if term in about(g[0].title, terms)), None)
        if best is not None and best not in chosen:
            chosen.append(best)
    for g in ordered:
        if g in chosen:
            continue
        topics = about(g[0].title, terms)
        already_maintained = any(_preferred(c[0]) and (not topics or topics & about(c[0].title, terms)) for c in chosen)
        if not _preferred(g[0]) and already_maintained:         # an older snapshot adds nothing where a maintained page covers the topic
            continue
        chosen.append(g)
    out = [_join(g) for g in chosen[:max(1, limit)]]
    return [replace(p, rank=i) for i, p in enumerate(out, 1)]
