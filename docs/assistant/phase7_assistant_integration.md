# Phase 7: AI assistant integration

Educational prototype. The assistant gives general health information from collected sources and shows which sources. It does not diagnose, prescribe, give doses or say that anyone is safe, and it is not clinically validated. API details: [phase7_api_documentation.md](phase7_api_documentation.md). Test results: [phase7_integration_test_report.md](phase7_integration_test_report.md).

## 1. What was inspected first (and what was found)

| Component | Where | Verified by running it |
|---|---|---|
| Emergency engine (Phase 3) | `backend/app/emergency/emergency_detector.py`, `detect_emergency(message) -> dict`; never raises, returns a fail-safe result with `engine_error` when broken | `risk_level` is `emergency`, `needs_clarification` or `no_rule_matched`; messages carry the verified 112/108 contacts |
| NLP (Phase 5) | `backend/app/nlp/nlp_pipeline.py`, `process_user_message(message) -> dict` | intents `symptom_report`, `medical_question`, `hospital_search`, `emergency_help`, `appointment_request`, `general_conversation`, `unknown`; symptoms with negation status, duration, severity, body parts |
| ML (Phase 4) | `backend/app/ml/predict.py`, `predict_symptom_category(text) -> dict`; SHA-256 manifest check in `model_loader.py` | abstains (`predicted_category: None`) with a reason; real run on "headache and fever" abstained (`low_confidence`) |
| RAG (Phase 6) | `backend/app/rag/rag_pipeline.py`, `get_pipeline().ask(question) -> dict`; ChromaDB at `data/knowledge_base/chroma_db` (46,862 chunks) | cited answers, `no_results`, `unavailable`; uses the project's existing LLM wrappers |
| LLM wrappers | `backend/app/services/llm.py`, `llm_ollama.py` (local Ollama by default, Claude API with `LLM_PROVIDER=anthropic`) | reached only through RAG |
| Existing chatbot | `POST /api/chat` in `backend/app/api/routes.py` with `ChatRequest` / `ChatResponse`; used by the web page (`frontend/js/api.js`) | **a separate, earlier pipeline** (first-build `emergency/`, `nlp/`, `rag/`, `ml/` packages and the hospital locator) with its own response contract |
| Sessions | none | `/api/chat` is stateless; the page keeps the visible history; there is no chat database |

Two findings shaped the design. (1) The web page is built against `/api/chat`, whose response (`text`, `kind`, `facilities`, `client_actions` ...) differs from the Phase 3-6 components and also drives hospital lookup and location requests. Changing it would risk the finished frontend, so **`/api/chat` was left exactly as it is** and the orchestrator is exposed on a new endpoint, `POST /api/assistant/message`. (2) There was no session mechanism to preserve, so a deliberately small in-memory one was added (section 7).

## 2. Architecture

```
POST /api/assistant/message  (api/assistant_routes.py: thin adapter, rate limit, HTTP status codes)
        |
        v
assistant/assistant_orchestrator.py   process_message(message, session_id) -> dict
        |  1 validate        type, empty, size
        |  2 EMERGENCY       emergency.detect_emergency(original message)  ----> emergency / unavailable / needs_clarification: reply NOW
        |  3 NLP             nlp.process_user_message(original message)         failure: safe "please rephrase"
        |  4 by intent
        |     symptom_report    -> dose/diagnosis guard -> ML (if suitable) -> RAG (symptom names only)
        |     medical_question  -> dose/diagnosis guard -> RAG (the question)
        |     hospital_search / appointment_request / general_conversation / emergency_help / unknown -> fixed text
        |  5 assemble        fixed wording + RAG result as returned; sources verified against retrieved chunks
        v
RAG pipeline -> retriever (ChromaDB) -> response generator -> existing LLM wrappers (Ollama / Claude)
```

Files: `backend/app/assistant/{assistant_orchestrator,session_store,responses}.py`, `backend/app/api/assistant_routes.py`, two lines in `backend/app/main.py` (router) plus a background warm-up, tests in `backend/tests/test_assistant_orchestrator.py`. Nothing in the emergency, NLP, ML, RAG, services or frontend code was modified, and **no earlier module imports the assistant package** (a test checks it).

## 3. How the components communicate

The orchestrator is a coordinator only. It calls each component through the public function above and receives a plain `dict`; it contains no emergency rule, no NLP rule, no model and no retrieval of its own, and it imports the language-model wrappers nowhere (the LLM is reached only inside RAG; a test checks the imports). Components are injectable (`AssistantOrchestrator(emergency=..., nlp=..., ml=..., rag=...)`), which is how the tests prove call order and failure behaviour with recording fakes. Imports of the heavy components are lazy, so importing the package is cheap.

## 4. Emergency priority

1. The ORIGINAL message, untrimmed and unnormalised, goes to `detect_emergency` before anything else but input validation.
2. **Emergency** (`emergency_detected` or `risk_level == "emergency"`): the reply is the engine's own message with its verified numbers, `emergency_detected: true`, `requires_urgent_attention: true`. NLP, ML, RAG and the LLM are **not called** (test: all four are fakes that raise if touched). Hospital discovery is only a `next_step` pointer to the separate hospital search; it neither delays nor replaces the alert.
3. **Engine failure** (it raised, or returned `engine_error`): `success: false`, `status: "emergency_check_unavailable"`, `risk_level: "unchecked"`, text "your message was NOT checked ... call your local emergency number", HTTP 503. Nothing else is attempted: no NLP, no retrieval, no LLM, so normal generation never continues as though screening had succeeded.
4. **Engine asks a question** (`needs_clarification`, for example "mild chest pain"): the engine's own question and safety line are returned and nothing else runs. The session remembers only that a question is pending; on the next non-emergency message the reply starts with "Earlier I asked whether something was happening right now ... get emergency help immediately: Call 112 ...", once. (The engine is stateless and cannot interpret a bare "yes", so this is the only place state matters for safety.)
5. **`no_rule_matched`** is never treated as safety: every normal reply carries `safety_notice` ("This reply is not a check of your health ... can miss emergencies") and the engine's verdict in `emergency_check`.
6. If anything in the orchestrator itself breaks unexpectedly, the crash handler screens the message once more with the rule engine alone, so an emergency still gets its alert (found and fixed during development: an attribute named like a method made the first real emergency crash into the error path; the smoke run caught it and a test now covers the crash path).
7. The rate limiter lets an emergency through when a client is over its limit (the route screens it with the rule engine first); other requests get 429.

## 5. NLP integration

The same original message is passed to `process_user_message`, so normalisation can never remove information the emergency engine or the ML model sees. The orchestrator uses the intent, the symptoms (only those with status `affirmed` and not uncertain count as reported; negated and uncertain ones lead to a clarification question), duration, severity and body parts (returned in `understood` without the user's raw phrases or offsets). Unknown or ambiguous intent: the NLP's own clarification prompt, or a safe general reply; no retrieval. A NLP exception or `success: false`: "I could not analyse that message ... could you say it in a different way", no retrieval (a message nobody could read is not searched).

## 6. ML integration

The Phase 4 model is experimental and its documented task is matching a short symptom description to one of 105 symptom categories. The orchestrator therefore calls it **only** for `symptom_report` messages in which NLP found an affirmed symptom, on the original message, through `predict_symptom_category`. The model's own checks (integrity manifest, input validation) run inside it. Rules kept:

- Abstention is kept as it is: no category, `ml_classification.status: "abstained"` with the model's reason, and nothing about a category in the reply. A prediction is never forced.
- A returned category is worded as "the wording of your message is closest to the symptom category X ... a statement about wording from a small synthetic data set, not about your health ... not a diagnosis and not the chance of any condition being present". The score is returned with the model's own `score_meaning` ("NOT the probability that a person has any condition").
- The category is **never** used to change the emergency result or the RAG question. (It could not: the emergency check ran first and RAG receives only the symptom names.)
- The disease-labelled data that Phase 4 found unsupported is not used; no disease model exists. Model unavailable, ML exception or odd output: the reply continues with RAG and notes `ml_classification.status` `unavailable` or `failed`.

## 7. Sessions

> **Update, 2026-11-28.** With the Claude API only, and unless `LLM_HISTORY_TURNS=0`, the server also keeps the last few answered turns in memory so that follow-up questions work ([claude_api_integration.md](claude_api_integration.md), section 5). With the local model, no message text is kept, as described below.

`/api/chat` is stateless and the project has no chat database, so none was added. `session_store.py` keeps, per session id, in memory: a turn counter, the last intent name, the last risk level and one flag (emergency question pending). It never holds the user's words or any health detail (a test scans the stored state), is never read for another session, and is never sent to a model: **no conversation history reaches the LLM**. Ids from the client must match `[A-Za-z0-9_.-]{1,64}`; a missing or malformed id gets a fresh server-made id (`s_` + 24 hex) with the note `invalid_session_id_replaced`. Sessions expire after an hour of silence and the store is capped at 2,000 sessions (oldest dropped). Limits: lost on restart, per process, ids are not secrets (they only keep conversations apart).

## 8. RAG integration

`symptom_report`: the question sent to RAG is built from the extracted symptom names only ("What should I know about headache and fever? General information about what it is, common causes and when to get medical care."), so the user's name, phone number or other detail in the message is never sent on. `medical_question`: the user's question (at most 1,000 characters). Before RAG, the Phase 6 `question_guard` is applied to the original message for symptom reports, medical questions **and unknown intents** (so "Can I take aspirin with warfarin?", which NLP does not read as a knowledge question, still gets the fixed refusal rather than a vague reply).

The RAG result is used as it comes back: the answer text, `sources`, `retrieval_status`, `warnings` (foreign emergency numbers, source region). The orchestrator adds a plain-text `Sources:` list with each source's own dates ("updated ...", "published ...", or "no date recorded": a missing date is never filled in). **No source of its own is ever added**, and each source is checked against the chunk ids RAG reported retrieving: an unverifiable source is dropped (warning `unverified_source_dropped`), and an answer left with no verified source is withheld (`answer_withheld_no_verified_source`, replaced by the "could not support" text). No relevant passage (`no_results`): the Phase 6 text, `sources: []`, `status: "no_support"`, LLM not called.

## 9. LLM response generation

There is exactly one language-model path, and it is the project's existing one: RAG's response generator calls `services.get_llm()` (local Ollama by default; Claude API when `LLM_PROVIDER=anthropic`; keys only from the environment or `.env`). Its prompt and Phase 6 safeguards apply: passages only, citations required, doses and "you have ..." claims rejected, a currency note on old sources. The orchestrator wraps the result in fixed wording that says what it is (general information, not a diagnosis, see a doctor if severe, emergency signs). The LLM sees the question or symptom names and retrieved passages, nothing else. At most `LLM_CONCURRENCY` (default 1) requests use it at once; a request waits `LLM_WAIT_S` for a slot and then says the assistant is busy. Emergencies never wait for it.

## 10. Error handling

| Failure | Behaviour |
|---|---|
| Empty, whitespace or non-text message | rejected (422), no component called |
| Over the size limit | still screened for an emergency first; otherwise rejected with the safety line |
| Emergency engine down | 503, "NOT checked" text, nothing else runs, never an all-clear |
| NLP failure | "please rephrase", no retrieval, emergency verdict still attached |
| ML unavailable or failing | reply continues; `ml_classification` says why |
| RAG database unavailable, timeout, exception | `knowledge_base_unavailable`, clear message, no sources, no answer from memory |
| LLM unavailable | RAG quotes the best retrieved passage, labelled, with its source (`degraded_llm_unavailable`) |
| LLM busy | `busy` message; retry |
| Bad session id | fresh id, note |
| Unexpected exception | emergency re-screened and delivered if present, otherwise an honest error with the emergency number; no internal error text is returned |

Logs contain the status, intent, risk level and turn count only; never the message, answer or location (tests check the logs).

## 11. Remaining limitations

- **`/api/chat` and the web page do not use this orchestrator.** They use the earlier pipeline. Switching the page needs a decision about its hospital and location features (the new endpoint only points to the separate hospital search, which is Phase 8) and either a frontend change or an adapter that maps the response onto `ChatResponse`; neither was done.
- Not clinically validated; no clinician reviewed any rule, passage or reply. Rule-based emergency and NLP stages are pattern matching on English text and can miss or misread wording.
- Answer quality is limited by Phase 6 (retrieval gate of 0.75 refuses some casually worded questions; rare-disease pages are about half of the index; UK/US sources; a small local model gives short answers that can start or end mid-thought).
- The ML category mostly abstains and, when it answers, agrees with its data less than half the time on unseen wording (Phase 4).
- The prompt-injection stripping of the older assistant is not repeated here: a question containing instructions goes to RAG as written, protected by the grounded prompt, the sentence-level support check and the answer guard, which was not separately evaluated against injection.
- Sessions are in memory, per process, lost on restart; no multi-turn understanding beyond the one pending-emergency-question flag.
- First request after a start can be slow if the warm-up has not finished (it runs in the background).
