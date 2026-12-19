# Phase 7 integration test report

Run on 2026-11-20 with `.venv/Scripts/python.exe -m pytest` (Python 3.13, Windows). Result: **1,476 passed, 0 failed, 0 skipped** (2 minutes 9 seconds). No older test was edited to make it pass; the only existing files touched are `backend/app/main.py` (router line, warm-up thread) and the README. The language model is a mock in every automated test and no paid call is made; the live checks in section 3 used the local Ollama model.

**What passing means.** The tests show that the orchestrator calls the existing components in the required order, that no later component can change an emergency result, that ML abstention and RAG sources are passed on exactly as they came back, and that failures degrade safely. They do not show medical correctness or clinical safety: nothing in this phase measures that, and the emergency and NLP stages remain rule-based pattern matching on English text.

## 1. Results by suite

| Suite (file) | Tests | Passed |
|---|---|---|
| Phase 3 emergency engine: `test_emergency_detector.py` | 213 | 213 |
| Phase 4 ML model: `test_ml_model.py` | 85 | 85 |
| Phase 5 NLP: `test_nlp_pipeline.py` | 167 | 167 |
| Phase 6 RAG: `test_rag_pipeline.py` | 142 | 142 |
| **Phase 7 orchestrator and API: `test_assistant_orchestrator.py`** | **71** | **71** |
| Existing chatbot, first-build assistant and API (`test_api`, `test_assistant`, `test_assistant_locator`, `test_frontend_contract`, `test_emergency_about`) | 148 | 148 |
| Earlier-phase detector, NLP, ML, RAG, locator, auth, Ollama, NLI, data and preprocessing suites | 650 | 650 |
| **Whole project** | **1,476** | **1,476** |

Commands: `python -m pytest backend/tests/test_emergency_detector.py backend/tests/test_ml_model.py backend/tests/test_nlp_pipeline.py backend/tests/test_rag_pipeline.py backend/tests/test_assistant_orchestrator.py`, or `python -m pytest` for everything. The browser-side tests under `frontend/test` were not run (the frontend was not changed).

## 2. What the 71 Phase 7 tests cover (the 15 required items and more)

| # | Required item | Tests |
|---|---|---|
| 1 | Emergency returns before NLP, ML and RAG | four emergency messages with NLP, ML, RAG and the guard replaced by fakes that raise if touched; the exact, untrimmed original reaches the engine first and NLP second |
| 2 | Emergency cannot be overridden | downstream fakes never called; a hostile downstream (says "small talk", "you are fine") is irrelevant; a crash inside the orchestrator still delivers the alert; `no_rule_matched` is never worded as an all-clear |
| 3 | Emergency engine failure is a safe error | engine raising, or the real engine's rule file failing: `success: false`, "NOT checked", `risk_level: unchecked`, nothing else called, no exception text; API returns 503 |
| 4 | Normal symptom input reaches NLP | the original message is passed on; symptoms, duration, severity are reported; only symptom names go to RAG |
| 5 | Supported classification reaches ML | original message passed; category wording carries "not a diagnosis"; the real model is also called once through its real interface |
| 6 | ML abstention preserved | no category, reason kept, no category text in the reply; unavailable, failing or odd ML output does not break the reply; ML not called for questions, negated or uncertain symptoms |
| 7 | General question reaches RAG | question passed as written, `status: answered` |
| 8 | RAG sources preserved | sources equal RAG's, dates or "no date recorded" shown in the text; warnings (foreign emergency number) passed on |
| 9 | RAG no-results handling | `no_support`, `sources: []`, "could not support", not an error; unavailable database, timeout, `None` result: clear message, no sources |
| 10 | LLM-unavailable fallback | real RAG pipeline with a mock LLM that raises: quoted passage with its source, `degraded: true`; LLM busy: `busy` message while an emergency still answers at once |
| 11 | Unknown intent handled safely | clarification, no retrieval or ML; a dose request that NLP reads as `unknown` still gets the fixed refusal |
| 12 | Empty input rejected | empty, whitespace, `None`, numbers, lists, dicts: rejected, nothing called; over-length is screened for an emergency first |
| 13 | Session handling | turn counters per session, no mixing, missing or malformed ids replaced, expiry and size bound, stored state contains no message text, a pending emergency question does not leak into another session |
| 14 | No diagnosis presented | six reply types scanned for "you have ...", "you are safe/fine", "no need to see a doctor", "nothing to worry"; found and fixed while writing it: the ML note once said "not a probability that you have any condition" |
| 15 | No fabricated citations | a real pipeline with a mock LLM that invents a source and a citation number: dropped, answer withheld; a source not among the retrieved chunks is dropped; an answer left without a verified source is withheld |

Also tested: the route (shape, emergency shape, 422, 503, rate limit that never blocks an emergency, no echo of the message in errors or logs), warm-up, that the existing routes are still registered, that no earlier package imports the assistant package, that the assistant package reaches the LLM only through RAG, and that no key is hardcoded.

## 3. Live end-to-end check (real components, local Ollama, server on a spare port)

| Message | HTTP | Result |
|---|---|---|
| "I have severe chest pain" | 200 | `emergency`, 112 / 108, NLP, ML, RAG and LLM all `skipped`, a few milliseconds |
| "What are the common symptoms of dengue?" | 200 | `answered`, sources WHO, MedlinePlus, NHS with their dates, about 5 s |
| "I have a headache and fever since yesterday" | 200 | `answered`, symptom summary + RAG general information + safety paragraph; ML `abstained` (`low_confidence`) |
| "   " | 422 | `rejected`, `empty_message` |
| "How do I fix a leaking kitchen tap?" | 200 | `clarification`, no retrieval |
| "hello" with session id `../bad` | 200 | greeting, fresh session id returned |
| `/api/chat` with "I have severe chest pain" | 200 | unchanged first-build emergency reply |

The server log for these calls contained no message text.

## 4. Defects found by this testing

1. **A real emergency crashed into the error path** on the first live run: an instance attribute `self._emergency` (the injected engine function) shadowed the method `_emergency`. Fixed (attributes renamed `*_impl`), and the crash handler now re-screens the message with the rule engine so an emergency is delivered even if the orchestrator itself fails; both are tested. The unit tests with fakes did not exist yet at that moment, which is why a smoke run with the real components came first.
2. A dose request that NLP classes as `unknown` ("Can I take aspirin with warfarin?") got a vague clarification instead of the fixed refusal. The guard now runs for unknown intents too.
3. A bare "yes" after an emergency clarification question got a greeting. The reply now repeats the safety line and asks for more detail.
4. The ML note's wording contained "you have any condition" (a denial that still read like a claim); reworded.

## 5. Not tested, or only partly

- No clinician review and no accuracy measurement of any reply; the 0.75 retrieval gate and the Phase 4 abstention threshold are as evaluated in their own phases.
- Prompt injection against the LLM path was not evaluated for this endpoint.
- Concurrency was tested with the semaphore only, not with parallel real requests; Ollama itself can stall for about two minutes on a cold start (the existing wrapper has a 60-second timeout and falls back to the quoted passage).
- The web page does not call the new endpoint, so no browser-level integration test exists for it.
- The knowledge base and ML model must exist on disk (`data/knowledge_base/`, `data/models/`); if they are missing the assistant degrades as described in the integration document rather than failing.
