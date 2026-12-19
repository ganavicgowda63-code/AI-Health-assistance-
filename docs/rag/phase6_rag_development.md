# Phase 6: Retrieval-Augmented Generation (RAG) and the medical knowledge base

Educational prototype. This phase answers general health-information questions **only from documents the project collected**, and shows which documents. It does not diagnose, prescribe, give doses or say that anyone is safe. It is not clinically validated. Measured results are in [phase6_retrieval_evaluation.md](phase6_retrieval_evaluation.md); the documents themselves are listed in [phase6_source_inventory.md](phase6_source_inventory.md).

## 1. What was built, and what was reused

| Piece | Where | Reused or new |
|---|---|---|
| Source documents | `data/medical_documents/` (WHO, NHS, MedlinePlus; Phase 1), `data/processed/medquad/medquad_clean.csv` (Phase 2) | Reused as is. **Raw datasets are read, never modified** |
| Loader, chunker, embeddings, vector store, retriever, answer generator, pipeline, build command | `backend/app/rag/` | New |
| Language-model wrappers (local Ollama by default, Claude API when `LLM_PROVIDER=anthropic`) | `backend/app/services/llm.py`, `llm_ollama.py` | **Reused**, imported lazily by `response_generator.py` |
| Emergency engine (Phase 3) | `backend/app/emergency/` | Reused unchanged; called first by the route |
| Intent detection (Phase 5) | `backend/app/nlp/` | Reused unchanged; used only to keep "find a hospital" and "hello" out of retrieval |
| Endpoint | `POST /api/rag/ask` in `backend/app/api/rag_routes.py`, registered in `main.py` (two added lines) | New |
| Not touched | the React frontend and chatbot UI, `/api/chat`, the Phase 3 rules, the raw datasets, the earlier first-build `rag/` folder and `docs/archive/first_version/rag.md` | Unchanged |

The `rag` package imports nothing from the emergency, ML, NLP or API packages (a test checks this by reading the source), and no emergency, ML, NLP or chat module imports `rag`. Only `response_generator.py` reaches `app.services`, and only when a model is first needed.

## 2. How documents are collected and processed

**Collection is Phase 1 and Phase 2; Phase 6 fetched nothing.** `document_loader.py` reads what is on disk:

| Corpus | File | Notes |
|---|---|---|
| WHO fact sheets (26) and NHS condition pages (39) | `who_nhs_pages.jsonl` | WHO has a publication and update date; NHS has an update date and a review date |
| MedlinePlus health topics (1,017) | `medlineplus_topics.jsonl` | a creation date, no update date |
| MedQuAD answers (about 15,700 after de-duplication) | `medquad_clean.csv` | no dates at all; each answer section is one document; the questions are **not** indexed |

For every document the loader keeps: id, title, organisation, URL, publication date, last-updated date, collection date, type, original text, licence, plus the source's raw dates in `metadata`. **No date is invented**: a missing date stays empty and the answer says so. The NHS "reviewed" date is kept under its own name and never relabelled as a publication date. The loader also reads TXT, PDF (pypdf), HTML (BeautifulSoup, with scripts, navigation and footers removed), JSON and CSV through `load_path`, with an optional `.meta.json` file next to a document for its metadata; empty documents are skipped and recorded.

**Duplicates** (same text after case and whitespace normalisation) are detected across all corpora; the first copy is kept and the others are listed in `data/knowledge_base/metadata/load_report.json`. A real run loaded 16,776 documents, skipped 16 and removed 650 duplicates.

**Chunking** (`document_chunker.py`): 700 characters with 100 overlap (the suggested starting values; a small experiment in the evaluation report found them about equal to 500/80 and 1000/150, so they stayed). Splits happen at headings and sentence ends, never mid-sentence unless a single sentence is longer than the limit. A chunk shorter than 40 characters is dropped, which left 10 documents with nothing searchable. Every chunk carries the full metadata of its document and an id `<document_id>::<NNN>`, unique across the knowledge base.

## 3. How embeddings are generated

`embedding_service.py` uses **Sentence Transformers `BAAI/bge-small-en-v1.5`**: local, free, 384 dimensions, normalised so that cosine similarity is a dot product. Nothing leaves the machine. Details that matter:

- Each chunk is embedded as "title. heading. text", so a short chunk still knows what it is about. Queries get the model's retrieval instruction prefix; chunks do not.
- `max_seq_length` is set to 256 tokens (a 700-character chunk fits) to keep CPU time and memory low on the 4 GB-GPU/CPU machine.
- Batched, sorted by length, and the output is validated (right dimension, finite numbers) before storage.
- A **SQLite cache** keyed by a hash of model plus text means nothing is embedded twice and an interrupted build resumes where it stopped.
- The model name and dimension are saved in `data/knowledge_base/metadata/embedding_config.json` and in the collection; opening a collection with another model is refused rather than silently mixing vector spaces.

## 4. How ChromaDB stores information

`vector_store.py` uses a persistent `chromadb.PersistentClient` at `data/knowledge_base/chroma_db/`, collection `healthassist_medical_kb`, cosine distance, **with embeddings supplied by us** (Chroma's own embedder is switched off, so the vectors are exactly the ones above).

Each stored item is: id = chunk id, the vector, the chunk text as the document, and flat metadata (title, organisation, URL, dates, type, licence, document id, heading, position). Chroma metadata cannot hold nulls, so a missing value is stored as an empty string and read back as "missing".

- **Duplicate prevention and incremental updates:** `add_chunks` compares a content hash with what is stored and reports added, updated and unchanged; re-running the build changes nothing. `sync_document` replaces one document's chunks (deleting ones that no longer exist) and `delete_document` removes it. `--prune` removes documents that are no longer in the sources.
- **Filtering:** a metadata `where` filter (for example `{"source": "WHO"}`).
- **Inspection:** `inspect()` returns counts by source, the embedding model and the collection settings.

## 5. How retrieval works

`retriever.py`, `retrieve_documents(query, top_k=5)`:

1. An empty or blank query returns the state `empty_query`; an over-long query is truncated and flagged.
2. The query is embedded and Chroma returns the nearest candidates (4 times `top_k`, at least 20).
3. **Similarity gate.** If the best cosine similarity is below `min_similarity` (**0.75**), the result is `no_results` and *no passage is passed on*. This is what stops an off-topic question from being "answered" with the nearest unrelated text.
4. Results are cleaned: identical texts collapsed, at most 2 chunks per document, chunks much less similar than the best dropped, then cut to `top_k`.
5. If the database or the model cannot be opened the state is `unavailable` with the reason; nothing raises to the caller.

The four states are `success`, `no_results`, `empty_query` and `unavailable`. The gate value was chosen to reject obvious off-topic text; it is a coarse filter, checked on a small off-topic set, and it is **not tuned on the harder wording set**, which the evaluation report shows separately. On that 15-question lay-language and typo set the right topic was in the top 5 for 13 questions, but only 8 of the 15 had a best similarity past 0.75, so the gate refuses some real health questions worded casually (the safe direction, at a cost in usefulness). A threshold cannot tell a safe medical question from an unsafe one, nor a right-topic passage from a wrong-topic one.

## 6. How the language model generates answers

`response_generator.py` hands the retrieved passages (numbered 1 to n) to the project's **existing** grounded-answer wrappers: local Ollama by default, the Claude API when `LLM_PROVIDER=anthropic`. Keys and model names come from the environment through `core/config.py`; nothing is hardcoded and no provider is assumed. Their prompt tells the model to use only the passages, to cite them, and never to diagnose or give doses; the Ollama wrapper also checks each sentence against the passage it cites and drops sentences that passage does not support.

On top of that, this phase adds its own rules, each tested with a **mock** model (no paid call anywhere in the tests):

| Rule | What happens |
|---|---|
| No passage, no answer | If retrieval is not `success`, **the model is not called** and the fixed "could not support an answer" text is returned |
| Question guard (before retrieval) | A request for a dose, a medicine to take, or a diagnosis gets a fixed refusal; no retrieval, no model. A general question ("what medicines treat malaria?") is allowed |
| Answer guard | An answer with a dose that is not in a cited passage, or "you have ...", or "you are safe / nothing to worry about", is rejected (`unsafe_content_rejected`) and replaced by the no-support text. A conditional sentence ("if you have a high temperature, see a doctor") is allowed |
| Model unavailable | The best retrieved passage is quoted, labelled as a quotation, with its source; never an invented answer |
| Currency | Each source states its dates (or that it has none) and a warning when it is over 5 years old, an NHS copy is older than the NHS's 7-day re-fetch interval, or it is a MedQuAD snapshot |
| Region | Each source carries a region (NHS: United Kingdom; WHO: international; NIH/MedlinePlus/CDC: United States). If the answer or its quoted source contains an emergency or health-line number that belongs to the UK or US (999, 911, 111, 000), the response carries a `foreign_emergency_number` warning telling the reader to use their own local number |

Answers keep the list line breaks the model wrote. The result states what the answer is: general information from the listed sources.

## 7. How citations are maintained

- Passages are numbered when handed to the model; `[n]` in the answer must map to one of **those** passages.
- The title, organisation, URL, document id, dates and licence of each listed source are **copied from the retrieved chunk's metadata**, never taken from the model's text. A model that writes a made-up title or URL has it ignored (a test does exactly this).
- A citation to a number that was not retrieved is dropped and counted. An answer left with **no valid citation is rejected** (`uncited_rejected`) and never shown.
- Only passages actually cited appear in `sources`; a retrieved-but-uncited passage is not listed as a source.
- Each source includes the exact quoted text (`cited_text`) when the model returned one, and the evaluation checks that the quote occurs in the retrieved chunk.
- A missing date is reported as missing ("no publication date recorded"), never filled in.

## 8. What happens when no relevant information is found

The retriever returns `no_results`, the pipeline answers with `retrieval_status: "no_results"`, `answered: false`, `sources: []` and this text: *"The medical knowledge base I have could not support an answer to this question, so I would rather not guess. A doctor or pharmacist is the best person to ask. You can also try asking in other words."* The language model is not called. If the database is down, the state is `unavailable`, `success` is false, and the route returns HTTP 503 with the same honest wording.

## 9. How emergency detection keeps priority

The route in `rag_routes.py` does things in this order:

1. **`detect_emergency(original text)`**, the Phase 3 engine, runs first on the exact message the user typed (Phase 5's normalisation never replaces it). If the engine itself fails the route returns 503 with the engine's safe message; it does not carry on to retrieval.
2. If it reports an **emergency**, the response is the engine's emergency message with `priority: "emergency_alert"`, `retrieval_status: "skipped_emergency"` and `generation_status: "emergency_priority"`. **Retrieval and the language model are not called**: emergency guidance never waits on a database, an embedding model or an LLM, and nothing from RAG can override or soften it. The rate limiter lets emergency requests through even when a client is over its limit.
3. Otherwise the Phase 5 intent step decides whether this is a knowledge question. "Find hospitals near me", appointment requests, greetings and "I need help" are **not** retrieved: hospital lookup remains the separate Phase 9 component, and `emergency_help` gets the emergency contact line.
4. Only then does `RAGPipeline.ask` run retrieval and generation.
5. Every response (including refusals and no-results) carries the compact `emergency_check` result, so a client can see what the engine concluded. A "needs clarification" result from the engine is passed through as `priority: "emergency_engine_clarification"`.

`/api/chat` is unchanged and does not use this pipeline; connecting it would be a Phase 7 decision and was not done.

## 10. API

`POST /api/rag/ask` with `{"question": "What are the symptoms of dengue?"}`.

Fields: `success`, `answer`, `sources` (each with `title`, `organization`, `url`, plus `document_id`, `publication_date`, `last_updated`, `collected_date`, `date_note`, `currency_note`, `region`, `license`, `heading`, `cited_text`, `similarity`), `retrieval_status`, `disclaimer`; also `answered`, `generation_status`, `warnings`, `limitations`, `similarity_note`, `notes`, `retrieval` (top similarity, gate, chunk ids), `emergency_check`, `priority`, `nlp_intent`. Errors use the project's usual `{"error": {...}}` shape; the question text is never written to the logs.

## 11. Limitations (also in the evaluation report)

- **Not clinically validated; no clinician reviewed any passage.** A passage on the right topic is not necessarily correct, current or right for the person.
- **Sources are old or undated.** MedQuAD has no dates and predates 2019; NHS copies must be re-fetched weekly (collected 2026-11-18); MedlinePlus has no update date.
- **Rare-disease pages are about half of the chunks** (NIH GARD and Genetics Home Reference), so a vague symptom question can land on a rare disease.
- **UK and US sources only**, English only, no India-specific guidance; Indian emergency numbers come from the Phase 3 contact file, not from this knowledge base.
- **No drug or dosing knowledge**, by design.
- **A small local model (3 billion parameters)** gives short answers that can begin or end mid-thought and sometimes refuses a valid question because its sentences could not be grounded. The safeguards make wrong answers rarer and refusals more common; they do not make an answer right.
- **The question guard is regex-based** and can miss unusual wording of a dosing or diagnosis request. The answer guard is the second line.
- **The headline retrieval scores come from easy question sets.** See section 3b of the evaluation report for lay-language and misspelt questions.

## 12. Commands

```bash
# build (or resume) the knowledge base; first run downloads the embedding model and takes a while on CPU
python -m backend.app.rag.build_knowledge_base            # options: --no-medquad  --limit N  --reset  --prune

# run the backend
.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log

# ask a question
curl -s -X POST http://127.0.0.1:8000/api/rag/ask -H "Content-Type: application/json" -d '{"question": "What are the symptoms of dengue?"}'

# tests (mock language model; no paid calls)
python -m pytest backend/tests/test_rag_pipeline.py
python -m pytest                                           # whole project

# evaluation report and source inventory
python scripts/evaluate/eval_phase6_rag.py                          # options: --skip-llm --skip-chunk-experiment --skip-tests
python scripts/reports/build_rag_source_inventory.py
```

Settings (all optional) come from environment variables: `RAG_KB_DIR`, `RAG_EMBEDDING_MODEL`, `RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP`, `RAG_TOP_K`, `RAG_MIN_SIMILARITY`, `RAG_COLLECTION`; the model provider uses the existing `LLM_PROVIDER`, `OLLAMA_MODEL` and `ANTHROPIC_API_KEY` (put keys in the environment or `.env`, never in code or chat).

## 13. Integration steps that were deliberately not done

To let the chatbot use this, a later phase would call `rag_pipeline.ask` from the chat flow **after** the emergency check, as the route does, and surface `sources` and `warnings` in the UI. Phase 6 does not modify `/api/chat` or the frontend.
