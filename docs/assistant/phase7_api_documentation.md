# Phase 7 API: `POST /api/assistant/message`

Educational prototype: general health information, not a diagnosis, treatment or medical advice. Implementation: `backend/app/api/assistant_routes.py` (adapter) and `backend/app/assistant/assistant_orchestrator.py` (logic). `POST /api/chat`, which the web page uses, is unchanged.

Start the backend: `.venv/Scripts/python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-access-log`. Interactive docs: `http://127.0.0.1:8000/docs`.

## Request

```json
{"message": "I have a headache and fever since yesterday", "session_id": "session_123"}
```

| Field | Type | Rules |
|---|---|---|
| `message` | string, required | not empty or whitespace; up to 20,000 characters accepted by the schema, but above `MAX_MESSAGE_CHARS` (default 2,000) the message is only screened for an emergency and then rejected |
| `session_id` | string, optional | `[A-Za-z0-9_.-]`, 1 to 64 characters; missing or malformed gets a fresh server-made id (note `invalid_session_id_replaced`) |

Unknown fields are refused (422). Errors use the project's usual shape; the message is never echoed back.

## Response (all outcomes share these fields)

| Field | Meaning |
|---|---|
| `success` | `false` only for a rejected input, an unavailable emergency check, or an internal error; "could not support an answer", refusals and degraded answers are `true` |
| `response` | the text to show the user (fixed wording and/or the cited RAG answer) |
| `status` | `emergency`, `emergency_clarification`, `emergency_check_unavailable`, `answered`, `degraded_llm_unavailable`, `no_support`, `knowledge_base_unavailable`, `busy`, `refused_safety`, `clarification`, `not_a_knowledge_question`, `nlp_unavailable`, `rejected`, `error` |
| `intent` | the Phase 5 intent (`symptom_report`, `medical_question`, `hospital_search`, `emergency_help`, `appointment_request`, `general_conversation`, `unknown`), or `null` when NLP did not run (emergency, rejected, ...) |
| `emergency_detected` | `true` only when the Phase 3 engine reported an emergency |
| `risk_level` | the engine's `emergency`, `needs_clarification`, `no_rule_matched`, or `unchecked` (the check did not run). **`no_rule_matched` is not "safe"** |
| `requires_urgent_attention` | `true` for an emergency |
| `requires_clarification`, `clarification_question` | the assistant is asking something; show the question |
| `answered` | `true` only when a cited, checked answer was produced |
| `sources` | the retrieved sources actually cited, from RAG and unchanged: `n`, `title`, `organization`, `url`, `publication_date`, `last_updated`, `collected_date`, `date_note`, `currency_note`, `region`, `license`, `document_id`, `chunk_ids`, `heading`, `cited_text`, `similarity`. Empty when nothing was retrieved or cited. The `[n]` markers in `response` refer to `n` |
| `retrieval_status` | `success`, `no_results`, `unavailable`, `skipped`, or `not_run` |
| `warnings` | `[{"code", "message"}]` from RAG and the orchestrator: `foreign_emergency_number` (a UK/US number such as 999 in the answer), `source_region`, `unverified_source_dropped`, `answer_withheld_no_verified_source` |
| `ml_classification` | `null`, or `{status: used|abstained|unavailable|failed, category, abstained, reason, experimental: true, score, score_meaning, not_a_diagnosis}`; only for symptom reports. A category is wording, never a diagnosis |
| `understood` | what NLP found: `symptoms` (name, status, negated, uncertain, subject), `duration`, `severity`, `body_parts`, `negated_symptoms`, `symptom_status` (no raw phrases or offsets) |
| `emergency_check` | the Phase 3 verdict (`risk_level`, `message`, `matched_rule_ids`, `emergency_contacts`, `verification_status`, `prototype_notice`, `performed_by: phase3_rule_engine`) |
| `safety_notice` | on every non-emergency reply: this is not a check of your health |
| `disclaimer` | the educational disclaimer |
| `degraded` | a component was unavailable (LLM, knowledge base, NLP, busy) |
| `next_step` | `{"type": "hospital_search", "endpoint": "/api/hospitals/nearby", "separate_component": true}` for an emergency or a hospital request; hospital discovery is a separate component and never delays the alert |
| `components` | what ran: `emergency`, `nlp`, `ml`, `rag`, `llm` each `used`, `skipped`, `failed`, `abstained`, ... |
| `session_id`, `turn` | the session this message belongs to and its turn number |
| `notes`, `elapsed_ms`, `error`, `retrieval` | developer information; `error` is `{code, message}` only on failures and never contains internal exception text |

## HTTP status codes

| Code | When |
|---|---|
| 200 | everything handled, including no-support, refusals and degraded replies |
| 422 | empty, whitespace-only, non-text, or over-long message (`error.code`: `empty_message`, `not_text`, `too_long`) or an invalid body |
| 429 | rate limit (`RATE_LIMIT_PER_MIN`, default 30) for a non-emergency; an emergency is never rate-limited |
| 503 | the emergency engine failed: `status: "emergency_check_unavailable"`, the safe text, nothing else attempted |

## Examples (real output of the running server; wording trimmed)

Emergency (`NLP, ML, RAG and the LLM were not called`):

```json
{"success": true, "status": "emergency", "emergency_detected": true, "risk_level": "emergency", "requires_urgent_attention": true, "intent": null,
 "response": "This may be a medical emergency. Your message mentions a warning sign that health organisations list for urgent care: chest pain or pressure. Get emergency help now. Call 112 (national emergency number) or 108 (ambulance, where the service runs in your state). ...",
 "sources": [], "components": {"emergency": "used", "nlp": "skipped", "ml": "skipped", "rag": "skipped", "llm": "skipped"},
 "next_step": {"type": "hospital_search", "endpoint": "/api/hospitals/nearby", "separate_component": true}, "session_id": "demo1", "turn": 1}
```

General question:

```json
{"success": true, "status": "answered", "intent": "medical_question", "emergency_detected": false, "risk_level": "no_rule_matched", "answered": true, "retrieval_status": "success",
 "response": "Common symptoms of dengue include a high fever, rash, aches and pains, nausea and vomiting. [1] [3] [4]\n\nSources:\n[1] Dengue, WHO (updated 2025-08-21): https://www.who.int/...\n[3] Dengue, MedlinePlus (published 2003-01-21): https://medlineplus.gov/dengue.html ...",
 "sources": [{"n": 1, "title": "Dengue", "organization": "WHO", "url": "https://www.who.int/news-room/fact-sheets/detail/dengue-and-severe-dengue", "...": "..."}],
 "warnings": [{"code": "source_region", "message": "..."}], "safety_notice": "This reply is not a check of your health. ..."}
```

Symptom report: the reply states what was understood, gives general information from RAG (symptom names only are sent), the optional experimental ML note, a "see a doctor / emergency signs" paragraph, and `ml_classification` (`abstained`, `reason: low_confidence` for this message).

Empty message: HTTP 422 `{"success": false, "status": "rejected", "response": "Please type a message.", "error": {"code": "empty_message", "message": "Please type a message."}, ...}`.

## Using it from the page (not done in Phase 7)

The page's `api.js` calls `/api/chat`. To use the orchestrator, its `chat()` would post `{message, session_id}` to `/api/assistant/message` and map `response`, `sources` (`organization` instead of `source`), `risk_level`/`emergency_detected` (instead of `kind`/`emergency_level`) onto the existing renderer; hospital lookup and the location prompt (`client_actions`) would need the Phase 8 work. Phase 7 deliberately did not change the frontend.

## Privacy and logging

The message is processed in memory and never written to a log, to the session store, or to a database. Only the question (or the extracted symptom names) and retrieved passages reach the language model. The server logs the request id, route, status, intent and risk level. Responses carry `Cache-Control: no-store`.
