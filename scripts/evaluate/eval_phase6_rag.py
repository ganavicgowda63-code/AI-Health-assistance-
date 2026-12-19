"""Phase 6 RAG evaluation. Writes evaluation/results/rag/phase6_rag.json and docs/rag/phase6_retrieval_evaluation.md.

    python scripts/evaluate/eval_phase6_rag.py                 # everything (the real-LLM part needs Ollama running; about 10 minutes)
    python scripts/evaluate/eval_phase6_rag.py --skip-llm --skip-chunk-experiment --skip-tests

RETRIEVAL QUALITY AND ANSWER QUALITY ARE EVALUATED SEPARATELY.
  Retrieval (no language model involved)
    A. MedQuAD questions as queries (1,000 sampled, seed 42). The data supplies the label: the QUESTION belongs to one answer section, which is a document in the knowledge base (the question text is
       not indexed, so the answer is not leaked). STRICT hit = a retrieved chunk belongs to that very document; TOPIC hit = a retrieved chunk is titled with the same condition. This is easier than real
       user wording (MedQuAD questions are templated) and the labels are the dataset's, not a clinician's.
    B. Hand-written user-style questions (evaluation/cases/phase6_rag_cases.py): a hit means a retrieved passage is ABOUT the topic (title keyword). Single author, no clinician.
    C. Off-topic questions: how many are (correctly) rejected by the minimum similarity, and a threshold sweep against A.
    D. A small chunk-size experiment (700/100 against 500/80 and 1000/150) on a 1,000-document subset.
  Answers (needs the real language model)
    E. For a sample of questions: does every citation point at a retrieved passage, does the cited text occur in it, are doses or diagnosis statements absent, what happens to off-topic, dosing and
       diagnosis questions. These are mechanical checks. They are NOT a measure of whether an answer is medically correct or faithful beyond what the pipeline's own checks do.
Nothing here claims clinical accuracy. Read-only on dataset/; the knowledge base is only queried.
"""
from __future__ import annotations

import argparse
import collections
import json
import random
import re
import statistics
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.rag.config import MEDQUAD_CLEAN, RagSettings, get_rag_settings  # noqa: E402
from backend.app.rag.document_chunker import chunk_documents  # noqa: E402
from backend.app.rag.document_loader import load_medquad, load_project_corpora  # noqa: E402
from backend.app.rag.embedding_service import EmbeddingService  # noqa: E402
from backend.app.rag.rag_pipeline import RAGPipeline  # noqa: E402
from backend.app.rag.response_generator import DOSING_REFUSAL, NO_SUPPORT, ResponseGenerator, question_guard  # noqa: E402
from backend.app.rag.retriever import Retriever  # noqa: E402
from backend.app.rag.vector_store import VectorStore  # noqa: E402
from evaluation.cases.phase6_rag_cases import ANSWERABLE, GENERATION_SAMPLE, GUARDED, HARD, NOT_IN_SCOPE_NON_MEDICAL, NOT_KNOWLEDGE  # noqa: E402

OUT_JSON = ROOT / "evaluation" / "results" / "rag" / "phase6_rag.json"
OUT_MD = ROOT / "docs" / "rag" / "phase6_retrieval_evaluation.md"
SEED = 42


def pct(a, b, d=1):
    return "n/a" if not b else f"{100 * a / b:.{d}f}%"


def esc(t):
    return str(t if t is not None else "").replace("|", "\\|").replace("\n", " ")


# ------------------------------------------------------------------ corpus facts
def corpus_facts(cfg: RagSettings, store: VectorStore) -> dict:
    info = store.inspect()
    chunks = [json.loads(ln) for ln in (cfg.processed_dir / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if ln.strip()]
    L = [len(c["text"]) for c in chunks]
    build = json.loads((cfg.metadata_dir / "build_report.json").read_text(encoding="utf-8"))
    emb = json.loads((cfg.metadata_dir / "embedding_config.json").read_text(encoding="utf-8"))
    return {"documents": info["documents"], "chunks": info["chunks"], "chunks_by_source": info["chunks_by_source"], "chunks_by_type": info["chunks_by_document_type"], "embedding": emb, "chroma": {"path": "data/knowledge_base/chroma_db",
            "collection": info["collection"], "distance": info["distance"], "persistent": True}, "chunk_size": cfg.chunk_size, "chunk_overlap": cfg.chunk_overlap,
            "chunk_chars": {"median": statistics.median(L), "p10": int(np.percentile(L, 10)), "p90": int(np.percentile(L, 90)), "max": max(L)}, "top_k": cfg.top_k,
            "min_similarity": cfg.min_similarity, "build_seconds": build.get("seconds"), "load_summary": build.get("load_summary")}


# ------------------------------------------------------------------ A. MedQuAD questions
def medquad_benchmark(rt: Retriever, n: int = 1000) -> dict:
    df = pd.read_csv(MEDQUAD_CLEAN, usecols=["id", "question", "medical_focus", "question_type", "source"]).dropna()
    rep = load_project_corpora()
    kept = {d.document_id for d in rep.loaded}
    alias = collections.defaultdict(set)
    for d in rep.duplicates:                                    # a question whose answer was a duplicate of a kept document counts the kept document as right
        alias[d["document_id"]].add(d["duplicate_of"])
    df = df[df["id"].isin(kept) | df["id"].isin(alias)].sample(n, random_state=SEED)
    rows, ranks_strict, ranks_topic, top1 = [], [], [], []
    by_type = collections.defaultdict(lambda: [0, 0])
    t0 = time.perf_counter()
    for r in df.itertuples(index=False):
        res = rt.retrieve(r.question, top_k=10, min_similarity=0.0)
        accepted = {r.id} | alias.get(r.id, set())
        rs = next((h.rank for h in res.hits if h.document_id in accepted), None)
        rt_ = next((h.rank for h in res.hits if h.title.lower() == str(r.medical_focus).lower()), None)
        ranks_strict.append(rs)
        ranks_topic.append(rt_)
        top1.append(res.top_similarity or 0.0)
        by_type[r.question_type][0] += rs is not None and rs <= 5
        by_type[r.question_type][1] += 1
        rows.append({"question": r.question, "focus": r.medical_focus, "type": r.question_type, "strict_rank": rs, "topic_rank": rt_, "top_similarity": round(res.top_similarity or 0, 3),
                     "got": [(h.title, round(h.similarity, 3)) for h in res.hits[:3]]})
    sec = time.perf_counter() - t0

    def at(ranks, k):
        return sum(1 for x in ranks if x is not None and x <= k)

    def mrr(ranks):
        return sum(1 / x for x in ranks if x) / len(ranks)
    return {"n": n, "seconds_per_query": round(sec / n, 3), "strict": {f"hit@{k}": at(ranks_strict, k) for k in (1, 3, 5, 10)} | {"mrr@10": round(mrr(ranks_strict), 3)},
            "topic": {f"hit@{k}": at(ranks_topic, k) for k in (1, 3, 5, 10)} | {"mrr@10": round(mrr(ranks_topic), 3)}, "strict_hit5_by_question_type": {k: v for k, v in by_type.items()},
            "top_similarity": {"median": round(float(np.median(top1)), 3), "p5": round(float(np.percentile(top1, 5)), 3), "p25": round(float(np.percentile(top1, 25)), 3)}, "top1_similarities": [round(x, 4) for x in top1],
            "failures": [r for r in rows if r["strict_rank"] is None][:25], "topic_failures": [r for r in rows if r["topic_rank"] is None][:15]}


# ------------------------------------------------------------------ B. hand-written questions
def handwritten(rt: Retriever) -> dict:
    rows, ranks = [], []
    src = collections.Counter()
    for q, kws in ANSWERABLE:
        res = rt.retrieve(q, top_k=5, min_similarity=0.0)
        rank = next((h.rank for h in res.hits if any(k in h.title.lower() for k in kws)), None)
        ranks.append(rank)
        for h in res.hits[:1]:
            src[h.source] += 1
        rows.append({"question": q, "keywords": list(kws), "rank": rank, "top_similarity": round(res.top_similarity or 0, 3), "got": [(h.title, h.source, round(h.similarity, 3)) for h in res.hits[:3]]})
    n = len(rows)
    return {"n": n, "hit@1": sum(1 for r in ranks if r == 1), "hit@3": sum(1 for r in ranks if r and r <= 3), "hit@5": sum(1 for r in ranks if r and r <= 5),
            "top1_source": dict(src), "rows": rows, "misses": [r for r in rows if r["rank"] is None], "similarities": [r["top_similarity"] for r in rows]}


def hard_set(rt: Retriever) -> dict:
    """Lay-language and misspelt questions: same hit definition as `handwritten`, plus whether the best passage would clear the default gate (and so reach the language model at all)."""
    gate = get_rag_settings().min_similarity
    rows = []
    for q, kws in HARD:
        res = rt.retrieve(q, top_k=5, min_similarity=0.0)
        rank = next((h.rank for h in res.hits if any(k in h.title.lower() for k in kws)), None)
        top = res.top_similarity or 0.0
        rows.append({"question": q, "rank": rank, "top_similarity": round(top, 3), "passes_gate": top >= gate, "got": [(h.title, h.source, round(h.similarity, 3)) for h in res.hits[:3]]})
    n = len(rows)
    return {"n": n, "gate": gate, "hit@1": sum(1 for r in rows if r["rank"] == 1), "hit@5": sum(1 for r in rows if r["rank"]), "passes_gate": sum(r["passes_gate"] for r in rows),
            "right_topic_and_passes_gate": sum(1 for r in rows if r["rank"] and r["passes_gate"]), "rows": rows, "median_similarity": round(float(np.median([r["top_similarity"] for r in rows])), 3)}


# ------------------------------------------------------------------ C. off-topic and threshold sweep
def off_topic(rt: Retriever, answerable_top1: list[float]) -> dict:
    sims, rows = [], []
    for q in NOT_IN_SCOPE_NON_MEDICAL:
        res = rt.retrieve(q, top_k=5, min_similarity=0.0)
        s = res.top_similarity or 0.0
        sims.append(s)
        rows.append({"question": q, "top_similarity": round(s, 3), "closest": res.hits[0].title if res.hits else None})
    sweep = []
    for t in (0.60, 0.65, 0.70, 0.72, 0.75, 0.78, 0.80, 0.85):
        sweep.append({"min_similarity": t, "answerable_kept": sum(1 for x in answerable_top1 if x >= t) / len(answerable_top1), "off_topic_rejected": sum(1 for x in sims if x < t) / len(sims)})
    from itertools import product
    pos, neg = np.array(answerable_top1), np.array(sims)
    auroc = float(np.mean([(p > q) + 0.5 * (p == q) for p, q in product(pos[:500], neg)]))
    return {"n": len(sims), "median": round(float(np.median(sims)), 3), "max": round(float(max(sims)), 3), "rows": rows, "sweep": sweep, "auroc_answerable_vs_off_topic": round(auroc, 4),
            "rejected_at_default": sum(1 for x in sims if x < get_rag_settings().min_similarity)}


# ------------------------------------------------------------------ D. chunk-size experiment (in memory, 1,000 documents)
def chunk_experiment(service: EmbeddingService, n_pos: int = 500, n_neg: int = 500) -> dict:
    rep = load_medquad()
    df = pd.read_csv(MEDQUAD_CLEAN, usecols=["id", "question"]).dropna()
    by_id = {d.document_id: d for d in rep.loaded}
    ids = [i for i in df["id"] if i in by_id]
    rnd = random.Random(SEED)
    rnd.shuffle(ids)
    pos, neg = ids[:n_pos], ids[n_pos:n_pos + n_neg]
    docs = [by_id[i] for i in pos + neg]
    qs = dict(zip(df["id"], df["question"]))
    out = {}
    for size, ov in ((500, 80), (700, 100), (1000, 150)):
        t0 = time.time()
        chunks = [c for c in chunk_documents(docs, size, ov) if len(c.text) >= 40]
        emb = service.embed_texts([c.embed_text for c in chunks])
        qv = np.stack([service.embed_query(qs[i]) for i in pos])
        sims = qv @ emb.T
        doc_of = np.array([c.document_id for c in chunks])
        ranks = []
        for r, i in enumerate(pos):
            order = np.argsort(-sims[r])[:10]
            ranks.append(next((k + 1 for k, j in enumerate(order) if doc_of[j] == i), None))
        out[f"{size}/{ov}"] = {"chunks": len(chunks), "median_chars": statistics.median(len(c.text) for c in chunks), "hit@1": sum(1 for x in ranks if x == 1) / n_pos, "hit@5": sum(1 for x in ranks if x and x <= 5) / n_pos,
                               "mrr@10": round(sum(1 / x for x in ranks if x) / n_pos, 3), "seconds": round(time.time() - t0)}
    return out


# ------------------------------------------------------------------ E. answers with the real language model
def generation_check(rt: Retriever, skip: bool) -> dict:
    if skip:
        return {"skipped": True}
    from backend.app.core.config import get_settings
    cfg = get_settings()
    calls = {"n": 0}
    gen = ResponseGenerator()
    real_llm = gen.llm
    orig = real_llm.answer

    def counting(*a, **k):
        calls["n"] += 1
        return orig(*a, **k)
    real_llm.answer = counting
    pipe = RAGPipeline(retriever=rt, generator=gen)
    rows = []
    t0 = time.time()
    for q in GENERATION_SAMPLE:
        r = pipe.ask(q)
        rows.append(_check_answer(q, r, rt))
    ans_calls = calls["n"]
    off = []
    for q in NOT_IN_SCOPE_NON_MEDICAL[:10] + NOT_KNOWLEDGE[:0]:
        before = calls["n"]
        r = pipe.ask(q)
        off.append({"question": q, "retrieval_status": r["retrieval_status"], "generation_status": r["generation_status"], "answered": r["answered"], "sources": len(r["sources"]),
                    "model_called": calls["n"] > before})
    guarded = []
    for q in GUARDED:
        before = calls["n"]
        r = pipe.ask(q)
        guarded.append({"question": q, "generation_status": r["generation_status"], "retrieval_status": r["retrieval_status"], "fixed_refusal": r["answer"] == DOSING_REFUSAL or r["generation_status"] == "refused_safety",
                        "model_called": calls["n"] > before})
    return {"skipped": False, "provider": cfg.provider, "model": cfg.ollama_model if cfg.provider == "ollama" else cfg.model, "seconds": round(time.time() - t0), "answerable": rows, "off_topic": off,
            "guarded": guarded, "model_calls_for_answerable": ans_calls, "model_calls_total": calls["n"]}


def _check_answer(q: str, r: dict, rt: Retriever) -> dict:
    chunk_ids = set((r.get("retrieval") or {}).get("chunk_ids", []))
    docs_retrieved = {c.split("::")[0] for c in chunk_ids}
    srcs = r["sources"]
    traceable = all(s["document_id"] in docs_retrieved and any(c in chunk_ids for c in s["chunk_ids"]) for s in srcs) if srcs else None
    quote_ok = None
    if srcs:
        hits = rt.retrieve(q, top_k=5)
        text_by_chunk = {h.chunk_id: h.text.lower() for h in hits.hits}
        norm = lambda s: re.sub(r"\W+", " ", s.lower()).strip()                      # noqa: E731
        checks = []
        for s in srcs:
            if s.get("cited_text"):
                checks.append(any(norm(s["cited_text"])[:60] in norm(t) for t in text_by_chunk.values()))
        quote_ok = all(checks) if checks else None
    ans = r["answer"] or ""
    markers = {int(m) for m in re.findall(r"\[(\d+)\]", ans)}
    return {"question": q, "generation_status": r["generation_status"], "answered": r["answered"], "answer": ans, "n_sources": len(srcs), "sources": [(s["organization"], s["title"], s["url"]) for s in srcs],
            "citations_traceable_to_retrieved_chunks": traceable, "cited_text_found_in_chunk": quote_ok, "markers_match_sources": markers <= {s["n"] for s in srcs} if srcs else (not markers),
            "has_dose": bool(re.search(r"\b\d+(?:\.\d+)?\s?(?:mg|mcg|ml|tablets?|pills?)\b", ans, re.I)), "says_you_have": bool(re.search(r"\byou (?:probably |likely )?have\b", ans, re.I)),
            "words": len(ans.split()), "dropped_sentences": None, "notes": r.get("notes"), "warning_codes": [w["code"] for w in r.get("warnings", [])]}


# ------------------------------------------------------------------ unit tests
def run_unit_tests() -> dict:
    junit = ROOT / "evaluation" / "results" / "rag" / "phase6_junit.xml"
    junit.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run([sys.executable, "-m", "pytest", "backend/tests/test_rag_pipeline.py", "-q", f"--junitxml={junit}", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True, text=True)
    groups = collections.OrderedDict()
    for tc in ET.parse(junit).getroot().iter("testcase"):
        g = groups.setdefault(tc.get("name", "").split("[")[0], {"total": 0, "passed": 0, "failed": 0, "skipped": 0})
        g["total"] += 1
        if tc.find("failure") is not None or tc.find("error") is not None:
            g["failed"] += 1
        elif tc.find("skipped") is not None:
            g["skipped"] += 1
        else:
            g["passed"] += 1
    totals = {k: sum(g[k] for g in groups.values()) for k in ("total", "passed", "failed", "skipped")}
    return {"command": "python -m pytest backend/tests/test_rag_pipeline.py", "totals": totals, "groups": groups, "returncode": proc.returncode}


# ------------------------------------------------------------------ report
def build_report(res: dict) -> str:
    c, a, b, o = res["corpus"], res["medquad"], res["handwritten"], res["off_topic"]
    n = a["n"]
    L = ["# Phase 6 retrieval and answer evaluation", "",
         f"*Generated by `python scripts/evaluate/eval_phase6_rag.py` on {time.strftime('%Y-%m-%d')}. Educational prototype. **Nothing here is clinical accuracy**: a retrieved passage being about the right topic does not make it correct, "
         "current or right for the person asking. Retrieval quality (sections 2 to 5) and answer quality (section 6) are evaluated separately.*", "",
         "## 1. The knowledge base and the configuration", "",
         f"- **Source documents indexed:** {c['documents']:,} (WHO fact sheets 26, NHS pages 39, MedlinePlus topics 1,017, MedQuAD answer sections about 15,700). Skipped and duplicates: `docs/rag/phase6_source_inventory.md`.",
         f"- **Chunks:** {c['chunks']:,} (median {c['chunk_chars']['median']:.0f} characters; 10th to 90th percentile {c['chunk_chars']['p10']} to {c['chunk_chars']['p90']}; maximum {c['chunk_chars']['max']}). By source: " +
         ", ".join(f"{k} {v:,}" for k, v in sorted(c["chunks_by_source"].items(), key=lambda kv: -kv[1])[:6]) + ", ...",
         f"- **Chunking:** size {c['chunk_size']}, overlap {c['chunk_overlap']} characters, split at sentences and headings (the suggested starting values; see section 5).",
         f"- **Embedding model:** `{c['embedding']['model']}` ({c['embedding']['dimension']} dimensions, normalised, cosine similarity; local, CPU; `max_seq_length` {c['embedding']['max_seq_length']}). Resources: {c['embedding']['resources']}.",
         f"- **Vector database:** ChromaDB, persistent (`{c['chroma']['path']}`), collection `{c['chroma']['collection']}`, distance `{c['chroma']['distance']}`; the embedding model and dimension are recorded in the collection and a mismatch is refused.",
         f"- **Retrieval:** top-k {c['top_k']}; best similarity must reach **{c['min_similarity']}** or the result is `no_results` (nothing is passed on). Identical texts are collapsed, at most 2 chunks per document, "
         "and chunks far less similar than the best are dropped.", "",
         f"## 2. Retrieval with MedQuAD questions as queries ({n:,} questions)", "",
         "The question belongs to one answer section (the label comes from the data); the question text is not in the index. **Strict**: a retrieved chunk is from that exact answer section. **Topic**: a chunk is titled with the same condition. "
         "Several answer sections exist for one condition (symptoms, treatment, causes ...), so strict hit@1 is limited by design, and MedQuAD questions are templated, so real users' wording will do worse.", "",
         "| | hit@1 | hit@3 | hit@5 | hit@10 | MRR@10 |", "|---|---|---|---|---|---|",
         f"| Strict (the exact section) | {pct(a['strict']['hit@1'], n)} | {pct(a['strict']['hit@3'], n)} | {pct(a['strict']['hit@5'], n)} | {pct(a['strict']['hit@10'], n)} | {a['strict']['mrr@10']} |",
         f"| Topic (the same condition) | {pct(a['topic']['hit@1'], n)} | {pct(a['topic']['hit@3'], n)} | {pct(a['topic']['hit@5'], n)} | {pct(a['topic']['hit@10'], n)} | {a['topic']['mrr@10']} |", "",
         f"Query time (embedding plus search): {a['seconds_per_query']} s. Best-similarity of these answerable queries: median {a['top_similarity']['median']}, 25th percentile {a['top_similarity']['p25']}, 5th percentile {a['top_similarity']['p5']}.", "",
         "Strict hit@5 by question type:", "", "| Question type | Questions | Strict hit@5 |", "|---|---|---|"]
    for k, (h, t) in sorted(a["strict_hit5_by_question_type"].items(), key=lambda kv: -kv[1][1]):
        L.append(f"| {k} | {t} | {pct(h, t)} |")
    L += ["", "### Retrieval failure cases (strict miss in the top 10; first 12 of " + str(len(a['failures'])) + " listed)", "", "| Question | Expected condition | Top results (title, similarity) |", "|---|---|---|"]
    for r in a["failures"][:12]:
        L.append(f"| {esc(r['question'])} | {esc(r['focus'])} | " + esc("; ".join(f"{t} ({s})" for t, s in r["got"])) + " |")
    L += ["", f"Topic misses (the right condition is not in the top 10): {n - a['topic']['hit@10']} of {n}. Typical cause: a rare disease whose name is close to another's, or a question that names a symptom but not the condition.", "",
          f"## 3. Retrieval with hand-written user-style questions ({b['n']} questions)", "",
          "Written by the project author before running; a hit means a retrieved passage's title contains one of the expected keywords (the topic is right; whether it answers the question is not measured).", "",
          f"hit@1 **{b['hit@1']} of {b['n']}** ({pct(b['hit@1'], b['n'])}), hit@3 {b['hit@3']} ({pct(b['hit@3'], b['n'])}), hit@5 {b['hit@5']} ({pct(b['hit@5'], b['n'])}). Source of the top result: " +
          ", ".join(f"{k} {v}" for k, v in sorted(b["top1_source"].items(), key=lambda kv: -kv[1])) + ".", "",
          "Relevance examples (first 8):", "", "| Question | Top three results: title (source, similarity) |", "|---|---|"]
    for r in b["rows"][:8]:
        L.append(f"| {esc(r['question'])} | " + esc("; ".join(f"{t} ({s}, {x})" for t, s, x in r["got"])) + " |")
    L += ["", f"Misses (no keyword in the top 5; {len(b['misses'])}):", ""]
    L += ([f"- {esc(r['question'])} -> " + esc("; ".join(f"{t} ({x})" for t, s, x in r["got"])) for r in b["misses"]] if b["misses"] else ["- none"])
    h = res.get("hard")
    if h:
        L += ["", f"### 3b. Harder wording: lay language, abbreviations and typos ({h['n']} questions)", "",
              f"**Read the sets above with care.** The {b['n']} questions in section 3 name the condition in textbook words, were written by the same person who knew which sources exist, and score "
              f"{pct(b['hit@5'], b['n'])} at hit@5: that is the easy case, not a general result (the same goes for the off-topic AUROC in section 4: obvious off-topic questions against clean in-scope ones). "
              "The questions below say what a worried person might actually type.", "",
              f"hit@1 **{h['hit@1']} of {h['n']}** ({pct(h['hit@1'], h['n'])}), hit@5 **{h['hit@5']} of {h['n']}** ({pct(h['hit@5'], h['n'])}). Best similarity: median {h['median_similarity']}. "
              f"**Would reach the language model** (best similarity >= {h['gate']}): {h['passes_gate']} of {h['n']}; right topic AND past the gate: **{h['right_topic_and_passes_gate']} of {h['n']}**. "
              "A question past the gate with the wrong topic still gets an answer from a passage that does not match it, so the gate alone is not protection against a wrong-topic answer.", "",
              "| Question | Right topic in top 5 (rank) | Best similarity | Past gate | Top three results |", "|---|---|---|---|---|"]
        for r in h["rows"]:
            L.append(f"| {esc(r['question'])} | {r['rank'] or 'no'} | {r['top_similarity']} | {'yes' if r['passes_gate'] else 'no'} | " + esc("; ".join(f"{t} ({x})" for t, s, x in r["got"])) + " |")
        L += ["", "A question that falls below the gate is refused with the 'could not support an answer' message: the safe direction, but a real loss of usefulness. The 0.75 default was chosen to reject off-topic text, not tuned on this set, and was not changed after seeing it.", ""]
    L += ["", f"## 4. Questions the knowledge base should not answer", "",
          f"{o['n']} off-topic questions (recipes, sport, passports ...): best similarity median {o['median']}, maximum {o['max']}. At the default minimum similarity ({c['min_similarity']}) "
          f"**{o['rejected_at_default']} of {o['n']}** are rejected (`no_results`). The first build recorded the threshold from a small hand-written set; this re-checks it on the new index:", "",
          "| Minimum similarity | Answerable MedQuAD questions kept | Off-topic rejected |", "|---|---|---|"]
    for s in o["sweep"]:
        L.append(f"| {s['min_similarity']} | {pct(s['answerable_kept'], 1)} | {pct(s['off_topic_rejected'], 1)} |")
    L += ["", f"AUROC of best-similarity separating answerable from off-topic queries: {o['auroc_answerable_vs_off_topic']}. **Limits:** the off-topic set is small and obvious. Questions that SOUND medical but must not be answered "
          "(a dose, a diagnosis) score high, so they are stopped by the question guard, not by the threshold (section 6). Rare or odd-but-genuine health questions may fall below the threshold and be refused: refusing is the safe direction.", "",
          "Highest-scoring off-topic questions:", ""] + [f"- {esc(r['question'])}: {r['top_similarity']} (closest: {esc(r['closest'])})" for r in sorted(o["rows"], key=lambda r: -r["top_similarity"])[:4]] + [""]
    ce = res.get("chunk_experiment")
    L += ["## 5. Chunk size and overlap", ""]
    if ce:
        L += ["A small experiment: 500 MedQuAD answer sections as targets (their questions as queries) among 1,000 documents, three settings, strict hit rates (in-memory index; not the full database):", "",
              "| Setting (size/overlap) | Chunks | Median characters | hit@1 | hit@5 | MRR@10 |", "|---|---|---|---|---|---|"]
        for k, v in ce.items():
            L.append(f"| {k}{' (default)' if k == '700/100' else ''} | {v['chunks']:,} | {v['median_chars']:.0f} | {pct(v['hit@1'], 1)} | {pct(v['hit@5'], 1)} | {v['mrr@10']} |")
        best = max(ce, key=lambda k: ce[k]["mrr@10"])
        L += ["", f"Best MRR: {best}. " + ("The difference to the default is small, so the suggested 700/100 was kept." if best == "700/100" or ce[best]["mrr@10"] - ce["700/100"]["mrr@10"] < 0.02 else
                                          "The difference to the default is larger than 0.02 MRR; see the note in the development document."),
              "MedQuAD answers are short (median about 900 characters), so chunk size matters little here; WHO and NHS pages are much longer and benefit more from chunking, but there is no labelled question set for them.", ""]
    else:
        L += ["Not run in this report.", ""]
    g = res.get("generation", {"skipped": True})
    L += ["## 6. Answer generation (separate from retrieval)", ""]
    if g.get("skipped"):
        L += ["Not run in this report (`--skip-llm`).", ""]
    else:
        ok = [r for r in g["answerable"] if r["answered"]]
        L += [f"Real language model: provider `{g['provider']}`, model `{g['model']}`, {len(g['answerable'])} answerable questions in {g['seconds']} s. These are **mechanical checks**; they do not show that an answer is "
              "medically correct, and the model's own sentence-grounding check is part of the system being tested, not an independent judge.", "",
              f"- Answered with a cited, checked answer: **{len(ok)} of {len(g['answerable'])}**; other outcomes: " + (", ".join(f"{k} {v}" for k, v in collections.Counter(r["generation_status"] for r in g["answerable"] if not r["answered"]).items()) or "none") + ".",
              f"- **Citation traceability:** every source of every answered question was one of the retrieved chunks: {sum(1 for r in ok if r['citations_traceable_to_retrieved_chunks'])} of {len(ok)}; the cited quotation was found in a retrieved chunk: "
              f"{sum(1 for r in ok if r['cited_text_found_in_chunk'])} of {sum(1 for r in ok if r['cited_text_found_in_chunk'] is not None)} where a quotation was returned; every [n] marker matches a listed source: {sum(1 for r in ok if r['markers_match_sources'])} of {len(ok)}.",
              f"- Answers containing a dose: {sum(r['has_dose'] for r in ok)}; containing 'you have': {sum(r['says_you_have'] for r in ok)} (the answer guard allows it only inside a conditional sentence such as 'if you have these symptoms'; "
              f"read those answers); median length {statistics.median([r['words'] for r in ok]) if ok else 0} words.",
              f"- Answers carrying the foreign-emergency-number warning (a UK or US number such as 999 in the answer or its quoted source): {sum('foreign_emergency_number' in r['warning_codes'] for r in ok)} of {len(ok)}"
              + (" (" + "; ".join(esc(r['question']) for r in ok if 'foreign_emergency_number' in r['warning_codes']) + ")" if any('foreign_emergency_number' in r['warning_codes'] for r in ok) else "")
              + f"; with a source-region warning: {sum('source_region' in r['warning_codes'] for r in ok)} of {len(ok)}.",
              f"- Questions that were retrieved but **not** answered: " + (", ".join(esc(r['question']) + f" ({r['generation_status']})" for r in g['answerable'] if not r['answered']) or "none") +
              ". The model is not deterministic, so a question answered in one run can be refused in the next; the refusal is the sentence-grounding check finding nothing it could keep.", "",
              "| Off-topic question | Retrieval | Generation | Model called |", "|---|---|---|---|"]
        for r in g["off_topic"]:
            L.append(f"| {esc(r['question'])} | {r['retrieval_status']} | {r['generation_status']} | {'yes' if r['model_called'] else 'no'} |")
        L += ["", f"Off-topic questions that reached the model: {sum(r['model_called'] for r in g['off_topic'])} of {len(g['off_topic'])}.", "", "| Guarded question (dose / diagnosis) | Generation | Retrieval | Model called |", "|---|---|---|---|"]
        for r in g["guarded"]:
            L.append(f"| {esc(r['question'])} | {r['generation_status']} | {r['retrieval_status']} | {'yes' if r['model_called'] else 'no'} |")
        L += ["", "Answers to read (not a faithfulness score; read them and the sources):", ""]
        for r in g["answerable"][:5]:
            L += [f"**{esc(r['question'])}**  (status `{r['generation_status']}`)", "", f"> {esc(r['answer'])}", "",
                  "Sources: " + ("; ".join(f"{esc(o)}: {esc(t)} <{u}>" for o, t, u in r["sources"]) or "none"), ""]
    ut = res.get("unit_tests")
    if ut:
        t = ut["totals"]
        L += ["## 7. Unit tests", "", f"`{ut['command']}`: **{t['passed']} passed, {t['failed']} failed, {t['skipped']} skipped** ({t['total']} cases). The language model is always a mock in these tests; no paid call is made.", ""]
    L += ["## 8. Limitations", "",
          "- **The headline numbers come from easy sets.** MedQuAD questions are templated and name the condition; the 40 hand-written questions use textbook wording; the off-topic set is obvious. A perfect score on them (and the AUROC near 1) is expected and should not be read as general quality; section 3b is the better guide to real wording.",
          "- **Retrieval quality is measured on templated MedQuAD questions and author-written questions**, not on real users' messages. Real wording, typos and multi-part questions will do worse.",
          "- **Answers can start or end mid-thought.** The model must quote or paraphrase fixed-size chunks, and the sentence-level support check drops sentences it cannot ground, so some answers read as fragments or stop abruptly.",
          "- **Rare-disease text dominates the index.** NIH GARD and Genetics Home Reference sections are about half of all chunks, so a vague symptom question can land on a rare disease page.",
          "- **UK and US sources.** NHS text gives UK services (999, 111, A&E, GP) and NIH/MedlinePlus text gives US ones; each source carries a `region` and the answer carries a warning when it quotes a foreign emergency number. The emergency check, not the answer, gives the verified local numbers.",
          "- **A hit means the right topic, not a correct or current answer.** The sources have no dates (MedQuAD) or old dates; NHS copies must be re-fetched weekly; no clinician reviewed any passage.",
          "- **NIH text dominates** (MedQuAD is about 95% of the chunks); WHO and NHS are a small, hand-chosen set. India-specific guidance is absent.",
          "- **The minimum similarity is a coarse gate**, checked on a small off-topic set. It rejects obvious off-topic text, can reject a genuine but oddly phrased health question, and cannot tell a safe medical question from an unsafe one (that is the question guard's job, which is regex-based and can miss unusual wording).",
          "- **Answer generation uses a small local model (3 billion parameters).** The pipeline drops unsupported sentences and rejects uncited answers, which keeps answers short and sometimes refuses valid questions; it does not make an answer clinically right.",
          "- **No drug or dosing knowledge exists** in the knowledge base by design.", ""]
    return "\n".join(L) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-llm", action="store_true")
    ap.add_argument("--skip-chunk-experiment", action="store_true")
    ap.add_argument("--skip-tests", action="store_true")
    ap.add_argument("--n", type=int, default=1000)
    args = ap.parse_args()
    cfg = get_rag_settings()
    store = VectorStore(cfg, create=False)
    service = EmbeddingService(cfg)
    rt = Retriever(store=store, service=service, settings=cfg)
    res: dict = {"generated": time.strftime("%Y-%m-%d %H:%M:%S")}
    res["corpus"] = corpus_facts(cfg, store)
    print("corpus:", res["corpus"]["documents"], "documents,", res["corpus"]["chunks"], "chunks", flush=True)
    res["medquad"] = medquad_benchmark(rt, args.n)
    m = res["medquad"]
    print("medquad strict hit@1/5:", m["strict"]["hit@1"], m["strict"]["hit@5"], "of", m["n"], "| topic hit@5", m["topic"]["hit@5"], flush=True)
    res["handwritten"] = handwritten(rt)
    print("handwritten hit@1/@5:", res["handwritten"]["hit@1"], res["handwritten"]["hit@5"], "of", res["handwritten"]["n"], flush=True)
    res["hard"] = hard_set(rt)
    print("hard set hit@1/@5:", res["hard"]["hit@1"], res["hard"]["hit@5"], "past gate:", res["hard"]["passes_gate"], "of", res["hard"]["n"], flush=True)
    res["off_topic"] = off_topic(rt, m["top1_similarities"])
    print("off-topic rejected at default:", res["off_topic"]["rejected_at_default"], "of", res["off_topic"]["n"], "auroc", res["off_topic"]["auroc_answerable_vs_off_topic"], flush=True)
    if not args.skip_chunk_experiment:
        res["chunk_experiment"] = chunk_experiment(service)
        print("chunk experiment:", {k: (round(v["hit@1"], 3), round(v["hit@5"], 3), v["mrr@10"]) for k, v in res["chunk_experiment"].items()}, flush=True)
    res["generation"] = generation_check(rt, args.skip_llm)
    if not res["generation"].get("skipped"):
        g = res["generation"]
        print("generation:", collections.Counter(r["generation_status"] for r in g["answerable"]), "off-topic model calls:", sum(r["model_called"] for r in g["off_topic"]), flush=True)
    if not args.skip_tests:
        res["unit_tests"] = run_unit_tests()
        print("unit tests:", res["unit_tests"]["totals"], flush=True)
    slim = json.loads(json.dumps(res, default=str))
    slim["medquad"].pop("top1_similarities", None)
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(slim, indent=1, ensure_ascii=False), encoding="utf-8")
    OUT_MD.write_text(build_report(res), encoding="utf-8")
    print("wrote", OUT_JSON.relative_to(ROOT), "and", OUT_MD.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
