# Phase 12: system architecture (as inspected, before any Phase 12 change)

> **Update, 2026-12-02.** The Recommendations and Availability features (hospital ordering, doctor and appointment availability and their pages, routes and database) were removed, and the hospital search now takes a typed location (an area, a city or a PIN code) instead of typed coordinates. The Phase 9 and Phase 10 documents were deleted. What this page says about those features is history.

> **Update, 2026-12-01 (cleanup).** The first version (`/api/chat`, `/api/emergency/check`, the top-level `emergency/`, `nlp/`, `ml/`, `rag/` and `data/` folders) was removed. `hospital_locator/` is now `backend/app/places/` and `backend/app/services/` is now `backend/app/llm/`. Data lives under `data/`, and the raw downloads moved out of the project (`RAW_DATA_DIR`). What this page says about those older parts is history.

Educational prototype. Not a medical device, not clinically validated. This overview was written from the code, the databases and the earlier phase documents **before** Phase 12 changed anything; where the code differs from the conceptual flow in the task, the difference is stated (section 4). What Phase 12 then changed is listed in [phase12_integration_test_report.md](phase12_integration_test_report.md).

## 1. The most important structural fact: two stacks exist side by side

The project was built twice, in two numbering schemes (the README table and the "second numbering" Phases 1 to 11). Both stacks are in the repository and both are served by one FastAPI application, but **the web page uses only the first**.

| | **Stack A: the web page's stack (first build)** | **Stack B: the Phase 3 to 11 stack (second build)** |
|---|---|---|
| Packages | top-level `emergency/`, `nlp/`, `ml/`, `rag/`, `hospital_locator/`, `backend/app/services/` (`HealthAssistant`) | `backend/app/emergency/`, `nlp/`, `ml/`, `rag/`, `assistant/`, `hospitals/`, `availability/`, `recommendation/`, `emergency_support/` |
| Entry | `POST /api/chat` (`backend/app/api/routes.py`), `POST /api/hospitals/nearby` with a `location` / `place` body (live map lookups), `POST /api/emergency/check` | `POST /api/emergency/detect`, `/api/nlp/process`, `/api/rag/ask`, `/api/assistant/message`, `/api/hospitals/nearby` (latitude / longitude body), `/api/hospitals/search`, `/api/hospitals/{id}`, `/api/hospitals/recommend`, `/api/hospitals/{id}/availability` `|doctors|appointments`, `/api/doctors/{id}/availability`, `/api/availability/status`, `/api/emergency/contacts` `|assistance|assistance-status|nearby-hospitals`, `/api/ambulance/status` `|providers` |
| Emergency | broader 25-category engine (`emergency.detect`), runs before the model | Phase 3 rule engine (6 categories + a clarification rule), verified contacts file, never raises |
| NLP / ML | first-build NLP routes, Naive Bayes over 41 diseases from one synthetic dataset | Phase 5 rule-based NLP; Phase 4 symptom-category model that **abstains** and explicitly does not predict diseases |
| Knowledge | `rag/index` (older retrieval index), local model through Ollama, sentence-level grounding check | `data/knowledge_base/` (ChromaDB, 46,862 chunks, bge-small), the same Ollama wrappers, citation and answer guards |
| Hospitals | live OpenStreetMap / Google lookups (network) | the Phase 2 cleaned directory in SQLite (offline, 63,763 records, all unverified) |
| Used by the web page | **yes** | **no** (only the emergency call-out wording, which is static) |

One URL is shared: `POST /api/hospitals/nearby` accepts both request shapes and hands the old one to the old function unchanged (Phase 8).

## 2. Components and where they live

```
frontend/ (plain HTML/CSS/JS, served by the API; 252 + 15 vitest tests; Playwright smoke script)
   |  fetch /api/chat, /api/hospitals/nearby (live), /api/health, /api/auth/*
backend/app/main.py  create_app(): middleware (request id, body limit 32 KB, security headers, CSP, no-store on /api), CORS,
                     rate limiter, exception handlers (no internal text), 12 routers
   |
   +-- Stack A: services/assistant.py HealthAssistant -> emergency/ (detect) -> nlp/ -> {rag/ retrieval + services/llm(_ollama) grounded answer | ml/ assessment | hospital_locator/}
   |
   +-- Stack B (each package imports only what the layer below it needs; nothing imports upward)
        emergency/            Phase 3  rules, context handling, verified contacts file; imports nothing else
        nlp/                  Phase 5  normalisation, symptoms, negation, entities, intents
        ml/                   Phase 4  TF-IDF + linear model over 105 symptom categories; abstains; integrity-checked model files
        rag/                  Phase 6  loader, chunker, embeddings, ChromaDB, retriever, generator (uses services/ LLM wrappers), pipeline
        assistant/            Phase 7  process_message(): emergency first, then NLP, optional ML, RAG; in-memory sessions
        hospitals/            Phase 8  SQLite + R-tree, Haversine, filters, directions links; imports no other phase
        availability/         Phase 9  verification rules, separate SQLite file (empty), validating importer
        recommendation/       Phase 10 explainable ordering over hospitals/ + availability/
        emergency_support/    Phase 11 contacts + instructions + nearby list + ambulance status (directory empty)
```

## 3. Data stores, models and configuration

| Item | Location | State |
|---|---|---|
| Raw and cleaned datasets | `data/raw`, `data/processed`, `data/medical_documents`, `data/reports` | Phase 1 and 2; read-only for everything later |
| Hospital directory | `data/db/hospitals.sqlite` (37 MB; built from `hospitals_clean.csv`) | 63,763 records, 63,550 with coordinates, all `unverified` |
| Availability | `data/db/availability.sqlite` | **empty** (0 rows) |
| Ambulance providers | `data/db/ambulance.sqlite` | **empty** (0 rows) |
| Accounts | the AUTH_DB SQLite (first build) | optional log-in |
| Knowledge base | `data/knowledge_base/chroma_db` (ChromaDB), `data/knowledge_base/metadata` | 16,766 searchable documents, 46,862 chunks, `BAAI/bge-small-en-v1.5` |
| Phase 4 model | `data/models/` (`manifest.json` with SHA-256 per file, `model_config.json`, `evaluation_results.json`) | experimental; verified before loading |
| First-build model and index | `ml/artifacts`, `rag/index` | used by `/api/chat` |
| Language model | Ollama `qwen2.5-3b-local` (local, no key); optional Claude API with `LLM_PROVIDER=anthropic` | no key is stored in the repository |
| Emergency numbers | `backend/app/emergency/emergency_contacts.json` | 112 and 108, verified 2026-11-19 |

Environment variables (all optional): `LLM_PROVIDER`, `OLLAMA_MODEL`, `OLLAMA_HOST`, `OLLAMA_TIMEOUT_S`, `ANTHROPIC_API_KEY`, `LLM_MODEL`, `LLM_*`, `GOOGLE_MAPS_API_KEY`, `MAPS_PROVIDER`, `CORS_ORIGINS`, `RATE_LIMIT_PER_MIN`, `MAX_MESSAGE_CHARS`, `WARMUP`, `LLM_CONCURRENCY`, `LLM_WAIT_S`, `AUTH_DB`, `SESSION_HOURS`, `COOKIE_SECURE`, `GOOGLE_CLIENT_*`, `GITHUB_CLIENT_*`, `GROUNDING`, `NLI_*`, `RAG_*` (`RAG_KB_DIR`, `RAG_MIN_SIMILARITY` ...), `HOSPITAL_DB_PATH`, `AVAILABILITY_DB_PATH`, `AMBULANCE_DB_PATH`, `EMERGENCY_CONTACTS_PATH`, `EMERGENCY_DATASET_PATH`, `EMERGENCY_DISABLED_RULES` (can only switch OFF a prototype rule; see the security report). `.env.example` documents the older ones; a `.env` is git-ignored.

## 4. The task's conceptual flow versus what is implemented

| Conceptual step | Stack B (Phase 7 assistant, `POST /api/assistant/message`) | Stack A (the web page's `POST /api/chat`) |
|---|---|---|
| Emergency detection first, original message | **Yes**: the Phase 3 engine on the exact original text; emergency, engine failure and "needs clarification" all answer alone | **Yes**: the broader first-build engine runs first (`nlp.analyze`), and if the assistant crashes the route re-runs the plain detector (`_emergency_only_reply`) |
| Emergency: instructions, contacts, optional hospital help | engine message with verified contacts and a `next_step` pointer; the structured form is `POST /api/emergency/assistance`; the list is `POST /api/emergency/nearby-hospitals` | first-aid steps and contacts, then **automatic** nearest-hospital lookup (live map APIs) or a request for the browser location |
| No rule matched: NLP, intent | Phase 5 pipeline | first-build NLP route |
| Medical question -> RAG | `rag_pipeline.ask` with dose and diagnosis refusals, citation checks | `rag` retrieval + grounded answer |
| Symptom report -> ML -> grounded information | **ML is optional and may abstain**; RAG gets the symptom NAMES only; the ML category is wording, never a diagnosis | **differs**: the first-build model proposes candidate DISEASES ("Possible matches to discuss with a doctor (not a diagnosis)") and the answer explains them from retrieved pages (see the known limitations) |
| Hospital search -> discovery -> recommendation | fixed text with a `next_step` pointer to `/api/hospitals/nearby` and `/recommend` (the assistant never names or ranks a hospital) | `hospital_locator` live lookup, shown as a list with directions |
| Other intents -> safe fixed response | fixed text | fixed text |
| Appointments | "cannot book" fixed text; availability endpoints answer `unknown` | fixed text |

**Differences to remember.** (1) The web page does not run the Stack B flow, so the Phase 4 to 11 modules are reachable only through their own endpoints. (2) The recommendation engine is not invoked by either assistant; it is an endpoint. (3) Stack A's symptom assessment predicts diseases, which Phase 4 concluded is not supportable. (4) Stack A's hospital search is live (network) and its results are not the unverified-directory records of Stack B.

## 5. Safety invariants (and where each is enforced)

1. The emergency check runs before NLP, ML, RAG and the LLM, on the original text (assistant, `/api/chat`, `/api/nlp/process`, `/api/rag/ask`).
2. A broken emergency engine never yields an all-clear (Phase 3 fail-safe result; 503 on the Stack B routes).
3. Nothing optional (hospital search, availability, ambulance, appointments, recommendation) can delay or replace an emergency answer; the Stack B packages import nothing from the emergency package and it imports none of them (source-level tests).
4. Unknown stays unknown; unverified is never shown as verified; expired is never current (Phase 9 rules, reused by Phases 10 and 11).
5. No ambulance dispatch, booking or tracking exists; `LIVE_INTEGRATIONS` is empty; the provider and availability databases are empty.
6. A position, PIN code or message is not stored, logged or echoed by the Stack B routes; errors carry no paths or exception text.

## 6. Tests that existed before Phase 12

Backend (`python -m pytest`, configured by `pytest.ini` to cover `emergency/`, `ml/`, `nlp/`, `rag/`, `hospital_locator/`, `backend/tests`, `evaluation`, `backend/tests/data_pipeline`): **1,786 passed** at the end of Phase 11. Frontend (`cd frontend && npm test`): **267 passed**. Browser smoke (`frontend/e2e/smoke.mjs`, Edge through Playwright): last run in the first build's Phase 12 (44 checks); not re-run since the Stack B phases. Evaluation reports exist for each phase (`docs/emergency/phase3_test_report.md`, `phase4_model_evaluation.md`, `phase5_nlp_evaluation.md`, `phase6_retrieval_evaluation.md`, `phase7_` to `phase11_test_report.md`).
