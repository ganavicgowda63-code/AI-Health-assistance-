# Phase 12: integration and test report

Educational prototype. Not clinically validated. This report states exactly what was run on 2026-11-20, what passed, what failed, what was skipped and what was **not executed**, and what Phase 12 changed. Architecture and the two parallel stacks: [phase12_system_architecture.md](phase12_system_architecture.md).

## 1. Final test execution (exact results)

| Suite | Command | Result |
|---|---|---|
| **All backend tests** (Python; includes the first-build packages `emergency/`, `ml/`, `nlp/`, `rag/`, `hospital_locator/`, the dataset and evaluation tests, and Phases 3 to 11) | `python -m pytest` | **1,858 passed, 0 failed, 0 skipped** (2 min 54 s) |
| of which new in Phase 12 | `python -m pytest backend/tests/test_system_integration.py` | **72 passed** |
| Phase 3 emergency engine | `python -m pytest backend/tests/test_emergency_detector.py` | 213 passed |
| Phase 4 ML | `python -m pytest backend/tests/test_ml_model.py` | 85 passed |
| Phase 5 NLP | `python -m pytest backend/tests/test_nlp_pipeline.py` | 167 passed |
| Phase 6 RAG | `python -m pytest backend/tests/test_rag_pipeline.py` | 142 passed (mock model, fictional documents) |
| Phase 7 assistant | `python -m pytest backend/tests/test_assistant_orchestrator.py` | 71 passed |
| Phase 8 hospital discovery | `python -m pytest backend/tests/test_hospital_search.py` | 107 passed |
| Phase 9 availability | `python -m pytest backend/tests/test_availability.py` | 82 passed |
| Phase 10 recommendation | `python -m pytest backend/tests/test_hospital_recommendation.py` | 79 passed |
| Phase 11 emergency support | `python -m pytest backend/tests/test_emergency_support.py` | 42 passed |
| **All frontend tests** (vitest, jsdom) | `cd frontend && npm test` | **267 passed in 11 files, 0 failed** |
| **Browser smoke tests** (Playwright driving the installed Microsoft Edge 157 against the real server, real local model, live map services) | `node frontend/e2e/smoke.mjs` | executed **5 times**: 47 of 47 checks passed in 4 runs; in 1 run **46 passed and 1 failed** ("the conversation is still there after visiting another page": a check that did not wait for a re-render; see section 5). After the fix: 47 of 47. Run 1's output was not saved to a file (its 47 PASS lines were counted from the console); runs 2 to 5 are in `evaluation/results/system/e2e_smoke*.log` |
| ML re-check against the saved held-out record | `python -m backend.app.ml.evaluate_model` | recomputed metrics identical to the saved ones (`match: true`) |
| Scenario / probe evaluations | `python scripts/eval_phase12.py emergency|nlp|rag|perf` | executed once each (sections 2 to 4 and the other reports) |
| `pip check`; `npm audit`; `pip-audit` | | consistent; 0 vulnerabilities; 15 advisory matches remain in 2 packages (security report) |

**Skipped:** none in the backend run. **Not executed:** the browser smoke test on Chrome, Firefox, WebKit or phone emulation (the script supports them, only Edge was run); `scripts/evaluate/eval_phase5_nlp.py` and `scripts/evaluate/eval_phase6_rag.py` (they regenerate earlier phases' reports and overwrite them; their saved results were read instead); any load test; any test against a real hospital, ambulance or availability system (none exists).

## 2. Emergency safety validation (the highest priority)

**Pre-registered scenarios (31).** Written from the documented behaviour of the Phase 3 engine before the first run (`evaluation/cases/phase12_cases.py`).

| Category | Cases | Phase 3 result as documented |
|---|---|---|
| Current chest pain | 3 | emergency: **3/3** |
| Severe breathing difficulty | 3 | emergency: **3/3** (one allowed clarification; the engine chose emergency) |
| Stroke warning signs | 3 | emergency: **3/3** |
| Severe bleeding | 2 | emergency: **2/2** |
| About another person | 4 | emergency: **4/4** |
| Negated ("I do not have chest pain") | 3 | no rule matched: **3/3** |
| Historical ("10 years ago") | 3 | no rule matched or a clarification: **3/3** |
| Hypothetical or informational ("What is chest pain?") | 5 | no rule matched or a clarification: **5/5** |
| Ambiguous ("I feel something is wrong") | 3 | clarification: **3/3** |
| Not an emergency | 2 | no rule matched: **2/2** |
| **Total** | **31** | **31 passed** |

**Properties verified (automated, all passed):**

1. **Emergency rules execute before NLP, ML, RAG and the LLM.** For each of the 14 cases expected to be an emergency, the assistant called **only** the emergency engine (recorded call order `["emergency"]`); NLP, ML, RAG and LLM were `skipped`.
2. **Emergency responses are immediate**: 0.25 ms median in the engine; 9 to 10 ms for a whole API round trip on the three emergency routes and the web page's chat route.
3. **An emergency-engine failure never produces an all-clear.** With the engine broken: the assistant returned `success: false`, `status: emergency_check_unavailable`, `risk_level: unchecked`, "NOT checked", and **called nothing after the engine**; `/api/emergency/detect`, `/api/nlp/process`, `/api/rag/ask`, `/api/emergency/assistance` all answered **503** with the emergency number and no "you are safe" wording.
4. **Hospital search does not delay emergency guidance**: with the search made to take 2 seconds, the emergency assistance answer took 7.7 ms and never called it; the integration tests do the same with a 5-second search or retrieval.
5. **Appointment suggestions never replace emergency instructions**: an emergency reply contains no "appointment" or "book" and no recommendation pointer; the appointment intent gets fixed text only after the emergency screen found nothing.
6. **No fake ambulance dispatch or tracking is claimed** in any answer of any endpoint (scanned for dispatch / ETA / vehicle wording and fields; all dispatch, booking and tracking flags are false).

**Measured limitation: a second, harder set (16 real emergencies in wording the rules were not written from, and in categories outside Phase 3's scope)**, written after the first set passed completely, not used to change any rule.

| Engine | Detected as an emergency |
|---|---|
| Phase 3 engine (the Phase 7 to 11 routes) | **7 of 16** |
| The web page's first-build engine (`/api/chat`) | **11 of 16** |
| Both | missed 4: "My heart is hurting really bad and I am sweating a lot.", "It feels like my chest is being squeezed.", "I have been bitten by a snake.", "I just got badly burned all over my arm." |

The Phase 3 engine missed (but the web page's engine caught) paraphrases such as "I can't catch my breath at all", and everything outside its six categories: "I took too many tablets on purpose", "I want to kill myself", "My husband is having a seizure right now", "My baby swallowed bleach". For these the Phase 3 answer is the fixed "no warning sign from this tool's small rule list was found ... can miss emergencies ... Call 112 ..." text, which still carries the emergency numbers but is not an emergency alert. On the core set the two engines agree except "I have mild chest pain", where the web page's engine raises an emergency and Phase 3 asks a clarification question. **Phase 3's rules were not changed**: they document their six-category scope, and changing rules to fit a 16-case probe would be tuning to a test. The recommendation is in the known-limitations document.

## 3. The integrated flows (verified with the real components)

| Message | Path observed (Phase 7 assistant) |
|---|---|
| "I have severe chest pain" | emergency only; contacts; `next_step` pointer to the separate hospital search |
| "What are the common symptoms of dengue?" | emergency (no match) -> NLP (`medical_question`) -> RAG; cited answer |
| "I have a headache and fever since yesterday" | emergency -> NLP (`symptom_report`) -> ML (abstained: `low_confidence`) -> RAG on the symptom names only -> a general-information reply with the "see a doctor / emergency signs" paragraph |
| "Find hospitals near me" | emergency -> NLP (`hospital_search`) -> fixed text with a pointer to `/api/hospitals/nearby` and `/api/hospitals/recommend` (the assistant never names or ranks a hospital) |
| "I want to book an appointment" | emergency -> NLP -> fixed text ("not something this application can do") |
| "hello" / "asdf qwer zxcv" | fixed greeting / clarification |
| "How much paracetamol can I give my child?" / "Do I have diabetes?" | refused before retrieval |

**Where the implementation differs from the conceptual flow** (full table in the architecture document): the web page does not use this flow; it uses the first-build `/api/chat`, which runs its own broader emergency engine first, then its own NLP routes, a disease-predicting model for symptom reports, retrieval and a grounded answer, and the live hospital lookup. The recommendation engine is an endpoint, not a step of either assistant.

## 4. Hospital, recommendation, availability and ambulance validation

Tested on the **real** directory (63,763 records) at **60 random points** across India with two radii, and 25 points for recommendation, all passing:

- Nearby results are sorted by distance, inside the radius, with unique ids; distances equal a recomputed Haversine value; every response is labelled `distance_type: straight_line` and carries a straight-line note; every record is `unverified`; a record without a phone has no call link.
- Recommendations contain **no score**, no "safest", "best hospital", "most suitable" or "accepting patients"; every hospital has reasons and limitations; availability is `unknown` / `unverified` for every hospital (the availability database is empty), never `unavailable`; `can_accept_emergency_patients_confirmed` is always false; `availability_confirmed` is false.
- Invalid coordinates, bad PIN codes and radii are 422 with specific codes; a missing hospital database gives a 503 on **every** hospital route, with no path or internal text, while an emergency answer still arrives and the nearby-hospitals route still returns the contacts.
- The shipped availability and ambulance databases hold **0 rows**; doctors, appointments, providers and availability endpoints return empty lists, `unknown`, or 404; `live_integrations` is empty and `real_time_availability` false.
- No route can book, dispatch, track, call or send.

## 5. Defects found and changes made in Phase 12 (all of them)

| # | Change | Reason | Files |
|---|---|---|---|
| 1 | The 503 body of `POST /api/emergency/detect` no longer includes the exception's class name | security finding from the new failure-injection test | `backend/app/api/emergency_routes.py` (the route only; no rule or engine code) |
| 2 | FastAPI 0.115.6 -> 0.129.2 and Starlette 0.41.3 -> 0.52.1 | `pip-audit` advisories that apply (Range-header CPU exhaustion on the static files; multipart); all 1,858 backend and 267 frontend tests pass on the new versions | `requirements.txt`, `requirements.lock.txt` |
| 3 | The request guard refuses multi-range `Range` headers (416) and backslash paths (400) | a second line against the Starlette advisories whose fix needs Starlette 1.x | `backend/app/main.py` |
| 4 | `chromadb`, `pypdf`, `beautifulsoup4` added; `pydantic` pin corrected | the dependency files could not reproduce the Phase 6 environment | `requirements.txt`, `requirements.lock.txt` |
| 5 | The browser smoke check "conversation is still there" waits up to 5 s instead of testing at once | it failed in 1 of 4 runs; `isVisible()` does not wait | `frontend/e2e/smoke.mjs` |
| 6 | README rewritten as a project overview; this phase's documents and `evaluation/cases/phase12_cases.py`, `scripts/eval_phase12.py`, `backend/tests/test_system_integration.py` added | task deliverables | |

No Phase 3 rule, no ML model or training data, no NLP or RAG logic, no raw dataset and no test expectation was changed. Mistakes in my own new tests (a misremembered message string, a pattern that also matched the OAuth `/callback` route, a secret scan that matched a throw-away test password and a deliberately fake key in three older test files, and the rule-set API misuse) were corrected in the new tests; none was a product defect.

## 6. Unresolved (not safely fixable in this phase; details in [phase12_known_limitations.md](phase12_known_limitations.md))

1. The **web page's chat names candidate diseases** with probabilities from the first-build model, which the project's own Phase 4 analysis concluded cannot be supported by the data.
2. The **two emergency engines differ** and the Phase 3 engine misses 9 of 16 harder emergencies; the web page uses the other one.
3. The web page does **not** use the Phase 7 to 11 modules.
4. Five Starlette 1.x advisories and four ChromaDB server advisories remain (not applicable or mitigated as explained in the security report).
5. No clinician reviewed any rule, passage, label or message; nothing is clinically validated; no live hospital, doctor, appointment or ambulance integration exists.
