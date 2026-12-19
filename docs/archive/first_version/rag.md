> **Archived.** This page describes the first version of the project, which was removed on 2026-12-01. Paths, endpoints and commands here no longer exist.

# Phase 7: Retrieval-Augmented Generation (retrieval layer)

Code: `rag/` (`chunking.py`, `build_index.py`, `retriever.py`, `context.py`). Tests: `rag/tests/`.
Build the index once (about 1 hour on a CPU-only laptop, 4-8 chunks/s): `python -m rag.build_index`.
Evaluate: `python scripts/eval_rag.py --models bge-small-en-v1.5` and `python scripts/tune_rag.py`.

```python
from rag import Retriever, build_context
r = Retriever()
ctx = build_context(r, "what causes glaucoma?", k=4, conditions=["Glaucoma"])   # conditions from nlp.analyze()
ctx.answerable      # False -> reply "I don't have reliable information on that" and do NOT call the LLM
ctx.prompt_block    # "[1] Glaucoma (NIH ...)\n<passage>\n\n[2] ..."  -> goes into the LLM prompt (Phase 8)
ctx.sources         # [{"n": 1, "title", "source", "url", "license"}]  -> shown to the user as citations
```

## Corpus and index

| | |
|---|---|
| Sources | 15,779 cleaned MedQuAD answers (9 NIH/CDC collections) + 65 WHO/NHS pages |
| Chunks | **30,534** (29,875 MedQuAD, 659 WHO/NHS), median 135 words, split at sentence boundaries with 30-word overlap. Each chunk keeps source name, URL, licence and condition title |
| Embeddings | `BAAI/bge-small-en-v1.5` (384-d), embedded text = `"<condition title>. <chunk>"`. Question text is not indexed, so evaluation is not leaked |
| Search | exact cosine over a numpy matrix (no FAISS needed at this size) |

## What the evaluation showed (design chosen on a dev sample, reported on 1,500 disjoint held-out questions)

Query = a real MedQuAD question. **Strict** hit: a chunk of that exact QA pair is in the top k. **Condition** hit: a chunk about the same condition.

| Retriever | Strict hit@1 | Strict hit@5 | Strict MRR@10 | Right condition @1 |
|---|---|---|---|---|
| **Dense + condition boost (chosen)** | **65.4%** | **92.7%** | **0.768** | **98.7%** |
| Dense only | 62.7% | 91.3% | 0.746 | 94.0% |
| Hybrid BM25 + dense (equal weights) | 50.7% | 86.7% | 0.652 | 92.5% |
| BM25 only | 33.2% | 72.6% | 0.489 | 86.7% |

Findings:
1. **Dense embeddings beat keyword search by a wide margin**, and adding BM25 only hurt (dev: every increase in BM25 weight lowered MRR). Final configuration is dense-only with the condition boost; BM25 stays in the code (`mode="bm25"`/`weights`) but is not used.
2. **The condition boost helps**: Phase 6 links named conditions in the question, and chunks titled with that condition rank first. It re-ranks and also injects the 10 best chunks of each linked condition, so a vague query ("treatment options") with a known condition still finds it. Caveat: the condition terms come from the same MedQuAD focus list, so the 98.7% condition figure is optimistic for real users.
3. **The cross-encoder reranker did not help** (dense+condition: 70.7% -> 68.0% hit@1 on 150 queries, within noise), so it is off. It costs a model download and seconds per query for no measurable gain.
4. **Strict hit@1 is limited at 65%** mostly because several questions about one condition share the page (symptoms vs treatment vs causes). Hit@5 of 93% means the right passage is nearly always among the four or five handed to the LLM.
5. **Raw patient symptom text is a poor retrieval query** (hit@5 about 30% for pointing at the right disease's pages). So the app should not search with "I have fever and rash"; it should classify first (Phase 5) and search with the condition name. That path works: `"What is <condition>? Symptoms and treatment"` puts the right pages in the top 5 for 21 of 22 conditions (miss: cervical spondylosis).

## When to refuse: confidence threshold

Confidence = best cosine similarity between the query and any chunk. `MIN_CONFIDENCE = 0.75`.

| Group | Confidence |
|---|---|
| 14 hand-written user-style health questions | 0.764 - 0.889 (all pass) |
| MedQuAD questions | 5th percentile 0.776, median 0.855 |
| Off-topic / unsupported queries (n = 56) | median 0.62, max 0.775 |

AUROC separating answerable from unanswerable is 0.998. At 0.75, off-topic queries like "fix a leaking tap" (0.62) are refused. The highest unanswerable scores belong to dosing questions ("what medicine for a headache" 0.775), which look medical to an embedding model; Phase 6 routes those to `medication_safety_reply` before retrieval, so the two guards are complementary. The threshold was set from a small hand-written set; re-check it on real user questions.

## Limitations (state these in the report)

- **Source freshness:** MedQuAD is a 2017 snapshot and many of its URLs have moved; the text may be out of date. WHO/NHS pages were scraped once (Nov 2026) and are only 2% of chunks, so NIH text dominates results.
- **Missing drug information:** MedlinePlus Drugs/Herbs/ADAM answers were removed from MedQuAD for copyright, so there is no drug or dosing knowledge. This is intentional (no dosing advice), not a gap to patch.
- **English only; US-centric** sources; no India-specific guidance.
- **Evaluation measures finding the source passage, not whether the final answer is correct or safe.** Phase 8/12 must evaluate the generated answers (faithfulness to the passages, correct citations).
- The strict metric treats only the one QA pair as correct even when a neighbouring passage would also answer the question, so true usefulness is higher than 65% hit@1.
- Only one embedding model was evaluated: a second candidate (MiniLM) was dropped to save about 30 minutes of CPU time.
